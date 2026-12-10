"""Batch sale invoice import — validate, edit, commit via InvoiceService."""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.security import AuthenticatedUser
from app.core.utils import to_uuid
from app.domain.enums import InvoiceStatus
from app.persistence.models.invoice import InvoiceORM
from app.persistence.models.invoice_import_batch import (
    InvoiceImportBatchORM,
    InvoiceImportProfileORM,
    InvoiceImportRowORM,
)
from app.persistence.models.warehouse_item import WarehouseItemORM
from app.persistence.repositories.contractor_repository import ContractorRepository
from app.services.batch_import.column_mapping import (
    DEFAULT_PROFILE_NAME,
    detect_column_map,
    extract_mapped,
    is_skip_fv_mark,
    looks_like_summary_row,
)
from app.services.batch_import.excel_reader import (
    ExcelImportError,
    list_sheet_names,
    read_excel,
    to_decimal,
)
from app.services.batch_import.payment_terms import parse_payment_terms
from app.services.invoice_totals import InvoiceTotalsCalculator

logger = logging.getLogger(__name__)

ROW_READY = "ready"
ROW_NEEDS_INPUT = "needs_input"
ROW_AMOUNT_MISMATCH = "amount_mismatch"
ROW_POTENTIAL_DUPLICATE = "potential_duplicate"
ROW_SKIPPED = "skipped"  # sprzedaż niewymagająca faktury (znak FV)
ROW_TECHNICAL = "technical"  # wiersz techniczny arkusza (RAZEM / puste / nagłówki)
ROW_ERROR = "error"

BATCH_DRAFT = "draft"
BATCH_READY = "ready"
BATCH_COMMITTED = "committed"
BATCH_FAILED = "failed"

GROSS_TOLERANCE = Decimal("0.05")
# Okno daty NIE ogranicza wykrywania — GWO wymaga dopasowań niezależnie od daty
# wystawienia. Stała zostaje wyłącznie jako dokumentacja historyczna / limit zapytań.
DUPLICATE_DATE_WINDOW_DAYS = 36500  # ~100 lat → praktycznie bez limitu daty
DUPLICATE_CANDIDATE_LIMIT = 5000
UNRESOLVED_STATUSES = (
    ROW_NEEDS_INPUT,
    ROW_ERROR,
    ROW_AMOUNT_MISMATCH,
    ROW_POTENTIAL_DUPLICATE,
)


def _normalize_nip(raw: Any) -> str | None:
    if raw is None:
        return None
    digits = re.sub(r"\D", "", str(raw))
    return digits or None


def _q2(value: Decimal | None) -> Decimal | None:
    if value is None:
        return None
    return value.quantize(Decimal("0.01"))


class BatchImportService:
    def __init__(
        self,
        session: Session,
        *,
        invoice_service: Any,
        payment_service: Any | None = None,
        contractor_service: Any | None = None,
    ) -> None:
        self.session = session
        self.invoice_service = invoice_service
        self.payment_service = payment_service
        self.contractor_service = contractor_service

    # ------------------------------------------------------------------
    # Profiles
    # ------------------------------------------------------------------

    def ensure_default_profile(self) -> InvoiceImportProfileORM:
        existing = self.session.execute(
            select(InvoiceImportProfileORM).where(
                InvoiceImportProfileORM.is_default.is_(True)
            )
        ).scalar_one_or_none()
        if existing:
            return existing
        by_name = self.session.execute(
            select(InvoiceImportProfileORM).where(
                InvoiceImportProfileORM.name == DEFAULT_PROFILE_NAME
            )
        ).scalar_one_or_none()
        if by_name:
            by_name.is_default = True
            self.session.flush()
            return by_name
        profile = InvoiceImportProfileORM(
            id=uuid4(),
            name=DEFAULT_PROFILE_NAME,
            is_default=True,
            column_map_json={},  # empty → auto-detect per file
        )
        self.session.add(profile)
        self.session.flush()
        return profile

    def list_profiles(self) -> list[InvoiceImportProfileORM]:
        self.ensure_default_profile()
        return list(
            self.session.execute(
                select(InvoiceImportProfileORM).order_by(
                    InvoiceImportProfileORM.is_default.desc(),
                    InvoiceImportProfileORM.name.asc(),
                )
            ).scalars()
        )

    def save_profile(
        self,
        *,
        name: str,
        column_map: dict[str, str],
        make_default: bool = False,
        profile_id: UUID | None = None,
    ) -> InvoiceImportProfileORM:
        if profile_id:
            profile = self.session.get(InvoiceImportProfileORM, profile_id)
            if profile is None:
                raise NotFoundError("Nie znaleziono profilu mapowania.")
            profile.name = name.strip() or profile.name
            profile.column_map_json = column_map
        else:
            profile = InvoiceImportProfileORM(
                id=uuid4(),
                name=name.strip() or DEFAULT_PROFILE_NAME,
                is_default=False,
                column_map_json=column_map,
            )
            self.session.add(profile)
        if make_default:
            for p in self.list_profiles():
                p.is_default = p.id == profile.id
            profile.is_default = True
        self.session.flush()
        return profile

    # ------------------------------------------------------------------
    # Upload / parse
    # ------------------------------------------------------------------

    def inspect_file(self, payload: bytes) -> dict[str, Any]:
        fmt, sheets = list_sheet_names(payload)
        return {"detected_format": fmt, "sheets": sheets}

    def create_batch_from_upload(
        self,
        *,
        payload: bytes,
        filename: str,
        actor: AuthenticatedUser,
        series_params: dict[str, Any],
        sheet_name: str | None = None,
        column_map: dict[str, str] | None = None,
        profile_id: UUID | None = None,
        resolve_contractors: bool = True,
    ) -> InvoiceImportBatchORM:
        file_sha = hashlib.sha256(payload).hexdigest()

        # Duplicate committed file → return existing (idempotent path)
        committed = self.session.execute(
            select(InvoiceImportBatchORM).where(
                InvoiceImportBatchORM.file_sha256 == file_sha,
                InvoiceImportBatchORM.status == BATCH_COMMITTED,
            )
        ).scalar_one_or_none()
        if committed is not None:
            return committed

        # Resume unfinished draft with same hash — odśwież duplikaty i summary
        # (faktury spoza importera mogły powstać po utworzeniu szkicu).
        draft = self.session.execute(
            select(InvoiceImportBatchORM)
            .where(
                InvoiceImportBatchORM.file_sha256 == file_sha,
                InvoiceImportBatchORM.status.in_((BATCH_DRAFT, BATCH_READY)),
            )
            .order_by(InvoiceImportBatchORM.created_at.desc())
        ).scalars().first()
        if draft is not None:
            self._flag_potential_duplicates(draft)
            self._refresh_batch_summary(draft)
            self.session.flush()
            return draft

        try:
            workbook = read_excel(payload, sheet_name=sheet_name)
        except ExcelImportError as exc:
            raise ValidationError(str(exc)) from exc

        sheet = workbook.sheets[0]
        if sheet_name is None and len(workbook.sheets) > 1:
            # Caller should pick sheet; still allow first for single-step tests
            pass

        profile = None
        if profile_id:
            profile = self.session.get(InvoiceImportProfileORM, profile_id)
        if profile is None:
            profile = self.ensure_default_profile()

        resolved_map = column_map or (profile.column_map_json or {}) or detect_column_map(
            sheet.headers
        )
        if not resolved_map:
            resolved_map = detect_column_map(sheet.headers)

        self._validate_series_params(series_params)
        warehouse_item = self._load_warehouse_item(
            UUID(str(series_params["warehouse_item_id"]))
        )

        public_id = self._new_public_id()
        batch = InvoiceImportBatchORM(
            id=uuid4(),
            public_id=public_id,
            status=BATCH_DRAFT,
            filename=(filename or "import.xlsx")[:512],
            file_sha256=file_sha,
            sheet_name=sheet.name,
            detected_format=workbook.detected_format,
            profile_id=profile.id,
            column_map_json=resolved_map,
            series_params_json=series_params,
            created_by=to_uuid(actor.user_id),
        )
        self.session.add(batch)
        self.session.flush()

        issue_date = date.fromisoformat(str(series_params["issue_date"]))
        unit_price = Decimal(str(series_params["unit_price"]))
        vat_rate = Decimal(str(series_params["vat_rate"]))
        price_mode = str(series_params.get("price_mode") or "gross")
        unit = str(series_params.get("unit") or warehouse_item.unit or "szt")

        for raw_row in sheet.rows:
            mapped = extract_mapped(raw_row, resolved_map)
            row = self._build_row(
                batch_id=batch.id,
                mapped=mapped,
                issue_date=issue_date,
                unit_price=unit_price,
                vat_rate=vat_rate,
                price_mode=price_mode,
                product_name=warehouse_item.name,
                unit=unit,
            )
            self.session.add(row)
        self.session.flush()
        self.session.refresh(batch)

        if resolve_contractors:
            self._resolve_contractors_for_batch(batch, actor)

        self._flag_potential_duplicates(batch)
        self._refresh_batch_summary(batch)
        self.session.flush()
        self.session.refresh(batch)
        return batch

    # ------------------------------------------------------------------
    # Row edits / merge
    # ------------------------------------------------------------------

    def get_batch(self, batch_id: UUID) -> InvoiceImportBatchORM:
        batch = self.session.execute(
            select(InvoiceImportBatchORM)
            .where(InvoiceImportBatchORM.id == batch_id)
            .options(selectinload(InvoiceImportBatchORM.rows))
        ).scalar_one_or_none()
        if batch is None:
            raise NotFoundError(f"Nie znaleziono serii importu {batch_id}.")
        return batch

    def get_batch_by_public_id(self, public_id: str) -> InvoiceImportBatchORM:
        batch = self.session.execute(
            select(InvoiceImportBatchORM)
            .where(InvoiceImportBatchORM.public_id == public_id)
            .options(selectinload(InvoiceImportBatchORM.rows))
        ).scalar_one_or_none()
        if batch is None:
            raise NotFoundError(f"Nie znaleziono serii {public_id}.")
        return batch

    def load_canonical_batch(self, batch_id: UUID) -> InvoiceImportBatchORM:
        """Kanoniczny stan serii: wiersze + świeży, spójny validation_summary."""
        batch = self.get_batch(batch_id)
        # Napraw rozjazd NIP↔nazwa (np. stare serie / resolve bez nadpisania nazwy)
        synced = False
        for row in batch.rows:
            if self._sync_row_buyer_identity(row):
                synced = True
        if batch.status != BATCH_COMMITTED:
            if synced:
                self._flag_potential_duplicates(batch)
            self._refresh_batch_summary(batch)
            self.session.flush()
        elif synced:
            self.session.flush()
        return batch

    def build_batch_response(self, batch: InvoiceImportBatchORM):
        """Serializacja z adresem nabywcy z kartoteki (nie z XLS)."""
        from app.schemas.invoice_batch_import import ImportBatchResponse

        addr_map: dict[str, str] = {}
        for row in batch.rows or []:
            addr = self._buyer_address_line(row.buyer_id)
            if addr:
                addr_map[str(row.id)] = addr
        return ImportBatchResponse.from_orm(batch, row_buyer_addresses=addr_map)

    def list_batches(self, *, limit: int = 50) -> list[InvoiceImportBatchORM]:
        return list(
            self.session.execute(
                select(InvoiceImportBatchORM)
                .order_by(InvoiceImportBatchORM.created_at.desc())
                .limit(limit)
            ).scalars()
        )

    def update_row(
        self,
        batch_id: UUID,
        row_id: UUID,
        patch: dict[str, Any],
        actor: AuthenticatedUser,
    ) -> InvoiceImportBatchORM:
        batch = self.get_batch(batch_id)
        if batch.status == BATCH_COMMITTED:
            raise ConflictError("Seria została już zatwierdzona — edycja zablokowana.")
        row = self.session.get(InvoiceImportRowORM, row_id)
        if row is None or row.batch_id != batch.id:
            raise NotFoundError("Nie znaleziono wiersza importu.")

        for key in (
            "locality",
            "contractor_name",
            "nip",
            "notes",
            "payment_raw",
            "payment_method",
            "included",
        ):
            if key in patch:
                setattr(row, key, patch[key])
        if "nip" in patch:
            row.nip = _normalize_nip(patch.get("nip"))
            row.buyer_id = None
        if "buyer_id" in patch:
            raw_buyer = patch.get("buyer_id")
            if raw_buyer:
                buyer_uuid = raw_buyer if isinstance(raw_buyer, UUID) else UUID(str(raw_buyer))
                contractor = ContractorRepository(self.session).get_by_id(buyer_uuid)
                if contractor is None:
                    raise ValidationError("Nie znaleziono kontrahenta o podanym identyfikatorze.")
                row.buyer_id = contractor.id
                self._sync_row_buyer_identity(row)
            else:
                row.buyer_id = None
        if "quantity" in patch and patch["quantity"] is not None:
            row.quantity = Decimal(str(patch["quantity"]))
        if "amount_paid" in patch:
            row.amount_paid = (
                Decimal(str(patch["amount_paid"]))
                if patch["amount_paid"] is not None
                else None
            )
        if "due_date" in patch:
            raw = patch["due_date"]
            row.due_date = date.fromisoformat(raw) if raw else None

        params = batch.series_params_json
        issue_date = date.fromisoformat(str(params["issue_date"]))
        if "payment_raw" in patch and "due_date" not in patch:
            terms = parse_payment_terms(row.payment_raw, issue_date=issue_date)
            if not terms.needs_input:
                row.payment_method = terms.payment_method
                row.due_date = terms.due_date

        self._recompute_row_amounts(row, batch)
        self._revalidate_row(row, batch)
        if row.nip and not row.buyer_id:
            self._try_resolve_row_contractor(row, actor)
        self._flag_potential_duplicates(batch)
        self._refresh_batch_summary(batch)
        self.session.flush()
        return batch

    def merge_rows(
        self,
        batch_id: UUID,
        row_ids: list[UUID],
        actor: AuthenticatedUser,
        resolution: dict[str, Any] | None = None,
    ) -> InvoiceImportBatchORM:
        """Połącz wiersze w jedną fakturę (wiele pozycji).

        Konflikty NIP / płatności / terminu wymagają świadomego ``resolution``
        z ``confirm=True``. Bez uzgodnienia API zwraca 422 z details.merge_conflict
        — zabezpieczeń nie osłabiamy.

        Zwraca kanoniczny stan serii po operacji.
        """
        batch = self.get_batch(batch_id)
        if batch.status == BATCH_COMMITTED:
            raise ConflictError("Seria zatwierdzona — łączenie zablokowane.")
        if len(row_ids) < 2:
            raise ValidationError("Do połączenia wymagane są co najmniej 2 wiersze.")

        rows = []
        for rid in row_ids:
            row = self.session.get(InvoiceImportRowORM, rid)
            if row is None or row.batch_id != batch.id:
                raise NotFoundError(f"Brak wiersza {rid}.")
            if row.status in (ROW_SKIPPED, ROW_TECHNICAL) or not row.included:
                raise ValidationError(
                    "Nie można łączyć wierszy pominiętych, technicznych ani wykluczonych."
                )
            rows.append(row)

        conflict = self._detect_merge_conflicts(rows)
        confirmed = bool(resolution and resolution.get("confirm"))
        if conflict["has_conflict"] and not confirmed:
            preview = self._merge_preview(rows, resolution)
            raise ValidationError(
                "Wymagane uzgodnienie danych wspólnej faktury przed połączeniem "
                "(NIP, forma płatności lub termin różnią się między wierszami).",
                details={
                    "reason": "merge_conflict",
                    "conflicts": conflict["fields"],
                    "rows": conflict["row_snapshots"],
                    "preview": preview,
                },
            )

        if confirmed:
            # Snapshot PRZED uzgodnieniem — wymagany do wiernego Rozłącz
            for row in rows:
                row.pre_merge_snapshot_json = self._capture_pre_merge_snapshot(row)
            self._apply_merge_resolution(rows, resolution or {}, actor)
            conflict_after = self._detect_merge_conflicts(rows)
            if conflict_after["has_conflict"]:
                raise ValidationError(
                    "Po uzgodnieniu nadal występują konflikty — sprawdź NIP, płatność i termin.",
                    details={
                        "reason": "merge_conflict",
                        "conflicts": conflict_after["fields"],
                        "rows": conflict_after["row_snapshots"],
                    },
                )
            for row in rows:
                if not row.nip and not row.buyer_id:
                    raise ValidationError(
                        "Połączenie wymaga NIP lub kontrahenta wspólnej faktury."
                    )
                if row.payment_method is None or row.due_date is None:
                    raise ValidationError(
                        "Połączenie wymaga formy płatności i terminu wspólnej faktury."
                    )

        # Without conflicts, still require consistent identity
        nips = {(r.nip or "").strip() for r in rows}
        if len(nips) > 1:
            raise ValidationError("Łączenie wymaga tego samego NIP.")
        buyers = {str(r.buyer_id) for r in rows if r.buyer_id}
        if len(buyers) > 1:
            raise ValidationError("Łączenie wymaga tego samego kontrahenta.")
        methods = {r.payment_method for r in rows}
        dues = {r.due_date for r in rows}
        if len(methods) > 1 or len(dues) > 1:
            raise ValidationError(
                "Przed połączeniem ujednolić formę płatności i termin."
            )

        group_id = uuid4()
        # Bez resolution (brak konfliktu) też zapisz snapshot przed scaleniem pól tożsamości
        for row in rows:
            if not row.pre_merge_snapshot_json:
                row.pre_merge_snapshot_json = self._capture_pre_merge_snapshot(row)
            row.merge_group_id = group_id
            self._sync_row_buyer_identity(row)
            # Zawsze pełna rewalidacja po merge — nie tylko needs_input
            self._revalidate_row_after_edit(row, batch)
        self._flag_potential_duplicates(batch)
        self._refresh_batch_summary(batch)
        self.session.flush()
        return batch

    def _detect_merge_conflicts(self, rows: list[InvoiceImportRowORM]) -> dict[str, Any]:
        nips = sorted({(r.nip or "").strip() for r in rows})
        methods = sorted({(r.payment_method or "") for r in rows})
        dues = sorted({(r.due_date.isoformat() if r.due_date else "") for r in rows})
        names = sorted({(r.contractor_name or "").strip() for r in rows if (r.contractor_name or "").strip()})
        fields: dict[str, Any] = {}
        if len(nips) > 1:
            fields["nip"] = nips
        if len(methods) > 1:
            fields["payment_method"] = methods
        if len(dues) > 1:
            fields["due_date"] = dues
        if len(names) > 1:
            fields["contractor_name"] = names
        snapshots = [
            {
                "id": str(r.id),
                "source_row_number": r.source_row_number,
                "locality": r.locality,
                "contractor_name": r.contractor_name,
                "nip": r.nip,
                "quantity": str(r.quantity) if r.quantity is not None else None,
                "excel_gross": str(r.excel_gross) if r.excel_gross is not None else None,
                "computed_gross": str(r.computed_gross) if r.computed_gross is not None else None,
                "amount_paid": str(r.amount_paid) if r.amount_paid is not None else None,
                "payment_method": r.payment_method,
                "due_date": r.due_date.isoformat() if r.due_date else None,
            }
            for r in rows
        ]
        return {"has_conflict": bool(fields), "fields": fields, "row_snapshots": snapshots}

    def _merge_preview(
        self,
        rows: list[InvoiceImportRowORM],
        resolution: dict[str, Any] | None,
    ) -> dict[str, Any]:
        qty = sum((Decimal(str(r.quantity or 0)) for r in rows), Decimal("0"))
        gross = sum((Decimal(str(r.computed_gross or 0)) for r in rows), Decimal("0"))
        paid = sum((Decimal(str(r.amount_paid or 0)) for r in rows), Decimal("0"))
        res = resolution or {}
        return {
            "line_count": len(rows),
            "quantity": str(qty),
            "gross": str(_q2(gross) or 0),
            "amount_paid": str(_q2(paid) or 0),
            "remaining": str(_q2(gross - paid) or 0),
            "nip": res.get("nip"),
            "payment_method": res.get("payment_method"),
            "due_date": (
                res["due_date"].isoformat()
                if hasattr(res.get("due_date"), "isoformat")
                else res.get("due_date")
            ),
            "localities": [r.locality for r in rows if r.locality],
        }

    def _capture_pre_merge_snapshot(self, row: InvoiceImportRowORM) -> dict[str, Any]:
        return {
            "nip": row.nip,
            "contractor_name": row.contractor_name,
            "buyer_id": str(row.buyer_id) if row.buyer_id else None,
            "payment_method": row.payment_method,
            "due_date": row.due_date.isoformat() if row.due_date else None,
            "payment_raw": row.payment_raw,
            "status": row.status,
            "validation_messages": list(row.validation_messages_json or []),
            "included": row.included,
        }

    def _restore_pre_merge_snapshot(self, row: InvoiceImportRowORM) -> None:
        snap = row.pre_merge_snapshot_json or {}
        row.nip = snap.get("nip")
        row.contractor_name = snap.get("contractor_name")
        raw_buyer = snap.get("buyer_id")
        row.buyer_id = UUID(str(raw_buyer)) if raw_buyer else None
        row.payment_method = snap.get("payment_method")
        due = snap.get("due_date")
        row.due_date = date.fromisoformat(due) if due else None
        row.payment_raw = snap.get("payment_raw")
        # Status / messages: przywróć snapshot, potem pełna rewalidacja i dupe scan
        if snap.get("status"):
            row.status = str(snap["status"])
        row.validation_messages_json = list(snap.get("validation_messages") or [])
        if "included" in snap and snap["included"] is not None:
            row.included = bool(snap["included"])
        row.pre_merge_snapshot_json = None
        # Nie nadpisuj przywróconego NIP z buyer_id — tylko uzgodnij nazwę gdy para spójna
        if row.buyer_id:
            bid, cnip, name = self._verified_buyer_identity(buyer_id=row.buyer_id)
            if cnip and row.nip and cnip != row.nip:
                row.buyer_id = None
            elif name and row.buyer_id:
                row.contractor_name = name

    def _verified_buyer_identity(
        self, buyer_id: UUID | None = None, nip: str | None = None, actor: AuthenticatedUser | None = None
    ) -> tuple[UUID | None, str | None, str | None]:
        """Zwraca (buyer_id, nip, display_name) z kartoteki (+ override), nigdy z XLS."""
        repo = ContractorRepository(self.session)
        contractor = None
        if buyer_id is not None:
            contractor = repo.get_by_id(buyer_id)
        elif nip:
            contractor = repo.get_by_nip(nip)
            if contractor is None and self.contractor_service is not None and actor is not None:
                try:
                    result = self.contractor_service.get_by_nip(nip, actor)
                    cid = result.get("id") or result.get("contractor_id")
                    if cid:
                        contractor = repo.get_by_id(UUID(str(cid)))
                    if contractor is None:
                        name = result.get("name")
                        return (
                            UUID(str(cid)) if cid else None,
                            _normalize_nip(result.get("nip") or nip),
                            name,
                        )
                except Exception as exc:  # noqa: BLE001
                    logger.info("buyer identity REGON lookup failed for %s: %s", nip, exc)

        if contractor is None:
            return None, _normalize_nip(nip) if nip else None, None

        name = contractor.name
        if self.contractor_service is not None:
            try:
                # Preferuj nazwę z override (kartoteka efektywna), bez mutacji XLS
                from app.persistence.repositories.contractor_override_repository import (
                    ContractorOverrideRepository,
                )

                ov = ContractorOverrideRepository(self.session).get_active_by_contractor_id(
                    contractor.id
                )
                if ov is not None and ov.name is not None:
                    name = ov.name
            except Exception:  # noqa: BLE001
                pass
        return contractor.id, _normalize_nip(contractor.nip), name

    def _sync_row_buyer_identity(self, row: InvoiceImportRowORM) -> bool:
        """Wymuś NIP+nazwę z buyer_id. Zwraca True gdy coś zmieniono."""
        if not row.buyer_id and not row.nip:
            return False
        buyer_id, nip, name = self._verified_buyer_identity(
            buyer_id=row.buyer_id, nip=row.nip
        )
        changed = False
        if buyer_id and row.buyer_id != buyer_id:
            row.buyer_id = buyer_id
            changed = True
        if nip and row.nip != nip:
            row.nip = nip
            changed = True
        if name and row.contractor_name != name:
            # Zawsze nadpisuj — XLS / stary merge nie może trzymać obcej nazwy przy buyer_id
            row.contractor_name = name
            changed = True
        return changed

    def _buyer_address_line(self, buyer_id: UUID | None) -> str | None:
        if not buyer_id:
            return None
        repo = ContractorRepository(self.session)
        c = repo.get_by_id(buyer_id)
        if c is None:
            return None
        street = " ".join(
            x for x in [(c.street or "").strip(), (c.building_no or "").strip()] if x
        )
        city = " ".join(
            x for x in [(c.postal_code or "").strip(), (c.city or "").strip()] if x
        )
        parts = [p for p in [street, city] if p]
        return ", ".join(parts) if parts else None

    def _apply_merge_resolution(
        self,
        rows: list[InvoiceImportRowORM],
        resolution: dict[str, Any],
        actor: AuthenticatedUser,
    ) -> None:
        """Ujednolić nabywcę / płatność. NIP+nazwa pochodzą z jednego kontrahenta IFG."""
        nip = _normalize_nip(resolution.get("nip"))
        method = resolution.get("payment_method")
        due = resolution.get("due_date")
        if isinstance(due, str) and due:
            due = date.fromisoformat(due)
        buyer_id = resolution.get("buyer_id")
        if buyer_id and not isinstance(buyer_id, UUID):
            buyer_id = UUID(str(buyer_id))

        buyer_id, nip, name = self._verified_buyer_identity(
            buyer_id=buyer_id, nip=nip, actor=actor
        )
        # Free-text FE (contractor_name) jest IGNOROWANE gdy mamy zweryfikowanego nabywcę.
        if buyer_id is None:
            if not nip:
                raise ValidationError(
                    "Uzgodnienie wymaga NIP lub identyfikatora kontrahenta z bazy IFG."
                )
            # Brak kartoteki — nie wolno podszyć nazwy z innego wiersza XLS jako „zweryfikowanej”
            name = None

        for row in rows:
            row.nip = nip
            row.buyer_id = buyer_id
            if name is not None:
                row.contractor_name = name
            elif buyer_id is None:
                # Brak kontrahenta: wyczyść nazwę z obcego wiersza — użytkownik musi dodać w kartotece
                row.contractor_name = None
            if method is not None:
                row.payment_method = method
            if due is not None:
                row.due_date = due
            self._sync_row_buyer_identity(row)

    def _revalidate_row_after_edit(
        self, row: InvoiceImportRowORM, batch: InvoiceImportBatchORM
    ) -> None:
        if row.status in (ROW_SKIPPED, ROW_TECHNICAL):
            return
        self._sync_row_buyer_identity(row)
        msgs: list[str] = []
        if not row.nip and not row.buyer_id:
            msgs.append("Brak NIP nabywcy — wymagane uzupełnienie lub wybór kontrahenta.")
        if row.payment_method is None or row.due_date is None:
            msgs.append("Wymagane uzupełnienie formy płatności i terminu.")
        if (
            row.computed_gross is not None
            and row.excel_gross is not None
            and abs(row.computed_gross - row.excel_gross) > GROSS_TOLERANCE
        ):
            msgs.append(
                f"Rozbieżność brutto: Excel={row.excel_gross} IFG={row.computed_gross}."
            )
            row.status = ROW_AMOUNT_MISMATCH
            row.validation_messages_json = msgs
            return
        if msgs:
            row.status = ROW_NEEDS_INPUT
            row.validation_messages_json = msgs
            return
        if row.buyer_id or row.nip:
            row.status = ROW_READY
            # Zachowaj ewentualne komunikaty akceptacji duplikatu
            prior = [
                m
                for m in (row.validation_messages_json or [])
                if "zaakceptowany przez użytkownika" in m
                or "wystawiono mimo podobieństwa" in m
            ]
            row.validation_messages_json = prior

    def unmerge_rows(
        self, batch_id: UUID, merge_group_id: UUID
    ) -> InvoiceImportBatchORM:
        batch = self.get_batch(batch_id)
        if batch.status == BATCH_COMMITTED:
            raise ConflictError("Seria zatwierdzona.")
        group_rows = [r for r in batch.rows if r.merge_group_id == merge_group_id]
        if not group_rows:
            raise NotFoundError("Nie znaleziono grupy połączenia.")
        missing_snap = [r for r in group_rows if not r.pre_merge_snapshot_json]
        if missing_snap:
            raise ValidationError(
                "Tej grupy nie można wiernie rozłączyć — brak snapshotu sprzed połączenia "
                "(seria sprzed HOTFIX-04). Użyj ponownego importu arkusza albo świadomie "
                "popraw pola ręcznie po usunięciu oznaczenia grupy nie jest dostępne.",
                details={
                    "reason": "missing_pre_merge_snapshot",
                    "row_ids": [str(r.id) for r in missing_snap],
                    "hint": "reimport_or_manual_edit",
                },
            )
        for row in group_rows:
            self._restore_pre_merge_snapshot(row)
            row.merge_group_id = None
            self._revalidate_row_after_edit(row, batch)
        self._flag_potential_duplicates(batch)
        self._refresh_batch_summary(batch)
        self.session.flush()
        return batch

    # ------------------------------------------------------------------
    # Commit
    # ------------------------------------------------------------------

    def commit_batch(self, batch_id: UUID, actor: AuthenticatedUser) -> InvoiceImportBatchORM:
        batch = (
            self.session.execute(
                select(InvoiceImportBatchORM)
                .where(InvoiceImportBatchORM.id == batch_id)
                .with_for_update()
            ).scalar_one_or_none()
        )
        if batch is None:
            # SQLite fallback
            batch = self.get_batch(batch_id)

        if batch.status == BATCH_COMMITTED:
            return batch  # idempotent

        # Re-check identical file already committed (race)
        other = self.session.execute(
            select(InvoiceImportBatchORM).where(
                InvoiceImportBatchORM.file_sha256 == batch.file_sha256,
                InvoiceImportBatchORM.status == BATCH_COMMITTED,
                InvoiceImportBatchORM.id != batch.id,
            )
        ).scalar_one_or_none()
        if other is not None:
            raise ConflictError(
                f"Identyczny plik został już zatwierdzony jako seria {other.public_id}."
            )

        # Re-run duplicate detection + summary before commit (fresh state / plan version)
        self._flag_potential_duplicates(batch)
        self._refresh_batch_summary(batch)
        summary = batch.validation_summary_json or {}
        if not summary.get("can_commit"):
            reasons = list(summary.get("commit_block_reasons") or [])
            if not reasons:
                reasons = ["Seria nie jest gotowa do zatwierdzenia (can_commit=false)."]
            raise ValidationError(
                " ".join(reasons),
                details={
                    "reason": "commit_blocked",
                    "commit_block_reasons": reasons,
                    "counts": summary.get("counts"),
                    "invoice_count": summary.get("invoice_count"),
                },
            )

        sales_rows = [r for r in batch.rows if r.status != ROW_TECHNICAL]
        # Każdy rekord sprzedażowy musi być: ready+included, skipped (FV), lub świadomie wykluczony
        unresolved = [
            r
            for r in sales_rows
            if r.included and r.status in UNRESOLVED_STATUSES
        ]
        if unresolved:
            raise ValidationError(
                f"Nie można zatwierdzić: {len(unresolved)} nierozwiązanych rekordów "
                f"(wymagana poprawa, akceptacja duplikatu lub świadome wykluczenie). "
                f"Ciche pomijanie nierozwiązanych rekordów jest zabronione.",
                details={
                    "reason": "unresolved_rows",
                    "count": len(unresolved),
                    "row_ids": [str(r.id) for r in unresolved],
                    "statuses": sorted({r.status for r in unresolved}),
                },
            )
        # included sales rows must all be ready (skipped/technical never included)
        stray = [
            r
            for r in sales_rows
            if r.included and r.status not in (ROW_READY, ROW_SKIPPED)
        ]
        if stray:
            raise ValidationError(
                f"Nie można zatwierdzić: {len(stray)} rekordów ma niedozwolony status przy include=true.",
                details={"reason": "invalid_included_status", "count": len(stray)},
            )

        ready_rows = [r for r in sales_rows if r.included and r.status == ROW_READY]
        if not ready_rows:
            raise ValidationError("Brak wierszy gotowych do wystawienia.")

        params = batch.series_params_json
        warehouse_item = self._load_warehouse_item(UUID(str(params["warehouse_item_id"])))
        issue_date = date.fromisoformat(str(params["issue_date"]))
        sale_date = date.fromisoformat(str(params["sale_date"]))
        unit_price = Decimal(str(params["unit_price"]))
        vat_rate = Decimal(str(params["vat_rate"]))
        price_mode = str(params.get("price_mode") or "gross")
        unit = str(params.get("unit") or warehouse_item.unit or "szt")
        product_name = warehouse_item.name

        # Group by merge_group_id (None → singleton)
        groups: dict[str, list[InvoiceImportRowORM]] = {}
        for row in ready_rows:
            key = str(row.merge_group_id) if row.merge_group_id else f"single:{row.id}"
            groups.setdefault(key, []).append(row)

        created_ids: list[str] = []
        try:
            for _key, group_rows in groups.items():
                group_rows.sort(key=lambda r: r.source_row_number)
                primary = group_rows[0]
                if not primary.buyer_id:
                    raise ValidationError(
                        f"Wiersz {primary.source_row_number}: brak kontrahenta (buyer_id)."
                    )
                items = []
                for idx, row in enumerate(group_rows, start=1):
                    qty = Decimal(str(row.quantity or 0))
                    if qty <= 0:
                        raise ValidationError(
                            f"Wiersz {row.source_row_number}: ilość musi być > 0."
                        )
                    line_name = product_name
                    if row.locality:
                        line_name = f"{product_name} — {row.locality}"
                    item: dict[str, Any] = {
                        "name": line_name,
                        "quantity": qty,
                        "unit": unit,
                        "vat_rate": vat_rate,
                        "price_mode": price_mode,
                        "isbn": warehouse_item.isbn,
                        "sort_order": idx,
                    }
                    if price_mode == "gross":
                        item["unit_price_net"] = Decimal("0")
                        item["unit_price_gross"] = unit_price
                    else:
                        item["unit_price_net"] = unit_price
                        item["unit_price_gross"] = None
                    items.append(item)

                amount_paid = sum(
                    (Decimal(str(r.amount_paid or 0)) for r in group_rows),
                    Decimal("0"),
                )
                if amount_paid < 0:
                    raise ValidationError("Wpłata nie może być ujemna.")

                create_payload = {
                    "buyer_id": primary.buyer_id,
                    "issue_date": issue_date,
                    "sale_date": sale_date,
                    "due_date": primary.due_date,
                    "payment_method": primary.payment_method or "cash",
                    "currency": "PLN",
                    "direction": "sale",
                    "items": items,
                }
                invoice = self.invoice_service.create_invoice(create_payload, actor)
                orm = self.session.get(InvoiceORM, invoice.id)
                if orm is not None:
                    orm.import_batch_id = batch.id
                if (
                    self.payment_service is not None
                    and amount_paid > 0
                ):
                    self.payment_service.record_invoice_initial_payment(
                        invoice_id=invoice.id,
                        amount=amount_paid,
                        actor=actor,
                    )
                for row in group_rows:
                    row.invoice_id = invoice.id
                    row.status = ROW_READY
                created_ids.append(str(invoice.id))

            batch.status = BATCH_COMMITTED
            batch.committed_at = datetime.now(UTC)
            batch.commit_summary_json = {
                "invoice_count": len(created_ids),
                "invoice_ids": created_ids,
                "ksef_transmissions_initiated": 0,
            }
            self._refresh_batch_summary(batch)
            self.session.flush()
            return batch
        except Exception:
            batch.status = BATCH_FAILED
            self.session.flush()
            raise

    def acknowledge_duplicate(
        self, batch_id: UUID, row_id: UUID
    ) -> InvoiceImportBatchORM:
        """Świadome wystawienie mimo podobieństwa — dla całej grupy merge."""
        batch = self.get_batch(batch_id)
        row = self.session.get(InvoiceImportRowORM, row_id)
        if row is None or row.batch_id != batch.id:
            raise NotFoundError("Nie znaleziono wiersza.")
        targets = [row]
        if row.merge_group_id:
            targets = [
                r
                for r in batch.rows
                if r.merge_group_id == row.merge_group_id and r.included
            ]
            # Nie pozwól na częściowe zatwierdzenie grupy
            if any(r.status == ROW_POTENTIAL_DUPLICATE for r in targets):
                targets = [
                    r for r in targets if r.status == ROW_POTENTIAL_DUPLICATE
                ] or targets
        for target in targets:
            if target.status != ROW_POTENTIAL_DUPLICATE:
                continue
            target.status = ROW_READY
            msgs = [
                m
                for m in (target.validation_messages_json or [])
                if "Potencjalny duplikat" not in m and "Podobieństwo" not in m
            ]
            msgs.append("Podobieństwo zaakceptowane — wystawiono mimo podobieństwa.")
            target.validation_messages_json = msgs
            self._revalidate_row_after_edit(target, batch)
        self._refresh_batch_summary(batch)
        self.session.flush()
        return batch

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _new_public_id(self) -> str:
        stamp = datetime.now(UTC).strftime("%Y%m%d")
        return f"IB-{stamp}-{uuid4().hex[:8].upper()}"

    def _validate_series_params(self, params: dict[str, Any]) -> None:
        required = (
            "warehouse_item_id",
            "unit_price",
            "vat_rate",
            "price_mode",
            "issue_date",
            "sale_date",
        )
        missing = [k for k in required if not params.get(k) and params.get(k) != 0]
        if missing:
            raise ValidationError(f"Brak parametrów serii: {', '.join(missing)}.")
        if str(params.get("price_mode")) not in ("net", "gross"):
            raise ValidationError("price_mode musi być 'net' lub 'gross'.")
        if Decimal(str(params["unit_price"])) <= 0:
            raise ValidationError("Cena jednostkowa musi być > 0.")

    def _load_warehouse_item(self, item_id: UUID) -> WarehouseItemORM:
        item = self.session.get(WarehouseItemORM, item_id)
        if item is None:
            raise NotFoundError(f"Nie znaleziono towaru {item_id}.")
        return item

    def _build_row(
        self,
        *,
        batch_id: UUID,
        mapped: dict[str, Any],
        issue_date: date,
        unit_price: Decimal,
        vat_rate: Decimal,
        price_mode: str,
        product_name: str,
        unit: str,
    ) -> InvoiceImportRowORM:
        source_row = int(mapped.get("_source_row") or 0)
        fv_mark = mapped.get("fv_mark")
        quantity = to_decimal(mapped.get("quantity"))
        excel_gross = to_decimal(mapped.get("excel_gross"))
        amount_paid = to_decimal(mapped.get("amount_paid"))
        excel_balance = to_decimal(mapped.get("excel_balance"))
        nip = _normalize_nip(mapped.get("nip"))
        contractor_name = (
            str(mapped.get("contractor_name")).strip()
            if mapped.get("contractor_name") is not None
            else None
        ) or None
        locality = (
            str(mapped.get("locality")).strip()
            if mapped.get("locality") is not None
            else None
        ) or None
        notes = (
            str(mapped.get("notes")).strip()
            if mapped.get("notes") is not None
            else None
        ) or None
        payment_raw = mapped.get("payment_raw")

        row = InvoiceImportRowORM(
            id=uuid4(),
            batch_id=batch_id,
            source_row_number=source_row,
            status=ROW_READY,
            included=True,
            locality=locality,
            contractor_name=contractor_name,
            nip=nip,
            quantity=quantity,
            excel_gross=excel_gross,
            amount_paid=amount_paid if amount_paid is not None else Decimal("0"),
            excel_balance=excel_balance,
            payment_raw=str(payment_raw).strip() if payment_raw is not None else None,
            notes=notes,
            fv_mark=str(fv_mark).strip() if fv_mark is not None else None,
            raw_json={k: (str(v) if isinstance(v, (date, datetime, Decimal)) else v) for k, v in mapped.items()},
            validation_messages_json=[],
        )

        if looks_like_summary_row(mapped):
            row.status = ROW_TECHNICAL
            row.included = False
            row.validation_messages_json = [
                "Wiersz techniczny arkusza (podsumowanie / pusty) — nie jest rekordem sprzedaży."
            ]
            return row

        if is_skip_fv_mark(fv_mark):
            row.status = ROW_SKIPPED
            row.included = False
            row.validation_messages_json = [
                "Rekord sprzedaży niewymagający faktury (oznaczenie FV w arkuszu)."
            ]
            return row

        terms = parse_payment_terms(payment_raw, issue_date=issue_date)
        row.payment_method = terms.payment_method
        row.due_date = terms.due_date

        self._recompute_row_amounts_values(
            row, unit_price=unit_price, vat_rate=vat_rate, price_mode=price_mode
        )
        messages: list[str] = []
        if terms.needs_input:
            row.status = ROW_NEEDS_INPUT
            messages.append(terms.message or "Wymagane uzupełnienie terminu.")
        if quantity is None or quantity <= 0:
            row.status = ROW_ERROR
            messages.append("Brak lub nieprawidłowa ilość.")
        if amount_paid is not None and amount_paid < 0:
            row.status = ROW_ERROR
            messages.append("Wpłata ujemna.")
        if not nip and not contractor_name:
            row.status = ROW_NEEDS_INPUT
            messages.append("Brak NIP i nazwy kontrahenta.")
        if (
            row.computed_gross is not None
            and excel_gross is not None
            and abs(row.computed_gross - excel_gross) > GROSS_TOLERANCE
        ):
            if row.status == ROW_READY:
                row.status = ROW_AMOUNT_MISMATCH
            messages.append(
                f"Rozbieżność brutto: Excel={excel_gross} IFG={row.computed_gross}."
            )
        if terms.payment_method is None and not terms.needs_input:
            row.payment_method = "cash"
        row.validation_messages_json = messages
        return row

    def _recompute_row_amounts_values(
        self,
        row: InvoiceImportRowORM,
        *,
        unit_price: Decimal,
        vat_rate: Decimal,
        price_mode: str,
    ) -> None:
        qty = Decimal(str(row.quantity or 0))
        if qty <= 0:
            row.computed_net = None
            row.computed_vat = None
            row.computed_gross = None
            return
        item_dict: dict[str, Any] = {
            "name": "tmp",
            "quantity": qty,
            "unit": "szt",
            "vat_rate": vat_rate,
            "price_mode": price_mode,
        }
        if price_mode == "gross":
            item_dict["unit_price_net"] = Decimal("0")
            item_dict["unit_price_gross"] = unit_price
        else:
            item_dict["unit_price_net"] = unit_price
        items = InvoiceTotalsCalculator.build_items([item_dict])
        net, vat, gross = InvoiceTotalsCalculator.calculate_totals(items)
        row.computed_net = _q2(net)
        row.computed_vat = _q2(vat)
        row.computed_gross = _q2(gross)

    def _recompute_row_amounts(
        self, row: InvoiceImportRowORM, batch: InvoiceImportBatchORM
    ) -> None:
        params = batch.series_params_json
        self._recompute_row_amounts_values(
            row,
            unit_price=Decimal(str(params["unit_price"])),
            vat_rate=Decimal(str(params["vat_rate"])),
            price_mode=str(params.get("price_mode") or "gross"),
        )

    def _revalidate_row(
        self, row: InvoiceImportRowORM, batch: InvoiceImportBatchORM
    ) -> None:
        if row.status in (ROW_SKIPPED, ROW_TECHNICAL) or not row.included:
            return
        messages: list[str] = []
        params = batch.series_params_json
        issue_date = date.fromisoformat(str(params["issue_date"]))
        if row.quantity is None or row.quantity <= 0:
            row.status = ROW_ERROR
            messages.append("Brak lub nieprawidłowa ilość.")
        elif row.amount_paid is not None and row.amount_paid < 0:
            row.status = ROW_ERROR
            messages.append("Wpłata ujemna.")
        elif not row.nip and not row.contractor_name:
            row.status = ROW_NEEDS_INPUT
            messages.append("Brak NIP i nazwy kontrahenta.")
        elif row.due_date is None or row.payment_method is None:
            # try re-parse
            terms = parse_payment_terms(row.payment_raw, issue_date=issue_date)
            if terms.needs_input or terms.due_date is None or terms.payment_method is None:
                row.status = ROW_NEEDS_INPUT
                messages.append(terms.message or "Uzupełnij termin i formę płatności.")
            else:
                row.payment_method = terms.payment_method
                row.due_date = terms.due_date
                row.status = ROW_READY
        else:
            row.status = ROW_READY

        if (
            row.computed_gross is not None
            and row.excel_gross is not None
            and abs(row.computed_gross - row.excel_gross) > GROSS_TOLERANCE
        ):
            row.status = ROW_AMOUNT_MISMATCH
            messages.append(
                f"Rozbieżność brutto: Excel={row.excel_gross} IFG={row.computed_gross}."
            )
        if not row.buyer_id and row.nip:
            if row.status == ROW_READY:
                row.status = ROW_NEEDS_INPUT
            messages.append("Kontrahent nierozwiązany — REGON/ręcznie.")
        row.validation_messages_json = messages

    def _resolve_contractors_for_batch(
        self, batch: InvoiceImportBatchORM, actor: AuthenticatedUser
    ) -> None:
        rows = list(
            self.session.execute(
                select(InvoiceImportRowORM).where(
                    InvoiceImportRowORM.batch_id == batch.id
                )
            ).scalars()
        )
        for row in rows:
            if row.status == ROW_SKIPPED or not row.included:
                continue
            self._try_resolve_row_contractor(row, actor)

    def _try_resolve_row_contractor(
        self, row: InvoiceImportRowORM, actor: AuthenticatedUser
    ) -> None:
        if not row.nip:
            msgs = list(row.validation_messages_json or [])
            if row.contractor_name:
                if row.status == ROW_READY:
                    row.status = ROW_NEEDS_INPUT
                msgs.append("Brak NIP — dodaj kontrahenta ręcznie lub uzupełnij NIP.")
                row.validation_messages_json = msgs
            return

        # 1) Local DB only (no REGON side-effects inside import transaction)
        from app.persistence.repositories.contractor_repository import ContractorRepository

        local = ContractorRepository(self.session).get_by_nip(row.nip)
        if local is not None:
            row.buyer_id = local.id
            # Zawsze synchronizuj nazwę z kartoteki — nie zostawiaj nazwy z XLS
            self._sync_row_buyer_identity(row)
            return

        if self.contractor_service is None:
            msgs = list(row.validation_messages_json or [])
            msgs.append(f"Brak kontrahenta lokalnie dla NIP {row.nip}.")
            row.validation_messages_json = msgs
            if row.status == ROW_READY:
                row.status = ROW_NEEDS_INPUT
            return

        # 2) Controlled REGON (sequential; failures leave row editable)
        try:
            result = self.contractor_service.get_by_nip(row.nip, actor)
            buyer_id = result.get("id") or result.get("contractor_id")
            if buyer_id:
                row.buyer_id = UUID(str(buyer_id))
                # Nadpisz nazwę efektywną z odpowiedzi (z override), nie z XLS
                if result.get("name"):
                    row.contractor_name = result.get("name")
                self._sync_row_buyer_identity(row)
                return
        except Exception as exc:  # noqa: BLE001 — keep row editable
            logger.info("REGON/local lookup failed for NIP %s: %s", row.nip, exc)

        msgs = list(row.validation_messages_json or [])
        msgs.append(
            f"Nie znaleziono kontrahenta dla NIP {row.nip} — REGON/ręcznie."
        )
        row.validation_messages_json = msgs
        if row.status == ROW_READY:
            row.status = ROW_NEEDS_INPUT

    def _flag_potential_duplicates(self, batch: InvoiceImportBatchORM) -> None:
        """Wykryj podobieństwo do faktur spoza importera — niezależnie od daty.

        Kryteria (łącznie, nie wystarczy sam NIP+towar):
        NIP + ilość pozycji + cena jednostkowa + rozpoznawalny towar.
        Uwzględnia faktury wielopozycyjne (dopasowanie per pozycja).
        Wymaga świadomej akceptacji lub wykluczenia.
        """
        params = batch.series_params_json
        unit_price = Decimal(str(params["unit_price"]))
        price_mode = str(params.get("price_mode") or "gross")
        warehouse_item = self._load_warehouse_item(UUID(str(params["warehouse_item_id"])))
        product_token = (warehouse_item.name or "").casefold().strip()
        product_isbn = (warehouse_item.isbn or "").strip() or None

        stmt = (
            select(InvoiceORM)
            .options(selectinload(InvoiceORM.items))
            .where(
                InvoiceORM.direction == "sale",
                or_(
                    InvoiceORM.import_batch_id.is_(None),
                    InvoiceORM.import_batch_id != batch.id,
                ),
            )
            .limit(DUPLICATE_CANDIDATE_LIMIT)
        )
        candidates = list(self.session.execute(stmt).scalars())

        for row in batch.rows:
            if row.status in (ROW_SKIPPED, ROW_TECHNICAL, ROW_ERROR) or not row.included:
                continue
            prior_msgs = list(row.validation_messages_json or [])
            if any(
                "zaakceptowany przez użytkownika" in m
                or "wystawiono mimo podobieństwa" in m
                for m in prior_msgs
            ):
                continue
            if not row.nip or row.quantity is None:
                continue
            row_nip = str(row.nip).replace("-", "").strip()
            row_qty = Decimal(str(row.quantity))
            matched = None
            for inv in candidates:
                nip = str((inv.buyer_snapshot_json or {}).get("nip") or "").replace("-", "")
                if nip != row_nip:
                    continue
                if not inv.items:
                    continue
                for item in inv.items:
                    if abs(Decimal(str(item.quantity)) - row_qty) > Decimal("0.0001"):
                        continue
                    price_ok = False
                    if price_mode == "gross" and item.unit_price_gross is not None:
                        price_ok = abs(Decimal(str(item.unit_price_gross)) - unit_price) <= Decimal("0.01")
                    elif item.unit_price_net is not None:
                        price_ok = abs(Decimal(str(item.unit_price_net)) - unit_price) <= Decimal("0.01")
                    if not price_ok:
                        continue
                    item_name = str(item.name or "").casefold()
                    base_name = product_token.split("—")[0].strip() if product_token else ""
                    base_ok = (
                        (product_isbn and getattr(item, "isbn", None) == product_isbn)
                        or (base_name and base_name in item_name)
                        or (product_token and product_token in item_name)
                    )
                    if not base_ok:
                        continue
                    matched = inv
                    break
                if matched is not None:
                    break
            if matched is None:
                continue
            totals = matched.totals_json or {}
            gross = totals.get("gross") or totals.get("brutto")
            if gross is None:
                try:
                    gross = sum(
                        (Decimal(str(i.gross_amount or 0)) for i in (matched.items or [])),
                        Decimal("0"),
                    )
                except Exception:  # noqa: BLE001
                    gross = "—"
            ksef = matched.status or "—"
            msg = (
                f"Potencjalny duplikat: faktura {matched.number_local or matched.id} "
                f"z dnia {matched.issue_date}, kwota {gross}, "
                f"status KSeF/IFG: {ksef}. Wymagane świadome rozstrzygnięcie."
            )
            if row.status in (
                ROW_READY,
                ROW_NEEDS_INPUT,
                ROW_POTENTIAL_DUPLICATE,
                ROW_AMOUNT_MISMATCH,
            ):
                prior = list(row.validation_messages_json or [])
                msgs = [
                    m
                    for m in prior
                    if "Potencjalny duplikat" not in m and "Podobieństwo" not in m
                ]
                msgs.append(msg)
                row.status = ROW_POTENTIAL_DUPLICATE
                row.validation_messages_json = msgs

    def _refresh_batch_summary(self, batch: InvoiceImportBatchORM) -> None:
        rows = list(batch.rows)
        technical = [r for r in rows if r.status == ROW_TECHNICAL]
        sales = [r for r in rows if r.status != ROW_TECHNICAL]
        no_invoice = [r for r in sales if r.status == ROW_SKIPPED]
        excluded = [
            r
            for r in sales
            if (not r.included) and r.status not in (ROW_SKIPPED, ROW_TECHNICAL)
        ]
        unresolved = [
            r for r in sales if r.included and r.status in UNRESOLVED_STATUSES
        ]
        counts = {
            # total = rekordy sprzedażowe (bez technicznych)
            "total": len(sales),
            "ready": sum(1 for r in sales if r.status == ROW_READY and r.included),
            "needs_input": sum(1 for r in sales if r.status == ROW_NEEDS_INPUT and r.included),
            "amount_mismatch": sum(
                1 for r in sales if r.status == ROW_AMOUNT_MISMATCH and r.included
            ),
            "potential_duplicate": sum(
                1 for r in sales if r.status == ROW_POTENTIAL_DUPLICATE and r.included
            ),
            "error": sum(1 for r in sales if r.status == ROW_ERROR and r.included),
            "no_invoice_needed": len(no_invoice),
            "excluded": len(excluded),
            "technical": len(technical),
            "unresolved": len(unresolved),
            # legacy alias: skipped = no_invoice + excluded (nie technical)
            "skipped": len(no_invoice) + len(excluded),
        }
        # Rozłączne kategorie sprzedażowe — suma MUSI = total
        accounted = (
            counts["ready"]
            + counts["needs_input"]
            + counts["amount_mismatch"]
            + counts["potential_duplicate"]
            + counts["error"]
            + counts["no_invoice_needed"]
            + counts["excluded"]
        )
        counts["accounted"] = accounted
        counts["partition_ok"] = accounted == counts["total"]
        if not counts["partition_ok"]:
            logger.error(
                "Batch %s counter partition broken: total=%s accounted=%s counts=%s",
                batch.public_id,
                counts["total"],
                accounted,
                counts,
            )

        included = [r for r in sales if r.included and r.status == ROW_READY]
        qty = sum((Decimal(str(r.quantity or 0)) for r in included), Decimal("0"))
        net = sum((Decimal(str(r.computed_net or 0)) for r in included), Decimal("0"))
        vat = sum((Decimal(str(r.computed_vat or 0)) for r in included), Decimal("0"))
        gross = sum((Decimal(str(r.computed_gross or 0)) for r in included), Decimal("0"))
        paid = sum((Decimal(str(r.amount_paid or 0)) for r in included), Decimal("0"))
        line_count = len(included)
        group_map: dict[str, list[InvoiceImportRowORM]] = {}
        singles = 0
        for r in included:
            if r.merge_group_id:
                group_map.setdefault(str(r.merge_group_id), []).append(r)
            else:
                singles += 1
        invoice_count = len(group_map) + singles
        plan_groups = []
        for gid, grows in group_map.items():
            g_qty = sum((Decimal(str(x.quantity or 0)) for x in grows), Decimal("0"))
            g_gross = sum((Decimal(str(x.computed_gross or 0)) for x in grows), Decimal("0"))
            g_paid = sum((Decimal(str(x.amount_paid or 0)) for x in grows), Decimal("0"))
            primary = grows[0]
            plan_groups.append(
                {
                    "merge_group_id": gid,
                    "line_count": len(grows),
                    "quantity": str(g_qty),
                    "gross": str(_q2(g_gross) or 0),
                    "amount_paid": str(_q2(g_paid) or 0),
                    "remaining": str(_q2(g_gross - g_paid) or 0),
                    "nip": primary.nip,
                    "contractor_name": primary.contractor_name,
                    "buyer_id": str(primary.buyer_id) if primary.buyer_id else None,
                    "payment_method": primary.payment_method,
                    "due_date": primary.due_date.isoformat() if primary.due_date else None,
                    "localities": [x.locality for x in grows if x.locality],
                    "row_ids": [str(x.id) for x in grows],
                }
            )

        block_reasons: list[str] = []
        if counts["unresolved"] > 0:
            parts = []
            if counts["needs_input"]:
                parts.append(f"{counts['needs_input']} do uzupełnienia")
            if counts["amount_mismatch"]:
                parts.append(f"{counts['amount_mismatch']} z rozbieżnością kwot")
            if counts["potential_duplicate"]:
                parts.append(f"{counts['potential_duplicate']} potencjalnych duplikatów")
            if counts["error"]:
                parts.append(f"{counts['error']} z błędem")
            block_reasons.append(
                f"Nierozwiązane rekordy ({counts['unresolved']}): " + ", ".join(parts)
            )
        if counts["ready"] == 0:
            block_reasons.append("Brak rekordów gotowych do wystawienia faktury.")
        if not counts["partition_ok"]:
            block_reasons.append(
                f"Niespójne liczniki (suma kategorii {accounted} ≠ sprzedażowe {counts['total']})."
            )
        missing_buyer = [
            r
            for r in included
            if not r.buyer_id
        ]
        if missing_buyer:
            block_reasons.append(
                f"{len(missing_buyer)} gotowych rekordów bez buyer_id — "
                "uzupełnij kontrahenta w bazie IFG."
            )

        can_commit = (
            counts["ready"] > 0
            and counts["unresolved"] == 0
            and counts["partition_ok"]
            and not missing_buyer
        )

        batch.validation_summary_json = {
            "counts": counts,
            "totals": {
                "quantity": str(qty),
                "net": str(_q2(net) or 0),
                "vat": str(_q2(vat) or 0),
                "gross": str(_q2(gross) or 0),
                "amount_paid": str(_q2(paid) or 0),
                "remaining": str(_q2(gross - paid) or 0),
                "line_count": line_count,
            },
            "plan": {
                "invoice_count": invoice_count,
                "line_count": line_count,
                "merge_groups": plan_groups,
                "singleton_count": singles,
            },
            "invoice_estimate": invoice_count,
            "invoice_count": invoice_count,
            "can_commit": can_commit,
            "commit_block_reasons": block_reasons,
        }
        if batch.status != BATCH_COMMITTED:
            if can_commit:
                batch.status = BATCH_READY
            else:
                batch.status = BATCH_DRAFT
