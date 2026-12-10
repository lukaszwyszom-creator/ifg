"""Testy kalkulacji pozycji faktury."""
from __future__ import annotations

from decimal import Decimal

import pytest

from app.services.invoice_totals import InvoiceTotalsCalculator


def test_gross_price_mode_line_amounts_regression() -> None:
    """unit_price_gross=120, qty=60, VAT 5% → gross 7200.00, net 6857.14, vat 342.86."""
    unit_net, net, vat, gross = InvoiceTotalsCalculator.calculate_line_amounts(
        quantity=Decimal("60"),
        vat_rate=Decimal("5"),
        price_mode="gross",
        unit_price_gross=Decimal("120.00"),
    )

    assert gross == Decimal("7200.00")
    assert net == Decimal("6857.14")
    assert vat == Decimal("342.86")
    assert unit_net == Decimal("114.29")


def test_net_price_mode_unchanged() -> None:
    unit_net, net, vat, gross = InvoiceTotalsCalculator.calculate_line_amounts(
        quantity=Decimal("10"),
        vat_rate=Decimal("23"),
        price_mode="net",
        unit_price_net=Decimal("200.00"),
    )

    assert unit_net == Decimal("200.00")
    assert net == Decimal("2000.00")
    assert vat == Decimal("460.00")
    assert gross == Decimal("2460.00")


def test_build_items_gross_mode_persists_line_amounts() -> None:
    items = InvoiceTotalsCalculator.build_items([
        {
            "name": "Usługa",
            "quantity": "60",
            "unit": "szt.",
            "price_mode": "gross",
            "unit_price_net": "0",
            "unit_price_gross": "120.00",
            "vat_rate": "5",
        }
    ])

    assert len(items) == 1
    item = items[0]
    assert item.net_total == Decimal("6857.14")
    assert item.vat_total == Decimal("342.86")
    assert item.gross_total == Decimal("7200.00")


def test_calculate_totals_sums_line_amounts() -> None:
    items = InvoiceTotalsCalculator.build_items([
        {
            "name": "A",
            "quantity": "60",
            "unit": "szt.",
            "price_mode": "gross",
            "unit_price_gross": "120.00",
            "unit_price_net": "0",
            "vat_rate": "5",
        }
    ])
    total_net, total_vat, total_gross = InvoiceTotalsCalculator.calculate_totals(items)

    assert total_net == Decimal("6857.14")
    assert total_vat == Decimal("342.86")
    assert total_gross == Decimal("7200.00")


@pytest.mark.parametrize("quantity", ["1", "2", "60", "1000"])
def test_build_items_accepts_integer_quantities(quantity: str) -> None:
    items = InvoiceTotalsCalculator.build_items([
        {
            "name": "Towar",
            "quantity": quantity,
            "unit": "szt.",
            "price_mode": "net",
            "unit_price_net": "10.00",
            "vat_rate": "23",
        }
    ])
    assert items[0].quantity == Decimal(quantity)


@pytest.mark.parametrize("quantity", ["1.5", "2.25", "10.75"])
def test_build_items_rejects_fractional_quantities(quantity: str) -> None:
    from app.domain.exceptions import InvalidInvoiceError

    with pytest.raises(InvalidInvoiceError, match="liczbą całkowitą"):
        InvoiceTotalsCalculator.build_items([
            {
                "name": "Towar",
                "quantity": quantity,
                "unit": "szt.",
                "price_mode": "net",
                "unit_price_net": "10.00",
                "vat_rate": "23",
            }
        ])


def test_gross_mode_unit_gross_persisted_on_line() -> None:
    unit_net, net, vat, gross = InvoiceTotalsCalculator.calculate_line_amounts(
        quantity=Decimal("60"),
        vat_rate=Decimal("5"),
        price_mode="gross",
        unit_price_gross=Decimal("120.00"),
    )
    assert gross == Decimal("7200.00")
    assert net == Decimal("6857.14")
    assert vat == Decimal("342.86")


@pytest.mark.parametrize(
    ("qty", "expected_net", "expected_vat", "expected_gross"),
    [
        ("1", "114.29", "5.71", "120.00"),
        ("10", "1142.86", "57.14", "1200.00"),
        ("20", "2285.71", "114.29", "2400.00"),
        ("50", "5714.29", "285.71", "6000.00"),
        ("100", "11428.57", "571.43", "12000.00"),
    ],
)
def test_gross_120_vat5_canonical_quantities(
    qty: str, expected_net: str, expected_vat: str, expected_gross: str
) -> None:
    """GWO-IFG-INVOICE-PRICE-MODE-INTEGRITY-0001 — brutto 120 × VAT 5%."""
    items = InvoiceTotalsCalculator.build_items(
        [
            {
                "name": "Kościoły",
                "quantity": qty,
                "unit": "szt.",
                "price_mode": "gross",
                "unit_price_gross": "120.00",
                "unit_price_net": "0",
                "vat_rate": "5",
            }
        ]
    )
    item = items[0]
    assert item.gross_total == Decimal(expected_gross)
    assert item.net_total == Decimal(expected_net)
    assert item.vat_total == Decimal(expected_vat)
    assert item.price_mode == "gross"
    assert item.unit_price_gross == Decimal("120.00")


def test_unchanged_save_preserves_legacy_gross_amounts() -> None:
    """Reopen legacy (mode=None) with rounded unit net must not drift totals."""
    from app.domain.models.invoice import InvoiceItem

    existing = [
        InvoiceItem(
            name="Kościoły",
            quantity=Decimal("20"),
            unit="szt.",
            unit_price_net=Decimal("114.29"),
            vat_rate=Decimal("5"),
            net_total=Decimal("2285.71"),
            vat_total=Decimal("114.29"),
            gross_total=Decimal("2400.00"),
            sort_order=1,
            price_mode=None,
            unit_price_gross=None,
        )
    ]
    # Frontend wrongly defaulting to net with stored unit_price_net:
    rebuilt = InvoiceTotalsCalculator.build_items(
        [
            {
                "name": "Kościoły",
                "quantity": "20",
                "unit": "szt.",
                "price_mode": None,
                "unit_price_net": "114.29",
                "vat_rate": "5",
            }
        ],
        existing_items=existing,
    )
    assert rebuilt[0].gross_total == Decimal("2400.00")
    assert rebuilt[0].net_total == Decimal("2285.71")


def test_legacy_explicit_unit_net_change_uses_net_mode() -> None:
    """Zmiana unit_price_net bez price_mode nie może dziedziczyć starego unit_gross."""
    from app.domain.models.invoice import InvoiceItem

    existing = [
        InvoiceItem(
            name="Towar",
            quantity=Decimal("1"),
            unit="szt.",
            unit_price_net=Decimal("100.00"),
            vat_rate=Decimal("23"),
            net_total=Decimal("100.00"),
            vat_total=Decimal("23.00"),
            gross_total=Decimal("123.00"),
            sort_order=1,
            price_mode=None,
            unit_price_gross=None,
        )
    ]
    rebuilt = InvoiceTotalsCalculator.build_items(
        [
            {
                "name": "Pozycja edytowana",
                "quantity": "3",
                "unit": "szt.",
                "price_mode": None,
                "unit_price_net": "50.00",
                "vat_rate": "23",
            }
        ],
        existing_items=existing,
    )
    assert rebuilt[0].price_mode == "net"
    assert rebuilt[0].net_total == Decimal("150.00")
    assert rebuilt[0].gross_total == Decimal("184.50")


def test_net_recalc_from_rounded_unit_differs_from_gross() -> None:
    """Document the bug mode: net×114.29 for qty=20 → 2400.09."""
    items = InvoiceTotalsCalculator.build_items(
        [
            {
                "name": "Kościoły",
                "quantity": "20",
                "unit": "szt.",
                "price_mode": "net",
                "unit_price_net": "114.29",
                "vat_rate": "5",
            }
        ]
    )
    assert items[0].gross_total == Decimal("2400.09")


def test_explicit_gross_reopen_idempotent() -> None:
    from app.domain.models.invoice import InvoiceItem

    existing = [
        InvoiceItem(
            name="Kościoły",
            quantity=Decimal("50"),
            unit="szt.",
            unit_price_net=Decimal("114.29"),
            vat_rate=Decimal("5"),
            net_total=Decimal("5714.29"),
            vat_total=Decimal("285.71"),
            gross_total=Decimal("6000.00"),
            sort_order=1,
            price_mode="gross",
            unit_price_gross=Decimal("120.00"),
        )
    ]
    rebuilt = InvoiceTotalsCalculator.build_items(
        [
            {
                "name": "Kościoły",
                "quantity": "50",
                "unit": "szt.",
                "price_mode": "gross",
                "unit_price_gross": "120.00",
                "unit_price_net": "0",
                "vat_rate": "5",
            }
        ],
        existing_items=existing,
    )
    assert rebuilt[0].gross_total == Decimal("6000.00")
    assert rebuilt[0].price_mode == "gross"
    assert rebuilt[0].unit_price_gross == Decimal("120.00")
