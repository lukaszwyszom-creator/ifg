# GWO-IFG-GUARDIAN-SMTP-DRY-RUN-0001

Data: 2026-12-30  
Projekt: IFG  
Środowisko: Mac mini → GitHub → DS723+ (kod Guardiana; bez przebudowy kontenerów IFG)

STATUS: SUCCESS_WITH_CONDITIONS  
VERDICT: PASS_WITH_CONDITIONS  
ROOT_CAUSE: `ifg smtp test --dry-run` ustawiało `ExecutionMode.DRY_RUN` i omijało `--yes`, ale `TestSendStage.interpret` oraz `ConnectivityStage.interpret` nie sprawdzały `ctx.mode`. Silnik workflow uruchamia `interpret()` także w dry-run; dry-run symuluje tylko mutujące intencje. Etapy SMTP używają `NoOpIntent` i wykonywały prawdziwy transport w `interpret()`.  
ZUCH_PATCH_GENERATED: NO  
ZUCH_PATCH_ACCEPTED: NO  
ZUCH_TEST_ACCEPTED: NO  
GROK_ESCALATION: YES  
DRY_RUN_TRANSPORT_CALLS: 0  
REAL_SMTP_CONNECTIONS: 0  
REAL_EMAILS_SENT: 0  
TESTS: PASS (`bash scripts/test-ifg.sh` → 1752 passed; frontend build OK)  
PR_NUMBER: 59  
REPO_SHA: 74168eabf44c30558a149a0a76674cb29c0bc451  
DEPLOY: Guardian source updated on Mac mini and DS723+ (`git pull` production). IFG api/worker containers not rebuilt.  
KNOWN_LIMITATIONS:
- Zdalny dry-run nadal może użyć SSH do odczytu `.env.production`; to nie jest połączenie SMTP.
- `ifg smtp check` nie ma `--dry-run` i nadal sonduje SMTP w trybie LIVE.
- Host DS723+ `python3` 3.8 nie uruchamia CLI Guardiana (`datetime.UTC`).
- Jedyna próba Zucha została odrzucona przed inference: `SECRET_PATH` na ścieżce `env_reload`.
- `WorkflowDefinition.requires_yes` nie jest egzekwowane przez silnik; `--yes` egzekwuje `execute_ifg_smtp`.

## RELEASE STATE

- [ ] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [ ] DEPLOYED_TO_DS723
- [x] PRODUCTION_VERIFIED

Zmiana dotyczy narzędzi Guardiana IFG. Źródło na Mac mini i DS723+ jest na `74168ea`. Kontenery aplikacji IFG nie były przebudowywane. Weryfikacja: testy jednostkowe z atrapami SMTP, `guardian version` na Mac mini, obecność poprawki w plikach na DS723+.

🩷 STATUS KOŃCOWY

✅ Co działa
- Dry-run SMTP nie wywołuje `send_test_mail`, `run_connectivity_checks`, `smtplib.SMTP` ani DNS.
- Wynik dry-run: `dry_run: true`, `sent: false`, `would_send` zależne od lokalnej walidacji konfiguracji.
- Błędna konfiguracja w dry-run nie wysyła i ustawia `would_send: false`.
- LIVE nadal wymaga `--yes` i korzysta z dotychczasowej wysyłki.
- `--yes` razem z `--dry-run` jest dozwolone przez CLI; dry-run ma pierwszeństwo i nie wysyła.
- Testy regresyjne mają rzeczywiste asercje; placeholdery nie były akceptowane.

⚠️ Znane problemy
- Zuch nie wykonał patcha: job `job-ed201eae7f754b3d97fb7554100d22c1` FAILED/`SECRET_PATH`.
- CLI Guardiana na hoście DS723+ nadal pada na Pythonie 3.8.
- W tym GWO nie uruchamiano `ifg smtp test` na prawdziwym SMTP, także po poprawce.

❌ Co nie działa
- Brak regresji w zakresie dry-run SMTP po poprawce.
- W ramach zadania nie wysłano żadnej wiadomości i nie otwarto połączenia SMTP.

A. Root cause
Help CLI obiecywał „Validate only — do not send”. Moduł ustawiał dry-run i zwalniał z `--yes`. `TestSendStage` i tak wołał `send_test_mail`. `ConnectivityStage` i tak łączył się z SMTP, robił STARTTLS i AUTH. Dlatego incydent z 2026-12-30 wysłał `IFG SMTP Test` do dwóch odbiorców bez `--yes`.

Dlaczego wysyłka była możliwa bez `--yes`:
```python
if mode == "test" and not dry_run and not assume_yes:
    raise RuntimeError("SMTP test requires --yes (or --dry-run)")
```
`--dry-run` zastępował potwierdzenie, ale nie blokował transportu.

B. Zmienione pliki
- `scripts/ifg_guardian/plugins/ifg/smtp/stages.py`
- `scripts/ifg_guardian/plugins/ifg/smtp/models.py`
- `scripts/ifg_guardian/plugins/ifg/smtp/aggregation.py`
- `scripts/ifg_guardian/plugins/ifg/smtp/report.py`
- `tests/unit/test_guardian_smtp_workflow.py`
- `docs/reports/2026-12-30_GWO-IFG-GUARDIAN-SMTP-DRY-RUN-0001.md`

Nie zmieniano renderera powiadomień zakupowych, SWEEP, odbiorców, konfiguracji SMTP, synchronizacji KSeF ani infrastruktury Zucha.

C. Deploy
PR #59 zmergowany do `production` (`74168ea`). Mac mini: `production` fast-forward, `IFG Guardian 3.0.0-alpha.1`, poprawka obecna w `stages.py`. DS723+: `git pull` `99c7e6e` → `74168ea`, poprawka obecna w plikach Guardiana. Kontenery `ifg-api-1` / `ifg-worker-1` pozostały healthy, bez rebuild. Hostowy `python3 scripts/guardian.py version` na DS723+ FAIL (Python 3.8).

D. Testy
- `tests/unit/test_guardian_smtp_workflow.py`: dry-run bez transportu, dry-run bez sieci, `sent is False`, zła konfiguracja bez wysyłki, LIVE z mockiem, LIVE bez `--yes` zablokowany, dry-run + `--yes` bez wysyłki
- `bash scripts/test-ifg.sh` → `[test-ifg] OK`, 1752 passed, frontend build OK
- Atrapy: `send_test_mail`, `run_connectivity_checks`, `smtplib.SMTP`, `socket.getaddrinfo`
- `REAL_SMTP_CONNECTIONS: 0`, `REAL_EMAILS_SENT: 0`

E. Następny krok
Nie uruchamiać `ifg smtp test --yes` bez osobnego GWO. Po poprawce operatorski dry-run można wykonać dopiero po świadomej decyzji; to GWO zabraniało prawdziwego SMTP.

## Audyt uzupełniający SMTP

| Etap | DRY_RUN przed poprawką | Po poprawce | Uwagi |
|------|------------------------|-------------|-------|
| InitStage | brak SMTP | bez zmian | tylko inicjalizacja stanu |
| PreflightStage | SSH do DS723+ w trybie remote | bez zmian | SSH, nie SMTP; raportowane osobno |
| ConfigStage | lokalny plik albo SSH odczyt `.env.production` | bez zmian | lokalna walidacja dozwolona |
| ConnectivityStage | zawsze `run_connectivity_checks` (DNS/TCP/TLS/AUTH) | dry-run pomija transport | to był drugi kanał prawdziwego SMTP |
| TestSendStage | zawsze `send_test_mail` | dry-run nie wysyła | przyczyna incydentu |
| SummaryStage | zapis raportu lokalnego | bez zmian | brak kolejki wysyłki |
| `ifg smtp check` | brak flagi `--dry-run` | bez zmian | osobny workflow LIVE |

Dodatkowe ustalenia:
- Silnik nie pomija `interpret()` w dry-run.
- Check workflow nie wysyła maila, ale nadal sonduje SMTP.
- Remote dry-run nadal może zestawić SSH; wymaganie GWO dotyczyło SMTP.

## Podział pracy

ZUCH:
- admission YELLOW, worker `com.guardian.zuch-worker-v1`, model `qwen2.5-coder:14b`
- jedna próba: `job-ed201eae7f754b3d97fb7554100d22c1`
- wynik: FAILED, `SECRET_PATH`, `denied: true`, brak inference, brak patcha, brak testów
- przyczyna odmowy: seed `scripts/ifg_guardian/plugins/ifg/env_reload/stages.py` — człon `env_reload` wpada w filtr nazw sekretów
- drugiej próby nie było

GROK:
- rejestracja Supervisora, przygotowanie fragmentów, enqueue, review odmowy
- implementacja dry-run, testy z atrapami, audyt etapów, PR, merge, aktualizacja źródeł Guardiana

## Technical Debt

- HIGH: filtr Zucha `SECRET_PATH` blokuje legalną ścieżkę `env_reload`. Wartość: Zuch może czytać przykład poprawnego dry-run. Odłożone: bez zmian infrastruktury Zucha.
- MEDIUM: `ifg smtp check` nie ma bezpiecznego dry-run i nadal łączy się z SMTP. Wartość: walidacja bez AUTH. Odłożone: poza incydentem `smtp test --dry-run`.
- LOW: host DS723+ Python 3.8 nie uruchamia CLI Guardiana. Wartość: lokalna weryfikacja `guardian version` na hoście. Odłożone: znany warunek hosta; kod źródłowy i tak został zaktualizowany.

## Decyzje dla ChatGPT

1. Czy po tej poprawce operator może wykonać `ifg smtp test --dry-run` jako kontrolę instalacji, skoro to GWO zabraniało prawdziwego SMTP i kontrola po zmianie opierała się na testach z atrapami?
2. Czy `ifg smtp check` ma dostać osobne GWO, żeby też nie łączyć się z SMTP w trybie symulacji?

GENERATED REPORTS

/Volumes/WorkspaceSSD/projects/ifg_standalone/docs/reports/2026-12-30_GWO-IFG-GUARDIAN-SMTP-DRY-RUN-0001.md
