"""E-mail podsumowujący sesję synchronizacji zakupów KSeF."""
from __future__ import annotations

import html
import logging
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from email.utils import make_msgid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.domain.enums import KSeFOperationType, KSeFSeverity
from app.integrations.email.smtp_client import SmtpConfig, SmtpSendError, send_email
from app.persistence.models.invoice import InvoiceORM
from app.persistence.models.purchase_sync_notification import PurchaseSyncNotificationORM
from app.persistence.repositories.purchase_sync_notification_repository import (
    PurchaseSyncNotificationRepository,
)
from app.services.ksef_purchase_sync_audit import PurchaseSyncAudit
from app.services.ksef_transmission_journal_service import KSeFTransmissionJournalService
from app.services.purchase_email_payment_fields import (
    PurchasePaymentFields,
    build_payment_fields,
    format_copy_amount,
    format_display_date,
    summarize_items,
)
from app.services.purchase_email_payment_render import (
    render_message_invoices_html,
    render_message_invoices_plain,
    wrap_email_html,
)
from app.services.purchase_notification_pool import load_purchase_notification_pool
from app.services.purchase_sync_notify_config import (
    infer_session_slot_label,
    is_effective_delivery_status,
    notification_idempotency_key,
    notification_mode,
    parse_notify_recipients,
    retry_delay_seconds,
    should_queue_purchase_notification,
)

logger = logging.getLogger(__name__)

_EMAIL_SUBJECT = "IFG — nowe faktury zakupowe z KSeF"

# Controlled one-shot backfill (GWO-IFG-SYNC-COMPLETENESS-FIX-AND-NOTIFICATION-BACKFILL-2026-09-12)
BACKFILL_CORRELATION_ID = UUID("a11c0ffe-2026-0912-b001-000000000001")
BACKFILL_IDEMPOTENCY_SCOPE = "purchase_sync_notify_backfill"
BACKFILL_IDEMPOTENCY_KEY = "missed-since-2026-09-01T14:00-to-2026-09-12T08:00"
BACKFILL_EMAIL_SUBJECT = (
    "Zaległe powiadomienie — faktury zakupowe pobrane od 01.09.2026"
)


class PurchaseSyncEmailNotifier:
    """Kolejka i wysyłka e-maili po sesji synchronizacji zakupów."""

    def __init__(
        self,
        session: Session,
        *,
        journal_service: KSeFTransmissionJournalService | None = None,
        notification_repository: PurchaseSyncNotificationRepository | None = None,
    ) -> None:
        self.session = session
        self._journal = journal_service
        self._repo = notification_repository or PurchaseSyncNotificationRepository(session)

    def maybe_enqueue_after_sync(
        self,
        *,
        correlation_id: UUID,
        operation_type: KSeFOperationType,
        audit: PurchaseSyncAudit,
        started_at: datetime,
        finished_at: datetime,
        dry_run: bool = False,
    ) -> PurchaseSyncNotificationORM | None:
        """TRIGGERED: batch z faktur sesji. SWEEP: jeden snapshot poolu tylko po udanym auto."""
        if notification_mode(getattr(settings, "purchase_notification_mode", None)) == "SWEEP":
            return self._sweep_after_auto_success(
                correlation_id=correlation_id,
                operation_type=operation_type,
                audit=audit,
                started_at=started_at,
                finished_at=finished_at,
                dry_run=dry_run,
            )
        return self._enqueue_triggered_session(
            correlation_id=correlation_id,
            operation_type=operation_type,
            audit=audit,
            started_at=started_at,
            finished_at=finished_at,
            dry_run=dry_run,
        )

    def _enqueue_triggered_session(
        self,
        *,
        correlation_id: UUID,
        operation_type: KSeFOperationType,
        audit: PurchaseSyncAudit,
        started_at: datetime,
        finished_at: datetime,
        dry_run: bool,
    ) -> PurchaseSyncNotificationORM | None:
        invoice_ids = [str(inv_id) for inv_id in audit.saved_invoice_ids]
        if not should_queue_purchase_notification(
            enabled=self._is_enabled(),
            operation_type=operation_type,
            dry_run=dry_run,
            sync_incomplete=audit.is_sync_incomplete(),
            saved=audit.saved,
            invoice_ids=invoice_ids,
        ):
            return None

        existing = self._repo.get_by_correlation_id(correlation_id)
        if existing is not None:
            return None

        blocked = self._repo.blocking_invoice_ids()
        fresh_ids = [inv_id for inv_id in invoice_ids if inv_id not in blocked]
        if not fresh_ids:
            return None
        idempotency_key = notification_idempotency_key(fresh_ids)
        if self._repo.get_by_idempotency_key(idempotency_key) is not None:
            return None

        recipients = self._resolve_recipients()
        if not recipients:
            logger.warning(
                "PURCHASE_SYNC_NOTIFY_ENABLED bez poprawnych odbiorców — pomijam kolejkę."
            )
            return None

        return self._insert_queued_batch(
            correlation_id=correlation_id,
            invoice_ids=fresh_ids,
            idempotency_key=idempotency_key,
            started_at=started_at,
            finished_at=finished_at,
            recipients=recipients,
            skipped_duplicates=audit.skipped_existing,
            errors_count=audit.skipped_invalid + audit.skipped_error,
        )

    def _sweep_after_auto_success(
        self,
        *,
        correlation_id: UUID,
        operation_type: KSeFOperationType,
        audit: PurchaseSyncAudit,
        started_at: datetime,
        finished_at: datetime,
        dry_run: bool,
    ) -> PurchaseSyncNotificationORM | None:
        """Snapshot poolu. Faktura zatwierdzona po odczycie czeka na następny slot."""
        if dry_run or audit.is_sync_incomplete() or operation_type != KSeFOperationType.PURCHASE_SYNC_AUTO:
            return None
        if not self._is_enabled():
            return None
        if self._repo.get_by_correlation_id(correlation_id) is not None:
            return None
        pool = load_purchase_notification_pool(self.session)
        inflight = self._repo.blocking_invoice_ids()
        fresh_ids = [invoice_id for invoice_id in pool.invoice_ids if invoice_id not in inflight]
        if not fresh_ids:
            return None
        idempotency_key = notification_idempotency_key(fresh_ids)
        if self._repo.get_by_idempotency_key(idempotency_key) is not None:
            return None
        recipients = self._resolve_recipients()
        if not recipients:
            logger.warning("PURCHASE_NOTIFICATION_SWEEP bez odbiorców — pomijam kolejkę.")
            return None
        return self._insert_queued_batch(
            correlation_id=correlation_id,
            invoice_ids=fresh_ids,
            idempotency_key=idempotency_key,
            started_at=started_at,
            finished_at=finished_at,
            recipients=recipients,
            skipped_duplicates=0,
            errors_count=0,
        )

    def _insert_queued_batch(
        self,
        *,
        correlation_id: UUID,
        invoice_ids: list[str],
        idempotency_key: str,
        started_at: datetime,
        finished_at: datetime,
        recipients: list[str],
        skipped_duplicates: int,
        errors_count: int,
    ) -> PurchaseSyncNotificationORM | None:
        row = PurchaseSyncNotificationORM(
            id=uuid4(),
            correlation_id=correlation_id,
            status="QUEUED",
            sync_status="SUCCESS",
            started_at=started_at,
            finished_at=finished_at,
            new_invoice_ids=list(invoice_ids),
            invoice_count=len(invoice_ids),
            idempotency_key=idempotency_key,
            gross_sum=self._compute_gross_sum([UUID(item) for item in invoice_ids]),
            skipped_duplicates=skipped_duplicates,
            errors_count=errors_count,
            recipient_email=",".join(recipients),
            max_attempts=settings.purchase_sync_notify_max_attempts,
            attempt_count=0,
        )
        try:
            with self.session.begin_nested():
                self._repo.add(row)
                self.session.flush()
        except IntegrityError:
            return self._repo.get_by_idempotency_key(idempotency_key) or self._repo.get_by_correlation_id(
                correlation_id
            )
        self._log_journal(
            correlation_id,
            event="enqueued",
            recipient_count=len(recipients),
        )
        logger.info(
            "PURCHASE_SYNC_NOTIFY_ENQUEUED correlation_id=%s new_invoices=%d recipients=%d",
            correlation_id,
            len(invoice_ids),
            len(recipients),
        )
        return row

    def process_pending(self, *, limit: int = 5) -> int:
        """Przetwarza kolejkę z atomowym przejęciem rekordów."""
        if not self._is_enabled():
            return 0

        rows = self._repo.claim_processable(limit=limit)
        processed = 0
        for row in rows:
            if row.notification_sent_at is not None or is_effective_delivery_status(row.status):
                continue
            if row.status == "FAILED_PERMANENT":
                continue
            self._send_row(row)
            processed += 1
        return processed

    def _send_row(self, row: PurchaseSyncNotificationORM) -> None:
        smtp_config = self._smtp_config()
        attempt_no = self._repo.begin_attempt(row)
        max_attempts = int(row.max_attempts or settings.purchase_sync_notify_max_attempts)

        if smtp_config is None:
            error = "Brak konfiguracji SMTP (SMTP_HOST / SMTP_FROM)."
            outcome = self._repo.mark_retry_or_permanent(row, error)
            self._log_failure(row, attempt_no=attempt_no, max_attempts=max_attempts, error=error, outcome=outcome)
            return

        recipients = parse_notify_recipients(
            recipients_csv=row.recipient_email,
            legacy_email=None,
        )
        if not recipients:
            error = "Brak poprawnych odbiorców w rekordzie kolejki."
            outcome = self._repo.mark_retry_or_permanent(row, error)
            self._log_failure(row, attempt_no=attempt_no, max_attempts=max_attempts, error=error, outcome=outcome)
            return

        invoice_lines = self._load_invoice_lines(row.new_invoice_ids)
        body = self._render_body(row, invoice_lines)
        body_html = self._render_html(row, invoice_lines)
        subject = (
            BACKFILL_EMAIL_SUBJECT
            if row.correlation_id == BACKFILL_CORRELATION_ID
            else _EMAIL_SUBJECT
        )

        try:
            if not isinstance(row.smtp_message_id, str) or not row.smtp_message_id.strip():
                domain = smtp_config.from_addr.split("@", 1)[1] if "@" in smtp_config.from_addr else None
                row.smtp_message_id = make_msgid(domain=domain)
                self.session.flush()
            message_id = send_email(
                config=smtp_config,
                to_addrs=recipients,
                subject=subject,
                body_text=body,
                body_html=body_html,
                message_id=row.smtp_message_id,
            )
        except SmtpSendError as exc:
            error = str(exc)
            outcome = self._repo.mark_retry_or_permanent(row, error)
            self._log_failure(
                row,
                attempt_no=attempt_no,
                max_attempts=max_attempts,
                error=error,
                outcome=outcome,
            )
            logger.warning(
                "PURCHASE_SYNC_NOTIFY_FAILED correlation_id=%s attempt=%d/%d error=%s",
                row.correlation_id,
                attempt_no,
                max_attempts,
                exc,
            )
            return

        self._repo.mark_sent(row, message_id=message_id)
        self._log_journal(
            row.correlation_id,
            event="sent",
            attempt_no=attempt_no,
            max_attempts=max_attempts,
            recipient_count=len(recipients),
            message_id=message_id,
        )
        logger.info(
            "PURCHASE_SYNC_NOTIFY_SENT correlation_id=%s attempt=%d recipients=%d",
            row.correlation_id,
            attempt_no,
            len(recipients),
        )

    def _compute_gross_sum(self, invoice_ids: list[UUID]) -> Decimal:
        if not invoice_ids:
            return Decimal("0")
        invoices = list(
            self.session.execute(select(InvoiceORM).where(InvoiceORM.id.in_(invoice_ids))).scalars()
        )
        total = Decimal("0")
        for inv in invoices:
            if (inv.direction or "").lower() != "purchase":
                continue
            totals = inv.totals_json if isinstance(inv.totals_json, dict) else {}
            try:
                total += Decimal(str(totals.get("total_gross", 0)))
            except Exception:
                continue
        return total.quantize(Decimal("0.01"))

    def _load_invoice_lines(self, raw_ids: list) -> list[PurchasePaymentFields]:
        if not raw_ids:
            return []

        ids: list[UUID] = []
        for raw in raw_ids:
            try:
                ids.append(UUID(str(raw)))
            except ValueError:
                continue
        if not ids:
            return []

        invoices = list(
            self.session.execute(
                select(InvoiceORM)
                .options(selectinload(InvoiceORM.items))
                .where(InvoiceORM.id.in_(ids))
            ).scalars()
        )
        by_id = {inv.id: inv for inv in invoices}
        lines: list[PurchasePaymentFields] = []
        for inv_id in ids:
            inv = by_id.get(inv_id)
            if inv is None:
                continue
            if (inv.direction or "").lower() != "purchase":
                continue
            try:
                lines.append(build_payment_fields(self.session, inv))
            except Exception:
                logger.warning(
                    "purchase email payment fields failed invoice_id=%s",
                    inv_id,
                    exc_info=True,
                )
                seller = inv.seller_snapshot_json if isinstance(inv.seller_snapshot_json, dict) else {}
                totals = inv.totals_json if isinstance(inv.totals_json, dict) else {}
                lines.append(
                    PurchasePaymentFields(
                        seller_name=str(seller.get("name") or "—"),
                        invoice_number=str(inv.number_local or "—"),
                        sale_date=format_display_date(inv.sale_date or inv.issue_date) or "—",
                        item_summary=summarize_items(list(inv.items or [])),
                        gross_copy=format_copy_amount(totals.get("total_gross", 0)),
                        currency=str(inv.currency or "PLN"),
                        due_terms=(),
                        accounts=(),
                        ksef_number=(inv.ksef_reference_number or "").strip(),
                        xml_status="error",
                    )
                )
        return lines

    @staticmethod
    def _format_money(value: object, currency: str) -> str:
        try:
            amount = Decimal(str(value))
        except Exception:
            return f"{value} {currency}"
        formatted = f"{amount:,.2f}".replace(",", " ").replace(".", ",")
        return f"{formatted} {currency}"

    @staticmethod
    def _as_warsaw(value: datetime | None) -> datetime | None:
        if value is None:
            return None
        aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
        try:
            from zoneinfo import ZoneInfo

            return aware.astimezone(ZoneInfo("Europe/Warsaw"))
        except Exception:
            return aware.astimezone()

    @staticmethod
    def _session_hour_label(finished_at: datetime | None) -> str:
        local = PurchaseSyncEmailNotifier._as_warsaw(finished_at)
        slot = infer_session_slot_label(local)
        if slot:
            return slot
        if local is None:
            return "—"
        return local.strftime("%H:%M")

    @staticmethod
    def _zakupki_phrase(invoice_count: int) -> str:
        if invoice_count == 1:
            return "Masz nowe zakupki na fakturę!"
        return f"Masz {invoice_count} nowe zakupki na fakturę!"

    def _greeting_and_footer(
        self,
        row: PurchaseSyncNotificationORM,
        invoice_lines: list[PurchasePaymentFields],
    ) -> tuple[str, str, str]:
        started_local = self._as_warsaw(row.started_at)
        finished_local = self._as_warsaw(row.finished_at)
        started = started_local.strftime("%d.%m.%Y %H:%M") if started_local else "—"
        finished = finished_local.strftime("%d.%m.%Y %H:%M") if finished_local else "—"
        hour_label = self._session_hour_label(row.finished_at)
        invoice_list = render_message_invoices_plain(invoice_lines)
        total_line = self._format_money(row.gross_sum, "PLN")
        if row.correlation_id == BACKFILL_CORRELATION_ID:
            greeting = (
                "Małgosiu!\n\n"
                "To zaległe powiadomienie zbiorcze — faktury zakupowe pobrane z KSeF "
                "od 01.09.2026, które wcześniej nie zostały objęte mailem przez błąd "
                "audytu kompletności (fałszywy SYNC_INCOMPLETE).\n\n"
                f"{self._zakupki_phrase(row.invoice_count)}\n\n"
                "Oto one!\n\n"
                f"{invoice_list}\n"
            )
            session_type = "backfill (jednorazowy)"
        else:
            greeting = (
                "Małgosiu!\n\n"
                f"Synchronizacja zakupów z KSeF o godzinie {hour_label} została zakończona pomyślnie! "
                f"{self._zakupki_phrase(row.invoice_count)}\n\n"
                "Oto one!\n\n"
                f"{invoice_list}\n"
            )
            session_type = "automatyczna"
        technical = (
            "---\n\n"
            f"Typ sesji: {session_type}\n"
            f"Sesja: {hour_label}\n"
            f"Rozpoczęcie: {started}\n"
            f"Zakończenie: {finished}\n"
            f"Status: {row.sync_status}\n"
            f"Liczba nowych faktur: {row.invoice_count}\n"
            f"Pominięte duplikaty: {row.skipped_duplicates}\n"
            f"Błędy: {row.errors_count}\n"
            f"Suma brutto: {total_line}\n\n"
            "Szczegóły znajdują się w Monitorze KSeF.\n"
        )
        return greeting, technical, invoice_list

    def _render_body(
        self,
        row: PurchaseSyncNotificationORM,
        invoice_lines: list[PurchasePaymentFields],
    ) -> str:
        greeting, technical, _invoice_list = self._greeting_and_footer(row, invoice_lines)
        return f"{greeting}\n{technical}"

    def _render_html(
        self,
        row: PurchaseSyncNotificationORM,
        invoice_lines: list[PurchasePaymentFields],
    ) -> str:
        greeting, technical, invoice_list = self._greeting_and_footer(row, invoice_lines)
        intro = greeting[: greeting.rfind(invoice_list)] if invoice_list in greeting else greeting
        greeting_html = (
            '<div style="font-size:14px;line-height:1.4;margin:0 0 16px 0;">'
            + self._html_intro(intro, self._session_hour_label(row.finished_at))
            + "</div>"
        )
        footer_html = (
            '<div style="font-size:13px;line-height:1.4;color:#333333;">'
            + "<br/>".join(html.escape(technical).split("\n"))
            + "</div>"
        )
        return wrap_email_html(
            greeting_html=greeting_html,
            invoices_html=render_message_invoices_html(invoice_lines),
            footer_html=footer_html,
        )

    @staticmethod
    def _html_intro(intro: str, hour_label: str) -> str:
        escaped = html.escape(intro)
        lines = escaped.split("\n")
        if lines and lines[0] == "Małgosiu!":
            lines[0] = "<strong>Małgosiu!</strong>"
        rendered = "<br/>".join(lines)
        hour = html.escape(hour_label)
        if hour and hour != "—" and hour in rendered:
            rendered = rendered.replace(hour, f"<strong>{hour}</strong>", 1)
        return rendered

    def _log_failure(
        self,
        row: PurchaseSyncNotificationORM,
        *,
        attempt_no: int,
        max_attempts: int,
        error: str,
        outcome: str,
    ) -> None:
        if outcome == "FAILED_PERMANENT":
            self._log_journal(
                row.correlation_id,
                event="permanent_failure",
                attempt_no=attempt_no,
                max_attempts=max_attempts,
                error=error,
            )
            return

        self._log_journal(
            row.correlation_id,
            event="attempt_failed",
            attempt_no=attempt_no,
            max_attempts=max_attempts,
            error=error,
        )
        delay = retry_delay_seconds(attempt_no)
        if delay > 0:
            self._log_journal(
                row.correlation_id,
                event="retry_scheduled",
                attempt_no=attempt_no,
                max_attempts=max_attempts,
                retry_after_seconds=delay,
            )

    def _log_journal(
        self,
        correlation_id: UUID,
        *,
        event: str,
        attempt_no: int | None = None,
        max_attempts: int | None = None,
        recipient_count: int | None = None,
        error: str | None = None,
        retry_after_seconds: int | None = None,
        message_id: str | None = None,
    ) -> None:
        if self._journal is None:
            return

        if event == "enqueued":
            status = "email_enqueued"
            description = "Powiadomienie e-mail zakolejkowane."
            severity = KSeFSeverity.INFO
        elif event == "sent":
            status = "email_smtp_accepted"
            description = "SMTP przyjął powiadomienie. Dostarczenie do skrzynki nie jest potwierdzone."
            severity = KSeFSeverity.SUCCESS
        elif event == "attempt_failed":
            status = "email_attempt_failed"
            description = f"Powiadomienie e-mail: próba {attempt_no}/{max_attempts} nieudana."
            severity = KSeFSeverity.WARNING
        elif event == "retry_scheduled":
            status = "email_retry_scheduled"
            description = f"Powiadomienie e-mail: ponowienie za {retry_after_seconds}s."
            severity = KSeFSeverity.INFO
        elif event == "permanent_failure":
            status = "email_failed_permanent"
            description = f"Powiadomienie e-mail nie zostało wysłane po {max_attempts} próbach."
            severity = KSeFSeverity.WARNING
        else:
            status = "email_failed"
            description = "Powiadomienie e-mail nie zostało wysłane."
            severity = KSeFSeverity.WARNING

        metadata: dict = {"source": "purchase_sync_notify"}
        if attempt_no is not None and max_attempts is not None:
            metadata["attempt"] = attempt_no
            metadata["max_attempts"] = max_attempts
        if recipient_count is not None:
            metadata["recipient_count"] = recipient_count
        if event == "sent":
            metadata["delivery_status"] = "SMTP_ACCEPTED"
            if message_id:
                metadata["smtp_message_id"] = message_id
        if retry_after_seconds is not None:
            metadata["retry_after"] = retry_after_seconds

        self._journal.log_event(
            operation_type=KSeFOperationType.PURCHASE_SYNC_EMAIL,
            severity=severity,
            status=status,
            short_description=description,
            correlation_id=correlation_id,
            attempt_no=attempt_no,
            error_message=error[:512] if error else None,
            metadata_json=metadata,
        )

    @staticmethod
    def _resolve_recipients() -> list[str]:
        return parse_notify_recipients(
            recipients_csv=settings.purchase_sync_notify_recipients,
            legacy_email=settings.purchase_sync_notify_email,
        )

    @staticmethod
    def _is_enabled() -> bool:
        return bool(settings.purchase_sync_notify_enabled)

    @staticmethod
    def _smtp_config() -> SmtpConfig | None:
        host = (settings.smtp_host or "").strip()
        from_addr = (settings.smtp_from or "").strip()
        if not host or not from_addr:
            return None
        return SmtpConfig(
            host=host,
            port=settings.smtp_port,
            user=(settings.smtp_user or "").strip() or None,
            password=(settings.smtp_password or "").strip() or None,
            from_addr=from_addr,
            use_tls=settings.smtp_use_tls,
        )
