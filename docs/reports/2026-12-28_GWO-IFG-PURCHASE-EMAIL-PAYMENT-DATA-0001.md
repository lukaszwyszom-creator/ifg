# GWO-IFG-PURCHASE-EMAIL-PAYMENT-DATA-0001

Data: 2026-12-28  
Projekt: IFG  
Środowisko: Mac mini → GitHub → DS723+

STATUS: SUCCESS  
VERDICT: PASS_WITH_CONDITIONS  
SUPERVISOR_STATUS: AVAILABLE_READ_AND_WORK_CHANNEL  
SUPERVISOR_TASK_ID: GWO-IFG-PURCHASE-EMAIL-PAYMENT-DATA-0001  
ZUCH_STATUS: BLOCKED_NOT_EXECUTABLE  
ZUCH_MODEL: N/D (worker nie uruchomiony; Ollama ma qwen2.5-coder:14b, ale to nie jest wykonawca repo)  
ZUCH_TASKS_COMPLETED: 0  
GROK_ESCALATIONS: Zuch nie mógł wykonać rozpoznania, implementacji ani testów — worker STAGED_NOT_DEPLOYED, FOUNDATION_ENABLED=False, brak LaunchAgent, CLI `guardian zuch` ma tylko `complete-task`  
BASELINE_REPO_SHA: 7b60c7fecf355d1fea300c4090d4e9c3284d6bba  
BASELINE_RUNTIME_SHA: d3394bdcd1eccb806b9947e7421b0f09e71b9bbe  
FINAL_REPO_SHA: 6ca770053190bd464e57ac7f1056546ac9780e5f  
FINAL_RUNTIME_SHA: 6ca770053190bd464e57ac7f1056546ac9780e5f  
PR_NUMBER: 55  
TESTS: PASS (`bash scripts/test-ifg.sh` → 1736 passed; frontend build OK)  
DEPLOY: Guardian `deploy run --yes` zbudował i odtworzył api/worker; post-check hosta DS723+ przerwany przez Python 3.8 (`datetime.UTC`)  
API_HEALTH: PASS  
WORKER_HEALTH: PASS (healthy)  
SWEEP_STATUS: ACTIVE (`PURCHASE_NOTIFICATION_MODE=SWEEP`)  
TEST_EMAIL_SENT: NO  
IPHONE_USER_VERIFICATION: PENDING  

## RELEASE STATE

- [ ] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [ ] DEPLOYED_TO_DS723
- [x] PRODUCTION_VERIFIED

Kod aplikacji na DS723+ działa na `6ca7700`. Raport dokumentacyjny może podnieść SHA repo po osobnym merge docs; runtime aplikacji pozostaje `6ca7700`, dopóki nie będzie kolejnego deployu.

🩷 STATUS KOŃCOWY

✅ Co działa
- Powiadomienie e-mail o fakturach zakupowych pokazuje komplet pól do przelewu w układzie wiążącym.
- Kwota do zapłaty to kwota brutto dokumentu z dotychczasowego źródła `totals_json.total_gross`, wyłącznie z formatowaniem prezentacyjnym.
- Rachunek i terminy są czytane z zarchiwizowanego XML KSeF; numer KSeF z faktury zakupowej.
- Brak XML lub uszkodzony XML nie usuwa faktury z wiadomości.
- HTML i plain text; nagłówek i stopka sesji bez zmian tematu/odbiorców.
- SWEEP, health API i workera potwierdzone po recreate.

⚠️ Znane problemy
- Zuch nie wykonał pracy wykonawczej — delegowanie repo było niedostępne.
- `guardian.py deploy run` zakończył się exit 1 na zdalnym `python3 scripts/guardian.py --ksef-async-check`, bo host DS723+ ma Python 3.8.15.
- Apple Mail / iPhone: zaznaczenie jednym dotknięciem pozostaje do testu użytkownika.
- Drzewa Mac mini i DS723+ mają niezwiązany WIP / untracked; nie były czyszczone.

❌ Co nie działa
- Brak aktywnego workera Zucha do zadań repozytorium.
- Hostowy Guardian check na DS723+ nie uruchamia się na Pythonie 3.8.

A. Root cause
Dotychczasowy mail pokazywał skrót faktury bez rachunku, terminu i numeru KSeF. Dane płatności nie są w kartotece — rachunek i pełne terminy są w XML źródłowym, archiwizowanym już dla PDF. Zuch nie mógł tego zaimplementować, bo worker nie jest wdrożony.

B. Zmienione pliki
- `app/services/purchase_email_payment_fields.py`
- `app/services/purchase_email_payment_render.py`
- `app/services/purchase_sync_email_notifier.py`
- `app/integrations/email/smtp_client.py`
- `tests/unit/test_purchase_email_payment_data.py`
- `tests/unit/test_purchase_sync_email_notification.py`
- `scripts/preview_purchase_email_payment_data.py`
- `docs/reports/previews/2026-12-28_GWO-IFG-PURCHASE-EMAIL-PAYMENT-DATA-0001.html`
- zrzuty podglądu 320/375/390/430/1280

C. Deploy
Guardian `python3 scripts/guardian.py deploy run --yes`. Pull DS723+ `d3394bd` → `6ca7700`, rebuild api, recreate api/worker. Kontenery healthy. SHA local=remote `6ca7700`. Post-check hostowy FAIL (Python 3.8). Weryfikacja runtime wykonana przez health, `docker compose ps` i import renderera w kontenerze.

D. Testy
- `bash scripts/test-ifg.sh` → `[test-ifg] OK`, 1736 passed
- testy pól płatności, HTML/plain, escapowania, braku XML, niezależności od `payment_status`
- podgląd bez poziomego overflow przy 320/375/390/430/1280
- Guardian `deploy check`: PRODUKCJA ZGODNA Z LOKALNYM KODEM
- health: `{"status":"ok",...}`
- renderer w kontenerze: `1245,67` i `(skopiuj paluszkiem)`

E. Następny krok
Osobne zadanie: wysyłka testowa i weryfikacja kopiowania w Poczcie na iPhonie. Nie wysyłać historycznych powiadomień.

## Źródła pól

| Pole | Źródło | Uwagi |
| --- | --- | --- |
| Nazwa sprzedawcy | `invoices.seller_snapshot_json.name` | snapshot faktury, nie kartoteka |
| Numer własny faktury | `invoices.number_local` | |
| Data sprzedaży | `invoices.sale_date` (fallback `issue_date`) | format DD.MM.RRRR |
| Nazwa towaru/usługi | pozycje faktury, dotychczasowa obsługa wielu pozycji | pierwsza pozycja + `(+ N poz.)` |
| Kwota brutto | `invoices.totals_json.total_gross` | ta sama wartość co dotychczasowe powiadomienie |
| Termin płatności | XML `Platnosc` / `TerminPlatnosci`; fallback `invoices.due_date` | wszystkie terminy w kolejności źródłowej; opis zachowany |
| Numer rachunku | XML `RachunekBankowy` / `RachunekBankowyFaktora` | tylko usunięcie spacji; bez kartoteki |
| Numer KSeF | `invoices.ksef_reference_number` | nie numer korygowanej faktury |

Brak migracji DB. Brak ponownego pobierania z KSeF. Brak OCR/PDF.

## Przykładowy wygląd wiadomości

```
PGE Obrót S.A. | FV/123/2026 | 27.12.2026 | Energia elektryczna

Kwota do zapłaty (skopiuj paluszkiem)
1245,67

Termin płatności 10.01.2027

Nr konta do przelewu (skopiuj paluszkiem)
00000000000000000000000000

Nr faktury KSeF do przelewu (skopiuj paluszkiem)
0000000000-20261227-ABCDEF123456-AB
```

Dane fikcyjne. Podgląd: `docs/reports/previews/2026-12-28_GWO-IFG-PURCHASE-EMAIL-PAYMENT-DATA-0001.html`.

## Brak logiki rozliczania płatności

Kwota nie zależy od `payment_status`, wpłat, salda ani modułu płatności. Faktura `paid` nadal pokazuje brutto dokumentu. Brak etykiety ZAPŁACONO.

## SWEEP

Nie zmieniano trybu SWEEP, harmonogramu, puli, baseline, deduplikacji, retry, SMTP, odbiorców ani tematu. Produkcja: `PURCHASE_NOTIFICATION_MODE=SWEEP`. Jedna zbiorcza wiadomość na sesję.

## SUPERVISOR

- Dostępność: HTML `:8790`, gateway `:8791`, collect działa.
- Workflow: `guardian supervisor work record-fields` do `GUARDIAN_SUPERVISOR_WORK_DIR`.
- Start event: `gwo-ifg-purchase-email-payment-data-0001-start`.
- `auto_execute=false`, `max_model_calls_per_day=0`. AUTO_RUN nie był włączany.
- Integracja IFG: obserwacja produkcji, bez wykonawcy Zuch dla tego GWO.

## ZUCH

- LaunchAgent: brak.
- Release workera: `STAGED_NOT_DEPLOYED`, `FOUNDATION_ENABLED=False`, `DORMANT_CLIENT.wired=False`.
- CLI produkcyjne: tylko `guardian zuch complete-task`.
- Wykonane lokalnie przez Zucha: 0 zadań repo.
- Użyty mechanizm Zucha: `guardian reports scan` (Report Gateway, tylko klasyfikacja dokumentów, PARTIAL, bez analizy kodu płatności).
- Ollama API zdrowe; modele dostępne; werdykt `OLLAMA_HEALTH_IS_NOT_WORKER_INTEGRATION`.
- Czas pracy Zucha: N/D. Tokeny/koszty: N/D.

## GROK

- Koordynacja, rejestracja Supervisora, pomiar blokady Zucha.
- Eskalacja: implementacja, testy, preview, review, PR, deploy — bo Zuch nie mógł wykonać etapów repo.
- Review: źródła danych, brak obliczeń biznesowych, kwota = brutto, integralność rachunku/KSeF, brak regresji SWEEP w testach jednostkowych.

## Znane ograniczenia

- iPhone Mail nie był testowany na urządzeniu.
- Host DS723+ `python3` 3.8 blokuje zdalne `scripts/guardian.py`.
- Jeśli XML nie zawiera rachunku, mail pokazuje `Brak danych` i nie uzupełnia z kartoteki.
- Nie wysłano wiadomości testowej.

## Decyzje dla ChatGPT

Brak.
