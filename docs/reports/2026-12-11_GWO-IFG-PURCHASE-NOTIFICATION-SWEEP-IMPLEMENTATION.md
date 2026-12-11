# GWO-IFG-PURCHASE-NOTIFICATION-SWEEP-IMPLEMENTATION

Data: 2026-12-11. Sweep jest wdrożony i uśpiony. Pierwszy mail nie został wysłany.

## Integracja

Źródłowy baseline z zadania, `72d5facb104d5888508e18d761d82ab8298b6b7b`, jest przodkiem wdrożonego commita. Na starcie `origin/production` był o jeden commit dokumentacyjny dalej (`894df6b`). Przed commitem doszedł niezależny HOTFIX-04 importu seryjnego (`2d2c343` na DS723, dokumentacja w `8a0fd7a`). Różnica nie dotykała powiadomień. Migracja baseline dostała własne id `w3x4y5z6a7b8` i wskazuje na rewizję HOTFIX-04 `v2w3x4y5z6a7`. Pliki kreatora i importera seryjnego nie były edytowane.

## Co jest na produkcji

Auto i ręczny sync nadal tylko zapisują faktury, dopóki tryb to `TRIGGERED`. W `.env.production` nie ma `PURCHASE_NOTIFICATION_MODE`, a domyślna wartość kodu to `TRIGGERED`. Ręczny sync w tym trybie zachowuje dotychczasową kolejkę. Ścieżka `SWEEP` jest w kodzie: po udanym auto 08:00/14:00/20:00 robi jeden niemutowalny batch ze wspólnego poolu. Pusty pool nie tworzy maila. Niepełna sesja nie uruchamia sweepu.

Pool to faktury zakupowe KSeF spoza skutecznego payloadu `SENT`/`SMTP_ACCEPTED` i spoza baseline. Czas ostatniego maila nie jest granicą. Baseline ma 80 id z powodem `LEGACY_PRE_NOTIFICATION_TRACKING`. Nie powstały sztuczne rekordy `SENT`. Daty faktur nie były zmieniane.

Watchdog czyta ten sam JSON (`python -m app.services.purchase_notification_pool`). Nie ma własnego SQL poolu. Zuch nie zmienia `pool_count`.

## Weryfikacja po migracji

API, worker i baza są healthy. Runtime to `0718724d02d88644eaa5eb3b9559bb4cce9eb934`. Head schematu to `w3x4y5z6a7b8`. Baseline ma 80 unikalnych wierszy i checksum `cbd6b0aa855e52a8ec651eb418d0fa4a8c43d56559aa998049fb4effbc54af21`. Pool ma count 2 i checksum `17fd4792b53bc96d0d585e229fbd0855dced06dec1fab36682705dfcab2ed5b2`, zgodny z parą 2026-09-22 i 2026-12-09. Ten sam checksum zwraca parser watchdoga. Powiadomień jest nadal 92, wszystkie `SENT`. Frontend nie był przebudowywany, bo ten deploy nie zmienia plików kreatora.

Rollback kodu przy `TRIGGERED` przywraca dotychczasową ścieżkę. Tabeli baseline nie należy wycofywać przy zwykłym rollbacku.

Następny krok wymaga osobnej zgody: ustawienie `PURCHASE_NOTIFICATION_MODE=SWEEP` i jeden zbiorczy mail dla tych dwóch faktur.

```
STATUS: COMPLETE
VERDICT: READY_FOR_SWEEP_ACTIVATION_AND_FIRST_TWO_INVOICE_NOTIFICATION_APPROVAL
SOURCE_BASELINE_SHA: 72d5facb104d5888508e18d761d82ab8298b6b7b
FINAL_IFG_SHA: 0718724d02d88644eaa5eb3b9559bb4cce9eb934
FINAL_GUARDIAN_SHA: b3590cfffe679e826344df6302903a6e61b7d1d9
PROD_RUNTIME_SHA: 0718724d02d88644eaa5eb3b9559bb4cce9eb934
SCHEMA_HEAD: w3x4y5z6a7b8
NOTIFICATION_MODE: TRIGGERED
LEGACY_BASELINE_COUNT: 80
LEGACY_BASELINE_CHECKSUM: cbd6b0aa855e52a8ec651eb418d0fa4a8c43d56559aa998049fb4effbc54af21
POOL_COUNT: 2
POOL_CHECKSUM: 17fd4792b53bc96d0d585e229fbd0855dced06dec1fab36682705dfcab2ed5b2
POOL_DATES_REDACTED: 2026-09-22, 2026-12-09
DEC22SEP_PRESENT: YES
DEC09_PRESENT: YES
IMMEDIATE_MANUAL_EMAIL_ACTIVE: YES
SWEEP_IMPLEMENTED: YES
SWEEP_ACTIVE: NO
IFG_WATCHDOG_CONTRACT_MATCH: YES
MESSAGE_ID_SUPPORTED: YES
TARGETED_TESTS: PASS
FULL_IFG_TESTS: 1721 passed
WATCHDOG_TESTS: 28 passed
SERIAL_INVOICE_TESTS: PASS
BACKFILL_SENT: NO
FIRST_SWEEP_SENT: NO
REAL_IMESSAGE_TEST_SENT: NO
CROSS_STREAM_OVERLAP: NO
TEMP_WORKTREE_REMOVED: YES
SAFE_NEXT_ACTION: Human approval before PURCHASE_NOTIFICATION_MODE=SWEEP and before the first collective mail for the two invoices.
GENERATED_REPORTS: docs/reports/2026-12-11_GWO-IFG-PURCHASE-NOTIFICATION-SWEEP-IMPLEMENTATION.md
```
