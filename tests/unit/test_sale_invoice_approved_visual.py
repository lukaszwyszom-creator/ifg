"""Contract tests for the approved sales-invoice visual."""
from __future__ import annotations

import base64
from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4

from app.schemas.invoice import InvoiceItemResponse, InvoiceResponse
from app.services.pdf_service import render_invoice_html, render_invoice_pdf

BANK = "12345678901234567890123456"
BANK_DISPLAY = "12 3456 7890 1234 5678 9012 3456"


def _item(
    *,
    name: str,
    vat_rate: str,
    net: str,
    vat: str,
    gross: str,
    sort_order: int,
    quantity: str = "1",
    unit: str = "szt.",
    unit_price_net: str | None = None,
) -> InvoiceItemResponse:
    return InvoiceItemResponse(
        id=uuid4(),
        name=name,
        quantity=Decimal(quantity),
        unit=unit,
        unit_price_net=Decimal(unit_price_net or net),
        vat_rate=Decimal(vat_rate),
        net_total=Decimal(net),
        vat_total=Decimal(vat),
        gross_total=Decimal(gross),
        sort_order=sort_order,
    )


def _invoice(
    items: list[InvoiceItemResponse],
    *,
    buyer_name: str = "Nabywca Sp. z o.o.",
    remaining: Decimal | None = None,
    ksef: str | None = "9670402857-20260522-ABCDEF000001-11",
) -> InvoiceResponse:
    now = datetime(2026, 5, 22, 12, 0, 0)
    total_net = sum((i.net_total for i in items), Decimal("0"))
    total_vat = sum((i.vat_total for i in items), Decimal("0"))
    total_gross = sum((i.gross_total for i in items), Decimal("0"))
    return InvoiceResponse(
        id=uuid4(),
        status="accepted",
        number_local="FV/16/05/2026",
        issue_date=date(2026, 5, 22),
        sale_date=date(2026, 5, 20),
        due_date=date(2026, 6, 5),
        payment_method="transfer",
        currency="PLN",
        seller_snapshot={
            "name": "Wydawnictwo Ikona",
            "nip": "9670402857",
            "address": "ul. Kossaka 72",
            "postal_code": "85-307",
            "city": "Bydgoszcz",
        },
        buyer_snapshot={
            "name": buyer_name,
            "nip": "6272650175",
            "street": "ul. Tadeusza Kościuszki",
            "building_no": "33",
            "postal_code": "41-500",
            "city": "Chorzów",
        },
        items=items,
        total_net=total_net,
        total_vat=total_vat,
        total_gross=total_gross,
        payment_status="unpaid",
        invoice_type="VAT",
        direction="sale",
        created_at=now,
        updated_at=now,
        remaining_amount=remaining if remaining is not None else total_gross,
        ksef_reference_number=ksef,
    )


def _one() -> InvoiceResponse:
    return _invoice(
        [
            _item(
                name="Kościoły Archidiecezji Częstochowskiej t. III",
                vat_rate="5",
                net="114.29",
                vat="5.71",
                gross="120.00",
                sort_order=1,
            )
        ]
    )


def test_sale_visual_contract_markers() -> None:
    html = render_invoice_html(_one(), seller_bank_account=BANK)
    assert 'data-invoice-template="sale-approved-visual"' in html
    assert "Faktura VAT" in html
    assert "FV/16/05/2026" in html
    assert "Data wystawienia" in html
    assert "Data sprzedaży" in html
    assert "Termin płatności" in html
    assert "Forma płatności" in html
    assert "SPRZEDAWCA" in html
    assert "NABYWCA" in html
    assert "NIP: 9670402857" in html
    assert "ul. Kossaka 72" in html
    assert "85-307 Bydgoszcz" in html
    assert ">Lp.<" in html
    assert "Nazwa towaru / usługi" in html
    assert ">Ilość<" in html
    assert ">JM<" in html
    assert "Cena netto" in html
    assert "Cena brutto" in html
    assert "Wartość netto" in html
    assert "Kwota VAT" in html
    assert "Wartość brutto" in html
    assert ">PODSUMOWANIE<" in html
    assert ">VAT<" in html
    assert 'data-vat-rate="23%"' in html
    assert 'data-vat-rate="5%"' in html
    assert 'data-vat-rate="0%"' in html
    assert 'data-vat-rate="zw."' in html
    assert "Strona 1 / 1" in html
    assert 'class="rail"' in html
    assert "background: #111111" in html
    assert "background: #f4efe4" in html
    assert "sale_invoice_background_locked" not in html


def test_bank_account_is_below_both_nips() -> None:
    html = render_invoice_html(_one(), seller_bank_account=BANK)
    seller_nip = html.index('data-slot="seller_nip"')
    buyer_nip = html.index('data-slot="buyer_nip"')
    bank = html.index('data-slot="bank_account"')
    assert seller_nip < bank
    assert buyer_nip < bank
    assert "RACHUNEK:" in html
    assert BANK_DISPLAY in html
    assert "white-space: nowrap" in html.split(".bank-line")[1].split("}")[0]


def test_vat_amounts_are_right_aligned_and_polish() -> None:
    html = render_invoice_html(_one(), seller_bank_account=BANK)
    css = html.split("table.vat th.num, table.vat td.num")[1].split("}")[0]
    assert "text-align: right" in css
    five = html.split('data-vat-rate="5%"')[1].split("</tr>")[0]
    assert 'class="num"' in five
    assert "114,29" in five
    assert "5,71" in five
    assert "120,00" in five
    empty = html.split('data-vat-rate="23%"')[1].split("</tr>")[0]
    assert empty.count("0,00") == 3


def test_vat_key_never_maps_positive_rate_to_zw() -> None:
    from app.services.sale_invoice_approved_visual import _vat_key

    assert _vat_key(Decimal("23")) == "23%"
    assert _vat_key(Decimal("5")) == "5%"
    assert _vat_key(Decimal("8")) == "8%"
    assert _vat_key(Decimal("0")) == "0%"
    assert _vat_key(Decimal("7")) == "7%"
    assert _vat_key(None) == "zw."
    assert _vat_key(Decimal("8")) != "zw."


def test_vat_summary_keeps_fixed_rows_and_conditional_8() -> None:
    invoice = _invoice(
        [
            _item(
                name="Pozycja 8%",
                vat_rate="8",
                net="100.00",
                vat="8.00",
                gross="108.00",
                sort_order=1,
            ),
            _item(
                name="Pozycja 5%",
                vat_rate="5",
                net="200.00",
                vat="10.00",
                gross="210.00",
                sort_order=2,
            ),
            _item(
                name="Pozycja 0%",
                vat_rate="0",
                net="50.00",
                vat="0.00",
                gross="50.00",
                sort_order=3,
            ),
        ]
    )
    html = render_invoice_html(invoice, seller_bank_account=BANK)
    for label in ("23%", "8%", "5%", "0%", "zw."):
        assert f'data-vat-rate="{label}"' in html
    eight = html.split('data-vat-rate="8%"')[1].split("</tr>")[0]
    assert "100,00" in eight
    assert "8,00" in eight
    assert "108,00" in eight
    zw = html.split('data-vat-rate="zw."')[1].split("</tr>")[0]
    assert zw.count("0,00") == 3
    # 8% must not leak into zw.
    assert "108,00" not in zw


def test_vat_summary_sums_match_items_for_multi_rate() -> None:
    from app.services.sale_invoice_approved_visual import _fixed_vat_rows

    items = [
        _item(name="a", vat_rate="23", net="16.26", vat="3.74", gross="20.00", sort_order=1),
        _item(name="b", vat_rate="5", net="114.29", vat="5.71", gross="120.00", sort_order=2),
        _item(name="c", vat_rate="8", net="100.00", vat="8.00", gross="108.00", sort_order=3),
    ]
    rows = _fixed_vat_rows(items)
    labels = [row.label for row in rows]
    assert labels == ["23%", "8%", "5%", "0%", "zw."]

    def _pl(value: str) -> Decimal:
        return Decimal(value.replace("\xa0", "").replace(" ", "").replace(",", "."))

    bucket_net = sum((_pl(row.net) for row in rows), Decimal("0"))
    bucket_vat = sum((_pl(row.vat) for row in rows), Decimal("0"))
    bucket_gross = sum((_pl(row.gross) for row in rows), Decimal("0"))
    assert bucket_net == sum((i.net_total for i in items), Decimal("0"))
    assert bucket_vat == sum((i.vat_total for i in items), Decimal("0"))
    assert bucket_gross == sum((i.gross_total for i in items), Decimal("0"))


def test_multipage_with_conditional_vat_row_keeps_closing_once() -> None:
    items = [
        _item(
            name=f"Pozycja {i} " + ("opis towaru " * 6),
            vat_rate="8" if i % 3 == 0 else ("23" if i % 2 else "5"),
            net="10.00",
            vat="0.80" if i % 3 == 0 else ("2.30" if i % 2 else "0.50"),
            gross="10.80" if i % 3 == 0 else ("12.30" if i % 2 else "10.50"),
            sort_order=i,
        )
        for i in range(1, 41)
    ]
    html = render_invoice_html(_invoice(items), seller_bank_account=BANK)
    assert html.count('data-page="') >= 2
    assert html.count('data-slot="vat_summary"') == 1
    assert 'data-vat-rate="8%"' in html
    assert 'data-vat-rate="zw."' in html
    last = html.split('data-page-kind="')[-1]
    assert "last" in last.split('"', 1)[0]
    assert "PODSUMOWANIE" in last


def test_amount_due_is_single_bold_line() -> None:
    invoice = _one()
    invoice.remaining_amount = Decimal("5289.00")
    invoice.total_gross = Decimal("5289.00")
    html = render_invoice_html(invoice, seller_bank_account=BANK)
    block = html.split('class="amount-due-line"')[1].split("</div>")[0]
    assert "<br" not in block.lower()
    assert "DO ZAPŁATY:" in block
    assert "5 289,00 zł" in block
    label_css = html.split(".amount-due-label, .amount-due-value")[1].split("}")[0]
    assert "font-weight: 700" in label_css
    line_css = html.split(".amount-due-line")[1].split("}")[0]
    assert "nowrap" in line_css
    header_css = html.split(".section-h, .bank-label, .amount-due-label, .amount-due-value")[1].split("}")[0]
    assert "font-size: 11pt" in header_css


def test_long_buyer_does_not_drop_nip_or_bank() -> None:
    name = "Parafia pw. Najświętszej Maryi Panny Królowej Polski i św. Andrzeja Boboli w Bardzo Długiej Miejscowości"
    invoice = _one()
    invoice.buyer_snapshot = {
        **invoice.buyer_snapshot,
        "name": name,
    }
    html = render_invoice_html(invoice, seller_bank_account=BANK)
    assert name in html
    assert html.index('data-slot="buyer_nip"') < html.index('data-slot="bank_account"')
    assert BANK_DISPLAY in html


def test_multipage_keeps_closing_on_last_page() -> None:
    items = [
        _item(
            name=f"Pozycja {i} " + ("opis towaru " * 6),
            vat_rate="23" if i % 2 else "5",
            net="10.00",
            vat="2.30" if i % 2 else "0.50",
            gross="12.30" if i % 2 else "10.50",
            sort_order=i,
        )
        for i in range(1, 41)
    ]
    html = render_invoice_html(_invoice(items), seller_bank_account=BANK)
    assert html.count('data-page="') >= 2
    assert "Strona 1 /" in html
    assert html.count('data-slot="vat_summary"') == 1
    assert html.count('data-visual-text="amount_due"') == 1
    assert html.count('data-slot="ksef_qr"') == 1
    last = html.split('data-page-kind="')[-1]
    assert "last" in last.split('"', 1)[0]
    assert "PODSUMOWANIE" in html.split('data-page-kind="')[-1]
    from weasyprint import HTML

    pdf = render_invoice_pdf(_invoice(items), seller_bank_account=BANK)
    assert pdf.startswith(b"%PDF-")
    assert len(HTML(string=html).render().pages) == html.count('class="page"')


def test_qr_png_decodes_to_ksef_url() -> None:
    xml = b'<?xml version="1.0"?><Faktura>approved-visual</Faktura>'
    html = render_invoice_html(_one(), seller_bank_account=BANK, ksef_xml_bytes=xml, ksef_environment="test")
    slot = html.split('data-slot="ksef_qr"')[1].split("</div>")[0]
    assert 'data-qr-status="ok"' in html
    assert "qr-test.ksef.mf.gov.pl/invoice/9670402857/22-05-2026/" in slot
    raw_b64 = slot.split("base64,", 1)[1].split('"', 1)[0]
    png = base64.b64decode(raw_b64)
    decoded = _decode_qr(png)
    assert decoded.startswith("https://qr-test.ksef.mf.gov.pl/invoice/9670402857/22-05-2026/")
    assert "9670402857-20260522-ABCDEF000001-11" not in decoded


def test_purchase_invoice_does_not_use_approved_visual() -> None:
    invoice = _one()
    invoice.direction = "purchase"
    html = render_invoice_html(invoice, seller_bank_account=BANK)
    assert 'data-invoice-template="sale-approved-visual"' not in html
    assert 'class="doc-kind">ZAKUP</div>' in html


def test_pdf_header_and_page_count() -> None:
    from weasyprint import HTML

    html = render_invoice_html(_one(), seller_bank_account=BANK)
    pdf = render_invoice_pdf(_one(), seller_bank_account=BANK)
    assert pdf.startswith(b"%PDF-")
    assert len(HTML(string=html).render().pages) == 1


_VISION_SWIFT = r"""
import Foundation
import Vision
import AppKit

let path = CommandLine.arguments[1]
guard let image = NSImage(contentsOf: URL(fileURLWithPath: path)),
      let tiff = image.tiffRepresentation,
      let bitmap = NSBitmapImageRep(data: tiff),
      let cg = bitmap.cgImage else {
    fputs("no-image\n", stderr)
    exit(1)
}
let request = VNDetectBarcodesRequest()
request.symbologies = [.qr]
let handler = VNImageRequestHandler(cgImage: cg, options: [:])
try handler.perform([request])
let values = (request.results as? [VNBarcodeObservation] ?? []).compactMap { $0.payloadStringValue }
if values.isEmpty { exit(2) }
print(values[0])
"""


def _decode_qr(png: bytes) -> str:
    import shutil
    import subprocess
    import tempfile
    from pathlib import Path

    zbar = shutil.which("zbarimg")
    with tempfile.TemporaryDirectory() as tmp:
        image = Path(tmp) / "qr.png"
        image.write_bytes(png)
        if zbar:
            return subprocess.check_output([zbar, "-q", "--raw", str(image)], text=True).strip()
        source = Path(tmp) / "decode.swift"
        source.write_text(_VISION_SWIFT)
        binary = Path(tmp) / "decode-qr"
        subprocess.check_call(
            ["swiftc", "-O", "-o", str(binary), str(source)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return subprocess.check_output([str(binary), str(image)], text=True).strip()
