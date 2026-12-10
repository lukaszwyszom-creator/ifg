"""Zestawienie faktur sprzedaży — odczyt READ-ONLY + agregacje (GWO-IFG-SALES-REPORT-PDF-0001)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.domain.enums import InvoiceStatus, PaymentMatchMethod, PaymentMethod
from app.persistence.models.invoice import InvoiceORM
from app.persistence.models.invoice_item import InvoiceItemORM
from app.persistence.models.payment_allocation import PaymentAllocationORM
from app.persistence.repositories.payment_allocation_repository import (
    PaymentAllocationRepository,
)
from app.services.invoice_number_policy import InvoiceNumberPolicy

ZERO = Decimal("0.00")

KSEF_STATUS_LABELS = {
    InvoiceStatus.READY_FOR_SUBMISSION.value: "Gotowa",
    InvoiceStatus.SENDING.value: "W toku",
    InvoiceStatus.ACCEPTED.value: "Zaakceptowana",
    InvoiceStatus.REJECTED.value: "Odrzucona",
}

PAYMENT_METHOD_LABELS = {
    PaymentMethod.CASH.value: "Gotówka",
    PaymentMethod.TRANSFER.value: "Przelew",
}


def _d(value: Any) -> Decimal:
    if value is None:
        return ZERO
    if isinstance(value, Decimal):
        return value.quantize(Decimal("0.01"))
    try:
        return Decimal(str(value)).quantize(Decimal("0.01"))
    except Exception:
        return ZERO


def _money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"))


def number_sort_key(number_local: str | None) -> tuple:
    parsed = InvoiceNumberPolicy.parse(number_local)
    if parsed is None:
        return (9999, 99, 10**9, str(number_local or ""))
    seq, month, year = parsed
    return (year, month, seq, "")


def product_key(name: str | None, unit: str | None) -> str:
    """Stable identity for product filter UI (name + unit; currency-agnostic)."""
    n = " ".join(str(name or "").split()).casefold()
    u = " ".join(str(unit or "").split()).casefold() or "—"
    return f"{n}||{u}"


def product_total_key(name: str | None, unit: str | None, currency: str | None) -> str:
    """Grouping key for product totals — never merge different currencies."""
    c = " ".join(str(currency or "PLN").split()).upper() or "PLN"
    return f"{product_key(name, unit)}||{c}"


def product_key_label(key: str) -> tuple[str, str]:
    if "||" not in key:
        return key, "—"
    name, unit, *_rest = key.split("||", 2)
    return name, unit


def product_matches_filter(
    name: str | None, unit: str | None, filter_key: str | None
) -> bool:
    if not filter_key:
        return True
    identity = product_key(name, unit)
    if filter_key == identity:
        return True
    # tolerate total-key form name||unit||CUR
    return filter_key.startswith(identity + "||")


@dataclass(slots=True)
class SalesReportFilters:
    issue_date_from: date
    issue_date_to: date
    number_from: str | None = None
    number_to: str | None = None
    product_key: str | None = None
    payment_method: str | None = None  # cash|transfer|other|None=all
    ksef_status: str | None = None  # InvoiceStatus value or None=all
    sort_by: str = "number"  # number|buyer|product
    series_id: str | None = None  # invoice_import_batches.public_id


@dataclass
class SalesReportLine:
    invoice_id: UUID
    is_first_of_invoice: bool
    invoice_index: int
    number_local: str
    issue_date: date
    ksef_status: str
    ksef_status_label: str
    buyer_name: str
    buyer_nip: str
    product_name: str
    quantity: Decimal
    unit: str
    unit_price_net: Decimal
    line_net: Decimal
    vat_rate: Decimal
    line_vat: Decimal
    line_gross: Decimal
    payment_method: str
    payment_method_label: str
    paid_amount: Decimal
    remaining_amount: Decimal
    due_date: date | None
    currency: str


@dataclass
class ProductTotalRow:
    product_key: str
    product_name: str
    unit: str
    quantity: Decimal
    net: Decimal
    vat: Decimal
    gross: Decimal
    currency: str = "PLN"


@dataclass
class SalesReportResult:
    filters: SalesReportFilters
    lines: list[SalesReportLine]
    product_totals: list[ProductTotalRow]
    invoice_count: int
    line_count: int
    currencies: list[str]
    totals_by_currency: dict[str, dict[str, Decimal]]
    declared_payment_totals: dict[str, dict[str, Decimal]]
    received_payment_totals: dict[str, dict[str, Decimal]]
    ksef_status_counts: dict[str, int]
    filter_notes: list[str] = field(default_factory=list)
    product_filter_note: str | None = None


class SalesReportService:
    """READ-ONLY builder — nie mutuje faktur, płatności ani magazynu."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._alloc_repo = PaymentAllocationRepository(session)

    def list_product_options(
        self, *, issue_date_from: date, issue_date_to: date
    ) -> list[dict[str, str]]:
        stmt = (
            select(InvoiceItemORM.name, InvoiceItemORM.unit)
            .join(InvoiceORM, InvoiceItemORM.invoice_id == InvoiceORM.id)
            .where(
                func.lower(InvoiceORM.direction) == "sale",
                InvoiceORM.issue_date >= issue_date_from,
                InvoiceORM.issue_date <= issue_date_to,
            )
            .distinct()
        )
        rows = self._session.execute(stmt).all()
        options: list[dict[str, str]] = []
        seen: set[str] = set()
        for name, unit in rows:
            key = product_key(name, unit)
            if key in seen:
                continue
            seen.add(key)
            label_name = " ".join(str(name or "").split()) or "(bez nazwy)"
            label_unit = " ".join(str(unit or "").split()) or "—"
            options.append(
                {
                    "key": key,
                    "label": f"{label_name} ({label_unit})",
                    "name": label_name,
                    "unit": label_unit,
                }
            )
        options.sort(key=lambda o: o["label"].casefold())
        return options

    def build(self, filters: SalesReportFilters) -> SalesReportResult:
        if filters.issue_date_from > filters.issue_date_to:
            raise ValueError("Zakres dat jest nieprawidłowy (data od > data do).")

        orms = self._load_sale_invoices(filters.issue_date_from, filters.issue_date_to)
        filter_notes: list[str] = []
        series_batch_id = None
        if filters.series_id:
            from uuid import UUID as _UUID

            from app.persistence.models.invoice_import_batch import InvoiceImportBatchORM

            series_key = (filters.series_id or "").strip()
            batch = self._session.execute(
                select(InvoiceImportBatchORM).where(
                    InvoiceImportBatchORM.public_id == series_key
                )
            ).scalar_one_or_none()
            if batch is None:
                try:
                    batch = self._session.get(InvoiceImportBatchORM, _UUID(series_key))
                except Exception:
                    batch = None
            if batch is None:
                filter_notes.append(
                    f"Nie znaleziono serii importu '{series_key}' — pusty wynik."
                )
                series_batch_id = _UUID("00000000-0000-0000-0000-000000000000")
            else:
                series_batch_id = batch.id
                filter_notes.append(f"Filtr serii: {batch.public_id}")

        invoices = [orm for orm in orms if self._matches_invoice_filters(orm, filters)]
        if series_batch_id is not None:
            invoices = [
                orm
                for orm in invoices
                if getattr(orm, "import_batch_id", None) == series_batch_id
            ]

        product_filter_note = None
        if filters.product_key:
            product_filter_note = (
                "Filtr towaru: zestawienie obejmuje całe faktury zawierające wskazany towar "
                "(łącznie z pozostałymi pozycjami tych faktur)."
            )
            filter_notes.append(product_filter_note)

        invoice_ids = [orm.id for orm in invoices]
        paid_map = self._alloc_repo.sum_allocated_for_invoices(invoice_ids)
        received_by_method = self._received_payments_by_method(invoice_ids)

        invoices = self._sort_invoices(invoices, filters.sort_by)

        lines: list[SalesReportLine] = []
        product_acc: dict[str, ProductTotalRow] = {}
        invoice_count = 0
        currencies: set[str] = set()
        totals_by_currency: dict[str, dict[str, Decimal]] = {}
        declared_payment_totals: dict[str, dict[str, Decimal]] = {}
        ksef_status_counts: dict[str, int] = {}

        for orm in invoices:
            items = sorted(list(orm.items or []), key=lambda it: (it.sort_order or 0, str(it.id)))
            if not items:
                continue
            if filters.product_key and not any(
                product_matches_filter(it.name, it.unit, filters.product_key)
                for it in items
            ):
                continue

            invoice_count += 1
            currency = (orm.currency or "PLN").upper()
            currencies.add(currency)
            totals = orm.totals_json or {}
            inv_net = _d(totals.get("total_net"))
            inv_vat = _d(totals.get("total_vat"))
            inv_gross = _d(totals.get("total_gross"))
            paid = _money(paid_map.get(orm.id, ZERO))
            remaining = _money(max(inv_gross - paid, ZERO))

            bucket = totals_by_currency.setdefault(
                currency,
                {
                    "net": ZERO,
                    "vat": ZERO,
                    "gross": ZERO,
                    "paid": ZERO,
                    "remaining": ZERO,
                    "invoice_count": 0,
                },
            )
            bucket["net"] = _money(bucket["net"] + inv_net)
            bucket["vat"] = _money(bucket["vat"] + inv_vat)
            bucket["gross"] = _money(bucket["gross"] + inv_gross)
            bucket["paid"] = _money(bucket["paid"] + paid)
            bucket["remaining"] = _money(bucket["remaining"] + remaining)
            bucket["invoice_count"] = int(bucket.get("invoice_count") or 0) + 1

            pm = (orm.payment_method or PaymentMethod.TRANSFER.value).strip().lower()
            if pm not in (PaymentMethod.CASH.value, PaymentMethod.TRANSFER.value):
                pm = "other"
            decl = declared_payment_totals.setdefault(
                currency, {"cash": ZERO, "transfer": ZERO, "other": ZERO}
            )
            decl[pm] = _money(decl[pm] + inv_gross)

            status = (orm.status or "").strip()
            ksef_status_counts[status] = ksef_status_counts.get(status, 0) + 1

            buyer = orm.buyer_snapshot_json or {}
            buyer_name = str(buyer.get("name") or "—").strip() or "—"
            buyer_nip = str(buyer.get("nip") or "—").strip() or "—"
            number_local = str(orm.number_local or "—")
            pm_label = PAYMENT_METHOD_LABELS.get(pm, "Pozostałe")
            status_label = KSEF_STATUS_LABELS.get(status, status or "—")

            for idx, item in enumerate(items):
                qty = _d(item.quantity)
                # quantity may need more precision
                try:
                    qty = Decimal(str(item.quantity or 0))
                except Exception:
                    qty = ZERO
                unit = str(item.unit or "").strip() or "—"
                name = str(item.name or "").strip() or "(bez nazwy)"
                line_net = _d(item.net_amount)
                line_vat = _d(item.vat_amount)
                line_gross = _d(item.gross_amount)
                unit_price = _d(item.unit_price_net)
                vat_rate = _d(item.vat_rate)

                lines.append(
                    SalesReportLine(
                        invoice_id=orm.id,
                        is_first_of_invoice=idx == 0,
                        invoice_index=invoice_count,
                        number_local=number_local,
                        issue_date=orm.issue_date,
                        ksef_status=status,
                        ksef_status_label=status_label,
                        buyer_name=buyer_name,
                        buyer_nip=buyer_nip,
                        product_name=name,
                        quantity=qty,
                        unit=unit,
                        unit_price_net=unit_price,
                        line_net=line_net,
                        vat_rate=vat_rate,
                        line_vat=line_vat,
                        line_gross=line_gross,
                        payment_method=pm,
                        payment_method_label=pm_label,
                        paid_amount=paid if idx == 0 else ZERO,
                        remaining_amount=remaining if idx == 0 else ZERO,
                        due_date=orm.due_date,
                        currency=currency,
                    )
                )

                pkey = product_total_key(name, unit, currency)
                prow = product_acc.get(pkey)
                if prow is None:
                    product_acc[pkey] = ProductTotalRow(
                        product_key=pkey,
                        product_name=name,
                        unit=unit,
                        quantity=qty,
                        net=line_net,
                        vat=line_vat,
                        gross=line_gross,
                        currency=currency,
                    )
                else:
                    prow.quantity = prow.quantity + qty
                    prow.net = _money(prow.net + line_net)
                    prow.vat = _money(prow.vat + line_vat)
                    prow.gross = _money(prow.gross + line_gross)

        # Merge received payment totals (per currency)
        received_payment_totals: dict[str, dict[str, Decimal]] = {}
        for currency, methods in received_by_method.items():
            received_payment_totals[currency] = {
                "cash": _money(methods.get("cash", ZERO)),
                "transfer": _money(methods.get("transfer", ZERO)),
                "unknown": _money(methods.get("unknown", ZERO)),
            }

        product_totals = sorted(
            product_acc.values(),
            key=lambda r: (
                r.currency,
                r.product_name.casefold(),
                r.unit.casefold(),
            ),
        )

        if filters.sort_by == "product":
            lines.sort(
                key=lambda ln: (
                    ln.product_name.casefold(),
                    number_sort_key(ln.number_local),
                    0 if ln.is_first_of_invoice else 1,
                )
            )

        return SalesReportResult(
            filters=filters,
            lines=lines,
            product_totals=product_totals,
            invoice_count=invoice_count,
            line_count=len(lines),
            currencies=sorted(currencies),
            totals_by_currency=totals_by_currency,
            declared_payment_totals=declared_payment_totals,
            received_payment_totals=received_payment_totals,
            ksef_status_counts=ksef_status_counts,
            filter_notes=filter_notes,
            product_filter_note=product_filter_note,
        )

    def _load_sale_invoices(
        self, issue_date_from: date, issue_date_to: date
    ) -> list[InvoiceORM]:
        stmt = (
            select(InvoiceORM)
            .options(selectinload(InvoiceORM.items))
            .where(
                func.lower(InvoiceORM.direction) == "sale",
                InvoiceORM.issue_date >= issue_date_from,
                InvoiceORM.issue_date <= issue_date_to,
            )
        )
        return list(self._session.execute(stmt).unique().scalars().all())

    def _matches_invoice_filters(
        self, orm: InvoiceORM, filters: SalesReportFilters
    ) -> bool:
        if filters.ksef_status:
            if (orm.status or "").strip() != filters.ksef_status:
                return False

        if filters.payment_method:
            pm = (orm.payment_method or "").strip().lower()
            wanted = filters.payment_method.strip().lower()
            if wanted == "other":
                if pm in (PaymentMethod.CASH.value, PaymentMethod.TRANSFER.value):
                    return False
            elif pm != wanted:
                return False

        if filters.number_from or filters.number_to:
            key = number_sort_key(orm.number_local)
            if filters.number_from:
                if key < number_sort_key(filters.number_from):
                    return False
            if filters.number_to:
                if key > number_sort_key(filters.number_to):
                    return False

        if filters.product_key:
            items = list(orm.items or [])
            if not any(
                product_matches_filter(it.name, it.unit, filters.product_key)
                for it in items
            ):
                return False

        return True

    def _sort_invoices(
        self, invoices: list[InvoiceORM], sort_by: str
    ) -> list[InvoiceORM]:
        if sort_by == "buyer":
            return sorted(
                invoices,
                key=lambda o: (
                    str((o.buyer_snapshot_json or {}).get("name") or "").casefold(),
                    number_sort_key(o.number_local),
                ),
            )
        if sort_by == "product":
            # Keep invoice order by first matching product name; refined after lines built.
            def first_product(o: InvoiceORM) -> str:
                items = sorted(
                    list(o.items or []), key=lambda it: (it.sort_order or 0, str(it.id))
                )
                return (items[0].name or "").casefold() if items else ""

            return sorted(
                invoices,
                key=lambda o: (first_product(o), number_sort_key(o.number_local)),
            )
        return sorted(invoices, key=lambda o: number_sort_key(o.number_local))

    def _received_payments_by_method(
        self, invoice_ids: list[UUID]
    ) -> dict[str, dict[str, Decimal]]:
        """Aggregate actual allocations by inferred payment channel + invoice currency."""
        if not invoice_ids:
            return {}
        stmt = (
            select(
                PaymentAllocationORM,
                InvoiceORM.currency,
            )
            .join(InvoiceORM, InvoiceORM.id == PaymentAllocationORM.invoice_id)
            .options(selectinload(PaymentAllocationORM.transaction))
            .where(
                PaymentAllocationORM.invoice_id.in_(invoice_ids),
                PaymentAllocationORM.is_reversed.is_(False),
            )
        )
        result: dict[str, dict[str, Decimal]] = {}
        for alloc, currency in self._session.execute(stmt).all():
            cur = (currency or "PLN").upper()
            bucket = result.setdefault(
                cur, {"cash": ZERO, "transfer": ZERO, "unknown": ZERO}
            )
            amount = _d(alloc.allocated_amount)
            method = self._classify_received_method(alloc)
            bucket[method] = _money(bucket[method] + amount)
        return result

    @staticmethod
    def _classify_received_method(alloc: PaymentAllocationORM) -> str:
        """Do not guess — cash match_method → gotówka; bank tx without cash → przelew; else unknown."""
        mm = (alloc.match_method or "").strip().lower()
        if mm == PaymentMatchMethod.CASH.value:
            return "cash"
        tx = getattr(alloc, "transaction", None)
        if tx is not None:
            external_id = str(getattr(tx, "external_id", "") or "")
            if external_id.startswith("invoice-cash:"):
                return "cash"
            # Imported/matched bank transfer
            if getattr(tx, "amount", None) is not None:
                return "transfer"
        if mm in (PaymentMatchMethod.AUTO.value, PaymentMatchMethod.MANUAL.value):
            return "transfer"
        return "unknown"
