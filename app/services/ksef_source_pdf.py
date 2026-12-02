"""Czytelna wizualizacja faktury zakupowej z oficjalnego generatora MF.

PDF pochodzi z przypiętego CIRFMF/ksef-pdf-generator 1.1.48. To nie jest
wydruk drzewa XML. Brak archiwum zostawia dotychczasowy szablon zakupu
(bramka wdrożenia). Błąd renderera nie wraca do skróconego szablonu.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.security import AuthenticatedUser
from app.domain.models.invoice import Invoice
from app.persistence.models.ksef_source_document import KSeFSourceDocumentORM
from app.persistence.repositories.ksef_source_document_repository import (
    KSeFSourceDocumentRepository,
)
from app.services.ksef_official_pdf import (
    OFFICIAL_GENERATOR_COMMIT,
    OFFICIAL_GENERATOR_VERSION,
    KSeFOfficialPdfError,
    render_official_pdf,
)
from app.services.ksef_qr import build_invoice_verification_url
from app.services.ksef_source_xml import (
    KSeFSourceXmlError,
    issue_date,
    iter_filled_values,
    normalize_nip,
    parse_source_xml,
    seller_nip,
    sha256_hex,
)

logger = logging.getLogger(__name__)

RENDERER_ID = "cirfmf-ksef-pdf-generator"
RENDERER_VERSION = OFFICIAL_GENERATOR_VERSION
_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_FIELD_LABELS = {
    "P_1": "Data wystawienia",
    "P_1M": "Miejsce wystawienia",
    "P_2": "Numer faktury",
    "P_6": "Data dostawy lub wykonania usługi",
    "P_7": "Nazwa towaru lub usługi",
    "P_8A": "Miara",
    "P_8B": "Ilość",
    "P_9A": "Cena jednostkowa netto",
    "P_11": "Wartość sprzedaży netto",
    "P_12": "Stawka podatku",
    "P_13_1": "Suma netto stawki podstawowej",
    "P_14_1": "Kwota podatku stawki podstawowej",
    "P_15": "Kwota należności ogółem",
    "KodWaluty": "Kod waluty",
    "KursWaluty": "Kurs waluty",
    "RodzajFaktury": "Rodzaj faktury",
    "PrzyczynaKorekty": "Przyczyna korekty",
    "Nazwa": "Nazwa",
    "NIP": "NIP",
    "NrRB": "Rachunek bankowy",
    "OpisPlatnosci": "Opis płatności",
    "Termin": "Termin płatności",
    "StopkaFaktury": "Stopka",
    "ZNaglowek": "Nagłówek załącznika",
    "ZKlucz": "Klucz załącznika",
    "ZWartosc": "Wartość załącznika",
    "Akapit": "Akapit załącznika",
}


@dataclass(frozen=True)
class PurchaseVisualization:
    status: str
    pdf: bytes
    filename: str
    reason: str = ""
    html: str = ""


def safe_pdf_filename(ksef_number: str | None, fallback: str | None = None) -> str:
    raw = (ksef_number or fallback or "faktura").strip()
    cleaned = _FILENAME_RE.sub("_", raw).strip("._")[:80] or "faktura"
    return f"ksef-{cleaned}.pdf"


def default_cache_dir() -> Path:
    return Path(os.environ.get("IFG_KSEF_PDF_CACHE_DIR", "var/ksef_source_pdf_cache"))


def cache_key(
    *,
    xml_sha256: str,
    environment: str,
    ksef_number: str,
    context_nip: str,
) -> str:
    material = "|".join(
        (
            context_nip,
            xml_sha256,
            RENDERER_ID,
            RENDERER_VERSION,
            OFFICIAL_GENERATOR_COMMIT,
            environment,
            ksef_number,
        )
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def compact_text(value: str) -> str:
    return re.sub(r"\s+", "", value or "")


def missing_readable_values(text: str, xml_bytes: bytes) -> list[tuple[str, str]]:
    """Wartości XML, których zwinięty tekst PDF nie zawiera tyle razy, ile źródło."""
    try:
        root = parse_source_xml(xml_bytes)
    except KSeFSourceXmlError:
        return []
    folded = compact_text(text)
    seen: dict[str, int] = {}
    missing: list[tuple[str, str]] = []
    for path, value in iter_filled_values(root):
        needle = compact_text(value)
        if not needle:
            continue
        seen[needle] = seen.get(needle, 0) + 1
        if folded.count(needle) < seen[needle]:
            missing.append((path, value))
    return missing


def render_purchase_source_pdf(
    session: Session,
    invoice: Invoice,
    *,
    actor: AuthenticatedUser | None,
    company_nip: str | None,
    environment: str,
    cache_dir: Path | None = None,
    official_renderer: Callable[..., tuple[bytes, str]] | None = None,
) -> PurchaseVisualization:
    filename = safe_pdf_filename(
        getattr(invoice, "ksef_reference_number", None),
        str(getattr(invoice, "id", "faktura")),
    )
    loaded = _load_authorized(session, invoice, actor, company_nip)
    if isinstance(loaded, str):
        if loaded == "missing_xml":
            return PurchaseVisualization(
                status="legacy", pdf=b"", filename=filename, reason=loaded
            )
        return PurchaseVisualization(
            status="unavailable",
            pdf=b"",
            filename=filename,
            reason=loaded,
            html=_unavailable_html(
                getattr(invoice, "ksef_reference_number", None), loaded
            ),
        )
    row, nip = loaded
    xml_bytes = bytes(row.xml_content)
    key = cache_key(
        xml_sha256=row.xml_sha256,
        environment=environment or "",
        ksef_number=row.ksef_number,
        context_nip=nip,
    )
    directory = cache_dir if cache_dir is not None else default_cache_dir()
    cached = _read_cache(directory, key)
    if cached is not None:
        return PurchaseVisualization(status="ready", pdf=cached, filename=filename)

    qr_url = _qr_url(xml_bytes, environment)
    renderer = official_renderer or render_official_pdf
    try:
        pdf, text = renderer(
            xml_bytes,
            ksef_number=row.ksef_number,
            qr_url=qr_url,
        )
    except KSeFOfficialPdfError as exc:
        return PurchaseVisualization(
            status="unavailable",
            pdf=b"",
            filename=filename,
            reason=exc.reason,
            html=_unavailable_html(row.ksef_number, exc.reason),
        )
    except Exception:
        logger.info("KSeF official pdf failed ksef=%s", row.ksef_number)
        return PurchaseVisualization(
            status="unavailable",
            pdf=b"",
            filename=filename,
            reason="renderer",
            html=_unavailable_html(row.ksef_number, "renderer"),
        )
    if not pdf.startswith(b"%PDF-"):
        return PurchaseVisualization(
            status="unavailable",
            pdf=b"",
            filename=filename,
            reason="renderer",
            html=_unavailable_html(row.ksef_number, "renderer"),
        )

    gaps = missing_readable_values(text, xml_bytes)
    if gaps:
        supplement = _supplement_pdf(row.ksef_number, gaps)
        if supplement is None:
            return PurchaseVisualization(
                status="unavailable",
                pdf=b"",
                filename=filename,
                reason="partial",
                html=_unavailable_html(row.ksef_number, "partial"),
            )
        merged = _merge_pdfs(pdf, supplement)
        if merged is None:
            return PurchaseVisualization(
                status="unavailable",
                pdf=b"",
                filename=filename,
                reason="partial",
                html=_unavailable_html(row.ksef_number, "partial"),
            )
        pdf = merged
    if qr_url and compact_text(qr_url) not in compact_text(text):
        return PurchaseVisualization(
            status="unavailable",
            pdf=b"",
            filename=filename,
            reason="qr_missing",
            html=_unavailable_html(row.ksef_number, "qr_missing"),
        )
    _write_cache(directory, key, pdf)
    return PurchaseVisualization(status="ready", pdf=pdf, filename=filename)


def _load_authorized(
    session: Session,
    invoice: Invoice,
    actor: AuthenticatedUser | None,
    company_nip: str | None,
) -> KSeFSourceDocumentORM | tuple[KSeFSourceDocumentORM, str] | str:
    if (
        actor is None
        or not getattr(actor, "user_id", None)
        or not (getattr(actor, "role", "") or "").strip()
    ):
        return "forbidden"
    nip = normalize_nip(company_nip)
    if not nip:
        return "missing_context_nip"
    buyer = normalize_nip((getattr(invoice, "buyer_snapshot", None) or {}).get("nip"))
    if not buyer or buyer != nip:
        return "nip_mismatch"
    number = (getattr(invoice, "ksef_reference_number", None) or "").strip()
    if not number:
        return "identity_mismatch"
    repo = KSeFSourceDocumentRepository(session)
    row = repo.get_by_invoice_id(invoice.id)
    if row is None:
        row = repo.get_by_context_and_number(nip, number)
    if row is None:
        return "missing_xml"
    if row.context_nip != nip or row.ksef_number != number:
        return "identity_mismatch"
    if row.invoice_id is not None and row.invoice_id != invoice.id:
        return "identity_mismatch"
    if sha256_hex(bytes(row.xml_content)) != row.xml_sha256:
        return "hash_mismatch"
    return row, nip


def _qr_url(xml_bytes: bytes, environment: str) -> str | None:
    try:
        root = parse_source_xml(xml_bytes)
    except KSeFSourceXmlError:
        return None
    payload = build_invoice_verification_url(
        seller_nip=seller_nip(root),
        issue_date=issue_date(root),
        xml_bytes=xml_bytes,
        environment=environment,
    )
    if payload is None:
        return None
    return payload.url


def _unavailable_html(ksef_number: str | None, reason: str) -> str:
    reasons = {
        "missing_xml": "Brak zarchiwizowanego XML KSeF dla tej faktury zakupowej.",
        "missing_context_nip": "Brak kontekstu NIP uprawnionego podmiotu.",
        "nip_mismatch": "Faktura nie należy do kontekstu NIP tego podmiotu.",
        "identity_mismatch": "Numer KSeF archiwum nie zgadza się z fakturą.",
        "hash_mismatch": "Skrót archiwum nie zgadza się z zapisanymi bajtami XML.",
        "forbidden": "Brak uprawnienia do wizualizacji tej faktury.",
        "unsupported_schema": "Generator MF nie obsługuje tej wersji XML. Bajty pozostają w archiwum.",
        "renderer": "Generator wizualizacji KSeF nie zwrócił dokumentu.",
        "renderer_missing": "Lokalny generator wizualizacji KSeF nie jest zainstalowany.",
        "renderer_timeout": "Generator wizualizacji KSeF przekroczył limit czasu.",
        "qr_missing": "Wizualizacja nie zawiera kodu QR weryfikacji.",
        "partial": "Wizualizacja pominęła pola źródłowe i nie udało się ich dodać.",
        "parse": "XML źródłowy jest niepoprawny składniowo.",
        "doctype": "XML zawiera DOCTYPE i nie zostanie rozwinięty.",
    }
    message = reasons.get(reason, "Wizualizacja faktury KSeF jest niedostępna.")
    number = (ksef_number or "").strip() or "—"
    return (
        '<!DOCTYPE html><html lang="pl"><head><meta charset="utf-8"/>'
        "<title>Wizualizacja niedostępna</title></head><body>"
        "<h1>Wizualizacja niedostępna</h1>"
        f"<p>Numer KSeF: {_esc(number)}</p>"
        f"<p>{_esc(message)}</p><p>Kod: {_esc(reason)}</p></body></html>"
    )


def _supplement_pdf(ksef_number: str, gaps: list[tuple[str, str]]) -> bytes | None:
    rows = []
    for path, value in gaps:
        name = path.rsplit("/", 1)[-1]
        name = name.split("@", 1)[-1]
        label = _FIELD_LABELS.get(name, name)
        rows.append("<tr><th>" + _esc(label) + "</th><td>" + _esc(value) + "</td></tr>")
    html = f"""<!DOCTYPE html>
<html lang="pl"><head><meta charset="utf-8"/>
<style>
  @page {{ size: A4; margin: 14mm; }}
  body {{ font-family: "Liberation Sans", sans-serif; font-size: 11px; color: #1c1915; }}
  h1 {{ font-size: 16px; }}
  table {{ width: 100%; border-collapse: collapse; }}
  th, td {{ border-bottom: 1px solid #ddd; text-align: left; vertical-align: top; padding: 4px; }}
  th {{ width: 34%; font-weight: 600; }}
</style></head><body>
<h1>Pola źródłowe nieujęte w wizualizacji MF</h1>
<p>Numer KSeF: {_esc(ksef_number)}. Poniżej są tylko wartości, których nie ma w wizualizacji. Pozostała treść faktury jest na poprzednich stronach.</p>
<table>{"".join(rows)}</table>
</body></html>"""
    try:
        from weasyprint import HTML
    except Exception:
        return None
    try:
        pdf = HTML(string=html, base_url=None).write_pdf()
    except Exception:
        logger.info("KSeF source supplement pdf failed")
        return None
    if not pdf or not pdf.startswith(b"%PDF-"):
        return None
    return pdf


def _merge_pdfs(first: bytes, second: bytes) -> bytes | None:
    try:
        from pypdf import PdfReader, PdfWriter
    except Exception:
        return None
    try:
        writer = PdfWriter()
        for payload in (first, second):
            reader = PdfReader(BytesIO(payload))
            for page in reader.pages:
                writer.add_page(page)
        out = BytesIO()
        writer.write(out)
    except Exception:
        logger.info("KSeF source pdf merge failed")
        return None
    merged = out.getvalue()
    if not merged.startswith(b"%PDF-"):
        return None
    return merged


def _read_cache(directory: Path, key: str) -> bytes | None:
    path = directory / f"{key}.pdf"
    try:
        if not path.is_file():
            return None
        payload = path.read_bytes()
    except OSError:
        return None
    if not payload.startswith(b"%PDF-"):
        return None
    return payload


def _write_cache(directory: Path, key: str, payload: bytes) -> None:
    temporary = None
    try:
        directory.mkdir(parents=True, exist_ok=True)
        os.chmod(directory, 0o700)
        temporary = directory / f".{key}.{uuid.uuid4().hex}.tmp"
        fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
        os.chmod(temporary, 0o600)
        target = directory / f"{key}.pdf"
        os.replace(temporary, target)
        temporary = None
        os.chmod(target, 0o600)
    except OSError:
        logger.info("KSeF source pdf cache write skipped")
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def _esc(value: str) -> str:
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
