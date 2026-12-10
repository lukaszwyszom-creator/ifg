from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class SeriesParams(BaseModel):
    warehouse_item_id: UUID
    unit: str | None = None
    unit_price: Decimal = Field(gt=0)
    price_mode: str = Field(pattern="^(net|gross)$")
    vat_rate: Decimal
    issue_date: date
    sale_date: date


class ColumnMapUpdate(BaseModel):
    column_map: dict[str, str]
    name: str | None = None
    make_default: bool = False
    profile_id: UUID | None = None


class RowPatchRequest(BaseModel):
    locality: str | None = None
    contractor_name: str | None = None
    nip: str | None = None
    buyer_id: UUID | None = None
    quantity: Decimal | None = None
    amount_paid: Decimal | None = None
    payment_raw: str | None = None
    payment_method: str | None = None
    due_date: date | None = None
    notes: str | None = None
    included: bool | None = None


class MergeResolution(BaseModel):
    """Świadome uzgodnienie konfliktów przed połączeniem wierszy."""

    confirm: bool = False
    nip: str | None = None
    contractor_name: str | None = None
    buyer_id: UUID | None = None
    payment_method: str | None = Field(default=None, pattern="^(cash|transfer)$")
    due_date: date | None = None


class MergeRowsRequest(BaseModel):
    row_ids: list[UUID] = Field(min_length=2)
    resolution: MergeResolution | None = None


class ImportRowResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source_row_number: int
    status: str
    included: bool
    merge_group_id: UUID | None = None
    locality: str | None = None
    contractor_name: str | None = None
    nip: str | None = None
    quantity: Decimal | None = None
    excel_gross: Decimal | None = None
    computed_gross: Decimal | None = None
    computed_net: Decimal | None = None
    computed_vat: Decimal | None = None
    payment_raw: str | None = None
    payment_method: str | None = None
    due_date: date | None = None
    amount_paid: Decimal | None = None
    excel_balance: Decimal | None = None
    notes: str | None = None
    fv_mark: str | None = None
    buyer_id: UUID | None = None
    invoice_id: UUID | None = None
    validation_messages: list[str] = Field(default_factory=list)
    has_pre_merge_snapshot: bool = False
    buyer_address: str | None = None

    @classmethod
    def from_orm_row(cls, row: Any, *, buyer_address: str | None = None) -> ImportRowResponse:
        return cls(
            id=row.id,
            source_row_number=row.source_row_number,
            status=row.status,
            included=row.included,
            merge_group_id=row.merge_group_id,
            locality=row.locality,
            contractor_name=row.contractor_name,
            nip=row.nip,
            quantity=row.quantity,
            excel_gross=row.excel_gross,
            computed_gross=row.computed_gross,
            computed_net=row.computed_net,
            computed_vat=row.computed_vat,
            payment_raw=row.payment_raw,
            payment_method=row.payment_method,
            due_date=row.due_date,
            amount_paid=row.amount_paid,
            excel_balance=row.excel_balance,
            notes=row.notes,
            fv_mark=row.fv_mark,
            buyer_id=row.buyer_id,
            invoice_id=row.invoice_id,
            validation_messages=list(row.validation_messages_json or []),
            has_pre_merge_snapshot=bool(row.pre_merge_snapshot_json),
            buyer_address=buyer_address,
        )


class ImportBatchResponse(BaseModel):
    id: UUID
    public_id: str
    status: str
    filename: str
    file_sha256: str
    sheet_name: str | None = None
    detected_format: str
    column_map: dict[str, str]
    series_params: dict[str, Any]
    validation_summary: dict[str, Any] | None = None
    commit_summary: dict[str, Any] | None = None
    created_at: datetime
    committed_at: datetime | None = None
    rows: list[ImportRowResponse] = Field(default_factory=list)

    @classmethod
    def from_orm(
        cls,
        batch: Any,
        *,
        include_rows: bool = True,
        row_buyer_addresses: dict[str, str] | None = None,
    ) -> ImportBatchResponse:
        rows = []
        if include_rows:
            addr_map = row_buyer_addresses or {}
            rows = [
                ImportRowResponse.from_orm_row(
                    r, buyer_address=addr_map.get(str(r.id))
                )
                for r in (batch.rows or [])
            ]
        return cls(
            id=batch.id,
            public_id=batch.public_id,
            status=batch.status,
            filename=batch.filename,
            file_sha256=batch.file_sha256,
            sheet_name=batch.sheet_name,
            detected_format=batch.detected_format,
            column_map=dict(batch.column_map_json or {}),
            series_params=dict(batch.series_params_json or {}),
            validation_summary=batch.validation_summary_json,
            commit_summary=batch.commit_summary_json,
            created_at=batch.created_at,
            committed_at=batch.committed_at,
            rows=rows,
        )


class ImportBatchListItem(BaseModel):
    id: UUID
    public_id: str
    status: str
    filename: str
    created_at: datetime
    committed_at: datetime | None = None
    series_params: dict[str, Any]
    validation_summary: dict[str, Any] | None = None
    commit_summary: dict[str, Any] | None = None
    invoice_count: int = 0


class ImportProfileResponse(BaseModel):
    id: UUID
    name: str
    is_default: bool
    column_map: dict[str, str]
