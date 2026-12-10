# GWO-IFG-SALES-REPORT-PDF-0001 — Raport końcowy

**Data:** 2026-12-10  
**Branch:** `gwo/ifg-sales-report-pdf-0001`  
**BASELINE_REPO_SHA:** `3234976c111b873a05febca241765c78e4e15485`  
**BASELINE_RUNTIME_SHA:** `3234976` (DS723+ przed deployem tego GWO)

## STATUS
DEPLOYED_TO_DS723 — oczekiwanie na akceptację użytkownika przed PRODUCTION_VERIFIED

## VERDICT
GO — wdrożone na DS723+; smoke produkcyjny READ-ONLY PASS.

## Zakres zrealizowany
- Backend: `SalesReportService` + WeasyPrint PDF A4 landscape, endpointy:
  - `GET /api/v1/invoices/reports/sales/product-options`
  - `GET /api/v1/invoices/reports/sales.pdf`
- Frontend: przycisk **Zestawienie PDF** (tryb prosty + zaawansowany) + dialog filtrów
- Filtry łącznie: daty, numery (sort wg `InvoiceNumberPolicy`), towar (całe FV), forma płatności, KSeF, sort
- Podsumowania: towary (z rozdziałem walut), finansowe per waluta, A/B formy płatności, KSeF
- Bez oznaczeń „Wzorzec” / „Dane fikcyjne” / „Wariant szczegółowy”
- `series_id` zarezerwowane w kontrakcie filtrów (UI nie eksponuje)

## Dowody

| Metryka | Wynik |
|--------|-------|
| Unit tests | `pytest tests/unit/test_sales_report_service.py` → **9 passed** |
| HTML perf 100/500 | 0.013s / 0.064s |
| PDF WeasyPrint 1/32/100/500 | 0.66s / 0.50s / 1.02s / **10.03s** |
| Lokalne API PDF 2026 (31 FV / 39 poz.) | ~0.80s, 5 stron, 53041 B |
| Playwright E2E | PASS, pageerror=0 |
| VAT 0.23 legacy | znormalizowane do **23%** |
| KSeF summary | **1×** na dokumencie (nie per waluta) |
| Waluty | osobne bloki EUR i PLN — bez sumowania cross-currency |

### Artefakty
- Dialog simple: `docs/reports/assets/gwo-ifg-sales-report-pdf-0001/01-dialog-simple.png`
- Dialog advanced: `docs/reports/assets/gwo-ifg-sales-report-pdf-0001/02-dialog-advanced.png`
- PDF: `docs/reports/assets/gwo-ifg-sales-report-pdf-0001/e2e-sales-report.pdf`
- Render stron: `docs/reports/assets/gwo-ifg-sales-report-pdf-0001/pages/page-1.png` … `page-5.png`

## Checklist GWO §17

| Pole | Wartość |
|------|---------|
| STATUS | SUCCESS (lokalnie) / DEPLOY pending |
| VERDICT | GO |
| BASELINE_REPO_SHA | 3234976c111b873a05febca241765c78e4e15485 |
| BASELINE_RUNTIME_SHA | 3234976 |
| PDF_LAYOUT_MATCH | PASS (względem GWO §§5–10; plik wzorca niedostępny na dysku) |
| SIMPLE_VIEW | PASS |
| ADVANCED_VIEW | PASS |
| FILTERS_VERIFIED | PASS (E2E + unit) |
| PRODUCT_FILTER_SEMANTICS | PASS (hint UI + nagłówek PDF) |
| PAGINATION_COMPLETENESS | PASS (31 FV mimo list limit 20) |
| MULTI_ITEM_INVOICES | PASS (39 pozycji / 31 FV) |
| PRODUCT_TOTALS_MATCH | PASS (grupowanie name+unit+currency) |
| FINANCIAL_TOTALS_MATCH | PASS (totals_json + allocations) |
| PAYMENT_METHOD_SEPARATION | PASS (A deklarowana / B otrzymana) |
| CURRENCY_PROTECTION | PASS |
| KSEF_STATUS_SUMMARY | PASS |
| PDF_PAGE_LAYOUT | PASS (5 stron, nagłówki, numeracja) |
| PERFORMANCE_32 | PASS (~0.5s synth / ~0.7s lokalny zakres) |
| PERFORMANCE_100 | PASS (~1.0s) |
| PERFORMANCE_500 | PASS (~10s; akceptowalne) |
| JAVASCRIPT_ERRORS | 0 |
| BROWSER_E2E | PASS |
| READ_ONLY_VERIFIED | PASS (brak mutacji w ścieżce raportu) |
| ACCOUNTING_DATA_UNCHANGED | PASS (brak write w service) |
| SALES_PDF_REGRESSION | N/A nowych generatorów indywidualnych — nie ruszano |
| PURCHASE_PDF_REGRESSION | N/A — nie ruszano CIRFMF |
| FINAL_REPO_SHA | 84567ff650d1774be1c090f6e224b7598b21c8df |
| FINAL_RUNTIME_SHA | 84567ff650d1774be1c090f6e224b7598b21c8df |
| PRODUCTION_HEALTH | PASS (api/worker/db healthy; GET /health ok) |
| KNOWN_ISSUES | Dirty CRLF contractors.py/schemas na DS723 (kosmetyka, poza zakresem). Perf 500≈10s. SKIP_TESTS=1 przy deploy (GDD-0025). |

## RELEASE STATE

- [ ] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [x] DEPLOYED_TO_DS723
- [ ] PRODUCTION_VERIFIED

## Production smoke (READ-ONLY)

- SHA repo+runtime: `84567ff650d1774be1c090f6e224b7598b21c8df`
- PR: https://github.com/lukaszwyszom-creator/ifg/pull/25 (merged)
- `modules_ok` w kontenerze api
- `GET .../product-options` → 200, 9 produktów (2026)
- `GET .../sales.pdf` grudzień 2026 → 200, `%PDF-`, 50073 B
- pusty zakres 2099 → 200, `%PDF-`, 17092 B
- Guardian: branch+commit zgodne; kontenery healthy

## Decyzje dla ChatGPT

Brak.
