"""Render HTML i plain text bloku płatności faktury zakupowej."""
from __future__ import annotations

import html
from decimal import Decimal, InvalidOperation

from app.services.purchase_email_payment_fields import (
    COPY_HINT,
    MISSING_ACCOUNT_LABEL,
    MISSING_DUE,
    MISSING_KSEF_LABEL,
    MISSING_VALUE,
    PurchasePaymentFields,
    format_copy_amount,
    header_line,
)

_SEPARATOR_PLAIN = "------------------------------------------------------------"
_SEPARATOR_HTML = (
    '<div style="border-top:1px solid #d2d2d7;margin:16px 0 16px 0;'
    'height:1px;line-height:1px;font-size:1px;">&nbsp;</div>'
)


def _esc(value: str) -> str:
    return html.escape(value or "", quote=True)


def _numbered_header(fields: PurchasePaymentFields, number: int | None) -> str:
    header = header_line(fields)
    if number is None:
        return header
    return f"{number}. {header}"


def render_invoice_plain(fields: PurchasePaymentFields, *, number: int | None = None) -> str:
    lines = [_numbered_header(fields, number), ""]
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
    blocks = [render_invoice_plain(item, number=index) for index, item in enumerate(items, start=1)]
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


def render_invoice_html(fields: PurchasePaymentFields, *, number: int | None = None) -> str:
    parts = [
        '<div style="margin:0 0 8px 0;">',
        (
            f'<div style="font-size:16px;font-weight:bold;line-height:1.35;'
            f'word-break:break-word;overflow-wrap:anywhere;">{_esc(_numbered_header(fields, number))}</div>'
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
    for index, item in enumerate(items, start=1):
        blocks.append(render_invoice_html(item, number=index))
        if index < len(items):
            blocks.append(_SEPARATOR_HTML)
    return _wrap_invoice_html_block("".join(blocks))


def gross_decimal(fields: PurchasePaymentFields) -> Decimal:
    raw = str(fields.gross_copy or "0").replace(" ", "").replace(",", ".")
    try:
        return Decimal(raw).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0.00")


def summary_item_label(fields: PurchasePaymentFields) -> str:
    return fields.item_summary.strip() if fields.item_summary and fields.item_summary.strip() else "—"


def summary_due_label(fields: PurchasePaymentFields) -> str:
    if fields.due_terms:
        return ", ".join(fields.due_terms)
    return MISSING_VALUE


def summary_amount_label(fields: PurchasePaymentFields) -> str:
    currency = (fields.currency or "PLN").strip().upper() or "PLN"
    if currency == "PLN":
        return f"{fields.gross_copy} zł"
    return f"{fields.gross_copy} {currency}"


def summary_line_plain(fields: PurchasePaymentFields, number: int) -> str:
    return (
        f"{number}. {fields.seller_name} | {summary_item_label(fields)} | "
        f"{summary_amount_label(fields)} | {summary_due_label(fields)}"
    )


def summary_totals(items: list[PurchasePaymentFields]) -> list[tuple[str, Decimal]]:
    order: list[str] = []
    totals: dict[str, Decimal] = {}
    for item in items:
        currency = (item.currency or "PLN").strip().upper() or "PLN"
        if currency not in totals:
            order.append(currency)
            totals[currency] = Decimal("0.00")
        totals[currency] += gross_decimal(item)
    return [(currency, totals[currency].quantize(Decimal("0.01"))) for currency in order]


def format_summary_total_amount(currency: str, amount: Decimal) -> str:
    formatted = format_copy_amount(amount)
    if currency == "PLN":
        return f"{formatted} zł"
    return f"{formatted} {currency}"


def summary_totals_sentence(items: list[PurchasePaymentFields]) -> str:
    parts = [format_summary_total_amount(currency, amount) for currency, amount in summary_totals(items)]
    amount_text = " oraz ".join(parts) if parts else "0,00 zł"
    return f"Razem faktur {len(items)} na kwotę {amount_text}, poniżej dane do przelewów:"


def render_summary_plain(items: list[PurchasePaymentFields]) -> str:
    if not items:
        return "(brak pozycji)"
    lines = [summary_line_plain(item, index) for index, item in enumerate(items, start=1)]
    lines.append("")
    lines.append(summary_totals_sentence(items))
    return "\n".join(lines)


def render_summary_html(items: list[PurchasePaymentFields]) -> str:
    if not items:
        return '<div style="font-size:14px;">(brak pozycji)</div>'
    rows: list[str] = []
    for index, item in enumerate(items, start=1):
        amount = _esc(summary_amount_label(item))
        rows.append(
            '<div style="font-size:14px;line-height:1.4;margin:0 0 6px 0;'
            'word-break:break-word;overflow-wrap:anywhere;">'
            f"{index}. {_esc(item.seller_name)} | {_esc(summary_item_label(item))} | "
            f"<strong>{amount}</strong> | {_esc(summary_due_label(item))}</div>"
        )
    rows.append(
        '<div style="font-size:14px;line-height:1.4;margin:12px 0 0 0;'
        'word-break:break-word;overflow-wrap:anywhere;">'
        f"<strong>{_esc(summary_totals_sentence(items))}</strong></div>"
    )
    return "".join(rows)


def render_message_invoices_plain(items: list[PurchasePaymentFields]) -> str:
    if not items:
        return "(brak pozycji)"
    return (
        f"{render_summary_plain(items)}\n\n{_SEPARATOR_PLAIN}\n\n{render_invoices_plain(items)}"
    )


def _wrap_invoice_html_block(inner: str) -> str:
    return (
        '<div style="width:100%;max-width:100%;box-sizing:border-box;'
        'font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif;'
        'color:#111111;">'
        f"{inner}</div>"
    )


def render_message_invoices_html(items: list[PurchasePaymentFields]) -> str:
    if not items:
        return '<div style="font-size:14px;">(brak pozycji)</div>'
    details = []
    for index, item in enumerate(items, start=1):
        details.append(render_invoice_html(item, number=index))
        if index < len(items):
            details.append(_SEPARATOR_HTML)
    inner = f"{render_summary_html(items)}{_SEPARATOR_HTML}{''.join(details)}"
    return _wrap_invoice_html_block(inner)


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
