"""Generator PDF zestawienia faktur sprzedaży (A4 poziomo, WeasyPrint)."""

from __future__ import annotations

import html
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.services.sales_report_service import (
    KSEF_STATUS_LABELS,
    SalesReportResult,
)

WARSAW = ZoneInfo("Europe/Warsaw")


def _esc(value: object) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _pl_money(value: Decimal | int | float | None) -> str:
    if value is None:
        return "—"
    try:
        d = Decimal(str(value)).quantize(Decimal("0.01"))
    except Exception:
        return "—"
    sign = "-" if d < 0 else ""
    d = abs(d)
    raw = f"{d:.2f}"
    whole, frac = raw.split(".")
    parts: list[str] = []
    while whole:
        parts.append(whole[-3:])
        whole = whole[:-3]
    grouped = " ".join(reversed(parts))
    return f"{sign}{grouped},{frac}"


def _pl_qty(value: Decimal) -> str:
    try:
        d = Decimal(str(value))
    except Exception:
        return "—"
    if d == d.to_integral_value():
        return str(int(d))
    text = format(d.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(".", ",")


def _fmt_date(d, *, with_year: bool) -> str:
    if d is None:
        return "—"
    if with_year:
        return d.strftime("%d.%m.%Y")
    return d.strftime("%d.%m")


def _vat_label(rate: Decimal) -> str:
    """Normalize legacy fraction rates (0.23) and percent rates (23) for display."""
    try:
        d = Decimal(str(rate))
    except Exception:
        return "—"
    # Historical rows may store 0.23 instead of 23.
    if Decimal("0") < d <= Decimal("1"):
        d = (d * Decimal("100")).quantize(Decimal("0.01"))
    if d == d.to_integral_value():
        return f"{int(d)}%"
    text = format(d.normalize(), "f").rstrip("0").rstrip(".")
    return f"{text.replace('.', ',')}%"


def render_sales_report_html(
    report: SalesReportResult,
    *,
    company: dict,
    generated_at: datetime | None = None,
) -> str:
    generated_at = generated_at or datetime.now(WARSAW)
    if generated_at.tzinfo is None:
        generated_at = generated_at.replace(tzinfo=WARSAW)
    else:
        generated_at = generated_at.astimezone(WARSAW)

    f = report.filters
    years = {ln.issue_date.year for ln in report.lines if ln.issue_date}
    years |= {f.issue_date_from.year, f.issue_date_to.year}
    multi_year = len(years) > 1

    company_name = company.get("name") or "—"
    company_nip = company.get("nip") or "—"
    company_city = company.get("city") or ""
    company_addr_parts = [
        " ".join(
            p
            for p in [
                company.get("street") or "",
                company.get("building_no") or "",
                f"/{company['apartment_no']}" if company.get("apartment_no") else "",
            ]
            if p
        ).strip(),
        " ".join(
            p for p in [company.get("postal_code") or "", company_city] if p
        ).strip(),
    ]
    company_addr = ", ".join(p for p in company_addr_parts if p)

    filter_bits = [
        f"Data wystawienia: {_fmt_date(f.issue_date_from, with_year=True)} – {_fmt_date(f.issue_date_to, with_year=True)}"
    ]
    if f.number_from or f.number_to:
        filter_bits.append(
            f"Numer: {f.number_from or '…'} – {f.number_to or '…'}"
        )
    if f.product_key:
        pname, punit = f.product_key.split("||", 1) if "||" in f.product_key else (f.product_key, "—")
        filter_bits.append(f"Towar: {pname} ({punit})")
    else:
        filter_bits.append("Towar: wszystkie")
    if f.payment_method == "cash":
        filter_bits.append("Forma płatności: gotówka")
    elif f.payment_method == "transfer":
        filter_bits.append("Forma płatności: przelew")
    elif f.payment_method == "other":
        filter_bits.append("Forma płatności: pozostałe")
    else:
        filter_bits.append("Forma płatności: wszystkie")
    if f.ksef_status:
        filter_bits.append(
            f"Status KSeF: {KSEF_STATUS_LABELS.get(f.ksef_status, f.ksef_status)}"
        )
    else:
        filter_bits.append("Status KSeF: wszystkie")
    sort_labels = {"number": "numer faktury", "buyer": "kontrahent", "product": "towar"}
    filter_bits.append(f"Sortowanie: {sort_labels.get(f.sort_by, f.sort_by)}")

    currency_label = ", ".join(report.currencies) if report.currencies else "PLN"

    rows_html: list[str] = []
    zebra = False
    for ln in report.lines:
        if ln.is_first_of_invoice:
            zebra = not zebra
        row_class = "inv-a" if zebra else "inv-b"
        if ln.is_first_of_invoice:
            inv_cell = (
                f"<div class='inv-num'>{_esc(ln.number_local)}</div>"
                f"<div class='inv-meta'>{_esc(_fmt_date(ln.issue_date, with_year=multi_year))}"
                f" · {_esc(ln.ksef_status_label)}</div>"
            )
            buyer_cell = (
                f"<div class='buyer-name'>{_esc(ln.buyer_name)}</div>"
                f"<div class='buyer-nip'>NIP {_esc(ln.buyer_nip)}</div>"
            )
            pay_cell = _esc(ln.payment_method_label)
            paid_cell = _esc(_pl_money(ln.paid_amount))
            rem_cell = _esc(_pl_money(ln.remaining_amount))
            due_cell = _esc(_fmt_date(ln.due_date, with_year=multi_year))
            lp_cell = str(ln.invoice_index)
        else:
            inv_cell = "<div class='cont'>↳ kont.</div>"
            buyer_cell = ""
            pay_cell = ""
            paid_cell = ""
            rem_cell = ""
            due_cell = ""
            lp_cell = ""

        rows_html.append(
            f"<tr class='{row_class}'>"
            f"<td class='c'>{lp_cell}</td>"
            f"<td>{inv_cell}</td>"
            f"<td>{buyer_cell}</td>"
            f"<td class='wrap'>{_esc(ln.product_name)}</td>"
            f"<td class='n'>{_esc(_pl_qty(ln.quantity))}&nbsp;{_esc(ln.unit)}</td>"
            f"<td class='n'>{_esc(_pl_money(ln.unit_price_net))}</td>"
            f"<td class='n'>{_esc(_pl_money(ln.line_net))}</td>"
            f"<td class='c'>{_esc(_vat_label(ln.vat_rate))}</td>"
            f"<td class='n'>{_esc(_pl_money(ln.line_vat))}</td>"
            f"<td class='n'>{_esc(_pl_money(ln.line_gross))}</td>"
            f"<td class='c'>{pay_cell}</td>"
            f"<td class='n'>{paid_cell}</td>"
            f"<td class='n'>{rem_cell}</td>"
            f"<td class='c'>{due_cell}</td>"
            f"</tr>"
        )

    if not rows_html:
        rows_html.append(
            "<tr><td colspan='14' class='empty'>Brak faktur spełniających wybrane kryteria.</td></tr>"
        )

    multi_currency = len(report.currencies or []) > 1
    product_rows = []
    for p in report.product_totals:
        name_cell = _esc(p.product_name)
        if multi_currency:
            name_cell = f"{name_cell} <span class='muted'>({_esc(p.currency)})</span>"
        product_rows.append(
            "<tr>"
            f"<td class='wrap'>{name_cell}</td>"
            f"<td class='n'>{_esc(_pl_qty(p.quantity))}&nbsp;{_esc(p.unit)}</td>"
            f"<td class='n'>{_esc(_pl_money(p.net))}</td>"
            f"<td class='n'>{_esc(_pl_money(p.vat))}</td>"
            f"<td class='n'>{_esc(_pl_money(p.gross))}</td>"
            "</tr>"
        )
    if not product_rows:
        product_rows.append(
            "<tr><td colspan='5' class='empty'>Brak pozycji towarowych.</td></tr>"
        )

    financial_blocks: list[str] = []
    for currency in report.currencies or ["PLN"]:
        t = report.totals_by_currency.get(currency, {})
        decl = report.declared_payment_totals.get(currency, {})
        recv = report.received_payment_totals.get(currency, {})
        inv_cnt = int(t.get("invoice_count") or 0)
        financial_blocks.append(
            f"""
            <div class="fin-block">
              <h3>Podsumowanie finansowe — {_esc(currency)}</h3>
              <table class="sum">
                <tr><td>Liczba faktur</td><td class="n">{inv_cnt}</td></tr>
                <tr><td>Sprzedaż netto</td><td class="n">{_esc(_pl_money(t.get('net')))}</td></tr>
                <tr><td>VAT</td><td class="n">{_esc(_pl_money(t.get('vat')))}</td></tr>
                <tr><td>Sprzedaż brutto</td><td class="n">{_esc(_pl_money(t.get('gross')))}</td></tr>
                <tr><td>Suma wpłat</td><td class="n">{_esc(_pl_money(t.get('paid')))}</td></tr>
                <tr><td>Pozostało do zapłaty</td><td class="n">{_esc(_pl_money(t.get('remaining')))}</td></tr>
              </table>
              <div class="fin-grid">
                <div>
                  <h4>A. Wartość faktur wg zadeklarowanej formy płatności</h4>
                  <table class="sum">
                    <tr><td>Gotówka</td><td class="n">{_esc(_pl_money(decl.get('cash')))}</td></tr>
                    <tr><td>Przelew</td><td class="n">{_esc(_pl_money(decl.get('transfer')))}</td></tr>
                    <tr><td>Pozostałe</td><td class="n">{_esc(_pl_money(decl.get('other')))}</td></tr>
                  </table>
                </div>
                <div>
                  <h4>B. Rzeczywiście otrzymane wpłaty</h4>
                  <table class="sum">
                    <tr><td>Gotówka</td><td class="n">{_esc(_pl_money(recv.get('cash')))}</td></tr>
                    <tr><td>Przelew</td><td class="n">{_esc(_pl_money(recv.get('transfer')))}</td></tr>
                    <tr><td>Nieustalone</td><td class="n">{_esc(_pl_money(recv.get('unknown')))}</td></tr>
                  </table>
                  <p class="note">Forma wpłaty nie jest utożsamiana z formą zadeklarowaną na fakturze.</p>
                </div>
              </div>
            </div>
            """
        )

    ksef_lines = "".join(
        f"<tr><td>{_esc(KSEF_STATUS_LABELS.get(st, st))}</td>"
        f"<td class='n'>{cnt}</td></tr>"
        for st, cnt in sorted(report.ksef_status_counts.items())
    )
    ksef_block = f"""
            <div class="fin-block">
              <h3>Liczba faktur według statusów KSeF</h3>
              <table class="sum">
                {ksef_lines or "<tr><td colspan='2' class='empty'>—</td></tr>"}
              </table>
            </div>
            """
    financial_blocks.append(ksef_block)

    notes_html = "".join(f"<li>{_esc(n)}</li>" for n in report.filter_notes)

    return f"""<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="utf-8"/>
<title>Zestawienie faktur sprzedaży</title>
<style>
  @page {{
    size: A4 landscape;
    margin: 12mm 10mm 14mm 10mm;
    @bottom-center {{
      content: "Strona " counter(page) " / " counter(pages);
      font-size: 8pt;
      color: #444;
      font-family: "DejaVu Sans", "Liberation Sans", sans-serif;
    }}
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: "DejaVu Sans", "Liberation Sans", sans-serif;
    font-size: 8.5pt;
    color: #111;
    background: #fff;
  }}
  h1 {{
    font-size: 16pt;
    margin: 0 0 4pt 0;
    font-weight: 700;
  }}
  h2 {{ font-size: 11pt; margin: 14pt 0 6pt; }}
  h3 {{ font-size: 10pt; margin: 10pt 0 4pt; }}
  h4 {{ font-size: 9pt; margin: 8pt 0 3pt; }}
  .brand {{
    display: flex;
    justify-content: space-between;
    gap: 12pt;
    margin-bottom: 8pt;
    border-bottom: 1.5pt solid #1a1a1a;
    padding-bottom: 6pt;
  }}
  .brand-left .ifg {{
    font-size: 11pt;
    font-weight: 700;
    letter-spacing: 0.04em;
  }}
  .muted {{ color: #444; font-size: 8pt; }}
  .meta {{
    margin: 4pt 0 8pt;
    font-size: 8pt;
    line-height: 1.35;
  }}
  .meta strong {{ font-weight: 600; }}
  table.main {{
    width: 100%;
    border-collapse: collapse;
    table-layout: fixed;
  }}
  table.main thead {{ display: table-header-group; }}
  table.main th {{
    background: #1f2933;
    color: #fff;
    font-weight: 600;
    font-size: 7.5pt;
    padding: 4pt 3pt;
    text-align: left;
    vertical-align: bottom;
    border: 0.4pt solid #1f2933;
  }}
  table.main td {{
    padding: 3pt;
    vertical-align: top;
    border: 0.3pt solid #d0d5dd;
    font-size: 7.8pt;
    word-wrap: break-word;
    overflow-wrap: anywhere;
  }}
  tr.inv-a td {{ background: #ffffff; }}
  tr.inv-b td {{ background: #f3f5f7; }}
  td.n, th.n {{ text-align: right; font-variant-numeric: tabular-nums; }}
  td.c, th.c {{ text-align: center; }}
  td.wrap {{ word-break: break-word; }}
  .inv-num {{ font-weight: 700; }}
  .inv-meta, .buyer-nip, .cont {{ color: #555; font-size: 7.2pt; }}
  .buyer-name {{ font-weight: 600; }}
  .empty {{ text-align: center; color: #666; padding: 10pt; }}
  table.prod, table.sum {{
    width: 100%;
    border-collapse: collapse;
    margin-top: 4pt;
  }}
  table.prod th, table.sum th {{
    background: #1f2933;
    color: #fff;
    font-size: 8pt;
    padding: 4pt;
    text-align: left;
  }}
  table.prod td, table.sum td {{
    border: 0.3pt solid #d0d5dd;
    padding: 3pt 4pt;
    font-size: 8pt;
  }}
  .fin-grid {{
    display: flex;
    gap: 16pt;
  }}
  .fin-grid > div {{ flex: 1; }}
  .note {{ font-size: 7.5pt; color: #555; margin: 3pt 0 0; }}
  ul.notes {{ margin: 4pt 0 0 14pt; padding: 0; font-size: 7.5pt; color: #444; }}
  .avoid-break {{ break-inside: avoid; page-break-inside: avoid; }}
</style>
</head>
<body>
  <div class="brand">
    <div class="brand-left">
      <div class="ifg">IFG</div>
      <h1>Zestawienie faktur sprzedaży</h1>
      <div class="muted">{_esc(company_name)} · NIP {_esc(company_nip)}</div>
      <div class="muted">{_esc(company_addr)}</div>
    </div>
    <div class="brand-right muted" style="text-align:right">
      <div>Wygenerowano: {_esc(generated_at.strftime("%d.%m.%Y %H:%M"))} (Europe/Warsaw)</div>
      <div>Faktury: {report.invoice_count}</div>
      <div>Pozycje: {report.line_count}</div>
      <div>Waluta: {_esc(currency_label)}</div>
    </div>
  </div>

  <div class="meta">
    <strong>Zastosowane filtry:</strong> {_esc(" · ".join(filter_bits))}
  </div>
  {"<ul class='notes'>" + notes_html + "</ul>" if notes_html else ""}

  <table class="main">
    <colgroup>
      <col style="width:3%"/>
      <col style="width:11%"/>
      <col style="width:14%"/>
      <col style="width:16%"/>
      <col style="width:7%"/>
      <col style="width:7%"/>
      <col style="width:7%"/>
      <col style="width:4%"/>
      <col style="width:6%"/>
      <col style="width:7%"/>
      <col style="width:5%"/>
      <col style="width:6%"/>
      <col style="width:6%"/>
      <col style="width:5%"/>
    </colgroup>
    <thead>
      <tr>
        <th class="c">Lp.</th>
        <th>Nr faktury / Data / KSeF</th>
        <th>Nabywca / NIP</th>
        <th>Towar</th>
        <th class="n">Ilość</th>
        <th class="n">Cena jedn. netto</th>
        <th class="n">Netto poz.</th>
        <th class="c">VAT %</th>
        <th class="n">VAT poz.</th>
        <th class="n">Brutto poz.</th>
        <th class="c">Forma</th>
        <th class="n">Wpłata FV</th>
        <th class="n">Do zapłaty FV</th>
        <th class="c">Termin</th>
      </tr>
    </thead>
    <tbody>
      {"".join(rows_html)}
    </tbody>
  </table>

  <div class="avoid-break">
    <h2>Podsumowanie według towarów</h2>
    <table class="prod">
      <thead>
        <tr>
          <th>Towar</th>
          <th class="n">Ilość / JM</th>
          <th class="n">Netto</th>
          <th class="n">VAT</th>
          <th class="n">Brutto</th>
        </tr>
      </thead>
      <tbody>
        {"".join(product_rows)}
      </tbody>
    </table>
  </div>

  {"".join(financial_blocks)}
</body>
</html>
"""


def render_sales_report_pdf(
    report: SalesReportResult,
    *,
    company: dict,
    generated_at: datetime | None = None,
) -> bytes:
    from weasyprint import HTML

    html_doc = render_sales_report_html(
        report, company=company, generated_at=generated_at
    )
    return HTML(string=html_doc, base_url=".").write_pdf()


def suggested_filename(issue_date_from, issue_date_to) -> str:
    return (
        f"IFG_Zestawienie_sprzedazy_"
        f"{issue_date_from.isoformat()}_{issue_date_to.isoformat()}.pdf"
    )
