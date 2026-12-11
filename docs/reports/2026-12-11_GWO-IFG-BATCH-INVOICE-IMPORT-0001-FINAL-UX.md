# GWO-IFG-BATCH-INVOICE-IMPORT-0001 — FINAL-UX

**DATE:** 2026-12-11  
**BRANCH:** `gwo/ifg-batch-invoice-import-0001-final-ux`  
**BASELINE:** `b9ad2a4` (SIMPLIFICATION); tip start: `0bca513`

## Zakres

Wyłącznie warstwa prezentacji tabeli walidacji. Bez zmian backendu, DB, parsera, logiki importera ani zabezpieczeń księgowych.

## Poprawki

| Problem | Rozwiązanie |
|---|---|
| Długa nazwa kontrahenta nachodzi na kwoty | Stała szerokość sticky kolumny + `overflow:hidden` + `text-overflow:ellipsis`; pełna nazwa w `title` |
| Sticky półprzezroczyste (`opacity` wiersza) | Usunięto `opacity` z całego wiersza; nieprzezroczyste `background-color` sticky |
| Komunikaty ucięte bez dostępu | Jedna linia + ellipsis; pełny tekst w `title` (status + messages), `cursor: help` |
| Wysokość wiersza | Zachowana zwartość (~52–64 px) |

## BROWSER_E2E

`node scripts/e2e_batch_import_final_ux.mjs` → **E2E_FINAL_UX_PASS**  
Dowód: sticky width ≤161px, ellipsis, opaque `rgb(26,29,36)`, brak overlap, status title z pełnym komunikatem.  
Asset: `docs/reports/assets/gwo-ifg-batch-invoice-import-0001-final-ux/01-validation-table.png`

## FULL_SUITE

`pytest tests/unit` → **1721 passed**; `npm run build` OK. Bez SKIP_TESTS / On-Demand.

## FINAL_REPO_SHA

`d3394bd` (merge PR #52 → production)

## FINAL_RUNTIME_SHA

`d3394bd` na DS723+ (`bash scripts/deploy-ds723.sh`, bez SKIP_TESTS)

## PRODUCTION_HEALTH

DS723+ `/health`: `status=ok`, `environment=production`.

## VERDICT

**DEPLOYED_TO_DS723.** UX PASS, deploy OK.  
**PRODUCTION_VERIFIED** — po akceptacji użytkownika.

## RELEASE STATE

- [ ] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [x] DEPLOYED_TO_DS723
- [ ] PRODUCTION_VERIFIED
