# GWO-IFG-PURCHASE-NOTIFICATION-CONSISTENCY-FIX — 2026-12-10

Naprawa jest na produkcji. Backfill nie wyszedł. Licznik faktur zakupu spoza skutecznego payloadu wynosi 82, więc zadanie kończy się na `BACKFILL_COUNT_MISMATCH`, a nie na zgodzie na jeden mail.

## Co wdrożono

Ręczny i automatyczny sync zakupów korzystają z tej samej funkcji kolejki. Batch powstaje tylko wtedy, gdy sync zakończył się poprawnie, `saved > 0`, kompletność jest potwierdzona i nie jest to dry-run. Archiwizacja XML/PDF, render i techniczny backfill źródła nie są operacjami `PURCHASE_SYNC_AUTO` ani `PURCHASE_SYNC_MANUAL`, więc nie kolejkują maila.

Idempotencja jest hashem posortowanego zbioru id faktur, bez typu triggera. Drugi sync tego samego zbioru nie tworzy drugiego batcha. Nowy rekord dostaje status `QUEUED`. Po przyjęciu przez SMTP status to `SMTP_ACCEPTED`, z zapisanym `Message-ID`. Historyczne `SENT` zostaje w bazie i jest prezentowane jako `SMTP_ACCEPTED`. Brak `DELIVERY_CONFIRMED` nie uruchamia ponownej wysyłki.

Watchdog liczy zakup KSeF bez `import_batch_id`, którego id nie ma w żadnym niepustym payloadzie `SENT` albo `SMTP_ACCEPTED`. Nie używa już `created_at > max(notification_sent_at)`. Pusty skuteczny payload daje `UNKNOWN`, nie `HEALTHY`.

Migracja `u1v2w3x4y5z6` dodaje puste kolumny `smtp_message_id` i `idempotency_key`. Nie przepisuje starych wierszy.

## Testy

- Celowane testy powiadomień, kompletności i SMTP: 53 passed.
- Pełne `tests/unit` po rebase na `a32a4b4`: 1701 passed.
- Watchdog `tests/test_ifg_business_watchdog_v1.py`: 26 passed.

## Integracja i runtime

Przed pushem `origin/production` był `a32a4b4`. Jedyna różnica wobec przypiętego baseline `2df4626` to raport dokumentacyjny hotfixu UI. Klasyfikacja: `DOCS_ONLY`. Gałąź naprawy została zrebase'owana na ten commit i testy poszły ponownie.

PR #41 wszedł jako merge `3faef36`, commit kodu `90a9aa4`. W trakcie budowania obrazu na DS723+ do `origin/production` doszedł PR #42 (`08e2bd4`, hotfix seryjnych faktur). Nie zmienia plików powiadomień, SMTP, migracji ani watchdoga. Obraz uruchomiony po tym wdrożeniu ma te same skróty SHA-256 notyfikatora, konfiguracji i klienta SMTP co `3faef36` oraz skrót `batch_import_service.py` zgodny z `08e2bd4`. Frontend na NAS to assety hotfixu 02 (`index-CUb2aoPX.js`, 23:48), nie build z worktree naprawy.

Przed deployem runtime DS723+ był `03ad4f4`, przodkiem przypiętego baseline. Po deployu Git HEAD i działający kod to `08e2bd4`. Alembic: `u1v2w3x4y5z6`. API, worker i baza są healthy. `/health` zwraca `status=ok`.

Kanoniczny checkout nie był przełączany ani edytowany. Pliki `BatchInvoiceWizard.jsx`, `BatchInvoiceWizard.module.css` i assety podglądu nie wchodzą do tej naprawy.

## Replay tylko do odczytu

Puste skuteczne payloady: 0. Predykat nie jest `UNKNOWN`.

Faktury zakupu z numerem KSeF, bez `import_batch_id` i poza każdym skutecznym payloadem: **82**.

| Miesiąc zapisu | Liczba |
|---|---|
| 2026-06 | 64 |
| 2026-07 | 16 |
| 2026-09 | 1 |
| 2026-12 | 1 |

Jedyna grudniowa to zapis `2026-12-09 09:53:39` Europe/Warsaw. `md5(id)` zaczyna się od `96069dc97203`, `md5` numeru KSeF od `5d4de35cf9fa`. Nie występuje w żadnym `SENT` ani `SMTP_ACCEPTED`. Klucz idempotencji tego jednego id: `08d2c4106c194227c1f90f40d571d47cd19f6975d52502b3a00064d1d6c6ea1c`. Sesja ręczna pozostaje `d5a5a8a0-93a2-4bae-8f9e-897285a17a76`, job `44da4fe7-35d3-4a06-81b2-ee63c418c10b`.

Slot 2026-12-10 20:00: jeden rekord `29bb8bc9-54ab-4901-bb86-0cfed7b945e7`, status w bazie `SENT` (prezentacja `SMTP_ACCEPTED`), attempt 1, `last_error` puste, `smtp_message_id` puste, `invoice_count=1`, wysyłka 20:00:13.554. Payload to faktura o prefiksie `a33aa47e0028`. Korelacja `ec6bc63b-aeab-416c-884b-4b059836e714` ma jeden wiersz. Po deployu nie powstało żadne nowe powiadomienie. Mail z 20:00 nie był ponawiany.

## Backfill

`BACKFILL_COUNT=82`. Jeden mail dla faktury z 9 grudnia zostawiłby 81 pozostałych i nie zgadza się z bramką jednego rekordu. Nic nie zostało wysłane. Wrześniowy skrypt backfillu nie był uruchamiany.

Watchdog po wdrożeniu (`67a44d1`) na naturalnym ticku 2026-12-10T22:54:58Z otworzył `IBW-202612102000-27b004ea`: `BACKLOG_UNNOTIFIED_INVOICES`, HIGH, `backlog_unnotified=82`, `backlog_unknown=false`, slot 20:00 nadal `SENT`. Plik alertu ma `status=sent`, `rc=0`. To nie był ręczny strzał iMessage.

## Wynik

```
STATUS=STOP
VERDICT=BACKFILL_COUNT_MISMATCH
SOURCE_BASELINE_SHA=2df4626d42ab61fd3d0b55ba37fb66d610e5e7d9
PRE_DEPLOY_RUNTIME_SHA=03ad4f4a4219c031becbf42b66eefe7c43faa6a9
ORIGIN_PRODUCTION_AT_INTEGRATION=a32a4b4d5de8314c3649ecabb48851c9a38ff0d0
INTEGRATION_DRIFT_CLASSIFICATION=DOCS_ONLY
POST_DEPLOY_PRODUCTION_SHA=08e2bd41dcdb873440d45f1087e90a9fb7d1e7ee
CODE_COMMIT=90a9aa4f7450bafbefb0bacb4e5f2a340818d141
IFG_PR=https://github.com/lukaszwyszom-creator/ifg/pull/41
WATCHDOG_SHA=67a44d1b8ad08b04b9a2ca9d058863e57e90a126
WATCHDOG_PR=https://github.com/lukaszwyszom-creator/guardian/pull/93
CROSS_STREAM_FILE_OVERLAP=NO
SERIAL_INVOICE_UI_PRESERVED=YES
ALEMBIC_HEAD=u1v2w3x4y5z6
EMPTY_SUCCESS_PAYLOADS=0
BACKFILL_COUNT=82
DEC9_STILL_UNNOTIFIED=YES
SLOT_20_00_RESENT=NO
BACKFILL_SENT=NO
BACKFILL_APPROVAL_REQUIRED=NO
CANONICAL_CHECKOUT_CHANGED=NO
SERIAL_INVOICE_WIP_TOUCHED=NO
TEMP_WORKTREE_REMOVED=YES
```
