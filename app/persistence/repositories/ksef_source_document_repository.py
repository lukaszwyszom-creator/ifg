from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.persistence.models.invoice import InvoiceORM
from app.persistence.models.ksef_source_document import KSeFSourceDocumentORM
from app.persistence.models.ksef_source_fetch_attempt import KSeFSourceFetchAttemptORM
from app.services.ksef_source_xml import (
    KSeFSourceXmlError,
    normalize_nip,
    parse_source_xml,
    sha256_hex,
)


def empty_coverage() -> dict[str, int]:
    """archived_rows nie jest zgodą na włączenie wizualizacji."""
    return {
        "eligible": 0,
        "ready": 0,
        "missing": 0,
        "unlinked": 0,
        "ambiguous": 0,
        "invalid": 0,
        "orphan": 0,
        "excluded_identity": 0,
        "unresolved_failures": 0,
        "archived_rows": 0,
        "render_checked": 0,
        "render_failed": 0,
        "render_pending": 0,
    }


class KSeFSourceDocumentRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_by_invoice_id(self, invoice_id: UUID) -> KSeFSourceDocumentORM | None:
        stmt = select(KSeFSourceDocumentORM).where(
            KSeFSourceDocumentORM.invoice_id == invoice_id
        )
        return self.session.execute(stmt).scalar_one_or_none()

    def get_by_context_and_number(
        self, context_nip: str, ksef_number: str
    ) -> KSeFSourceDocumentORM | None:
        stmt = select(KSeFSourceDocumentORM).where(
            KSeFSourceDocumentORM.context_nip == context_nip,
            KSeFSourceDocumentORM.ksef_number == ksef_number,
        )
        return self.session.execute(stmt).scalar_one_or_none()

    def list_purchase_candidates(self, ksef_number: str) -> list[InvoiceORM]:
        """Wszystkie zakupy o tym numerze KSeF. Bez limit 1 i bez obcego kontekstu."""
        number = (ksef_number or "").strip()
        if not number:
            return []
        stmt = select(InvoiceORM).where(
            InvoiceORM.direction == "purchase",
            InvoiceORM.ksef_reference_number == number,
        )
        return list(self.session.execute(stmt).scalars())

    def list_missing_for_backfill(
        self, *, context_nip: str, limit: int
    ) -> list[InvoiceORM]:
        """Braki tego NIP, najpierw nigdy niepróbowane. Obcy NIP nie zajmuje limitu."""
        archived = select(KSeFSourceDocumentORM.ksef_number).where(
            KSeFSourceDocumentORM.context_nip == context_nip
        )
        stmt = (
            select(InvoiceORM)
            .outerjoin(
                KSeFSourceFetchAttemptORM,
                (KSeFSourceFetchAttemptORM.context_nip == context_nip)
                & (
                    KSeFSourceFetchAttemptORM.ksef_number
                    == InvoiceORM.ksef_reference_number
                ),
            )
            .where(
                InvoiceORM.direction == "purchase",
                InvoiceORM.ksef_reference_number.is_not(None),
                InvoiceORM.ksef_reference_number.notin_(archived),
                self._buyer_matches(context_nip),
            )
            .order_by(
                func.coalesce(KSeFSourceFetchAttemptORM.attempts, 0).asc(),
                InvoiceORM.created_at.asc(),
            )
            .limit(limit)
        )
        return list(self.session.execute(stmt).scalars())

    def coverage(self, context_nip: str) -> dict[str, int]:
        counts, _ready = self._classify(context_nip)
        return counts

    def ready_invoice_ids(self, context_nip: str) -> list[UUID]:
        _counts, ready = self._classify(context_nip)
        return ready

    def _classify(self, context_nip: str) -> tuple[dict[str, int], list[UUID]]:
        """Gotowość liczona per faktura, nie per surowy numer w archiwum."""
        counts = empty_coverage()
        purchases = list(
            self.session.execute(
                select(InvoiceORM).where(
                    InvoiceORM.direction == "purchase",
                    InvoiceORM.ksef_reference_number.is_not(None),
                )
            ).scalars()
        )
        rows = list(
            self.session.execute(
                select(KSeFSourceDocumentORM).where(
                    KSeFSourceDocumentORM.context_nip == context_nip
                )
            ).scalars()
        )
        attempts = {
            number: attempts
            for number, attempts in self.session.execute(
                select(
                    KSeFSourceFetchAttemptORM.ksef_number,
                    KSeFSourceFetchAttemptORM.attempts,
                ).where(KSeFSourceFetchAttemptORM.context_nip == context_nip)
            )
        }
        by_number = {row.ksef_number: row for row in rows}
        by_invoice = {row.invoice_id: row for row in rows if row.invoice_id is not None}
        eligible: dict[str, list[InvoiceORM]] = {}
        for invoice in purchases:
            number = (invoice.ksef_reference_number or "").strip()
            if not number:
                continue
            if normalize_nip(_buyer_nip(invoice)) != context_nip:
                counts["excluded_identity"] += 1
                continue
            eligible.setdefault(number, []).append(invoice)

        accounted: set[UUID] = set()
        ready: list[tuple[datetime, UUID]] = []
        for number, group in eligible.items():
            if len(group) != 1:
                counts["ambiguous"] += len(group)
                continue
            invoice = group[0]
            linked = by_invoice.get(invoice.id)
            numbered = by_number.get(number)
            row = linked or numbered
            if row is None:
                counts["missing"] += 1
                if attempts.get(number, 0) > 0:
                    counts["unresolved_failures"] += 1
                continue
            if linked is not None and numbered is not None and linked.id != numbered.id:
                counts["ambiguous"] += 1
                continue
            if row.invoice_id is None:
                counts["unlinked"] += 1
                continue
            if row.invoice_id != invoice.id or row.ksef_number != number:
                counts["ambiguous"] += 1
                continue
            if row.context_nip != context_nip or not _row_xml_is_valid(row):
                counts["invalid"] += 1
                accounted.add(row.id)
                continue
            counts["ready"] += 1
            accounted.add(row.id)
            ready.append((invoice.created_at, invoice.id))

        counts["eligible"] = sum(len(group) for group in eligible.values())
        counts["orphan"] = sum(1 for row in rows if row.id not in accounted)
        counts["archived_rows"] = len(rows)
        counts["render_pending"] = counts["ready"]
        ready.sort(key=lambda item: (item[0], str(item[1])))
        return counts, [invoice_id for _created, invoice_id in ready]

    def _buyer_matches(self, context_nip: str):
        dialect = self.session.get_bind().dialect.name
        if dialect == "postgresql":
            extracted = InvoiceORM.buyer_snapshot_json["nip"].as_string()
        else:
            extracted = func.json_extract(InvoiceORM.buyer_snapshot_json, "$.nip")
        digits = func.replace(
            func.replace(func.coalesce(extracted, ""), "-", ""),
            " ",
            "",
        )
        return digits == context_nip


def _row_xml_is_valid(row: KSeFSourceDocumentORM) -> bool:
    payload = bytes(row.xml_content or b"")
    if sha256_hex(payload) != row.xml_sha256:
        return False
    try:
        parse_source_xml(payload)
    except KSeFSourceXmlError:
        return False
    return True


def _buyer_nip(invoice: InvoiceORM) -> str:
    snap = invoice.buyer_snapshot_json or {}
    if not isinstance(snap, dict):
        return ""
    return str(snap.get("nip") or "")
