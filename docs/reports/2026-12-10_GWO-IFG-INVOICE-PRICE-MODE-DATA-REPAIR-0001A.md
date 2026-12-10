# GWO-IFG-INVOICE-PRICE-MODE-DATA-REPAIR-0001A

**Tryb:** AUDIT / READ-ONLY  
**Baseline runtime:** `fd1a88a`  
**Data audytu:** 2026-12-10  
**Naprawa danych:** NIE WYKONANA — oczekuje na akceptację

## Decyzje przyjęte (wejście)

1. Uzupełnienie `price_mode` + `unit_price_gross` dla niewysłanych, gdy podstawa BRUTTO jest jednoznacznie potwierdzona.
2. Korekta różnic groszowych w niewysłanych, jeśli dokument nie został skutecznie wystawiony/przekazany w innym trybie.
3. Brak modyfikacji faktur `accepted` (KSeF).
4. Docelowo: obsługa kalkulacji brutto w FA(3) wg kontraktu MF (osobny plan — bez zmian kodu w tym GWO).

## Metoda klasyfikacji (bez kartoteki jako jedynego dowodu)

Źródła dowodu (kolejność):

1. Matematyka linii: `unit_gross = round(gross/qty)`, `qty × unit_gross == gross`, zgodność netto/VAT z formułą brutto.
2. Snapshot dokumentu magazynowego (`warehouse_document_items.suggested_sale_price` + `suggested_sale_price_mode='gross'`) — dopasowanie po nazwie towaru + równość ceny.
3. Historia transmisji (`transmissions.channel/status/operation_type`, `metadata_json.offline`) — offline: **0** przypadków w zbiorze.
4. **Wykluczone** jako samodzielny dowód: aktualna cena w `warehouse_items` (kartoteka).

Kategorie:

| Cat | Definicja | Operacja |
|-----|-----------|----------|
| A | Niewysłane, kwoty OK, BRUTTO potwierdzone (doc snapshot + line math) | `STAMP_MODE_ONLY` |
| B | Niewysłane, kwoty błędne, BRUTTO potwierdzone | `REPAIR_AMOUNTS_AND_STAMP` |
| C | Niewysłane, niejednoznaczne źródło ceny | `MANUAL_REVIEW` |
| D | `status=accepted` (KSeF) | `EXCLUDE_ACCEPTED` |
| E | Pozostałe | `MANUAL_REVIEW` |

## Wynik klasyfikacji

Przeskanowano **wszystkie** pozycje sprzedaży (`direction=sale`) z `price_mode IS NULL` na produkcji (READ-ONLY).

| Metryka | Wartość |
|---------|---------|
| AUDITED_INVOICES | 99 |
| AUDITED_LINES | 102 |
| Linie z dryfem netto↔brutto (`qty×unit_net` ≠ stored) | 91 |
| UNSENT_MODE_STAMP_CANDIDATES (A) | 31 |
| UNSENT_AMOUNT_REPAIR_CANDIDATES (B) | 1 |
| AMBIGUOUS_CASES (C) | 2 |
| ACCEPTED_EXCLUDED (D) | 68 |
| Pozostałe (E) | 0 |
| Niewysłane łącznie (A+B+C) | 34 linie / 33 faktury |
| Transmisje KSeF na niewysłanych | 0 |
| Flaga offline w metadata | 0 |

Uwaga vs INTEGRITY-0001 („95 at risk” / 61 accepted): stan bazy zmienił się (więcej `accepted`); pełny skan null-mode = **102** linie. Zbiór naprawczy pozostaje w niewysłanych A/B (+ decyzja dla C).

### B — jedyny kandydat kwotowy

| Pole | Wartość |
|------|---------|
| FV | `FV/17/12/2026` |
| ID | `8dbbbbd2-74e7-4ee8-8a9a-6bfebc818d15` |
| Status | `ready_for_submission` |
| KSeF / TX | brak ref, `tx_count=0` |
| Towar | Kościoły Archidiecezji Warmińskiej t.I |
| Ilość / VAT | 20 / 5% |
| Źródło | PZ `PZ/2026/0004/PZ` snapshot **120.00 gross** + dryf vs stored |
| BEFORE N/V/B | 2285.80 / 114.29 / **2400.09** |
| AFTER N/V/B | 2285.71 / 114.29 / **2400.00** |
| Δ | net **-0.09**, vat **0.00**, gross **-0.09** |
| Wpłaty / saldo | 0.00 / 2400.09 → proponowane saldo **2400.00** |
| Operacja | `REPAIR_AMOUNTS_AND_STAMP` (`price_mode=gross`, `unit_price_gross=120.00`, korekta kwot linii) |

### C — niejednoznaczne (bez snapshotu magazynowego po nazwie)

`FV/3/12/2026` (`9bdc83c1-…`), 2 pozycje z sufiksami lokalizacji (**Jesionowo**, **Frączki**):

- Matematyka linii wskazuje brutto 120.00 (`1200.00` / 10) i formułę brutto.
- Brak rekordu `warehouse_items` / snapshotu dokumentu dla tych nazw (nazwy custom ≠ kartoteka bazowa).
- Per decyzja GWO: **nie** stemplujemy wyłącznie z kartoteki/hipotezy — `MANUAL_REVIEW`.
- Rekomendacja po akceptacji biznesowej: stamp jak A (bez zmiany kwot), jeśli uznane za wariant tego samego towaru 120 brutto.

### D — wykluczone

68 linii na 66 fakturach `accepted` z numerami KSeF — **bez propozycji naprawy**.

## Symulacja (izolowana, in-memory)

- Tryb: kopia logiczna z dumpa READ-ONLY (`simulation_before_after.json`).
- Brak UPDATE/COMMIT na produkcji.
- Zastosowano A (stamp) + B (korekta); C/D pominięte.

| Check | Wynik |
|-------|-------|
| Numeracja FV | zachowana |
| ID faktury / pozycji | zachowane |
| Powiązania magazynowe | FV/7,16,17: brak `warehouse_documents.source_invoice_id` (nic do naruszenia) |
| Wpłaty (`payment_allocations`) | bez zmian (`PAYMENTS_UNCHANGED=true`) |
| Saldo | `max(gross − paid, 0)` po korekcie |

### BEFORE / AFTER — FV/7, FV/16, FV/17 (XII 2026)

| FV | BEFORE N/V/B | AFTER N/V/B | Δ brutto | Operacja |
|----|--------------|-------------|----------|----------|
| FV/7/12/2026 | 5714.29 / 285.71 / 6000.00 | 5714.29 / 285.71 / 6000.00 | 0.00 | STAMP (`gross`/`120.00`) |
| FV/16/12/2026 | 2285.71 / 114.29 / 2400.00 | 2285.71 / 114.29 / 2400.00 | 0.00 | STAMP |
| FV/17/12/2026 | 2285.80 / 114.29 / **2400.09** | 2285.71 / 114.29 / **2400.00** | **-0.09** | REPAIR + STAMP |

**SIMULATION_RESULT:** PASS (izolowana) — 31 stamp + 1 repair; suma Δ jak poniżej.

| Delta (tylko A+B) | Wartość |
|-------------------|---------|
| TOTAL_NET_DELTA | **-0.09** |
| TOTAL_VAT_DELTA | **0.00** |
| TOTAL_GROSS_DELTA | **-0.09** |

## Zestawienie proponowanych zmian (A+B+C)

Pełna tabela: `docs/reports/assets/gwo-ifg-invoice-price-mode-data-repair-0001a/proposed_changes_table.md`  
Manifest JSON/CSV: `manifest.json`, `manifest.csv`

Skrót krytyczny:

| Cat | FV | Operacja | Δ brutto | Uwagi |
|-----|-----|----------|----------|-------|
| A ×31 | FV/2,4–16,18–34/12/2026 | STAMP_MODE_ONLY | 0.00 | Dowód: PZ/2026/0004/PZ @ 120.00 gross + line math |
| B ×1 | FV/17/12/2026 | REPAIR_AMOUNTS_AND_STAMP | -0.09 | Jedyna korekta kwot |
| C ×2 | FV/3/12/2026 | MANUAL_REVIEW | 0.00 | Brak snapshotu po nazwie pozycji |

Wpłaty niezerowe wśród A (bez zmiany kwot/wpłat): FV/15 paid 2400; FV/22 paid 2000; FV/33 paid 1600.

## Audyt FA(3) — generator (bez zmian kodu)

Źródła: [MF — struktura FA](https://ksef.podatki.gov.pl/informacje-ogolne-ksef-20/faktura-ustrukturyzowana-i-struktura-logiczna-fa/), lokalne `app/integrations/ksef/fa3.xsd`, `mapper.py`, archiwum `SALE_FA3_P11A_REJECTION_FIX.md`.

### Stan obecny (`FA3Mapper.invoice_to_xml`)

| Pole FA(3) | Znaczenie (XSD) | Generator IFG |
|------------|-----------------|---------------|
| P_9A | Cena jednostkowa **netto** | **EMIT** (`unit_price_net`) |
| P_9B | Cena jednostkowa **brutto** (art. 106e ust. 7 i 8) | **NIE emitowane** |
| P_11 | Wartość sprzedaży **netto** | **EMIT** (`net_total`) |
| P_11A | Wartość sprzedaży **brutto** (art. 106e ust. 7 i 8) | **NIE emitowane** (historycznie odrzucane gdy razem z P_11) |
| P_11Vat | VAT (art. 106e ust. 10) | opcjonalnie gdy `vat_total > 0` |
| P_12 | Stawka | EMIT |
| P_15 | Wartość całej FV | EMIT `total_gross` |
| Podsumowania VAT | `FA3Mapper._build_vat_totals` | EMIT |

Parser zakupów (`xml_parser.py`) już czyta P_9B / P_11A.

### FA3_GROSS_MAPPING_PLAN (implementacja osobnym GWO)

1. **NETTO (domyślny krajowy VAT):**  
   `P_9A` + `P_11` (+ opcjonalnie `P_11Vat`) + `P_12` — bez P_9B/P_11A.
2. **BRUTTO (art. 106e ust. 7/8):**  
   `P_9B` + `P_11A` + `P_12` — **zamiast** P_9A/P_11 (nie jednocześnie).  
   Warunek wejścia: `price_mode=gross` **oraz** jawna flaga/tryb „FA brutto” zgodny z ustawą (nie każdy zapis gross w IFG = art. 106e ust. 7/8).
3. **Wielopozycyjne / mieszane podstawy:**  
   - Per `FaWiersz`: wybór gałęzi netto vs brutto z `item.price_mode`.  
   - Mieszanka w jednej FV: dopuszczalna schematem (opcjonalne elementy per wiersz); wymaga walidacji XSD + reguł biznesowych (jednolite podsumowanie P_13–P_15).  
   - Testy: 1× netto, 1× brutto, N pozycji mieszanych, regresja „no P_11+P_11A”.
4. **Kolejność prac:** (a) kontrakt domenowy flagi FA-brutto, (b) mapper + XSD tests, (c) PDF/wizualizacja, (d) dopiero potem wysyłka KSeF.
5. **Poza zakresem 0001A:** zero zmian w `mapper.py`.

## Ochrona produkcji

| Guard | Status |
|-------|--------|
| PRODUCTION_DATA_UNCHANGED | **true** (tylko SELECT) |
| Brak migracji / zbiorczych UPDATE | PASS |
| Brak zmian accepted | PASS |
| Brak wysyłki KSeF | PASS |
| Brak zmian kodu produkcyjnego | PASS |
| Cursor On-Demand | nie włączany |

## Werdykt

```
AUDITED_INVOICES: 99
AUDITED_LINES: 102
UNSENT_MODE_STAMP_CANDIDATES: 31
UNSENT_AMOUNT_REPAIR_CANDIDATES: 1
AMBIGUOUS_CASES: 2
ACCEPTED_EXCLUDED: 68
TOTAL_NET_DELTA: -0.09
TOTAL_VAT_DELTA: 0.00
TOTAL_GROSS_DELTA: -0.09
PAYMENTS_UNCHANGED: true
SIMULATION_RESULT: PASS (isolated in-memory; FV/7 stamp, FV/16 stamp, FV/17 repair -0.09)
FA3_GROSS_MAPPING_PLAN: prepared (NET→P_9A/P_11; GROSS art.106e.7/8→P_9B/P_11A exclusive; mixed per-line; no code change)
PRODUCTION_DATA_UNCHANGED: true
VERDICT: AUDIT_COMPLETE_AWAITING_REPAIR_ACCEPTANCE
```

**Propozycja po akceptacji (osobne GWO EXECUTE):**

1. Stamp A (31): `UPDATE invoice_items SET price_mode='gross', unit_price_gross=120.00 WHERE id IN (…)`.
2. Repair B (1): FV/17 kwoty → 2285.71 / 114.29 / 2400.00 + stamp.
3. C: decyzja ręczna (rekomendacja stamp bez zmiany kwot **albo** pozostawienie).
4. D: zero.
5. FA(3) gross: osobny GWO implementacyjny.

## RELEASE STATE

- [x] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [ ] DEPLOYED_TO_DS723
- [ ] PRODUCTION_VERIFIED

(Audit-only; brak zmian aplikacji. Naprawa danych wymaga jawnej akceptacji.)

## Artefakty

- `docs/reports/assets/gwo-ifg-invoice-price-mode-data-repair-0001a/manifest.json`
- `docs/reports/assets/gwo-ifg-invoice-price-mode-data-repair-0001a/manifest.csv`
- `docs/reports/assets/gwo-ifg-invoice-price-mode-data-repair-0001a/proposed_changes_table.md`
- `docs/reports/assets/gwo-ifg-invoice-price-mode-data-repair-0001a/simulation_before_after.json`
