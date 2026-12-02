"""Testy HTML/PDF faktury — modern A4 template, bank, formatowanie, escape."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4

from app.schemas.invoice import InvoiceItemResponse, InvoiceResponse
from app.services.pdf_service import (
    render_invoice_html,
    render_invoice_pdf,
    resolve_seller_bank_account_for_render,
)

VALID_BANK = "12345678901234567890123456"
VALID_BANK_DISPLAY = "12 3456 7890 1234 5678 9012 3456"


def _item(
    *,
    name: str = "Książka",
    quantity: str = "60",
    unit: str = "szt.",
    unit_price_net: str = "114.29",
    vat_rate: str = "5",
    net_total: str = "6857.14",
    vat_total: str = "342.86",
    gross_total: str = "7200.00",
    sort_order: int = 1,
    isbn: str | None = None,
) -> InvoiceItemResponse:
    return InvoiceItemResponse(
        id=uuid4(),
        name=name,
        quantity=Decimal(quantity),
        unit=unit,
        unit_price_net=Decimal(unit_price_net),
        vat_rate=Decimal(vat_rate),
        net_total=Decimal(net_total),
        vat_total=Decimal(vat_total),
        gross_total=Decimal(gross_total),
        sort_order=sort_order,
        isbn=isbn,
    )


def _sample_invoice(
    *,
    items: list[InvoiceItemResponse] | None = None,
    direction: str = "sale",
    seller_snapshot: dict | None = None,
    buyer_snapshot: dict | None = None,
    invoice_type: str = "VAT",
    correction_reason: str | None = None,
    number_local: str = "FV/1/2026",
    status: str = "ready_for_submission",
) -> InvoiceResponse:
    now = datetime(2026, 5, 22, 12, 0, 0)
    default_items = [_item()]
    resolved_items = items or default_items
    total_net = sum((i.net_total for i in resolved_items), Decimal("0"))
    total_vat = sum((i.vat_total for i in resolved_items), Decimal("0"))
    total_gross = sum((i.gross_total for i in resolved_items), Decimal("0"))
    return InvoiceResponse(
        id=uuid4(),
        status=status,
        number_local=number_local,
        issue_date=date(2026, 5, 22),
        sale_date=date(2026, 5, 22),
        due_date=date(2026, 6, 5),
        payment_method="transfer",
        currency="PLN",
        seller_snapshot=seller_snapshot
        or {
            "name": "Ikona",
            "nip": "9670402857",
            "address": "ul. Kossaka 72",
            "city": "85-307 Bydgoszcz",
        },
        buyer_snapshot=buyer_snapshot
        or {
            "name": "Nabywca",
            "nip": "1234567890",
            "address": "ul. Testowa 1",
            "city": "00-001 Warszawa",
        },
        items=resolved_items,
        total_net=total_net,
        total_vat=total_vat,
        total_gross=total_gross,
        payment_status="unpaid",
        invoice_type=invoice_type,
        correction_reason=correction_reason,
        direction=direction,
        created_at=now,
        updated_at=now,
    )


def test_html_basic_modern_invoice() -> None:
    html = render_invoice_html(_sample_invoice(), seller_bank_account=VALID_BANK)
    # Dynamic document_title slot (0015O-A) + parties + amount.
    assert "FV/1/2026" in html
    assert "Faktura VAT" in html.split('data-visual-text="document_title"')[1].split("</h1>")[0]
    assert "Ikona" in html or "IKONA" in html
    assert "Nabywca" in html
    assert 'data-visual-text="amount_due"' in html
    assert "7 200,00 zł" in html
    assert 'data-invoice-template="sale-approved-visual"' in html
    assert 'data-ifg-bound="yes"' in html


def test_html_hides_ifg_status_badge() -> None:
    html = render_invoice_html(_sample_invoice(status="ready_for_submission"))
    assert "Gotowa do wysyłki" not in html
    assert "badge-ready_for_submission" not in html
    assert "badge-accepted" not in html
    assert "Status:" not in html


def test_html_line_numbers() -> None:
    items = [
        _item(name="A", quantity="1", unit_price_net="10", vat_rate="23",
              net_total="10.00", vat_total="2.30", gross_total="12.30", sort_order=1),
        _item(name="B", quantity="2", unit_price_net="20", vat_rate="23",
              net_total="40.00", vat_total="9.20", gross_total="49.20", sort_order=2),
    ]
    html = render_invoice_html(_sample_invoice(items=items))
    assert '<td class="lp">1</td>' in html
    assert '<td class="lp">2</td>' in html


def test_html_header_kind_sale_purchase_correction() -> None:
    sale = render_invoice_html(_sample_invoice(direction="sale"))
    assert 'data-invoice-template="sale-approved-visual"' in sale
    assert 'data-ifg-bound="yes"' in sale
    assert "seller-compact" not in sale

    purchase = render_invoice_html(_sample_invoice(direction="purchase"))
    assert 'class="doc-kind">ZAKUP</div>' in purchase
    assert 'data-invoice-template="sale-locked"' not in purchase
    assert 'data-invoice-template="sale-elegant"' not in purchase

    kor = render_invoice_html(
        _sample_invoice(direction="sale", invoice_type="KOR", correction_reason="korekta")
    )
    # 0015O-A: dynamic document_title slot over baked underlay (geometry unchanged).
    assert 'data-invoice-template="sale-approved-visual"' in kor
    assert "Faktura korygująca" in kor.split('data-visual-text="document_title"')[1].split("</h1>")[0]
    # Purchase correction keeps classic modern kind label.
    kor_purchase = render_invoice_html(
        _sample_invoice(direction="purchase", invoice_type="KOR", correction_reason="korekta")
    )
    assert 'class="doc-kind">KOREKTA</div>' in kor_purchase


def test_html_header_period_from_sale_date_with_issue_fallback() -> None:
    # Period label (ZAKUP/SPRZEDAŻ month) is classic-modern (purchase) chrome.
    html = render_invoice_html(_sample_invoice(direction="purchase"))
    assert 'class="doc-period">maj 2026</div>' in html

    invoice = _sample_invoice(direction="purchase")
    invoice.sale_date = date(2026, 3, 15)
    invoice.issue_date = date(2026, 5, 22)
    html_sale = render_invoice_html(invoice)
    assert 'class="doc-period">marzec 2026</div>' in html_sale

    invoice_fallback = _sample_invoice(direction="purchase")
    invoice_fallback.sale_date = None  # type: ignore[assignment]
    invoice_fallback.issue_date = date(2026, 11, 1)
    html_fallback = render_invoice_html(invoice_fallback)
    assert 'class="doc-period">listopad 2026</div>' in html_fallback


def test_html_table_column_layout_prefers_name_width() -> None:
    # Purchase keeps classic modern column layout.
    html = render_invoice_html(_sample_invoice(direction="purchase"))
    assert "table.items th.lp" in html
    assert "text-align: left" in html
    assert "table.items th.unit" in html
    assert "width: 5ch" in html
    assert "overflow: hidden" not in html.split("table.items th.unit")[1].split("table.items th.vat-rate")[0]
    assert "table.items th.vat-rate" in html
    assert "width: 2.8em" in html
    assert "table.items th.name" in html
    assert "width: 42%" in html
    assert 'th class="lp">LP</th>' in html
    assert 'th class="unit">JM</th>' in html
    assert 'th class="num vat-rate">VAT</th>' in html
    assert 'th class="name">Nazwa</th>' in html


def test_html_sale_elegant_table_headers() -> None:
    html = render_invoice_html(_sample_invoice(direction="sale"))
    # PAGE_FIRST thead is locked underlay chrome; CSS + item cells still present.
    assert "table.items" in html
    assert 'td class="lp"' in html or 'class="lp"' in html
    assert 'data-qr-status="INCOMPLETE"' in html
    assert 'data-stained-glass="provided"' in html
    assert "STAINED_GLASS_ASSET_REQUIRED" not in html
    assert "data:image/png;base64," in html
    assert 'data-invoice-template="sale-approved-visual"' in html


def test_html_jm_units_not_clipped_in_output() -> None:
    """JM column must render full unit labels (no CSS overflow clipping)."""
    units = ("szt.", "godz.", "opak.", "doba")
    items = [
        _item(
            name=f"Pozycja {u}",
            unit=u,
            quantity="1",
            unit_price_net="10",
            vat_rate="23",
            net_total="10.00",
            vat_total="2.30",
            gross_total="12.30",
            sort_order=i,
        )
        for i, u in enumerate(units, start=1)
    ]
    html = render_invoice_html(_sample_invoice(items=items))
    for unit in units:
        assert f'<td class="jm">{unit}</td>' in html or f'<td class="unit">{unit}</td>' in html


def test_html_seller_buyer_present() -> None:
    html = render_invoice_html(_sample_invoice())
    # Party role labels are on locked underlay; names/NIPs are dynamic fields.
    assert "Ikona" in html
    assert "Nabywca" in html
    assert "NIP: 9670402857" in html
    assert "NIP: 1234567890" in html


def test_html_partial_address_no_none_litter() -> None:
    html = render_invoice_html(
        _sample_invoice(
            buyer_snapshot={
                "name": "Wieś Sp. z o.o.",
                "nip": "5250000000",
                "street": None,
                "building_no": "10",
                "postal_code": "98-331",
                "city": "Prusicko",
                "address": None,
            }
        )
    )
    assert "None" not in html
    assert "null" not in html
    assert "Prusicko 10" in html
    assert "98-331 Prusicko" in html
    assert "<p></p>" not in html


def test_html_structured_address_without_freeform() -> None:
    html = render_invoice_html(
        _sample_invoice(
            seller_snapshot={
                "name": "Firma",
                "nip": "1111111111",
                "street": "ul. Prosta",
                "building_no": "18",
                "apartment_no": "2",
                "postal_code": "00-105",
                "city": "Warszawa",
            }
        )
    )
    assert "ul. Prosta 18 m. 2" in html
    assert "00-105 Warszawa" in html


def test_html_main_totals() -> None:
    # Locked sale: PL thousands; VAT title is underlay chrome; values are dynamic.
    html = render_invoice_html(_sample_invoice())
    assert "7 200,00 zł" in html
    assert 'data-slot="vat_summary"' in html
    assert "6 857,14" in html
    assert "342,86" in html


def test_html_due_to_pay_block() -> None:
    html = render_invoice_html(_sample_invoice(), seller_bank_account=VALID_BANK)
    assert 'data-visual-text="amount_due"' in html
    assert 'class="amount-due-line"' in html
    # Bank/due/payment labels are underlay; dynamic values bound into field slots.
    assert VALID_BANK_DISPLAY in html
    assert "05.06.2026" in html  # due_date DD.MM.YYYY from sample invoice
    assert "Przelew" in html


def _due_amount_from_html(html: str) -> str:
    marker = 'data-visual-text="amount_due"'
    idx = html.index(marker)
    start = html.index(">", idx) + 1
    end = html.index("<", start)
    return html[start:end].strip()


def test_do_zaplaty_unpaid_remaining_equals_gross() -> None:
    invoice = _sample_invoice()
    invoice.total_gross = Decimal("1000.00")
    invoice.remaining_amount = Decimal("1000.00")
    html = render_invoice_html(invoice)
    assert _due_amount_from_html(html) == "1 000,00 zł"


def test_do_zaplaty_partially_paid_uses_remaining() -> None:
    invoice = _sample_invoice()
    invoice.total_gross = Decimal("1000.00")
    invoice.remaining_amount = Decimal("400.00")
    html = render_invoice_html(invoice)
    assert _due_amount_from_html(html) == "400,00 zł"
    assert _due_amount_from_html(html) != "1 000,00 zł"


def test_do_zaplaty_paid_remaining_zero() -> None:
    invoice = _sample_invoice()
    invoice.total_gross = Decimal("1000.00")
    invoice.remaining_amount = Decimal("0.00")
    html = render_invoice_html(invoice)
    assert _due_amount_from_html(html) == "0,00 zł"


def test_do_zaplaty_fallback_when_remaining_none() -> None:
    invoice = _sample_invoice()
    invoice.total_gross = Decimal("1000.00")
    invoice.remaining_amount = None
    html = render_invoice_html(invoice)
    assert _due_amount_from_html(html) == "1 000,00 zł"


def test_html_vat_summary_by_rate() -> None:
    items = [
        _item(name="A", quantity="1", unit_price_net="100", vat_rate="23",
              net_total="100.00", vat_total="23.00", gross_total="123.00", sort_order=1),
        _item(name="B", quantity="1", unit_price_net="100", vat_rate="5",
              net_total="100.00", vat_total="5.00", gross_total="105.00", sort_order=2),
        _item(name="C", quantity="1", unit_price_net="50", vat_rate="0",
              net_total="50.00", vat_total="0.00", gross_total="50.00", sort_order=3),
    ]
    html = render_invoice_html(_sample_invoice(items=items))
    # Column header labels are underlay; dynamic values include rate cells.
    assert 'data-slot="vat_summary"' in html
    assert ">23%<" in html
    assert ">5%<" in html
    assert ">0%<" in html


def test_html_correction_reason_only_for_correction() -> None:
    plain = render_invoice_html(
        _sample_invoice(invoice_type="VAT", correction_reason="Nie powinno się pokazać")
    )
    assert "Przyczyna korekty" not in plain
    assert "Nie powinno się pokazać" not in plain

    kor = render_invoice_html(
        _sample_invoice(
            invoice_type="KOR",
            correction_reason='Błąd stawki <script>alert(1)</script>',
        )
    )
    assert 'data-invoice-template="sale-approved-visual"' in kor
    assert "Faktura korygująca" in kor.split('data-visual-text="document_title"')[1].split("</h1>")[0]
    assert "<script>" not in kor


def test_html_a4_and_multipage_css() -> None:
    html = render_invoice_html(_sample_invoice())
    assert "@page" in html
    assert "size: A4" in html
    assert "break-inside: avoid" in html
    assert "page-break-inside: avoid" in html
    assert "@media print" in html
    assert "print-color-adjust: exact" in html


def test_html_no_unit_gross_price_column_on_purchase() -> None:
    """Purchase classic modern must not show unit Cena brutto (0012/0014 contract)."""
    html = render_invoice_html(_sample_invoice(direction="purchase"))
    assert "Cena brutto" not in html
    assert "Cena netto" in html
    assert "VAT kwota" in html


def test_html_sale_elegant_includes_unit_gross_column() -> None:
    html = render_invoice_html(
        _sample_invoice(
            items=[
                _item(
                    name="Książka wzorcowa",
                    quantity="150",
                    unit_price_net="114.29",
                    vat_rate="5",
                    net_total="17142.86",
                    vat_total="857.14",
                    gross_total="18000.00",
                )
            ]
        )
    )
    # Unit net/gross values are dynamic cells; column titles are underlay chrome.
    assert "114,29" in html
    assert "120,00" in html
    assert "17 142,86" in html
    assert "857,14" in html
    assert "18 000,00" in html
    assert 'class="cbru"' in html or "cbru" in html


def test_html_escapes_names_and_addresses() -> None:
    html = render_invoice_html(
        _sample_invoice(
            seller_snapshot={
                "name": 'Firma <b>X</b> & "Y"',
                "nip": "111",
                "address": '<img src=x onerror=alert(1)>',
                "city": "00-001 Warszawa",
            },
            items=[
                _item(
                    name='Pozycja <script>evil()</script>',
                    quantity="1",
                    unit_price_net="10",
                    vat_rate="23",
                    net_total="10.00",
                    vat_total="2.30",
                    gross_total="12.30",
                )
            ],
        )
    )
    assert "<script>" not in html
    # Stained-glass may embed a safe local PNG; XSS payloads must not become real tags.
    assert "<img src=x" not in html
    assert "<img src=x onerror=" not in html
    assert "&lt;script&gt;" in html
    assert "&lt;b&gt;" in html
    assert "&amp;" in html
    assert "&lt;img src=x onerror=alert(1)&gt;" in html


def test_html_includes_formatted_bank_account() -> None:
    html = render_invoice_html(_sample_invoice(), seller_bank_account=VALID_BANK)
    # Label is underlay; formatted account is a dynamic field.
    assert 'data-slot="bank_account"' in html
    assert VALID_BANK_DISPLAY in html


def test_html_omits_bank_account_when_missing() -> None:
    html = render_invoice_html(_sample_invoice(), seller_bank_account=None)
    bank = html.split('data-slot="bank_account"')[1].split("</div>")[0]
    assert VALID_BANK_DISPLAY not in bank


def test_purchase_omits_company_bank_even_when_configured() -> None:
    invoice = _sample_invoice(direction="purchase")
    bank = resolve_seller_bank_account_for_render(
        invoice,
        company_bank_account=VALID_BANK,
    )
    assert bank is None
    html = render_invoice_html(invoice, seller_bank_account=bank)
    assert "Rachunek bankowy" not in html


def test_purchase_shows_seller_bank_from_snapshot() -> None:
    invoice = _sample_invoice(
        direction="purchase",
        seller_snapshot={
            "name": "Dostawca SA",
            "nip": "1112223344",
            "address": "ul. Dostawcza 1",
            "city": "00-002 Warszawa",
            "bank_account": VALID_BANK,
        },
    )
    bank = resolve_seller_bank_account_for_render(
        invoice,
        company_bank_account=VALID_BANK,
    )
    assert bank == VALID_BANK
    html = render_invoice_html(invoice, seller_bank_account=bank)
    assert VALID_BANK_DISPLAY in html


def test_sale_uses_company_bank_account() -> None:
    invoice = _sample_invoice(direction="sale")
    bank = resolve_seller_bank_account_for_render(
        invoice,
        company_bank_account=VALID_BANK,
    )
    assert bank == VALID_BANK
    html = render_invoice_html(invoice, seller_bank_account=bank)
    assert VALID_BANK_DISPLAY in html


def test_html_quantity_without_decimals() -> None:
    html = render_invoice_html(_sample_invoice())
    assert ">60<" in html
    assert ">60.00<" not in html


def test_html_vat_rate_as_integer_percent() -> None:
    html = render_invoice_html(_sample_invoice())
    assert ">5%<" in html
    assert ">5.00%<" not in html


def test_html_forces_light_paper_against_dark_color_scheme() -> None:
    # Purchase classic modern retains white paper / due-box contract.
    html = render_invoice_html(_sample_invoice(direction="purchase"))
    assert "color-scheme: light" in html
    assert "background: #ffffff" in html
    assert "color: #111111" in html
    assert "@media print" in html
    assert "background: #ffffff !important;" in html
    assert "print-color-adjust: exact;" in html
    assert 'class="due-box"' in html


def test_html_sale_elegant_light_ivory_paper() -> None:
    html = render_invoice_html(_sample_invoice(direction="sale"))
    assert "color-scheme: light" in html
    assert "@media print" in html
    assert "print-color-adjust: exact" in html
    assert 'data-invoice-template="sale-approved-visual"' in html
    assert 'class="amount-due-line"' in html


def test_html_layout_axis_shared_between_dates_and_parties() -> None:
    # Locked layout uses absolute field rects from fields.json (no CSS grid axis).
    html = render_invoice_html(_sample_invoice(direction="sale"))
    assert 'data-slot="issue_date"' in html
    assert 'data-slot="sale_date"' in html
    assert 'data-slot="seller_name"' in html
    assert 'data-slot="buyer_name"' in html


def test_purchase_template_regression_no_elegant_markers() -> None:
    html = render_invoice_html(_sample_invoice(direction="purchase"), seller_bank_account=None)
    assert 'data-invoice-template="sale-elegant"' not in html
    assert 'data-invoice-template="sale-locked"' not in html
    assert "W Y D A W N I C T W O" not in html
    assert "Cena brutto" not in html
    assert 'class="doc-kind">ZAKUP</div>' in html
    assert "7200.00 PLN" in html or "7 200,00 PLN" in html


def test_html_many_items_still_has_repeated_thead_css() -> None:
    items = [
        _item(
            name=f"Pozycja {i} " + ("długa " * 8),
            quantity="1",
            unit_price_net="10",
            vat_rate="23" if i % 2 == 0 else "8",
            net_total="10.00",
            vat_total="2.30" if i % 2 == 0 else "0.80",
            gross_total="12.30" if i % 2 == 0 else "10.80",
            sort_order=i,
        )
        for i in range(1, 55)
    ]
    html = render_invoice_html(_sample_invoice(items=items))
    assert '<td class="lp">1</td>' in html
    assert '<td class="lp">54</td>' in html
    assert "break-inside: avoid" in html
    assert html.count('data-page=') >= 2


def test_preview_and_pdf_share_same_template() -> None:
    invoice = _sample_invoice()
    html = render_invoice_html(invoice, seller_bank_account=VALID_BANK)
    assert 'data-invoice-template="sale-approved-visual"' in html
    assert "@page" in html
    pdf = render_invoice_pdf(invoice, seller_bank_account=VALID_BANK)
    assert pdf.startswith(b"%PDF")
    assert b"%%EOF" in pdf[-1024:]


def test_single_item_invoice_fits_one_pdf_page() -> None:
    """WeasyPrint must keep a short invoice on one A4 page (no grid blow-up)."""
    from weasyprint import HTML

    html = render_invoice_html(_sample_invoice(), seller_bank_account=VALID_BANK)
    pages = HTML(string=html).render().pages
    assert len(pages) == 1


def test_vat_summary_always_has_fixed_rows_including_empty_zw() -> None:
    """Approved visual always prints 23/5/0/zw. Missing rate stays 0,00."""
    items = [
        _item(name="Zero", quantity="1", unit_price_net="100", vat_rate="0",
              net_total="100.00", vat_total="0.00", gross_total="100.00", sort_order=1),
    ]
    html = render_invoice_html(_sample_invoice(items=items))
    assert ">0%<" in html
    assert 'data-vat-rate="zw."' in html
    zw = html.split('data-vat-rate="zw."')[1].split("</tr>")[0]
    assert ">0,00<" in zw
    assert ">np.<" not in html


def test_ksef_qr_renders_only_with_complete_fa3_xml() -> None:
    from app.services.ksef_qr import build_invoice_verification_url, sha256_digest_base64url

    xml = b'<?xml version="1.0"?><Faktura xmlns="http://crd.gov.pl/wzor/2025/06/25/13775/"><P_1>2026-05-22</P_1></Faktura>'
    invoice = _sample_invoice()
    invoice.ksef_reference_number = "9670402857-20260522-ABCDEF000001-11"

    incomplete = render_invoice_html(invoice)
    assert 'data-qr-status="INCOMPLETE"' in incomplete
    assert 'data-qr-status="ok"' not in incomplete
    assert "qr.ksef.mf.gov.pl" not in incomplete
    # Must never encode bare KSeF number as QR payload
    assert f'data-qr-url="{invoice.ksef_reference_number}"' not in incomplete
    # Incomplete QR slot has no <img> (stained-glass PNG is a separate layer)
    qr_block = incomplete.split('data-slot="ksef_qr"')[1].split("</div>")[0]
    assert "<img" not in qr_block
    assert 'data-qr-status="INCOMPLETE"' in incomplete

    complete = render_invoice_html(
        invoice,
        ksef_xml_bytes=xml,
        ksef_environment="test",
    )
    expected = build_invoice_verification_url(
        seller_nip="9670402857",
        issue_date=invoice.issue_date,
        xml_bytes=xml,
        environment="test",
    )
    assert expected is not None
    assert 'data-qr-status="ok"' in complete
    assert f'data-qr-url="{expected.url}"' in complete
    assert "data:image/png;base64," in complete
    assert "https://qr-test.ksef.mf.gov.pl/invoice/9670402857/22-05-2026/" in complete
    assert sha256_digest_base64url(xml) in complete
    assert invoice.ksef_reference_number not in complete.split("data-qr-url=")[1].split('"')[1]


def test_ksef_qr_absent_when_nip_or_date_missing() -> None:
    xml = b"<Faktura>hash-source</Faktura>"
    no_nip = _sample_invoice(seller_snapshot={"name": "Ikona", "nip": ""})
    html = render_invoice_html(no_nip, ksef_xml_bytes=xml, ksef_environment="prod")
    assert 'data-qr-status="INCOMPLETE"' in html
    assert 'data-qr-status="ok"' not in html
    assert "<img" not in html.split('data-slot="ksef_qr"')[1].split("</div>")[0]

    no_date = _sample_invoice()
    no_date.issue_date = None  # type: ignore[assignment]
    html2 = render_invoice_html(no_date, ksef_xml_bytes=xml, ksef_environment="prod")
    assert 'data-qr-status="INCOMPLETE"' in html2
    assert 'data-qr-status="ok"' not in html2
    assert "<img" not in html2.split('data-slot="ksef_qr"')[1].split("</div>")[0]


def test_ksef_qr_payload_matches_official_kod_i_shape() -> None:
    from app.services.ksef_qr import build_invoice_verification_url

    xml = b"<root>official-kod-i</root>"
    payload = build_invoice_verification_url(
        seller_nip="1111111111",
        issue_date=date(2026, 2, 1),
        xml_bytes=xml,
        environment="test",
    )
    assert payload is not None
    assert payload.url.startswith("https://qr-test.ksef.mf.gov.pl/invoice/1111111111/01-02-2026/")
    assert "+" not in payload.hash_base64url
    assert "/" not in payload.hash_base64url
    assert "=" not in payload.hash_base64url


def test_stained_glass_asset_loads_when_file_present(tmp_path, monkeypatch) -> None:
    from app.services import pdf_sale_elegant as elegant

    asset_dir = tmp_path / "invoice"
    asset_dir.mkdir()
    # Minimal valid 1x1 PNG
    png = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
        b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    (asset_dir / "stained_glass.png").write_bytes(png)
    monkeypatch.setattr(elegant, "_ASSET_DIR", asset_dir)

    html = elegant.render_sale_elegant_html(_sample_invoice())
    assert 'data-stained-glass="provided"' in html
    assert "STAINED_GLASS_ASSET_REQUIRED" not in html
    assert "data:image/png;base64," in html
    assert 'class="stained-glass has-asset"' in html
    assert 'class="stained-glass missing-asset"' not in html


def test_stained_glass_placeholder_when_asset_missing(tmp_path, monkeypatch) -> None:
    from app.services import pdf_sale_elegant as elegant

    empty = tmp_path / "invoice_empty"
    empty.mkdir()
    monkeypatch.setattr(elegant, "_ASSET_DIR", empty)
    html = elegant.render_sale_elegant_html(_sample_invoice())
    assert "STAINED_GLASS_ASSET_REQUIRED" in html
    assert 'data-stained-glass="provided"' not in html


def test_stained_glass_repo_asset_in_final_sale_render() -> None:
    """Gate: locked stained_glass_current.png must appear in production sale render."""
    from pathlib import Path

    from app.services.sale_invoice_locked_poc import _GLASS_PNG

    assert Path(_GLASS_PNG).is_file(), f"missing locked glass asset: {_GLASS_PNG}"
    html = render_invoice_html(_sample_invoice(direction="sale"))
    assert 'data-stained-glass="provided"' in html
    assert "STAINED_GLASS_ASSET_REQUIRED" not in html
    assert "stained-glass has-asset" in html
    assert 'data-slot="stained_glass"' in html
    assert 'data-invoice-template="sale-approved-visual"' in html


def test_sale_pdf_smoke_with_real_qr() -> None:
    xml = b'<?xml version="1.0"?><Faktura>smoke-qr</Faktura>'
    invoice = _sample_invoice()
    invoice.ksef_reference_number = "9670402857-20260522-SMOKE0000001-11"
    pdf = render_invoice_pdf(
        invoice,
        seller_bank_account=VALID_BANK,
        ksef_xml_bytes=xml,
        ksef_environment="test",
    )
    assert pdf.startswith(b"%PDF")
    assert b"%%EOF" in pdf[-1024:]


def test_purchase_regression_ignores_ksef_xml_qr_args() -> None:
    xml = b"<Faktura>should-not-appear-on-purchase</Faktura>"
    html = render_invoice_html(
        _sample_invoice(direction="purchase"),
        ksef_xml_bytes=xml,
        ksef_environment="test",
    )
    assert 'data-invoice-template="sale-elegant"' not in html
    assert 'data-invoice-template="sale-locked"' not in html
    assert "data-qr-status" not in html
    assert "qr-test.ksef.mf.gov.pl" not in html
    assert "Cena brutto" not in html
