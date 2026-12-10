"""Parse payment/due-date strings from parish spreadsheets."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from app.services.batch_import.excel_reader import excel_serial_to_date


@dataclass(frozen=True)
class PaymentTermsResult:
    payment_method: str | None  # cash|transfer|None
    due_date: date | None
    needs_input: bool
    message: str | None = None


_DAYS_RE = re.compile(
    r"(?P<days>\d+)\s*(?:dni|dzie[nń]|day|days)?",
    re.IGNORECASE,
)
_CASH_RE = re.compile(
    r"(got[oó]wka|cash|fv[\s\-–—]*got[oó]wka)",
    re.IGNORECASE,
)
_TRANSFER_HINT = re.compile(r"(przelew|transfer)", re.IGNORECASE)
_NEEDS_INPUT = re.compile(
    r"(wg\s*umowy|wed[lł]ug\s*umowy|do\s*uzgodnienia|brak|xxx|\?)",
    re.IGNORECASE,
)


def parse_payment_terms(raw: Any, *, issue_date: date) -> PaymentTermsResult:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return PaymentTermsResult(
            payment_method="cash",
            due_date=issue_date,
            needs_input=False,
            message=None,
        )

    # Excel date cell
    as_date = excel_serial_to_date(raw)
    if as_date is not None and not isinstance(raw, (int, float)):
        # Explicit calendar date → keep; assume transfer unless cash marker in str
        return PaymentTermsResult(
            payment_method="transfer",
            due_date=as_date,
            needs_input=False,
        )
    if isinstance(raw, (int, float)) and as_date is not None:
        # Numeric Excel serial treated as date
        return PaymentTermsResult(
            payment_method="transfer",
            due_date=as_date,
            needs_input=False,
        )

    text = str(raw).strip()
    if _NEEDS_INPUT.search(text):
        return PaymentTermsResult(
            payment_method=None,
            due_date=None,
            needs_input=True,
            message="Niejasny termin płatności — wymagane uzupełnienie.",
        )

    if _CASH_RE.search(text):
        return PaymentTermsResult(
            payment_method="cash",
            due_date=issue_date,
            needs_input=False,
        )

    days_match = _DAYS_RE.search(text)
    if days_match:
        days = int(days_match.group("days"))
        if days <= 0 or days > 3650:
            return PaymentTermsResult(
                payment_method=None,
                due_date=None,
                needs_input=True,
                message=f"Nieprawidłowy termin w dniach: {days}.",
            )
        method = "transfer"
        if _CASH_RE.search(text):
            method = "cash"
        elif not _TRANSFER_HINT.search(text):
            method = "transfer"
        return PaymentTermsResult(
            payment_method=method,
            due_date=issue_date + timedelta(days=days),
            needs_input=False,
        )

    # Try parse as date string
    parsed = excel_serial_to_date(text)
    if parsed is not None:
        return PaymentTermsResult(
            payment_method="transfer",
            due_date=parsed,
            needs_input=False,
        )

    return PaymentTermsResult(
        payment_method=None,
        due_date=None,
        needs_input=True,
        message=f"Nie rozpoznano terminu/formy: '{text}'.",
    )
