"""Pomocnicze funkcje konfiguracji powiadomień e-mail sync zakupów KSeF."""
from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

from app.domain.enums import KSeFOperationType

# Auto i ręczny sync zakupów korzystają z tej samej kolejki. Archiwizacja XML/PDF,
# render i techniczny backfill źródła nie są na tej liście.
QUEUEABLE_PURCHASE_SYNC_OPERATIONS = frozenset(
    {
        KSeFOperationType.PURCHASE_SYNC_AUTO,
        KSeFOperationType.PURCHASE_SYNC_MANUAL,
    }
)

# Historyczne SENT = techniczne przyjęcie SMTP, nie potwierdzenie skrzynki.
EFFECTIVE_DELIVERY_STATUSES = frozenset({"SENT", "SMTP_ACCEPTED"})
QUEUED_DELIVERY_STATUSES = frozenset({"PENDING", "QUEUED"})
# Wiersze, które rezerwują faktury i blokują drugi batch o tym samym zbiorze.
BLOCKING_NOTIFICATION_STATUSES = frozenset(
    {
        "PENDING",
        "QUEUED",
        "FAILED",
        "FAILED_PERMANENT",
        "SENT",
        "SMTP_ACCEPTED",
    }
)

# Sekundy do następnej próby po nieudanej próbie N (indeks = attempt_count po fail).
RETRY_BACKOFF_SECONDS: tuple[int, ...] = (
    0,
    5 * 60,
    15 * 60,
    30 * 60,
    60 * 60,
)


def parse_notify_recipients(
    *,
    recipients_csv: str | None,
    legacy_email: str | None,
) -> list[str]:
    """Parsuje CSV odbiorców z fallbackiem do starej zmiennej."""
    raw = (recipients_csv or "").strip()
    if not raw:
        raw = (legacy_email or "").strip()
    if not raw:
        return []
    seen: set[str] = set()
    result: list[str] = []
    for part in raw.split(","):
        addr = part.strip()
        if not addr or "@" not in addr:
            continue
        key = addr.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(addr)
    return result


def compute_next_attempt_at(*, attempt_count: int, now: datetime | None = None) -> datetime | None:
    """Zwraca czas następnej próby lub None gdy limit wyczerpany."""
    if attempt_count >= len(RETRY_BACKOFF_SECONDS):
        return None
    delay = RETRY_BACKOFF_SECONDS[attempt_count]
    base = now or datetime.now(UTC)
    if delay <= 0:
        return base
    return base + timedelta(seconds=delay)


def present_delivery_status(status: str | None) -> str | None:
    """Mapuje status techniczny na semantykę dostarczenia.

    SENT i SMTP_ACCEPTED oznaczają przyjęcie przez SMTP. DELIVERY_CONFIRMED
    nie jest wyliczane z samego braku wyjątku SMTP.
    """
    if status is None:
        return None
    if status in EFFECTIVE_DELIVERY_STATUSES:
        return "SMTP_ACCEPTED"
    if status in QUEUED_DELIVERY_STATUSES:
        return "QUEUED"
    if status in {"FAILED", "FAILED_PERMANENT"}:
        return "FAILED"
    return status


def is_effective_delivery_status(status: str | None) -> bool:
    return status in EFFECTIVE_DELIVERY_STATUSES


def notification_mode(raw: str | None = None) -> str:
    """Domyślnie TRIGGERED. Tylko jawne SWEEP zmienia ścieżkę. Literówka nie aktywuje sweepu."""
    if raw is None:
        from app.core.config import settings

        raw = getattr(settings, "purchase_notification_mode", "TRIGGERED")
    if not isinstance(raw, str):
        return "TRIGGERED"
    return "SWEEP" if raw.strip().upper() == "SWEEP" else "TRIGGERED"


def notification_idempotency_key(invoice_ids: list[str]) -> str:
    """Klucz zbioru faktur. Nie zawiera typu triggera (auto/manual)."""
    joined = "\n".join(sorted({str(item) for item in invoice_ids if str(item)}))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def should_queue_purchase_notification(
    *,
    enabled: bool,
    operation_type: KSeFOperationType | str,
    dry_run: bool,
    sync_incomplete: bool,
    saved: int,
    invoice_ids: list[str],
) -> bool:
    if not enabled or dry_run:
        return False
    if operation_type not in QUEUEABLE_PURCHASE_SYNC_OPERATIONS:
        return False
    if sync_incomplete:
        return False
    if saved <= 0 or not invoice_ids:
        return False
    return True


def retry_delay_seconds(attempt_count: int) -> int:
    """Opóźnienie przed kolejną próbą po attempt_count nieudanych próbach."""
    if attempt_count < 0 or attempt_count >= len(RETRY_BACKOFF_SECONDS):
        return 0
    return RETRY_BACKOFF_SECONDS[attempt_count]


def infer_session_slot_label(finished_at: datetime | None) -> str | None:
    """Rozpoznaje slot 08:00 / 14:00 / 20:00 na podstawie czasu zakończenia (Europe/Warsaw)."""
    if finished_at is None:
        return None
    try:
        from zoneinfo import ZoneInfo

        local = finished_at.astimezone(ZoneInfo("Europe/Warsaw"))
    except Exception:
        local = finished_at.astimezone()
    hour = local.hour
    minute = local.minute
    if hour == 8 and minute < 30:
        return "08:00"
    if hour == 14 and minute < 30:
        return "14:00"
    if hour == 20 and minute < 30:
        return "20:00"
    return None
