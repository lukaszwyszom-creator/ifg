"""Safe Excel reader for batch invoice import (XLS / XLSX).

Detects real format by magic bytes. Does not execute macros or external links.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

# OLE Compound File (Excel 97–2003 .xls)
_XLS_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
# ZIP / OOXML (.xlsx)
_XLSX_MAGIC = b"PK"


class ExcelImportError(ValueError):
    """Nieobsługiwany lub uszkodzony plik Excel."""


@dataclass(frozen=True)
class ExcelSheet:
    name: str
    headers: list[str]
    rows: list[dict[str, Any]]  # header -> cell value (raw)


@dataclass(frozen=True)
class ExcelWorkbook:
    detected_format: str  # xls|xlsx
    sheets: list[ExcelSheet]


MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_ROWS = 2000
MAX_COLS = 64


def detect_excel_format(payload: bytes) -> str:
    if len(payload) < 8:
        raise ExcelImportError("Plik jest pusty lub zbyt krótki.")
    if payload.startswith(_XLS_MAGIC):
        return "xls"
    if payload.startswith(_XLSX_MAGIC):
        return "xlsx"
    raise ExcelImportError(
        "Nie rozpoznano formatu Excel (oczekiwano XLS lub XLSX)."
    )


def _cell_to_python(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, datetime):
        return value.date() if value.hour == 0 and value.minute == 0 and value.second == 0 else value
    if isinstance(value, date):
        return value
    if isinstance(value, float):
        if value.is_integer():
            return int(value)
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, Decimal):
        return value
    text = str(value).strip()
    return text if text else None


def _normalize_header(raw: Any, col_idx: int) -> str:
    text = str(raw or "").strip()
    if not text:
        return f"COL_{col_idx + 1}"
    return " ".join(text.split())


def read_xlsx(payload: bytes, *, sheet_name: str | None = None) -> ExcelWorkbook:
    from openpyxl import load_workbook

    bio = io.BytesIO(payload)
    # read_only + data_only: values only, no macros executed
    wb = load_workbook(bio, read_only=True, data_only=True, keep_links=False)
    try:
        names = list(wb.sheetnames)
        if not names:
            raise ExcelImportError("Plik XLSX nie zawiera arkuszy.")
        target_names = [sheet_name] if sheet_name else names
        sheets: list[ExcelSheet] = []
        for name in target_names:
            if name not in wb.sheetnames:
                raise ExcelImportError(f"Brak arkusza '{name}'.")
            ws = wb[name]
            matrix: list[list[Any]] = []
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                if i >= MAX_ROWS + 5:
                    raise ExcelImportError(
                        f"Przekroczono limit {MAX_ROWS} wierszy danych."
                    )
                cells = list(row[:MAX_COLS])
                if all(c is None or str(c).strip() == "" for c in cells):
                    continue
                matrix.append([_cell_to_python(c) for c in cells])
            if not matrix:
                sheets.append(ExcelSheet(name=name, headers=[], rows=[]))
                continue
            headers = [_normalize_header(c, idx) for idx, c in enumerate(matrix[0])]
            data_rows: list[dict[str, Any]] = []
            for excel_row_idx, values in enumerate(matrix[1:], start=2):
                padded = list(values) + [None] * (len(headers) - len(values))
                data_rows.append(
                    {
                        "_source_row": excel_row_idx,
                        **{headers[i]: padded[i] for i in range(len(headers))},
                    }
                )
                if len(data_rows) > MAX_ROWS:
                    raise ExcelImportError(
                        f"Przekroczono limit {MAX_ROWS} wierszy danych."
                    )
            sheets.append(ExcelSheet(name=name, headers=headers, rows=data_rows))
        return ExcelWorkbook(detected_format="xlsx", sheets=sheets)
    finally:
        wb.close()


def read_xls(payload: bytes, *, sheet_name: str | None = None) -> ExcelWorkbook:
    import xlrd

    book = xlrd.open_workbook(file_contents=payload, formatting_info=False)
    names = book.sheet_names()
    if not names:
        raise ExcelImportError("Plik XLS nie zawiera arkuszy.")
    target_names = [sheet_name] if sheet_name else names
    sheets: list[ExcelSheet] = []
    for name in target_names:
        if name not in names:
            raise ExcelImportError(f"Brak arkusza '{name}'.")
        sh = book.sheet_by_name(name)
        if sh.nrows == 0:
            sheets.append(ExcelSheet(name=name, headers=[], rows=[]))
            continue
        if sh.nrows > MAX_ROWS + 5:
            raise ExcelImportError(f"Przekroczono limit {MAX_ROWS} wierszy danych.")
        ncol = min(sh.ncols, MAX_COLS)
        headers = [
            _normalize_header(sh.cell_value(0, c), c) for c in range(ncol)
        ]
        data_rows: list[dict[str, Any]] = []
        for r in range(1, sh.nrows):
            row_map: dict[str, Any] = {"_source_row": r + 1}
            empty = True
            for c in range(ncol):
                cell = sh.cell(r, c)
                val = cell.value
                if cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        dt = xlrd.xldate_as_datetime(val, book.datemode)
                        val = dt.date()
                    except Exception:
                        pass
                elif cell.ctype == xlrd.XL_CELL_NUMBER:
                    if isinstance(val, float) and val.is_integer():
                        val = int(val)
                elif cell.ctype == xlrd.XL_CELL_EMPTY:
                    val = None
                else:
                    val = _cell_to_python(val)
                if val is not None and str(val).strip() != "":
                    empty = False
                row_map[headers[c]] = val
            if empty:
                continue
            data_rows.append(row_map)
            if len(data_rows) > MAX_ROWS:
                raise ExcelImportError(
                    f"Przekroczono limit {MAX_ROWS} wierszy danych."
                )
        sheets.append(ExcelSheet(name=name, headers=headers, rows=data_rows))
    return ExcelWorkbook(detected_format="xls", sheets=sheets)


def read_excel(payload: bytes, *, sheet_name: str | None = None) -> ExcelWorkbook:
    if len(payload) > MAX_FILE_BYTES:
        raise ExcelImportError(
            f"Plik przekracza limit {MAX_FILE_BYTES // (1024 * 1024)} MB."
        )
    fmt = detect_excel_format(payload)
    if fmt == "xlsx":
        return read_xlsx(payload, sheet_name=sheet_name)
    return read_xls(payload, sheet_name=sheet_name)


def list_sheet_names(payload: bytes) -> tuple[str, list[str]]:
    fmt = detect_excel_format(payload)
    if len(payload) > MAX_FILE_BYTES:
        raise ExcelImportError(
            f"Plik przekracza limit {MAX_FILE_BYTES // (1024 * 1024)} MB."
        )
    if fmt == "xlsx":
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(payload), read_only=True, data_only=True, keep_links=False)
        try:
            return fmt, list(wb.sheetnames)
        finally:
            wb.close()
    import xlrd

    book = xlrd.open_workbook(file_contents=payload, formatting_info=False)
    return fmt, book.sheet_names()


def to_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    text = str(value).strip().replace(" ", "").replace(",", ".")
    if not text or text in {"-", "–", "—"}:
        return None
    try:
        return Decimal(text)
    except (InvalidOperation, ValueError):
        return None


def excel_serial_to_date(value: Any) -> date | None:
    """Interpret Excel serial / datetime / ISO string as date."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)):
        # Excel serial day (1900 system approx) — only if looks like serial
        serial = float(value)
        if 20000 <= serial <= 60000:
            # 1899-12-30 epoch used by Excel
            return date(1899, 12, 30) + timedelta(days=int(serial))
        return None
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None
