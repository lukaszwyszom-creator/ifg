from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.persistence.models.invoice import InvoiceORM
from app.persistence.models.ksef_source_document import KSeFSourceDocumentORM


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

    def find_invoice_id_by_ksef_number(self, ksef_number: str) -> UUID | None:
        stmt = (
            select(InvoiceORM.id)
            .where(
                InvoiceORM.direction == "purchase",
                InvoiceORM.ksef_reference_number == ksef_number,
            )
            .limit(1)
        )
        return self.session.execute(stmt).scalar_one_or_none()

    def list_purchase_invoices_missing_source(
        self, *, context_nip: str, limit: int
    ) -> list[InvoiceORM]:
        archived = select(KSeFSourceDocumentORM.ksef_number).where(
            KSeFSourceDocumentORM.context_nip == context_nip
        )
        stmt = (
            select(InvoiceORM)
            .where(
                InvoiceORM.direction == "purchase",
                InvoiceORM.ksef_reference_number.is_not(None),
                InvoiceORM.ksef_reference_number.notin_(archived),
            )
            .order_by(InvoiceORM.created_at.asc())
            .limit(limit)
        )
        return list(self.session.execute(stmt).scalars())
