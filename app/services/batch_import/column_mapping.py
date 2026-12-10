"""Column mapping profile for parish invoice spreadsheet."""

from __future__ import annotations

import re
from typing import Any

# Logical fields used by the importer
LOGICAL_FIELDS = (
    "locality",
    "contractor_name",
    "quantity",
    "excel_gross",
    "amount_paid",
    "excel_balance",
    "payment_raw",
    "fv_mark",
    "nip",
    "notes",
)

DEFAULT_PROFILE_NAME = "Parafie / tabela faktur"

# Polish header aliases → logical field
_HEADER_ALIASES: dict[str, str] = {
    "miejscowość": "locality",
    "miejscowosc": "locality",
    "miasto": "locality",
    "nazwa parafii": "contractor_name",
    "parafii": "contractor_name",
    "parafia": "contractor_name",
    "kontrahent": "contractor_name",
    "nabywca": "contractor_name",
    "nazwa": "contractor_name",
    "liczba egzemplarzy": "quantity",
    "egzemplarzy": "quantity",
    "ilość": "quantity",
    "ilosc": "quantity",
    "szt": "quantity",
    "kwota brutto": "excel_gross",
    "kwota": "excel_gross",
    "brutto": "excel_gross",
    "wpłata": "amount_paid",
    "wplata": "amount_paid",
    "zapłacono": "amount_paid",
    "zaplacono": "amount_paid",
    "dług": "excel_balance",
    "dlug": "excel_balance",
    "saldo": "excel_balance",
    "termin i forma płatności": "payment_raw",
    "termin i forma platnosci": "payment_raw",
    "termin płatności": "payment_raw",
    "termin platnosci": "payment_raw",
    "termin": "payment_raw",
    "forma płatności": "payment_raw",
    "forma platnosci": "payment_raw",
    "fv": "fv_mark",
    "faktura": "fv_mark",
    "nip": "nip",
    "uwagi": "notes",
    "opis": "notes",
}

# Fallback letter positions for classic "tabela faktur" layout (0-based)
DEFAULT_LETTER_MAP: dict[str, int] = {
    "locality": 0,  # A
    "contractor_name": 1,  # B
    "quantity": 5,  # F
    "excel_gross": 8,  # I
    "amount_paid": 9,  # J
    "excel_balance": 10,  # K
    "payment_raw": 11,  # L
    "fv_mark": 12,  # M
    "nip": 13,  # N
    "notes": 14,  # O
}


def _norm(text: str) -> str:
    t = text.casefold().strip()
    t = t.replace("ł", "l").replace("ą", "a").replace("ę", "e")
    t = t.replace("ó", "o").replace("ś", "s").replace("ć", "c")
    t = t.replace("ń", "n").replace("ź", "z").replace("ż", "z")
    return re.sub(r"\s+", " ", t)


def _header_matches_alias(header_norm: str, alias: str) -> bool:
    """Avoid false positives like header 'C' matching alias 'miasto'."""
    if not header_norm or not alias:
        return False
    if header_norm == alias:
        return True
    # Alias phrase inside header (e.g. 'termin' in 'termin i forma platnosci')
    if len(alias) >= 3 and alias in header_norm:
        return True
    # Header phrase inside alias only for meaningful headers
    if len(header_norm) >= 4 and header_norm in alias:
        return True
    return False


def detect_column_map(headers: list[str]) -> dict[str, str]:
    """Map logical field → actual header name using aliases.

    Falls back to letter positions only for COL_n / blank-like headers.
    """
    result: dict[str, str] = {}
    used_headers: set[str] = set()
    normalized = {_norm(h): h for h in headers}

    for alias, field in _HEADER_ALIASES.items():
        if field in result:
            continue
        for nh, original in normalized.items():
            if original in used_headers:
                continue
            if _header_matches_alias(nh, alias):
                result[field] = original
                used_headers.add(original)
                break

    # Letter fallback for missing fields
    for field, idx in DEFAULT_LETTER_MAP.items():
        if field in result:
            continue
        col_name = f"COL_{idx + 1}"
        if col_name in headers and col_name not in used_headers:
            result[field] = col_name
            used_headers.add(col_name)
            continue
        if idx >= len(headers):
            continue
        candidate = headers[idx]
        if candidate in used_headers:
            continue
        # Only use positional fallback when header looks unnamed / letter placeholder
        cn = _norm(candidate)
        if cn.startswith("col_") or len(cn) <= 1 or cn in {"c", "d", "e", "g", "h"}:
            # Prefer real named header nearby if known alias exists later — skip placeholders
            continue
        result[field] = candidate
        used_headers.add(candidate)

    # Final positional fill for still-missing fields (including placeholders)
    for field, idx in DEFAULT_LETTER_MAP.items():
        if field in result or idx >= len(headers):
            continue
        candidate = headers[idx]
        if candidate in used_headers:
            continue
        result[field] = candidate
        used_headers.add(candidate)

    return result


def default_column_map() -> dict[str, str]:
    """Stable default map using COL_n names (letter layout)."""
    return {field: f"COL_{idx + 1}" for field, idx in DEFAULT_LETTER_MAP.items()}


def extract_mapped(row: dict[str, Any], column_map: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {"_source_row": row.get("_source_row")}
    for field in LOGICAL_FIELDS:
        header = column_map.get(field)
        if header is None:
            out[field] = None
            continue
        out[field] = row.get(header)
    return out


def is_skip_fv_mark(fv_mark: Any) -> bool:
    if fv_mark is None:
        return False
    text = str(fv_mark).strip()
    return text in {"-", "–", "—", "minus"}


def looks_like_summary_row(mapped: dict[str, Any]) -> bool:
    name = str(mapped.get("contractor_name") or "").casefold()
    locality = str(mapped.get("locality") or "").casefold()
    markers = ("razem", "suma", "łącznie", "lacznie", "podsumowanie", "total")
    blob = f"{name} {locality}"
    if any(m in blob for m in markers):
        return True
    # empty identity and empty qty
    if not name and not locality and mapped.get("quantity") in (None, "", 0):
        return True
    return False
