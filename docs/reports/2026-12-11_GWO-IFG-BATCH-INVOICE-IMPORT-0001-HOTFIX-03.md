# GWO-IFG-BATCH-INVOICE-IMPORT-0001-HOTFIX-03

**SEVERITY:** P1  
**DATE:** 2026-12-11  
**BRANCH:** `gwo/ifg-batch-invoice-import-0001-hotfix-03`

## ROOT_CAUSE

Udowodnione przyczyny (nie hipotezy):

1. **Uncontrolled inputs (`defaultValue`)** w tabeli walidacji — po `setBatch(fresh)` DOM zachowywał stare NIP / płatność / termin, mimo poprawnego stanu React/API. To tłumaczy „sukces merge”, a wizualnie pusty NIP Jesionowa i gotówkę Frączek.
2. **`openMergeDialog` krzyżował tożsamość nabywcy** — NIP z pierwszego wiersza z NIP + nazwa z pierwszego z nazwą (Frączki × Jesionowo).
3. **API merge/unmerge/patch zwracało częściowe odpowiedzi** (`{merge_group_id}` / pojedynczy wiersz) zamiast kanonicznego `ImportBatchResponse` — FE polegało na osobnym GET (wyścig / niespójny snapshot).
4. **Backend przy merge ufał niezależnej nazwie FE** zamiast wymusić NIP+nazwę ze zweryfikowanego `buyer_id` / kontrahenta IFG.
5. **Duplikaty ograniczone oknem dat** (+ słabe wznowienie draftu po hash bez ponownego skanu) — arkusze z wcześniej wystawionymi FV poza oknem nie flagowały ostrzeżeń.
6. **Liczniki / commit bez `commit_block_reasons` i bez invariantu partycji** — FE pokazywał `unresolved||0` i przycisk bez przyczyny; brak jawnego planu faktur z grupami merge.

## CANONICAL_BATCH_STATE

Jedno źródło prawdy: `InvoiceImportBatchORM` + `validation_summary_json` odświeżane po każdej mutacji.

- `GET /invoice-batches/{id}` → `load_canonical_batch` (selectinload rows + refresh summary).
- `PATCH row` / `merge` / `unmerge` / `acknowledge-duplicate` → **`ImportBatchResponse`**.
- FE: `applyCanonicalBatchIfCurrent` + `stateGenRef` (ochrona przed odpowiedziami out-of-order) + `rowRemountKey` (remount inputów po odświeżeniu stanu).

## API_FRONTEND_CONTRACT

| Operacja | Było | Jest |
|---|---|---|
| merge | `{merge_group_id}` | `ImportBatchResponse` |
| unmerge | `{status:ok}` | `ImportBatchResponse` |
| patch row | `ImportRowResponse` | `ImportBatchResponse` |
| ack duplicate | `ImportRowResponse` | `ImportBatchResponse` |
| summary | counts/totals | + `plan.merge_groups`, `commit_block_reasons`, `counts.partition_ok/accounted` |

## COUNTERS_RECONCILED

Rozłączne kategorie sprzedażowe: ready + needs_input + amount_mismatch + potential_duplicate + error + no_invoice_needed + excluded = total.  
`partition_ok` / `accounted` w summary; FE pokazuje alert przy niespójności.  
E2E: `{ sales: 5, ready: 0, toFix: 4, noInv: 1, excl: 0 }` → 5=0+4+1+0.

## BUYER_IDENTITY_INTEGRITY

Merge resolution: przy `buyer_id` lub NIP znalezionym w IFG — **nazwa zawsze z kontrahenta**, free-text FE ignorowany.  
Dialog: lookup `contractorsApi.getByNip`, nazwa read-only gdy `buyer_id` znane; brak krzyżowania pól z różnych wierszy.

## MERGE_STATE_VERIFIED

Po merge: wspólny NIP/payment/due/buyer; badge „Wspólna faktura” + **Rozłącz**; plan backend `line_count=2`, `gross=2400`, `invoice_count=1` (po ack duplikatu).

## MERGE_UNDO_VERIFIED

E2E: Rozłącz → `merge_group_id=null` w API; ponowne połączenie OK.

## DUPLICATE_DETECTION

Skan bez limitu daty wystawienia (limit kandydatów 5000). Kryteria: NIP + qty + cena + towar (wielopozycyjne).  
E2E: Jesionowo/Frączki → `potential_duplicate` vs FV ręczna; świadoma akceptacja wymagana.  
Unit: `test_duplicate_detection_ignores_issue_date_distance` (FV z 2020).

## SUMMARY_RECONCILED

Podsumowanie wyłącznie z `validation_summary` / `plan` backendu. Nagłówek towar/cena/VAT/jednostka. Ilość bez „30,0000 + 30”. VAT `5%`. Formy płatności PL.

## COMMIT_GUARD

`can_commit` + `commit_block_reasons`; commit ponownie flaguje duplikaty i odświeża summary; 422 przy nierozwiązanych. FE pokazuje powód przy nieaktywnym „Utwórz faktury”.

## BROWSER_BUSINESS_ASSERTIONS

Playwright: `scripts/e2e_batch_import_hotfix03.mjs` — **E2E_HOTFIX03_PASS**  
Asercje: liczniki, merge NIP/payment/due, Rozłącz, duplikat, wykluczenie, bypass 422 (gdy dostępny ready singleton), commit 1 FV / 2 poz. / 2400 / KSeF=0.  
Zrzuty: `docs/reports/assets/gwo-ifg-batch-invoice-import-0001-hotfix-03/*.png`

## BATCH_CREATION_VERIFIED

Unit `test_jesionowo_fraczki_counters_merge_unmerge_commit_plan` + E2E commit `invoice_count: 1`, `ksef_transmissions_initiated: 0`.

## FULL_SUITE

`bash scripts/test-ifg.sh` → **1706 passed** + frontend build OK. Bez `SKIP_TESTS=1`.

## ACCOUNTING_DATA_UNCHANGED

Brak zmian historycznych danych księgowych; testowe serie tylko lokalnie; KSeF nie inicjowany.

## FINAL_REPO_SHA

`72d5facb104d5888508e18d761d82ab8298b6b7b` (merge PR #45 → production)

## FINAL_RUNTIME_SHA

`72d5fac` na DS723+ (deploy-ds723.sh, bez SKIP_TESTS)

## PRODUCTION_HEALTH

DS723+ `/health`: `status=ok`, `environment=production`. Runtime zawiera `DUPLICATE_CANDIDATE_LIMIT`.

## VERDICT

**DEPLOYED_TO_DS723.** Pełna suite PASS, E2E business PASS, deploy OK.  
**PRODUCTION_VERIFIED** — dopiero po świadomej akceptacji użytkownika na produkcji (nie oznaczane w tym GWO).

## RELEASE STATE

- [ ] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [x] DEPLOYED_TO_DS723
- [ ] PRODUCTION_VERIFIED

## Dowody BEFORE / AFTER

| Obszar | BEFORE (prod HOTFIX-02) | AFTER (HOTFIX-03) |
|---|---|---|
| Merge UI | defaultValue stary; brak jasnego Rozłącz | remount + Wspólna faktura / Rozłącz |
| Dialog nabywcy | NIP≠nazwa z różnych wierszy | lookup IFG, jedna tożsamość |
| API mutacje | partial JSON | pełny batch |
| Liczniki | luka / brak przyczyny bloku | partition_ok + commit_block_reasons |
| Duplikaty | okno dat | niezależnie od daty |

## Decyzje dla ChatGPT

Brak.
