# HOTFIX-02 — Batch Invoice Import Technical Brief

**Date:** 2026-12-10  
**Scope:** Exploration only (pre-implementation audit)  
**Repo:** `/Volumes/WorkspaceSSD/projects/ifg_standalone`

> **SUPERSEDED:** Kanoniczny wynik wdrożenia to  
> `docs/reports/2026-12-10_GWO-IFG-BATCH-INVOICE-IMPORT-0001-HOTFIX-02.md`  
> (runtime `08e2bd4`).  
> Rekomendacja briefu „złagodzić merge blank+NIP” **nie** została zastosowana — GWO wymaga świadomego uzgodnienia konfliktów bez osłabiania BE. Wdrożono dialog `resolution.confirm` + 422 `merge_conflict`.

---

## 1. File map (paths + key symbols)

| Area | Path | Key functions / line ranges |
|------|------|------------------------------|
| Wizard UI | `frontend-react/src/components/invoice/BatchInvoiceWizard.jsx` | defaults L45–58; warehouse prefill L85–96; step1 L252–367; step2 table L369–546; merge L162–179 + footer L621–628; commit L181–199 + L667–674; step3 L548–589; error L249 + `errMessage` L30–35 |
| Wizard CSS | `frontend-react/src/components/invoice/BatchInvoiceWizard.module.css` | dialog widths, status colors, summaryBox, error |
| FE API | `frontend-react/src/api/invoiceBatches.js` | create/patch/merge/unmerge/acknowledgeDuplicate/commit |
| Service | `app/services/batch_import/batch_import_service.py` | status consts L45–55; `merge_rows` L362–401; `commit_batch` L416–571; `acknowledge_duplicate` L573–587; `_build_row` L620–715; `_flag_potential_duplicates` L870–923; `_refresh_batch_summary` L925–977 |
| Router | `app/api/routers/invoice_batches.py` | patch L156–168; ack L171–180; merge L183–191; unmerge L194–202; commit L205–214 |
| Schemas | `app/schemas/invoice_batch_import.py` | `SeriesParams`, `RowPatchRequest`, `MergeRowsRequest`, row/batch responses |
| Excel | `app/services/batch_import/excel_reader.py` | `read_excel`, magic detect, `to_decimal` |
| Mapping | `app/services/batch_import/column_mapping.py` | `detect_column_map`, `is_skip_fv_mark`, `looks_like_summary_row` |
| Payments | `app/services/batch_import/payment_terms.py` | `parse_payment_terms` |
| ORM | `app/persistence/models/invoice_import_batch.py` | batch + row models |
| Errors | `app/core/exceptions.py` | `ValidationError.status_code = 422` |
| Tests | `tests/unit/test_batch_import_service.py`, `tests/unit/test_batch_import_excel.py` | |

Entry points: SimpleView + AdvancedDashboard mount `BatchInvoiceWizard`.

---

## 2. Status enums & `validation_summary.counts`

### Row statuses (`batch_import_service.py`)

| Const | Value |
|-------|-------|
| `ROW_READY` | `"ready"` |
| `ROW_NEEDS_INPUT` | `"needs_input"` |
| `ROW_AMOUNT_MISMATCH` | `"amount_mismatch"` |
| `ROW_POTENTIAL_DUPLICATE` | `"potential_duplicate"` |
| `ROW_SKIPPED` | `"skipped"` |
| `ROW_ERROR` | `"error"` |

### Batch statuses

| Const | Value |
|-------|-------|
| `BATCH_DRAFT` | `"draft"` |
| `BATCH_READY` | `"ready"` |
| `BATCH_COMMITTED` | `"committed"` |
| `BATCH_FAILED` | `"failed"` |

### Counts (`_refresh_batch_summary`)

```text
total               = len(all rows)
ready               = status == ready AND included
needs_input         = status == needs_input          (no included filter)
amount_mismatch     = status == amount_mismatch      (no included filter)
potential_duplicate = status == potential_duplicate  (no included filter)
error               = status == error                (no included filter)
skipped             = status == skipped OR not included
```

**Overlap:** a `needs_input` row with `included=False` increments both `needs_input` and `skipped`.

Also stored: `totals` (qty/net/vat/gross/amount_paid/remaining over included non-skipped) and `invoice_estimate` (merge groups + singletons among **ready** included only).

Batch → `ready` only when `ready > 0` and needs_input/amount_mismatch/potential_duplicate/error are all 0.

---

## 3. Merge 422 when one row has no NIP and other has NIP

Exact gate in `BatchImportService.merge_rows`:

```python
nips = { (r.nip or "").strip() for r in rows }
if len(nips) > 1:
    raise ValidationError("Łączenie wymaga tego samego NIP.")
```

- Missing NIP → `""`
- Present NIP → digits string
- Set `{ "", "5250000001" }` → `len > 1` → **422** `ValidationError`
- Message: **`"Łączenie wymaga tego samego NIP."`**
- HTTP body shape: `{"error":{"code":"validation_error","message":"..."}}` (not FastAPI `detail`)

Other merge 422s:

- `< 2` rows: `"Do połączenia wymagane są co najmniej 2 wiersze."`
- skipped / `included=False`: `"Nie można łączyć wierszy pominiętych."`
- different `buyer_id`: `"Łączenie wymaga tego samego kontrahenta."`
- different `payment_method` or `due_date`: `"Przed połączeniem ujednolić formę płatności i termin."`

Committed batch → 409 Conflict.

**FE gap:** `errMessage` reads `response.data.detail`; AppError uses `error.message` → user often sees generic axios 422 text.

**No Merge dialog** — footer button only. **No unmerge UI** (API exists). No `merge_group_id` column in table.

---

## 4. Duplicate detection

### A) File-level (upload)

- Same SHA-256 + `committed` → return existing (idempotent).
- Same SHA-256 + `draft`/`ready` → resume draft.

### B) Row-level (`_flag_potential_duplicates`)

Criteria (all must match):

1. Row not skipped/error; `included`; has `nip` + `quantity`
2. Existing sale invoice with `issue_date == series issue_date` and `import_batch_id IS NOT NULL` (limit 200)
3. Buyer snapshot NIP equals row NIP (dashes stripped on invoice side)
4. First line qty within `0.0001`
5. Price within `0.01` of series `unit_price` (gross path or net path)

Message examples: `"Podobieństwo do faktury {number_local} (seria wcześniejsza)."` / `"Podobieństwo do faktury {number_local}."`

Does **not** use `warehouse_item_id` meaningfully (`_ = warehouse_item_id`).

### Acknowledge flow

- API: `POST /{batch_id}/rows/{row_id}/acknowledge-duplicate`
- Service: if status is `potential_duplicate` → set `ready`, append `"Potencjalny duplikat zaakceptowany przez użytkownika."`
- UI: inline **Akceptuj** button (not a modal)

---

## 5. Commit blocking conditions

`commit_batch` hard-blocks when any included non-skipped row has status in:

`needs_input | error | amount_mismatch | potential_duplicate`

Message:

`"Nie można zatwierdzić: {N} wierszy wymaga poprawy (statusy: needs_input / error / amount_mismatch / potential_duplicate)."`

Also blocks:

- no `ready` rows → `"Brak wierszy gotowych do wystawienia."`
- another committed batch with same file hash → 409
- during create: missing `buyer_id`, qty ≤ 0, negative `amount_paid`

**FE commit gate:** step2 → step3 is **ungated**; only backend enforces on **Utwórz faktury**.

Note: unused local `blockers` vs used `hard_blockers` (dead code).

---

## 6. Warehouse prefill (wizard step1)

Initial defaults: `unit='szt'`, `unitPrice=''`, `priceMode='gross'`, `vatRate='5'`, dates=`todayISO()`.

On `selectedItem` change (`useEffect`):

| Field | Source |
|-------|--------|
| unit | `selectedItem.unit \|\| 'szt'` |
| priceMode | `suggested_sale_price_mode \|\| 'net'` → only `'gross'` stays gross |
| unitPrice | if mode gross: `suggested_sale_price`; else `default_price_net ?? suggested_sale_price` |
| vatRate | `selectedItem.vat_rate` if not null |

Quirk: component default mode is `gross`, but item without mode falls back to **`net`**.

Related helper (single-invoice path, not used by wizard): `catalogItemLineFromWarehouse.js` → `catalogItemToLineFields`.

---

## 7. Excel skip / summary classification

`is_skip_fv_mark`: `fv_mark` in `{"-", "–", "—", "minus"}`.

`looks_like_summary_row`:

- contractor/locality contains `razem|suma|łącznie|lacznie|podsumowanie|total`, OR
- empty name+locality and qty in `(None, "", 0)`

Either → row `skipped`, `included=False`, message `"Pominięty (znak FV lub wiersz podsumowania)."`.

Header row = first non-empty matrix row in excel_reader (not via column_mapping).

---

## 8. Recommended minimal change plan (no importer rewrite)

### Backend (preferred for NIP merge)

1. In `merge_rows`, normalize NIP set: treat blank as wildcard if exactly one non-blank NIP exists; else require equality of non-blank NIPs; fail only on ≥2 distinct non-blank NIPs.
2. Optionally copy the non-blank NIP onto blank siblings after merge (or leave patch to user).
3. Unit test: merge blank+NIP same buyer → OK; two different NIPs → still 422.
4. Optional: after acknowledge, re-run `_revalidate_row` so other blockers are not silently cleared to ready when still invalid (current code forces ready).

### Frontend

1. Fix `errMessage` to read `data.error.message` (and fall back to `detail`).
2. Pre-merge client check: warn when NIP set has mixed blank/non-blank; show Polish message before API call.
3. Soft commit gate on step3 button: disable when `(needs_input+amount_mismatch+potential_duplicate+error) > 0` for included rows (mirror backend).
4. Optional UX: show `merge_group_id` badge + unmerge; not required for HOTFIX-02 if merge rule alone unblocks parish flows.
5. Align warehouse mode default with `catalogItemToLineFields` if HOTFIX includes price-mode surprises.

### Out of scope / avoid

- Rewriting excel_reader / column_mapping / InvoiceService create path
- Expanding duplicate heuristic beyond current criteria unless product asks

---

## 9. Existing tests coverage gaps for HOTFIX-02

Present:

- classify rows (skip / needs_input / ready / gross math)
- merge same NIP + commit atomic + idempotent recommit
- duplicate file hash returns committed
- xls/xlsx readers + FV skip + summary + payment terms

Missing:

- merge blank NIP + filled NIP (the 422 case)
- acknowledge_duplicate unit test
- commit blocked by potential_duplicate / needs_input assertion
- FE errMessage shape for AppError 422

---

## RELEASE STATE

- [x] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [ ] DEPLOYED_TO_DS723
- [ ] PRODUCTION_VERIFIED

Exploration only — no app code changed.

## Decyzje dla ChatGPT

1. Czy blank NIP + filled NIP przy merge ma **propagować** NIP na puste wiersze, czy tylko **zezwolić** na merge bez zapisu NIP?
2. Czy HOTFIX-02 obejmuje też poprawę `errMessage` (FE) i soft commit gate, czy wyłącznie backend merge NIP?
