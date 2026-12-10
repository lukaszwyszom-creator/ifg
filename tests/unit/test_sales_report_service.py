"""GWO-IFG-SALES-REPORT-PDF-0001 — filtry, sort numerów, produkt, sumy."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import uuid4

from app.services.invoice_number_policy import InvoiceNumberPolicy
from app.services.sales_report_service import (
    SalesReportFilters,
    number_sort_key,
    product_key,
)


def test_number_sort_key_orders_by_year_month_seq():
    a = number_sort_key("FV/2/12/2026")
    b = number_sort_key("FV/10/12/2026")
    c = number_sort_key("FV/1/01/2027")
    assert a < b < c
    assert InvoiceNumberPolicy.parse("FV/10/12/2026") == (10, 12, 2026)


def test_number_sort_key_not_lexicographic():
    # Lexicographic "FV/10" < "FV/2" — our key must reverse that.
    assert number_sort_key("FV/2/12/2026") < number_sort_key("FV/10/12/2026")


def test_product_key_stable_for_name_and_unit():
    assert product_key("Książka", "szt.") == product_key("  Książka ", "szt.")
    assert product_key("Książka", "szt.") != product_key("Książka", "opak.")


def test_product_totals_do_not_merge_currencies():
    from app.services.sales_report_service import product_total_key

    assert product_total_key("A", "szt.", "PLN") != product_total_key("A", "szt.", "EUR")


def test_vat_label_normalizes_fraction_rates():
    from app.services.sales_report_pdf import _vat_label

    assert _vat_label(Decimal("0.23")) == "23%"
    assert _vat_label(Decimal("23")) == "23%"
    assert _vat_label(Decimal("8")) == "8%"


def test_due_date_shows_year_when_crosses_issue_year():
    from app.services.sales_report_pdf import _fmt_due_date

    assert (
        _fmt_due_date(date(2027, 1, 5), date(2026, 12, 10), multi_year_report=False)
        == "05.01.2027"
    )
    assert (
        _fmt_due_date(date(2026, 12, 20), date(2026, 12, 10), multi_year_report=False)
        == "20.12"
    )


def test_continuation_marker_is_ascii_safe():
    from app.services.sales_report_pdf import render_sales_report_html
    from app.services.sales_report_service import (
        ProductTotalRow,
        SalesReportLine,
        SalesReportResult,
    )

    inv = uuid4()
    lines = [
        SalesReportLine(
            invoice_id=inv,
            is_first_of_invoice=True,
            invoice_index=1,
            number_local="FV/1/12/2026",
            issue_date=date(2026, 12, 9),
            ksef_status="ready_for_submission",
            ksef_status_label="Gotowa",
            buyer_name="Kontrahent",
            buyer_nip="5260001246",
            product_name="A",
            quantity=Decimal("1"),
            unit="szt.",
            unit_price_net=Decimal("100"),
            line_net=Decimal("100"),
            vat_rate=Decimal("23"),
            line_vat=Decimal("23"),
            line_gross=Decimal("123"),
            payment_method="transfer",
            payment_method_label="Przelew",
            paid_amount=Decimal("0"),
            remaining_amount=Decimal("246"),
            due_date=date(2026, 12, 23),
            currency="PLN",
        ),
        SalesReportLine(
            invoice_id=inv,
            is_first_of_invoice=False,
            invoice_index=1,
            number_local="FV/1/12/2026",
            issue_date=date(2026, 12, 9),
            ksef_status="ready_for_submission",
            ksef_status_label="Gotowa",
            buyer_name="Kontrahent",
            buyer_nip="5260001246",
            product_name="B",
            quantity=Decimal("1"),
            unit="szt.",
            unit_price_net=Decimal("100"),
            line_net=Decimal("100"),
            vat_rate=Decimal("23"),
            line_vat=Decimal("23"),
            line_gross=Decimal("123"),
            payment_method="transfer",
            payment_method_label="Przelew",
            paid_amount=Decimal("0"),
            remaining_amount=Decimal("0"),
            due_date=date(2026, 12, 23),
            currency="PLN",
        ),
    ]
    report = SalesReportResult(
        filters=SalesReportFilters(
            issue_date_from=date(2026, 12, 1),
            issue_date_to=date(2026, 12, 31),
        ),
        lines=lines,
        product_totals=[
            ProductTotalRow(
                product_key="a||szt.||PLN",
                product_name="A",
                unit="szt.",
                quantity=Decimal("1"),
                net=Decimal("100"),
                vat=Decimal("23"),
                gross=Decimal("123"),
                currency="PLN",
            )
        ],
        invoice_count=1,
        line_count=2,
        currencies=["PLN"],
        totals_by_currency={
            "PLN": {
                "net": Decimal("200"),
                "vat": Decimal("46"),
                "gross": Decimal("246"),
                "paid": Decimal("0"),
                "remaining": Decimal("246"),
                "invoice_count": 1,
            }
        },
        declared_payment_totals={
            "PLN": {"cash": Decimal("0"), "transfer": Decimal("246"), "other": Decimal("0")}
        },
        received_payment_totals={
            "PLN": {"cash": Decimal("0"), "transfer": Decimal("0"), "unknown": Decimal("0")}
        },
        ksef_status_counts={"ready_for_submission": 1},
        filter_notes=[],
        product_filter_note=None,
    )
    html = render_sales_report_html(report, company={"name": "IFG", "nip": "1"})
    assert "(kont.)" in html
    assert "↳" not in html
    assert "invoice-group" in html
    assert "summary-row" in html
    assert "money-emph" in html
    assert "font-weight: normal" in html
    assert "Statusy KSeF:" in html


def test_sales_report_filters_defaults():
    f = SalesReportFilters(
        issue_date_from=date(2026, 12, 1),
        issue_date_to=date(2026, 12, 31),
    )
    assert f.sort_by == "number"
    assert f.series_id is None
    assert f.product_key is None


def test_render_html_contains_title_and_columns():
    from app.services.sales_report_pdf import render_sales_report_html
    from app.services.sales_report_service import (
        ProductTotalRow,
        SalesReportLine,
        SalesReportResult,
    )

    line = SalesReportLine(
        invoice_id=uuid4(),
        is_first_of_invoice=True,
        invoice_index=1,
        number_local="FV/1/12/2026",
        issue_date=date(2026, 12, 9),
        ksef_status="ready_for_submission",
        ksef_status_label="Gotowa",
        buyer_name="Kontrahent Testowy Sp. z o.o.",
        buyer_nip="5260001246",
        product_name="Usługa testowa",
        quantity=Decimal("2"),
        unit="godz.",
        unit_price_net=Decimal("100.00"),
        line_net=Decimal("200.00"),
        vat_rate=Decimal("23"),
        line_vat=Decimal("46.00"),
        line_gross=Decimal("246.00"),
        payment_method="transfer",
        payment_method_label="Przelew",
        paid_amount=Decimal("0.00"),
        remaining_amount=Decimal("246.00"),
        due_date=date(2026, 12, 23),
        currency="PLN",
    )
    report = SalesReportResult(
        filters=SalesReportFilters(
            issue_date_from=date(2026, 12, 1),
            issue_date_to=date(2026, 12, 31),
            product_key="usługa testowa||godz.",
        ),
        lines=[line],
        product_totals=[
            ProductTotalRow(
                product_key="usługa testowa||godz.||PLN",
                product_name="Usługa testowa",
                unit="godz.",
                quantity=Decimal("2"),
                net=Decimal("200.00"),
                vat=Decimal("46.00"),
                gross=Decimal("246.00"),
                currency="PLN",
            )
        ],
        invoice_count=1,
        line_count=1,
        currencies=["PLN"],
        totals_by_currency={
            "PLN": {
                "net": Decimal("200.00"),
                "vat": Decimal("46.00"),
                "gross": Decimal("246.00"),
                "paid": Decimal("0.00"),
                "remaining": Decimal("246.00"),
            }
        },
        declared_payment_totals={
            "PLN": {"cash": Decimal("0"), "transfer": Decimal("246.00"), "other": Decimal("0")}
        },
        received_payment_totals={
            "PLN": {"cash": Decimal("0"), "transfer": Decimal("0"), "unknown": Decimal("0")}
        },
        ksef_status_counts={"ready_for_submission": 1},
        filter_notes=[
            "Filtr towaru: zestawienie obejmuje całe faktury zawierające wskazany towar "
            "(łącznie z pozostałymi pozycjami tych faktur)."
        ],
        product_filter_note="x",
    )
    html = render_sales_report_html(
        report,
        company={"name": "IFG Test", "nip": "9670402857", "city": "Bydgoszcz"},
    )
    assert "Zestawienie faktur sprzedaży" in html
    assert "Wariant szczegółowy" not in html
    assert "Dane fikcyjne" not in html
    assert "Wzorzec" not in html
    assert "FV/1/12/2026" in html
    assert "Kontrahent Testowy" in html
    assert "godz." in html
    assert "Podsumowanie według towarów" in html
    assert "Rzeczywiście otrzymane wpłaty" in html
    assert "A4 landscape" in html
    assert "Europe/Warsaw" in html


def test_frontend_dialog_exposes_button_and_series_hook():
    from pathlib import Path

    dlg = Path("frontend-react/src/components/invoice/SalesReportDialog.jsx").read_text()
    assert "Generuj PDF" in dlg
    assert "series_id" in dlg or "seriesId" in dlg or "Identyfikator serii" in dlg
    assert "Filtr towaru obejmuje całe faktury" in dlg
    simple = Path("frontend-react/src/pages/simple/SimpleView.jsx").read_text()
    adv = Path("frontend-react/src/pages/advanced/AdvancedDashboard.jsx").read_text()
    assert "Zestawienie PDF" in simple
    assert "Zestawienie PDF" in adv
    assert "SalesReportDialog" in simple
    assert "SalesReportDialog" in adv


def test_performance_synthetic_html_100_and_500():
    """Synthetic multi-item invoices: HTML render budget for 100 and 500 FV."""
    import time
    from uuid import uuid4

    from app.services.sales_report_pdf import render_sales_report_html
    from app.services.sales_report_service import (
        ProductTotalRow,
        SalesReportLine,
        SalesReportResult,
    )

    def build(n_invoices: int, items_per: int = 2) -> SalesReportResult:
        lines: list[SalesReportLine] = []
        products: dict[str, ProductTotalRow] = {}
        for i in range(1, n_invoices + 1):
            inv_id = uuid4()
            for j in range(items_per):
                name = f"Towar syntetyczny {j % 17}"
                unit = "szt." if j % 2 == 0 else "godz."
                net = Decimal("100.00")
                vat = Decimal("23.00")
                gross = Decimal("123.00")
                lines.append(
                    SalesReportLine(
                        invoice_id=inv_id,
                        is_first_of_invoice=j == 0,
                        invoice_index=i,
                        number_local=f"FV/{i}/12/2026",
                        issue_date=date(2026, 12, 1),
                        ksef_status="ready_for_submission",
                        ksef_status_label="Gotowa",
                        buyer_name=f"Kontrahent syntetyczny {i} Sp. z o.o. z bardzo długą nazwą",
                        buyer_nip="5260001246",
                        product_name=name,
                        quantity=Decimal("1"),
                        unit=unit,
                        unit_price_net=net,
                        line_net=net,
                        vat_rate=Decimal("23"),
                        line_vat=vat,
                        line_gross=gross,
                        payment_method="transfer",
                        payment_method_label="Przelew",
                        paid_amount=Decimal("0.00") if j == 0 else Decimal("0"),
                        remaining_amount=gross * items_per if j == 0 else Decimal("0"),
                        due_date=date(2026, 12, 15),
                        currency="PLN",
                    )
                )
                pk = f"{name.casefold()}||{unit}||PLN"
                if pk not in products:
                    products[pk] = ProductTotalRow(
                        product_key=pk,
                        product_name=name,
                        unit=unit,
                        quantity=Decimal("0"),
                        net=Decimal("0"),
                        vat=Decimal("0"),
                        gross=Decimal("0"),
                        currency="PLN",
                    )
                products[pk].quantity += Decimal("1")
                products[pk].net += net
                products[pk].vat += vat
                products[pk].gross += gross
        gross_total = Decimal(n_invoices * items_per) * Decimal("123.00")
        return SalesReportResult(
            filters=SalesReportFilters(
                issue_date_from=date(2026, 12, 1),
                issue_date_to=date(2026, 12, 31),
            ),
            lines=lines,
            product_totals=list(products.values()),
            invoice_count=n_invoices,
            line_count=len(lines),
            currencies=["PLN"],
            totals_by_currency={
                "PLN": {
                    "net": Decimal(n_invoices * items_per) * Decimal("100.00"),
                    "vat": Decimal(n_invoices * items_per) * Decimal("23.00"),
                    "gross": gross_total,
                    "paid": Decimal("0"),
                    "remaining": gross_total,
                    "invoice_count": n_invoices,
                }
            },
            declared_payment_totals={
                "PLN": {"cash": Decimal("0"), "transfer": gross_total, "other": Decimal("0")}
            },
            received_payment_totals={
                "PLN": {"cash": Decimal("0"), "transfer": Decimal("0"), "unknown": Decimal("0")}
            },
            ksef_status_counts={"ready_for_submission": n_invoices},
            filter_notes=[],
            product_filter_note=None,
        )

    company = {"name": "IFG Perf", "nip": "9670402857", "city": "Bydgoszcz"}
    for n, budget_s in ((100, 2.0), (500, 8.0)):
        report = build(n)
        t0 = time.perf_counter()
        html = render_sales_report_html(report, company=company)
        elapsed = time.perf_counter() - t0
        assert "Zestawienie faktur sprzedaży" in html
        assert elapsed < budget_s, f"{n} invoices HTML took {elapsed:.2f}s > {budget_s}s"
        print(f"PERF_HTML_{n}={elapsed:.3f}s size={len(html)}")
