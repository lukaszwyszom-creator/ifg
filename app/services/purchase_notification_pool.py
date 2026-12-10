"""Jedyny kontrakt poolu powiadomień zakupowych. Watchdog nie liczy go osobnym SQL."""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.persistence.models.invoice import InvoiceORM
from app.persistence.models.purchase_notification_baseline import PurchaseNotificationBaselineORM
from app.persistence.models.purchase_sync_notification import PurchaseSyncNotificationORM
from app.services.purchase_sync_notify_config import (
    EFFECTIVE_DELIVERY_STATUSES,
    notification_idempotency_key,
    notification_mode,
)

POOL_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class PurchaseNotificationPool:
    invoice_ids: tuple[str, ...]
    oldest_created_at: datetime | None
    checksum: str
    mode: str
    evaluated_at: datetime

    @property
    def pool_count(self) -> int:
        return len(self.invoice_ids)

    def contract(self) -> dict[str, object]:
        """Publiczny JSON. Bez id faktur, numerów KSeF, kwot i kontrahentów."""
        oldest = self.oldest_created_at.isoformat() if self.oldest_created_at else None
        return {
            "schema_version": POOL_SCHEMA_VERSION,
            "pool_count": self.pool_count,
            "checksum": self.checksum,
            "oldest_created_at": oldest,
            "evaluated_at": self.evaluated_at.isoformat(),
            "mode": self.mode,
        }


def successful_payload_invoice_ids(session: Session) -> set[str]:
    """Id ze skutecznych, niepustych payloadów. Czas ostatniego maila nie jest granicą."""
    rows = session.execute(
        select(PurchaseSyncNotificationORM.new_invoice_ids).where(
            PurchaseSyncNotificationORM.status.in_(tuple(EFFECTIVE_DELIVERY_STATUSES)),
            PurchaseSyncNotificationORM.notification_sent_at.is_not(None),
        )
    ).scalars()
    covered: set[str] = set()
    for raw in rows:
        if not isinstance(raw, list) or not raw:
            continue
        for item in raw:
            if item:
                covered.add(str(item))
    return covered


def baseline_invoice_ids(session: Session) -> set[str]:
    rows = session.execute(select(PurchaseNotificationBaselineORM.invoice_id)).scalars()
    return {str(item) for item in rows}


def load_purchase_notification_pool(
    session: Session,
    *,
    mode: str | None = None,
    evaluated_at: datetime | None = None,
) -> PurchaseNotificationPool:
    """Faktury KSeF spoza skutecznego payloadu i spoza baseline."""
    covered = successful_payload_invoice_ids(session)
    baselined = baseline_invoice_ids(session)
    rows = session.execute(
        select(InvoiceORM.id, InvoiceORM.created_at, InvoiceORM.ksef_reference_number).where(
            InvoiceORM.direction == "purchase",
            InvoiceORM.import_batch_id.is_(None),
            InvoiceORM.ksef_reference_number.is_not(None),
        )
    ).all()
    eligible: list[tuple[datetime, str]] = []
    for invoice_id, created_at, ksef_reference in rows:
        if not str(ksef_reference or "").strip():
            continue
        token = str(invoice_id)
        if token in covered or token in baselined:
            continue
        stamp = created_at or datetime.min.replace(tzinfo=UTC)
        eligible.append((stamp, token))
    eligible.sort(key=lambda item: (item[0], item[1]))
    invoice_ids = tuple(token for _, token in eligible)
    oldest = eligible[0][0] if eligible else None
    return PurchaseNotificationPool(
        invoice_ids=invoice_ids,
        oldest_created_at=oldest,
        checksum=notification_idempotency_key(list(invoice_ids)),
        mode=notification_mode(mode),
        evaluated_at=evaluated_at or datetime.now(UTC),
    )


def main() -> None:
    from app.persistence.db import session_scope

    with session_scope() as session:
        payload = load_purchase_notification_pool(session).contract()
    json.dump(payload, sys.stdout, ensure_ascii=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
