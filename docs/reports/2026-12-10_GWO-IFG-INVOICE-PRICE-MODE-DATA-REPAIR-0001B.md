# GWO-IFG-INVOICE-PRICE-MODE-DATA-REPAIR-0001B

**Tryb:** CONTROLLED EXECUTE  
**Baseline / kontekst:** audyt `0001A`, runtime produkcyjny DS723  
**Data:** 2026-12-10  
**Zakres wykonany:** A×31 STAMP + B×1 REPAIR; C i D wykluczone

## STATUS

```
STATUS: SUCCESS
PREFLIGHT: PASS (32/32 targets match manifest; 0 unsafe)
BACKUP_VERIFIED: true (32 invoices / 32 items / 3 allocations / 0 WH links)
STAMP_COUNT: 31
REPAIR_COUNT: 1
EXCLUDED_COUNT: 2 (FV/3 C) + 68 (accepted D, not in execute set)
ACCEPTED_UNCHANGED: true
FV7_VERIFIED: true (6000.00 stored; 6000.23 = net-path theoretical only)
FV16_VERIFIED: true (2400.00 + stamp gross/120)
FV17_BEFORE: 2285.80 / 114.29 / 2400.09 (price_mode null)
FV17_AFTER: 2285.71 / 114.29 / 2400.00 (price_mode=gross, unit_price_gross=120)
NET_DELTA: -0.09
VAT_DELTA: 0.00
GROSS_DELTA: -0.09
PAYMENTS_DELTA: 0.00
WAREHOUSE_LINKS_UNCHANGED: true (0 links before/after)
EDIT_MODE_VERIFIED: true (domain+API price_mode=gross / unit_price_gross=120)
IDEMPOTENCY: true (build_items preserve amounts on FV/7, FV/17)
PDF_REPORT_VERIFIED: true (Dec 2026 PDF; FV/17 line_gross=2400.00)
PRODUCTION_HEALTH: ok (HTTP 200 /health)
VERDICT: REPAIR_COMPLETE_STOP
```

## 1. Preflight

Porównano produkcję z manifestem `0001A` dla 31×A + 1×B:

| Check | Wynik |
|-------|-------|
| Status | wszystkie `ready_for_submission` |
| KSeF ref | brak |
| Transmisje aktywne | 0 |
| Offline meta | 0 |
| Kwoty vs manifest | zgodne |
| Wpłaty vs manifest | zgodne |
| ID faktury/pozycji | zgodne |

**PREFLIGHT: PASS** — brak wykluczeń z automatycznej naprawy.

### FV/7 — wyjaśnienie 6000,23 vs 6000,00

Nie było zmiany wartości księgowej między audytami.

| Źródło | Brutto |
|--------|--------|
| Zapisane w DB / `totals_json` (0001A i preflight 0001B) | **6000.00** |
| Teoretyczna ścieżka netto `qty × 114.29` + VAT | **6000.23** (`net_path_drift=0.23`) |

`6000.23` to dryf przeliczenia netto względem ceny jednostkowej 114.29, a nie historyczna wartość FV/7. Faktura była i jest poprawnie zapisana jako **50 × 120.00 brutto = 6000.00**.

## 2. Backup

| Artefakt | Opis |
|----------|------|
| `before_snapshot.json` | Pełny snapshot BEFORE (invoices, items, allocations, WH) |
| `ROLLBACK.md` | Procedura rollback |
| `rollback_from_before_snapshot.py` | Skrypt dry-run / `--apply` |

`BACKUP_VERIFIED: true`

## 3. Wykonanie

Transakcja SQLAlchemy:

1. `SELECT … FOR UPDATE` na 32 fakturach i 32 pozycjach  
2. Ponowna kontrola statusów / kwot / braku TX  
3. **A:** `price_mode='gross'`, `unit_price_gross=120.00`; kwoty N/V/B **bez zmian**; weryfikacja `InvoiceTotalsCalculator` że recalc z brutto = stored  
4. **B (FV/17):** kalkulator domenowy → 2285.71 / 114.29 / 2400.00 + stamp + update `totals_json`  
5. Weryfikacja delt (−0.09 / 0 / −0.09) i wpłat  
6. `COMMIT`

Generator FA(3) **bez zmian**. Brak wysyłki KSeF. C/D nietknięte.

## 4. BEFORE / AFTER

| FV | BEFORE N/V/B | AFTER N/V/B | mode AFTER | Δ brutto |
|----|--------------|-------------|------------|----------|
| FV/7/12/2026 | 5714.29 / 285.71 / 6000.00 | 5714.29 / 285.71 / 6000.00 | gross / 120 | 0.00 |
| FV/16/12/2026 | 2285.71 / 114.29 / 2400.00 | 2285.71 / 114.29 / 2400.00 | gross / 120 | 0.00 |
| FV/17/12/2026 | 2285.80 / 114.29 / **2400.09** | 2285.71 / 114.29 / **2400.00** | gross / 120 | **-0.09** |

Pozostałe 28 pozycji A: stamp only, Δ=0 (lista w `after_rows.json`).

## 5. Weryfikacja

| Check | Wynik |
|-------|-------|
| 31 STAMP | PASS |
| 1 REPAIR + STAMP | PASS |
| 0 zmian C (FV/3) | PASS (`price_mode` nadal null) |
| 0 zmian accepted (sample FV/10/06/2026) | PASS |
| Delty netto/VAT/brutto | −0.09 / 0.00 / −0.09 |
| Numeracja / ID | zachowane |
| Wpłaty | bez zmian (3 allocations intact) |
| Powiązania magazynowe | 0↔0 |
| Edit mode (domain) | `price_mode=gross`, `unit_price_gross=120` dla FV/7,16,17 |
| API `InvoiceResponse` | FV/17: gross_total=2400.00, price_mode=gross |
| Idempotency `build_items` | PASS FV/7, FV/17 |
| Zestawienie sprzedaży PDF | FV/7=6000, FV/16=2400, FV/17=2400; remaining FV/17=2400 |
| `/health` | 200 ok |

## 6. Zakres ochronny

- FA(3) generator: niezmieniony  
- KSeF send: brak  
- XLS import: brak  
- Accepted: niezmienione  
- Cursor On-Demand: nie włączany  

## RELEASE STATE

- [ ] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [x] DEPLOYED_TO_DS723
- [x] PRODUCTION_VERIFIED

(Naprawa danych na DS723 wykonana; brak zmian kodu aplikacji. **PRODUCTION_VERIFIED** — potwierdzenie użytkownika 2026-12-10; FV/3 stamp przeniesiony do GWO-IFG-FA3-GROSS-MAPPING-0001.)

## Artefakty

- `docs/reports/assets/gwo-ifg-invoice-price-mode-data-repair-0001b/before_snapshot.json`
- `docs/reports/assets/gwo-ifg-invoice-price-mode-data-repair-0001b/after_rows.json`
- `docs/reports/assets/gwo-ifg-invoice-price-mode-data-repair-0001b/verify.json`
- `docs/reports/assets/gwo-ifg-invoice-price-mode-data-repair-0001b/sales_report_dec2026_after_0001b.pdf`
- `docs/reports/assets/gwo-ifg-invoice-price-mode-data-repair-0001b/ROLLBACK.md`
- `docs/reports/assets/gwo-ifg-invoice-price-mode-data-repair-0001b/rollback_from_before_snapshot.py`
