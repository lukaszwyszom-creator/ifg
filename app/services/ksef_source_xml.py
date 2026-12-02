"""Bezpieczny odczyt zarchiwizowanego XML KSeF.

Parser nie rozwiązuje encji zewnętrznych i nie sięga do sieci.
Nie zmienia danych księgowych — tylko opisuje bajty już pobrane.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date

from lxml import etree

MAX_XML_BYTES = 8 * 1024 * 1024
_DOCTYPE_RE = re.compile(rb"<!DOCTYPE", re.IGNORECASE)
_NIP_RE = re.compile(r"^\d{10}$")
_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")

_SCHEMA_BY_CODE = {
    "FA (1)": "FA(1)",
    "FA (2)": "FA(2)",
    "FA (3)": "FA(3)",
    "FA_RR (1)": "FA_RR(1)",
    "FA_RR(1)": "FA_RR(1)",
}


class KSeFSourceXmlError(ValueError):
    """XML nie nadaje się do wizualizacji (format, DOCTYPE, rozmiar)."""


def sha256_hex(xml_bytes: bytes) -> str:
    return hashlib.sha256(xml_bytes).hexdigest()


def normalize_nip(value: str | None) -> str:
    digits = re.sub(r"\D", "", str(value or ""))
    return digits if _NIP_RE.match(digits) else ""


def assert_size(xml_bytes: bytes) -> None:
    if not xml_bytes:
        raise KSeFSourceXmlError("empty")
    if len(xml_bytes) > MAX_XML_BYTES:
        raise KSeFSourceXmlError("too_large")
    if _DOCTYPE_RE.search(xml_bytes):
        raise KSeFSourceXmlError("doctype")


def parse_source_xml(xml_bytes: bytes) -> etree._Element:
    """Zwraca drzewo albo rzuca KSeFSourceXmlError. Encje zewnętrzne są wyłączone."""
    assert_size(xml_bytes)
    parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        huge_tree=False,
        load_dtd=False,
        dtd_validation=False,
        remove_blank_text=False,
        collect_ids=False,
    )
    try:
        root = etree.fromstring(xml_bytes, parser)
    except etree.XMLSyntaxError as exc:
        raise KSeFSourceXmlError("parse") from exc
    return root


def _is_element(node: etree._Element) -> bool:
    """Komentarz i processing instruction mają tag-funkcję, nie nazwę elementu."""
    return isinstance(getattr(node, "tag", None), str)


def local_name(el: etree._Element) -> str:
    if not _is_element(el):
        return ""
    return etree.QName(el).localname


def schema_version(xml_bytes: bytes) -> str:
    """Wersja z kodSystemowy / WariantFormularza. Przy błędzie: unparsed."""
    try:
        root = parse_source_xml(xml_bytes)
    except KSeFSourceXmlError:
        return "unparsed"
    code = ""
    variant = ""
    for el in root.iter():
        if not _is_element(el):
            continue
        name = local_name(el)
        if name == "KodFormularza" and not code:
            code = (el.get("kodSystemowy") or "").strip()
        elif name == "WariantFormularza" and not variant:
            variant = (el.text or "").strip()
        if code and variant:
            break
    if code in _SCHEMA_BY_CODE:
        return _SCHEMA_BY_CODE[code]
    if code:
        return code[:32]
    if variant in {"1", "2", "3"}:
        return f"FA({variant})"
    root_name = local_name(root)
    return f"unknown:{root_name}"[:32]


def iter_filled_values(root: etree._Element) -> list[tuple[str, str]]:
    """Niepuste teksty i atrybuty w kolejności dokumentu. Ścieżka local-name."""
    found: list[tuple[str, str]] = []

    def walk(el: etree._Element, path: str) -> None:
        if not _is_element(el):
            return
        for attr, raw in el.attrib.items():
            value = (raw or "").strip()
            if value:
                found.append((f"{path}@{etree.QName(attr).localname}", value))
        text = (el.text or "").strip()
        if text:
            found.append((path, text))
        for child in el:
            if not _is_element(child):
                tail = (child.tail or "").strip()
                if tail:
                    found.append((path, tail))
                continue
            walk(child, f"{path}/{local_name(child)}")
            tail = (child.tail or "").strip()
            if tail:
                found.append((path, tail))

    walk(root, local_name(root))
    return found


def seller_nip(root: etree._Element) -> str:
    podmiot1 = _first(root, "Podmiot1")
    if podmiot1 is None:
        return ""
    ident = _first(podmiot1, "DaneIdentyfikacyjne")
    if ident is None:
        ident = podmiot1
    nip_el = _first(ident, "NIP")
    return normalize_nip(nip_el.text if nip_el is not None else "")


def issue_date(root: etree._Element) -> date | None:
    fa = _first(root, "Fa")
    scope = fa if fa is not None else root
    p1 = _first(scope, "P_1")
    raw = (p1.text or "").strip() if p1 is not None else ""
    match = _DATE_RE.match(raw)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _first(el: etree._Element, name: str) -> etree._Element | None:
    for child in el.iter():
        if _is_element(child) and local_name(child) == name:
            return child
    return None
