# GWO-IFG-INVOICE-EDIT-UX-0001-HOTFIX-01

Data: 2026-12-09

## ROOT_CAUSE

`addDays()` w `InvoiceForm.jsx` wołało `Date#toISOString()` bez walidacji daty. Przy pustej / niepoprawnej `issueDate` (tryb edycji ma `dueDateSet=true`, więc `addDays` jest w ścieżce **renderu** `PaymentSection` / `resolvedDueDate` / `max={maxDueDate(...)}`) React rzucał `RangeError: Invalid time value`, a brak Error Boundary powodował odmontowanie całego `#root` → czarny ekran.

## EXCEPTION_STACK_TRACE

```
RangeError: Invalid time value
    at Date.toISOString (<anonymous>)
    at addDays (InvoiceForm / bundle ma)
    at PaymentSection / InvoiceForm render
```

Dowód przed fixem (prod dist `index-DUnHd6qe.js` @ SHA `1b35396`): po `input[type=date].fill('')` → `rootLen: 0`, `bodyLen: 0`, `pageerror: Invalid time value`.

## PREVIOUS_TEST_COVERAGE_GAP

Poprzednie testy GWO sprawdzały obecność przycisku „Edycja”, GET przed edycją i etykiety footer — **bez** fizycznego wpisywania / czyszczenia pól daty w przeglądarce, więc nie złapały render-crash `addDays`.

## FIX_DESCRIPTION

W `frontend-react/src/components/invoice/InvoiceForm.jsx`:

- `isIsoDate` + bezpieczne `addDays` / `daysBetween` / `validateDueDate` / `inferDueDateState` (bez `toISOString` na Invalid Date);
- utwardzenie `filterCatalogItems` (null-safe name/query);
- `remainingAfterPayment` zawsze na `Number(totalGross)`;
- bezpieczniejsze `normalizeInitialItems`.

Regresja: `invoiceFormEditCrash.test.js`.

## BROWSER_E2E_RESULTS

Izolowana instancja lokalna, produkcyjny build (`index-CzdbbqxV.js`), Playwright Chromium:

| Gate | Wynik |
|---|---|
| Clear `issueDate` (wcześniej black screen) | PASS — form żywy, JS errors = 0 |
| Zmiana nazwy / qty / cena / VAT / decimal clear-retype | PASS |
| Dodaj/usuń pozycję | PASS |
| Termin 21d + Wpłacono | PASS |
| Zapisz zmiany | PASS (API) |
| Ponowne otwarcie zapisanej | PASS — `HOTFIX-01 E2E nazwa`, qty `2`, net `99.99`, VAT `8` |
| Nowa faktura + wpisanie ceny | PASS |
| JS uncaught / React crash / black screen | 0 |

Assety: `docs/reports/assets/gwo-ifg-invoice-edit-ux-0001-hotfix-01/`

## JAVASCRIPT_ERRORS

0 (po fixie, pełny przebieg E2E).

## EDIT_SAVE_VERIFIED

PASS — lokalna faktura `ff97a6eb-…` / `FV/4/05/2026`:

- name `HOTFIX-01 E2E nazwa`
- qty `2`, unit_price_net `99.99`, vat `8.00`
- total_gross `215.98`, due `2026-06-13`, form_paid_amount `10.00`

## PDF_REGRESSION

PASS — przyciski `PDF ↓` nadal na liście sprzedaży (E2E count > 0); generatory PDF nietknięte.

## NEW_INVOICE_REGRESSION

PASS — formularz „Zapisz fakturę” otwiera się; wpisanie ceny nie crashuje.

## FINAL_REPO_SHA

_(uzupełniane po merge)_

## FINAL_RUNTIME_SHA

_(uzupełniane po deploy)_

## PRODUCTION_HEALTH

_(uzupełniane po deploy)_

## ACCOUNTING_DATA_UNCHANGED

Testy tylko na izolowanej lokalnej FV; brak edycji produkcyjnych faktur w ramach HOTFIX.

## VERDICT

CHANGES_IMPLEMENTED_LOCALLY — wymaga merge + deploy + akceptacji użytkownika przed PRODUCTION_VERIFIED.

## RELEASE STATE

- [x] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [ ] DEPLOYED_TO_DS723
- [ ] PRODUCTION_VERIFIED
