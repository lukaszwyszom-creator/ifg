"""Batch import service — parse, validate, commit, idempotency."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

if not hasattr(SQLiteTypeCompiler, "visit_JSONB"):
    SQLiteTypeCompiler.visit_JSONB = lambda self, type_, **kw: "JSON"  # type: ignore[attr-defined]

from app.core.security import AuthenticatedUser
from app.persistence.base import Base
from app.persistence.models import *  # noqa: F401,F403
from app.persistence.models.contractor import ContractorORM
from app.persistence.models.invoice import InvoiceORM
from app.persistence.models.invoice_import_batch import InvoiceImportBatchORM
from app.persistence.models.user import UserORM
from app.persistence.models.warehouse_item import WarehouseItemORM
from app.persistence.repositories.audit_repository import AuditRepository
from app.persistence.repositories.contractor_override_repository import (
    ContractorOverrideRepository,
)
from app.persistence.repositories.contractor_repository import ContractorRepository
from app.persistence.repositories.invoice_repository import InvoiceRepository
from app.services.audit_service import AuditService
from app.services.batch_import.batch_import_service import (
    BATCH_COMMITTED,
    ROW_NEEDS_INPUT,
    ROW_READY,
    ROW_SKIPPED,
    BatchImportService,
)
from app.services.invoice_service import InvoiceService

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "batch_import"


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session = Session(bind=engine)
    yield session
    session.close()
    engine.dispose()


@pytest.fixture()
def actor(db: Session) -> AuthenticatedUser:
    user = UserORM(
        username=f"admin_{uuid.uuid4().hex[:6]}",
        password_hash="hash",
        role="administrator",
        is_active=True,
    )
    db.add(user)
    db.flush()
    return AuthenticatedUser(user_id=str(user.id), username=user.username, role=user.role)


def _seed_catalog_and_buyers(db: Session) -> WarehouseItemORM:
    item = WarehouseItemORM(
        id=uuid.uuid4(),
        name="Missale",
        item_type="goods",
        vat_rate=Decimal("5.00"),
        default_price_net=Decimal("114.29"),
        suggested_sale_price=Decimal("120.00"),
        suggested_sale_price_mode="gross",
        unit="szt",
        is_active=True,
        is_warehouse_active=True,
    )
    db.add(item)
    for nip, name in (
        ("5250000001", "Parafia A"),
        ("5250000002", "Parafia B"),
        ("5250000003", "Parafia C"),
        ("5250000004", "Parafia D"),
    ):
        db.add(
            ContractorORM(
                nip=nip,
                name=name,
                source="manual",
                street="ul. Test",
                building_no="1",
                postal_code="00-001",
                city="Warszawa",
            )
        )
    db.flush()
    return item


def _service(db: Session) -> BatchImportService:
    audit = AuditService(session=db, audit_repository=AuditRepository(db))
    invoice_service = InvoiceService(
        session=db,
        invoice_repository=InvoiceRepository(db),
        contractor_repository=ContractorRepository(db),
        contractor_override_repository=ContractorOverrideRepository(db),
        audit_service=audit,
        stock_service=None,
        payment_allocation_repository=None,
        settings_service=None,
    )
    # Minimal settings snapshot for sale create
    invoice_service._build_company_snapshot = MagicMock(
        return_value={
            "nip": "1234567890",
            "name": "IFG Test",
            "street": "ul. A",
            "building_no": "1",
            "postal_code": "00-001",
            "city": "Warszawa",
            "country": "PL",
        }
    )
    invoice_service._validate_company_snapshot = MagicMock()

    payment = MagicMock()
    return BatchImportService(
        db,
        invoice_service=invoice_service,
        payment_service=payment,
        contractor_service=None,
    )


def test_create_batch_from_xlsx_classifies_rows(db, actor):
    item = _seed_catalog_and_buyers(db)
    svc = _service(db)
    payload = (FIXTURES / "synthetic_parish_series.xlsx").read_bytes()
    batch = svc.create_batch_from_upload(
        payload=payload,
        filename="synthetic_parish_series.xlsx",
        actor=actor,
        series_params={
            "warehouse_item_id": str(item.id),
            "unit": "szt",
            "unit_price": "120",
            "price_mode": "gross",
            "vat_rate": "5",
            "issue_date": "2026-12-10",
            "sale_date": "2026-12-10",
        },
        resolve_contractors=True,
    )
    assert batch.detected_format == "xlsx"
    statuses = {r.source_row_number: r.status for r in batch.rows}
    # row with – in FV skipped; RAZEM skipped; wg umowy needs input
    assert ROW_SKIPPED in statuses.values()
    assert ROW_NEEDS_INPUT in statuses.values()
    ready = [r for r in batch.rows if r.status == ROW_READY]
    assert len(ready) >= 2
    # 20 * 120 = 2400
    r20 = next(r for r in batch.rows if r.quantity == Decimal("20"))
    assert r20.computed_gross == Decimal("2400.00")
    assert r20.buyer_id is not None


def test_merge_and_commit_atomic(db, actor):
    item = _seed_catalog_and_buyers(db)
    svc = _service(db)
    payload = (FIXTURES / "synthetic_parish_series.xlsx").read_bytes()
    batch = svc.create_batch_from_upload(
        payload=payload,
        filename="synthetic_parish_series.xlsx",
        actor=actor,
        series_params={
            "warehouse_item_id": str(item.id),
            "unit_price": "120",
            "price_mode": "gross",
            "vat_rate": "5",
            "issue_date": "2026-12-10",
            "sale_date": "2026-12-10",
        },
    )
    # Fix needs_input row (wg umowy)
    for row in batch.rows:
        if row.status == ROW_NEEDS_INPUT:
            svc.update_row(
                batch.id,
                row.id,
                {
                    "payment_method": "transfer",
                    "due_date": "2026-12-24",
                    "payment_raw": "14 dni",
                },
                actor,
            )
    batch = svc.get_batch(batch.id)
    # Acknowledge mismatches if any (excel vs computed for partial rows)
    for row in batch.rows:
        if row.status == "amount_mismatch":
            # Align excel expectation by accepting IFG amount — clear excel or ack via patch qty
            svc.update_row(batch.id, row.id, {"included": False}, actor)

    batch = svc.get_batch(batch.id)
    same_nip = [
        r
        for r in batch.rows
        if r.nip == "5250000001" and r.included and r.status == ROW_READY
    ]
    if len(same_nip) >= 2:
        # unify payment before merge
        due = same_nip[0].due_date
        method = same_nip[0].payment_method
        for r in same_nip[1:]:
            svc.update_row(
                batch.id,
                r.id,
                {
                    "payment_method": method,
                    "due_date": due.isoformat() if due else None,
                },
                actor,
            )
        same_nip = [
            r
            for r in svc.get_batch(batch.id).rows
            if r.nip == "5250000001" and r.included and r.status == ROW_READY
        ]
        svc.merge_rows(batch.id, [r.id for r in same_nip], actor)

    batch = svc.get_batch(batch.id)
    # Drop remaining non-ready
    for row in batch.rows:
        if row.included and row.status != ROW_READY:
            svc.update_row(batch.id, row.id, {"included": False}, actor)

    committed = svc.commit_batch(batch.id, actor)
    assert committed.status == BATCH_COMMITTED
    assert committed.commit_summary_json["ksef_transmissions_initiated"] == 0
    invoices = list(db.execute(select(InvoiceORM)).scalars())
    assert len(invoices) >= 1
    assert all(inv.import_batch_id == batch.id for inv in invoices)
    assert all(inv.status == "ready_for_submission" for inv in invoices)
    # idempotent recommit
    again = svc.commit_batch(batch.id, actor)
    assert again.id == committed.id
    assert len(list(db.execute(select(InvoiceORM)).scalars())) == len(invoices)


def test_duplicate_file_hash_returns_committed(db, actor):
    item = _seed_catalog_and_buyers(db)
    svc = _service(db)
    payload = (FIXTURES / "synthetic_multi_sheet.xlsx").read_bytes()
    params = {
        "warehouse_item_id": str(item.id),
        "unit_price": "120",
        "price_mode": "gross",
        "vat_rate": "5",
        "issue_date": "2026-12-10",
        "sale_date": "2026-12-10",
    }
    batch = svc.create_batch_from_upload(
        payload=payload,
        filename="a.xlsx",
        actor=actor,
        series_params=params,
        sheet_name="Faktury",
    )
    for row in batch.rows:
        if row.status != ROW_READY:
            svc.update_row(batch.id, row.id, {"included": False}, actor)
        elif row.payment_method is None or row.due_date is None:
            svc.update_row(
                batch.id,
                row.id,
                {"payment_method": "cash", "due_date": "2026-12-10"},
                actor,
            )
    svc.commit_batch(batch.id, actor)
    # same bytes, different name
    again = svc.create_batch_from_upload(
        payload=payload,
        filename="renamed.xlsx",
        actor=actor,
        series_params=params,
        sheet_name="Faktury",
    )
    assert again.id == batch.id
    assert again.status == BATCH_COMMITTED


def test_xls_import_works(db, actor):
    item = _seed_catalog_and_buyers(db)
    svc = _service(db)
    payload = (FIXTURES / "synthetic_parish_series.xls").read_bytes()
    batch = svc.create_batch_from_upload(
        payload=payload,
        filename="synthetic_parish_series.xls",
        actor=actor,
        series_params={
            "warehouse_item_id": str(item.id),
            "unit_price": "120",
            "price_mode": "gross",
            "vat_rate": "5",
            "issue_date": "2026-12-10",
            "sale_date": "2026-12-10",
        },
    )
    assert batch.detected_format == "xls"
    assert any(r.computed_gross == Decimal("6000.00") for r in batch.rows)


def test_gross_math_examples():
    from app.services.invoice_totals import InvoiceTotalsCalculator

    for qty, expected in ((20, "2400.00"), (50, "6000.00"), (100, "12000.00")):
        items = InvoiceTotalsCalculator.build_items(
            [
                {
                    "name": "Missale",
                    "quantity": Decimal(qty),
                    "unit": "szt",
                    "unit_price_net": Decimal("0"),
                    "unit_price_gross": Decimal("120"),
                    "vat_rate": Decimal("5"),
                    "price_mode": "gross",
                }
            ]
        )
        _n, _v, g = InvoiceTotalsCalculator.calculate_totals(items)
        assert str(g) == expected
