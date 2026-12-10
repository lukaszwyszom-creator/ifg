"""Baseline, wspólny pool i uśpiony sweep powiadomień zakupowych."""
from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

if not hasattr(SQLiteTypeCompiler, "visit_JSONB"):
    SQLiteTypeCompiler.visit_JSONB = lambda self, type_, **kw: "JSON"  # type: ignore[attr-defined]
if not hasattr(SQLiteTypeCompiler, "visit_UUID"):
    SQLiteTypeCompiler.visit_UUID = lambda self, type_, **kw: "CHAR(36)"  # type: ignore[attr-defined]

from app.core.config import Settings
from app.domain.enums import KSeFOperationType
from app.persistence.base import Base
from app.persistence.models.invoice import InvoiceORM
from app.persistence.models.purchase_notification_baseline import PurchaseNotificationBaselineORM
from app.persistence.models.purchase_sync_notification import PurchaseSyncNotificationORM
from app.services.ksef_purchase_sync_audit import PurchaseSyncAudit
from app.services.purchase_notification_legacy_baseline import (
    LEGACY_BASELINE_CHECKSUM,
    LEGACY_BASELINE_INVOICE_IDS,
    LEGACY_BASELINE_REASON,
    seed_legacy_baseline,
)
from app.services.purchase_notification_pool import load_purchase_notification_pool
from app.services.purchase_sync_email_notifier import PurchaseSyncEmailNotifier
from app.services.purchase_sync_notify_config import notification_idempotency_key, notification_mode

SEP_22 = uuid.UUID("b6d1b588-0151-4e0c-aee6-0ea080d03b52")
DEC_09 = uuid.UUID("0924c65e-328e-474b-aa98-1ca80c838db7")
SLOT_20 = uuid.UUID("a33aa47e-0028-4e0c-aee6-0ea080d03b52")


def _settings(**kwargs):
    values = {
        "purchase_sync_notify_enabled": True,
        "purchase_sync_notify_recipients": "ops@ifg.test",
        "purchase_sync_notify_email": None,
        "purchase_sync_notify_max_attempts": 5,
        "purchase_notification_mode": "TRIGGERED",
        "smtp_host": "smtp.test",
        "smtp_port": 587,
        "smtp_from": "ifg@test",
        "smtp_user": None,
        "smtp_password": None,
        "smtp_use_tls": True,
    }
    values.update(kwargs)
    from tests.unit.test_purchase_sync_email_notification import _settings_mock

    return _settings_mock(**values)


@pytest.fixture()
def db_session() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    import app.persistence.models  # noqa: F401

    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def _invoice(
    session: Session,
    invoice_id: uuid.UUID,
    *,
    created_at: datetime,
    direction: str = "purchase",
    ksef: str | None = "KSEF-1",
    import_batch_id: uuid.UUID | None = None,
) -> None:
    session.add(
        InvoiceORM(
            id=invoice_id,
            status="accepted",
            payment_status="unpaid",
            seller_snapshot_json={"name": "Sprzedawca"},
            buyer_snapshot_json={"name": "Nabywca"},
            totals_json={"total_gross": "10.00"},
            issue_date=created_at.date(),
            sale_date=created_at.date(),
            payment_method="transfer",
            currency="PLN",
            direction=direction,
            number_local=f"FV/{invoice_id.hex[:8]}",
            ksef_reference_number=ksef,
            import_batch_id=import_batch_id,
            created_at=created_at,
        )
    )
    session.flush()


def _audit(*saved: uuid.UUID, incomplete: bool = False) -> PurchaseSyncAudit:
    audit = PurchaseSyncAudit(nip="9670402857", date_from=date(2026, 9, 1), date_to=date(2026, 12, 11))
    for idx, invoice_id in enumerate(saved):
        audit.record_saved(f"REF-{idx}", invoice_id=invoice_id)
    audit.incomplete = incomplete
    return audit


def _enqueue(session: Session, operation: KSeFOperationType, audit: PurchaseSyncAudit, mode: str = "TRIGGERED"):
    notifier = PurchaseSyncEmailNotifier(session)
    with patch("app.services.purchase_sync_email_notifier.settings", _settings(purchase_notification_mode=mode)):
        return notifier.maybe_enqueue_after_sync(
            correlation_id=uuid.uuid4(),
            operation_type=operation,
            audit=audit,
            started_at=datetime(2026, 12, 11, 7, 0, tzinfo=UTC),
            finished_at=datetime(2026, 12, 11, 7, 1, tzinfo=UTC),
        )


def test_mode_defaults_to_triggered_and_rejects_typos() -> None:
    assert Settings.model_fields["purchase_notification_mode"].default == "TRIGGERED"
    assert notification_mode("TRIGGERED") == "TRIGGERED"
    assert notification_mode("sweep") == "SWEEP"
    assert notification_mode("enabled") == "TRIGGERED"
    assert notification_mode(None) == "TRIGGERED"


def test_baseline_is_exactly_80_unique_and_repeat_is_stable(db_session: Session) -> None:
    assert len(LEGACY_BASELINE_INVOICE_IDS) == 80
    assert len(set(LEGACY_BASELINE_INVOICE_IDS)) == 80
    assert str(SEP_22) not in LEGACY_BASELINE_INVOICE_IDS
    assert str(DEC_09) not in LEGACY_BASELINE_INVOICE_IDS
    checksum = hashlib.sha256("\n".join(sorted(LEGACY_BASELINE_INVOICE_IDS)).encode()).hexdigest()
    assert checksum == LEGACY_BASELINE_CHECKSUM
    assert seed_legacy_baseline(db_session) == 80
    assert seed_legacy_baseline(db_session) == 0
    count = db_session.scalar(select(func.count()).select_from(PurchaseNotificationBaselineORM))
    assert count == 80
    reason = db_session.scalar(select(PurchaseNotificationBaselineORM.reason).limit(1))
    assert reason == LEGACY_BASELINE_REASON


def test_pool_after_baseline_is_the_two_real_misses(db_session: Session) -> None:
    legacy_id = uuid.UUID(LEGACY_BASELINE_INVOICE_IDS[0])
    _invoice(db_session, legacy_id, created_at=datetime(2026, 6, 11, 18, 6, tzinfo=UTC))
    _invoice(db_session, SEP_22, created_at=datetime(2026, 9, 22, 21, 34, 1, tzinfo=UTC))
    _invoice(db_session, DEC_09, created_at=datetime(2026, 12, 9, 8, 53, 39, tzinfo=UTC))
    _invoice(
        db_session,
        uuid.uuid4(),
        created_at=datetime(2026, 12, 9, 9, 0, tzinfo=UTC),
        import_batch_id=uuid.uuid4(),
    )
    _invoice(db_session, uuid.uuid4(), created_at=datetime(2026, 12, 9, 9, 1, tzinfo=UTC), ksef="  ")
    _invoice(db_session, uuid.uuid4(), created_at=datetime(2026, 12, 9, 9, 2, tzinfo=UTC), direction="sale")
    seed_legacy_baseline(db_session)
    pool = load_purchase_notification_pool(db_session, mode="TRIGGERED")
    assert pool.pool_count == 2
    assert set(pool.invoice_ids) == {str(SEP_22), str(DEC_09)}
    assert str(legacy_id) not in pool.invoice_ids
    contract = pool.contract()
    assert set(contract) == {
        "schema_version",
        "pool_count",
        "checksum",
        "oldest_created_at",
        "evaluated_at",
        "mode",
    }
    assert contract["pool_count"] == 2
    assert contract["checksum"] == notification_idempotency_key([str(SEP_22), str(DEC_09)])
    assert contract["mode"] == "TRIGGERED"


def test_triggered_manual_still_enqueues_and_sweep_manual_waits(db_session: Session) -> None:
    invoice_id = uuid.uuid4()
    _invoice(db_session, invoice_id, created_at=datetime(2026, 12, 11, 6, 0, tzinfo=UTC))
    triggered = _enqueue(db_session, KSeFOperationType.PURCHASE_SYNC_MANUAL, _audit(invoice_id), "TRIGGERED")
    assert triggered is not None
    assert triggered.new_invoice_ids == [str(invoice_id)]
    waiting = _enqueue(db_session, KSeFOperationType.PURCHASE_SYNC_MANUAL, _audit(invoice_id), "SWEEP")
    assert waiting is None


def test_sweep_includes_manual_invoice_on_next_auto_success(db_session: Session) -> None:
    invoice_id = uuid.uuid4()
    _invoice(db_session, invoice_id, created_at=datetime(2026, 12, 11, 6, 0, tzinfo=UTC))
    assert _enqueue(db_session, KSeFOperationType.PURCHASE_SYNC_MANUAL, _audit(invoice_id), "SWEEP") is None
    batch = _enqueue(db_session, KSeFOperationType.PURCHASE_SYNC_AUTO, _audit(), "SWEEP")
    assert batch is not None
    assert batch.new_invoice_ids == [str(invoice_id)]
    assert batch.invoice_count == 1


def test_incomplete_or_failed_auto_does_not_sweep(db_session: Session) -> None:
    invoice_id = uuid.uuid4()
    _invoice(db_session, invoice_id, created_at=datetime(2026, 12, 11, 6, 0, tzinfo=UTC))
    assert _enqueue(
        db_session,
        KSeFOperationType.PURCHASE_SYNC_AUTO,
        _audit(invoice_id, incomplete=True),
        "SWEEP",
    ) is None
    assert _enqueue(db_session, KSeFOperationType.PURCHASE_SYNC_AUTO, _audit(invoice_id), "SWEEP") is not None


def test_empty_pool_sends_nothing_and_filled_pool_is_one_batch(db_session: Session) -> None:
    assert _enqueue(db_session, KSeFOperationType.PURCHASE_SYNC_AUTO, _audit(), "SWEEP") is None
    ids = [uuid.uuid4() for _ in range(3)]
    for idx, invoice_id in enumerate(ids):
        _invoice(db_session, invoice_id, created_at=datetime(2026, 12, 11, 6, idx, tzinfo=UTC))
    batch = _enqueue(db_session, KSeFOperationType.PURCHASE_SYNC_AUTO, _audit(), "SWEEP")
    assert batch is not None
    assert batch.invoice_count == 3
    assert batch.new_invoice_ids == [str(item) for item in ids]
    rows = db_session.scalars(select(PurchaseSyncNotificationORM)).all()
    assert len(rows) == 1


def test_second_worker_insert_collides_on_one_batch(db_session: Session) -> None:
    invoice_id = uuid.uuid4()
    _invoice(db_session, invoice_id, created_at=datetime(2026, 12, 11, 6, 0, tzinfo=UTC))
    first = _enqueue(db_session, KSeFOperationType.PURCHASE_SYNC_AUTO, _audit(), "SWEEP")
    notifier = PurchaseSyncEmailNotifier(db_session)
    with (
        patch.object(notifier._repo, "get_by_idempotency_key", return_value=None),
        patch.object(notifier._repo, "get_by_correlation_id", return_value=None),
        patch.object(notifier._repo, "blocking_invoice_ids", return_value=set()),
        patch(
            "app.services.purchase_sync_email_notifier.settings",
            _settings(purchase_notification_mode="SWEEP"),
        ),
    ):
        second = notifier.maybe_enqueue_after_sync(
            correlation_id=uuid.uuid4(),
            operation_type=KSeFOperationType.PURCHASE_SYNC_AUTO,
            audit=_audit(),
            started_at=datetime(2026, 12, 11, 7, 0, tzinfo=UTC),
            finished_at=datetime(2026, 12, 11, 7, 1, tzinfo=UTC),
        )
    assert first is not None
    assert second is None
    assert len(db_session.scalars(select(PurchaseSyncNotificationORM)).all()) == 1


def test_retry_does_not_duplicate(db_session: Session) -> None:
    invoice_id = uuid.uuid4()
    _invoice(db_session, invoice_id, created_at=datetime(2026, 12, 11, 6, 0, tzinfo=UTC))
    first = _enqueue(db_session, KSeFOperationType.PURCHASE_SYNC_AUTO, _audit(), "SWEEP")
    second = _enqueue(db_session, KSeFOperationType.PURCHASE_SYNC_AUTO, _audit(), "SWEEP")
    assert first is not None
    assert second is None
    assert len(db_session.scalars(select(PurchaseSyncNotificationORM)).all()) == 1


def test_later_mail_does_not_hide_older_invoice_and_slot_is_not_resent(db_session: Session) -> None:
    older = uuid.uuid4()
    _invoice(db_session, older, created_at=datetime(2026, 9, 22, 21, 0, tzinfo=UTC))
    _invoice(db_session, SLOT_20, created_at=datetime(2026, 12, 10, 18, 0, tzinfo=UTC))
    db_session.add(
        PurchaseSyncNotificationORM(
            id=uuid.uuid4(),
            correlation_id=uuid.uuid4(),
            status="SENT",
            sync_status="SUCCESS",
            new_invoice_ids=[str(SLOT_20)],
            invoice_count=1,
            idempotency_key=notification_idempotency_key([str(SLOT_20)]),
            gross_sum=Decimal("10.00"),
            recipient_email="ops@ifg.test",
            notification_sent_at=datetime(2026, 12, 10, 19, 0, 13, tzinfo=UTC),
            attempt_count=1,
            max_attempts=5,
        )
    )
    db_session.flush()
    pool = load_purchase_notification_pool(db_session)
    assert pool.invoice_ids == (str(older),)
    batch = _enqueue(db_session, KSeFOperationType.PURCHASE_SYNC_AUTO, _audit(), "SWEEP")
    assert batch is not None
    assert str(SLOT_20) not in batch.new_invoice_ids
    sent = db_session.scalars(
        select(PurchaseSyncNotificationORM).where(PurchaseSyncNotificationORM.status == "SENT")
    ).all()
    assert len(sent) == 1


def test_invoice_committed_after_snapshot_waits(db_session: Session) -> None:
    first = uuid.uuid4()
    _invoice(db_session, first, created_at=datetime(2026, 12, 11, 6, 0, tzinfo=UTC))
    batch = _enqueue(db_session, KSeFOperationType.PURCHASE_SYNC_AUTO, _audit(), "SWEEP")
    late = uuid.uuid4()
    _invoice(db_session, late, created_at=datetime(2026, 12, 11, 6, 5, tzinfo=UTC))
    assert batch is not None
    assert str(late) not in batch.new_invoice_ids
    pool = load_purchase_notification_pool(db_session)
    assert str(late) in pool.invoice_ids
    assert str(first) in pool.invoice_ids


@patch("app.services.purchase_sync_email_notifier.send_email", return_value="<kept@ifg.test>")
@patch("app.services.purchase_sync_email_notifier.settings", new_callable=lambda: _settings())
def test_message_id_is_reused_after_crash(mock_settings, mock_send, db_session: Session) -> None:
    invoice_id = uuid.uuid4()
    _invoice(db_session, invoice_id, created_at=datetime(2026, 12, 11, 6, 0, tzinfo=UTC))
    row = _enqueue(db_session, KSeFOperationType.PURCHASE_SYNC_AUTO, _audit(invoice_id), "TRIGGERED")
    assert row is not None
    row.smtp_message_id = "<kept@ifg.test>"
    db_session.commit()
    PurchaseSyncEmailNotifier(db_session).process_pending()
    assert mock_send.call_args.kwargs["message_id"] == "<kept@ifg.test>"
    assert row.smtp_message_id == "<kept@ifg.test>"
    assert row.status == "SMTP_ACCEPTED"
