"""Testy KSeFMapper — mapowanie faktury do XML FA(3)."""
from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from lxml import etree

from app.domain.enums import InvoiceStatus, InvoiceType
from app.domain.models.invoice import Invoice, InvoiceItem
from app.integrations.ksef.exceptions import KSeFMappingError
from app.integrations.ksef.mapper import KSeFMapper, _NS_FA, _rate_key


# ---------------------------------------------------------------------------
# HELPERS
# ---------------------------------------------------------------------------

def _make_item(
    name: str = "Usługa testowa",
    quantity: str = "1",
    unit: str = "szt.",
    unit_price_net: str = "100.00",
    vat_rate: str = "23",
    net_total: str = "100.00",
    vat_total: str = "23.00",
    gross_total: str = "123.00",
    sort_order: int = 1,
    price_mode: str | None = None,
    unit_price_gross: str | None = None,
) -> InvoiceItem:
    return InvoiceItem(
        name=name,
        quantity=Decimal(quantity),
        unit=unit,
        unit_price_net=Decimal(unit_price_net),
        vat_rate=Decimal(vat_rate),
        net_total=Decimal(net_total),
        vat_total=Decimal(vat_total),
        gross_total=Decimal(gross_total),
        sort_order=sort_order,
        price_mode=price_mode,
        unit_price_gross=(
            Decimal(unit_price_gross) if unit_price_gross is not None else None
        ),
    )


def _make_invoice(
    items: list[InvoiceItem] | None = None,
    issue_date: date | None = None,
    sale_date: date | None = None,
    currency: str = "PLN",
    number_local: str | None = "FV/1/04/2026",
    total_net: str = "100.00",
    total_vat: str = "23.00",
    total_gross: str = "123.00",
    seller_snapshot: dict | None = None,
    buyer_snapshot: dict | None = None,
) -> Invoice:
    now = datetime.now(UTC)
    return Invoice(
        id=uuid4(),
        status=InvoiceStatus.READY_FOR_SUBMISSION,
        issue_date=issue_date or date(2026, 4, 5),
        sale_date=sale_date or date(2026, 4, 5),
        currency=currency,
        number_local=number_local,
        seller_snapshot=seller_snapshot or {
            "nip": "9670402857",
            "name": "Sprzedawca Sp. z o.o.",
            "street": "ul. Testowa",
            "building_no": "1",
            "postal_code": "00-001",
            "city": "Warszawa",
            "country": "PL",
        },
        buyer_snapshot=buyer_snapshot or {
            "nip": "9670402857",
            "name": "Nabywca S.A.",
            "street": "ul. Kupiecka",
            "building_no": "5",
            "apartment_no": "10",
            "postal_code": "30-002",
            "city": "Kraków",
            "country": "PL",
        },
        items=items or [_make_item()],
        total_net=Decimal(total_net),
        total_vat=Decimal(total_vat),
        total_gross=Decimal(total_gross),
        created_at=now,
        updated_at=now,
    )


def _parse_xml(xml_bytes: bytes) -> etree._Element:
    return etree.fromstring(xml_bytes)


def _find(root: etree._Element, *tags: str) -> etree._Element | None:
    """Traversuje elementy po tagach z namespace FA."""
    current = root
    for tag in tags:
        found = current.find(f"{{{_NS_FA}}}{tag}")
        if found is None:
            return None
        current = found
    return current


def _text(root: etree._Element, *tags: str) -> str | None:
    el = _find(root, *tags)
    return el.text if el is not None else None


# ---------------------------------------------------------------------------
# TESTY
# ---------------------------------------------------------------------------


class TestInvoiceToXml:
    def test_returns_bytes(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        assert isinstance(xml, bytes)

    def test_well_formed_xml(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        root = _parse_xml(xml)
        assert root is not None

    def test_root_tag_faktura(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        root = _parse_xml(xml)
        assert root.tag == f"{{{_NS_FA}}}Faktura"

    def test_naglowek_kod_formularza(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        root = _parse_xml(xml)
        assert _text(root, "Naglowek", "KodFormularza") == "FA"

    def test_naglowek_wariant_formularza(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        root = _parse_xml(xml)
        assert _text(root, "Naglowek", "WariantFormularza") == "3"

    def test_naglowek_data_wytworzenia(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice(issue_date=date(2026, 4, 5)))
        root = _parse_xml(xml)
        # FA(3): DataWytworzeniaFa to pełny datetime ISO 8601 UTC, nie sama data
        val = _text(root, "Naglowek", "DataWytworzeniaFa")
        assert val is not None
        assert "T" in val, f"Oczekiwano datetime ISO, otrzymano: {val}"
        assert val.endswith("Z"), f"Oczekiwano UTC Z, otrzymano: {val}"

    def test_fa_currency(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice(currency="EUR"))
        root = _parse_xml(xml)
        assert _text(root, "Fa", "KodWaluty") == "EUR"

    def test_fa_number_local_present(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice(number_local="FV/7/01/2026"))
        root = _parse_xml(xml)
        assert _text(root, "Fa", "P_2") == "FV/7/01/2026"

    def test_fa_number_local_absent(self):
        with pytest.raises(KSeFMappingError, match="P_2"):
            KSeFMapper.invoice_to_xml(_make_invoice(number_local=None))

    def test_fa_issue_date(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice(issue_date=date(2026, 3, 15)))
        root = _parse_xml(xml)
        assert _text(root, "Fa", "P_1") == "2026-03-15"

    def test_fa_platnosc_transfer_and_due_date(self):
        inv = _make_invoice(issue_date=date(2026, 4, 5))
        inv.due_date = date(2026, 4, 19)
        from app.domain.enums import PaymentMethod
        inv.payment_method = PaymentMethod.TRANSFER
        xml = KSeFMapper.invoice_to_xml(inv)
        root = _parse_xml(xml)
        assert _text(root, "Fa", "Platnosc", "TerminPlatnosci", "Termin") == "2026-04-19"
        assert _text(root, "Fa", "Platnosc", "FormaPlatnosci") == "6"

    def test_fa_platnosc_cash(self):
        inv = _make_invoice()
        from app.domain.enums import PaymentMethod
        inv.payment_method = PaymentMethod.CASH
        xml = KSeFMapper.invoice_to_xml(inv)
        root = _parse_xml(xml)
        assert _text(root, "Fa", "Platnosc", "FormaPlatnosci") == "1"

    def test_fa_platnosc_includes_nr_rb_from_seller_snapshot(self):
        bank = "12345678901234567890123456"
        inv = _make_invoice(
            seller_snapshot={
                "nip": "9670402857",
                "name": "Sprzedawca Sp. z o.o.",
                "street": "ul. Testowa",
                "building_no": "1",
                "postal_code": "00-001",
                "city": "Warszawa",
                "country": "PL",
                "bank_account": bank,
            }
        )
        xml = KSeFMapper.invoice_to_xml(inv)
        root = _parse_xml(xml)
        assert _text(root, "Fa", "Platnosc", "RachunekBankowy", "NrRB") == bank
        KSeFMapper.validate_xml_against_xsd(xml)

    def test_fa_platnosc_omits_nr_rb_without_bank_in_snapshot(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        root = _parse_xml(xml)
        assert _find(root, "Fa", "Platnosc", "RachunekBankowy") is None

    def test_fa_sale_date(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice(
            issue_date=date(2026, 3, 15),
            sale_date=date(2026, 3, 10),
        ))
        root = _parse_xml(xml)
        assert _text(root, "Fa", "P_6") == "2026-03-10"

    def test_fa_total_net(self):
        # FA(3): P_13_x pochodzi z sum pozycji, nie z pola total_net faktury
        item = _make_item(net_total="500.00", vat_total="115.00", gross_total="615.00")
        xml = KSeFMapper.invoice_to_xml(
            _make_invoice(items=[item], total_net="500.00", total_vat="115.00", total_gross="615.00")
        )
        root = _parse_xml(xml)
        assert _text(root, "Fa", "P_13_1") == "500.00"

    def test_fa_total_vat(self):
        # FA(3): P_14_x pochodzi z sum pozycji, nie z pola total_vat faktury
        item = _make_item(net_total="500.00", vat_total="115.00", gross_total="615.00")
        xml = KSeFMapper.invoice_to_xml(
            _make_invoice(items=[item], total_net="500.00", total_vat="115.00", total_gross="615.00")
        )
        root = _parse_xml(xml)
        assert _text(root, "Fa", "P_14_1") == "115.00"

    def test_fa_total_gross(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice(total_gross="615.00"))
        root = _parse_xml(xml)
        assert _text(root, "Fa", "P_15") == "615.00"

    def test_fa_rodzaj_faktury(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        root = _parse_xml(xml)
        assert _text(root, "Fa", "RodzajFaktury") == "VAT"


class TestSellerSnapshot:
    def test_seller_nip(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        root = _parse_xml(xml)
        nip = _text(root, "Podmiot1", "DaneIdentyfikacyjne", "NIP")
        assert nip == "9670402857"

    def test_seller_name(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        root = _parse_xml(xml)
        name = _text(root, "Podmiot1", "DaneIdentyfikacyjne", "Nazwa")
        assert name == "Sprzedawca Sp. z o.o."

    def test_seller_city(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        root = _parse_xml(xml)
        adres_l1 = _text(root, "Podmiot1", "Adres", "AdresL1")
        assert "Warszawa" in adres_l1

    def test_seller_postal_code(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        root = _parse_xml(xml)
        adres_l1 = _text(root, "Podmiot1", "Adres", "AdresL1")
        assert "00-001" in adres_l1

    def test_seller_country_default_pl(self):
        seller = {"nip": "9670402857", "name": "Firma", "street": "ul. X", "building_no": "1", "postal_code": "00-001", "city": "Warszawa"}
        xml = KSeFMapper.invoice_to_xml(_make_invoice(seller_snapshot=seller))
        root = _parse_xml(xml)
        country = _text(root, "Podmiot1", "Adres", "KodKraju")
        assert country == "PL"

    def test_seller_no_nip_raises_mapping_error(self):
        # FA(3): brak NIP sprzedawcy jest błędem kontraktu adaptera
        seller = {"name": "Firma bez NIP", "city": "Wrocław"}
        with pytest.raises(KSeFMappingError, match="NIP sprzedawcy"):
            KSeFMapper.invoice_to_xml(_make_invoice(seller_snapshot=seller))


class TestBuyerSnapshot:
    def test_buyer_nip(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        root = _parse_xml(xml)
        nip = _text(root, "Podmiot2", "DaneIdentyfikacyjne", "NIP")
        assert nip == "9670402857"

    def test_buyer_apartment_no(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        root = _parse_xml(xml)
        adres_l1 = _text(root, "Podmiot2", "Adres", "AdresL1")
        assert "m. 10" in adres_l1

    def test_buyer_street_building_in_adres_l1(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        root = _parse_xml(xml)
        adres_l1 = _text(root, "Podmiot2", "Adres", "AdresL1")
        assert "ul. Kupiecka" in adres_l1
        assert "5" in adres_l1


class TestInvoiceItems:
    def test_single_item_row(self):
        item = _make_item(name="Programowanie", quantity="2", sort_order=1)
        xml = KSeFMapper.invoice_to_xml(_make_invoice(items=[item]))
        root = _parse_xml(xml)
        fa = _find(root, "Fa")
        rows = fa.findall(f"{{{_NS_FA}}}FaWiersz")
        assert len(rows) == 1

    def test_multiple_items_count(self):
        items = [
            _make_item(name="A", sort_order=1),
            _make_item(name="B", sort_order=2),
            _make_item(name="C", sort_order=3),
        ]
        xml = KSeFMapper.invoice_to_xml(_make_invoice(items=items))
        root = _parse_xml(xml)
        fa = _find(root, "Fa")
        rows = fa.findall(f"{{{_NS_FA}}}FaWiersz")
        assert len(rows) == 3

    def test_item_name(self):
        item = _make_item(name="Konsulting")
        xml = KSeFMapper.invoice_to_xml(_make_invoice(items=[item]))
        root = _parse_xml(xml)
        fa = _find(root, "Fa")
        row = fa.find(f"{{{_NS_FA}}}FaWiersz")
        assert row.find(f"{{{_NS_FA}}}P_7").text == "Konsulting"

    def test_item_unit(self):
        item = _make_item(unit="godz.")
        xml = KSeFMapper.invoice_to_xml(_make_invoice(items=[item]))
        root = _parse_xml(xml)
        fa = _find(root, "Fa")
        row = fa.find(f"{{{_NS_FA}}}FaWiersz")
        assert row.find(f"{{{_NS_FA}}}P_8A").text == "godz."

    def test_item_quantity_formatted(self):
        item = _make_item(quantity="3.5")
        xml = KSeFMapper.invoice_to_xml(_make_invoice(items=[item]))
        root = _parse_xml(xml)
        fa = _find(root, "Fa")
        row = fa.find(f"{{{_NS_FA}}}FaWiersz")
        assert row.find(f"{{{_NS_FA}}}P_8B").text == "3.50"

    def test_item_unit_price_net(self):
        item = _make_item(unit_price_net="250.00")
        xml = KSeFMapper.invoice_to_xml(_make_invoice(items=[item]))
        root = _parse_xml(xml)
        fa = _find(root, "Fa")
        row = fa.find(f"{{{_NS_FA}}}FaWiersz")
        assert row.find(f"{{{_NS_FA}}}P_9A").text == "250.00"

    def test_item_vat_rate(self):
        item = _make_item(vat_rate="8")
        xml = KSeFMapper.invoice_to_xml(_make_invoice(items=[item]))
        root = _parse_xml(xml)
        fa = _find(root, "Fa")
        row = fa.find(f"{{{_NS_FA}}}FaWiersz")
        assert row.find(f"{{{_NS_FA}}}P_12").text == "8"

    def test_item_sort_order(self):
        item = _make_item(sort_order=42)
        xml = KSeFMapper.invoice_to_xml(_make_invoice(items=[item]))
        root = _parse_xml(xml)
        fa = _find(root, "Fa")
        row = fa.find(f"{{{_NS_FA}}}FaWiersz")
        assert row.find(f"{{{_NS_FA}}}NrWierszaFa").text == "42"

    def test_standard_vat_5_line_has_p11_p12_without_p11a(self):
        """Regresja: krajowa FV VAT 5% — netto + stawka, bez P_11A (art. 106e ust. 7/8)."""
        item = _make_item(
            vat_rate="5",
            unit_price_net="100.00",
            net_total="200.00",
            vat_total="10.00",
            gross_total="210.00",
            price_mode="net",
        )
        xml = KSeFMapper.invoice_to_xml(
            _make_invoice(
                items=[item],
                total_net="200.00",
                total_vat="10.00",
                total_gross="210.00",
            )
        )
        root = _parse_xml(xml)
        fa = _find(root, "Fa")
        row = fa.find(f"{{{_NS_FA}}}FaWiersz")
        assert row.find(f"{{{_NS_FA}}}P_9A").text == "100.00"
        assert row.find(f"{{{_NS_FA}}}P_11").text == "200.00"
        assert row.find(f"{{{_NS_FA}}}P_12").text == "5"
        assert row.find(f"{{{_NS_FA}}}P_9B") is None
        assert row.find(f"{{{_NS_FA}}}P_11A") is None

        child_tags = [el.tag.split("}")[-1] for el in row]
        assert child_tags.index("P_11") < child_tags.index("P_12")
        assert "P_11A" not in child_tags

        KSeFMapper.validate_xml_against_xsd(xml)

    def test_gross_mode_emits_p9b_p11a_without_p9a_p11(self):
        """Art. 106e ust. 7/8: BRUTTO → P_9B/P_11A, bez P_9A/P_11."""
        item = _make_item(
            name="Kościoły t.I",
            quantity="20",
            unit_price_net="114.29",
            vat_rate="5",
            net_total="2285.71",
            vat_total="114.29",
            gross_total="2400.00",
            price_mode="gross",
            unit_price_gross="120.00",
        )
        xml = KSeFMapper.invoice_to_xml(
            _make_invoice(
                items=[item],
                total_net="2285.71",
                total_vat="114.29",
                total_gross="2400.00",
            )
        )
        root = _parse_xml(xml)
        fa = _find(root, "Fa")
        row = fa.find(f"{{{_NS_FA}}}FaWiersz")
        assert row.find(f"{{{_NS_FA}}}P_9B").text == "120.00"
        assert row.find(f"{{{_NS_FA}}}P_11A").text == "2400.00"
        assert row.find(f"{{{_NS_FA}}}P_9A") is None
        assert row.find(f"{{{_NS_FA}}}P_11") is None
        assert row.find(f"{{{_NS_FA}}}P_11Vat").text == "114.29"
        assert row.find(f"{{{_NS_FA}}}P_12").text == "5"
        assert _text(root, "Fa", "P_15") == "2400.00"
        assert _text(root, "Fa", "P_13_3") == "2285.71"
        assert _text(root, "Fa", "P_14_3") == "114.29"
        KSeFMapper.validate_xml_against_xsd(xml)

    def test_gross_mode_qty_50_rounding_integrity(self):
        item = _make_item(
            quantity="50",
            unit_price_net="114.29",
            vat_rate="5",
            net_total="5714.29",
            vat_total="285.71",
            gross_total="6000.00",
            price_mode="gross",
            unit_price_gross="120.00",
        )
        xml = KSeFMapper.invoice_to_xml(
            _make_invoice(
                items=[item],
                total_net="5714.29",
                total_vat="285.71",
                total_gross="6000.00",
            )
        )
        root = _parse_xml(xml)
        row = _find(root, "Fa").find(f"{{{_NS_FA}}}FaWiersz")
        assert row.find(f"{{{_NS_FA}}}P_9B").text == "120.00"
        assert row.find(f"{{{_NS_FA}}}P_11A").text == "6000.00"
        assert _text(root, "Fa", "P_15") == "6000.00"
        KSeFMapper.validate_xml_against_xsd(xml)

    def test_gross_two_lines_fv3_like_stored_totals(self):
        """Dwupozycyjna FV jak FV/3 — zapisane sumy 2285.72/114.28/2400.00."""
        items = [
            _make_item(
                name="Towar - Jesionowo",
                quantity="10",
                unit_price_net="114.29",
                vat_rate="5",
                net_total="1142.86",
                vat_total="57.14",
                gross_total="1200.00",
                sort_order=1,
                price_mode="gross",
                unit_price_gross="120.00",
            ),
            _make_item(
                name="Towar - Frączki",
                quantity="10",
                unit_price_net="114.29",
                vat_rate="5",
                net_total="1142.86",
                vat_total="57.14",
                gross_total="1200.00",
                sort_order=2,
                price_mode="gross",
                unit_price_gross="120.00",
            ),
        ]
        xml = KSeFMapper.invoice_to_xml(
            _make_invoice(
                items=items,
                total_net="2285.72",
                total_vat="114.28",
                total_gross="2400.00",
            )
        )
        root = _parse_xml(xml)
        fa = _find(root, "Fa")
        rows = fa.findall(f"{{{_NS_FA}}}FaWiersz")
        assert len(rows) == 2
        for row in rows:
            assert row.find(f"{{{_NS_FA}}}P_9B").text == "120.00"
            assert row.find(f"{{{_NS_FA}}}P_11A").text == "1200.00"
            assert row.find(f"{{{_NS_FA}}}P_9A") is None
            assert row.find(f"{{{_NS_FA}}}P_11") is None
        # Podsumowanie ze zsumowanych pozycji (aggregate), nie z „zgadywanego” netto.
        assert _text(root, "Fa", "P_13_3") == "2285.72"
        assert _text(root, "Fa", "P_14_3") == "114.28"
        assert _text(root, "Fa", "P_15") == "2400.00"
        KSeFMapper.validate_xml_against_xsd(xml)

    def test_legacy_null_price_mode_keeps_net_fields(self):
        item = _make_item(
            vat_rate="5",
            unit_price_net="100.00",
            net_total="100.00",
            vat_total="5.00",
            gross_total="105.00",
            price_mode=None,
        )
        xml = KSeFMapper.invoice_to_xml(
            _make_invoice(
                items=[item],
                total_net="100.00",
                total_vat="5.00",
                total_gross="105.00",
            )
        )
        root = _parse_xml(xml)
        row = _find(root, "Fa").find(f"{{{_NS_FA}}}FaWiersz")
        assert row.find(f"{{{_NS_FA}}}P_9A") is not None
        assert row.find(f"{{{_NS_FA}}}P_11") is not None
        assert row.find(f"{{{_NS_FA}}}P_9B") is None
        assert row.find(f"{{{_NS_FA}}}P_11A") is None
        KSeFMapper.validate_xml_against_xsd(xml)

    def test_mixed_net_and_gross_lines_xsd_allowed(self):
        """XSD FA(3) dopuszcza różne pola cenowe per FaWiersz."""
        items = [
            _make_item(
                name="Netto",
                quantity="1",
                unit_price_net="100.00",
                vat_rate="23",
                net_total="100.00",
                vat_total="23.00",
                gross_total="123.00",
                sort_order=1,
                price_mode="net",
            ),
            _make_item(
                name="Brutto",
                quantity="10",
                unit_price_net="114.29",
                vat_rate="5",
                net_total="1142.86",
                vat_total="57.14",
                gross_total="1200.00",
                sort_order=2,
                price_mode="gross",
                unit_price_gross="120.00",
            ),
        ]
        xml = KSeFMapper.invoice_to_xml(
            _make_invoice(
                items=items,
                total_net="1242.86",
                total_vat="80.14",
                total_gross="1323.00",
            )
        )
        root = _parse_xml(xml)
        rows = _find(root, "Fa").findall(f"{{{_NS_FA}}}FaWiersz")
        assert rows[0].find(f"{{{_NS_FA}}}P_9A") is not None
        assert rows[0].find(f"{{{_NS_FA}}}P_11A") is None
        assert rows[1].find(f"{{{_NS_FA}}}P_9B") is not None
        assert rows[1].find(f"{{{_NS_FA}}}P_9A") is None
        KSeFMapper.validate_xml_against_xsd(xml)

    def test_gross_mode_missing_unit_price_gross_blocks(self):
        item = _make_item(
            price_mode="gross",
            unit_price_gross=None,
            gross_total="120.00",
            vat_rate="5",
            net_total="114.29",
            vat_total="5.71",
        )
        with pytest.raises(KSeFMappingError, match="unit_price_gross"):
            KSeFMapper.invoice_to_xml(
                _make_invoice(
                    items=[item],
                    total_net="114.29",
                    total_vat="5.71",
                    total_gross="120.00",
                )
            )


class TestValidateXml:
    def test_valid_xml_returns_true(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        assert KSeFMapper.validate_xml(xml) is True

    def test_invalid_xml_raises_mapping_error(self):
        with pytest.raises(KSeFMappingError):
            KSeFMapper.validate_xml(b"<not-closed>")

    def test_empty_bytes_returns_false(self):
        assert KSeFMapper.validate_xml(b"") is False


class TestFA3VatTotals:
    """Testy grupowania sum VAT per stawka."""

    def _make_item_with_rate(self, vat_rate: str, net: str, vat: str,
                              gross: str, sort_order: int = 1) -> InvoiceItem:
        return _make_item(
            vat_rate=vat_rate,
            net_total=net,
            vat_total=vat,
            gross_total=gross,
            sort_order=sort_order,
        )

    def test_single_rate_23_emits_p13_1_p14_1(self):
        item = self._make_item_with_rate("23", "100.00", "23.00", "123.00")
        xml = KSeFMapper.invoice_to_xml(_make_invoice(items=[item], total_net="100.00", total_vat="23.00"))
        root = _parse_xml(xml)
        assert _text(root, "Fa", "P_13_1") == "100.00"
        assert _text(root, "Fa", "P_14_1") == "23.00"
        assert _find(root, "Fa", "P_13_2") is None

    def test_single_rate_8_emits_p13_2_p14_2(self):
        item = self._make_item_with_rate("8", "100.00", "8.00", "108.00")
        xml = KSeFMapper.invoice_to_xml(_make_invoice(items=[item], total_net="100.00", total_vat="8.00", total_gross="108.00"))
        root = _parse_xml(xml)
        assert _text(root, "Fa", "P_13_2") == "100.00"
        assert _text(root, "Fa", "P_14_2") == "8.00"
        assert _find(root, "Fa", "P_13_1") is None

    def test_single_rate_5_emits_p13_3_p14_3(self):
        item = self._make_item_with_rate("5", "200.00", "10.00", "210.00")
        xml = KSeFMapper.invoice_to_xml(_make_invoice(items=[item], total_net="200.00", total_vat="10.00", total_gross="210.00"))
        root = _parse_xml(xml)
        assert _text(root, "Fa", "P_13_3") == "200.00"
        assert _text(root, "Fa", "P_14_3") == "10.00"

    def test_single_rate_0_emits_p13_6_1(self):
        item = self._make_item_with_rate("0", "500.00", "0.00", "500.00")
        xml = KSeFMapper.invoice_to_xml(_make_invoice(items=[item], total_net="500.00", total_vat="0.00", total_gross="500.00"))
        root = _parse_xml(xml)
        assert _text(root, "Fa", "P_13_6_1") == "500.00"
        assert _find(root, "Fa", "P_14_4") is None

    def test_two_rates_emits_both_groups(self):
        item23 = self._make_item_with_rate("23", "100.00", "23.00", "123.00", sort_order=1)
        item8 = self._make_item_with_rate("8", "200.00", "16.00", "216.00", sort_order=2)
        xml = KSeFMapper.invoice_to_xml(_make_invoice(
            items=[item23, item8],
            total_net="300.00", total_vat="39.00", total_gross="339.00",
        ))
        root = _parse_xml(xml)
        assert _text(root, "Fa", "P_13_1") == "100.00"
        assert _text(root, "Fa", "P_14_1") == "23.00"
        assert _text(root, "Fa", "P_13_2") == "200.00"
        assert _text(root, "Fa", "P_14_2") == "16.00"

    def test_multiple_items_same_rate_sums_correctly(self):
        i1 = self._make_item_with_rate("23", "100.00", "23.00", "123.00", sort_order=1)
        i2 = self._make_item_with_rate("23", "200.00", "46.00", "246.00", sort_order=2)
        xml = KSeFMapper.invoice_to_xml(_make_invoice(
            items=[i1, i2], total_net="300.00", total_vat="69.00", total_gross="369.00",
        ))
        root = _parse_xml(xml)
        assert _text(root, "Fa", "P_13_1") == "300.00"
        assert _text(root, "Fa", "P_14_1") == "69.00"


class TestFA3P6DeliveryDate:
    """Testy pola P_6 (data dostawy) w FA(3)."""

    def test_p6_emitted_when_sale_date_differs_from_issue_date(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice(
            issue_date=date(2026, 4, 10),
            sale_date=date(2026, 4, 8),
        ))
        root = _parse_xml(xml)
        assert _text(root, "Fa", "P_6") == "2026-04-08"

    def test_p6_not_emitted_when_sale_date_equals_issue_date(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice(
            issue_date=date(2026, 4, 10),
            sale_date=date(2026, 4, 10),
        ))
        root = _parse_xml(xml)
        assert _find(root, "Fa", "P_6") is None

    def test_p6_uses_delivery_date_when_set(self):
        now = datetime.now(UTC)
        inv = Invoice(
            id=uuid4(),
            status=InvoiceStatus.READY_FOR_SUBMISSION,
            issue_date=date(2026, 4, 10),
            sale_date=date(2026, 4, 9),
            delivery_date=date(2026, 4, 7),
            currency="PLN",
            number_local="FV/1/04/2026",
            seller_snapshot={"nip": "9670402857", "name": "S", "street": "ul. X", "building_no": "1", "postal_code": "00-001", "city": "Warszawa"},
            buyer_snapshot={"nip": "9670402857", "name": "B", "street": "ul. Y", "building_no": "2", "postal_code": "00-002", "city": "Kraków"},
            items=[_make_item()],
            total_net=Decimal("100.00"),
            total_vat=Decimal("23.00"),
            total_gross=Decimal("123.00"),
            created_at=now,
            updated_at=now,
        )
        xml = KSeFMapper.invoice_to_xml(inv)
        root = _parse_xml(xml)
        assert _text(root, "Fa", "P_6") == "2026-04-07"

    def test_p6_not_emitted_when_delivery_date_equals_issue_date(self):
        now = datetime.now(UTC)
        inv = Invoice(
            id=uuid4(),
            status=InvoiceStatus.READY_FOR_SUBMISSION,
            issue_date=date(2026, 4, 10),
            sale_date=date(2026, 4, 8),
            delivery_date=date(2026, 4, 10),  # równa issue_date
            currency="PLN",
            number_local="FV/1/04/2026",
            seller_snapshot={"nip": "9670402857", "name": "S", "street": "ul. X", "building_no": "1", "postal_code": "00-001", "city": "Warszawa"},
            buyer_snapshot={"nip": "9670402857", "name": "B", "street": "ul. Y", "building_no": "2", "postal_code": "00-002", "city": "Kraków"},
            items=[_make_item()],
            total_net=Decimal("100.00"),
            total_vat=Decimal("23.00"),
            total_gross=Decimal("123.00"),
            created_at=now,
            updated_at=now,
        )
        xml = KSeFMapper.invoice_to_xml(inv)
        root = _parse_xml(xml)
        assert _find(root, "Fa", "P_6") is None


class TestRateKey:
    """Testy helpera _rate_key."""

    def test_23_percent(self):
        assert _rate_key(Decimal("23")) == "23"

    def test_23_decimal(self):
        assert _rate_key(Decimal("23.00")) == "23"

    def test_8_percent(self):
        assert _rate_key(Decimal("8")) == "8"

    def test_5_percent(self):
        assert _rate_key(Decimal("5")) == "5"

    def test_0_percent(self):
        assert _rate_key(Decimal("0")) == "0"


class TestExceptions:
    def test_ksef_exceptions_importable(self):
        from app.integrations.ksef.exceptions import (
            KSeFError,
            KSeFAuthError,
            KSeFClientError,
            KSeFMappingError,
            KSeFSessionError,
        )
        assert issubclass(KSeFMappingError, KSeFError)
        assert issubclass(KSeFSessionError, KSeFError)

    def test_ksef_client_error_is_exception(self):
        from app.integrations.ksef.exceptions import KSeFClientError
        err = KSeFClientError("test", status_code=500, transient=True)
        assert str(err) == "test"
        assert err.transient is True


class TestMappingValidation:
    """Testy kontraktu adaptera — walidacja przed budową XML FA(3)."""

    def test_missing_seller_nip_raises_mapping_error(self):
        seller = {"name": "Firma bez NIP", "city": "Warszawa"}
        with pytest.raises(KSeFMappingError, match="NIP sprzedawcy"):
            KSeFMapper.invoice_to_xml(_make_invoice(seller_snapshot=seller))

    def test_empty_items_raises_mapping_error(self):
        now = datetime.now(UTC)
        inv = Invoice(
            id=uuid4(),
            status=InvoiceStatus.READY_FOR_SUBMISSION,
            issue_date=date(2026, 4, 5),
            sale_date=date(2026, 4, 5),
            currency="PLN",
            number_local="FV/1/04/2026",
            seller_snapshot={"nip": "9670402857", "name": "S", "street": "ul. X", "building_no": "1", "postal_code": "00-001", "city": "Warszawa"},
            buyer_snapshot={"nip": "9670402857", "name": "B", "street": "ul. Y", "building_no": "2", "postal_code": "00-002", "city": "Kraków"},
            items=[],  # pusta lista — powinno rzucić KSeFMappingError
            total_net=Decimal("0"),
            total_vat=Decimal("0"),
            total_gross=Decimal("0"),
            created_at=now,
            updated_at=now,
        )
        with pytest.raises(KSeFMappingError, match="pozycji"):
            KSeFMapper.invoice_to_xml(inv)

    def test_valid_invoice_does_not_raise(self):
        # Pozytywny: poprawna faktura nie rzuca wyjątku
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        assert xml is not None

    def test_mapping_error_is_ksef_error(self):
        from app.integrations.ksef.exceptions import KSeFError
        assert issubclass(KSeFMappingError, KSeFError)


# ---------------------------------------------------------------------------
# NOWE TESTY FA(3) — NIP, sumy, Adnotacje, RodzajFaktury, korekty
# ---------------------------------------------------------------------------

def _make_invoice_with_type(
    invoice_type: InvoiceType,
    correction_of_ksef_number: str | None = None,
    correction_of_invoice_id=None,
    correction_reason: str | None = None,
    items: list[InvoiceItem] | None = None,
) -> Invoice:
    """Pomocnik do budowy faktury z określonym typem."""
    now = datetime.now(UTC)
    return Invoice(
        id=uuid4(),
        status=InvoiceStatus.READY_FOR_SUBMISSION,
        issue_date=date(2026, 4, 5),
        sale_date=date(2026, 4, 5),
        currency="PLN",
        number_local="FV/1/04/2026",
        seller_snapshot={
            "nip": "9670402857",
            "name": "Sprzedawca Sp. z o.o.",
            "street": "ul. Testowa",
            "building_no": "1",
            "postal_code": "00-001",
            "city": "Warszawa",
            "country": "PL",
        },
        buyer_snapshot={
            "nip": "9670402857",
            "name": "Nabywca Sp. z o.o.",
            "street": "ul. Kupiecka",
            "building_no": "2",
            "postal_code": "30-002",
            "city": "Kraków",
            "country": "PL",
        },
        items=items or [_make_item()],
        total_net=Decimal("100.00"),
        total_vat=Decimal("23.00"),
        total_gross=Decimal("123.00"),
        created_at=now,
        updated_at=now,
        invoice_type=invoice_type,
        correction_of_ksef_number=correction_of_ksef_number,
        correction_of_invoice_id=correction_of_invoice_id,
        correction_reason=correction_reason,
    )


class TestNIPValidation:
    """Walidacja NIP — FA(3) wymaga dokładnie 10 cyfr."""

    def test_valid_10_digit_nip_passes(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice(seller_snapshot={
            "nip": "9670402857", "name": "Firma", "street": "ul. X", "building_no": "1", "postal_code": "00-001", "city": "Warszawa"
        }))
        assert xml is not None

    def test_9_digit_nip_raises(self):
        with pytest.raises(KSeFMappingError, match="NIP sprzedawcy"):
            KSeFMapper.invoice_to_xml(_make_invoice(seller_snapshot={
                "nip": "123456789", "name": "Firma"  # 9 cyfr
            }))

    def test_11_digit_nip_raises(self):
        with pytest.raises(KSeFMappingError, match="NIP sprzedawcy"):
            KSeFMapper.invoice_to_xml(_make_invoice(seller_snapshot={
                "nip": "12345678901", "name": "Firma"  # 11 cyfr
            }))

    def test_nip_with_dashes_is_normalized(self):
        """NIP ze spacjami/kreskami jest normalizowany do 10 cyfr — nie rzuca błędu."""
        xml = KSeFMapper.invoice_to_xml(_make_invoice(seller_snapshot={
            "nip": "100-000-00-35", "name": "Firma", "street": "ul. X", "building_no": "1", "postal_code": "00-001", "city": "Warszawa"
        }))
        root = _parse_xml(xml)
        nip_el = _text(root, "Podmiot1", "DaneIdentyfikacyjne", "NIP")
        assert nip_el == "1000000035"

    def test_nip_with_pl_prefix_passes(self):
        """NIP z prefiksem PL powinien przejść po strippingu prefiksu."""
        xml = KSeFMapper.invoice_to_xml(_make_invoice(seller_snapshot={
            "nip": "PL9670402857", "name": "Firma", "street": "ul. X", "building_no": "1", "postal_code": "00-001", "city": "Warszawa"
        }))
        root = _parse_xml(xml)
        nip_el = _text(root, "Podmiot1", "DaneIdentyfikacyjne", "NIP")
        assert nip_el == "9670402857"

    def test_missing_seller_nip_raises(self):
        with pytest.raises(KSeFMappingError, match="NIP sprzedawcy"):
            KSeFMapper.invoice_to_xml(
                _make_invoice(seller_snapshot={"name": "Firma bez NIP"})
            )


class TestAdnotacje:
    """Sekcja Adnotacje wymagana przez FA(3)."""

    def test_adnotacje_section_present(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        root = _parse_xml(xml)
        adnotacje = _find(root, "Fa", "Adnotacje")
        assert adnotacje is not None, "Sekcja Adnotacje powinna być obecna w FA(3)"

    def test_p16_default_2(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        root = _parse_xml(xml)
        assert _text(root, "Fa", "Adnotacje", "P_16") == "2"

    def test_p17_default_2(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        root = _parse_xml(xml)
        assert _text(root, "Fa", "Adnotacje", "P_17") == "2"

    def test_p18_default_2(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        root = _parse_xml(xml)
        assert _text(root, "Fa", "Adnotacje", "P_18") == "2"

    def test_p18a_default_2(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        root = _parse_xml(xml)
        assert _text(root, "Fa", "Adnotacje", "P_18A") == "2"


class TestRodzajFakturyEnum:
    """RodzajFaktury pobierane z invoice.invoice_type (nie hardcoded)."""

    def test_default_vat(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        root = _parse_xml(xml)
        assert _text(root, "Fa", "RodzajFaktury") == "VAT"

    def test_kor_type(self):
        inv = _make_invoice_with_type(
            InvoiceType.KOR,
            correction_of_ksef_number="KSeF/2026/0001",
            correction_reason="Błędna stawka VAT",
        )
        xml = KSeFMapper.invoice_to_xml(inv)
        root = _parse_xml(xml)
        assert _text(root, "Fa", "RodzajFaktury") == "KOR"

    def test_zal_type(self):
        inv = _make_invoice_with_type(InvoiceType.ZAL)
        xml = KSeFMapper.invoice_to_xml(inv)
        root = _parse_xml(xml)
        assert _text(root, "Fa", "RodzajFaktury") == "ZAL"

    def test_roz_type(self):
        inv = _make_invoice_with_type(InvoiceType.ROZ)
        xml = KSeFMapper.invoice_to_xml(inv)
        root = _parse_xml(xml)
        assert _text(root, "Fa", "RodzajFaktury") == "ROZ"

    def test_upr_type(self):
        inv = _make_invoice_with_type(InvoiceType.UPR)
        xml = KSeFMapper.invoice_to_xml(inv)
        root = _parse_xml(xml)
        assert _text(root, "Fa", "RodzajFaktury") == "UPR"

    def test_kor_zal_type(self):
        inv = _make_invoice_with_type(
            InvoiceType.KOR_ZAL,
            correction_of_ksef_number="KSeF/2026/0002",
        )
        xml = KSeFMapper.invoice_to_xml(inv)
        root = _parse_xml(xml)
        assert _text(root, "Fa", "RodzajFaktury") == "KOR_ZAL"

    def test_kor_roz_type(self):
        inv = _make_invoice_with_type(
            InvoiceType.KOR_ROZ,
            correction_of_ksef_number="KSeF/2026/0003",
        )
        xml = KSeFMapper.invoice_to_xml(inv)
        root = _parse_xml(xml)
        assert _text(root, "Fa", "RodzajFaktury") == "KOR_ROZ"


class TestKorekty:
    """Faktury korygujące — element DaneFaKorygowanej w XML."""

    def test_regular_invoice_has_no_dane_fa_korygowanej(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        root = _parse_xml(xml)
        assert _find(root, "Fa", "DaneFaKorygowanej") is None

    def test_kor_emits_dane_fa_korygowanej(self):
        inv = _make_invoice_with_type(
            InvoiceType.KOR,
            correction_of_ksef_number="KSeF/2026/0001",
        )
        xml = KSeFMapper.invoice_to_xml(inv)
        root = _parse_xml(xml)
        assert _find(root, "Fa", "DaneFaKorygowanej") is not None

    def test_kor_ksef_number_in_xml(self):
        inv = _make_invoice_with_type(
            InvoiceType.KOR,
            correction_of_ksef_number="KSeF/2026/0001",
        )
        xml = KSeFMapper.invoice_to_xml(inv)
        root = _parse_xml(xml)
        assert _text(root, "Fa", "DaneFaKorygowanej", "NrKSeFFaKorygowanej") == "KSeF/2026/0001"

    def test_kor_reason_in_xml(self):
        inv = _make_invoice_with_type(
            InvoiceType.KOR,
            correction_of_ksef_number="KSeF/2026/0001",
            correction_reason="Błędna wartość pozycji 1",
        )
        xml = KSeFMapper.invoice_to_xml(inv)
        root = _parse_xml(xml)
        assert _text(root, "Fa", "PrzyczynaKorekty") == "Błędna wartość pozycji 1"

    def test_kor_without_ksef_number_raises(self):
        """Korekta bez numeru KSeF lub ID loklanego faktury powinna zgłosić błąd."""
        inv = _make_invoice_with_type(InvoiceType.KOR)
        with pytest.raises(KSeFMappingError, match="korygująca"):
            KSeFMapper.invoice_to_xml(inv)

    def test_kor_with_local_id_passes(self):
        """Korekta z correction_of_invoice_id (UUID) powinna przejść nawet bez numeru KSeF."""
        local_id = uuid4()
        inv = _make_invoice_with_type(
            InvoiceType.KOR,
            correction_of_invoice_id=local_id,
        )
        xml = KSeFMapper.invoice_to_xml(inv)
        assert xml is not None

    def test_kor_zal_requires_reference(self):
        inv = _make_invoice_with_type(InvoiceType.KOR_ZAL)
        with pytest.raises(KSeFMappingError, match="korygująca"):
            KSeFMapper.invoice_to_xml(inv)


class TestValidateXmlFa3:
    """validate_xml rzuca KSeFMappingError przy syntax error."""

    def test_valid_invoice_xml_passes(self):
        xml = KSeFMapper.invoice_to_xml(_make_invoice())
        assert KSeFMapper.validate_xml(xml) is True

    def test_malformed_xml_raises(self):
        with pytest.raises(KSeFMappingError, match="składniowo"):
            KSeFMapper.validate_xml(b"<not-closed>")

    def test_empty_bytes_returns_false(self):
        result = KSeFMapper.validate_xml(b"")
        assert result is False


class TestBackwardCompatAlias:
    """KSeFMapper jest aliasem FA3Mapper — backward compat."""

    def test_ksefmapper_is_fa3mapper(self):
        from app.integrations.ksef.mapper import FA3Mapper, KSeFMapper
        assert KSeFMapper is FA3Mapper

    def test_schema_version_constant(self):
        from app.integrations.ksef.mapper import FA3Mapper
        assert FA3Mapper.SCHEMA_VERSION == "3"

