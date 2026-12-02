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
        """stored | linked | exists | conflict | rejected.

        conflict zostawia pierwotne bajty. rejected nie zapisuje (rozmiar, NIP, numer).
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
        linked_invoice = invoice_id or self.repo.find_invoice_id_by_ksef_number(number)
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
                raise
            return self._keep_original(raced, digest, linked_invoice)
        logger.info(
            "KSeF source archived ksef=%s sha256=%s schema=%s source=%s",
            number,
            digest,
            schema,
            source,
        )
        return "stored"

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
        if invoice_id is not None and existing.invoice_id is None:
            existing.invoice_id = invoice_id
            try:
                with self.session.begin_nested():
                    self.session.flush()
            except IntegrityError:
                existing.invoice_id = None
                return "exists"
            return "linked"
        return "exists"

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
            "context_nip": nip,
            "requested": bounded,
            "stored": 0,
            "linked": 0,
            "exists": 0,
            "conflict": 0,
            "rejected": 0,
            "errors": 0,
            "skipped_nip": 0,
            "rate_limited": False,
            "retry_after_seconds": None,
        }
        if not nip:
            result["rejected"] = 1
            return result

        rows = self.repo.list_purchase_invoices_missing_source(
            context_nip=nip, limit=bounded
        )
        for invoice in rows:
            buyer = normalize_nip(_buyer_nip(invoice))
            if buyer and buyer != nip:
                result["skipped_nip"] += 1
                continue
            number = (invoice.ksef_reference_number or "").strip()
            if not number:
                result["rejected"] += 1
                continue
            try:
                payload = download_xml(number)
            except KSeFRateLimitDeferredError as exc:
                result["rate_limited"] = True
                result["retry_after_seconds"] = exc.retry_after_seconds
                break
            except KSeFClientError:
                result["errors"] += 1
                logger.info("KSeF source backfill error ksef=%s", number)
                continue
            except Exception:
                result["errors"] += 1
                logger.info("KSeF source backfill failed ksef=%s", number)
                continue
            outcome = self.archive(
                context_nip=nip,
                ksef_number=number,
                xml_bytes=payload,
                source="backfill",
                invoice_id=invoice.id,
            )
            if outcome in result:
                result[outcome] += 1
            else:
                result["errors"] += 1
        return result


def _buyer_nip(invoice: InvoiceORM) -> str:
    snap = invoice.buyer_snapshot_json or {}
    if not isinstance(snap, dict):
        return ""
    return str(snap.get("nip") or "")
