"""Archiwum i wizualizacja pełnego XML zakupów KSeF. Bez danych prawdziwych faktur."""

from __future__ import annotations

import importlib.util
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.domain.enums import InvoiceStatus
from app.domain.models.invoice import Invoice, InvoiceItem
from app.integrations.ksef.client import KSeFRateLimitDeferredError
from app.persistence.base import Base
from app.persistence.models.invoice import InvoiceORM
from app.persistence.models.ksef_source_document import KSeFSourceDocumentORM
from app.schemas.invoice import InvoiceResponse
from app.services.ksef_qr import sha256_digest_base64url
from app.services.ksef_source_archive import KSeFSourceArchiveService
from app.services.ksef_source_pdf import (
    DISCLAIMER,
    missing_filled_values,
    render_purchase_source_html,
    render_purchase_source_pdf,
    render_source_html,
)
from app.services.ksef_source_xml import MAX_XML_BYTES, parse_source_xml, schema_version
from app.services.pdf_service import render_invoice_html

NIP = "1130000000"
SELLER = "5250000000"
KSEF = "5250000000-20260315-SYNTHETIC-01"


def _fa(code: str, token: str) -> bytes:
    variant = {"FA (1)": "1", "FA (2)": "2", "FA (3)": "3"}[code]
    ns = {
        "1": "http://crd.gov.pl/wzor/2023/06/29/12648/",
        "2": "http://crd.gov.pl/wzor/2025/06/25/13775/",
        "3": "http://crd.gov.pl/wzor/2025/06/25/13775/",
    }[variant]
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Faktura xmlns="{ns}">
  <Naglowek>
    <KodFormularza kodSystemowy="{code}" wersjaSchemy="1-0E">FA</KodFormularza>
    <WariantFormularza>{variant}</WariantFormularza>
  </Naglowek>
  <Podmiot1>
    <DaneIdentyfikacyjne>
      <NIP>{SELLER}</NIP>
      <Nazwa>Sprzedawca Syntetyczny {token}</Nazwa>
    </DaneIdentyfikacyjne>
    <Adres>
      <KodKraju>PL</KodKraju>
      <AdresL1>ul. Testowa 1</AdresL1>
    </Adres>
  </Podmiot1>
  <Podmiot2>
    <DaneIdentyfikacyjne>
      <NIP>{NIP}</NIP>
      <Nazwa>Nabywca Syntetyczny</Nazwa>
    </DaneIdentyfikacyjne>
  </Podmiot2>
  <Podmiot3>
    <DaneIdentyfikacyjne>
      <NIP>7010000000</NIP>
      <Nazwa>Podmiot trzeci {token}</Nazwa>
    </DaneIdentyfikacyjne>
    <Rola>4</Rola>
  </Podmiot3>
  <Fa>
    <KodWaluty>EUR</KodWaluty>
    <P_1>2026-03-15</P_1>
    <P_2>FV-SYN-{token}</P_2>
    <P_6>2026-03-10</P_6>
    <KursWaluty>4.3210</KursWaluty>
    <Adnotacje>
      <P_16>1</P_16>
      <P_18A>1</P_18A>
    </Adnotacje>
    <RodzajFaktury>KOR</RodzajFaktury>
    <PrzyczynaKorekty>Przyczyna {token}</PrzyczynaKorekty>
    <NrKSeFFaKorygowanej>5250000000-20260101-KOREKTA-{token}</NrKSeFFaKorygowanej>
    <FakturaZaliczkowa>
      <NrKSeFFaZaliczkowej>5250000000-20260202-ZALICZKA-{token}</NrKSeFFaZaliczkowej>
    </FakturaZaliczkowa>
    <DodatkowyOpis>
      <Klucz>Uwaga</Klucz>
      <Wartosc>POZA-SZABLONEM-{token}</Wartosc>
    </DodatkowyOpis>
    <FaWiersz>
      <NrWierszaFa>1</NrWierszaFa>
      <P_7>Usługa {token}</P_7>
      <P_8A>godz.</P_8A>
      <P_8B>2.5</P_8B>
      <P_9A>100.00</P_9A>
      <P_11>250.00</P_11>
      <P_12>23</P_12>
    </FaWiersz>
    <Platnosc>
      <TerminPlatnosci><Termin>2026-04-15</Termin></TerminPlatnosci>
      <FormaPlatnosci>6</FormaPlatnosci>
      <RachunekBankowy>
        <NrRB>PL00000000000000000000000000</NrRB>
        <NazwaBanku>Bank Syntetyczny</NazwaBanku>
      </RachunekBankowy>
      <OpisPlatnosci>Przelew {token}</OpisPlatnosci>
    </Platnosc>
  </Fa>
  <Stopka>
    <Informacje><StopkaFaktury>Stopka {token}</StopkaFaktury></Informacje>
  </Stopka>
  <Zalacznik>
    <BlokDanych>
      <ZNaglowek>Zalacznik {token}</ZNaglowek>
      <MetaDane>META-{token}</MetaDane>
    </BlokDanych>
  </Zalacznik>
</Faktura>
"""
    return xml.encode("utf-8")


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
    db: Session, *, number: str, gross: str = "123.45", buyer: str = NIP
) -> InvoiceORM:
    row = InvoiceORM(
        id=uuid.uuid4(),
        number_local=f"LOC-{number[-6:]}",
        status="accepted",
        payment_status="unpaid",
        seller_snapshot_json={"nip": SELLER, "name": "NIE-POKAZUJ-SNAP-SPRZEDAWCY"},
        buyer_snapshot_json={"nip": buyer, "name": "NIE-POKAZUJ-SNAP-NABYWCY"},
        totals_json={"total_net": "100.00", "total_vat": "23.00", "total_gross": gross},
        issue_date=date(2026, 3, 15),
        sale_date=date(2026, 3, 15),
        due_date=date(2026, 4, 15),
        currency="EUR",
        direction="purchase",
        ksef_reference_number=number,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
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
        total_net=Decimal("100.00"),
        total_vat=Decimal("23.00"),
        total_gross=Decimal("123.45"),
        created_at=now,
        updated_at=now,
        number_local=row.number_local,
        ksef_reference_number=row.ksef_reference_number,
        direction="purchase",
    )


def test_revision_follows_current_head() -> None:
    from pathlib import Path

    path = (
        Path(__file__).resolve().parents[2]
        / "alembic"
        / "versions"
        / "q7r8s9t0u1v2_ksef_source_documents.py"
    )
    spec = importlib.util.spec_from_file_location(
        "ksef_source_documents_migration", path
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.down_revision == "p6q7r8s9t0u1"
    assert callable(migration.upgrade)
    assert callable(migration.downgrade)


@pytest.mark.parametrize("code", ["FA (1)", "FA (2)", "FA (3)"])
def test_source_html_contains_every_filled_xml_value(code: str) -> None:
    token = code.replace(" ", "").replace("(", "").replace(")", "")
    xml = _fa(code, token)
    assert (
        schema_version(xml)
        == {"FA (1)": "FA(1)", "FA (2)": "FA(2)", "FA (3)": "FA(3)"}[code]
    )
    html, status = render_source_html(
        xml,
        ksef_number=KSEF,
        context_nip=NIP,
        schema=schema_version(xml),
        xml_sha256="a" * 64,
        fetched_at=datetime(2026, 12, 2, 12, 0, tzinfo=UTC),
        environment="prod",
    )
    assert status == "ready"
    assert DISCLAIMER in html
    missing = missing_filled_values(html, xml)
    assert missing == [], missing[:8]
    assert f"POZA-SZABLONEM-{token}" in html
    assert f"Podmiot trzeci {token}" in html
    assert f"Przelew {token}" in html
    assert f"META-{token}" in html
    assert "vat-summary" not in html
    digest = sha256_digest_base64url(xml)
    assert f"https://qr.ksef.mf.gov.pl/invoice/{SELLER}/15-03-2026/{digest}" in html


def test_binary_attachment_is_summarized_not_dumped() -> None:
    blob = "QUJD" * 80
    xml = f"""<Faktura><Zalacznik><Dane>{blob}</Dane><Opis>OPIS-WIDOCZNY</Opis></Zalacznik></Faktura>""".encode()
    html, status = render_source_html(
        xml,
        ksef_number=KSEF,
        context_nip=NIP,
        schema="FA(3)",
        xml_sha256="b" * 64,
        fetched_at=datetime(2026, 12, 2, tzinfo=UTC),
        environment="test",
    )
    assert status == "ready"
    assert blob not in html
    assert "zachowano w XML" in html
    assert "OPIS-WIDOCZNY" in html


def test_doctype_is_not_expanded() -> None:
    xml = b"""<?xml version="1.0"?>
<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>
<Faktura>&xxe;</Faktura>"""
    with pytest.raises(Exception):
        parse_source_xml(xml)
    html, status = render_source_html(
        xml,
        ksef_number=KSEF,
        context_nip=NIP,
        schema="unparsed",
        xml_sha256="c" * 64,
        fetched_at=datetime(2026, 12, 2, tzinfo=UTC),
        environment="test",
    )
    assert status == "unavailable"
    assert "root:" not in html
    assert "/etc/passwd" not in html
    assert "Wizualizacja niedostępna" in html


def test_archive_is_idempotent_and_does_not_replace_bytes(db: Session) -> None:
    service = KSeFSourceArchiveService(db)
    original = _fa("FA (3)", "KEEP")
    other = _fa("FA (3)", "OTHER")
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
    rows = list(db.execute(select(KSeFSourceDocumentORM)).scalars())
    assert len(rows) == 1
    assert bytes(rows[0].xml_content) == original
    assert rows[0].schema_version == "FA(3)"
    assert len(rows[0].xml_sha256) == 64


def test_archive_rejects_oversized_without_partial_store(db: Session) -> None:
    service = KSeFSourceArchiveService(db)
    huge = b"<Faktura>" + (b"A" * (MAX_XML_BYTES + 1))
    assert (
        service.archive(
            context_nip=NIP, ksef_number=KSEF, xml_bytes=huge, source="import"
        )
        == "rejected"
    )
    assert list(db.execute(select(KSeFSourceDocumentORM)).scalars()) == []


def test_backfill_does_not_touch_invoice_totals(db: Session) -> None:
    kept = _purchase(db, number="5250000000-20260315-KEEP-01", gross="10.00")
    missing = _purchase(db, number="5250000000-20260315-MISS-01", gross="77.00")
    service = KSeFSourceArchiveService(db)
    service.archive(
        context_nip=NIP,
        ksef_number=kept.ksef_reference_number,
        xml_bytes=_fa("FA (3)", "KEEP"),
        source="import",
        invoice_id=kept.id,
    )
    calls: list[str] = []

    def download(number: str) -> bytes:
        calls.append(number)
        return _fa("FA (2)", "MISS")

    result = service.backfill_missing(context_nip=NIP, download_xml=download, limit=20)
    db.refresh(kept)
    db.refresh(missing)
    assert calls == [missing.ksef_reference_number]
    assert result["stored"] == 1
    assert kept.totals_json["total_gross"] == "10.00"
    assert missing.totals_json["total_gross"] == "77.00"
    assert missing.payment_status == "unpaid"
    assert missing.due_date == date(2026, 4, 15)


def test_backfill_stops_on_rate_limit_and_skips_foreign_nip(db: Session) -> None:
    _purchase(db, number="5250000000-20260315-RATE-01")
    foreign = _purchase(db, number="5250000000-20260315-NIP-01", buyer="7010000000")
    service = KSeFSourceArchiveService(db)

    def boom(_number: str) -> bytes:
        raise KSeFRateLimitDeferredError("429", retry_after_seconds=30)

    limited = service.backfill_missing(context_nip=NIP, download_xml=boom, limit=20)
    assert limited["rate_limited"] is True
    assert limited["retry_after_seconds"] == 30
    assert limited["stored"] == 0

    calls: list[str] = []
    isolated = service.backfill_missing(
        context_nip=NIP,
        download_xml=lambda number: calls.append(number) or _fa("FA (3)", "NIP"),
        limit=20,
    )
    assert foreign.ksef_reference_number not in calls
    assert isolated["skipped_nip"] >= 1


def test_missing_xml_and_nip_isolation_do_not_fall_back_to_snapshot(
    db: Session,
) -> None:
    row = _purchase(db, number=KSEF)
    domain = _domain(row)
    html, status = render_purchase_source_html(
        db, domain, company_nip=NIP, environment="prod"
    )
    assert status == "unavailable"
    assert "Wizualizacja niedostępna" in html
    assert "NIE-POKAZUJ-SNAP-SPRZEDAWCY" not in html
    assert "pozycja-domenowa" not in html

    service = KSeFSourceArchiveService(db)
    service.archive(
        context_nip=NIP,
        ksef_number=KSEF,
        xml_bytes=_fa("FA (3)", "ISO"),
        source="import",
        invoice_id=row.id,
    )
    foreign_html, foreign_status = render_purchase_source_html(
        db, domain, company_nip="7010000000", environment="prod"
    )
    assert foreign_status == "unavailable"
    assert "POZA-SZABLONEM-ISO" not in foreign_html
    own_html, own_status = render_purchase_source_html(
        db, domain, company_nip=NIP, environment="prod"
    )
    assert own_status == "ready"
    assert "POZA-SZABLONEM-ISO" in own_html
    assert "NIE-POKAZUJ-SNAP-SPRZEDAWCY" not in own_html


def test_pdf_cache_and_inline_filename(db: Session, tmp_path) -> None:
    row = _purchase(db, number=KSEF)
    service = KSeFSourceArchiveService(db)
    service.archive(
        context_nip=NIP,
        ksef_number=KSEF,
        xml_bytes=_fa("FA (3)", "CACHE"),
        source="import",
        invoice_id=row.id,
    )
    seen: list[int] = []

    def writer(html: str) -> bytes:
        seen.append(len(html))
        assert "POZA-SZABLONEM-CACHE" in html
        return b"%PDF-1.4\ncached\n%%EOF"

    domain = _domain(row)
    first, filename, status = render_purchase_source_pdf(
        db,
        domain,
        company_nip=NIP,
        environment="prod",
        cache_dir=tmp_path,
        pdf_writer=writer,
    )
    second, filename2, status2 = render_purchase_source_pdf(
        db,
        domain,
        company_nip=NIP,
        environment="prod",
        cache_dir=tmp_path,
        pdf_writer=writer,
    )
    assert status == status2 == "ready"
    assert first == second == b"%PDF-1.4\ncached\n%%EOF"
    assert filename == filename2
    assert filename.startswith("ksef-")
    assert "/" not in filename and ".." not in filename
    assert len(seen) == 1
    other_env, _, _ = render_purchase_source_pdf(
        db,
        domain,
        company_nip=NIP,
        environment="test",
        cache_dir=tmp_path,
        pdf_writer=writer,
    )
    assert other_env.startswith(b"%PDF")
    assert len(seen) == 2
    mode = (tmp_path / next(tmp_path.glob("*.pdf"))).stat().st_mode & 0o777
    assert mode == 0o600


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


def test_renderer_error_does_not_emit_domain_invoice(db: Session, tmp_path) -> None:
    row = _purchase(db, number=KSEF)
    KSeFSourceArchiveService(db).archive(
        context_nip=NIP,
        ksef_number=KSEF,
        xml_bytes=_fa("FA (3)", "ERR"),
        source="import",
        invoice_id=row.id,
    )

    def broken(_html: str) -> bytes:
        raise RuntimeError("pdfmake down")

    pdf, _filename, status = render_purchase_source_pdf(
        db,
        _domain(row),
        company_nip=NIP,
        environment="prod",
        cache_dir=tmp_path,
        pdf_writer=broken,
    )
    assert status == "unavailable"
    assert pdf.startswith(b"%PDF")
    assert b"POZA-SZABLONEM-ERR" not in pdf
    assert b"NIE-POKAZUJ" not in pdf
    assert b"pozycja-domenowa" not in pdf
    assert list(tmp_path.glob("*.pdf")) == []
