# GWO-IFG-BATCH-INVOICE-IMPORT-0001-HOTFIX-01

**Data:** 2026-12-10  
**Baseline runtime:** `74f726e`  
**Branch:** `gwo/ifg-batch-invoice-import-0001-hotfix-01`

## Cel

Dostosowanie interfejsu seryjnego wystawiania faktur do systemu wizualnego IFG po FAIL UI na PRODUCTION_VERIFIED.

## Zmiany

- Modal przepisany na wzór `SalesReportDialog` (backdrop `z-index: 1200`, chrome `#1a1d24`, złoto `#c9a227` / `#f5d78e`).
- Stacking ponad Sidebar (`z-index: 100`) — brak zasłaniania okna.
- Ciemne pola formularza (`#0f1218` + `color-scheme: dark`), czytelne etykiety `#d0d5dd`.
- Spójne przyciski: `cancelBtn` / `secondaryBtn` / `primaryBtn` (złoty primary).
- Szerokość etapów: compact `640` → walidacja `1180` → podsumowanie `720`.
- Sticky footer + przewijane `body` — nawigacja zawsze dostępna.
- Logika importera bez zmian.

## Dowód E2E (Playwright, live app `127.0.0.1:3012` + local API)

Rozdzielczości: 1280×720, 1440×900, 1920×1080, 2560×1440.  
Tryby: `/ui/invoices` (simple) + `/ui/dashboard` (advanced).  
Dane izolowane: `hotfix01_isolated_series_b.xlsx` + kontrahenci NIP `85020020**` (lokalna DB, bez KSeF).

| Etap | Wynik |
|------|-------|
| Konfiguracja | PASS — compact 640, dark inputs, gold CTA, z-index 1200 |
| Walidacja + edycja | PASS — wide 1180, edit `AlphaHF-EDIT`, sticky footer |
| Zatwierdzenie + commit | PASS — HTTP 200, `committed`, 3 faktury `ready_for_submission` |
| Zestawienie PDF | PASS — przycisk w historii serii |
| Suite | **1689 passed** (`scripts/test-ifg.sh`, bez `SKIP_TESTS`) |

Zrzuty: `docs/reports/assets/gwo-ifg-batch-invoice-import-0001-hotfix-01/`.  
Metryki: `e2e-report.json`.

**Uwaga metryki:** przy szerokim etapie 2 na 1440×900 dialog geometrycznie nachodzi na pas sidebara, ale warstwa modalu (`1200` > `100`) jest nad sidebar — widoczność pełna (potwierdzone zrzutem `advanced-1440-step2.png`).

## RELEASE STATE

- [ ] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [x] DEPLOYED_TO_DS723
- [ ] PRODUCTION_VERIFIED

`PRODUCTION_VERIFIED` dopiero po akceptacji użytkownika.

## Deploy

- PR: https://github.com/lukaszwyszom-creator/ifg/pull/38 (MERGED)
- Merge commit: `03ad4f4`
- `bash scripts/deploy-ds723.sh` (bez SKIP_TESTS) — OK, health `status: ok`

