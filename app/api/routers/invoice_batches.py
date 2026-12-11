"""API: seryjne wystawianie faktur sprzedaży z XLS/XLSX."""

from __future__ import annotations

import json
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import (
    get_current_user,
    get_db_session,
    get_invoice_batch_import_service,
)
from app.core.exceptions import GoneError, ValidationError
from app.core.security import AuthenticatedUser
from app.schemas.invoice_batch_import import (
    ColumnMapUpdate,
    ImportBatchListItem,
    ImportBatchResponse,
    ImportProfileResponse,
    MergeRowsRequest,
    RowPatchRequest,
    SeriesParams,
)
from app.services.batch_import.batch_import_service import BatchImportService
from app.services.batch_import.excel_reader import MAX_FILE_BYTES

router = APIRouter(prefix="/invoice-batches", tags=["invoice-batches"])


@router.get("/profiles", response_model=list[ImportProfileResponse])
def list_profiles(
    service: Annotated[BatchImportService, Depends(get_invoice_batch_import_service)],
    _: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> list[ImportProfileResponse]:
    return [
        ImportProfileResponse(
            id=p.id,
            name=p.name,
            is_default=p.is_default,
            column_map=dict(p.column_map_json or {}),
        )
        for p in service.list_profiles()
    ]


@router.put("/profiles", response_model=ImportProfileResponse)
def save_profile(
    body: ColumnMapUpdate,
    service: Annotated[BatchImportService, Depends(get_invoice_batch_import_service)],
    _: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> ImportProfileResponse:
    profile = service.save_profile(
        name=body.name or "Profil importu",
        column_map=body.column_map,
        make_default=body.make_default,
        profile_id=body.profile_id,
    )
    return ImportProfileResponse(
        id=profile.id,
        name=profile.name,
        is_default=profile.is_default,
        column_map=dict(profile.column_map_json or {}),
    )


@router.post("/inspect")
async def inspect_workbook(
    service: Annotated[BatchImportService, Depends(get_invoice_batch_import_service)],
    _: Annotated[AuthenticatedUser, Depends(get_current_user)],
    file: UploadFile = File(...),
) -> dict[str, Any]:
    payload = await file.read()
    if len(payload) > MAX_FILE_BYTES:
        raise ValidationError("Plik przekracza limit 5 MB.")
    return service.inspect_file(payload)


@router.post("", response_model=ImportBatchResponse)
async def create_batch(
    service: Annotated[BatchImportService, Depends(get_invoice_batch_import_service)],
    actor: Annotated[AuthenticatedUser, Depends(get_current_user)],
    file: UploadFile = File(...),
    series_params_json: str = Form(...),
    sheet_name: str | None = Form(default=None),
    column_map_json: str | None = Form(default=None),
    profile_id: str | None = Form(default=None),
) -> ImportBatchResponse:
    payload = await file.read()
    if len(payload) > MAX_FILE_BYTES:
        raise ValidationError("Plik przekracza limit 5 MB.")
    try:
        params_raw = json.loads(series_params_json)
        series = SeriesParams.model_validate(params_raw)
    except Exception as exc:  # noqa: BLE001
        raise ValidationError(f"Nieprawidłowe series_params: {exc}") from exc
    column_map = None
    if column_map_json:
        try:
            column_map = json.loads(column_map_json)
        except json.JSONDecodeError as exc:
            raise ValidationError("Nieprawidłowy column_map_json.") from exc
    pid = UUID(profile_id) if profile_id else None
    batch = service.create_batch_from_upload(
        payload=payload,
        filename=file.filename or "import.xlsx",
        actor=actor,
        series_params=series.model_dump(mode="json"),
        sheet_name=sheet_name,
        column_map=column_map,
        profile_id=pid,
    )
    return service.build_batch_response(batch)


@router.get("", response_model=list[ImportBatchListItem])
def list_batches(
    service: Annotated[BatchImportService, Depends(get_invoice_batch_import_service)],
    _: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> list[ImportBatchListItem]:
    items: list[ImportBatchListItem] = []
    for b in service.list_batches():
        inv_count = 0
        if b.commit_summary_json:
            inv_count = int(b.commit_summary_json.get("invoice_count") or 0)
        items.append(
            ImportBatchListItem(
                id=b.id,
                public_id=b.public_id,
                status=b.status,
                filename=b.filename,
                created_at=b.created_at,
                committed_at=b.committed_at,
                series_params=dict(b.series_params_json or {}),
                validation_summary=b.validation_summary_json,
                commit_summary=b.commit_summary_json,
                invoice_count=inv_count,
            )
        )
    return items


@router.get("/{batch_id}", response_model=ImportBatchResponse)
def get_batch(
    batch_id: UUID,
    service: Annotated[BatchImportService, Depends(get_invoice_batch_import_service)],
    _: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> ImportBatchResponse:
    # Kanoniczny stan: sync nabywcy + summary przy odczycie szkicu (np. po Wznów)
    return service.build_batch_response(service.load_canonical_batch(batch_id))


@router.patch("/{batch_id}/rows/{row_id}", response_model=ImportBatchResponse)
def patch_row(
    batch_id: UUID,
    row_id: UUID,
    body: RowPatchRequest,
    service: Annotated[BatchImportService, Depends(get_invoice_batch_import_service)],
    actor: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> ImportBatchResponse:
    patch = body.model_dump(exclude_unset=True)
    if "due_date" in patch and patch["due_date"] is not None:
        patch["due_date"] = patch["due_date"].isoformat()
    if "buyer_id" in patch and patch["buyer_id"] is not None:
        patch["buyer_id"] = str(patch["buyer_id"])
    batch = service.update_row(batch_id, row_id, patch, actor)
    return service.build_batch_response(batch)


@router.post(
    "/{batch_id}/rows/{row_id}/acknowledge-duplicate",
    response_model=ImportBatchResponse,
)
def acknowledge_duplicate(
    batch_id: UUID,
    row_id: UUID,
    service: Annotated[BatchImportService, Depends(get_invoice_batch_import_service)],
    _: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> ImportBatchResponse:
    return service.build_batch_response(
        service.acknowledge_duplicate(batch_id, row_id)
    )


@router.post("/{batch_id}/merge", response_model=ImportBatchResponse)
def merge_rows(
    batch_id: UUID,
    body: MergeRowsRequest,
    service: Annotated[BatchImportService, Depends(get_invoice_batch_import_service)],
    actor: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> ImportBatchResponse:
    # Zachowane endpointy — zawsze 410 (kontrakt SIMPLIFICATION)
    service.merge_rows(batch_id, body.row_ids, actor, resolution=None)
    raise GoneError("merge_feature_removed")  # pragma: no cover


@router.post("/{batch_id}/unmerge/{merge_group_id}", response_model=ImportBatchResponse)
def unmerge_rows(
    batch_id: UUID,
    merge_group_id: UUID,
    service: Annotated[BatchImportService, Depends(get_invoice_batch_import_service)],
    _: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> ImportBatchResponse:
    service.unmerge_rows(batch_id, merge_group_id)
    raise GoneError("merge_feature_removed")  # pragma: no cover


@router.post("/{batch_id}/cancel", response_model=ImportBatchResponse)
def cancel_batch(
    batch_id: UUID,
    service: Annotated[BatchImportService, Depends(get_invoice_batch_import_service)],
    _: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> ImportBatchResponse:
    return service.build_batch_response(service.cancel_batch(batch_id))


@router.post("/{batch_id}/commit", response_model=ImportBatchResponse)
def commit_batch(
    batch_id: UUID,
    service: Annotated[BatchImportService, Depends(get_invoice_batch_import_service)],
    actor: Annotated[AuthenticatedUser, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db_session)],
) -> ImportBatchResponse:
    batch = service.commit_batch(batch_id, actor)
    session.flush()
    return service.build_batch_response(batch)
