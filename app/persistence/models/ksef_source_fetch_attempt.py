from datetime import datetime

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.base import Base


class KSeFSourceFetchAttemptORM(Base):
    """Licznik nieudanych dociągań XML. Bez treści faktury i bez danych stron."""

    __tablename__ = "ksef_source_fetch_attempts"

    context_nip: Mapped[str] = mapped_column(String(10), primary_key=True)
    ksef_number: Mapped[str] = mapped_column(String(64), primary_key=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str] = mapped_column(String(32), nullable=False)
    last_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
