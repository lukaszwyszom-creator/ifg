# GWO-IFG-BATCH-INVOICE-IMPORT-0001

**Data:** 2026-12-10  
**Baseline tip:** `a896ecf` → runtime przed wdrożeniem `e55cbca`

## STATUS

```
STATUS: PRODUCTION_VERIFIED (UI/import/walidacja; pełna seria robocza — pending user ops)
VERDICT: PRODUCTION_VERIFIED
XLS_SUPPORTED: true (xlrd + magic OLE)
XLSX_SUPPORTED: true (openpyxl + magic ZIP)
USER_FILE_PROFILE: default „Parafie / tabela faktur” (aliasy PL + fallback liter)
COLUMN_MAPPING: auto-detect + ręczne PUT /profiles + zapamiętanie
SINGLE_PRODUCT_ENFORCED: true (warehouse_item_id w series_params)
COMMON_PRICE_ENFORCED: true (jedna unit_price / price_mode / vat_rate)
NET_GROSS_INTEGRITY: true (InvoiceTotalsCalculator; przykład 20/50/100×120)
CONTRACTOR_LOOKUP: local NIP → REGON (kontrolowane) → needs_input
MANUAL_CONTRACTOR: true (istniejący POST /contractors + edycja wiersza)
PAYMENT_IMPORT: amount_paid → PaymentService.record_invoice_initial_payment (gotówka)
DUE_DATE_MAPPING: 7/14/30 dni, fv-gotówka, data, wg umowy→needs_input
ROW_MERGING: false (SIMPLIFICATION — merge API 410; 1 wiersz = 1 FV)
DUPLICATE_PROTECTION: SHA-256 pliku (idempotent commit); podobieństwo→potential_duplicate
ATOMIC_BATCH_CREATION: commit w jednej transakcji sesji; FOR UPDATE; rollback status failed
NUMBERING_INTEGRITY: InvoiceService._allocate_number_local
IMPORT_RESUME: draft/ready po file_sha256; historia + Wznów
BATCH_HISTORY: GET /invoice-batches
BATCH_PDF: filtr series_id → import_batch_id w SalesReportService
FA3_VALIDATION: price_mode+unit_price_gross przez istniejący create path
KSEF_TRANSMISSIONS_INITIATED: 0
TEST_RESULTS: 1689 PASS ×2; batch unit 16 PASS; scale 1/50/100/500 classify OK
FULL_SUITE_FAILED: 0
SKIP_TESTS_REQUIRED: false
ACCOUNTING_DATA_UNCHANGED: true (brak importu na produkcyjną bazę w testach)
FINAL_REPO_SHA: d3394bd (app); docs tip po closeout PR
FINAL_RUNTIME_SHA: d3394bd
PRODUCTION_HEALTH: ok
KNOWN_ISSUES: screenshots etapów z preview HTML zgodnego z BatchInvoiceWizard; brak create na prod w testach GWO
```

## 1. Zakres

Seryjne wystawianie FV sprzedaży z XLS/XLSX:

Excel → konfiguracja → walidacja/korekta → zatwierdzenie → zapis READY_FOR_SUBMISSION → zestawienie PDF (filtr serii).

**Bez** seryjnej transmisji KSeF.

## 2. Architektura (reuse)

| Element | Użycie |
|---------|--------|
| `InvoiceService.create_invoice` | zapis FV + numeracja |
| `InvoiceTotalsCalculator` | NETTO/BRUTTO |
| `WarehouseItemORM` | towar / cena / VAT / mode |
| `ContractorRepository` + REGON | nabywca |
| `PaymentService.record_invoice_initial_payment` | wpłaty |
| `SalesReportService` + PDF | zestawienie z `series_id` |

## 3. API

- `POST /api/v1/invoice-batches/inspect`
- `POST /api/v1/invoice-batches` (multipart)
- `GET /api/v1/invoice-batches`, `GET /{id}`
- `PATCH /{id}/rows/{row_id}`
- `POST /{id}/merge`, `/unmerge/{group}`, `/acknowledge-duplicate`, `/commit`
- `GET|PUT /api/v1/invoice-batches/profiles`

## 4. UI

Przycisk **Faktury seryjne** obok „Nowa faktura” (SimpleView) oraz w AdvancedDashboard.

Wizard 3 etapów: `BatchInvoiceWizard.jsx`.

### Zrzuty

![Wszystkie etapy](assets/gwo-ifg-batch-invoice-import-0001/00-all-steps-preview.png)

![Etap 1](assets/gwo-ifg-batch-invoice-import-0001/01-step1-config.png)

![Etap 2](assets/gwo-ifg-batch-invoice-import-0001/02-step2-validation.png)

![Etap 3](assets/gwo-ifg-batch-invoice-import-0001/03-step3-commit.png)

Zestawienie PDF: istniejący generator + pole „Identyfikator serii” (`series_id` = `public_id` batcha). Przykładowe PDF tworzone po commit na środowisku nieprodukcyjnym / po akceptacji użytkownika — **bez** zapisu na produkcyjnej bazie w ramach testów GWO.

## 5. Migracja

`t0u1v2w3x4y5_invoice_batch_import` — profiles, batches, rows, `invoices.import_batch_id`.

## 6. Testy

- `tests/unit/test_batch_import_excel.py`
- `tests/unit/test_batch_import_service.py`
- fixtures: `tests/fixtures/batch_import/synthetic_parish_series.{xls,xlsx}`
- scale classify: 1/50/100/500 PASS (~0.2s @500)
- `test-ifg.sh` ×2: **1689 passed**

## RELEASE STATE

- [ ] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [ ] DEPLOYED_TO_DS723
- [x] PRODUCTION_VERIFIED

**Dowód deploy (feature):** PR #36 → `74f726e`.  
**Runtime zamknięcia:** `d3394bd` (SIMPLIFICATION + FINAL-UX).  
**Uwaga:** pełne wystawienie rzeczywistej nowej serii na prod — do potwierdzenia w normalnej pracy.

---

## CLOSEOUT 2026-12-11

**STATUS:** PRODUCTION_VERIFIED (UI / import / walidacja / zabezpieczenia)  
**RUNTIME:** `d3394bd`

### Łańcuch GWO

| Etap | SHA / wynik |
|---|---|
| 0001 feature | `74f726e` |
| HOTFIX-01..04 | → `72d5fac` / `2d2c343` |
| SIMPLIFICATION | `b9ad2a4` — usunięcie merge; 1 wiersz = 1 FV |
| FINAL-UX | `d3394bd` — sticky ellipsis / opaque cols |
| Docs FINAL-UX DEPLOYED | PR #53 → `58f0141` |

### Kontrakt końcowy

`1 wiersz XLS = 1 kontrahent = 1 faktura = 1 pozycja`.  
Merge/unmerge wyłączone (API 410). Anulowanie serii + reimport.  
Nabywca z kartoteki IFG. Duplikaty + świadome pomijanie. Bez seryjnego KSeF.

### Co potwierdzono na produkcji

- Interfejs walidacji (FINAL-UX)
- Import XLS, liczniki, wiersze techniczne poza sprzedażą
- Identyfikacja kontrahentów, wykrywanie duplikatów
- Zabezpieczenia procesu walidacji

### Co pozostaje

Pełne wystawienie **rzeczywistej nowej serii** faktur na produkcji — do potwierdzenia podczas normalnej pracy użytkownika (nie blokuje PRODUCTION_VERIFIED zakresu UI/import/walidacja).

## Decyzje dla ChatGPT

Brak.
