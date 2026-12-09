# GWO-IFG-CONTRACTOR-MANUAL-0001

**Data:** 2026-12-09  
**Branch:** `gwo/ifg-contractor-manual-0001` → `production`  
**Cel:** Ręczne dodanie kontrahenta przy braku wyniku REGON (wystawianie/edycja FV sprzedaży)

---

## STATUS

**DEPLOYED_TO_DS723** (oczekiwanie na akceptację użytkownika przed PRODUCTION_VERIFIED)

## VERDICT

PASS — lokalnie (unit + browser E2E simple/advanced) oraz deploy DS723+ na `5d06088` z health OK. Backend `create_manual` + ochrona MANUAL przed REGON + UI CTA/formularz. **PRODUCTION_VERIFIED** dopiero po akceptacji użytkownika.

## BASELINE_REPO_SHA

`59e6bcbc832fb82885778dad1ffa1fde23855f1c`

## BASELINE_RUNTIME_SHA

`d5b87116c5bbc407b9b32d82937e254d9e8b3b9a` (DS723+ przed deployem; delta docs-only względem repo tip `59e6bcb`)

## EXISTING_BACKEND_REUSED

TAK — `ContractorService.create_manual`, `POST /api/v1/contractors/`, `contractorsApi.createManual`, snapshot → FA(3) `Podmiot2`. Bez migracji DB.

## MANUAL_CONTRACTOR_UI

PASS — po 404 REGON: komunikat „Nie znaleziono kontrahenta w REGON”, przycisk „Dodaj kontrahenta ręcznie”, link MF `https://sprawdznip.podatki.gov.pl/`. Osobny komunikat przy niedostępności REGON (502).

## NIP_VALIDATION

PASS — normalizacja + długość + suma kontrolna (frontend `nip.js` + backend `_validate_nip_or_raise` + Pydantic schema). Komunikat nie twierdzi o nadaniu NIP przez KAS.

## DUPLICATE_PROTECTION

PASS — `ConflictError` 409 gdy NIP już istnieje w IFG (API lokalnie: HTTP 409).

## LOCAL_CONTRACTOR_REUSE

PASS — po zapisie ręcznym `GET /by-nip/{nip}` zwraca `source=manual` bez REGON (cache fresh dla MANUAL).

## REGON_OVERWRITE_PROTECTION

PASS — `source=manual` zawsze świeży; przy `force_refresh` REGON nie nadpisuje pól (status `regon_available_manual_kept` / `not_found` bez zmiany name/adresu). Dowód: refresh `8500000007` → nadal `manual` / ta sama nazwa.

## NEW_INVOICE_VERIFIED

PASS — browser: Nowa faktura → REGON miss → ręczne dodanie → zapis FV/1/12/2026.

## EDIT_INVOICE_VERIFIED

PASS — Simple + Advanced: Edycja otwiera formularz z nabywcą ręcznym i pozycją `MANUAL-E2E`.

## FORM_DATA_PRESERVED

PASS — pozycja/cena wpisane przed dodaniem kontrahenta zachowane po zapisie kontrahenta i po reopen/edycji. Anuluj formularza ręcznego nie czyści FV.

## FA3_XML_VALID

PASS — lokalnie wygenerowany XML FA(3): Podmiot2 NIP `8500000007`, nazwa ręczna, AdresL1 `Testowa 12, 00-001 Warszawa`. Asset: `invoice-FV-1-12-2026-fa3.xml`. Bez transmisji produkcyjnej KSeF.

## PDF_REGRESSION

PASS — `GET /invoices/{id}/pdf` → PDF 1.7, 14661 B (`invoice-FV-1-12-2026.pdf`).

## JAVASCRIPT_ERRORS

0 (sesja przeglądarki Cursor — brak pageerror / black screen).

## BROWSER_E2E

PASS — rzeczywiste wpisywanie NIP/pól/pozycji; simple + advanced; cancel; save; reopen; PDF; FA3.

## ACCOUNTING_DATA_UNCHANGED

PASS (read-only po deploy, bez tworzenia danych testowych na prod):
- `contractors` = 82
- `invoices` = 284
- `manual_contractors` (source/status manual) = 0

## FINAL_REPO_SHA

`5d060883652163357153a8a86f95047e3e465a90` (merge PR #21 → `production`)

## FINAL_RUNTIME_SHA

`5d060883652163357153a8a86f95047e3e465a90` — DS723+ remote HEAD + `deploy-ds723` zakończony na tym SHA; image `ifg-api:latest` = `sha256:235f43b849e9e07024f7c33ed5662af7e05f23d29e99f4392c98ba5f2e0b78db` (build 2026-12-09 23:37 CET). Kontener zawiera `ContractorService.create_manual` z `_validate_nip_or_raise` + `source=manual`.

## PRODUCTION_HEALTH

PASS — `guardian prod health`: api/worker/db **healthy**; `GET /health` → `status=ok`, `environment=production`, REGON configured. `guardian deploy check`: branch+commit zgodne (local=DS723=`5d06088`), werdykt **PRODUKCJA ZGODNA Z LOKALNYM KODEM**.

Uwaga kosmetyczna: WT DS723 pokazuje `M` na `contractors.py` / `contractor.py` wyłącznie przez CRLF↔LF (diff treściowy pusty poza końcami linii); runtime idzie z obrazu Dockera, nie z tych plików WT.

## KNOWN_ISSUES

- GDD-0025/0026/0027 nadal OPEN (nie realizowane w tym GWO).
- Pełna suite pytest ma preexisting failures — deploy z `SKIP_TESTS=1` po GWO-scoped PASS (21 testów) + zgodności z baseline (GDD-0025).
- Label OCI `ifg.git.commit=unknown` w obrazie — identyfikacja runtime przez remote HEAD + image digest z logu deploy.

## RELEASE STATE

- [ ] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [x] DEPLOYED_TO_DS723
- [ ] PRODUCTION_VERIFIED


---

## Zrzuty UI

Katalog: `docs/reports/assets/gwo-ifg-contractor-manual-0001/`

| Plik | Treść |
|---|---|
| `02-regon-miss-cta.png` | Miss REGON + CTA + link MF |
| `05-manual-form-filled.png` | Formularz ręczny wypełniony |
| `10-edit-reopen.png` | Edycja simple po zapisie |
| `11-advanced-edit.png` | Edycja advanced |
| `invoice-FV-1-12-2026.pdf` | PDF lokalny |
| `invoice-FV-1-12-2026-fa3.xml` | FA(3) lokalny |

---

🩷 STATUS KOŃCOWY

✅ Co działa
- Ręczne dodanie kontrahenta w kontekście FV (simple/advanced)
- Walidacja NIP FE+BE, duplikaty 409, reuse lokalny, ochrona przed REGON
- FA(3) + PDF dla FV z ręcznym nabywcą (lokalnie)

⚠️ Znane problemy
- GDD-0025 (SKIP_TESTS / pełna suite) nadal otwarte

❌ Co nie działa
- Brak (w zakresie GWO)

### A. Root cause
API `createManual` istniało, ale UI nie udostępniało CTA/formularza; refresh REGON mógł nadpisać MANUAL; brak checksum na create.

### B. Zmienione pliki
- `app/services/contractor_service.py`, `app/schemas/contractor.py`, `app/api/routers/contractors.py`
- `frontend-react/src/components/invoice/InvoiceForm.jsx` (+ CSS)
- `frontend-react/src/utils/nip.js` (+ testy)
- testy unit + raport/assety

### C. Deploy
Merge PR #21 → `production` (`5d06088`) → `SKIP_TESTS=1 bash scripts/deploy-ds723.sh` exit 0; alembic head; health OK; bez tworzenia danych na prod.

### D. Testy
Unit/GWO-scoped PASS (contractor manual/fa3/nip + FE); browser E2E PASS; post-deploy: Guardian deploy check + prod health PASS; DB counts read-only.

### E. Następny krok
Przegląd UI na produkcji przez użytkownika → akceptacja → nadanie `PRODUCTION_VERIFIED`.

## Decyzje dla ChatGPT

Brak.
