# GWO-IFG-SALES-VAT-VISUAL-HOTFIX-0001

Data: 2026-12-03  
Priorytet: P2  
Parent: Issue #14 / PR #12 review  
STATUS: **READY_FOR_INDEPENDENT_REVIEW** (bez deployu)

## Cel

Wyeliminować błędne przypisywanie numerycznych stawek VAT (np. 8%) do kategorii `zw.` w approved visual sprzedaży.

## Lamus (GDD)

Zarejestrowano **GDD-0025** (Architecture / High / OPEN):

- Potrzeba jednoznacznego rozróżniania `0%` / `zw.` / `np.` w modelu IFG.
- Zakres przyszłego GDD: model domenowy, baza, formularz, import, eksport KSeF, wizualizacja.
- **Bez implementacji** w tym GWO (hotfix nie zgaduje `zw.` vs `np.`).

## Zmiany kodu

Plik: `app/services/sale_invoice_approved_visual.py`

- `_vat_key()`: każda **dodatnia** stawka numeryczna zachowuje własną etykietę; `zw.` tylko dla `None` / ujemnych (brak informacji modelowej).
- `_fixed_vat_rows()`: zawsze wiersze `23%`, `5%`, `0%`, `zw.`; dodatkowe stawki (np. `8%`) warunkowo w kolejności FA-like.
- Paginacja: `_closing_footer_mm()` zwiększa rezerwę stopki o `_VAT_ROW_MM` na każdy wiersz ponad 4 stałe.

Poza zakresem: migracja DB, księgowość, XML KSeF, backfill, deploy, Issue #13 (HOLD).

## Testy

```text
pytest tests/unit/test_sale_invoice_approved_visual.py
13 passed
```

Nowe pokrycie:

- `_vat_key` dla 23/5/8/0/7 — 8% ≠ `zw.`
- podsumowanie z 8%+5%+0% zachowuje fixed rows + conditional `8%`
- sumy bucketów = sumy pozycji (23+8+5)
- multipage z conditional `8%` — closing raz na ostatniej stronie

Regresja wyglądu obecnych faktur (tylko 5%/23%): istniejące asercje `data-vat-rate` i kwoty PASS.

Regresja zakupów (classic / pdf_service filtr):

```text
pytest tests/unit/test_pdf_service.py -k 'purchase or classic or sale or vat'
16 passed, 30 deselected
```

Uwaga środowiskowa: `tests/unit/test_ksef_source_pdf.py` wymaga lokalnego CIRFMF renderer (`unavailable`) — nie wynika z tej zmiany; purchase classic path PASS.

## PR

Branch: `gwo/ifg-sales-vat-visual-hotfix-0001`  
Base: `production`  
Deploy: **NIE** przed niezależnym review.

## RELEASE STATE

- [x] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [ ] DEPLOYED_TO_DS723
- [ ] PRODUCTION_VERIFIED
