"""Testy prezentacji danych płatności w e-mailu faktur zakupowych."""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

if not hasattr(SQLiteTypeCompiler, "visit_JSONB"):
    SQLiteTypeCompiler.visit_JSONB = lambda self, type_, **kw: "JSON"  # type: ignore[attr-defined]
if not hasattr(SQLiteTypeCompiler, "visit_UUID"):
    SQLiteTypeCompiler.visit_UUID = lambda self, type_, **kw: "CHAR(36)"  # type: ignore[attr-defined]

from app.persistence.base import Base
from app.persistence.models import (  # noqa: F401
    AuditLog,
    BackgroundJob,
    BankTransactionORM,
    ContractorORM,
    ContractorOverrideORM,
    IdempotencyKeyORM,
    InvoiceItemORM,
    InvoiceORM,
    KSeFSessionORM,
    KSeFSourceDocumentORM,
    PaymentAllocationORM,
    PurchaseSyncNotificationORM,
    TransmissionORM,
    UserORM,
)
from app.services.ksef_purchase_sync_audit import PurchaseSyncAudit
from app.services.purchase_email_payment_fields import (
    build_payment_fields,
    format_copy_amount,
    parse_payment_xml,
    strip_account_spaces,
)
from app.services.purchase_email_payment_render import (
    render_invoice_html,
    render_invoice_plain,
    render_invoices_html,
    render_invoices_plain,
)
from app.services.purchase_sync_email_notifier import PurchaseSyncEmailNotifier


NS = "http://crd.gov.pl/wzor/2025/06/25/13775/"
FAKE_ACCOUNT = "00000000000000000000000001"
FAKE_ACCOUNT_SPACED = "00 0000 0000 0000 0000 0000 0001"
FAKE_IBAN = "PL00000000000000000000000001"
FAKE_KSEF = "0000000000-20261227-ABCDEF123456-AB"
FAKE_KSEF_CORR = "0000000000-20260101-CORRECTED999-ZZ"


def _settings_mock(**kwargs):
    defaults = {
        "purchase_sync_notify_enabled": True,
        "purchase_sync_notify_recipients": "ops@ifg.test",
        "purchase_sync_notify_email": None,
        "purchase_sync_notify_max_attempts": 5,
        "smtp_host": "smtp.test",
        "smtp_port": 587,
        "smtp_from": "ifg@test",
        "smtp_user": None,
        "smtp_password": None,
        "smtp_use_tls": True,
        "purchase_notification_mode": "TRIGGERED",
    }
    defaults.update(kwargs)
    mock = MagicMock()
    for key, value in defaults.items():
        setattr(mock, key, value)
    return mock


@pytest.fixture()
def db_session() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def _fa3_xml(
    *,
    seller: str = "Dostawca Testowy",
    number: str = "FV/TEST/1",
    sale_date: str = "2026-12-27",
    gross: str = "1245.67",
    currency: str = "PLN",
    items: list[str] | None = None,
    payment_xml: str = "",
    ksef_corrected: str | None = None,
) -> bytes:
    item_names = items or ["Energia elektryczna"]
    rows = []
    for idx, name in enumerate(item_names, start=1):
        rows.append(
            f"<FaWiersz><NrWierszaFa>{idx}</NrWierszaFa><P_7>{name}</P_7>"
            f"<P_8A>szt.</P_8A><P_8B>1</P_8B><P_9A>1.00</P_9A><P_11>1.00</P_11>"
            f"<P_12>23</P_12></FaWiersz>"
        )
    correction = ""
    if ksef_corrected:
        correction = (
            "<RodzajFaktury>KOR</RodzajFaktury><DaneFaKorygowanej>"
            f"<NrKSeFFaKorygowanej>{ksef_corrected}</NrKSeFFaKorygowanej>"
            "</DaneFaKorygowanej>"
        )
    else:
        correction = "<RodzajFaktury>VAT</RodzajFaktury>"
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Faktura xmlns="{NS}">
  <Podmiot1><DaneIdentyfikacyjne><NIP>1111111111</NIP><Nazwa>{seller}</Nazwa></DaneIdentyfikacyjne>
    <Adres><KodKraju>PL</KodKraju><AdresL1>Testowa 1</AdresL1><AdresL2>00-001 Testowo</AdresL2></Adres>
  </Podmiot1>
  <Podmiot2><DaneIdentyfikacyjne><NIP>9670402857</NIP><Nazwa>Nabywca Test</Nazwa></DaneIdentyfikacyjne>
    <Adres><KodKraju>PL</KodKraju><AdresL1>Kupiecka 2</AdresL1><AdresL2>00-002 Testowo</AdresL2></Adres>
  </Podmiot2>
  <Fa>
    <KodWaluty>{currency}</KodWaluty>
    <P_1>2026-12-27</P_1>
    <P_2>{number}</P_2>
    <P_6>{sale_date}</P_6>
    <P_15>{gross}</P_15>
    {correction}
    {''.join(rows)}
    {payment_xml}
  </Fa>
</Faktura>
"""
    return xml.encode("utf-8")


def _insert_invoice(
    session: Session,
    *,
    number: str = "FV/TEST/1",
    gross: str = "1245.67",
    seller_name: str = "Dostawca Testowy",
    sale_date: date = date(2026, 12, 27),
    item_names: list[str] | None = None,
    currency: str = "PLN",
    payment_status: str = "unpaid",
    due_date: date | None = None,
    ksef_number: str | None = FAKE_KSEF,
    xml_bytes: bytes | None = None,
    correction_ksef: str | None = None,
) -> uuid.UUID:
    inv_id = uuid.uuid4()
    session.add(
        InvoiceORM(
            id=inv_id,
            status="accepted",
            payment_status=payment_status,
            seller_snapshot_json={"name": seller_name, "nip": "1111111111"},
            buyer_snapshot_json={"name": "Nabywca", "nip": "9670402857"},
            totals_json={"total_gross": gross, "total_net": "1.00", "total_vat": "0.23"},
            issue_date=sale_date,
            sale_date=sale_date,
            due_date=due_date,
            payment_method="transfer",
            currency=currency,
            direction="purchase",
            number_local=number,
            ksef_reference_number=ksef_number,
            correction_of_ksef_number=correction_ksef,
        )
    )
    for idx, name in enumerate(item_names or ["Energia elektryczna"]):
        session.add(
            InvoiceItemORM(
                id=uuid.uuid4(),
                invoice_id=inv_id,
                name=name,
                quantity=Decimal("1"),
                unit="szt.",
                unit_price_net=Decimal("1.00"),
                vat_rate=Decimal("23"),
                net_amount=Decimal("1.00"),
                vat_amount=Decimal("0.23"),
                gross_amount=Decimal(gross),
                sort_order=idx,
            )
        )
    if xml_bytes is not None:
        session.add(
            KSeFSourceDocumentORM(
                id=uuid.uuid4(),
                invoice_id=inv_id,
                context_nip="9670402857",
                ksef_number=ksef_number or "MISSING-KSEF",
                xml_content=xml_bytes,
                xml_sha256="a" * 64,
                schema_version="FA(3)",
                fetched_at=datetime.now(UTC),
                source="import",
            )
        )
    session.flush()
    return inv_id


def _payment_block(
    *,
    terms: list[str] | None = None,
    accounts: list[tuple[str, str]] | None = None,
    opis: str | None = None,
) -> str:
    parts = ["<Platnosc>"]
    if terms:
        for term in terms:
            if term[:4].isdigit():
                parts.append(f"<TerminPlatnosci><Termin>{term}</Termin></TerminPlatnosci>")
            else:
                parts.append(f"<TerminPlatnosci><TerminOpis>{term}</TerminOpis></TerminPlatnosci>")
    if opis:
        parts.append(f"<TerminPlatnosci><TerminOpis>{opis}</TerminOpis></TerminPlatnosci>")
    for number, purpose in accounts or []:
        purpose_xml = f"<OpisRachunku>{purpose}</OpisRachunku>" if purpose else ""
        parts.append(
            f"<RachunekBankowy><NrRB>{number}</NrRB>{purpose_xml}</RachunekBankowy>"
        )
    parts.append("</Platnosc>")
    return "".join(parts)


def test_copy_amount_formatting() -> None:
    assert format_copy_amount("1245.67") == "1245,67"
    assert format_copy_amount("10000.00") == "10000,00"
    assert format_copy_amount("-125.50") == "-125,50"
    assert format_copy_amount("0.00") == "0,00"
    assert " " not in format_copy_amount("10000.00")
    assert "zł" not in format_copy_amount("10.00")
    assert "PLN" not in format_copy_amount("10.00")


def test_strip_account_spaces_keeps_leading_zeros_and_country() -> None:
    assert strip_account_spaces(FAKE_ACCOUNT_SPACED) == FAKE_ACCOUNT
    assert strip_account_spaces("PL 00 0000 0000 0000 0000 0000 0001") == FAKE_IBAN


def test_xml_extracts_multiple_terms_and_accounts() -> None:
    xml = _fa3_xml(
        payment_xml=_payment_block(
            terms=["2027-01-10", "2027-01-20"],
            accounts=[
                (FAKE_ACCOUNT_SPACED, "rachunek podstawowy"),
                (FAKE_IBAN, "rachunek VAT"),
            ],
        )
    )
    terms, accounts, status = parse_payment_xml(xml)
    assert status == "ok"
    assert terms == ["10.01.2027", "20.01.2027"]
    assert [a.number for a in accounts] == [FAKE_ACCOUNT, FAKE_IBAN]
    assert accounts[0].purpose == "rachunek podstawowy"
    assert accounts[1].purpose == "rachunek VAT"


def test_xml_keeps_due_description() -> None:
    xml = _fa3_xml(payment_xml=_payment_block(terms=["14 dni od daty wystawienia"]))
    terms, _accounts, status = parse_payment_xml(xml)
    assert status == "ok"
    assert terms == ["14 dni od daty wystawienia"]


def test_invalid_xml_does_not_raise() -> None:
    terms, accounts, status = parse_payment_xml(b"<not-xml")
    assert status == "invalid"
    assert terms == []
    assert accounts == []


def test_fields_use_invoice_gross_not_payment_status(db_session: Session) -> None:
    inv_id = _insert_invoice(
        db_session,
        gross="1245.67",
        payment_status="paid",
        xml_bytes=_fa3_xml(
            gross="9999.99",
            payment_xml=_payment_block(terms=["2027-01-10"], accounts=[(FAKE_ACCOUNT, "")]),
        ),
    )
    invoice = db_session.get(InvoiceORM, inv_id)
    fields = build_payment_fields(db_session, invoice)
    assert fields.gross_copy == "1245,67"
    assert fields.ksef_number == FAKE_KSEF
    plain = render_invoice_plain(fields)
    assert "1245,67" in plain
    assert "ZAPŁACONO" not in plain
    assert "9999,99" not in plain


def test_missing_account_and_ksef_and_due(db_session: Session) -> None:
    inv_id = _insert_invoice(db_session, ksef_number=None, xml_bytes=None, due_date=None)
    fields = build_payment_fields(db_session, db_session.get(InvoiceORM, inv_id))
    plain = render_invoice_plain(fields)
    html = render_invoice_html(fields)
    assert "Termin płatności – brak danych" in plain
    assert "Nr konta do przelewu\nBrak danych" in plain
    assert "Nr faktury KSeF do przelewu\nBrak danych" in plain
    assert "(skopiuj paluszkiem)" in plain  # amount still copyable
    assert plain.count("(skopiuj paluszkiem)") == 1
    assert "skopiuj paluszkiem" not in html.split("Nr konta do przelewu", 1)[1][:80]


def test_fallback_due_date_from_invoice_when_xml_missing(db_session: Session) -> None:
    inv_id = _insert_invoice(db_session, due_date=date(2027, 1, 10), xml_bytes=None)
    fields = build_payment_fields(db_session, db_session.get(InvoiceORM, inv_id))
    assert fields.due_terms == ("10.01.2027",)


def test_ksef_is_not_corrected_invoice_number(db_session: Session) -> None:
    xml = _fa3_xml(ksef_corrected=FAKE_KSEF_CORR)
    inv_id = _insert_invoice(
        db_session,
        ksef_number=FAKE_KSEF,
        correction_ksef=FAKE_KSEF_CORR,
        xml_bytes=xml,
    )
    fields = build_payment_fields(db_session, db_session.get(InvoiceORM, inv_id))
    assert fields.ksef_number == FAKE_KSEF
    assert FAKE_KSEF_CORR not in render_invoice_plain(fields)


def test_foreign_currency_outside_copy_value(db_session: Session) -> None:
    inv_id = _insert_invoice(db_session, gross="189.99", currency="EUR", xml_bytes=_fa3_xml(currency="EUR"))
    fields = build_payment_fields(db_session, db_session.get(InvoiceORM, inv_id))
    plain = render_invoice_plain(fields)
    html = render_invoice_html(fields)
    assert "\n189,99\nEUR\n" in plain
    assert ">189,99<" in html
    assert "EUR" in html


def test_html_escaping_and_copy_integrity(db_session: Session) -> None:
    seller = 'Firma <script>alert(1)</script> & Syn'
    inv_id = _insert_invoice(
        db_session,
        seller_name=seller,
        xml_bytes=_fa3_xml(
            seller="Dostawca Testowy",
            payment_xml=_payment_block(accounts=[(FAKE_ACCOUNT_SPACED, "")], terms=["2027-01-10"]),
        ),
        ksef_number=FAKE_KSEF,
    )
    fields = build_payment_fields(db_session, db_session.get(InvoiceORM, inv_id))
    html = render_invoice_html(fields)
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert FAKE_ACCOUNT in html
    assert FAKE_ACCOUNT_SPACED not in html
    assert FAKE_KSEF in html
    assert "\n" not in FAKE_ACCOUNT
    assert " " not in fields.accounts[0].number


def test_plain_and_html_layout_labels(db_session: Session) -> None:
    inv_id = _insert_invoice(
        db_session,
        xml_bytes=_fa3_xml(
            payment_xml=_payment_block(terms=["2027-01-10"], accounts=[(FAKE_ACCOUNT, "")]),
        ),
    )
    fields = build_payment_fields(db_session, db_session.get(InvoiceORM, inv_id))
    plain = render_invoice_plain(fields)
    html = render_invoice_html(fields)
    expected_plain = (
        "Dostawca Testowy | FV/TEST/1 | 27.12.2026 | Energia elektryczna\n\n"
        "Kwota do zapłaty (skopiuj paluszkiem)\n"
        "1245,67\n\n"
        "Termin płatności 10.01.2027\n\n"
        "Nr konta do przelewu (skopiuj paluszkiem)\n"
        f"{FAKE_ACCOUNT}\n\n"
        "Nr faktury KSeF do przelewu (skopiuj paluszkiem)\n"
        f"{FAKE_KSEF}"
    )
    assert plain == expected_plain
    assert "font-size:16px;font-weight:bold" in html
    assert "font-size:20px;font-weight:bold" in html
    assert "skopiuj paluszkiem" in html
    assert "font-style:italic" in html
    assert "<script" not in html.lower()


def test_multiple_invoices_separator_and_long_names(db_session: Session) -> None:
    long_seller = "Bardzo Długa Nazwa Sprzedawcy " * 6
    long_item = "Bardzo długa nazwa towaru albo usługi " * 5
    first = build_payment_fields(
        db_session,
        db_session.get(
            InvoiceORM,
            _insert_invoice(db_session, number="FV/A", seller_name=long_seller, item_names=[long_item, "Druga"]),
        ),
    )
    second = build_payment_fields(
        db_session,
        db_session.get(InvoiceORM, _insert_invoice(db_session, number="FV/B", gross="0.00")),
    )
    plain = render_invoices_plain([first, second])
    html = render_invoices_html([first, second])
    assert "------------------------------------------------------------" in plain
    assert "(+ 1 poz.)" in plain
    assert long_seller.strip() in plain
    assert plain.startswith("1. ")
    assert "\n\n2. " in plain
    assert "1. " in html
    assert "2. " in html
    assert "border-top:1px solid" in html
    assert "0,00" in plain


@patch("app.services.purchase_sync_email_notifier.settings", new_callable=lambda: _settings_mock())
@patch("app.services.purchase_sync_email_notifier.send_email")
def test_notifier_sends_html_and_keeps_header_footer(mock_send, mock_settings, db_session: Session) -> None:
    mock_send.return_value = "<msgid@test>"
    inv_id = _insert_invoice(
        db_session,
        xml_bytes=_fa3_xml(
            payment_xml=_payment_block(terms=["2027-01-10"], accounts=[(FAKE_ACCOUNT, "")]),
        ),
    )
    notifier = PurchaseSyncEmailNotifier(db_session)
    audit = PurchaseSyncAudit(nip="9670402857", date_from=date(2026, 12, 1), date_to=date(2026, 12, 28))
    audit.record_saved(FAKE_KSEF, invoice_id=inv_id)
    row = notifier.maybe_enqueue_after_sync(
        correlation_id=uuid.uuid4(),
        operation_type=__import__("app.domain.enums", fromlist=["KSeFOperationType"]).KSeFOperationType.PURCHASE_SYNC_AUTO,
        audit=audit,
        started_at=datetime(2026, 12, 28, 12, 0, tzinfo=UTC),
        finished_at=datetime(2026, 12, 28, 13, 0, tzinfo=UTC),
    )
    assert row is not None
    notifier.process_pending()
    mock_send.assert_called_once()
    kwargs = mock_send.call_args.kwargs
    body = kwargs["body_text"]
    html = kwargs["body_html"]
    assert body.startswith("Małgosiu!")
    assert body.count("Małgosiu!") == 1
    assert "Oto one!" in body
    assert "Dostawca Testowy | Energia elektryczna | 1245,67 zł | 10.01.2027" in body
    assert "Razem faktur 1 na kwotę 1245,67 zł, poniżej dane do przelewów:" in body
    assert "1. Dostawca Testowy | FV/TEST/1 | 27.12.2026 | Energia elektryczna" in body
    assert "Kwota do zapłaty (skopiuj paluszkiem)" in body
    assert FAKE_ACCOUNT in body
    assert "Suma brutto:" in body
    assert "Szczegóły znajdują się w Monitorze KSeF." in body
    assert html.startswith("<!DOCTYPE html>")
    assert "<strong>Małgosiu!</strong>" in html
    assert FAKE_ACCOUNT in html
    assert "1245,67" in html
    assert "<strong>1245,67 zł</strong>" in html
    assert kwargs["subject"] == "IFG — nowe faktury zakupowe z KSeF"


@patch("app.services.purchase_sync_email_notifier.settings", new_callable=lambda: _settings_mock())
@patch("app.services.purchase_sync_email_notifier.send_email")
def test_corrupt_xml_still_includes_invoice(mock_send, mock_settings, db_session: Session) -> None:
    mock_send.return_value = "<msgid@test>"
    good = _insert_invoice(
        db_session,
        number="FV/OK",
        ksef_number="0000000000-20261227-GOOD00000001-AA",
        xml_bytes=_fa3_xml(number="FV/OK"),
    )
    bad = _insert_invoice(
        db_session,
        number="FV/BAD",
        ksef_number="0000000000-20261227-BAD000000002-BB",
        xml_bytes=b"<broken",
    )
    notifier = PurchaseSyncEmailNotifier(db_session)
    from app.domain.enums import KSeFOperationType

    audit = PurchaseSyncAudit(nip="9670402857", date_from=date(2026, 12, 1), date_to=date(2026, 12, 28))
    audit.record_saved("A", invoice_id=good)
    audit.record_saved("B", invoice_id=bad)
    notifier.maybe_enqueue_after_sync(
        correlation_id=uuid.uuid4(),
        operation_type=KSeFOperationType.PURCHASE_SYNC_AUTO,
        audit=audit,
        started_at=datetime.now(UTC),
        finished_at=datetime.now(UTC),
    )
    notifier.process_pending()
    body = mock_send.call_args.kwargs["body_text"]
    assert "FV/OK" in body
    assert "FV/BAD" in body
    assert body.count("Kwota do zapłaty") == 2
