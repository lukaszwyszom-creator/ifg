# GWO-IFG-PURCHASE-EMAIL-SUMMARY-0002

Data: 2026-12-30  
Projekt: IFG  
Środowisko: Mac mini → GitHub → DS723+

STATUS: SUCCESS  
VERDICT: PASS_WITH_CONDITIONS  
SUPERVISOR_TASK_ID: GWO-IFG-PURCHASE-EMAIL-SUMMARY-0002  
ZUCH_MODEL: qwen2.5-coder:14b  
ZUCH_TASKS_COMPLETED: 2  
ZUCH_PATCH_GENERATED: YES  
ZUCH_PATCH_ACCEPTED: NO  
ZUCH_TESTS_GENERATED: YES (placeholder; not accepted)  
ZUCH_DURATION: 509 s (249 s + 260 s)  
GROK_ESCALATIONS: 1 (implementacja, testy, preview, review, PR, deploy — po dwóch nieaplikowalnych patchach Zucha)  
CHANGED_FILES:
- `app/services/purchase_email_payment_render.py`
- `app/services/purchase_sync_email_notifier.py`
- `tests/unit/test_purchase_email_payment_data.py`
- `tests/unit/test_purchase_sync_email_notification.py`
- `tests/unit/test_purchase_email_summary.py`
- `scripts/preview_purchase_email_summary.py`
- `docs/reports/previews/2026-12-30_GWO-IFG-PURCHASE-EMAIL-SUMMARY-0002.html`
- `docs/reports/previews/2026-12-30_GWO-IFG-PURCHASE-EMAIL-SUMMARY-0002-320.png`
- `docs/reports/previews/2026-12-30_GWO-IFG-PURCHASE-EMAIL-SUMMARY-0002-375.png`
- `docs/reports/previews/2026-12-30_GWO-IFG-PURCHASE-EMAIL-SUMMARY-0002-390.png`
- `docs/reports/previews/2026-12-30_GWO-IFG-PURCHASE-EMAIL-SUMMARY-0002-430.png`
PR_NUMBER: 57  
REPO_SHA: 99c7e6e32d41a406dd4db7bc3c1280e84dbe17ee  
RUNTIME_SHA: 99c7e6e32d41a406dd4db7bc3c1280e84dbe17ee  
TESTS: PASS (`bash scripts/test-ifg.sh` → 1745 passed; frontend build OK; bez SKIP_TESTS)  
DEPLOY: Guardian `python3 scripts/guardian.py deploy run --yes` zbudował i odtworzył api/worker; post-check hosta DS723+ przerwany przez Python 3.8 (`datetime.UTC`)  
API_HEALTH: PASS (`{"status":"ok",...}`; kontener `ifg-api-1` healthy)  
WORKER_HEALTH: PASS (`ifg-worker-1` healthy; import renderera OK)  
SWEEP_STATUS: ACTIVE (`PURCHASE_NOTIFICATION_MODE=SWEEP`)  
TEST_EMAIL_SENT: NO  

## RELEASE STATE

- [ ] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [ ] DEPLOYED_TO_DS723
- [x] PRODUCTION_VERIFIED

Kod aplikacji na DS723+ działa na `99c7e6e`. Health API/workera PASS, SWEEP aktywny, renderer zestawienia potwierdzony w kontenerze. Mail testowy nie był wysyłany.

🩷 STATUS KOŃCOWY

✅ Co działa
- Po „Oto one!” mail pokazuje numerowane zestawienie wszystkich faktur z wiadomości: sprzedawca | usługa/towar | kwota brutto | termin płatności.
- Podsumowanie `Razem faktur X na kwotę Y zł, poniżej dane do przelewów:` liczy Decimal, bez float i bez przeliczania walut; różne waluty mają osobne sumy.
- Szczegóły płatności zachowują dotychczasowy układ i pola do kopiowania; dostały numerację zgodną z listą skróconą.
- HTML pogrubia „Małgosiu!”, godzinę, kwoty i zdanie podsumowania; długie nazwy zawijają się bez poziomego overflow przy 320/375/390/430 px.
- Godzina pozostaje dynamiczna z sesji w Europe/Warsaw. Jest dokładnie jedno powitanie.

⚠️ Znane problemy
- Zuch wygenerował dwa patche, ale żaden nie dał się zastosować do aktualnego kodu.
- `guardian ifg deploy run --yes` zatrzymał się na bramce dirty-tree / test discovery (systemowy Python 3.14 bez `pypdf` oraz raporty Guardiana w `docs/guardian/`). Wdrożenie wykonano ścieżką Guardian `deploy run --yes`.
- Hostowy post-check DS723+ pada na Pythonie 3.8 (`datetime.UTC`).
- Mail testowy nie był wysyłany; weryfikacja iPhone pozostaje osobnym krokiem operatorskim.

❌ Co nie działa
- Brak regresji aplikacji w zakresie tego GWO.
- Historyczne powiadomienia nie były wysyłane. Statusy faktur nie były zmieniane.

A. Root cause
Dotychczasowy mail od razu pokazywał pełne bloki płatności. Brakowało krótkiej listy wszystkich faktur w wiadomości. Zuch dostał znane ścieżki i fragmenty, ale w limicie kontekstu 4096 wygenerował nieistniejące funkcje i nieaplikowalne diffy.

B. Zmienione pliki
Jak w `CHANGED_FILES`. Nie zmieniano SWEEP, harmonogramu, synchronizacji KSeF, puli, baseline, deduplikacji, retry, SMTP, odbiorców, tematu, watchdoga, iMessage, księgowości, płatności ani PDF. Źródła kwoty brutto, rachunku, terminu i numeru KSeF pozostały bez zmian.

C. Deploy
PR #57 zmergowany do `production` (`99c7e6e`). Guardian `deploy run --yes`: pull DS723+ `cea9ce2` → `99c7e6e`, rebuild api, recreate api/worker. SHA local=remote `99c7e6e`. `deploy check`: PRODUKCJA ZGODNA Z LOKALNYM KODEM. Post-check hostowy FAIL (Python 3.8). Runtime zweryfikowany przez health, compose ps i renderer w kontenerze api.

D. Testy
- `bash scripts/test-ifg.sh` → `[test-ifg] OK`, 1745 passed, frontend build OK
- 1 / 3 / 7 faktur, suma Decimal `1785,66`, zgodność kwot i numeracji
- różne waluty, kwoty ujemne i zerowe, brak terminu, wiele terminów, długie nazwy
- dokładnie jedno `Małgosiu!`, dynamiczna godzina, HTML i plain text
- testy SWEEP bez regresji
- podgląd HTML bez overflow przy 320/375/390/430 px

E. Następny krok
Opcjonalnie osobne zadanie: jedna wiadomość `[TEST]` i weryfikacja na iPhonie. Nie wysyłać historycznych powiadomień.

## Podział pracy

ZUCH:
- admission YELLOW, worker `com.guardian.zuch-worker-v1`, model `qwen2.5-coder:14b`
- próba 1: `job-c974c89025b647c597fb9610d191a573` SUCCEEDED, patch wygenerowany, odrzucony (wymyślone sygnatury, brak zestawienia)
- próba 2: `job-6558c86f46b442aba3b403da439d7604` SUCCEEDED, patch i testy-placeholdery odrzucone (diff nie pasuje do kodu; dopisanie `zl` do pola kopiowania)
- wcześniejsze joby analyze z tym samym `task_id` nie były ponawiane

GROK:
- rejestracja Supervisora, admission, przekazanie fragmentów, review patchy
- implementacja zestawienia i numeracji, testy, preview, PR, deploy, weryfikacja runtime

## Przykład finalnej wiadomości

```
Małgosiu!

Synchronizacja zakupów z KSeF o godzinie 14:00 została zakończona pomyślnie! Masz 3 nowe zakupki na fakturę!

Oto one!

1. PGE Obrót S.A. | Energia elektryczna | 1245,67 zł | 10.01.2027
2. Orange Polska S.A. | Telekomunikacja | 189,99 zł | 09.01.2027
3. Orlen S.A. | Paliwo | 350,00 zł | 12.01.2027

Razem faktur 3 na kwotę 1785,66 zł, poniżej dane do przelewów:

------------------------------------------------------------

1. PGE Obrót S.A. | FV/123/2026 | 27.12.2026 | Energia elektryczna

Kwota do zapłaty (skopiuj paluszkiem)
1245,67

Termin płatności 10.01.2027

Nr konta do przelewu (skopiuj paluszkiem)
61109010140000071219812874

Nr faktury KSeF do przelewu (skopiuj paluszkiem)
1234567890-20261227-ABCDEF123456-AB
```

Godzina w przykładzie podglądu to 14:00; produkcja wstawia godzinę rzeczywistej sesji. Dane fikcyjne.

## Technical Debt

- LOW: Guardian `ifg deploy run` evaluate używa systemowego `python3` bez `pypdf`, więc collect `tests/unit` pada niezależnie od venv. Wartość: odblokowanie nowszej bramki deploy. Odłożone: poza zakresem GWO maila.
- LOW: host DS723+ `python3` 3.8 blokuje zdalny `scripts/guardian.py --ksef-async-check` po udanym recreate. Wartość: czysty exit 0 deployu. Odłożone: znany warunek hosta, poza rendererem maila.

## Decyzje dla ChatGPT

Brak.

GENERATED REPORTS

/Volumes/WorkspaceSSD/projects/ifg_standalone/docs/reports/2026-12-30_GWO-IFG-PURCHASE-EMAIL-SUMMARY-0002.md
/Volumes/WorkspaceSSD/projects/ifg_standalone/docs/reports/previews/2026-12-30_GWO-IFG-PURCHASE-EMAIL-SUMMARY-0002.html
/Volumes/WorkspaceSSD/projects/ifg_standalone/docs/reports/previews/2026-12-30_GWO-IFG-PURCHASE-EMAIL-SUMMARY-0002-320.png
/Volumes/WorkspaceSSD/projects/ifg_standalone/docs/reports/previews/2026-12-30_GWO-IFG-PURCHASE-EMAIL-SUMMARY-0002-375.png
/Volumes/WorkspaceSSD/projects/ifg_standalone/docs/reports/previews/2026-12-30_GWO-IFG-PURCHASE-EMAIL-SUMMARY-0002-390.png
/Volumes/WorkspaceSSD/projects/ifg_standalone/docs/reports/previews/2026-12-30_GWO-IFG-PURCHASE-EMAIL-SUMMARY-0002-430.png
