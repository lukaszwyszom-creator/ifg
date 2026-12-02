"""Lokalna wizualizacja całego zarchiwizowanego XML faktury zakupowej KSeF.

Nie dopisuje ręcznie kolejnych pól do szablonu sprzedaży ani do klasycznego
PDF zakupu. Każdy niepusty tekst i atrybut XML trafia do dokumentu.
Oficjalne API KSeF nie zwraca PDF. Generator CIRFMF/ksef-pdf-generator 1.1.48
(MIT) jest biblioteką przeglądarkową (File/Blob, FA(1)/FA(2)/FA(3)) i nie jest
wywoływany z kontenera API. Ten renderer nie deklaruje identyczności z portalem.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from lxml import etree
from sqlalchemy.orm import Session

from app.domain.models.invoice import Invoice
from app.persistence.repositories.ksef_source_document_repository import (
    KSeFSourceDocumentRepository,
)
from app.services.ksef_qr import build_invoice_verification_url, render_qr_png_data_uri
from app.services.ksef_source_xml import (
    KSeFSourceXmlError,
    issue_date,
    iter_filled_values,
    local_name,
    normalize_nip,
    parse_source_xml,
    seller_nip,
)

logger = logging.getLogger(__name__)

RENDERER_ID = "ifg-ksef-source-xml"
RENDERER_VERSION = "1"
OFFICIAL_GENERATOR_VERSION = "1.1.48"
_MAX_NODES = 8000
_BLOB_RE = re.compile(r"^[A-Za-z0-9+/=\s]+$")
_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")

DISCLAIMER = (
    "Wizualizacja lokalna pełnego XML źródłowego KSeF. "
    "Nie jest deklarowana identyczność z portalem Ministerstwa Finansów."
)

_LABELS = {
    "Podmiot1": "Sprzedawca",
    "Podmiot2": "Nabywca",
    "Podmiot3": "Podmiot trzeci",
    "Fa": "Dane faktury",
    "FaWiersz": "Wiersz",
    "Platnosc": "Płatność",
    "Adnotacje": "Adnotacje",
    "Stopka": "Stopka",
    "Zalacznik": "Załącznik",
    "Rozliczenie": "Rozliczenie",
    "WarunkiTransakcji": "Warunki transakcji",
}


def safe_pdf_filename(ksef_number: str | None, fallback: str | None = None) -> str:
    raw = (ksef_number or fallback or "faktura").strip()
    cleaned = _FILENAME_RE.sub("_", raw).strip("._")[:80] or "faktura"
    return f"ksef-{cleaned}.pdf"


def default_cache_dir() -> Path:
    return Path(os.environ.get("IFG_KSEF_PDF_CACHE_DIR", "var/ksef_source_pdf_cache"))


def cache_key(*, xml_sha256: str, environment: str, ksef_number: str) -> str:
    material = (
        f"{xml_sha256}|{RENDERER_ID}|{RENDERER_VERSION}|{environment}|{ksef_number}"
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def missing_filled_values(html: str, xml_bytes: bytes) -> list[tuple[str, str]]:
    """Wartości XML, których nie ma w HTML. Długi base64 jest pokryty skrótem."""
    try:
        root = parse_source_xml(xml_bytes)
    except KSeFSourceXmlError:
        return []
    missing: list[tuple[str, str]] = []
    for path, value in iter_filled_values(root):
        if _is_opaque_blob(value):
            if "zachowano w XML" not in html:
                missing.append((path, value))
            continue
        escaped = value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        if value not in html and escaped not in html:
            missing.append((path, value))
    return missing


def render_source_html(
    xml_bytes: bytes,
    *,
    ksef_number: str,
    context_nip: str,
    schema: str,
    xml_sha256: str,
    fetched_at: datetime,
    environment: str,
) -> tuple[str, str]:
    """Zwraca (html, status) gdzie status to ready | partial | unavailable."""
    try:
        root = parse_source_xml(xml_bytes)
    except KSeFSourceXmlError as exc:
        return _unavailable_html(
            ksef_number, exc.args[0] if exc.args else "parse"
        ), "unavailable"

    parts: list[str] = []
    state = {"nodes": 0, "truncated": False}
    _render_element(root, parts, state, depth=0)
    status = "partial" if state["truncated"] else "ready"
    qr_html = _qr_block(root, xml_bytes, environment)
    fetched = fetched_at.isoformat(timespec="seconds")
    note = ""
    if state["truncated"]:
        note = (
            '<p class="warn">Osiągnięto limit liczby węzłów wizualizacji. '
            "Pominięty ogon nie jest dorysowany ze szablonu księgowego. "
            "Pełne bajty pozostają w archiwum XML.</p>"
        )
    html = f"""<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="utf-8"/>
<title>KSeF {_esc(ksef_number)}</title>
<style>
  @page {{ size: A4; margin: 14mm; }}
  body {{ font-family: "Liberation Sans", "DejaVu Sans", sans-serif; color: #1c1915; font-size: 11px; }}
  h1 {{ font-size: 18px; margin: 0 0 6px; }}
  h2 {{ font-size: 13px; margin: 14px 0 6px; border-bottom: 1px solid #d9d2c5; }}
  .disclaimer {{ color: #5c5346; }}
  .meta {{ display: grid; grid-template-columns: 180px 1fr; gap: 2px 8px; margin: 10px 0; }}
  .meta dt {{ color: #5c5346; }}
  .meta dd {{ margin: 0; word-break: break-all; }}
  .node {{ margin: 2px 0 2px 10px; }}
  .tag {{ color: #6b6256; }}
  .val {{ white-space: pre-wrap; word-break: break-word; }}
  .warn {{ background: #fff6e8; padding: 8px; }}
  img.qr {{ width: 132px; height: 132px; }}
</style>
</head>
<body>
<h1>Faktura źródłowa KSeF</h1>
<p class="disclaimer">{_esc(DISCLAIMER)}</p>
<p class="disclaimer">Renderer {RENDERER_ID} {RENDERER_VERSION}. Oficjalny generator MF
{OFFICIAL_GENERATOR_VERSION} nie jest osadzonym procesem tego PDF.</p>
<dl class="meta">
  <dt>Numer KSeF</dt><dd>{_esc(ksef_number)}</dd>
  <dt>Kontekst NIP</dt><dd>{_esc(context_nip)}</dd>
  <dt>Schemat</dt><dd>{_esc(schema)}</dd>
  <dt>SHA-256</dt><dd>{_esc(xml_sha256)}</dd>
  <dt>Pobrano</dt><dd>{_esc(fetched)}</dd>
</dl>
{qr_html}
{note}
{"".join(parts)}
</body>
</html>"""
    return html, status


def render_purchase_source_html(
    session: Session,
    invoice: Invoice,
    *,
    company_nip: str | None,
    environment: str,
) -> tuple[str, str]:
    loaded = _load_authorized(session, invoice, company_nip)
    if isinstance(loaded, str):
        return _unavailable_html(
            getattr(invoice, "ksef_reference_number", None), loaded
        ), "unavailable"
    row, _nip = loaded
    xml_bytes = bytes(row.xml_content)
    return render_source_html(
        xml_bytes,
        ksef_number=row.ksef_number,
        context_nip=row.context_nip,
        schema=row.schema_version,
        xml_sha256=row.xml_sha256,
        fetched_at=row.fetched_at,
        environment=environment,
    )


def render_purchase_source_pdf(
    session: Session,
    invoice: Invoice,
    *,
    company_nip: str | None,
    environment: str,
    cache_dir: Path | None = None,
    pdf_writer: Callable[[str], bytes] | None = None,
) -> tuple[bytes, str, str]:
    filename = safe_pdf_filename(
        getattr(invoice, "ksef_reference_number", None),
        str(getattr(invoice, "id", "faktura")),
    )
    loaded = _load_authorized(session, invoice, company_nip)
    if isinstance(loaded, str):
        html = _unavailable_html(
            getattr(invoice, "ksef_reference_number", None), loaded
        )
        pdf, _rendered = _html_to_pdf(html, pdf_writer)
        return pdf, filename, "unavailable"
    row, _nip = loaded
    xml_bytes = bytes(row.xml_content)
    key = cache_key(
        xml_sha256=row.xml_sha256,
        environment=environment or "",
        ksef_number=row.ksef_number,
    )
    directory = cache_dir if cache_dir is not None else default_cache_dir()
    cached = _read_cache(directory, key)
    if cached is not None:
        return cached, filename, "ready"
    html, status = render_source_html(
        xml_bytes,
        ksef_number=row.ksef_number,
        context_nip=row.context_nip,
        schema=row.schema_version,
        xml_sha256=row.xml_sha256,
        fetched_at=row.fetched_at,
        environment=environment,
    )
    pdf, rendered = _html_to_pdf(html, pdf_writer)
    if not rendered:
        return pdf, filename, "unavailable"
    if status == "ready":
        _write_cache(directory, key, pdf)
    return pdf, filename, status


def _load_authorized(session: Session, invoice: Invoice, company_nip: str | None):
    nip = normalize_nip(company_nip)
    if not nip:
        return "missing_context_nip"
    buyer = normalize_nip((getattr(invoice, "buyer_snapshot", None) or {}).get("nip"))
    if buyer and buyer != nip:
        return "nip_mismatch"
    repo = KSeFSourceDocumentRepository(session)
    row = repo.get_by_invoice_id(invoice.id)
    if row is None:
        number = (getattr(invoice, "ksef_reference_number", None) or "").strip()
        if number:
            row = repo.get_by_context_and_number(nip, number)
    if row is None:
        return "missing_xml"
    if row.context_nip != nip:
        return "nip_mismatch"
    return row, nip


def _unavailable_html(ksef_number: str | None, reason: str) -> str:
    reasons = {
        "missing_xml": "Brak zarchiwizowanego XML KSeF dla tej faktury zakupowej.",
        "missing_context_nip": "Brak kontekstu NIP uprawnionego podmiotu.",
        "nip_mismatch": "Faktura nie należy do kontekstu NIP tego podmiotu.",
        "parse": "XML źródłowy jest niepoprawny składniowo. Bajty pozostają w archiwum, jeśli zostały zapisane.",
        "doctype": "XML zawiera DOCTYPE i nie zostanie rozwinięty.",
        "too_large": "XML przekracza limit rozmiaru wizualizacji.",
        "empty": "Pusty dokument XML.",
        "renderer": "Renderer PDF nie zwrócił dokumentu. Skrócony szablon księgowy nie jest używany.",
    }
    message = reasons.get(reason, "Wizualizacja źródłowego XML jest niedostępna.")
    number = (ksef_number or "").strip() or "—"
    return f"""<!DOCTYPE html>
<html lang="pl"><head><meta charset="utf-8"/><title>Wizualizacja niedostępna</title></head>
<body>
<h1>Wizualizacja niedostępna</h1>
<p>{_esc(DISCLAIMER)}</p>
<p>Numer KSeF: {_esc(number)}</p>
<p>{_esc(message)}</p>
<p>Kod: {_esc(reason)}</p>
</body></html>"""


def _qr_block(root: etree._Element, xml_bytes: bytes, environment: str) -> str:
    payload = build_invoice_verification_url(
        seller_nip=seller_nip(root),
        issue_date=issue_date(root),
        xml_bytes=xml_bytes,
        environment=environment,
    )
    if payload is None:
        return '<p class="warn">Kod I QR niedostępny: w XML brak poprawnego NIP sprzedawcy lub daty wystawienia P_1.</p>'
    image = render_qr_png_data_uri(payload.url)
    image_html = f'<img class="qr" alt="Kod I KSeF" src="{image}"/>' if image else ""
    return (
        "<section><h2>Kod I — weryfikacja</h2>"
        f'<p class="val">{_esc(payload.url)}</p>{image_html}</section>'
    )


def _render_element(
    el: etree._Element, parts: list[str], state: dict, depth: int
) -> None:
    if state["nodes"] >= _MAX_NODES:
        state["truncated"] = True
        return
    state["nodes"] += 1
    name = local_name(el)
    label = _LABELS.get(name, name)
    heading = depth <= 1 and name in _LABELS
    if heading:
        parts.append(f'<h2>{_esc(label)} <span class="tag">{_esc(name)}</span></h2>')
    else:
        parts.append('<div class="node">')
        parts.append(f'<span class="tag">{_esc(name)}</span>')
    for attr, raw in el.attrib.items():
        value = (raw or "").strip()
        if not value:
            continue
        attr_name = etree.QName(attr).localname
        parts.append(
            f'<div class="val"><span class="tag">@{_esc(attr_name)}</span> {_esc(value)}</div>'
        )
    text = (el.text or "").strip()
    if text:
        shown = _present_value(text)
        parts.append(f'<div class="val">{shown}</div>')
    for child in list(el):
        _render_element(child, parts, state, depth + 1)
    if not heading:
        parts.append("</div>")


def _present_value(value: str) -> str:
    if _is_opaque_blob(value):
        compact = re.sub(r"\s+", "", value)
        return _esc(f"[załącznik binarny, {len(compact)} znaków, zachowano w XML]")
    return _esc(value)


def _is_opaque_blob(value: str) -> bool:
    compact = re.sub(r"\s+", "", value)
    return len(compact) > 240 and _BLOB_RE.match(value) is not None


def _html_to_pdf(
    html: str, pdf_writer: Callable[[str], bytes] | None
) -> tuple[bytes, bool]:
    """Drugi element mówi, czy PDF pochodzi z renderera, a nie z komunikatu błędu."""
    if pdf_writer is not None:
        try:
            payload = pdf_writer(html)
        except Exception:
            logger.warning("source pdf writer failed")
            return _minimal_pdf(
                ["Wizualizacja niedostepna: blad renderera PDF."]
            ), False
        if payload.startswith(b"%PDF"):
            return payload, True
        return _minimal_pdf(
            ["Wizualizacja niedostepna: renderer nie zwrocil PDF."]
        ), False
    try:
        from weasyprint import HTML
    except Exception:
        logger.warning("weasyprint import failed for source pdf")
        return _minimal_pdf(["Wizualizacja niedostepna: brak renderera PDF."]), False
    try:
        pdf = HTML(string=html, base_url=None).write_pdf()
    except Exception:
        logger.warning("weasyprint write_pdf failed for source pdf")
        return _minimal_pdf(["Wizualizacja niedostepna: blad renderera PDF."]), False
    if not pdf or not pdf.startswith(b"%PDF"):
        return _minimal_pdf(
            ["Wizualizacja niedostepna: renderer nie zwrocil PDF."]
        ), False
    return pdf, True


def _read_cache(directory: Path, key: str) -> bytes | None:
    path = directory / f"{key}.pdf"
    try:
        if not path.is_file():
            return None
        payload = path.read_bytes()
    except OSError:
        return None
    if not payload.startswith(b"%PDF"):
        return None
    return payload


def _write_cache(directory: Path, key: str, payload: bytes) -> None:
    try:
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / f"{key}.pdf"
        temporary = directory / f".{key}.tmp"
        temporary.write_bytes(payload)
        os.chmod(temporary, 0o600)
        temporary.replace(target)
        os.chmod(target, 0o600)
    except OSError:
        logger.info("KSeF source pdf cache write skipped")


def _minimal_pdf(lines: list[str]) -> bytes:
    commands = ["BT", "/F1 11 Tf"]
    y = 800
    for line in lines[:20]:
        encoded = line.encode("latin-1", errors="replace").decode("latin-1")
        encoded = encoded.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        commands.append(f"1 0 0 1 48 {y} Tm ({encoded}) Tj")
        y -= 16
    commands.append("ET")
    stream = "\n".join(commands).encode("latin-1")
    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Count 1 /Kids [3 0 R] >> endobj\n",
        (
            b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n"
        ),
        b"4 0 obj << /Length "
        + str(len(stream)).encode("ascii")
        + b" >> stream\n"
        + stream
        + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    chunks = [b"%PDF-1.4\n"]
    offsets = [0]
    for obj in objects:
        offsets.append(sum(len(part) for part in chunks))
        chunks.append(obj)
    xref_at = sum(len(part) for part in chunks)
    xref = [f"xref\n0 {len(offsets)}\n", "0000000000 65535 f \n"]
    xref.extend(f"{offset:010d} 00000 n \n" for offset in offsets[1:])
    xref.append(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF"
    )
    chunks.append("".join(xref).encode("ascii"))
    return b"".join(chunks)


def _esc(value: str) -> str:
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
