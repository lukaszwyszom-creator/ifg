"""Render HTML i plain text bloku płatności faktury zakupowej."""
from __future__ import annotations

import html

from app.services.purchase_email_payment_fields import (
    COPY_HINT,
    MISSING_ACCOUNT_LABEL,
    MISSING_DUE,
    MISSING_KSEF_LABEL,
    MISSING_VALUE,
    PurchasePaymentFields,
    header_line,
)

_SEPARATOR_PLAIN = "------------------------------------------------------------"


def _esc(value: str) -> str:
    return html.escape(value or "", quote=True)


def render_invoice_plain(fields: PurchasePaymentFields) -> str:
    lines = [header_line(fields), ""]
    lines.append(f"Kwota do zapłaty {COPY_HINT}")
    lines.append(fields.gross_copy)
    if fields.currency and fields.currency.upper() != "PLN":
        lines.append(fields.currency.upper())
    lines.append("")
    if fields.due_terms:
        for term in fields.due_terms:
            lines.append(f"Termin płatności {term}")
    else:
        lines.append(MISSING_DUE)
    lines.append("")
    if fields.accounts:
        for index, account in enumerate(fields.accounts):
            label = f"Nr konta do przelewu {COPY_HINT}"
            if account.purpose:
                label = f"{label} — {account.purpose}"
            lines.append(label)
            lines.append(account.number)
            if index < len(fields.accounts) - 1:
                lines.append("")
    else:
        lines.append(MISSING_ACCOUNT_LABEL)
        lines.append(MISSING_VALUE)
    lines.append("")
    if fields.ksef_number:
        lines.append(f"Nr faktury KSeF do przelewu {COPY_HINT}")
        lines.append(fields.ksef_number)
    else:
        lines.append(MISSING_KSEF_LABEL)
        lines.append(MISSING_VALUE)
    return "\n".join(lines)


def render_invoices_plain(items: list[PurchasePaymentFields]) -> str:
    if not items:
        return "(brak pozycji)"
    blocks = [render_invoice_plain(item) for item in items]
    return f"\n\n{_SEPARATOR_PLAIN}\n\n".join(blocks)


def _copy_hint_html() -> str:
    return (
        f' <span style="font-size:12px;font-style:italic;color:#6e6e73;'
        f'font-weight:normal;">{_esc(COPY_HINT)}</span>'
    )


def _label_html(text: str, *, copyable: bool) -> str:
    hint = _copy_hint_html() if copyable else ""
    return (
        f'<div style="font-size:14px;font-weight:normal;line-height:1.35;'
        f'margin:0 0 4px 0;">{_esc(text)}{hint}</div>'
    )


def _value_html(value: str, *, size_px: int, copyable: bool) -> str:
    # Wartość kopiowana jest ciągłym tekstem w jednym elemencie.
    wrap = "word-break:break-all;" if copyable else "word-break:break-word;"
    return (
        f'<div style="font-size:{size_px}px;font-weight:bold;line-height:1.3;'
        f'margin:0;{wrap}">{_esc(value)}</div>'
    )


def render_invoice_html(fields: PurchasePaymentFields) -> str:
    parts = [
        '<div style="margin:0 0 8px 0;">',
        (
            f'<div style="font-size:16px;font-weight:bold;line-height:1.35;'
            f'word-break:break-word;">{_esc(header_line(fields))}</div>'
        ),
        '<div style="height:16px;line-height:16px;font-size:16px;">&nbsp;</div>',
        _label_html("Kwota do zapłaty", copyable=True),
        _value_html(fields.gross_copy, size_px=20, copyable=True),
    ]
    if fields.currency and fields.currency.upper() != "PLN":
        parts.append(
            f'<div style="font-size:14px;font-weight:normal;margin:4px 0 0 0;">'
            f"{_esc(fields.currency.upper())}</div>"
        )
    parts.append('<div style="height:18px;line-height:18px;font-size:18px;">&nbsp;</div>')
    if fields.due_terms:
        for term in fields.due_terms:
            parts.append(
                '<div style="font-size:14px;font-weight:normal;line-height:1.35;margin:0 0 8px 0;">'
                f"Termin płatności <strong>{_esc(term)}</strong></div>"
            )
    else:
        parts.append(
            f'<div style="font-size:14px;font-weight:normal;line-height:1.35;">'
            f"{_esc(MISSING_DUE)}</div>"
        )
    parts.append('<div style="height:18px;line-height:18px;font-size:18px;">&nbsp;</div>')
    if fields.accounts:
        for index, account in enumerate(fields.accounts):
            label = "Nr konta do przelewu"
            if account.purpose:
                label = f"{label} — {account.purpose}"
            parts.append(_label_html(label, copyable=True))
            parts.append(_value_html(account.number, size_px=16, copyable=True))
            if index < len(fields.accounts) - 1:
                parts.append('<div style="height:16px;line-height:16px;font-size:16px;">&nbsp;</div>')
    else:
        parts.append(_label_html(MISSING_ACCOUNT_LABEL, copyable=False))
        parts.append(
            f'<div style="font-size:16px;font-weight:bold;">{_esc(MISSING_VALUE)}</div>'
        )
    parts.append('<div style="height:18px;line-height:18px;font-size:18px;">&nbsp;</div>')
    if fields.ksef_number:
        parts.append(_label_html("Nr faktury KSeF do przelewu", copyable=True))
        parts.append(_value_html(fields.ksef_number, size_px=16, copyable=True))
    else:
        parts.append(_label_html(MISSING_KSEF_LABEL, copyable=False))
        parts.append(
            f'<div style="font-size:16px;font-weight:bold;">{_esc(MISSING_VALUE)}</div>'
        )
    parts.append("</div>")
    return "".join(parts)


def render_invoices_html(items: list[PurchasePaymentFields]) -> str:
    if not items:
        return '<div style="font-size:14px;">(brak pozycji)</div>'
    blocks: list[str] = []
    for index, item in enumerate(items):
        blocks.append(render_invoice_html(item))
        if index < len(items) - 1:
            blocks.append(
                '<div style="border-top:1px solid #d2d2d7;margin:16px 0 16px 0;'
                'height:1px;line-height:1px;font-size:1px;">&nbsp;</div>'
            )
    inner = "".join(blocks)
    return (
        '<div style="width:100%;max-width:100%;box-sizing:border-box;'
        'font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif;'
        'color:#111111;">'
        f"{inner}</div>"
    )


def wrap_email_html(*, greeting_html: str, invoices_html: str, footer_html: str) -> str:
    return (
        "<!DOCTYPE html><html><head>"
        '<meta charset="utf-8"/>'
        '<meta name="viewport" content="width=device-width,initial-scale=1"/>'
        "</head><body style=\"margin:0;padding:12px;width:100%;max-width:100%;"
        "box-sizing:border-box;\">"
        '<div style="width:100%;max-width:640px;">'
        f"{greeting_html}{invoices_html}"
        '<div style="height:16px;line-height:16px;">&nbsp;</div>'
        f"{footer_html}"
        "</div></body></html>"
    )
