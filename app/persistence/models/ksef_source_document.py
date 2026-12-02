import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, LargeBinary, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.base import Base


class KSeFSourceDocumentORM(Base):
    """Niezmienione bajty XML faktury zakupowej pobrane z autoryzowanego API KSeF.

    To nie jest XML wysłany przez IFG (ten zostaje w transmissions.xml_content).
    """

    __tablename__ = "ksef_source_documents"
    __table_args__ = (
        UniqueConstraint(
            "context_nip", "ksef_number", name="uq_ksef_source_documents_nip_number"
        ),
        UniqueConstraint("invoice_id", name="uq_ksef_source_documents_invoice_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("invoices.id", ondelete="SET NULL"),
        nullable=True,
    )
    context_nip: Mapped[str] = mapped_column(String(10), nullable=False)
    ksef_number: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    xml_content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    xml_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    schema_version: Mapped[str] = mapped_column(String(32), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
