"""Testy skróconego zestawienia faktur w e-mailu zakupowym."""
from __future__ import annotations

from decimal import Decimal

from app.services.purchase_email_payment_fields import BankAccountBlock, PurchasePaymentFields
from app.services.purchase_email_payment_render import (
    gross_decimal,
    render_message_invoices_html,
    render_message_invoices_plain,
    render_summary_html,
    render_summary_plain,
    summary_totals,
    summary_totals_sentence,
)
from app.services.purchase_sync_email_notifier import PurchaseSyncEmailNotifier


def _fields(**kwargs) -> PurchasePaymentFields:
    defaults = dict(
        seller_name="PGE Obrót S.A.",
        invoice_number="FV/123/2026",
        sale_date="27.12.2026",
        item_summary="Energia elektryczna",
        gross_copy="1245,67",
        currency="PLN",
        due_terms=("10.01.2027",),
        accounts=(BankAccountBlock(number="00000000000000000000000001"),),
        ksef_number="0000000000-20261227-ABCDEF123456-AB",
        xml_status="ok",
    )
    defaults.update(kwargs)
    return PurchasePaymentFields(**defaults)


def test_one_invoice_summary_and_matching_number() -> None:
    items = [_fields()]
    plain = render_message_invoices_plain(items)
    html = render_message_invoices_html(items)
    assert plain.startswith("1. PGE Obrót S.A. | Energia elektryczna | 1245,67 zł | 10.01.2027")
    assert "Razem faktur 1 na kwotę 1245,67 zł, poniżej dane do przelewów:" in plain
    assert "1. PGE Obrót S.A. | FV/123/2026 | 27.12.2026 | Energia elektryczna" in plain
    assert "<strong>1245,67 zł</strong>" in html
    assert "1. PGE Obrót S.A. | FV/123/2026" in html
    assert plain.index("Razem faktur 1") < plain.index("------------------------------------------------------------")
    assert html.index("Razem faktur 1") < html.index("FV/123/2026")


def test_three_invoices_decimal_sum_matches_details() -> None:
    items = [
        _fields(),
        _fields(
            seller_name="Orange Polska S.A.",
            invoice_number="FV/456/2026",
            sale_date="26.12.2026",
            item_summary="Telekomunikacja",
            gross_copy="189,99",
            due_terms=("09.01.2027",),
        ),
        _fields(
            seller_name="Orlen S.A.",
            invoice_number="FV/789/2026",
            sale_date="26.12.2026",
            item_summary="Paliwo",
            gross_copy="350,00",
            due_terms=("12.01.2027",),
        ),
    ]
    plain = render_message_invoices_plain(items)
    expected = (Decimal("1245.67") + Decimal("189.99") + Decimal("350.00")).quantize(Decimal("0.01"))
    assert expected == Decimal("1785.66")
    assert summary_totals(items) == [("PLN", expected)]
    assert "1. PGE Obrót S.A. | Energia elektryczna | 1245,67 zł | 10.01.2027" in plain
    assert "2. Orange Polska S.A. | Telekomunikacja | 189,99 zł | 09.01.2027" in plain
    assert "3. Orlen S.A. | Paliwo | 350,00 zł | 12.01.2027" in plain
    assert "Razem faktur 3 na kwotę 1785,66 zł, poniżej dane do przelewów:" in plain
    assert "1. PGE Obrót S.A. | FV/123/2026 |" in plain
    assert "2. Orange Polska S.A. | FV/456/2026 |" in plain
    assert "3. Orlen S.A. | FV/789/2026 |" in plain
    for item in items:
        assert f"\n{item.gross_copy}\n" in plain


def test_many_invoices_keep_order_and_numbering() -> None:
    items = [
        _fields(seller_name=f"Dostawca {index}", invoice_number=f"FV/{index}", gross_copy=f"{index},00")
        for index in range(1, 8)
    ]
    plain = render_summary_plain(items)
    for index in range(1, 8):
        assert f"{index}. Dostawca {index} |" in plain
    assert "Razem faktur 7 na kwotę 28,00 zł, poniżej dane do przelewów:" in plain


def test_separate_currency_sums_without_conversion() -> None:
    items = [
        _fields(gross_copy="10,00", currency="PLN"),
        _fields(
            seller_name="EU Vendor",
            invoice_number="FV/EUR",
            gross_copy="20,50",
            currency="EUR",
            item_summary="Licencja",
        ),
        _fields(seller_name="Drugi PLN", invoice_number="FV/PLN2", gross_copy="5,25", currency="PLN"),
    ]
    sentence = summary_totals_sentence(items)
    assert sentence == "Razem faktur 3 na kwotę 15,25 zł oraz 20,50 EUR, poniżej dane do przelewów:"
    html = render_summary_html(items)
    assert "20,50 EUR" in html
    assert "EUR" in render_message_invoices_plain(items)


def test_negative_and_zero_amounts_are_included() -> None:
    items = [
        _fields(gross_copy="0,00", invoice_number="FV/ZERO"),
        _fields(
            seller_name="Korekta",
            invoice_number="FV/KOR",
            gross_copy="-10,50",
            item_summary="Korekta",
        ),
        _fields(seller_name="Zwykła", invoice_number="FV/OK", gross_copy="10,50"),
    ]
    assert gross_decimal(items[1]) == Decimal("-10.50")
    assert summary_totals(items) == [("PLN", Decimal("0.00"))]
    plain = render_summary_plain(items)
    assert "0,00 zł" in plain
    assert "-10,50 zł" in plain
    assert "Razem faktur 3 na kwotę 0,00 zł, poniżej dane do przelewów:" in plain


def test_missing_due_and_multiple_due_terms() -> None:
    missing = _fields(due_terms=(), invoice_number="FV/BRAK")
    multi = _fields(due_terms=("10.01.2027", "12.01.2027"), invoice_number="FV/MULTI")
    plain = render_summary_plain([missing, multi])
    assert "1. PGE Obrót S.A. | Energia elektryczna | 1245,67 zł | Brak danych" in plain
    assert "2. PGE Obrót S.A. | Energia elektryczna | 1245,67 zł | 10.01.2027, 12.01.2027" in plain


def test_long_names_and_multi_item_summary_are_preserved() -> None:
    long_seller = "Bardzo Długa Nazwa Sprzedawcy " * 4
    item = _fields(
        seller_name=long_seller.strip(),
        item_summary="Pierwsza pozycja (+ 2 poz.)",
        invoice_number="FV/LONG",
    )
    plain = render_message_invoices_plain([item])
    html = render_message_invoices_html([item])
    assert long_seller.strip() in plain
    assert "(+ 2 poz.)" in plain
    assert "word-break:break-word" in html
    assert "overflow-wrap:anywhere" in html
    assert long_seller.strip() in html


def test_html_summary_escapes_seller_name() -> None:
    item = _fields(seller_name='Firma <script>alert(1)</script> & Syn')
    html = render_summary_html([item])
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_html_intro_bolds_single_greeting_and_dynamic_hour() -> None:
    intro = (
        "Małgosiu!\n\n"
        "Synchronizacja zakupów z KSeF o godzinie 14:00 została zakończona pomyślnie! "
        "Masz nowe zakupki na fakturę!\n\n"
        "Oto one!\n\n"
    )
    html = PurchaseSyncEmailNotifier._html_intro(intro, "14:00")
    assert html.count("Małgosiu!") == 1
    assert "<strong>Małgosiu!</strong>" in html
    assert "<strong>14:00</strong>" in html
    assert "20:00" not in html
