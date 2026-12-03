"""Approved sales-invoice visual (GWO-IFG-SALES-INVOICE-APPROVED-VISUAL-PRODUCTION-0001).

InvoiceResponse → layout model → HTML. Preview and PDF share this HTML.
Purchase invoices never enter this module. The sample PNG is not a PDF background.
"""
from __future__ import annotations

import base64
import math
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from app.schemas.invoice import InvoiceItemResponse, InvoiceResponse
from app.services.bank_account import format_bank_account_display
from app.services.ksef_qr import (
    build_invoice_verification_url,
    render_qr_png_data_uri,
    resolve_seller_nip_for_qr,
)
from app.services.pdf_sale_elegant import _amount_pl, _unit_price_gross
from app.services.pdf_service import (
    _PAYMENT_METHOD_LABELS,
    _amount_due_for_display,
    _as_decimal,
    _esc,
    _format_quantity,
    _format_vat_rate,
    _party_address_lines,
    _strip_display,
    _vat_summary_rows,
)

_GLASS = (
    Path(__file__).resolve().parent.parent
    / "assets"
    / "invoice"
    / "sale_locked"
    / "stained_glass_current.png"
)

_PAGE_H = 297.0
_TOP = 14.0
_BOTTOM = 18.0
_FIRST_CHROME = 108.0
_CONT_CHROME = 36.0
_THEAD = 12.0
_FOOTER = 118.0
_NAME_CHARS = 34

# Always-visible summary rows (approved sheet). Extra numeric rates are appended
# conditionally and never collapsed into "zw.".
_FIXED_VAT_LABELS: tuple[str, ...] = ("23%", "5%", "0%", "zw.")
_CORE_NUMERIC_VAT: dict[Decimal, str] = {
    Decimal("23"): "23%",
    Decimal("5"): "5%",
    Decimal("0"): "0%",
}
_VAT_ROW_MM = 4.5

_TITLES = {
    "VAT": "Faktura VAT",
    "KOR": "Faktura korygująca",
    "ZAL": "Faktura zaliczkowa",
    "ROZ": "Faktura rozliczająca",
    "UPR": "Faktura uproszczona",
    "KOR_ZAL": "Korekta faktury zaliczkowej",
    "KOR_ROZ": "Korekta faktury rozliczającej",
}


@dataclass
class PartyLayout:
    name: str
    address: str
    postal_city: str
    nip: str


@dataclass
class ItemLayout:
    lp: int
    name: str
    isbn: str
    quantity: str
    unit: str
    unit_net: str
    unit_gross: str
    vat: str
    net: str
    vat_amount: str
    gross: str

    def row_mm(self) -> float:
        lines = max(1, math.ceil(len(self.name) / _NAME_CHARS)) if self.name else 1
        if self.isbn:
            lines += 1
        return 2.4 + lines * 3.5


@dataclass
class VatLayoutRow:
    label: str
    net: str
    vat: str
    gross: str


@dataclass
class SaleInvoiceLayout:
    number: str
    title: str
    issue_date: str
    sale_date: str
    due_date: str
    payment_method: str
    bank_account: str
    seller: PartyLayout
    buyer: PartyLayout
    items: list[ItemLayout]
    vat_rows: list[VatLayoutRow]
    total_net: str
    total_vat: str
    total_gross: str
    amount_due: str
    ksef_number: str
    qr_status: str
    qr_uri: str | None
    qr_url: str | None
    correction_reason: str
    pages: list[list[ItemLayout]] = field(default_factory=list)

    @property
    def page_total(self) -> int:
        return max(1, len(self.pages))


def _fmt_date(value: date | None) -> str:
    if value is None:
        return ""
    return value.strftime("%d.%m.%Y")


def _title(invoice: InvoiceResponse) -> str:
    raw = (invoice.invoice_type or "VAT").strip().upper()
    return _TITLES.get(raw, "Faktura VAT")


def _currency_suffix(currency: str | None) -> str:
    code = (currency or "PLN").strip().upper()
    if code == "PLN":
        return "zł"
    return code or "zł"


def _party(snapshot: dict | None) -> PartyLayout:
    snap = snapshot or {}
    lines = _party_address_lines(snap)
    address = lines[0] if lines else ""
    postal_city = " ".join(lines[1:]) if len(lines) > 1 else ""
    nip = _strip_display(snap.get("nip"))
    return PartyLayout(
        name=_strip_display(snap.get("name")),
        address=address,
        postal_city=postal_city,
        nip=nip,
    )


def _numeric_vat_label(rate: Decimal) -> str:
    if rate == rate.to_integral_value():
        return f"{int(rate)}%"
    return f"{rate.normalize()}%"


def _vat_key(rate: Decimal | None) -> str:
    """Map a numeric VAT rate to a summary-row label.

    Positive numeric rates keep their own label and are never classified as ``zw.``.
    ``zw.`` is reserved for non-numeric / unknown labels only — the data model
    cannot yet distinguish ``zw.`` from ``np.`` (see GDD-0025).
    """
    if rate is None:
        return "zw."
    if rate == Decimal("0"):
        return "0%"
    if rate < 0:
        return "zw."
    integral = rate.to_integral_value() if rate == rate.to_integral_value() else None
    if integral is not None:
        core = _CORE_NUMERIC_VAT.get(Decimal(integral))
        if core is not None:
            return core
    for core_rate, label in _CORE_NUMERIC_VAT.items():
        if core_rate != 0 and rate == core_rate:
            return label
    return _numeric_vat_label(rate)


def _vat_row_order(labels: set[str]) -> list[str]:
    """Fixed 23/5/0/zw rows plus conditional extras sorted into FA-like order."""
    extras: list[tuple[Decimal, str]] = []
    for label in labels:
        if label in _FIXED_VAT_LABELS:
            continue
        if not label.endswith("%"):
            continue
        try:
            extras.append((Decimal(label.rstrip("%")), label))
        except Exception:
            continue
    extras.sort(key=lambda item: item[0], reverse=True)
    high = [label for rate, label in extras if rate > 5]
    mid = [label for rate, label in extras if 0 < rate < 5]
    return ["23%", *high, "5%", *mid, "0%", "zw."]


def _fixed_vat_rows(items: list[InvoiceItemResponse]) -> list[VatLayoutRow]:
    buckets: dict[str, list[Decimal]] = {
        label: [Decimal("0.00"), Decimal("0.00"), Decimal("0.00")]
        for label in _FIXED_VAT_LABELS
    }
    for label, net, vat, gross in _vat_summary_rows(items):
        rate = Decimal(label.rstrip("%")) if label.endswith("%") else None
        key = _vat_key(rate)
        slot = buckets.setdefault(key, [Decimal("0.00"), Decimal("0.00"), Decimal("0.00")])
        slot[0] += net
        slot[1] += vat
        slot[2] += gross
    rows: list[VatLayoutRow] = []
    for label in _vat_row_order(set(buckets)):
        net, vat, gross = buckets.get(
            label, [Decimal("0.00"), Decimal("0.00"), Decimal("0.00")]
        )
        rows.append(
            VatLayoutRow(
                label=label,
                net=_amount_pl(net),
                vat=_amount_pl(vat),
                gross=_amount_pl(gross),
            )
        )
    return rows


def _item_layout(item: InvoiceItemResponse, lp: int) -> ItemLayout:
    unit_gross = _unit_price_gross(item)
    rate = _as_decimal(item.vat_rate) or Decimal("0")
    return ItemLayout(
        lp=lp,
        name=item.name or "",
        isbn=_strip_display(item.isbn),
        quantity=_format_quantity(item.quantity),
        unit=_strip_display(item.unit),
        unit_net=_amount_pl(_as_decimal(item.unit_price_net)),
        unit_gross=_amount_pl(unit_gross),
        vat=_format_vat_rate(rate),
        net=_amount_pl(_as_decimal(item.net_total)),
        vat_amount=_amount_pl(_as_decimal(item.vat_total)),
        gross=_amount_pl(_as_decimal(item.gross_total)),
    )


def _closing_footer_mm(vat_row_count: int) -> float:
    """Reserve closing-block height; grow only when conditional VAT rows appear."""
    extra = max(0, vat_row_count - len(_FIXED_VAT_LABELS))
    return _FOOTER + (extra * _VAT_ROW_MM)


def _paginate(
    items: list[ItemLayout],
    *,
    footer_mm: float = _FOOTER,
) -> list[list[ItemLayout]]:
    if not items:
        return [[]]
    pages: list[list[ItemLayout]] = []
    index = 0
    first = True
    while index < len(items):
        chrome = _FIRST_CHROME if first else _CONT_CHROME
        budget = _PAGE_H - _TOP - _BOTTOM - chrome - _THEAD
        rest = items[index:]
        need = sum(row.row_mm() for row in rest)
        if need + footer_mm <= budget:
            pages.append(rest)
            break
        used = 0.0
        take = 0
        for row in rest:
            height = row.row_mm()
            if take > 0 and used + height > budget:
                break
            used += height
            take += 1
        if take == 0:
            take = 1
        if take == len(rest) and need + footer_mm > budget and take > 1:
            take -= 1
        pages.append(rest[:take])
        index += take
        first = False
    return pages or [[]]


def build_sale_invoice_layout(
    invoice: InvoiceResponse,
    *,
    seller_bank_account: str | None = None,
    ksef_xml_bytes: bytes | None = None,
    ksef_environment: str | None = None,
) -> SaleInvoiceLayout:
    ordered = sorted(invoice.items, key=lambda it: it.sort_order)
    items = [_item_layout(it, lp=i) for i, it in enumerate(ordered, start=1)]
    due = _amount_due_for_display(invoice)
    suffix = _currency_suffix(invoice.currency)
    amount_due = f"{_amount_pl(due)} {suffix}" if due is not None else f"— {suffix}"
    method_raw = _strip_display(invoice.payment_method)
    method = _PAYMENT_METHOD_LABELS.get(method_raw, method_raw) if method_raw else ""
    qr_status = "INCOMPLETE"
    qr_uri: str | None = None
    qr_url: str | None = None
    nip = resolve_seller_nip_for_qr(invoice.seller_snapshot)
    if ksef_xml_bytes and nip and invoice.issue_date:
        payload = build_invoice_verification_url(
            seller_nip=nip,
            issue_date=invoice.issue_date,
            xml_bytes=ksef_xml_bytes,
            environment=ksef_environment,
        )
        if payload is not None:
            uri = render_qr_png_data_uri(payload.url)
            if uri:
                qr_status = "ok"
                qr_uri = uri
                qr_url = payload.url
            else:
                qr_status = "LIBRARY_MISSING"
    reason = ""
    raw_type = (invoice.invoice_type or "").strip().upper()
    if raw_type in {"KOR", "KOR_ZAL", "KOR_ROZ"}:
        reason = _strip_display(invoice.correction_reason)
    layout = SaleInvoiceLayout(
        number=_strip_display(invoice.number_local) or "—",
        title=_title(invoice),
        issue_date=_fmt_date(invoice.issue_date),
        sale_date=_fmt_date(invoice.sale_date),
        due_date=_fmt_date(invoice.due_date),
        payment_method=method,
        bank_account=format_bank_account_display(seller_bank_account) or "",
        seller=_party(invoice.seller_snapshot),
        buyer=_party(invoice.buyer_snapshot),
        items=items,
        vat_rows=_fixed_vat_rows(ordered),
        total_net=_amount_pl(_as_decimal(invoice.total_net)),
        total_vat=_amount_pl(_as_decimal(invoice.total_vat)),
        total_gross=_amount_pl(_as_decimal(invoice.total_gross)),
        amount_due=amount_due,
        ksef_number=_strip_display(invoice.ksef_reference_number),
        qr_status=qr_status,
        qr_uri=qr_uri,
        qr_url=qr_url,
        correction_reason=reason,
    )
    layout.pages = _paginate(
        items,
        footer_mm=_closing_footer_mm(len(layout.vat_rows)),
    )
    return layout


def _glass_png_bytes() -> bytes | None:
    if not _GLASS.is_file():
        return None
    from PIL import Image, ImageDraw
    import io

    image = Image.open(_GLASS).convert("RGBA")
    mask = Image.new("L", image.size, 0)
    ImageDraw.Draw(mask).ellipse((1, 1, image.size[0] - 2, image.size[1] - 2), fill=255)
    image.putalpha(mask)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def _glass_markup() -> str:
    raw_png = _glass_png_bytes()
    if raw_png is None:
        return (
            '<div class="rail-ornament stained-glass missing-asset" '
            'data-slot="stained_glass" data-stained-glass="missing"></div>'
        )
    raw = base64.b64encode(raw_png).decode("ascii")
    return (
        f'<img class="rail-ornament stained-glass has-asset" data-slot="stained_glass" '
        f'data-stained-glass="provided" alt="" src="data:image/png;base64,{raw}"/>'
    )


def _party_html(title: str, party: PartyLayout, slot: str) -> str:
    lines = [
        f'<h2 class="section-h">{_esc(title)}</h2>',
        f'<p class="party-name" data-slot="{slot}_name">{_esc(party.name)}</p>',
    ]
    if party.address:
        lines.append(f'<p data-slot="{slot}_address">{_esc(party.address)}</p>')
    if party.postal_city:
        lines.append(f'<p data-slot="{slot}_postal_city">{_esc(party.postal_city)}</p>')
    if party.nip:
        lines.append(f'<p class="party-nip" data-slot="{slot}_nip">NIP: {_esc(party.nip)}</p>')
    return f'<section class="party" data-party="{slot}">{"".join(lines)}</section>'


def _items_table(rows: list[ItemLayout]) -> str:
    body = []
    for row in rows:
        isbn = (
            f'<div class="isbn">ISBN: {_esc(row.isbn)}</div>' if row.isbn else ""
        )
        body.append(
            "<tr>"
            f'<td class="lp">{row.lp}</td>'
            f'<td class="name">{_esc(row.name)}{isbn}</td>'
            f'<td class="num qty">{_esc(row.quantity)}</td>'
            f'<td class="jm">{_esc(row.unit)}</td>'
            f'<td class="num cnet">{_esc(row.unit_net)}</td>'
            f'<td class="num cbru">{_esc(row.unit_gross)}</td>'
            f'<td class="num vat-rate">{_esc(row.vat)}</td>'
            f'<td class="num vnet">{_esc(row.net)}</td>'
            f'<td class="num kvat">{_esc(row.vat_amount)}</td>'
            f'<td class="num vbru">{_esc(row.gross)}</td>'
            "</tr>"
        )
    return f"""
<table class="items">
  <thead>
    <tr>
      <th class="lp">Lp.</th>
      <th class="name">Nazwa towaru / usługi</th>
      <th class="num">Ilość</th>
      <th class="jm">JM</th>
      <th class="num">Cena netto</th>
      <th class="num">Cena brutto</th>
      <th class="num vat-rate">VAT</th>
      <th class="num">Wartość netto</th>
      <th class="num">Kwota VAT</th>
      <th class="num">Wartość brutto</th>
    </tr>
  </thead>
  <tbody>
    {''.join(body)}
  </tbody>
</table>
"""


def _closing_html(layout: SaleInvoiceLayout) -> str:
    vat_rows = []
    for row in layout.vat_rows:
        vat_rows.append(
            f'<tr data-vat-rate="{_esc(row.label)}">'
            f"<td>{_esc(row.label)}</td>"
            f'<td class="num">{_esc(row.net)}</td>'
            f'<td class="num">{_esc(row.vat)}</td>'
            f'<td class="num">{_esc(row.gross)}</td>'
            "</tr>"
        )
    qr_url_attr = f' data-qr-url="{_esc(layout.qr_url)}"' if layout.qr_url else ""
    qr_img = (
        f'<img src="{layout.qr_uri}" alt="Kod weryfikujący KSeF"/>'
        if layout.qr_uri
        else ""
    )
    reason = ""
    if layout.correction_reason:
        reason = (
            f'<p class="correction">Przyczyna korekty: {_esc(layout.correction_reason)}</p>'
        )
    return f"""
<section class="closing" data-slot="closing">
  {reason}
  <h2 class="section-h">VAT</h2>
  <table class="vat" data-slot="vat_summary">
    <thead>
      <tr>
        <th>Stawka</th>
        <th class="num">Netto</th>
        <th class="num">VAT</th>
        <th class="num">Brutto</th>
      </tr>
    </thead>
    <tbody>
      {''.join(vat_rows)}
    </tbody>
  </table>
  <h2 class="section-h">PODSUMOWANIE</h2>
  <table class="summary">
    <tr><th>Wartość netto</th><td class="num">{_esc(layout.total_net)}</td></tr>
    <tr><th>Kwota VAT</th><td class="num">{_esc(layout.total_vat)}</td></tr>
    <tr><th>Wartość brutto</th><td class="num">{_esc(layout.total_gross)}</td></tr>
  </table>
  <div class="amount-due-line">
    <span class="amount-due-label">DO ZAPŁATY:</span>
    <span class="amount-due-value" data-visual-text="amount_due">{_esc(layout.amount_due)}</span>
  </div>
  <div class="ksef-block">
    <p class="ksef-line"><span class="ksef-label">Numer KSeF:</span>
      <span data-slot="ksef_number">{_esc(layout.ksef_number)}</span></p>
    <div class="qr-slot" data-slot="ksef_qr" data-qr-status="{_esc(layout.qr_status)}"{qr_url_attr}>{qr_img}</div>
  </div>
</section>
"""


def _page_html(
    layout: SaleInvoiceLayout,
    rows: list[ItemLayout],
    *,
    page_number: int,
    glass: str,
    first: bool,
    last: bool,
) -> str:
    if first:
        head = f"""
<header class="doc-head">
  <h1 class="doc-title" data-slot="document_title" data-visual-text="document_title">{_esc(layout.title)}</h1>
  <p class="doc-number" data-slot="invoice_number">{_esc(layout.number)}</p>
</header>
<section class="meta">
  <div><span class="meta-label">Data wystawienia</span><strong data-slot="issue_date">{_esc(layout.issue_date)}</strong></div>
  <div><span class="meta-label">Data sprzedaży</span><strong data-slot="sale_date">{_esc(layout.sale_date)}</strong></div>
  <div><span class="meta-label">Termin płatności</span><strong data-slot="due_date">{_esc(layout.due_date)}</strong></div>
  <div><span class="meta-label">Forma płatności</span><strong data-slot="payment_method">{_esc(layout.payment_method)}</strong></div>
</section>
<div class="parties">
  {_party_html("SPRZEDAWCA", layout.seller, "seller")}
  {_party_html("NABYWCA", layout.buyer, "buyer")}
</div>
<div class="bank-line">
  <span class="section-h bank-label">RACHUNEK:</span>
  <span class="bank-number" data-slot="bank_account">{_esc(layout.bank_account)}</span>
</div>
"""
    else:
        head = f"""
<header class="doc-head doc-head-cont">
  <h1 class="doc-title" data-slot="document_title" data-visual-text="document_title">{_esc(layout.title)}</h1>
  <p class="doc-number" data-slot="invoice_number">{_esc(layout.number)}</p>
</header>
"""
    closing = _closing_html(layout) if last else ""
    return f"""
<section class="page" data-page="{page_number}" data-page-total="{layout.page_total}" data-page-kind="{'first' if first else 'continuation'}{' last' if last else ''}">
  <div class="rail" data-visual="rail"></div>
  {glass}
  <div class="sheet">
    {head}
    {_items_table(rows)}
    {closing}
  </div>
  <div class="page-no">Strona {page_number} / {layout.page_total}</div>
</section>
"""


_CSS = """
@page { size: A4 portrait; margin: 0; }
html, body { margin: 0; padding: 0; background: #f4efe4; color: #1c1915; color-scheme: light; }
* { box-sizing: border-box; }
.page {
  position: relative;
  width: 210mm;
  height: 297mm;
  background: #f4efe4;
  overflow: hidden;
  page-break-after: always;
  break-after: page;
}
.page:last-child { page-break-after: auto; break-after: auto; }
.rail {
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 16mm;
  background: #111111;
}
.rail-ornament {
  position: absolute;
  left: 0;
  top: 6mm;
  width: 22mm;
  height: 22mm;
  object-fit: cover;
  z-index: 2;
}
.sheet {
  position: relative;
  margin-left: 28mm;
  margin-right: 10mm;
  padding-top: 11mm;
  z-index: 1;
}
.doc-head { text-align: right; margin-bottom: 4mm; }
.doc-title {
  margin: 0;
  font-family: "Liberation Serif", "Times New Roman", serif;
  font-size: 26pt;
  font-weight: 700;
  line-height: 1.05;
  letter-spacing: 0.01em;
}
.doc-number {
  margin: 1.2mm 0 0;
  font-family: "Liberation Sans", "Arial", sans-serif;
  font-size: 12pt;
  font-weight: 500;
  text-align: right;
}
.doc-head-cont { margin-bottom: 3mm; }
.doc-head-cont .doc-title { font-size: 16pt; }
.meta {
  display: flex;
  justify-content: space-between;
  gap: 3mm;
  margin: 0 0 5mm;
  font-family: "Liberation Sans", "Arial", sans-serif;
}
.meta div { flex: 1 1 0; min-width: 0; }
.meta-label {
  display: block;
  font-size: 7.5pt;
  letter-spacing: 0.02em;
  color: #6a6258;
}
.meta strong { display: block; font-size: 10pt; font-weight: 600; margin-top: 0.6mm; }
.parties {
  display: flex;
  gap: 8mm;
  align-items: flex-start;
}
.party { flex: 1 1 0; min-width: 0; }
.section-h, .bank-label, .amount-due-label, .amount-due-value {
  font-family: "Liberation Sans", "Arial", sans-serif;
  font-size: 11pt;
  font-weight: 700;
  letter-spacing: 0.06em;
  margin: 0 0 1.5mm;
}
.party p { margin: 0; font-family: "Liberation Sans", "Arial", sans-serif; font-size: 9.5pt; line-height: 1.35; }
.party-name { font-weight: 600; }
.party-nip { margin-top: 0.8mm; }
.bank-line {
  margin: 4mm 0 5mm;
  font-family: "Liberation Sans", "Arial", sans-serif;
  white-space: nowrap;
}
.bank-label { letter-spacing: 0.06em; }
.bank-number { font-size: 11pt; font-weight: 600; margin-left: 2mm; }
table.items {
  width: 100%;
  border-collapse: collapse;
  table-layout: fixed;
  font-family: "Liberation Sans", "Arial", sans-serif;
  font-size: 7.4pt;
}
table.items th, table.items td {
  border-bottom: 0.3pt solid #d9d0c3;
  padding: 0.8mm 0.5mm;
  vertical-align: top;
  overflow-wrap: break-word;
}
table.items th:nth-child(1), table.items td:nth-child(1) { width: 7mm; }
table.items th:nth-child(3), table.items td:nth-child(3) { width: 11mm; }
table.items th:nth-child(4), table.items td:nth-child(4) { width: 9mm; }
table.items th:nth-child(5), table.items td:nth-child(5) { width: 16mm; }
table.items th:nth-child(6), table.items td:nth-child(6) { width: 16mm; }
table.items th:nth-child(7), table.items td:nth-child(7) { width: 10mm; }
table.items th:nth-child(8), table.items td:nth-child(8) { width: 16mm; }
table.items th:nth-child(9), table.items td:nth-child(9) { width: 14mm; }
table.items th:nth-child(10), table.items td:nth-child(10) { width: 17mm; }
table.items th {
  font-size: 6.6pt;
  font-weight: 700;
  text-align: left;
  letter-spacing: 0.01em;
  border-bottom: 0.6pt solid #1c1915;
}
table.items th.num, table.items td.num { text-align: right; font-variant-numeric: tabular-nums; }
table.items th.lp, table.items td.lp { width: 6mm; text-align: right; }
table.items th.jm, table.items td.jm { width: 9mm; text-align: center; }
table.items th.num { text-align: right; }
table.items .name { text-align: left; }
.isbn { font-size: 6.5pt; color: #6a6258; }
table.items tr, table.vat tr, table.summary tr { break-inside: avoid; page-break-inside: avoid; }
.closing { margin-top: 5mm; }
table.vat, table.summary {
  border-collapse: collapse;
  font-family: "Liberation Sans", "Arial", sans-serif;
  font-size: 9pt;
  margin: 0 0 3.5mm;
}
table.vat { width: 92mm; }
table.vat th, table.vat td, table.summary th, table.summary td {
  padding: 0.7mm 1.2mm;
  border-bottom: 0.3pt solid #d9d0c3;
}
table.vat th.num, table.vat td.num, table.summary td.num {
  text-align: right;
  font-variant-numeric: tabular-nums;
  width: 22mm;
}
table.summary { width: 78mm; }
table.summary th { text-align: left; font-weight: 500; }
.amount-due-line {
  white-space: nowrap;
  margin: 1mm 0 4mm;
  font-family: "Liberation Sans", "Arial", sans-serif;
}
.amount-due-value { margin-left: 3mm; letter-spacing: 0; }
.ksef-block { margin-top: 2mm; }
.ksef-line {
  margin: 0 0 2mm;
  font-family: "Liberation Sans", "Arial", sans-serif;
  font-size: 9pt;
}
.ksef-label { font-weight: 700; }
.qr-slot {
  width: 28mm;
  height: 28mm;
  background: #fff;
}
.qr-slot img { width: 28mm; height: 28mm; }
.page-no {
  position: absolute;
  left: 28mm;
  bottom: 7mm;
  font-family: "Liberation Sans", "Arial", sans-serif;
  font-size: 8pt;
  color: #6a6258;
}
.correction { font-size: 9pt; margin: 0 0 2mm; }
@media print {
  html, body, .page { background: #f4efe4 !important; color: #1c1915 !important; print-color-adjust: exact; }
}
"""


def render_sale_approved_html(layout: SaleInvoiceLayout) -> str:
    glass = _glass_markup()
    total = layout.page_total
    pages = []
    for index, rows in enumerate(layout.pages, start=1):
        pages.append(
            _page_html(
                layout,
                rows,
                page_number=index,
                glass=glass,
                first=index == 1,
                last=index == total,
            )
        )
    return f"""<!DOCTYPE html>
<html lang="pl" data-invoice-template="sale-approved-visual" data-ifg-bound="yes">
<head>
<meta charset="UTF-8">
<title>Faktura {_esc(layout.number)}</title>
<style>{_CSS}</style>
</head>
<body>
{''.join(pages)}
</body>
</html>
"""


def render_sale_approved_invoice_html(
    invoice: InvoiceResponse,
    *,
    seller_bank_account: str | None = None,
    ksef_xml_bytes: bytes | None = None,
    ksef_environment: str | None = None,
) -> str:
    layout = build_sale_invoice_layout(
        invoice,
        seller_bank_account=seller_bank_account,
        ksef_xml_bytes=ksef_xml_bytes,
        ksef_environment=ksef_environment,
    )
    return render_sale_approved_html(layout)
