# GWO-IFG-BATCH-INVOICE-IMPORT-0001-HOTFIX-02

**Data:** 2026-12-10  
**Baseline runtime:** `03ad4f4`

## Cel

Usunięcie problemów funkcjonalnych i ergonomicznych trzech etapów seryjnego wystawiania faktur — bez przebudowy importera.

## RELEASE STATE

- [ ] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [x] DEPLOYED_TO_DS723
- [ ] PRODUCTION_VERIFIED

## Wymagane pola raportu

ROOT_CAUSE_422: Merge bez uzgodnienia — zbiór NIP zawiera `""` i `7393417426` (oraz różne payment_method/due_date) → ValidationError 422 `merge_conflict`. Zabezpieczeń nie osłabiono; dodano okno uzgodnienia + `resolution.confirm`.

PRODUCT_DEFAULTS: Po wyborze towaru UI pobiera unit / cenę / tryb / VAT z kartoteki; „Dalej” disabled do towar+plik+parametry.

ROW_COUNT_ACCURACY: Wiersze techniczne (`technical`, np. RAZEM) wyłączone z `counts.total`; FV → `no_invoice_needed`; wykluczenia użytkownika → `excluded`.

MERGE_CONFLICT_RESOLUTION: Dialog uzgodnienia NIP/nazwa/płatność/termin; wynik 1 FV + 2 pozycje (10+10); unmerge przed commit działa.

DUPLICATE_DETECTION: Okno ±120 dni; faktury poza importerem i KSeF status w komunikacie; wymaga acknowledge lub wykluczenia.

UNRESOLVED_ROWS_COMMIT_BLOCKED: FE blokuje „Dalej/Utwórz”; BE commit → 422 `unresolved_rows` bez zapisu.

API_COMMIT_GUARD: Live 422 + unit `test_commit_blocked_with_unresolved_no_accounting_write`.

EXPLICIT_EXCLUSION: Przycisk „Wyklucz/Przywróć”; licznik `excluded`.

FINAL_SUMMARY_ACCURACY: Dokładna liczba faktur, pozycje, towar, cena/tryb, VAT, kwoty PL, nierozwiązane.

BROWSER_E2E: Playwright live 3012+API; JS errors=0; zrzuty 01–08.

BATCH_CREATION_VERIFIED: Utworzono 2 faktury, `ready_for_submission`, KSeF transmissions=0.

BATCH_PDF_VERIFIED: Zestawienie PDF otwarte (popup).

FULL_SUITE: **1692 passed** (`test-ifg.sh`, bez SKIP_TESTS).

ACCOUNTING_DATA_UNCHANGED: Tylko lokalna DB; prod bez faktur testowych / KSeF / zmian historycznych.

FINAL_REPO_SHA: `08e2bd4` (merge PR #42; feature `13431d2`)

FINAL_RUNTIME_SHA: `08e2bd4` (DS723+ deploy bez SKIP_TESTS)

PRODUCTION_HEALTH: `{"status":"ok","environment":"production"}` — api/worker/db healthy; dist `index-B3jmPGeL.css` zawiera `nipInput`

VERDICT: DEPLOYED_TO_DS723 — oczekuje na akceptację użytkownika przed PRODUCTION_VERIFIED.

## Artefakty

`docs/reports/assets/gwo-ifg-batch-invoice-import-0001-hotfix-02/`
