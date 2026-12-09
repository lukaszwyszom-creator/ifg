# GWO-IFG-CONTRACTOR-MANUAL-0001

**Data:** 2026-12-09  
**Branch:** `gwo/ifg-contractor-manual-0001` → `production`  
**Cel:** Ręczne dodanie kontrahenta przy braku wyniku REGON (wystawianie/edycja FV sprzedaży)

---

## STATUS

**DEPLOYED_TO_DS723** (oczekiwanie na akceptację użytkownika przed PRODUCTION_VERIFIED)

## VERDICT

PASS — implementacja w `production` (PR #21), deploy DS723+ na image z `5d06088`, ponowna weryfikacja na **czystym lokalnym buildzie** (`docker-api` `sha256:60c4f89f…`, bez hot-patchy) + uzupełnione E2E (miss / unavailable / REGON hit / cancel / edit simple+advanced / FA3 / PDF). **PRODUCTION_VERIFIED** dopiero po akceptacji użytkownika.

## BASELINE_REPO_SHA

`59e6bcbc832fb82885778dad1ffa1fde23855f1c`

## BASELINE_RUNTIME_SHA

`d5b87116c5bbc407b9b32d82937e254d9e8b3b9a` (DS723+ przed deployem; delta docs-only względem repo tip `59e6bcb`)

## EXISTING_BACKEND_REUSED

TAK — `ContractorService.create_manual`, `POST /api/v1/contractors/`, `contractorsApi.createManual`, snapshot → FA(3) `Podmiot2`. Bez migracji DB.

## MANUAL_CONTRACTOR_UI

PASS — po 404 REGON: „Nie znaleziono kontrahenta w REGON”, CTA „Dodaj kontrahenta ręcznie”, link MF `https://sprawdznip.podatki.gov.pl/`.  
Przy 502/awarii: „Usługa REGON jest niedostępna…” + to samo CTA (dowód clean-build: `14-clean-build-regon-unavailable.png`).

## NIP_VALIDATION

PASS — normalizacja + długość + suma kontrolna (FE `nip.js` + BE `_validate_nip_or_raise` + Pydantic). Komunikat nie twierdzi o nadaniu NIP przez KAS. Clean-build: NIP `1234567890` → HTTP 422 checksum.

## DUPLICATE_PROTECTION

PASS — `ConflictError` 409. Clean-build: ponowne `POST` NIP `8500010000` → 409.

## LOCAL_CONTRACTOR_REUSE

PASS — `GET /by-nip/{nip}` → `source=manual`. Clean-build: `8500010017` po ręcznym zapisie.

## REGON_OVERWRITE_PROTECTION

PASS — `source=manual` zawsze świeży; `force_refresh` nie nadpisuje pól. Clean-build: refresh `8500010000` → nadal `manual` / ta sama nazwa (`lookup_last_status=not_found`).

## NEW_INVOICE_VERIFIED

PASS — clean-build browser: Nowa FV → miss REGON → ręczne dodanie → zapis **FV/2/12/2026** (NIP `8500010017`). Wcześniej także FV/1/12/2026.

## EDIT_INVOICE_VERIFIED

PASS — Simple + Advanced (Zestawienia): Edycja FV/2 z nabywcą ręcznym i pozycją `CLEAN-E2E pozycja`.

## FORM_DATA_PRESERVED

PASS — pozycja/cena przed dodaniem kontrahenta zachowane po zapisie kontrahenta; Anuluj formularza ręcznego nie czyści FV.

## FA3_XML_VALID

PASS — FA(3) z live invoice FV/2/12/2026: Podmiot2 NIP `8500010017`, nazwa `CLEAN Kontrahent Ręczny Sp. z o.o.`, AdresL1 `Czysta 7, 00-002 Warszawa`. Asset: `invoice-FV-2-12-2026-fa3.xml`. Bez TX prod KSeF.

## PDF_REGRESSION

PASS — `GET /invoices/{id}/pdf` → HTTP 200, PDF 1.7, `Content-Length` 2134125 B (`invoice-FV-2-12-2026-pdf.proof.txt`). Wcześniejszy FV/1: 14661 B.

## JAVASCRIPT_ERRORS

0 (clean-build sesja Cursor browser — `window.__e2eErrors=[]`; brak black screen / React crash).

## BROWSER_E2E

PASS (clean build, FE `http://127.0.0.1:3012` serwujący `index-BIt8wqmh.js` z CTA):

| Scenariusz | Wynik |
|---|---|
| REGON found (`5260001246`) | PASS |
| REGON miss + CTA + link MF | PASS |
| REGON unavailable (XHR 502 mock) + CTA | PASS |
| Nieprawidłowy NIP (checksum) | PASS |
| Ręczne dodanie + assign do FV | PASS |
| Anuluj formularza ręcznego | PASS |
| Zapis FV / reopen / edit simple | PASS |
| Edit advanced (Zestawienia) | PASS |
| FA3 + PDF | PASS |

## CLEAN_BUILD_CONFIRMED

PASS — lokalny kontener przebudowany z HEAD (`docker-api:latest` = `sha256:60c4f89f3e9b5439c1ffe3b1521a267960943ede34df07707b196910d4430a7b`), force-recreate `--no-build`; brak hot-patch mounts; `create_manual` z `_validate_nip_or_raise`; frontend `npm run build` → dist ze znacznikami CTA. DS723+ runtime = image z deployu git (nie hot-patch).

## ACCOUNTING_DATA_UNCHANGED

PASS (read-only po deploy, bez tworzenia danych testowych na prod):
- `contractors` = 82
- `invoices` = 284
- `manual_contractors` = 0

## FINAL_REPO_SHA

Feature merge: `5d060883652163357153a8a86f95047e3e465a90` (PR #21).  
Docs tip (clean-build report PR #23): `bb2935817b55fa59f9eca2ecb53feda454ee0fc0`

## FINAL_RUNTIME_SHA

`5d060883652163357153a8a86f95047e3e465a90` — DS723+ image `ifg-api:latest` = `sha256:235f43b849e9e07024f7c33ed5662af7e05f23d29e99f4392c98ba5f2e0b78db` (deploy 2026-12-09). Docs-only tip nie wymaga redeploy app.

## PRODUCTION_HEALTH

PASS — `guardian prod health`: api/worker/db **healthy**; `GET /health` → `status=ok`, `environment=production`. `guardian deploy check`: branch+commit zgodne, werdykt **PRODUKCJA ZGODNA Z LOKALNYM KODEM**. Dist prod zawiera „Dodaj kontrahenta ręcznie” + `sprawdznip.podatki`.

Uwaga kosmetyczna: WT DS723 `M` na `contractors.py` / `contractor.py` = CRLF↔LF (bez różnicy treści); runtime z obrazu Dockera.

## KNOWN_ISSUES

- GDD-0025/0026/0027 nadal OPEN.
- Pełna suite pytest — preexisting failures; deploy z `SKIP_TESTS=1` po GWO-scoped PASS (GDD-0025).
- Label OCI `ifg.git.commit=unknown` — identyfikacja przez remote HEAD + image digest.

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
| `10-edit-reopen.png` | Edycja simple |
| `11-advanced-edit.png` | Edycja advanced |
| `12-clean-build-regon-miss-cta.png` | Clean-build miss + CTA |
| `13-clean-build-edit-simple.png` | Clean-build edit FV/2 |
| `14-clean-build-regon-unavailable.png` | Clean-build REGON unavailable |
| `invoice-FV-1-12-2026.pdf` / `-fa3.xml` | Pierwszy E2E |
| `invoice-FV-2-12-2026-fa3.xml` + `…-pdf.proof.txt` | Clean-build FA3 + PDF proof |

---

🩷 STATUS KOŃCOWY

✅ Co działa
- Ręczne dodanie kontrahenta w FV (simple/advanced), miss vs outage
- Walidacja NIP FE+BE, 409, reuse lokalny, ochrona MANUAL przed REGON
- FA(3)+PDF; czysty lokalny rebuild bez hot-patchy; DS723+ healthy

⚠️ Znane problemy
- GDD-0025 (SKIP_TESTS / pełna suite) nadal otwarte

❌ Co nie działa
- Brak (w zakresie GWO)

### A. Root cause
API `createManual` istniało bez UI CTA/formularza; refresh REGON mógł nadpisać MANUAL; brak checksum na create.

### B. Zmienione pliki
- `app/services/contractor_service.py`, `app/schemas/contractor.py`, `app/api/routers/contractors.py`
- `frontend-react/src/components/invoice/InvoiceForm.jsx` (+ CSS), `frontend-react/src/utils/nip.js`
- testy unit + raport/assety (wznawianie: tylko docs/assets)

### C. Deploy
PR #21 → `5d06088` → DS723+ (image `235f43b8…`). Wznowienie: bez redeploy app (runtime już zawiera feature); docs tip po raporcie clean-build.

### D. Testy
Unit 8+6 PASS; clean-build API matrix PASS; browser E2E clean-build PASS (JS errors=0); Guardian deploy/prod health PASS; prod counts 82/284/0.

### E. Następny krok
Akceptacja użytkownika na produkcji → `PRODUCTION_VERIFIED`.

## Decyzje dla ChatGPT

Brak.
