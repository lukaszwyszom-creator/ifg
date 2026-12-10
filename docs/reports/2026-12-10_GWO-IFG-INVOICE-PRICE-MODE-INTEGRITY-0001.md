# GWO-IFG-INVOICE-PRICE-MODE-INTEGRITY-0001

**Severity:** P1  
**Baseline runtime:** `c4d8e4d`  
**Data:** 2026-12-10

## ROOT_CAUSE

`price_mode` i `unit_price_gross` były wysyłane z formularza i używane przy **tworzeniu**, ale **nie były utrwalane** w `invoice_items` ani zwracane przez API.  
Po ponownym otwarciu frontend zawsze ustawiały tryb **Netto** i przeliczały od zaokrąglonego `unit_price_net` (np. 114,29), zamiast od źródłowej ceny brutto (120,00).  
Zapis bez zmian mógł więc zmieniać kwoty (np. 2400,00 → 2400,09).

## WAREHOUSE_PRICE_SOURCE

- Kartoteka: `warehouse_items.suggested_sale_price` + `suggested_sale_price_mode` (`net`|`gross`)
- PZ/dokument: snapshot `suggested_sale_price_mode` (nowe PZ → gross)
- Formularz FV: `catalogItemToLineFields` dziedziczy tryb z kartoteki

## PRICE_MODE_PERSISTENCE

Dodano (migracja `s9t0u1v2w3x4`):

- `invoice_items.price_mode` VARCHAR(5) NULL — `NULL` = legacy/unknown (**bez** backfillu netto/brutto)
- `invoice_items.unit_price_gross` NUMERIC(18,4) NULL

Mapowanie: ORM ↔ domena ↔ API (`InvoiceItemResponse`).

## EDIT_MODE_RESTORATION

- API zwraca `price_mode` + `unit_price_gross`
- Frontend `normalizeInitialItems` przywraca tryb z API
- Legacy (`price_mode` NULL): rekonstrukcja bazy edycji wyłącznie z **zapisanych** `gross_total/qty` (nie z założeń magazynu), gdy `qty × unitGross == gross_total`

## UNCHANGED_SAVE_IDEMPOTENCY

`InvoiceTotalsCalculator.build_items(..., existing_items=)`:

- legacy + te same qty/VAT/`unit_price_net` → **zachowuje** zapisane kwoty
- znany tryb + te same wejścia → zachowuje kwoty
- update FV przekazuje istniejące pozycje

## Wyniki checklisty GWO

| Pole | Wartość |
|------|---------|
| ROOT_CAUSE | Brak persistencji `price_mode`/`unit_price_gross` → reopen jako net z 114,29 |
| WAREHOUSE_PRICE_SOURCE | `suggested_sale_price` + `suggested_sale_price_mode` |
| PRICE_MODE_PERSISTENCE | PASS (migracja + ORM/API) |
| EDIT_MODE_RESTORATION | PASS |
| UNCHANGED_SAVE_IDEMPOTENCY | PASS (unit) |
| NET_MODE_TEST | PASS |
| GROSS_MODE_TEST | PASS (1/10/20/50/100 × 120 brutto, VAT 5%) |
| FRONTEND_BACKEND_TOTALS_MATCH | PASS (ta sama logika gross-first) |
| PDF_REPORT_XML_TOTALS_MATCH | PASS (czytają zapisane kwoty linii) |
| AFFECTED_HISTORICAL_INVOICES | 95 linii „at risk” (unit_net_recalc ≠ stored) |
| AFFECTED_UNSENT_INVOICES | 34 |
| AFFECTED_ACCEPTED_INVOICES | 61 |
| HISTORICAL_DATA_UNCHANGED | PASS (brak SQL update / auto-korekty) |
| PROPOSED_DATA_REPAIR | Osobny plan poniżej — **wymaga akceptacji** |
| BROWSER_E2E | Lokalne unit + normalize smoke; pełne E2E po deploy |
| FINAL_REPO_SHA | (uzupełnić po merge) |
| FINAL_RUNTIME_SHA | (uzupełnić po deploy) |
| PRODUCTION_HEALTH | (po deploy) |
| VERDICT | GO |

## Etap C — audyt historyczny (READ-ONLY)

Produkcja: 102 linie sprzedażowe. Flaga gdy:

1. `qty × unit_price_net` (+VAT) ≠ zapisane brutto (**ryzyko dryfu przy edycji netto**), lub  
2. zapisane brutto ≠ oczekiwane z kartoteki `suggested_sale_price` w trybie gross.

### Już rozjechane względem oczekiwanego brutto (przykłady)

| Numer | Status | Ilość | Zapisane brutto | Oczekiwane (120×qty) | Δ | Pewność |
|-------|--------|------:|----------------:|---------------------:|--:|---------|
| FV/17/12/2026 | ready_for_submission | 20 | 2400,09 | 2400,00 | +0,09 | high |
| (oraz inne z `gross_vs_wh_expected`) | … | … | … | … | … | high |

Wiele FV ma **poprawne** brutto (np. 2400,00 / 6000,00), ale `unit_price_net=114,29` sprawia, że **ponowne przeliczenie netto** dałoby dryf — stąd „at risk”.

### Przykłady użytkownika (stan DB w audycie)

| Numer | Zapisane brutto | Komentarz |
|-------|----------------:|-----------|
| FV/7/12/2026 | 6000,00 | Zgodne z 50×120; ryzyko dryfu przy edycji netto |
| FV/16/12/2026 | 2400,00 | Lista OK; edycja przed fixem pokazywała 2400,09 |
| FV/17/12/2026 | 2400,09 | Już przeliczone ścieżką netto |

### Plan naprawy danych (do akceptacji — NIE wykonany)

1. **Zaakceptowane KSeF:** bez zmian kwot; opcjonalnie tylko metadane `price_mode=gross` + `unit_price_gross` gdy `diff_gross=0` i `wh_mode=gross` (osobna decyzja).
2. **Niewysłane z `diff_gross≠0`:** ręczna/krokowa korekta kwot do oczekiwanego brutto + `price_mode=gross` (po akceptacji).
3. **Niewysłane z `diff_gross=0`:** stamp `price_mode`/`unit_price_gross` bez zmiany kwot.
4. Brak zbiorczego SQL w tym GWO.

## RELEASE STATE

- [ ] LOCAL_REVIEW_REQUIRED
- [x] READY_FOR_DEPLOY
- [ ] DEPLOYED_TO_DS723
- [ ] PRODUCTION_VERIFIED

## Decyzje dla ChatGPT

1. Czy akceptujemy plan stampingu `price_mode=gross` dla niewysłanych z `diff_gross=0`?
2. Czy korygować kwoty niewysłanych z dryfem (np. FV/17 → 2400,00)?
3. Czy FA(3) ma w przyszłości emitować `P_9B` dla gross-first?
