"""Ręczny kontrahent → snapshot nabywcy → FA(3) Podmiot2 (bez transmisji KSeF)."""
from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

from lxml import etree

from app.domain.enums import InvoiceStatus
from app.domain.models.invoice import Invoice, InvoiceItem
from app.integrations.ksef.mapper import KSeFMapper, _NS_FA


def test_fa3_podmiot2_from_manual_buyer_snapshot():
    now = datetime.now(UTC)
    inv = Invoice(
        id=uuid4(),
        status=InvoiceStatus.READY_FOR_SUBMISSION,
        issue_date=date(2026, 12, 9),
        sale_date=date(2026, 12, 9),
        currency="PLN",
        number_local="FV/99/12/2026",
        seller_snapshot={
            "nip": "9670402857",
            "name": "Sprzedawca Sp. z o.o.",
            "street": "Kossaka",
            "building_no": "72",
            "postal_code": "85-307",
            "city": "Bydgoszcz",
            "country": "PL",
        },
        buyer_snapshot={
            "nip": "5260250995",
            "name": "Kontrahent Ręczny Sp. z o.o.",
            "street": "Testowa",
            "building_no": "1",
            "apartment_no": None,
            "postal_code": "00-001",
            "city": "Warszawa",
            "country": "PL",
            "source": "manual",
        },
        items=[
            InvoiceItem(
                name="Usługa",
                quantity=Decimal("1"),
                unit="szt.",
                unit_price_net=Decimal("100.00"),
                vat_rate=Decimal("23"),
                net_total=Decimal("100.00"),
                vat_total=Decimal("23.00"),
                gross_total=Decimal("123.00"),
                sort_order=1,
            )
        ],
        total_net=Decimal("100.00"),
        total_vat=Decimal("23.00"),
        total_gross=Decimal("123.00"),
        created_at=now,
        updated_at=now,
    )

    xml = KSeFMapper.invoice_to_xml(inv)
    root = etree.fromstring(xml)
    ns = {"fa": _NS_FA}
    nip = root.findtext(".//fa:Podmiot2/fa:DaneIdentyfikacyjne/fa:NIP", namespaces=ns)
    name = root.findtext(".//fa:Podmiot2/fa:DaneIdentyfikacyjne/fa:Nazwa", namespaces=ns)
    adres_l1 = root.findtext(".//fa:Podmiot2/fa:Adres/fa:AdresL1", namespaces=ns)

    assert nip == "5260250995"
    assert name == "Kontrahent Ręczny Sp. z o.o."
    assert adres_l1
    assert "Warszawa" in adres_l1
    assert "00-001" in adres_l1
