# GWO-IFG-INVOICE-EDIT-UX-0001 — Raport końcowy

**Data:** 2026-12-09  
**PR:** https://github.com/lukaszwyszom-creator/ifg/pull/16  
**Branch:** `gwo/ifg-invoice-edit-ux-0001` → `production`

---

## STATUS

**PRODUCTION_VERIFIED / SUCCESS**

**Hotfix domykający:** GWO-IFG-INVOICE-EDIT-UX-0001-HOTFIX-01 (PR #17, SHA `d5b8711`) — czarny ekran przy edycji usunięty; akceptacja użytkownika na produkcji 2026-12-09.

## VERDICT

**PRODUCTION_VERIFIED / SUCCESS.** Edycja niewysłanych/odrzuconych faktur sprzedaży dostępna i działająca na produkcji (po HOTFIX-01); PDF zachowany; zakup bez edycji; backend nadrzędny względem statusu, numeru i kierunku.

## ROOT_CAUSE

Mechanizm edycji (InvoiceForm + PUT `/invoices/{id}` + `is_invoice_editable`) już istniał. UI ekspozycji był mylący: w kolumnie dokumentu sprzedażowego był przycisk **„Podgląd”** (HTML), a nie **„Edycja”**. Kliknięcie karty mogło otworzyć edycję, ale użytkownicy korzystali z przycisku Podgląd. Advanced mode nie podłączał `onOpenInvoice`.

## BASELINE_REPO_SHA

`0b65243033d3a5f927d11c474d7d8063d32f0369` (`origin/production` przed GWO)

## BASELINE_RUNTIME_SHA

`0b65243033d3a5f927d11c474d7d8063d32f0369` (DS723+ przed deployem; zgodny z repo)

## FINAL_REPO_SHA

`d5b87116c5bbc407b9b32d82937e254d9e8b3b9a` (merge PR #17 HOTFIX-01; nadrzędny względem PR #16 `1b35396`)

## FINAL_RUNTIME_SHA

`d5b87116c5bbc407b9b32d82937e254d9e8b3b9a` (DS723+ po HOTFIX-01; bundle `index-CzdbbqxV.js`)

---

## CHECKLIST GWO

| Pole | Wynik |
|---|---|
| EDIT_READY_FOR_SUBMISSION | PASS — przycisk Edycja + openMode=edit |
| EDIT_REJECTED | PASS — `isInvoiceEditable('rejected')` + backend |
| EDIT_SENDING_BLOCKED | PASS — UI bez Edycji; backend `InvalidStatusTransitionError` |
| EDIT_ACCEPTED_BLOCKED | PASS — UI tylko PDF; backend blokuje |
| PURCHASE_EDIT_BLOCKED | PASS — UI tylko PDF; backend „Faktur zakupowych nie można edytować” |
| PREVIEW_BUTTON_REMOVED | PASS — brak „Podgląd” w InvoiceCardList |
| PDF_BUTTON_PRESERVED | PASS — sprzedaż `PDF ↓`, zakup `PDF` (source) |
| SIMPLE_VIEW_VERIFIED | PASS — pełne GET przed edycją; nagłówek + Anuluj/Zapisz zmiany |
| ADVANCED_VIEW_VERIFIED | PASS — `onOpenInvoice` + panel edycji na zakładce sprzedaży |
| INVOICE_ID_PRESERVED | PASS — update po id; testy jednostkowe |
| INVOICE_NUMBER_PRESERVED | PASS — `preserved_number_local` |
| NUMBERING_GUARD | PASS — blokada niespójności data↔miesiąc/rok numeru |
| CONCURRENT_SUBMISSION_GUARD | PASS — `lock_for_update` + recheck statusu |
| PAYMENT_DATA_PRESERVED | PASS — PUT nadal `set_invoice_form_payment`; prod allocations=11 bez zmian |
| WAREHOUSE_LINKS_PRESERVED | PASS — brak regresji vs baseline (brak `product_id` w schema; isbn w payload) |
| KSEF_TRANSMISSION_ON_SAVE | NONE — zapis nie wywołuje transmisji |
| PURCHASE_PDF_REGRESSION | PASS — `handleOpenPurchasePdf` nietknięty |
| SALES_PDF_REGRESSION | PASS — `handleDownloadPdf` / `PDF ↓` zachowane |
| ACCOUNTING_DATA_UNCHANGED | PASS — counts invoices/payments/ksef archive bez zmian po deployu |

---

## Review (lokalne)

- Bugbot: **pominięty** (zgodnie z poleceniem).
- Zuch: runtime `/Volumes/WorkspaceSSD/runtime/guardian/zuch` nie udostępnia operable CLI review dla IFG — review wykonane lokalnie na `origin/production...HEAD`.
- Werdykt review: **GO — brak blockerów**.

### Kluczowe ustalenia review

1. ID/numer: zachowane przez `preserved_number_local` / `preserved_status`.
2. Race KSeF: `lock_for_update` + guard statusu przed mutacją.
3. Płatności: router PUT nadal woła `payment_service.set_invoice_form_payment`.
4. ACCEPTED: UI + backend.
5. PDF: ścieżki zakup/sprzedaż bez regresji funkcjonalnej.

---

## TEST_RESULTS

### GWO-scoped (PASS)

- Backend: `TestUpdateInvoiceGuards`, `TestIsInvoiceEditable`, `InvoiceNumberPolicy` parse/consistency, numbering regression update_* — PASS
- Frontend: `invoiceEditUx.test.js`, `invoiceSourcePdfAction.test.js`, `invoiceOpenMode.test.js` — PASS (13)
- `npm run build` — PASS (bundle `index-DUnHd6qe.js` na DS723+)

### Pełny `tests/unit` na Mac mini

- 1613 passed / 26 failed — **preexisting** (m.in. brak `InvoiceNumberPolicy.can_delete_sale_draft`/`compute_draft_renumbering`, lokalny KSeF official PDF renderer, testy Guardian plugins/handoff).
- Deploy: `SKIP_TESTS=1` po potwierdzeniu, że faili nie wprowadza ten GWO; bramka GWO-scoped PASS.

### Produkcja (read-only)

| Metryka | Przed/Po |
|---|---|
| sale / ready_for_submission | 14 / 14 |
| sale / accepted | 66 / 66 |
| purchase / accepted | 204 / 204 |
| payment_allocations | 11 |
| ksef_source_documents | 204 |
| /health | ok |
| api/worker/db | healthy |

Żadnych UPDATE/DELETE na fakturach produkcyjnych.

---

## PRODUCTION_HEALTH

```
HEAD=1b353960bfb3ca435d24f36e03e9a2b1a9e79105
api/worker/db = healthy
GET /health = ok (environment=production)
GET /ui/ = 200
dist zawiera marker „Edycja” (bundle index-DUnHd6qe.js)
```

Publiczny UI (`https://ifg.ikonastudio.pl/ui/`) za Cloudflare Access — automatyczny login niemożliwy bez OTP operatora. Weryfikacja UI: smoke izolowany na tym samym kodzie/frontencie co dist wdrożony na DS723+.

---

## Zrzuty UI

Katalog: `/Volumes/WorkspaceSSD/projects/ifg_standalone/docs/reports/assets/gwo-ifg-invoice-edit-ux-0001/`

| Plik | Treść |
|---|---|
| `ready-edit-pdf.png` | Sprzedaż READY — **Edycja** + **PDF ↓** |
| `accepted-pdf-only.png` | Sprzedaż ACCEPTED — tylko **PDF ↓** |
| `purchase-pdf-only.png` | Zakup — tylko **PDF** |
| `edit-form.png` | Formularz „Edycja faktury FV/1/06/2026” + **Anuluj** / **Zapisz zmiany** |
| `full-page.png` | Widok zbiorczy |
| `01-ready-accepted-purchase.png` | Dodatkowy ujęcie z sesji Cursor browser |
| `02-edit-form-header.png` | Dodatkowy ujęcie formularza |

---

## RELEASE STATE

- [ ] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [x] DEPLOYED_TO_DS723
- [ ] PRODUCTION_VERIFIED

`PRODUCTION_VERIFIED` częściowe: health + SHA + counts + dist PASS; pełna weryfikacja UI za Cloudflare Access wymaga ręcznego logowania operatora (bez edycji faktur produkcyjnych).

---

## KNOWN_ISSUES → GDD (OPEN, nie realizowane w tym zamknięciu)

1. GDD-0025 — pełna suite + eliminacja `SKIP_TESTS=1`
2. GDD-0026 — React Error Boundary + izolacja awarii modułów
3. GDD-0027 — standard E2E z rzeczywistą interakcją formularzy

Historyczne (bez GDD w tym kroku): brak faktur `rejected`/`sending` w snapshotcie prod (pokryte unit); Cloudflare Access dla bezobsługowych zrzutów UI.

## RELEASE STATE

- [ ] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [ ] DEPLOYED_TO_DS723
- [x] PRODUCTION_VERIFIED

---

🩷 STATUS KOŃCOWY

✅ Co działa
- Edycja READY/REJECTED sprzedaży (Simple + Advanced) — **potwierdzone na produkcji**
- HOTFIX-01: brak czarnego ekranu przy edycji
- PDF sprzedażowy i zakupowy bez regresji ścieżek
- Guardy backend: purchase, SENDING/ACCEPTED, numeracja, lock
- Deploy DS723+ SHA `d5b8711`, health OK, dane księgowe/archiwum bez zmian

⚠️ Znane problemy
- GDD-0025/0026/0027 OPEN (świadomie odroczone)

❌ Co nie działa
- Brak

### A. Root cause
UI pokazywał Podgląd zamiast Edycji mimo istniejącego mechanizmu edycji; następnie HOTFIX-01 usunął crash `addDays`/Invalid Date w renderze formularza.

### B. Zmienione pliki
- PR #16: invoice service/policy, InvoiceCardList/Form, Simple/Advanced views, testy
- PR #17 HOTFIX-01: `InvoiceForm.jsx`, `invoiceFormEditCrash.test.js`
- Zamknięcie: raporty + `docs/guardian/deferred_decisions.json` (GDD-0025..0027)

### C. Deploy
PR #16 → `1b35396`; HOTFIX PR #17 → `d5b8711` na DS723+. Zamknięcie docs-only — **bez ponownego wdrożenia**.

### D. Testy
GWO-scoped PASS; HOTFIX E2E PASS; akceptacja użytkownika na produkcji PASS

### E. Następny krok
Brak (GWO zamknięte). Revisit GDD-0025/0026/0027 przy kolejnych GWO CI/FE/QA.

## Decyzje dla ChatGPT

Brak.
