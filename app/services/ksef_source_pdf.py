"""Czytelna wizualizacja faktury zakupowej z oficjalnego generatora MF.

PDF pochodzi z przypiętego CIRFMF/ksef-pdf-generator 1.1.48. To nie jest
wydruk drzewa XML. Brak archiwum w tym module nie jest zgodą na skrócony
szablon: zwraca missing_xml. Dotychczasowy PDF zostaje wyłącznie przy fladze
legacy, poza tym modułem. Błąd renderera, parsera albo kodu QR nie jest
zapisywany jako gotowa wizualizacja.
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
from app.persistence.mappers.invoice_mapper import InvoiceMapper
from app.persistence.models.invoice import InvoiceORM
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
            "strict-final-pdf-text",
        )
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def compact_text(value: str) -> str:
    return re.sub(r"\s+", "", value or "")


_DISTINCTIVE_LETTER = re.compile(r"[A-Za-zĄąĆćĘęŁłŃńÓóŚśŹźŻż]")


def supplemental_gaps(text: str, root) -> list[tuple[str, str, int]]:
    """Wyraźne teksty, których nie widać w podanym tekście PDF.

    Krótkie liczby i daty nie wchodzą do tej listy. Wystąpienie „1” wewnątrz
    „100” albo daty wewnątrz numeru KSeF nie jest dowodem pola. Funkcja nie
    stwierdza, że wizualizacja MF pokrywa każdy element XSD. Pokrycie pól
    reprezentatywnych sprawdzają testy schematu, nie ta heurystyka.
    """
    folded = compact_text(text)
    seen: dict[str, int] = {}
    missing: list[tuple[str, str, int]] = []
    for path, value in iter_filled_values(root):
        needle = compact_text(value)
        if len(needle) < 12 or _DISTINCTIVE_LETTER.search(value) is None:
            continue
        seen[needle] = seen.get(needle, 0) + 1
        if folded.count(needle) < seen[needle]:
            missing.append((path, value, seen[needle]))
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
    try:
        root = parse_source_xml(xml_bytes)
    except KSeFSourceXmlError as exc:
        reason = exc.args[0] if exc.args else "parse"
        if reason not in {"parse", "doctype", "empty", "too_large"}:
            reason = "parse"
        return PurchaseVisualization(
            status="unavailable",
            pdf=b"",
            filename=filename,
            reason=reason,
            html=_unavailable_html(row.ksef_number, reason),
        )
    qr_url = _qr_url(root, xml_bytes, environment)
    if not qr_url:
        return PurchaseVisualization(
            status="unavailable",
            pdf=b"",
            filename=filename,
            reason="qr_missing",
            html=_unavailable_html(row.ksef_number, "qr_missing"),
        )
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

    renderer = official_renderer or render_official_pdf
    try:
        pdf, _renderer_text = renderer(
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

    official_text = _pdf_text(pdf)
    if official_text is None:
        return _partial(row.ksef_number, filename)
    gaps = supplemental_gaps(official_text, root)
    if gaps:
        supplement = _supplement_pdf(row.ksef_number, gaps)
        if supplement is None:
            return _partial(row.ksef_number, filename)
        merged = _merge_pdfs(pdf, supplement)
        if merged is None:
            return _partial(row.ksef_number, filename)
        pdf = merged
    verified = _verify_final_pdf(pdf, qr_url, row.ksef_number, gaps)
    if verified != "ready":
        return PurchaseVisualization(
            status="unavailable",
            pdf=b"",
            filename=filename,
            reason=verified,
            html=_unavailable_html(row.ksef_number, verified),
        )
    _write_cache(directory, key, pdf)
    return PurchaseVisualization(status="ready", pdf=pdf, filename=filename)


def reconcile_archived_pdfs(
    session: Session,
    *,
    actor: AuthenticatedUser,
    company_nip: str,
    environment: str,
    limit: int,
    cache_dir: Path | None = None,
) -> dict[str, int]:
    """Renderuje już zarchiwizowane, powiązane XML-e. Nie pobiera z KSeF."""
    repo = KSeFSourceDocumentRepository(session)
    report = repo.coverage(company_nip)
    checked = 0
    failed = 0
    bounded = max(0, int(limit))
    for invoice_id in repo.ready_invoice_ids(company_nip):
        if checked >= bounded:
            break
        orm = session.get(InvoiceORM, invoice_id)
        checked += 1
        if orm is None:
            failed += 1
            continue
        try:
            invoice = InvoiceMapper.to_domain(orm)
        except Exception:
            failed += 1
            continue
        visualized = render_purchase_source_pdf(
            session,
            invoice,
            actor=actor,
            company_nip=company_nip,
            environment=environment,
            cache_dir=cache_dir,
        )
        if visualized.status != "ready" or not visualized.pdf.startswith(b"%PDF-"):
            failed += 1
    report["render_checked"] = checked
    report["render_failed"] = failed
    report["render_pending"] = max(0, report["ready"] - checked)
    return report


def _partial(ksef_number: str, filename: str) -> PurchaseVisualization:
    return PurchaseVisualization(
        status="unavailable",
        pdf=b"",
        filename=filename,
        reason="partial",
        html=_unavailable_html(ksef_number, "partial"),
    )


def _verify_final_pdf(
    pdf: bytes,
    qr_url: str,
    ksef_number: str,
    gaps: list[tuple[str, str, int]],
) -> str:
    """Sprawdza bajty po ewentualnym dołączeniu suplementu, nie tekst sprzed scalenia."""
    text = _pdf_text(pdf)
    if text is None:
        return "partial"
    folded = compact_text(text)
    seen: dict[str, int] = {}
    for _path, value, _occurrence in gaps:
        needle = compact_text(value)
        seen[needle] = seen.get(needle, 0) + 1
        if folded.count(needle) < seen[needle]:
            return "partial"
    if compact_text(qr_url) not in folded or compact_text(ksef_number) not in folded:
        return "qr_missing"
    payloads = qr_payloads(pdf)
    if qr_url.strip() not in payloads:
        return "qr_missing"
    return "ready"


def qr_payloads(pdf: bytes) -> list[str]:
    """Odczytuje kody QR z wyrenderowanych stron. Pusty wynik nie jest dowodem."""
    try:
        import pypdfium2 as pdfium
        import zxingcpp
    except Exception:
        return []
    try:
        document = pdfium.PdfDocument(pdf)
    except Exception:
        return []
    found: list[str] = []
    try:
        for index in range(len(document)):
            page = document[index]
            try:
                bitmap = page.render(scale=3)
                image = bitmap.to_pil()
                for result in zxingcpp.read_barcodes(image):
                    if result.format != zxingcpp.BarcodeFormat.QRCode:
                        continue
                    text = (result.text or "").strip()
                    if text:
                        found.append(text)
            finally:
                page.close()
    except Exception:
        return []
    finally:
        document.close()
    return found


def _pdf_text(pdf: bytes) -> str | None:
    try:
        from pypdf import PdfReader

        reader = PdfReader(BytesIO(pdf))
        parts = [page.extract_text() or "" for page in reader.pages]
    except Exception:
        return None
    text = "\n".join(parts)
    if not text.strip():
        return None
    return text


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


def _qr_url(root, xml_bytes: bytes, environment: str) -> str | None:
    payload = build_invoice_verification_url(
        seller_nip=seller_nip(root),
        issue_date=issue_date(root),
        xml_bytes=xml_bytes,
        environment=environment,
    )
    if payload is None or not getattr(payload, "url", None):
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


def _gap_label(path: str, occurrence: int) -> str:
    leaf = path.rsplit("/", 1)[-1].split("@", 1)[-1]
    label = _FIELD_LABELS.get(leaf, leaf)
    return f"{label} · {path} · #{occurrence}"


def _supplement_pdf(ksef_number: str, gaps: list[tuple[str, str, int]]) -> bytes | None:
    rows = []
    for path, value, occurrence in gaps:
        rows.append(
            "<tr><th>"
            + _esc(_gap_label(path, occurrence))
            + "</th><td>"
            + _esc(value)
            + "</td></tr>"
        )
    html = f"""<!DOCTYPE html>
<html lang="pl"><head><meta charset="utf-8"/>
<style>
  @page {{ size: A4; margin: 14mm; }}
  body {{ font-family: "Liberation Sans", sans-serif; font-size: 11px; color: #1c1915; }}
  h1 {{ font-size: 16px; }}
  table {{ width: 100%; border-collapse: collapse; }}
  th, td {{ border-bottom: 1px solid #ddd; text-align: left; vertical-align: top; padding: 4px; }}
  th {{ width: 42%; font-weight: 600; }}
</style></head><body>
<h1>Pola źródłowe nieujęte w wizualizacji MF</h1>
<p>Numer KSeF: {_esc(ksef_number)}. Poniżej są tylko wyraźne teksty, których nie ma w tekście wizualizacji. Ścieżka i numer wystąpienia rozróżniają powtórzone pola. Krótkie liczby i daty nie są tu dopisywane. Ta strona nie stwierdza, że każdy element XML jest objęty wizualizacją.</p>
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
