"""Pola płatności do e-maila o fakturach zakupowych.

Źródła: model faktury zakupowej oraz zarchiwizowany XML KSeF.
Bez kartoteki kontrahenta, bez historii, bez ponownego pobierania z KSeF,
bez OCR i bez parsowania PDF. Kwota do zapłaty to wyłącznie kwota brutto
dokumentu — bez obliczeń salda i bez statusu płatności.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID

from lxml import etree
from sqlalchemy.orm import Session

from app.persistence.models.invoice import InvoiceORM
from app.persistence.repositories.ksef_source_document_repository import (
    KSeFSourceDocumentRepository,
)
from app.services.ksef_source_xml import KSeFSourceXmlError, local_name, parse_source_xml

logger = logging.getLogger(__name__)

COPY_HINT = "(skopiuj paluszkiem)"
MISSING_DUE = "Termin płatności – brak danych"
MISSING_ACCOUNT_LABEL = "Nr konta do przelewu"
MISSING_KSEF_LABEL = "Nr faktury KSeF do przelewu"
MISSING_VALUE = "Brak danych"

_DATE_ISO_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_ACCOUNT_CONTAINERS = frozenset({"RachunekBankowy", "RachunekBankowyFaktora"})
_ACCOUNT_NUMBER_TAGS = ("NrRB", "NrRBPL", "IBAN", "NrRachunku")
_PURPOSE_TAGS = ("OpisRachunku",)
_DUE_TEXT_TAGS = frozenset({"Termin", "TerminPlatnosci", "DataPlatnosci", "TerminOpis"})


@dataclass(frozen=True)
class BankAccountBlock:
    number: str
    purpose: str = ""


@dataclass(frozen=True)
class PurchasePaymentFields:
    seller_name: str
    invoice_number: str
    sale_date: str
    item_summary: str
    gross_copy: str
    currency: str
    due_terms: tuple[str, ...]
    accounts: tuple[BankAccountBlock, ...]
    ksef_number: str
    xml_status: str


def format_copy_amount(value: object) -> str:
    """Format prezentacyjny kwoty brutto: przecinek, bez tysięcy, ze znakiem."""
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return str(value)
    quantized = amount.quantize(Decimal("0.01"))
    return f"{quantized:.2f}".replace(".", ",")


def strip_account_spaces(value: str) -> str:
    """Usuwa wyłącznie spacje formatujące. Cyfry i kod kraju zostają."""
    return re.sub(r"\s+", "", value or "")


def format_display_date(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().strftime("%d.%m.%Y")
    if isinstance(value, date):
        return value.strftime("%d.%m.%Y")
    text = str(value).strip()
    match = _DATE_ISO_RE.match(text)
    if match:
        year, month, day = match.groups()
        return f"{day}.{month}.{year}"
    return text


def _element_text(el: etree._Element) -> str:
    return (el.text or "").strip()


def _child_text(el: etree._Element, names: tuple[str, ...]) -> str:
    wanted = set(names)
    for child in el:
        if not isinstance(getattr(child, "tag", None), str):
            continue
        if local_name(child) in wanted:
            text = _element_text(child)
            if text:
                return text
    return ""


def extract_due_terms_from_xml(root: etree._Element) -> list[str]:
    terms: list[str] = []
    seen_nodes: set[int] = set()
    for el in root.iter():
        if not isinstance(getattr(el, "tag", None), str):
            continue
        name = local_name(el)
        if name not in _DUE_TEXT_TAGS:
            continue
        if name == "TerminPlatnosci":
            child_terms = [
                _element_text(child)
                for child in el
                if isinstance(getattr(child, "tag", None), str)
                and local_name(child) in {"Termin", "DataPlatnosci", "TerminOpis"}
                and _element_text(child)
            ]
            if child_terms:
                for raw in child_terms:
                    formatted = format_display_date(raw) if _DATE_ISO_RE.match(raw) else raw
                    if formatted:
                        terms.append(formatted)
                seen_nodes.add(id(el))
                continue
        if id(el) in seen_nodes:
            continue
        # Unikaj dublowania Termin zagnieżdżonego, jeśli rodzic już go zebrał.
        parent = el.getparent()
        if parent is not None and local_name(parent) == "TerminPlatnosci":
            continue
        raw = _element_text(el)
        if not raw:
            continue
        formatted = format_display_date(raw) if name != "TerminOpis" and _DATE_ISO_RE.match(raw) else raw
        if formatted:
            terms.append(formatted)
    return terms


def extract_accounts_from_xml(root: etree._Element) -> list[BankAccountBlock]:
    accounts: list[BankAccountBlock] = []
    for el in root.iter():
        if not isinstance(getattr(el, "tag", None), str):
            continue
        if local_name(el) not in _ACCOUNT_CONTAINERS:
            continue
        raw_number = _child_text(el, _ACCOUNT_NUMBER_TAGS)
        number = strip_account_spaces(raw_number)
        if not number:
            continue
        purpose = _child_text(el, _PURPOSE_TAGS)
        if local_name(el) == "RachunekBankowyFaktora" and not purpose:
            purpose = "Rachunek faktora"
        accounts.append(BankAccountBlock(number=number, purpose=purpose))
    return accounts


def parse_payment_xml(xml_bytes: bytes | None) -> tuple[list[str], list[BankAccountBlock], str]:
    if not xml_bytes:
        return [], [], "missing"
    try:
        root = parse_source_xml(bytes(xml_bytes))
    except KSeFSourceXmlError as exc:
        logger.info("purchase email XML unavailable: %s", exc)
        return [], [], "invalid"
    except Exception:
        logger.info("purchase email XML parse failed", exc_info=True)
        return [], [], "invalid"
    return extract_due_terms_from_xml(root), extract_accounts_from_xml(root), "ok"


def load_archived_xml(session: Session, invoice: InvoiceORM) -> bytes | None:
    repo = KSeFSourceDocumentRepository(session)
    row = repo.get_by_invoice_id(invoice.id)
    if row is not None and row.xml_content:
        return bytes(row.xml_content)
    ksef_number = (invoice.ksef_reference_number or "").strip()
    buyer = invoice.buyer_snapshot_json if isinstance(invoice.buyer_snapshot_json, dict) else {}
    from app.services.ksef_source_xml import normalize_nip

    nip = normalize_nip(str(buyer.get("nip") or ""))
    if ksef_number and nip:
        row = repo.get_by_context_and_number(nip, ksef_number)
        if row is not None and row.xml_content:
            return bytes(row.xml_content)
    return None


def summarize_items(items: list) -> str:
    ordered = sorted(items or [], key=lambda item: (item.sort_order or 0, str(item.id)))
    if not ordered:
        return ""
    first = str(ordered[0].name or "").strip()
    extra = max(len(ordered) - 1, 0)
    if extra > 0:
        return f"{first} (+ {extra} poz.)" if first else f"(+ {extra} poz.)"
    return first


def build_payment_fields(
    session: Session,
    invoice: InvoiceORM,
) -> PurchasePaymentFields:
    seller = invoice.seller_snapshot_json if isinstance(invoice.seller_snapshot_json, dict) else {}
    totals = invoice.totals_json if isinstance(invoice.totals_json, dict) else {}
    # Ta sama kwota brutto, którą dotychczas prezentowało powiadomienie.
    gross_raw = totals.get("total_gross", 0)
    xml_bytes = None
    try:
        xml_bytes = load_archived_xml(session, invoice)
    except Exception:
        logger.info("purchase email archive lookup failed invoice_id=%s", invoice.id, exc_info=True)
        xml_bytes = None

    due_terms, accounts, xml_status = parse_payment_xml(xml_bytes)
    if not due_terms and invoice.due_date is not None:
        due_terms = [format_display_date(invoice.due_date)]

    ksef_number = (invoice.ksef_reference_number or "").strip()
    if not ksef_number and xml_bytes:
        repo = KSeFSourceDocumentRepository(session)
        archived = repo.get_by_invoice_id(invoice.id)
        if archived is not None:
            ksef_number = (archived.ksef_number or "").strip()

    sale_value = invoice.sale_date or invoice.issue_date
    return PurchasePaymentFields(
        seller_name=str(seller.get("name") or "—"),
        invoice_number=str(invoice.number_local or "—"),
        sale_date=format_display_date(sale_value) or "—",
        item_summary=summarize_items(list(invoice.items or [])),
        gross_copy=format_copy_amount(gross_raw),
        currency=str(invoice.currency or "PLN").strip() or "PLN",
        due_terms=tuple(due_terms),
        accounts=tuple(accounts),
        ksef_number=ksef_number,
        xml_status=xml_status,
    )


def header_line(fields: PurchasePaymentFields) -> str:
    base = f"{fields.seller_name} | {fields.invoice_number} | {fields.sale_date}"
    if fields.item_summary:
        return f"{base} | {fields.item_summary}"
    return base
