"""GWO-0018: IFG data bound to approved locked layout (no graphic redesign)."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4

from app.schemas.invoice import InvoiceItemResponse, InvoiceResponse
from app.services.pdf_service import render_invoice_html, render_invoice_pdf
from app.services.sale_invoice_locked_poc import _LOCKED_VAT_RATE_ORDER, _locked_vat_rows_fixed


def _item(**kwargs) -> InvoiceItemResponse:
    defaults = dict(
        id=uuid4(),
        name="Pozycja",
        quantity=Decimal("1"),
        unit="szt.",
        unit_price_net=Decimal("100"),
        vat_rate=Decimal("5"),
        net_total=Decimal("100"),
        vat_total=Decimal("5"),
        gross_total=Decimal("105"),
        sort_order=1,
        isbn=None,
    )
    defaults.update(kwargs)
    return InvoiceItemResponse(**defaults)


def _inv(
    *,
    n_items: int = 1,
    invoice_type: str = "VAT",
    buyer_name: str = "Nabywca",
    remaining: Decimal | None = Decimal("105"),
    vat_rate: Decimal = Decimal("5"),
) -> InvoiceResponse:
    items = []
    for i in range(1, n_items + 1):
        items.append(
            _item(
                name=f"Pozycja {i}",
                sort_order=i,
                vat_rate=vat_rate,
                net_total=Decimal("100"),
                vat_total=(Decimal("100") * vat_rate / Decimal("100")),
                gross_total=Decimal("100") + (Decimal("100") * vat_rate / Decimal("100")),
            )
        )
    total_net = sum((it.net_total for it in items), Decimal("0"))
    total_vat = sum((it.vat_total for it in items), Decimal("0"))
    total_gross = sum((it.gross_total for it in items), Decimal("0"))
    return InvoiceResponse(
        id=uuid4(),
        status="ready_for_submission",
        number_local=f"FV/18/{n_items:04d}",
        issue_date=date(2026, 9, 18),
        sale_date=date(2026, 9, 18),
        due_date=date(2026, 10, 18),
        payment_method="transfer",
        currency="PLN",
        seller_snapshot={"name": "Ikona", "nip": "9670402857", "address": "Pelplin"},
        buyer_snapshot={"name": buyer_name, "nip": "5250000000", "address": "Warszawa"},
        items=items,
        total_net=total_net,
        total_vat=total_vat,
        total_gross=total_gross,
        payment_status="unpaid",
        invoice_type=invoice_type,
        direction="sale",
        created_at=datetime(2026, 9, 18),
        updated_at=datetime(2026, 9, 18),
        remaining_amount=remaining,
        correction_reason="korekta" if invoice_type == "KOR" else None,
        ksef_reference_number="9670402857-20260918-TEST00180001-11",
    )


_BANK = "12345678901234567890123456"
_XML = b'<?xml version="1.0"?><Faktura>0018</Faktura>'


def test_locked_vat_fixed_four_rows_missing_zero() -> None:
    rows = _locked_vat_rows_fixed(
        [("5%", Decimal("100"), Decimal("5"), Decimal("105"))]
    )
    assert [r[0] for r in rows] == list(_LOCKED_VAT_RATE_ORDER)
    by = {r[0]: r for r in rows}
    assert by["5%"][1] == Decimal("100.00")
    assert by["23%"][3] == Decimal("0.00")
    assert by["0%"][3] == Decimal("0.00")
    assert by["zw."][3] == Decimal("0.00")


def test_html_binds_core_slots_and_fixed_vat() -> None:
    html = render_invoice_html(_inv(), seller_bank_account=_BANK, ksef_xml_bytes=_XML)
    assert 'data-slot="document_title"' in html
    assert "FAKTURA VAT" in html
    assert 'data-slot="invoice_number"' in html
    assert "FV/18/0001" in html
    assert 'data-slot="buyer_name"' in html
    assert 'data-dynamic-vat-values="1"' in html
    for label in _LOCKED_VAT_RATE_ORDER:
        assert label in html.split('data-slot="vat_summary"')[1].split("</table>")[0]
    assert 'data-visual-text="amount_due"' in html
    assert "105,00 PLN" in html.split('data-visual-text="amount_due"')[1].split("</div>")[0]
    assert 'data-qr-status="ok"' in html
    assert "KSEF:" in html
    assert "left:18mm" in html  # page-no aligned to APPROVED (bottom-left)


def test_kor_title_and_remaining_override() -> None:
    html = render_invoice_html(
        _inv(invoice_type="KOR", remaining=Decimal("40.00")),
        seller_bank_account=_BANK,
    )
    title = html.split('data-visual-text="document_title"')[1].split("</div>")[0]
    assert "FAKTURA KORYGUJĄCA" in title
    due = html.split('data-visual-text="amount_due"')[1].split("</div>")[0]
    assert "40,00 PLN" in due


def test_long_buyer_stays_in_slot() -> None:
    long = (
        "Bardzo Długa Nazwa Nabywcy Spółka z ograniczoną odpowiedzialnością "
        "Oddział Warszawa Centrum Testowy"
    )
    html = render_invoice_html(
        _inv(buyer_name=long), seller_bank_account=_BANK
    )
    assert long.split()[0] in html
    assert 'data-slot="buyer_name"' in html
    # wrap policy present
    assert "-webkit-line-clamp" in html.split('data-slot="buyer_name"')[1][:500]


def test_multipage_pdf_and_purchase_untouched() -> None:
    pdf = render_invoice_pdf(
        _inv(n_items=50),
        seller_bank_account=_BANK,
        ksef_xml_bytes=_XML,
    )
    assert pdf[:4] == b"%PDF"

    purchase = InvoiceResponse(
        id=uuid4(),
        status="accepted",
        number_local="ZAK/1",
        issue_date=date(2026, 5, 1),
        sale_date=date(2026, 5, 1),
        due_date=date(2026, 5, 15),
        payment_method="transfer",
        currency="PLN",
        seller_snapshot={"name": "S"},
        buyer_snapshot={"name": "B"},
        items=[_item()],
        total_net=Decimal("100"),
        total_vat=Decimal("5"),
        total_gross=Decimal("105"),
        payment_status="unpaid",
        invoice_type="VAT",
        direction="purchase",
        created_at=datetime(2026, 5, 1),
        updated_at=datetime(2026, 5, 1),
    )
    ph = render_invoice_html(purchase)
    assert "sale-locked" not in ph
    assert "ZAKUP" in ph
