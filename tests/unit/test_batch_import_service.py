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
from app.core.exceptions import ValidationError
from app.services.batch_import.batch_import_service import (
    BATCH_COMMITTED,
    ROW_NEEDS_INPUT,
    ROW_POTENTIAL_DUPLICATE,
    ROW_READY,
    ROW_SKIPPED,
    ROW_TECHNICAL,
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
    # row with – in FV → skipped (no invoice); RAZEM → technical; wg umowy → needs input
    assert ROW_SKIPPED in statuses.values()
    assert ROW_TECHNICAL in statuses.values()
    assert ROW_NEEDS_INPUT in statuses.values()
    summary = batch.validation_summary_json["counts"]
    # technical rows must NOT inflate sales total
    assert summary["technical"] >= 1
    assert summary["total"] == len(batch.rows) - summary["technical"]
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


def test_merge_conflict_requires_resolution(db, actor):
    item = _seed_catalog_and_buyers(db)
    # Extra buyer for Frączki NIP
    db.add(
        ContractorORM(
            nip="7393417426",
            name="Parafia Fraczki",
            source="manual",
            street="ul. Test",
            building_no="1",
            postal_code="00-001",
            city="Olsztyn",
        )
    )
    db.flush()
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
    # Simulate Jesionowo (no NIP) + Frączki (NIP) style conflict on two ready-ish rows
    rows = [r for r in batch.rows if r.status == ROW_READY and r.included][:2]
    assert len(rows) == 2
    rows[0].nip = None
    rows[0].buyer_id = None
    rows[0].payment_method = "transfer"
    rows[0].due_date = date(2026, 12, 24)
    rows[0].locality = "Jesionowo"
    rows[1].nip = "7393417426"
    rows[1].payment_method = "cash"
    rows[1].due_date = date(2026, 12, 10)
    rows[1].locality = "Frączki"
    db.flush()

    with pytest.raises(ValidationError) as ei:
        svc.merge_rows(batch.id, [rows[0].id, rows[1].id], actor)
    assert ei.value.details is not None
    assert ei.value.details.get("reason") == "merge_conflict"
    assert "nip" in ei.value.details.get("conflicts", {})

    after = svc.merge_rows(
        batch.id,
        [rows[0].id, rows[1].id],
        actor,
        resolution={
            "confirm": True,
            "nip": "7393417426",
            "contractor_name": "IGNOROWANA NAZWA Z INNEGO WIERSZA",
            "payment_method": "transfer",
            "due_date": date(2026, 12, 24),
        },
    )
    merged = [r for r in after.rows if r.merge_group_id]
    assert len(merged) == 2
    group = merged[0].merge_group_id
    assert group is not None
    assert all(r.nip == "7393417426" for r in merged)
    assert all(r.payment_method == "transfer" for r in merged)
    # Nazwa MUSI pochodzić z kontrahenta IFG, nie z free-text FE
    assert all(r.contractor_name == "Parafia Fraczki" for r in merged)
    assert all(r.buyer_id is not None for r in merged)
    assert all(r.pre_merge_snapshot_json for r in merged)
    summary = after.validation_summary_json
    assert summary["counts"]["partition_ok"] is True
    assert summary["counts"]["accounted"] == summary["counts"]["total"]
    # unmerge restores payment/due/nip from snapshot
    before_jes = rows[0]
    before_fra = rows[1]
    after_un = svc.unmerge_rows(batch.id, group)
    jes = next(r for r in after_un.rows if r.id == before_jes.id)
    fra = next(r for r in after_un.rows if r.id == before_fra.id)
    assert jes.merge_group_id is None and fra.merge_group_id is None
    assert jes.payment_method == "transfer"
    assert jes.due_date == date(2026, 12, 24)
    assert jes.nip is None
    assert fra.payment_method == "cash"
    assert fra.due_date == date(2026, 12, 10)
    assert fra.nip == "7393417426"


def test_commit_blocked_with_unresolved_no_accounting_write(db, actor):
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
    before = len(list(db.execute(select(InvoiceORM)).scalars()))
    with pytest.raises(ValidationError) as ei:
        svc.commit_batch(batch.id, actor)
    reason = (ei.value.details or {}).get("reason")
    assert reason in ("commit_blocked", "unresolved_rows", None)
    after = list(db.execute(select(InvoiceORM)).scalars())
    assert len(after) == before
    assert svc.get_batch(batch.id).status != BATCH_COMMITTED


def test_duplicate_flags_manual_invoice_different_date(db, actor):
    item = _seed_catalog_and_buyers(db)
    svc = _service(db)
    # Manual invoice outside importer, different issue date
    buyer = db.execute(select(ContractorORM).where(ContractorORM.nip == "5250000001")).scalar_one()
    inv = InvoiceORM(
        number_local="FV/DUP/12/2026",
        status="accepted",
        payment_status="unpaid",
        seller_snapshot_json={"nip": "123"},
        buyer_snapshot_json={"nip": "5250000001", "name": "Parafia A"},
        totals_json={"gross": "2400.00"},
        issue_date=date(2026, 11, 1),
        sale_date=date(2026, 11, 1),
        payment_method="cash",
        direction="sale",
        import_batch_id=None,
    )
    db.add(inv)
    db.flush()
    from app.persistence.models.invoice_item import InvoiceItemORM

    db.add(
        InvoiceItemORM(
            invoice_id=inv.id,
            name=f"{item.name} — Jesionowo",
            quantity=Decimal("20"),
            unit="szt",
            unit_price_net=Decimal("114.29"),
            vat_rate=Decimal("5"),
            net_amount=Decimal("2285.71"),
            vat_amount=Decimal("114.29"),
            gross_amount=Decimal("2400.00"),
            price_mode="gross",
            unit_price_gross=Decimal("120.00"),
            isbn=item.isbn,
        )
    )
    db.flush()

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
    dup_rows = [r for r in batch.rows if r.status == ROW_POTENTIAL_DUPLICATE]
    assert len(dup_rows) >= 1
    assert any("FV/DUP/12/2026" in (m or "") for r in dup_rows for m in (r.validation_messages_json or []))


def test_jesionowo_fraczki_counters_merge_unmerge_commit_plan(db, actor):
    """HOTFIX-03: counters partition, buyer integrity, merge plan, unmerge."""
    item = _seed_catalog_and_buyers(db)
    db.add(
        ContractorORM(
            nip="7393417426",
            name="Parafia Fraczki IFG",
            source="manual",
            street="ul. Kościelna",
            building_no="1",
            postal_code="11-001",
            city="Frączki",
        )
    )
    db.flush()
    svc = _service(db)
    payload = (FIXTURES / "synthetic_jesionowo_fraczki.xlsx").read_bytes()
    batch = svc.create_batch_from_upload(
        payload=payload,
        filename="synthetic_jesionowo_fraczki.xlsx",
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
    counts = batch.validation_summary_json["counts"]
    assert counts["partition_ok"] is True
    assert counts["accounted"] == counts["total"]
    assert counts["technical"] >= 1
    assert counts["total"] == counts["ready"] + counts["unresolved"] + counts[
        "no_invoice_needed"
    ] + counts["excluded"]
    # Jesionowo needs NIP → unresolved >= 1
    jes = next(r for r in batch.rows if r.locality == "Jesionowo")
    fra = next(r for r in batch.rows if r.locality == "Frączki")
    assert jes.status == ROW_NEEDS_INPUT
    assert not jes.nip

    # Commit blocked
    with pytest.raises(ValidationError):
        svc.commit_batch(batch.id, actor)

    after = svc.merge_rows(
        batch.id,
        [jes.id, fra.id],
        actor,
        resolution={
            "confirm": True,
            "nip": "7393417426",
            "contractor_name": "FAKE NAME FROM OTHER ROW",
            "payment_method": "transfer",
            "due_date": date(2026, 12, 24),
        },
    )
    merged = [r for r in after.rows if r.merge_group_id]
    assert len(merged) == 2
    assert all(r.nip == "7393417426" for r in merged)
    assert all(r.contractor_name == "Parafia Fraczki IFG" for r in merged)
    assert all(r.payment_method == "transfer" for r in merged)
    assert all(r.due_date == date(2026, 12, 24) for r in merged)
    assert all(r.buyer_id is not None for r in merged)
    plan = after.validation_summary_json["plan"]
    assert any(g["line_count"] == 2 for g in plan["merge_groups"])
    g = next(g for g in plan["merge_groups"] if g["line_count"] == 2)
    assert Decimal(g["quantity"]) == Decimal("20")
    assert Decimal(g["gross"]) == Decimal("2400.00")

    # Unmerge restores independence
    group_id = merged[0].merge_group_id
    after_un = svc.unmerge_rows(batch.id, group_id)
    assert all(r.merge_group_id is None for r in after_un.rows if r.id in {jes.id, fra.id})

    # Re-merge and prepare remaining rows for commit
    after2 = svc.merge_rows(
        batch.id,
        [jes.id, fra.id],
        actor,
        resolution={
            "confirm": True,
            "nip": "7393417426",
            "payment_method": "transfer",
            "due_date": date(2026, 12, 24),
        },
    )
    for row in after2.rows:
        if row.included and row.status not in (ROW_READY, ROW_SKIPPED, ROW_TECHNICAL):
            if row.status == ROW_POTENTIAL_DUPLICATE:
                svc.acknowledge_duplicate(batch.id, row.id)
            elif row.status == ROW_NEEDS_INPUT:
                svc.update_row(
                    batch.id,
                    row.id,
                    {
                        "payment_method": "transfer",
                        "due_date": "2026-12-24",
                    },
                    actor,
                )
            else:
                svc.update_row(batch.id, row.id, {"included": False}, actor)

    batch = svc.get_batch(batch.id)
    for row in batch.rows:
        if row.included and row.status != ROW_READY and row.status != ROW_SKIPPED:
            svc.update_row(batch.id, row.id, {"included": False}, actor)

    committed = svc.commit_batch(batch.id, actor)
    assert committed.status == BATCH_COMMITTED
    invoices = list(db.execute(select(InvoiceORM)).scalars())
    # At least the merged Jesionowo+Frączki invoice with 2 lines
    multi = [inv for inv in invoices if inv.import_batch_id == batch.id]
    assert len(multi) >= 1
    from app.persistence.models.invoice_item import InvoiceItemORM

    items = list(
        db.execute(
            select(InvoiceItemORM).where(
                InvoiceItemORM.invoice_id.in_([i.id for i in multi])
            )
        ).scalars()
    )
    assert any("Jesionowo" in (it.name or "") for it in items)
    assert any("Frączki" in (it.name or "") for it in items)


def test_duplicate_detection_ignores_issue_date_distance(db, actor):
    item = _seed_catalog_and_buyers(db)
    svc = _service(db)
    inv = InvoiceORM(
        number_local="FV/OLD/2020",
        status="accepted",
        payment_status="unpaid",
        seller_snapshot_json={"nip": "123"},
        buyer_snapshot_json={"nip": "5250000002", "name": "Parafia B"},
        totals_json={"gross": "2400.00"},
        issue_date=date(2020, 1, 15),
        sale_date=date(2020, 1, 15),
        payment_method="transfer",
        direction="sale",
        import_batch_id=None,
    )
    db.add(inv)
    db.flush()
    from app.persistence.models.invoice_item import InvoiceItemORM

    db.add(
        InvoiceItemORM(
            invoice_id=inv.id,
            name=f"{item.name} — Lipowo",
            quantity=Decimal("20"),
            unit="szt",
            unit_price_net=Decimal("114.29"),
            vat_rate=Decimal("5"),
            net_amount=Decimal("2285.71"),
            vat_amount=Decimal("114.29"),
            gross_amount=Decimal("2400.00"),
            price_mode="gross",
            unit_price_gross=Decimal("120.00"),
            isbn=item.isbn,
        )
    )
    db.flush()
    payload = (FIXTURES / "synthetic_jesionowo_fraczki.xlsx").read_bytes()
    batch = svc.create_batch_from_upload(
        payload=payload,
        filename="synthetic_jesionowo_fraczki.xlsx",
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
    dup_rows = [r for r in batch.rows if r.status == ROW_POTENTIAL_DUPLICATE]
    assert any(r.nip == "5250000002" for r in dup_rows)
    assert any("FV/OLD/2020" in m for r in dup_rows for m in (r.validation_messages_json or []))


def test_buyer_identity_overwrites_xls_name_on_nip_resolve(db, actor):
    """HOTFIX-04: NIP z kartoteki nie może zostawić nazwy z XLS (Św. Marcin vs Frączki)."""
    item = _seed_catalog_and_buyers(db)
    db.add(
        ContractorORM(
            nip="7393417426",
            name="Parafia Fraczki IFG",
            source="manual",
            street="ul. Kościelna",
            building_no="26",
            postal_code="11-001",
            city="Frączki",
        )
    )
    db.flush()
    svc = _service(db)
    payload = (FIXTURES / "synthetic_jesionowo_fraczki.xlsx").read_bytes()
    batch = svc.create_batch_from_upload(
        payload=payload,
        filename="synthetic_jesionowo_fraczki.xlsx",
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
    jes = next(r for r in batch.rows if r.locality == "Jesionowo")
    # Symuluj historyczny błąd: XLS name + NIP Frączek bez sync nazwy
    jes.contractor_name = "Świętego Marcina z Tours"
    jes.nip = "7393417426"
    jes.buyer_id = None
    db.flush()
    svc._try_resolve_row_contractor(jes, actor)
    assert jes.buyer_id is not None
    assert jes.contractor_name == "Parafia Fraczki IFG"
    assert "Marcin" not in (jes.contractor_name or "")


def test_unmerge_without_snapshot_rejected(db, actor):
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
    ready = [r for r in batch.rows if r.status == ROW_READY and r.included][:2]
    assert len(ready) >= 2
    gid = __import__("uuid").uuid4()
    for r in ready:
        r.merge_group_id = gid
        r.pre_merge_snapshot_json = None
    db.flush()
    with pytest.raises(ValidationError) as ei:
        svc.unmerge_rows(batch.id, gid)
    assert ei.value.details.get("reason") == "missing_pre_merge_snapshot"


def test_load_canonical_syncs_stale_buyer_name(db, actor):
    item = _seed_catalog_and_buyers(db)
    buyer = db.execute(select(ContractorORM).where(ContractorORM.nip == "5250000001")).scalar_one()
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
    row = next(r for r in batch.rows if r.nip == "5250000001")
    row.buyer_id = buyer.id
    row.contractor_name = "Świętego Marcina z Tours"
    db.flush()
    loaded = svc.load_canonical_batch(batch.id)
    fixed = next(r for r in loaded.rows if r.id == row.id)
    assert fixed.contractor_name == buyer.name
