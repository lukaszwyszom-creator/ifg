"""Spójność powiadomień auto/manual, idempotencja i semantyka SMTP_ACCEPTED."""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.persistence.base import Base

from app.domain.enums import KSeFOperationType
from app.integrations.email.smtp_client import SmtpConfig, send_email
from app.persistence.models.purchase_sync_notification import PurchaseSyncNotificationORM
from app.services.ksef_purchase_sync_audit import PurchaseSyncAudit
from app.services.purchase_sync_email_notifier import PurchaseSyncEmailNotifier
from app.services.purchase_sync_notify_config import (
    notification_idempotency_key,
    present_delivery_status,
)
from tests.unit.test_purchase_sync_email_notification import (
    _insert_purchase_invoice,
    _make_audit,
    _settings_mock,
)


@pytest.fixture()
def db_session() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def _enqueue(db_session: Session, *, operation, inv_id, correlation_id=None, dry_run=False, incomplete=False):
    notifier = PurchaseSyncEmailNotifier(db_session)
    audit = _make_audit(saved_ids=[inv_id] if inv_id else [])
    if incomplete:
        audit.incomplete = True
    return notifier.maybe_enqueue_after_sync(
        correlation_id=correlation_id or uuid.uuid4(),
        operation_type=operation,
        audit=audit,
        started_at=datetime.now(UTC),
        finished_at=datetime.now(UTC),
        dry_run=dry_run,
    )


@patch("app.services.purchase_sync_email_notifier.settings", new_callable=lambda: _settings_mock())
def test_auto_sync_saved_one_enqueues_one_batch(mock_settings, db_session: Session) -> None:
    inv_id = _insert_purchase_invoice(db_session, number="AUTO-1")
    row = _enqueue(db_session, operation=KSeFOperationType.PURCHASE_SYNC_AUTO, inv_id=inv_id)
    assert row is not None
    assert row.status == "QUEUED"
    assert present_delivery_status(row.status) == "QUEUED"
    assert db_session.execute(select(PurchaseSyncNotificationORM)).scalars().all().__len__() == 1


@patch("app.services.purchase_sync_email_notifier.settings", new_callable=lambda: _settings_mock())
def test_manual_sync_saved_one_enqueues_one_batch(mock_settings, db_session: Session) -> None:
    inv_id = _insert_purchase_invoice(db_session, number="MAN-1")
    row = _enqueue(db_session, operation=KSeFOperationType.PURCHASE_SYNC_MANUAL, inv_id=inv_id)
    assert row is not None
    assert row.invoice_count == 1
    assert row.idempotency_key == notification_idempotency_key([str(inv_id)])


@patch("app.services.purchase_sync_email_notifier.settings", new_callable=lambda: _settings_mock())
def test_manual_sync_saved_zero_does_not_enqueue(mock_settings, db_session: Session) -> None:
    audit = PurchaseSyncAudit(nip="9670402857", date_from=date(2026, 12, 9), date_to=date(2026, 12, 9))
    audit.saved = 0
    row = PurchaseSyncEmailNotifier(db_session).maybe_enqueue_after_sync(
        correlation_id=uuid.uuid4(),
        operation_type=KSeFOperationType.PURCHASE_SYNC_MANUAL,
        audit=audit,
        started_at=datetime.now(UTC),
        finished_at=datetime.now(UTC),
    )
    assert row is None


@patch("app.services.purchase_sync_email_notifier.settings", new_callable=lambda: _settings_mock())
@pytest.mark.parametrize(
    "operation",
    [
        KSeFOperationType.PURCHASE_INVOICE_FETCH,
        KSeFOperationType.PURCHASE_METADATA_FETCH,
        KSeFOperationType.UPO_DOWNLOAD,
    ],
)
def test_archive_and_pdf_operations_do_not_enqueue(mock_settings, db_session: Session, operation) -> None:
    inv_id = _insert_purchase_invoice(db_session, number=f"ARCH-{operation.value}")
    assert _enqueue(db_session, operation=operation, inv_id=inv_id) is None


@patch("app.services.purchase_sync_email_notifier.settings", new_callable=lambda: _settings_mock())
def test_dry_run_does_not_enqueue(mock_settings, db_session: Session) -> None:
    inv_id = _insert_purchase_invoice(db_session, number="DRY-1")
    assert (
        _enqueue(
            db_session,
            operation=KSeFOperationType.PURCHASE_SYNC_MANUAL,
            inv_id=inv_id,
            dry_run=True,
        )
        is None
    )


@patch("app.services.purchase_sync_email_notifier.settings", new_callable=lambda: _settings_mock())
def test_repeat_same_invoices_across_triggers_does_not_duplicate(mock_settings, db_session: Session) -> None:
    inv_id = _insert_purchase_invoice(db_session, number="SAME-1")
    first = _enqueue(db_session, operation=KSeFOperationType.PURCHASE_SYNC_AUTO, inv_id=inv_id)
    second = _enqueue(db_session, operation=KSeFOperationType.PURCHASE_SYNC_MANUAL, inv_id=inv_id)
    same_correlation = PurchaseSyncEmailNotifier(db_session).maybe_enqueue_after_sync(
        correlation_id=first.correlation_id,
        operation_type=KSeFOperationType.PURCHASE_SYNC_MANUAL,
        audit=_make_audit(saved_ids=[inv_id]),
        started_at=datetime.now(UTC),
        finished_at=datetime.now(UTC),
    )
    assert first is not None
    assert second is None
    assert same_correlation is None
    rows = db_session.execute(select(PurchaseSyncNotificationORM)).scalars().all()
    assert len(rows) == 1
    assert notification_idempotency_key([str(inv_id)]) == first.idempotency_key


@patch("app.services.purchase_sync_email_notifier.settings", new_callable=lambda: _settings_mock())
def test_real_incomplete_does_not_enqueue_manual(mock_settings, db_session: Session) -> None:
    inv_id = _insert_purchase_invoice(db_session, number="INC-1")
    assert (
        _enqueue(
            db_session,
            operation=KSeFOperationType.PURCHASE_SYNC_MANUAL,
            inv_id=inv_id,
            incomplete=True,
        )
        is None
    )


@patch("app.services.purchase_sync_email_notifier.settings", new_callable=lambda: _settings_mock())
@patch("app.services.purchase_sync_email_notifier.send_email", return_value="<msgid@test>")
def test_message_id_stored_and_accept_is_not_delivery_confirmed(mock_send, mock_settings, db_session: Session) -> None:
    inv_id = _insert_purchase_invoice(db_session, number="MID-1")
    row = _enqueue(db_session, operation=KSeFOperationType.PURCHASE_SYNC_MANUAL, inv_id=inv_id)
    db_session.commit()
    PurchaseSyncEmailNotifier(db_session).process_pending()
    db_session.commit()
    db_session.refresh(row)
    assert row.status == "SMTP_ACCEPTED"
    assert row.smtp_message_id == "<msgid@test>"
    assert present_delivery_status(row.status) == "SMTP_ACCEPTED"
    assert present_delivery_status("SENT") == "SMTP_ACCEPTED"
    assert row.status != "DELIVERY_CONFIRMED"


@patch("app.services.purchase_sync_email_notifier.settings", new_callable=lambda: _settings_mock())
@patch("app.services.purchase_sync_email_notifier.send_email", return_value=None)
def test_missing_message_id_does_not_crash(mock_send, mock_settings, db_session: Session) -> None:
    legacy = PurchaseSyncNotificationORM(
        id=uuid.uuid4(),
        correlation_id=uuid.uuid4(),
        status="SENT",
        sync_status="SUCCESS",
        new_invoice_ids=[str(uuid.uuid4())],
        invoice_count=1,
        recipient_email="ops@ifg.test",
        notification_sent_at=datetime.now(UTC),
        smtp_message_id=None,
    )
    db_session.add(legacy)
    db_session.commit()
    assert present_delivery_status(legacy.status) == "SMTP_ACCEPTED"
    assert legacy.smtp_message_id is None
    PurchaseSyncEmailNotifier(db_session).process_pending()
    mock_send.assert_not_called()


@patch("app.integrations.email.smtp_client.smtplib.SMTP")
def test_send_email_returns_message_id_without_logging_body(mock_smtp) -> None:
    instance = MagicMock()
    mock_smtp.return_value.__enter__.return_value = instance
    message_id = send_email(
        config=SmtpConfig(
            host="smtp.test",
            port=587,
            user="user",
            password="secret-value",
            from_addr="ifg@test.pl",
            use_tls=True,
        ),
        to_addrs=["ops@test.pl"],
        subject="IFG — nowe faktury zakupowe z KSeF",
        body_text="tajna tresc faktury",
    )
    assert message_id.startswith("<")
    sent = instance.send_message.call_args.args[0]
    assert sent["Message-ID"] == message_id
    assert "secret-value" not in message_id
