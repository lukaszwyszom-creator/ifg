"""Excel reader + column mapping + payment terms for batch import."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from app.services.batch_import.column_mapping import (
    detect_column_map,
    extract_mapped,
    is_skip_fv_mark,
    looks_like_summary_row,
)
from app.services.batch_import.excel_reader import (
    ExcelImportError,
    detect_excel_format,
    list_sheet_names,
    read_excel,
)
from app.services.batch_import.payment_terms import parse_payment_terms

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "batch_import"


def test_detect_xlsx_and_xls_magic():
    xlsx = (FIXTURES / "synthetic_parish_series.xlsx").read_bytes()
    xls = (FIXTURES / "synthetic_parish_series.xls").read_bytes()
    assert detect_excel_format(xlsx) == "xlsx"
    assert detect_excel_format(xls) == "xls"
    with pytest.raises(ExcelImportError):
        detect_excel_format(b"not-excel")


def test_read_xlsx_maps_headers_and_skips_empty():
    payload = (FIXTURES / "synthetic_parish_series.xlsx").read_bytes()
    wb = read_excel(payload)
    assert wb.detected_format == "xlsx"
    assert wb.sheets[0].name == "Seria1"
    assert "Miejscowość" in wb.sheets[0].headers
    assert len(wb.sheets[0].rows) >= 5
    first = wb.sheets[0].rows[0]
    assert first["Miejscowość"] == "Jesionowo"
    assert first["_source_row"] == 2


def test_read_xls_format():
    payload = (FIXTURES / "synthetic_parish_series.xls").read_bytes()
    wb = read_excel(payload)
    assert wb.detected_format == "xls"
    assert wb.sheets[0].rows[0]["Nazwa parafii"] == "Parafia A"


def test_multi_sheet_selection():
    payload = (FIXTURES / "synthetic_multi_sheet.xlsx").read_bytes()
    fmt, names = list_sheet_names(payload)
    assert fmt == "xlsx"
    assert "Faktury" in names
    wb = read_excel(payload, sheet_name="Faktury")
    assert wb.sheets[0].name == "Faktury"
    assert len(wb.sheets[0].rows) == 2


def test_column_map_aliases_and_fv_skip():
    headers = [
        "Miejscowość",
        "Nazwa parafii",
        "Liczba egzemplarzy",
        "Kwota brutto",
        "Wpłata",
        "Dług",
        "Termin i forma płatności",
        "FV",
        "NIP",
        "Uwagi",
    ]
    cmap = detect_column_map(headers)
    assert cmap["locality"] == "Miejscowość"
    assert cmap["nip"] == "NIP"
    assert cmap["fv_mark"] == "FV"
    mapped = extract_mapped(
        {
            "_source_row": 3,
            "Miejscowość": "X",
            "Nazwa parafii": "Y",
            "Liczba egzemplarzy": 10,
            "Kwota brutto": 1200,
            "Wpłata": 0,
            "Dług": 1200,
            "Termin i forma płatności": "7 dni",
            "FV": "–",
            "NIP": "525-000-00-01",
            "Uwagi": "",
        },
        cmap,
    )
    assert is_skip_fv_mark(mapped["fv_mark"]) is True
    assert looks_like_summary_row({"contractor_name": "RAZEM", "locality": ""}) is True


@pytest.mark.parametrize(
    "raw,method,days",
    [
        ("7 dni", "transfer", 7),
        ("14 dni", "transfer", 14),
        ("30 dni", "transfer", 30),
        ("fv-gotówka", "cash", 0),
        ("gotówka", "cash", 0),
    ],
)
def test_payment_terms_days_and_cash(raw, method, days):
    from datetime import timedelta

    issue = date(2026, 12, 10)
    res = parse_payment_terms(raw, issue_date=issue)
    assert res.needs_input is False
    assert res.payment_method == method
    assert res.due_date == issue + timedelta(days=days)


def test_payment_terms_needs_input_and_date():
    issue = date(2026, 12, 1)
    unclear = parse_payment_terms("wg umowy", issue_date=issue)
    assert unclear.needs_input is True
    concrete = parse_payment_terms("15.12.2026", issue_date=issue)
    assert concrete.needs_input is False
    assert concrete.due_date == date(2026, 12, 15)
    assert concrete.payment_method == "transfer"
