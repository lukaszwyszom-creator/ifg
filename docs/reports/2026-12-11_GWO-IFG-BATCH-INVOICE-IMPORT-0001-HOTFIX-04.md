# GWO-IFG-BATCH-INVOICE-IMPORT-0001-HOTFIX-04

**SEVERITY:** P1  
**DATE:** 2026-12-11  
**BRANCH:** `gwo/ifg-batch-invoice-import-0001-hotfix-04`  
**BASELINE_RUNTIME:** `72d5fac` (HOTFIX-03 PRODUCTION_VERIFIED: FAILED)

## BUYER_ROOT_CAUSE

Udowodnione (nie hipoteza):

1. **Lokalna kartoteka kontrahenta dla NIP `7393417426` jest poprawna** — nazwa i adres pochodzą z IFG (`ContractorRepository`), nie z XLS.
2. **Błąd był w mapowaniu stanu importu:** `_try_resolve_row_contractor` / sync nabywcy **nie zawsze nadpisywał** `contractor_name` z kartoteki, gdy `buyer_id` było już ustawione. Po merge/resolve zostawała nazwa z XLS („Świętego Marcina z Tours”) przy poprawnym NIP z Frączek.
3. **Nie** było to: migracja bufora, uszkodzona kartoteka, ani sam tekst UI. Naprawa w warstwie serwisowej + `load_canonical_batch` resync przy wznowieniu serii.

## BUYER_IDENTITY_VERIFIED

- Merge resolution: free-text FE ignorowany; NIP + nazwa + adres z jednego `_verified_buyer_identity`.
- `_sync_row_buyer_identity` **zawsze** nadpisuje nazwę z kartoteki.
- `load_canonical_batch` naprawia stare serie przy GET (wznowienie przed HOTFIX-03).
- E2E MERGE: Jesionowo+Frączki → `name=HOTFIX02 Parafia 1` (kartoteka lokalna testowa), `buyer_id` wspólny, brak „Marcin”.
- Unit: `contractor_name == "Parafia Fraczki"` mimo `IGNOROWANA NAZWA Z INNEGO WIERSZA`.

**Kartoteka produkcyjna nie była modyfikowana.**

## LEGACY_BATCH_COMPATIBILITY

- Wznowienie: `load_canonical_batch` → sync nazwy z `buyer_id` / NIP.
- Unit `test_load_canonical_syncs_stale_buyer_name`.
- Rozłączenie grup sprzed HOTFIX-04 **bez** `pre_merge_snapshot_json` → `ValidationError` (`missing_pre_merge_snapshot`) + hint reimport / ręczna edycja — bez zgadywania pól.

## PRE_MERGE_SNAPSHOT

Kolumna `pre_merge_snapshot_json` (Alembic `v2w3x4y5z6a7`).  
Snapshot tuż przed uzgodnieniem: nip, contractor_name, buyer_id, payment_method, due_date, payment_raw, status, validation_messages, included.

## UNMERGE_RESTORATION

`unmerge_rows` → `_restore_pre_merge_snapshot` → rewalidacja + dupe scan + summary.  
E2E BEFORE→MERGE→UNMERGE (konkretne wartości):

| Pole | Jesionowo BEFORE/edited | MERGE | UNMERGE |
|---|---|---|---|
| nip | `null` | `7393417426` | `null` |
| name | Parafia pw. św. Jana | kartoteka | Parafia pw. św. Jana |
| payment | cash → **transfer** (ręcznie) | transfer | **transfer** (zachowana ręczna) |
| due | 2026-12-11 → **2026-12-24** | 2026-12-24 | **2026-12-24** |
| Frączki due | 2026-12-25 | 2026-12-24 | **2026-12-25** |
| Frączki payment | transfer | transfer | transfer |

## GROUP_DUPLICATE_RESOLUTION

- UI: „Wystaw mimo podobieństwa” / „Pomiń rekord” + `window.confirm` dla całej grupy.
- Backend `acknowledge_duplicate` ack-uje wszystkie wiersze `merge_group_id`.
- `_flag_potential_duplicates` respektuje komunikat „wystawiono mimo podobieństwa”.
- Zabezpieczenia commit (422 / `can_commit`) zachowane.

## ROW_COUNT_ACCURACY

Wiersz techniczny RAZEM nie wchodzi do sprzedażowych; FE: „Wiersze techniczne arkusza (np. RAZEM): 1”.  
Partition counters: E2E `{sales:5, …}`; unit partition_ok.

## TABLE_USABILITY

Sticky: # / miejscowość / kontrahent; status wrap; lewa krawędź grupy zamiast zielonej ramki komórek; ilości całkowite bez zer; kwoty `pl-PL`; statusy KSeF PL; filtr „Do zafakturowania”; bez technicznych etykiet „backend”/„active” w UI.

## BROWSER_E2E

`node scripts/e2e_batch_import_hotfix04.mjs` → **E2E_HOTFIX04_PASS**  
Commit izolowany: `invoice_count: 1`, `ksef_transmissions_initiated: 0`.  
Zrzuty: `docs/reports/assets/gwo-ifg-batch-invoice-import-0001-hotfix-04/{01-before-merge,02-after-merge,03-after-unmerge,04-final}.png`

## FULL_SUITE

- `pytest tests/unit` → **1709 passed**
- `npm run build` (frontend-react) → OK  
- Bez `SKIP_TESTS=1`, bez Cursor On-Demand.

## ACCOUNTING_DATA_UNCHANGED

Brak zmian historycznych FV; brak testowych zapisów na prod; KSeF nie inicjowany (`ksef_transmissions_initiated: 0`).

## FINAL_REPO_SHA

`2d2c343bef0bab8edca5f95d003e8941ba520310` (merge PR #47 → production)

## FINAL_RUNTIME_SHA

`2d2c343` na DS723+ (`bash scripts/deploy-ds723.sh`, bez SKIP_TESTS).  
Migracja: `u1v2w3x4y5z6 → v2w3x4y5z6a7` (`pre_merge_snapshot_json`).

## PRODUCTION_HEALTH

DS723+ `/health`: `status=ok`, `environment=production`, `app_name=IFG Faktury`, REGON configured.

## VERDICT

**DEPLOYED_TO_DS723.** Pełna suite PASS, E2E business PASS, deploy OK.  
**PRODUCTION_VERIFIED** — dopiero po świadomej akceptacji użytkownika (nie oznaczane w tym GWO).

## RELEASE STATE

- [ ] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [x] DEPLOYED_TO_DS723
- [ ] PRODUCTION_VERIFIED

## Dowody BEFORE / MERGE / UNMERGE

| Etap | Plik |
|---|---|
| BEFORE | `docs/reports/assets/gwo-ifg-batch-invoice-import-0001-hotfix-04/01-before-merge.png` |
| MERGE | `docs/reports/assets/gwo-ifg-batch-invoice-import-0001-hotfix-04/02-after-merge.png` |
| UNMERGE | `docs/reports/assets/gwo-ifg-batch-invoice-import-0001-hotfix-04/03-after-unmerge.png` |
| FINAL | `docs/reports/assets/gwo-ifg-batch-invoice-import-0001-hotfix-04/04-final.png` |
