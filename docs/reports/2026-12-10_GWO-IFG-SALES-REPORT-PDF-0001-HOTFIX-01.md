# GWO-IFG-SALES-REPORT-PDF-0001-HOTFIX-01

**Data:** 2026-12-10  
**Baseline runtime:** `84567ff`  
**Zakres danych weryfikacji:** 2026-12-01 … 2026-12-31 — **34 faktury / 35 pozycji**

## STATUS
DEPLOYED_TO_DS723 — oczekiwanie na akceptację użytkownika przed PRODUCTION_VERIFIED

## VERDICT
GO

## Zmiany layoutu
- Szersza kolumna nabywcy; ciaśniejsze paddingi komórek; marginesy `@page` 10 mm / 10 mm (symetryczne L/R)
- Nazwy nabywców: `font-weight: normal`
- Brutto poz. oraz Do zapłaty FV: `money-emph` (pogrubienie)
- Termin: pełna data przy roku innym niż data wystawienia; `nowrap`
- Kontynuacja pozycji: `(kont.)` zamiast uszkodzonego glifu `↳`
- Paginacja: `tbody.invoice-group` + `page-break-inside: avoid` / `break-inside: avoid` na wierszach
- Podsumowania towarowe i finansowe obok siebie; A/B płatności w 2 kolumnach; KSeF w jednej linii
- Usunięta niemal pusta 5. strona

## Before / After

| | Before | After |
|--|--------|-------|
| Strony | **5** | **3** |
| Faktury / pozycje | 34 / 35 | 34 / 35 |
| Sprzedaż netto | 120 800,27 | 120 800,27 |
| VAT | 6 184,05 | 6 184,05 |
| Sprzedaż brutto | 126 984,32 | 126 984,32 |
| Suma wpłat | 6 000,00 | 6 000,00 |
| Pozostało | 120 984,32 | 120 984,32 |
| Deklarowana gotówka / przelew | 2 400,00 / 124 584,32 | identycznie |
| Otrzymane gotówka / przelew | 6 000,00 / 0,00 | identycznie |
| KSeF | Zaakceptowana 1 · Gotowa 33 | identycznie |

## Audyt READ-ONLY — ceny FV/7 i FV/17

Obie faktury: towar „Kościoły Archidiecezji Warmińskiej t.I”, `unit_price_net = 114,29`, VAT **5%**.

| Faktura | Ilość | Netto | VAT | Brutto zapisane | Idealne 50/20 × 120 |
|---------|------:|------:|----:|----------------:|--------------------:|
| FV/7/12/2026 | 50 | 5 714,50 | 285,73 | **6 000,23** | 6 000,00 |
| FV/17/12/2026 | 20 | 2 285,80 | 114,29 | **2 400,09** | 2 400,00 |

**Wniosek:** rozbieżność wynika z zaokrąglenia ceny netto przy założeniu brutto ≈ 120 zł:

`120 / 1,05 ≈ 114,2857… → 114,29`, następnie `qty × 114,29` + VAT 5% liczone od netto pozycji.

To **dane historyczne na fakturze** + standardowa kalkulacja netto→VAT→brutto IFG.  
**Nie zmieniano** algorytmów księgowych ani rekordów faktur w tym GWO.

Dla porównania FV/19 (30 szt.) i FV/30 (10 szt.) przy tym samym `114,29` dają dokładnie okrągłe brutto (3 600,00 / 1 200,00) — efekt skali zaokrągleń, nie błędu raportu PDF.

## Audyt READ-ONLY — 6 000 zł jako gotówka

W okresie 12/2026 istnieją **3** alokacje `match_method=cash` z `external_id` typu `invoice-cash:…`:

| Faktura | Kwota |
|---------|------:|
| FV/15/12/2026 | 2 400,00 |
| FV/22/12/2026 | 2 000,00 |
| FV/33/12/2026 | 1 600,00 |
| **Suma** | **6 000,00** |

Źródło: wpłaty zapisane z formularza faktury (prefiks `invoice-cash:` / `PaymentMatchMethod.CASH`) — zgodnie z istniejącym klasyfikatorem raportu.  
To **nie** jest domyślanie z formy zadeklarowanej na FV (deklarowana gotówka w okresie = 2 400,00).

## Artefakty
- `docs/reports/assets/gwo-ifg-sales-report-pdf-0001-hotfix-01/before-sales-report.pdf`
- `docs/reports/assets/gwo-ifg-sales-report-pdf-0001-hotfix-01/after-sales-report.pdf`
- `docs/reports/assets/gwo-ifg-sales-report-pdf-0001-hotfix-01/pages/before-page-*.png`
- `docs/reports/assets/gwo-ifg-sales-report-pdf-0001-hotfix-01/pages/after-page-*.png`

## RELEASE STATE

- [ ] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [x] DEPLOYED_TO_DS723
- [ ] PRODUCTION_VERIFIED

## Production smoke

- FINAL_REPO_SHA / RUNTIME: `c4d8e4d6b8dfc20d6b59b502ec7dbe65b84367cb`
- Guardian prod health: PASS
- Prod PDF Dec 2026: HTTP 200, `%PDF-`, 44461 B, layout markers `summary-row` / `(kont.)` obecne
- PR: https://github.com/lukaszwyszom-creator/ifg/pull/27

## Decyzje dla ChatGPT

Brak.
