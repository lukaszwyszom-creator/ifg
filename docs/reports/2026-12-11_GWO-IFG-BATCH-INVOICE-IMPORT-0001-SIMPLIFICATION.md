# GWO-IFG-BATCH-INVOICE-IMPORT-0001-SIMPLIFICATION

**SEVERITY:** P1 (architektura / utrzymanie)  
**DATE:** 2026-12-11  
**BRANCH:** `gwo/ifg-batch-invoice-import-0001-simplification`  
**BASELINE_RUNTIME:** `2d2c343` (HOTFIX-04); tip start: `0718724`

## Decyzja

Rezygnacja z łączenia rekordów w importerze seryjnym.

**Kontrakt:** `1 wiersz XLS = 1 kontrahent = 1 faktura = 1 pozycja towarowa`.

## Usunięta złożoność

| Obszar | Było | Jest |
|---|---|---|
| FE zaznaczanie / Połącz / dialog / Rozłącz | aktywne | usunięte z UI |
| API `POST …/merge`, `…/unmerge` | tworzyło grupy | **HTTP 410** `merge_feature_removed` |
| Commit grupowy (N pozycji / FV) | `merge_group_id` buckets | zawsze 1 pozycja / FV |
| Ack duplikatu grupy | fan-out | pojedynczy rekord |
| Snapshot / unmerge engine | HOTFIX-04 | kod wykonawczy usunięty; kolumny DB **zostają** |
| Anulowanie serii | brak | `POST …/cancel` → `cancelled` |

**Bez destrukcyjnego downgrade migracji. Bez usuwania kolumn `merge_group_id` / `pre_merge_snapshot_json`.**

## Legacy serie

- Szkic z `merge_group_id` → `requires_reimport`, `can_commit=false`, blokada patch/commit.
- Ten sam SHA przy uploadzie → auto-`cancelled` starego merge-draft + świeży parse.
- `cancelled` ≠ `committed` (historia rozróżnia anulowaną roboczą od zatwierdzonej).

## Zachowane zabezpieczenia

Kanoniczny stan serii, duplikaty + świadome „Wystaw mimo podobieństwa”, NETTO/BRUTTO, sync nabywcy z kartoteki (nie XLS), liczniki/partition, blokada niezwalidowanego zapisu, atomowy commit, idempotencja SHA committed, numeracja/płatności przez `InvoiceService`, historia, PDF, FA(3). **KSeF nie inicjowany.**

Formularz ręczny IFG (faktury wielopozycyjne) — **bez zmian**.

## Walidacja / liczniki

Alerty z numerem wiersza XLS. Wiersze RAZEM/`looks_like_summary_row` → `technical`, poza `counts.total` sprzedażowymi (wyjaśnienie 47/48: +1 wiersz techniczny).

## TABLE_USABILITY

Zwarta tabela (~52–64 px / wiersz), sticky #/miejscowość/kontrahent, bez checkboxów merge.

## BROWSER_E2E

`node scripts/e2e_batch_import_simplification.mjs` → **E2E_SIMPLIFICATION_PASS**  
Import → walidacja (bez Połącz) → Anuluj serię → reimport → commit `invoice_count=1`, KSeF=0, 1 pozycja / FV; merge API 410.  
Assets: `docs/reports/assets/gwo-ifg-batch-invoice-import-0001-simplification/`

## FULL_SUITE

- `pytest tests/unit` → **1721 passed** (testy merge zastąpione kontraktowymi — uzasadnienie: zmiana biznesowa)
- `npm run build` → OK  
Bez `SKIP_TESTS=1`, bez On-Demand.

## ACCOUNTING_DATA_UNCHANGED

Brak zmian historycznych FV; brak testowych zapisów na prod; KSeF=0.

## FINAL_REPO_SHA

`b9ad2a41dafd42c511824f1d54a462f3df200f85` (merge PR #50 → production)

## FINAL_RUNTIME_SHA

`b9ad2a4` na DS723+ (`bash scripts/deploy-ds723.sh`, bez SKIP_TESTS).

## PRODUCTION_HEALTH

DS723+ `/health`: `status=ok`, `environment=production`, REGON configured.

## USER_ACCEPTANCE

2026-12-11 — produkcyjna weryfikacja kontraktu `1 wiersz = 1 FV = 1 pozycja`, liczników, identyfikacji kontrahentów, pomijania wierszy technicznych i duplikatów: **PASS** (runtime `d3394bd`, po FINAL-UX).

**Pozostaje:** pełne wystawienie rzeczywistej nowej serii FV na produkcji — do potwierdzenia podczas normalnej pracy użytkownika.

## VERDICT

**PRODUCTION_VERIFIED** (zakres SIMPLIFICATION + potwierdzony import/walidacja na prod).  
Runtime aplikacji: `d3394bd`.

## RELEASE STATE

- [ ] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [ ] DEPLOYED_TO_DS723
- [x] PRODUCTION_VERIFIED
