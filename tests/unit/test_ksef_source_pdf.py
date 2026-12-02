"""Wizualizacja zakupów KSeF: archiwum, generator MF i bramka przed backfillem."""

from __future__ import annotations

import importlib.util
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from lxml import etree
from pypdf import PdfReader
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.deps import (
    get_current_user,
    get_db_session,
    get_invoice_service,
    get_settings_service,
)
from app.core.config import settings
from app.core.security import AuthenticatedUser
from app.domain.enums import InvoiceStatus
from app.domain.models.invoice import Invoice, InvoiceItem
from app.integrations.ksef.client import KSeFClientError, KSeFRateLimitDeferredError
from app.main import app
from app.persistence.base import Base
from app.persistence.models.invoice import InvoiceORM
from app.persistence.models.ksef_source_document import KSeFSourceDocumentORM
from app.schemas.invoice import InvoiceResponse
from app.services.ksef_official_pdf import KSeFOfficialPdfError, render_official_pdf
from app.services.ksef_qr import sha256_digest_base64url
from app.services.ksef_source_archive import KSeFSourceArchiveService
from app.services.ksef_source_pdf import (
    PurchaseVisualization,
    _gap_label,
    _supplement_pdf,
    _verify_final_pdf,
    cache_key,
    compact_text,
    qr_payloads,
    reconcile_archived_pdfs,
    render_purchase_source_pdf,
    supplemental_gaps,
)
from app.services.ksef_source_xml import (
    MAX_XML_BYTES,
    iter_filled_values,
    parse_source_xml,
    schema_version,
)
from app.services.pdf_service import render_invoice_html

NIP = "1130000000"
SELLER = "5250000000"
KSEF = "5250000000-20260315-ABCDEF-123456-01"
CORRECTED = "5250000000-20260115-ABCDEF-123456-02"
ADVANCE = "5250000000-20260202-ABCDEF-123456-03"
ACTOR = AuthenticatedUser(
    user_id=str(uuid.uuid4()), username="tester", role="administrator"
)
LONG = (
    "Synthetic installation and training for the demonstration buyer, "
    "including weekday support, a written handover and a follow-up visit, "
    "described in ordinary English so a long sentence is not treated as a binary attachment. "
    "Reference SYN-LONG-TEXT."
)
BLOB = "A" * 200
ROOT = Path(__file__).resolve().parents[2]
XSD_DIR = ROOT / "tests" / "fixtures" / "ksef_xsd"
_XSD_MAP = {
    "http://crd.gov.pl/xml/schematy/dziedzinowe/mf/2022/01/05/eD/DefinicjeTypy/StrukturyDanych_v10-0E.xsd": XSD_DIR
    / "StrukturyDanych_v10-0E.xsd",
    "http://crd.gov.pl/xml/schematy/dziedzinowe/mf/2021/06/09/eD/DefinicjeTypy/StrukturyDanych_v9-0E.xsd": XSD_DIR
    / "StrukturyDanych_v9-0E.xsd",
}


def _fa(code: str) -> bytes:
    variant = {"FA (1)": "1", "FA (2)": "2", "FA (3)": "3"}[code]
    ns = {
        "1": "http://crd.gov.pl/wzor/2021/11/29/11089/",
        "2": "http://crd.gov.pl/wzor/2023/06/29/12648/",
        "3": "http://crd.gov.pl/wzor/2025/06/25/13775/",
    }[variant]

    def address(street: str, number: str, city: str, postal: str) -> str:
        if variant == "1":
            return (
                "<Adres><AdresPol><KodKraju>PL</KodKraju>"
                f"<Ulica>{street}</Ulica><NrDomu>{number}</NrDomu>"
                f"<Miejscowosc>{city}</Miejscowosc><KodPocztowy>{postal}</KodPocztowy>"
                "</AdresPol></Adres>"
            )
        return (
            "<Adres><KodKraju>PL</KodKraju>"
            f"<AdresL1>ul. {street} {number}</AdresL1><AdresL2>{postal} {city}</AdresL2></Adres>"
        )

    seller_address = address("Testowa", "1", "Warszawa", "00-001")
    buyer_address = address("Kupiecka", "2", "Warszawa", "00-002")
    third_address = address("Trzecia", "3", "Warszawa", "00-003")
    name_tag = "PelnaNazwa" if variant == "1" else "Nazwa"
    extra_buyer = ""
    correction = ""
    if variant == "3":
        extra_buyer = "<JST>2</JST><GV>2</GV>"
        correction = f"""
    <RodzajFaktury>KOR</RodzajFaktury>
    <PrzyczynaKorekty>Przyczyna SYN-KOREKTA</PrzyczynaKorekty>
    <DaneFaKorygowanej>
      <DataWystFaKorygowanej>2026-01-15</DataWystFaKorygowanej>
      <NrFaKorygowanej>FV-SYN-ORIG</NrFaKorygowanej>
      <NrKSeF>1</NrKSeF>
      <NrKSeFFaKorygowanej>{CORRECTED}</NrKSeFFaKorygowanej>
    </DaneFaKorygowanej>"""
    else:
        correction = "<RodzajFaktury>VAT</RodzajFaktury>"
    advance = ""
    attachment = ""
    rows = f"""<FaWiersz>
      <NrWierszaFa>1</NrWierszaFa>
      <P_7>{LONG}</P_7>
      <P_8A>szt.</P_8A><P_8B>1</P_8B><P_9A>100.00</P_9A><P_11>100.00</P_11><P_12>23</P_12>
    </FaWiersz>
    <FaWiersz>
      <NrWierszaFa>2</NrWierszaFa>
      <P_7>Usluga dodatkowa SYN-LINE-B</P_7>
      <P_8A>godz.</P_8A><P_8B>2</P_8B><P_9A>25.00</P_9A><P_11>50.00</P_11><P_12>23</P_12>
    </FaWiersz>"""
    lines = rows
    payment = """<Platnosc>
      <TerminPlatnosci><Termin>2026-04-15</Termin></TerminPlatnosci>
      <PlatnoscInna>1</PlatnoscInna>
      <OpisPlatnosci>Przelew SYN-PLATNOSC</OpisPlatnosci>
      <RachunekBankowy>
        <NrRB>00000000000000000000000000</NrRB>
        <NazwaBanku>Bank Syntetyczny</NazwaBanku>
      </RachunekBankowy>
    </Platnosc>"""
    if variant == "1":
        payment = """<Platnosc>
      <TerminyPlatnosci><TerminPlatnosci>2026-04-15</TerminPlatnosci></TerminyPlatnosci>
      <PlatnoscInna>1</PlatnoscInna>
      <OpisPlatnosci>Przelew SYN-PLATNOSC</OpisPlatnosci>
      <RachunekBankowy>
        <NrRBPL>00000000000000000000000000</NrRBPL>
        <NazwaBanku>Bank Syntetyczny</NazwaBanku>
      </RachunekBankowy>
    </Platnosc>"""
    annotations = """<Adnotacje>
      <P_16>2</P_16><P_17>2</P_17><P_18>2</P_18><P_18A>2</P_18A>
      <Zwolnienie><P_19N>1</P_19N></Zwolnienie>
      <NoweSrodkiTransportu><P_22N>1</P_22N></NoweSrodkiTransportu>
      <P_23>2</P_23>
      <PMarzy><P_PMarzyN>1</P_PMarzyN></PMarzy>
    </Adnotacje>"""
    if variant == "1":
        annotations = """<Adnotacje>
      <P_16>2</P_16><P_17>2</P_17><P_18>2</P_18><P_18A>2</P_18A>
      <P_19>2</P_19><P_22>2</P_22><P_23>2</P_23><P_PMarzy>2</P_PMarzy>
    </Adnotacje>"""
        lines = f"""<FaWiersze>
      <LiczbaWierszyFaktury>2</LiczbaWierszyFaktury>
      <WartoscWierszyFaktury1>150.00</WartoscWierszyFaktury1>
      {rows}
    </FaWiersze>"""
    if variant == "3":
        advance = f"""
    <FakturaZaliczkowa>
      <NrKSeFFaZaliczkowej>{ADVANCE}</NrKSeFFaZaliczkowej>
    </FakturaZaliczkowa>"""
        attachment = f"""
  <Zalacznik>
    <BlokDanych>
      <ZNaglowek>Zalacznik SYN-ATTACH</ZNaglowek>
      <MetaDane><ZKlucz>Opis</ZKlucz><ZWartosc>META-SYN-ATTACH</ZWartosc></MetaDane>
      <MetaDane><ZKlucz>Bin</ZKlucz><ZWartosc>{BLOB}</ZWartosc></MetaDane>
    </BlokDanych>
  </Zalacznik>"""
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Faktura xmlns="{ns}">
  <Naglowek>
    <KodFormularza kodSystemowy="{code}" wersjaSchemy="1-0E">FA</KodFormularza>
    <WariantFormularza>{variant}</WariantFormularza>
    <DataWytworzeniaFa>2026-03-15T08:00:00Z</DataWytworzeniaFa>
    <SystemInfo>IFG synthetic</SystemInfo>
  </Naglowek>
  <Podmiot1>
    <DaneIdentyfikacyjne>
      <NIP>{SELLER}</NIP>
      <{name_tag}>Sprzedawca Syntetyczny</{name_tag}>
    </DaneIdentyfikacyjne>
    {seller_address}
  </Podmiot1>
  <Podmiot2>
    <DaneIdentyfikacyjne>
      <NIP>{NIP}</NIP>
      <{name_tag}>Nabywca Syntetyczny</{name_tag}>
    </DaneIdentyfikacyjne>
    {buyer_address}
    {extra_buyer}
  </Podmiot2>
  <Podmiot3>
    <DaneIdentyfikacyjne><NIP>7010000000</NIP><{name_tag}>Podmiot trzeci SYN</{name_tag}></DaneIdentyfikacyjne>
    {third_address}
    <Rola>2</Rola>
  </Podmiot3>
  <Fa>
    <KodWaluty>EUR</KodWaluty>
    <P_1>2026-03-15</P_1>
    <P_1M>Warszawa</P_1M>
    <P_2>FV-SYN-001</P_2>
    <P_6>2026-03-10</P_6>
    <P_13_1>150.00</P_13_1>
    <P_14_1>34.50</P_14_1>
    <P_15>184.50</P_15>
    {annotations}
    {correction}
    <DodatkowyOpis><Klucz>Uwaga</Klucz><Wartosc>WSPOLNY-OPIS-SYN</Wartosc></DodatkowyOpis>
    <DodatkowyOpis><Klucz>Powtorka</Klucz><Wartosc>WSPOLNY-OPIS-SYN</Wartosc></DodatkowyOpis>
    {advance}
    {lines}
    {payment}
  </Fa>
  <Stopka><Informacje><StopkaFaktury>Stopka SYN-STOPKA</StopkaFaktury></Informacje></Stopka>
  {attachment}
</Faktura>
"""
    return xml.encode("utf-8")


def _schema_for(code: str) -> etree.XMLSchema:
    filename = {"FA (1)": "fa1.xsd", "FA (2)": "fa2.xsd", "FA (3)": None}[code]
    path = (
        ROOT / "app" / "integrations" / "ksef" / "fa3.xsd"
        if filename is None
        else XSD_DIR / filename
    )
    raw = path.read_text(encoding="utf-8")
    for url, local in _XSD_MAP.items():
        raw = raw.replace(url, local.resolve().as_uri())
    return etree.XMLSchema(etree.fromstring(raw.encode("utf-8")))


def _pdf_text(payload: bytes) -> str:
    reader = PdfReader(__import__("io").BytesIO(payload))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


@pytest.fixture()
def db() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session = Session(bind=engine)
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _purchase(
    db: Session,
    *,
    number: str,
    gross: str = "184.50",
    buyer: str = NIP,
    created_at: datetime | None = None,
) -> InvoiceORM:
    now = created_at or datetime.now(UTC)
    row = InvoiceORM(
        id=uuid.uuid4(),
        number_local=f"LOC-{number[-6:]}",
        status="accepted",
        payment_status="unpaid",
        seller_snapshot_json={"nip": SELLER, "name": "NIE-POKAZUJ-SNAP-SPRZEDAWCY"},
        buyer_snapshot_json={"nip": buyer, "name": "NIE-POKAZUJ-SNAP-NABYWCY"},
        totals_json={"total_net": "150.00", "total_vat": "34.50", "total_gross": gross},
        issue_date=date(2026, 3, 15),
        sale_date=date(2026, 3, 15),
        due_date=date(2026, 4, 15),
        currency="EUR",
        direction="purchase",
        ksef_reference_number=number,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    db.flush()
    return row


def _domain(row: InvoiceORM) -> Invoice:
    now = datetime.now(UTC)
    return Invoice(
        id=row.id,
        status=InvoiceStatus.ACCEPTED,
        issue_date=row.issue_date,
        sale_date=row.sale_date,
        currency=row.currency,
        seller_snapshot=dict(row.seller_snapshot_json),
        buyer_snapshot=dict(row.buyer_snapshot_json),
        items=[
            InvoiceItem(
                name="pozycja-domenowa",
                quantity=Decimal("1"),
                unit="szt.",
                unit_price_net=Decimal("1"),
                vat_rate=Decimal("23"),
                net_total=Decimal("1"),
                vat_total=Decimal("0.23"),
                gross_total=Decimal("1.23"),
            )
        ],
        total_net=Decimal("150.00"),
        total_vat=Decimal("34.50"),
        total_gross=Decimal("184.50"),
        created_at=now,
        updated_at=now,
        number_local=row.number_local,
        ksef_reference_number=row.ksef_reference_number,
        direction="purchase",
        due_date=row.due_date,
    )


def _load_revision(filename: str):
    path = ROOT / "alembic" / "versions" / filename
    spec = importlib.util.spec_from_file_location(filename, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_revisions_follow_current_head() -> None:
    source = _load_revision("q7r8s9t0u1v2_ksef_source_documents.py")
    attempts = _load_revision("r8s9t0u1v2w3_ksef_source_fetch_attempts.py")
    assert source.down_revision == "p6q7r8s9t0u1"
    assert attempts.down_revision == "q7r8s9t0u1v2"
    assert callable(source.upgrade) and callable(source.downgrade)
    assert callable(attempts.upgrade) and callable(attempts.downgrade)


@pytest.mark.parametrize("code", ["FA (1)", "FA (2)", "FA (3)"])
def test_fixture_matches_official_schema_and_renderer_text(code: str) -> None:
    xml = _fa(code)
    schema = _schema_for(code)
    document = etree.fromstring(xml)
    assert schema.validate(document), schema.error_log.last_error
    assert (
        schema_version(xml)
        == {"FA (1)": "FA(1)", "FA (2)": "FA(2)", "FA (3)": "FA(3)"}[code]
    )
    pdf, text = render_official_pdf(xml, ksef_number=KSEF, qr_url=None)
    assert pdf.startswith(b"%PDF-")
    folded = compact_text(text)
    assert "KrajowySysteme-Faktur" in folded or "Krajowy System e-Faktur" in text
    assert compact_text(LONG) in folded
    assert "SYN-LINE-B" in folded
    assert folded.count("WSPOLNY-OPIS-SYN") >= 2
    if code == "FA (3)":
        assert "META-SYN-ATTACH" in folded
        assert BLOB in folded
    assert "NIE-POKAZUJ" not in text
    assert "<P_1>" not in text


def test_purchase_pdf_is_readable_invoice_with_qr(db: Session, tmp_path) -> None:
    row = _purchase(db, number=KSEF)
    xml = _fa("FA (3)")
    KSeFSourceArchiveService(db).archive(
        context_nip=NIP,
        ksef_number=KSEF,
        xml_bytes=xml,
        source="import",
        invoice_id=row.id,
    )
    result = render_purchase_source_pdf(
        db,
        _domain(row),
        actor=ACTOR,
        company_nip=NIP,
        environment="prod",
        cache_dir=tmp_path,
    )
    assert result.status == "ready", result.reason
    text = _pdf_text(result.pdf)
    folded = compact_text(text)
    assert "Krajowy System e-Faktur" in text
    assert "Sprzedawca Syntetyczny" in text
    assert "Nabywca Syntetyczny" in text
    assert compact_text(LONG) in folded
    assert "SYN-KOREKTA" in folded
    assert ADVANCE in folded
    assert "Przelew SYN-PLATNOSC" in folded or "SYN-PLATNOSC" in folded
    assert "Podmiot trzeci SYN" in text
    digest = sha256_digest_base64url(xml)
    expected_qr = f"https://qr.ksef.mf.gov.pl/invoice/{SELLER}/15-03-2026/{digest}"
    assert compact_text(expected_qr) in folded
    assert expected_qr in qr_payloads(result.pdf)
    assert "pozycja-domenowa" not in text
    assert "NIE-POKAZUJ-SNAP-SPRZEDAWCY" not in text
    assert result.filename == f"ksef-{KSEF}.pdf"
    cached = tmp_path / next(tmp_path.glob("*.pdf"))
    assert cached.stat().st_mode & 0o777 == 0o600
    assert tmp_path.stat().st_mode & 0o777 == 0o700


def test_cache_key_includes_context_and_second_read_is_cached(
    db: Session, tmp_path
) -> None:
    row = _purchase(db, number=KSEF)
    xml = _fa("FA (3)")
    KSeFSourceArchiveService(db).archive(
        context_nip=NIP,
        ksef_number=KSEF,
        xml_bytes=xml,
        source="import",
        invoice_id=row.id,
    )
    calls = {"n": 0}

    def renderer(xml_bytes: bytes, *, ksef_number: str, qr_url: str | None):
        calls["n"] += 1
        return render_official_pdf(xml_bytes, ksef_number=ksef_number, qr_url=qr_url)

    first = render_purchase_source_pdf(
        db,
        _domain(row),
        actor=ACTOR,
        company_nip=NIP,
        environment="prod",
        cache_dir=tmp_path,
        official_renderer=renderer,
    )
    second = render_purchase_source_pdf(
        db,
        _domain(row),
        actor=ACTOR,
        company_nip=NIP,
        environment="prod",
        cache_dir=tmp_path,
        official_renderer=renderer,
    )
    assert first.status == second.status == "ready"
    assert first.pdf == second.pdf
    assert calls["n"] == 1
    left = cache_key(
        xml_sha256="a" * 64, environment="prod", ksef_number=KSEF, context_nip=NIP
    )
    right = cache_key(
        xml_sha256="a" * 64,
        environment="prod",
        ksef_number=KSEF,
        context_nip="7010000000",
    )
    assert left != right


def test_renderer_error_is_not_a_successful_pdf(db: Session, tmp_path) -> None:
    row = _purchase(db, number=KSEF)
    KSeFSourceArchiveService(db).archive(
        context_nip=NIP,
        ksef_number=KSEF,
        xml_bytes=_fa("FA (3)"),
        source="import",
        invoice_id=row.id,
    )

    def broken(xml_bytes: bytes, *, ksef_number: str, qr_url: str | None):
        raise KSeFOfficialPdfError("renderer")

    result = render_purchase_source_pdf(
        db,
        _domain(row),
        actor=ACTOR,
        company_nip=NIP,
        environment="prod",
        cache_dir=tmp_path,
        official_renderer=broken,
    )
    assert result.status == "unavailable"
    assert result.reason == "renderer"
    assert result.pdf == b""
    assert list(tmp_path.glob("*.pdf")) == []
    assert "SYN-LONG-TEXT" not in result.html
    assert "NIE-POKAZUJ" not in result.html


def test_missing_xml_is_not_a_reduced_pdf(db: Session) -> None:
    row = _purchase(db, number=KSEF)
    result = render_purchase_source_pdf(
        db, _domain(row), actor=ACTOR, company_nip=NIP, environment="prod"
    )
    assert result.status == "unavailable"
    assert result.reason == "missing_xml"
    assert result.pdf == b""
    assert "Brak zarchiwizowanego" in result.html


def test_nip_and_hash_mismatch_hide_source(db: Session) -> None:
    row = _purchase(db, number=KSEF)
    service = KSeFSourceArchiveService(db)
    service.archive(
        context_nip=NIP,
        ksef_number=KSEF,
        xml_bytes=_fa("FA (3)"),
        source="import",
        invoice_id=row.id,
    )
    foreign = render_purchase_source_pdf(
        db, _domain(row), actor=ACTOR, company_nip="7010000000", environment="prod"
    )
    assert foreign.status == "unavailable"
    assert "SYN-LONG-TEXT" not in foreign.html
    stored = db.execute(select(KSeFSourceDocumentORM)).scalar_one()
    stored.xml_sha256 = "b" * 64
    db.flush()
    mismatched = render_purchase_source_pdf(
        db, _domain(row), actor=ACTOR, company_nip=NIP, environment="prod"
    )
    assert mismatched.reason == "hash_mismatch"
    assert mismatched.pdf == b""


def test_doctype_is_not_expanded() -> None:
    xml = b"""<?xml version="1.0"?>
<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>
<Faktura>&xxe;</Faktura>"""
    with pytest.raises(Exception):
        parse_source_xml(xml)


def test_archive_keeps_original_bytes_and_link_savepoint(db: Session) -> None:
    service = KSeFSourceArchiveService(db)
    original = _fa("FA (3)")
    other = original.replace(b"FV-SYN-001", b"FV-SYN-009")
    assert (
        service.archive(
            context_nip=NIP, ksef_number=KSEF, xml_bytes=original, source="import"
        )
        == "stored"
    )
    assert (
        service.archive(
            context_nip=NIP, ksef_number=KSEF, xml_bytes=original, source="import"
        )
        == "exists"
    )
    assert (
        service.archive(
            context_nip=NIP, ksef_number=KSEF, xml_bytes=other, source="backfill"
        )
        == "conflict"
    )
    row = db.execute(select(KSeFSourceDocumentORM)).scalar_one()
    assert bytes(row.xml_content) == original

    first = _purchase(db, number=KSEF)
    second = _purchase(db, number=ADVANCE)
    assert (
        service.archive(
            context_nip=NIP,
            ksef_number=KSEF,
            xml_bytes=original,
            source="import",
            invoice_id=first.id,
        )
        == "linked"
    )
    assert (
        service.archive(
            context_nip=NIP,
            ksef_number=ADVANCE,
            xml_bytes=_fa("FA (3)"),
            source="backfill",
            invoice_id=second.id,
        )
        == "stored"
    )
    contested = db.execute(
        select(KSeFSourceDocumentORM).where(KSeFSourceDocumentORM.ksef_number == KSEF)
    ).scalar_one()
    contested.invoice_id = None
    db.flush()
    assert (
        service._keep_original(contested, contested.xml_sha256, second.id) == "exists"
    )
    db.execute(text("SELECT 1"))
    db.refresh(contested)
    db.refresh(first)
    db.refresh(second)
    assert contested.invoice_id is None
    assert first.totals_json["total_gross"] == "184.50"
    assert second.totals_json["total_gross"] == "184.50"


def test_ambiguous_ksef_number_is_not_linked(db: Session) -> None:
    service = KSeFSourceArchiveService(db)
    _purchase(db, number=KSEF)
    _purchase(db, number=KSEF)
    assert (
        service.archive(
            context_nip=NIP, ksef_number=KSEF, xml_bytes=_fa("FA (3)"), source="import"
        )
        == "stored"
    )
    row = db.execute(select(KSeFSourceDocumentORM)).scalar_one()
    assert row.invoice_id is None


def test_archive_rejects_oversized_without_partial_store(db: Session) -> None:
    huge = b"<Faktura>" + (b"A" * (MAX_XML_BYTES + 1))
    assert (
        KSeFSourceArchiveService(db).archive(
            context_nip=NIP, ksef_number=KSEF, xml_bytes=huge, source="import"
        )
        == "rejected"
    )
    assert list(db.execute(select(KSeFSourceDocumentORM)).scalars()) == []


def test_backfill_filters_context_before_limit_and_skips_failed_oldest(
    db: Session,
) -> None:
    foreign = _purchase(
        db,
        number="5250000000-20260315-ABCDEF-123456-04",
        buyer="7010000000",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    oldest = _purchase(
        db,
        number="5250000000-20260315-ABCDEF-123456-05",
        created_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    later = _purchase(
        db,
        number="5250000000-20260315-ABCDEF-123456-06",
        created_at=datetime(2026, 1, 3, tzinfo=UTC),
    )
    service = KSeFSourceArchiveService(db)
    coverage = service.coverage(NIP)
    assert coverage["missing"] == 2
    assert coverage["excluded_identity"] == 1

    calls: list[str] = []

    def download(number: str) -> bytes:
        calls.append(number)
        if number == oldest.ksef_reference_number:
            raise KSeFClientError("temporary")
        return _fa("FA (3)")

    first = service.backfill_missing(context_nip=NIP, download_xml=download, limit=1)
    assert calls == [oldest.ksef_reference_number]
    assert foreign.ksef_reference_number not in calls
    assert first["errors"] == 1
    second = service.backfill_missing(context_nip=NIP, download_xml=download, limit=1)
    assert second["stored"] == 1
    assert calls[-1] == later.ksef_reference_number
    db.refresh(later)
    assert later.totals_json["total_gross"] == "184.50"
    assert later.payment_status == "unpaid"
    report = service.coverage(NIP)
    assert report["unresolved_failures"] == 1
    assert report["ready"] == 1
    assert report["missing"] == 1
    assert report["archived_rows"] == 1
    assert report["ready"] != report["eligible"]


def test_backfill_stops_on_rate_limit(db: Session) -> None:
    _purchase(db, number=KSEF)

    def boom(_number: str) -> bytes:
        raise KSeFRateLimitDeferredError("429", retry_after_seconds=30)

    result = KSeFSourceArchiveService(db).backfill_missing(
        context_nip=NIP, download_xml=boom, limit=20
    )
    assert result["rate_limited"] is True
    assert result["retry_after_seconds"] == 30
    assert result["stored"] == 0
    assert result["unresolved_failures"] == 0


def _with_comment_and_pi(xml: bytes) -> bytes:
    start = xml.find(b"<Faktura")
    end = xml.find(b">", start)
    extra = b"<!-- komentarz SYN-COMMENT --><?ifg-syn PI-SYN?>"
    return xml[: end + 1] + extra + xml[end + 1 :]


def test_comment_and_processing_instruction_stay_in_archive_and_render(
    db: Session, tmp_path
) -> None:
    marked = _with_comment_and_pi(_fa("FA (3)"))
    assert b"SYN-COMMENT" in marked and b"PI-SYN" in marked
    assert schema_version(marked) == "FA(3)"
    values = [value for _path, value in iter_filled_values(parse_source_xml(marked))]
    assert "komentarz SYN-COMMENT" not in values
    assert "PI-SYN" not in values
    row = _purchase(db, number=KSEF)
    assert (
        KSeFSourceArchiveService(db).archive(
            context_nip=NIP,
            ksef_number=KSEF,
            xml_bytes=marked,
            source="import",
            invoice_id=row.id,
        )
        == "stored"
    )
    stored = db.execute(select(KSeFSourceDocumentORM)).scalar_one()
    assert bytes(stored.xml_content) == marked
    report = KSeFSourceArchiveService(db).coverage(NIP)
    assert report["ready"] == 1
    assert report["invalid"] == 0
    result = render_purchase_source_pdf(
        db,
        _domain(row),
        actor=ACTOR,
        company_nip=NIP,
        environment="prod",
        cache_dir=tmp_path,
    )
    assert result.status == "ready", result.reason
    digest = sha256_digest_base64url(marked)
    expected = f"https://qr.ksef.mf.gov.pl/invoice/{SELLER}/15-03-2026/{digest}"
    assert expected in qr_payloads(result.pdf)


def test_foreign_qr_image_with_matching_label_is_rejected() -> None:
    import base64
    import io

    import segno
    from weasyprint import HTML

    expected = "https://qr.ksef.mf.gov.pl/invoice/5250000000/15-03-2026/expected-only"
    foreign = io.BytesIO()
    segno.make("https://example.invalid/not-the-ksef-invoice").save(
        foreign, kind="png", scale=6
    )
    encoded = base64.b64encode(foreign.getvalue()).decode("ascii")
    pdf = HTML(
        string=(
            "<html><body>"
            f'<img src="data:image/png;base64,{encoded}" width="180"/>'
            f"<p>{expected}</p><p>{KSEF}</p>"
            "</body></html>"
        )
    ).write_pdf()
    assert pdf is not None
    assert expected in qr_payloads(pdf) or "example.invalid" in "".join(
        qr_payloads(pdf)
    )
    assert _verify_final_pdf(pdf, expected, KSEF, []) == "qr_missing"


def test_broken_xml_and_missing_qr_are_not_ready(db: Session) -> None:
    broken = _purchase(db, number=KSEF)
    KSeFSourceArchiveService(db).archive(
        context_nip=NIP,
        ksef_number=KSEF,
        xml_bytes=b"<Faktura",
        source="import",
        invoice_id=broken.id,
    )
    parsed = render_purchase_source_pdf(
        db, _domain(broken), actor=ACTOR, company_nip=NIP, environment="prod"
    )
    assert parsed.reason == "parse"
    assert parsed.pdf == b""

    empty = _purchase(db, number=CORRECTED)
    KSeFSourceArchiveService(db).archive(
        context_nip=NIP,
        ksef_number=CORRECTED,
        xml_bytes=b"<Faktura></Faktura>",
        source="import",
        invoice_id=empty.id,
    )
    no_qr = render_purchase_source_pdf(
        db, _domain(empty), actor=ACTOR, company_nip=NIP, environment="prod"
    )
    assert no_qr.reason == "qr_missing"
    assert no_qr.pdf == b""


def test_repeated_supplement_keeps_path_and_occurrence() -> None:
    gaps = supplemental_gaps("", parse_source_xml(_fa("FA (3)")))
    repeated = [item for item in gaps if item[1] == "WSPOLNY-OPIS-SYN"]
    assert len(repeated) == 2
    assert repeated[0][2] == 1
    assert repeated[1][2] == 2
    assert repeated[0][0] == repeated[1][0]
    assert "#1" in _gap_label(repeated[0][0], repeated[0][2])
    assert "#2" in _gap_label(repeated[1][0], repeated[1][2])
    supplement = _supplement_pdf(KSEF, repeated)
    assert supplement is not None
    text = "\n".join(
        page.extract_text() or "" for page in PdfReader(BytesIO(supplement)).pages
    )
    assert "WSPOLNY-OPIS-SYN" in text
    assert "#1" in text and "#2" in text
    assert "DodatkowyOpis" in text


def test_coverage_rejects_unlinked_invalid_and_ambiguous(db: Session) -> None:
    linked = _purchase(db, number=KSEF)
    unlinked = _purchase(db, number=CORRECTED)
    first = _purchase(db, number=ADVANCE)
    second = _purchase(
        db,
        number=ADVANCE,
        created_at=datetime(2026, 2, 2, tzinfo=UTC),
    )
    invalid = _purchase(db, number="5250000000-20260315-ABCDEF-123456-07")
    service = KSeFSourceArchiveService(db)
    assert (
        service.archive(
            context_nip=NIP,
            ksef_number=KSEF,
            xml_bytes=_fa("FA (3)"),
            source="import",
            invoice_id=linked.id,
        )
        == "stored"
    )
    assert (
        service.archive(
            context_nip=NIP,
            ksef_number=CORRECTED,
            xml_bytes=_fa("FA (3)"),
            source="import",
            invoice_id=uuid.uuid4(),
        )
        == "unlinked"
    )
    assert (
        service.archive(
            context_nip=NIP,
            ksef_number=ADVANCE,
            xml_bytes=_fa("FA (3)"),
            source="import",
        )
        == "stored"
    )
    assert (
        service.archive(
            context_nip=NIP,
            ksef_number=invalid.ksef_reference_number,
            xml_bytes=b"<Faktura",
            source="import",
            invoice_id=invalid.id,
        )
        == "stored"
    )
    report = service.coverage(NIP)
    assert report["ready"] == 1
    assert report["unlinked"] == 1
    assert report["ambiguous"] == 2
    assert report["invalid"] == 1
    assert report["orphan"] == 2
    assert report["archived_rows"] == 4
    assert report["eligible"] == 5
    assert first.id != second.id
    assert unlinked.id != linked.id


def test_render_reconciliation_does_not_treat_partial_limit_as_ready(
    db: Session, monkeypatch
) -> None:
    first = _purchase(db, number=KSEF)
    second = _purchase(db, number=CORRECTED)
    service = KSeFSourceArchiveService(db)
    for row in (first, second):
        service.archive(
            context_nip=NIP,
            ksef_number=row.ksef_reference_number,
            xml_bytes=_fa("FA (3)"),
            source="import",
            invoice_id=row.id,
        )
    monkeypatch.setattr(
        "app.services.ksef_source_pdf.render_purchase_source_pdf",
        lambda *args, **kwargs: PurchaseVisualization(
            status="ready", pdf=b"%PDF-1.4", filename="ksef.pdf"
        ),
    )
    report = reconcile_archived_pdfs(
        db,
        actor=ACTOR,
        company_nip=NIP,
        environment="prod",
        limit=1,
        cache_dir=None,
    )
    assert report["ready"] == 2
    assert report["render_checked"] == 1
    assert report["render_pending"] == 1
    assert report["render_failed"] == 0


def test_sale_classic_template_remains_available() -> None:
    now = datetime.now(UTC)
    invoice = Invoice(
        id=uuid.uuid4(),
        status=InvoiceStatus.ACCEPTED,
        issue_date=date(2026, 3, 15),
        sale_date=date(2026, 3, 15),
        currency="PLN",
        seller_snapshot={"nip": SELLER, "name": "Sprzedawca"},
        buyer_snapshot={"nip": NIP, "name": "Nabywca"},
        items=[
            InvoiceItem(
                name="Pozycja sprzedazy",
                quantity=Decimal("1"),
                unit="szt.",
                unit_price_net=Decimal("10"),
                vat_rate=Decimal("23"),
                net_total=Decimal("10"),
                vat_total=Decimal("2.30"),
                gross_total=Decimal("12.30"),
            )
        ],
        total_net=Decimal("10"),
        total_vat=Decimal("2.30"),
        total_gross=Decimal("12.30"),
        created_at=now,
        updated_at=now,
        direction="sale",
    )
    html = render_invoice_html(InvoiceResponse.from_domain(invoice))
    assert "Pozycja sprzedazy" in html


def test_pdf_endpoint_checks_actor_not_only_company_nip(
    db: Session, monkeypatch
) -> None:
    row = _purchase(db, number=KSEF)
    xml = _fa("FA (3)")
    KSeFSourceArchiveService(db).archive(
        context_nip=NIP,
        ksef_number=KSEF,
        xml_bytes=xml,
        source="import",
        invoice_id=row.id,
    )
    domain = _domain(row)
    monkeypatch.setattr(settings, "seller_nip", NIP)
    monkeypatch.setattr(settings, "ksef_environment", "prod")
    monkeypatch.setattr(settings, "ksef_source_visualization", "source")

    class _Invoices:
        def get_invoice(self, _invoice_id):
            return domain

        def compute_remaining_amounts(self, _invoices):
            return {}

    class _Settings:
        def get_settings(self):
            return {"seller_bank_account": "00000000000000000000000000"}

    def _session():
        yield db

    app.dependency_overrides[get_db_session] = _session
    app.dependency_overrides[get_invoice_service] = lambda: _Invoices()
    app.dependency_overrides[get_settings_service] = lambda: _Settings()
    try:
        anonymous = TestClient(app)
        denied = anonymous.get(f"/api/v1/invoices/{row.id}/pdf")
        assert denied.status_code == 401

        app.dependency_overrides[get_current_user] = lambda: ACTOR
        client = TestClient(app)
        ok = client.get(f"/api/v1/invoices/{row.id}/pdf")
        assert ok.status_code == 200, ok.text[:200]
        assert ok.content.startswith(b"%PDF")
        assert ok.headers["x-ifg-ksef-visualization"] == "official"
        assert "SYN-LONG-TEXT" in compact_text(_pdf_text(ok.content))

        monkeypatch.setattr(settings, "seller_nip", "7010000000")
        hidden = client.get(f"/api/v1/invoices/{row.id}/pdf")
        assert hidden.status_code == 403
        assert not hidden.content.startswith(b"%PDF")
        assert b"SYN-LONG-TEXT" not in hidden.content
        assert b"NIE-POKAZUJ" not in hidden.content

        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            user_id=str(uuid.uuid4()), username="empty", role=""
        )
        monkeypatch.setattr(settings, "seller_nip", NIP)
        forbidden = client.get(f"/api/v1/invoices/{row.id}/pdf")
        assert forbidden.status_code == 403
        assert b"SYN-LONG-TEXT" not in forbidden.content
    finally:
        app.dependency_overrides.clear()


def test_source_mode_missing_xml_is_409_and_legacy_stays_classic(
    db: Session, monkeypatch
) -> None:
    row = _purchase(db, number=KSEF)
    domain = _domain(row)
    monkeypatch.setattr(settings, "seller_nip", NIP)
    monkeypatch.setattr(settings, "ksef_environment", "prod")
    monkeypatch.setattr(settings, "ksef_source_visualization", "source")

    class _Invoices:
        def get_invoice(self, _invoice_id):
            return domain

        def compute_remaining_amounts(self, _invoices):
            return {}

    class _Settings:
        def get_settings(self):
            return {}

    def _session():
        yield db

    def classic_must_not_run(*_args, **_kwargs):
        raise AssertionError("source mode served the reduced purchase PDF")

    app.dependency_overrides[get_db_session] = _session
    app.dependency_overrides[get_invoice_service] = lambda: _Invoices()
    app.dependency_overrides[get_settings_service] = lambda: _Settings()
    app.dependency_overrides[get_current_user] = lambda: ACTOR
    monkeypatch.setattr(
        "app.api.routers.invoices.render_invoice_pdf", classic_must_not_run
    )
    try:
        client = TestClient(app)
        missing = client.get(f"/api/v1/invoices/{row.id}/pdf")
        assert missing.status_code == 409
        assert missing.json()["reason"] == "missing_xml"
        assert not missing.content.startswith(b"%PDF")

        monkeypatch.setattr(settings, "ksef_source_visualization", "legacy")
        monkeypatch.setattr(
            "app.api.routers.invoices.render_invoice_pdf",
            lambda *args, **kwargs: b"%PDF-legacy",
        )
        classic = client.get(f"/api/v1/invoices/{row.id}/pdf")
        assert classic.status_code == 200
        assert classic.content == b"%PDF-legacy"
        assert classic.headers["x-ifg-ksef-visualization"] == "legacy"
    finally:
        app.dependency_overrides.clear()
