from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.persistence.models.invoice import InvoiceORM
from app.persistence.models.ksef_source_document import KSeFSourceDocumentORM
from app.persistence.models.ksef_source_fetch_attempt import KSeFSourceFetchAttemptORM
from app.services.ksef_source_xml import normalize_nip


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
        purchases = list(
            self.session.execute(
                select(InvoiceORM).where(
                    InvoiceORM.direction == "purchase",
                    InvoiceORM.ksef_reference_number.is_not(None),
                )
            ).scalars()
        )
        archived_numbers = set(
            self.session.execute(
                select(KSeFSourceDocumentORM.ksef_number).where(
                    KSeFSourceDocumentORM.context_nip == context_nip
                )
            ).scalars()
        )
        failed = {
            number: attempts
            for number, attempts in self.session.execute(
                select(
                    KSeFSourceFetchAttemptORM.ksef_number,
                    KSeFSourceFetchAttemptORM.attempts,
                ).where(KSeFSourceFetchAttemptORM.context_nip == context_nip)
            )
        }
        missing = 0
        unresolved = 0
        excluded = 0
        for invoice in purchases:
            number = (invoice.ksef_reference_number or "").strip()
            if not number or number in archived_numbers:
                continue
            if normalize_nip(_buyer_nip(invoice)) != context_nip:
                excluded += 1
                continue
            missing += 1
            if failed.get(number, 0) > 0:
                unresolved += 1
        return {
            "archived": len(archived_numbers),
            "missing": missing,
            "unresolved_failures": unresolved,
            "excluded_identity": excluded,
        }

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


def _buyer_nip(invoice: InvoiceORM) -> str:
    snap = invoice.buyer_snapshot_json or {}
    if not isinstance(snap, dict):
        return ""
    return str(snap.get("nip") or "")
