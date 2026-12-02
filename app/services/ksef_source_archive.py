"""Archiwum pełnych bajtów XML zakupów KSeF.

Zapis jest idempotentny. Inny hash pod tym samym numerem nie nadpisuje
pierwszych bajtów. Metoda nie zmienia pól faktury, VAT, statusu ani płatności.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.integrations.ksef.client import KSeFClientError, KSeFRateLimitDeferredError
from app.persistence.models.invoice import InvoiceORM
from app.persistence.models.ksef_source_document import KSeFSourceDocumentORM
from app.persistence.models.ksef_source_fetch_attempt import KSeFSourceFetchAttemptORM
from app.persistence.repositories.ksef_source_document_repository import (
    KSeFSourceDocumentRepository,
)
from app.services.ksef_source_xml import (
    MAX_XML_BYTES,
    KSeFSourceXmlError,
    assert_size,
    normalize_nip,
    schema_version,
    sha256_hex,
)

logger = logging.getLogger(__name__)

MAX_BACKFILL_LIMIT = 50
_ALLOWED_SOURCES = {"import", "backfill"}


class KSeFSourceArchiveService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.repo = KSeFSourceDocumentRepository(session)

    def archive(
        self,
        *,
        context_nip: str,
        ksef_number: str,
        xml_bytes: bytes,
        source: str,
        invoice_id: UUID | None = None,
    ) -> str:
        """stored | linked | exists | conflict | rejected | unlinked.

        conflict zostawia pierwotne bajty. rejected nie zapisuje (rozmiar, NIP, numer).
        unlinked zapisuje bajty bez powiązania, gdy tożsamość faktury jest niejednoznaczna.
        """
        nip = normalize_nip(context_nip)
        number = (ksef_number or "").strip()
        if not nip or not number or source not in _ALLOWED_SOURCES:
            return "rejected"
        payload = bytes(xml_bytes or b"")
        try:
            assert_size(payload)
        except KSeFSourceXmlError:
            logger.info(
                "KSeF source archive rejected ksef=%s bytes=%d",
                number,
                len(payload),
            )
            return "rejected"
        if len(payload) > MAX_XML_BYTES:
            return "rejected"

        digest = sha256_hex(payload)
        schema = schema_version(payload)
        linked_invoice = self._invoice_for_link(nip, number, invoice_id)
        existing = self.repo.get_by_context_and_number(nip, number)
        if existing is not None:
            return self._keep_original(existing, digest, linked_invoice)

        row = KSeFSourceDocumentORM(
            id=uuid4(),
            invoice_id=linked_invoice,
            context_nip=nip,
            ksef_number=number,
            xml_content=payload,
            xml_sha256=digest,
            schema_version=schema[:32],
            fetched_at=datetime.now(UTC),
            source=source,
        )
        try:
            with self.session.begin_nested():
                self.session.add(row)
                self.session.flush()
        except IntegrityError:
            raced = self.repo.get_by_context_and_number(nip, number)
            if raced is None:
                logger.info("KSeF source archive conflict without row ksef=%s", number)
                return "rejected"
            return self._keep_original(raced, digest, linked_invoice)
        logger.info(
            "KSeF source archived ksef=%s sha256=%s schema=%s source=%s",
            number,
            digest,
            schema,
            source,
        )
        if linked_invoice is None and invoice_id is not None:
            return "unlinked"
        return "stored"

    def _invoice_for_link(
        self,
        context_nip: str,
        ksef_number: str,
        invoice_id: UUID | None,
    ) -> UUID | None:
        if invoice_id is not None:
            invoice = self.session.get(InvoiceORM, invoice_id)
            if invoice is None or not _identity_matches(
                invoice, context_nip, ksef_number
            ):
                return None
            return invoice.id
        matches = [
            invoice.id
            for invoice in self.repo.list_purchase_candidates(ksef_number)
            if _identity_matches(invoice, context_nip, ksef_number)
        ]
        if len(matches) != 1:
            return None
        return matches[0]

    def _keep_original(
        self,
        existing: KSeFSourceDocumentORM,
        digest: str,
        invoice_id: UUID | None,
    ) -> str:
        if existing.xml_sha256 != digest:
            logger.warning(
                "KSeF source hash conflict ksef=%s kept=%s incoming=%s",
                existing.ksef_number,
                existing.xml_sha256,
                digest,
            )
            return "conflict"
        if invoice_id is None or existing.invoice_id is not None:
            return "exists"
        try:
            with self.session.begin_nested():
                existing.invoice_id = invoice_id
                self.session.flush()
        except IntegrityError:
            self.session.expire(existing)
            return "exists"
        return "linked"

    def record_failure(self, *, context_nip: str, ksef_number: str, code: str) -> None:
        nip = normalize_nip(context_nip)
        number = (ksef_number or "").strip()
        if not nip or not number:
            return
        now = datetime.now(UTC)
        safe_code = (code or "error")[:32]
        try:
            with self.session.begin_nested():
                existing = self.session.get(KSeFSourceFetchAttemptORM, (nip, number))
                if existing is None:
                    self.session.add(
                        KSeFSourceFetchAttemptORM(
                            context_nip=nip,
                            ksef_number=number,
                            attempts=1,
                            last_error=safe_code,
                            last_attempt_at=now,
                        )
                    )
                else:
                    existing.attempts = int(existing.attempts or 0) + 1
                    existing.last_error = safe_code
                    existing.last_attempt_at = now
                self.session.flush()
        except IntegrityError:
            logger.info("KSeF source failure counter skipped ksef=%s", number)

    def coverage(self, context_nip: str) -> dict[str, int]:
        nip = normalize_nip(context_nip)
        if not nip:
            return {
                "archived": 0,
                "missing": 0,
                "unresolved_failures": 0,
                "excluded_identity": 0,
            }
        return self.repo.coverage(nip)

    def backfill_missing(
        self,
        *,
        context_nip: str,
        download_xml: Callable[[str], bytes],
        limit: int = 20,
    ) -> dict:
        """Dociąga brakujące XML-e już widocznych zakupów. Nie importuje księgowości."""
        nip = normalize_nip(context_nip)
        bounded = max(1, min(int(limit), MAX_BACKFILL_LIMIT))
        result = {
            "requested": bounded,
            "stored": 0,
            "linked": 0,
            "exists": 0,
            "conflict": 0,
            "rejected": 0,
            "unlinked": 0,
            "errors": 0,
            "excluded_identity": 0,
            "unresolved_failures": 0,
            "rate_limited": False,
            "retry_after_seconds": None,
        }
        if not nip:
            result["rejected"] = 1
            return result
        coverage = self.coverage(nip)
        result["excluded_identity"] = coverage["excluded_identity"]
        result["unresolved_failures"] = coverage["unresolved_failures"]

        rows = self.repo.list_missing_for_backfill(context_nip=nip, limit=bounded)
        for invoice in rows:
            number = (invoice.ksef_reference_number or "").strip()
            if not _identity_matches(invoice, nip, number):
                result["excluded_identity"] += 1
                continue
            try:
                payload = download_xml(number)
            except KSeFRateLimitDeferredError as exc:
                result["rate_limited"] = True
                result["retry_after_seconds"] = exc.retry_after_seconds
                break
            except KSeFClientError:
                result["errors"] += 1
                self.record_failure(
                    context_nip=nip, ksef_number=number, code="client_error"
                )
                logger.info("KSeF source backfill error ksef=%s", number)
                continue
            except Exception:
                result["errors"] += 1
                self.record_failure(context_nip=nip, ksef_number=number, code="error")
                logger.info("KSeF source backfill failed ksef=%s", number)
                continue
            outcome = self.archive(
                context_nip=nip,
                ksef_number=number,
                xml_bytes=payload,
                source="backfill",
                invoice_id=invoice.id,
            )
            if outcome in {"rejected", "conflict", "unlinked"}:
                self.record_failure(context_nip=nip, ksef_number=number, code=outcome)
            if outcome in result:
                result[outcome] += 1
            else:
                result["errors"] += 1
        result["unresolved_failures"] = self.coverage(nip)["unresolved_failures"]
        return result


def _buyer_nip(invoice: InvoiceORM) -> str:
    snap = invoice.buyer_snapshot_json or {}
    if not isinstance(snap, dict):
        return ""
    return str(snap.get("nip") or "")


def _identity_matches(invoice: InvoiceORM, context_nip: str, ksef_number: str) -> bool:
    if invoice.direction != "purchase":
        return False
    if (invoice.ksef_reference_number or "").strip() != ksef_number:
        return False
    return normalize_nip(_buyer_nip(invoice)) == context_nip
