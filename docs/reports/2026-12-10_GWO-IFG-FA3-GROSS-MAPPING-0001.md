# GWO-IFG-FA3-GROSS-MAPPING-0001

**Data:** 2026-12-10  
**PR:** https://github.com/lukaszwyszom-creator/ifg/pull/32  
**FINAL_REPO_SHA / RUNTIME:** `064608d`

## STATUS

```
PREVIOUS_GWO_CLOSED: DATA-REPAIR-0001B → PRODUCTION_VERIFIED
FV3_STAMP_COUNT: 2
FV3_AMOUNTS_UNCHANGED: true (Δ 0.00)
FA3_OFFICIAL_CONTRACT_VERIFIED: true (MF FA(3) + XSD CRD 13775 + art. 106e ust. 7/8/9/10 + broszura)
NET_MAPPING: P_9A + P_11 (+ opc. P_11Vat) + P_12
GROSS_MAPPING: P_9B + P_11A (+ opc. P_11Vat) + P_12  [exclusive]
MIXED_MODE_POLICY: ALLOWED_PER_LINE (XSD); exclusive fields per FaWiersz
LEGACY_COMPATIBILITY: price_mode=null → NET path (no guessing)
ROUNDING_INTEGRITY: stored amounts are source of truth (no recalc)
XSD_VALIDATION: PASS (unit + prod XML)
SEMANTIC_VALIDATION: PASS (FV/3,7,16,17)
FV3_XML: P_9B=120 / P_11A=1200×2; P_13_3=2285.72; P_14_3=114.28; P_15=2400.00
FV7_XML: P_9B=120 / P_11A=6000; P_15=6000.00
FV16_XML: P_9B=120 / P_11A=2400; P_15=2400.00
FV17_XML: P_9B=120 / P_11A=2400; P_15=2400.00
PDF_REPORT_XML_TOTALS_MATCH: true (line_gross matches XML P_11A / P_15)
ACCEPTED_INVOICES_UNCHANGED: true
KSEF_TRANSMISSIONS_INITIATED: 0
KSEF_GROSS_LIVE_SEND: NOT_DONE (brak rzeczywistej transmisji FV BRUTTO do KSeF w tym GWO)
TEST_RESULTS: 172 targeted PASS; full suite 27 baseline fails (identical on a45f540)
FINAL_REPO_SHA: 064608d (code) / 261a25f (docs tip)
FINAL_RUNTIME_SHA: 064608d
PRODUCTION_HEALTH: ok
VERDICT: PRODUCTION_VERIFIED (technical XML on prod; live KSeF BRUTTO send deferred)
```


## 1. Domknięcie DATA-REPAIR-0001B

- RELEASE STATE → **PRODUCTION_VERIFIED** (potwierdzenie użytkownika).
- FV/3: użytkownik potwierdził ten sam towar @ 120,00 brutto; dopiski miejscowości informacyjne.

### FV/3 STAMP (kontrolowany)

| Check | Wynik |
|-------|-------|
| Preflight | PASS (`ready_for_submission`, brak KSeF ref, brak TX) |
| Backup | `fv3_stamp_before.json` |
| FOR UPDATE + commit | 2 pozycje |
| Kwoty N/V/B | bez zmian (1142.86/57.14/1200.00 ×2; totals 2285.72/114.28/2400.00) |
| Delta finansowa | **0.00** |
| Nazwy / ID / numeracja | zachowane |

## 2. Kontrakt FA(3)

Źródła:

- https://ksef.podatki.gov.pl/informacje-ogolne-ksef-20/struktura-logiczna-fa-3/
- lokalne `app/integrations/ksef/fa3.xsd` (CRD 13775)
- broszura MF FA(3); art. 106e ust. 7–10 ustawy o VAT

**Ustalenia:**

- Ust. 7/8: metoda „od brutto” → na pozycji **P_9B** i **P_11A zamiast** P_9A/P_11.
- Ust. 9: netto w podsumowaniu = brutto − VAT (u nas z utrwalonych `net_total` pozycji).
- Ust. 10: opcjonalne **P_11Vat** per pozycja (zachowane).
- XSD: pola opcjonalne per `FaWiersz` → mieszane tryby **dozwolone schematem**; implementacja: exclusive per linia.

## 3. Implementacja

`app/integrations/ksef/mapper.py`:

- `price_mode == "gross"` → P_9B (`unit_price_gross`) + P_11A (`gross_total`)
- inaczej / legacy null → P_9A + P_11
- brak równoczesnej emisji netto+brutto
- brak `unit_price_gross` przy gross → `KSeFMappingError` (blokada generowania)
- podsumowania VAT (`P_13_*`/`P_14_*`) i `P_15` z utrwalonych kwot

## 4. Testy

| Suite | Wynik |
|-------|-------|
| `test_ksef_mapper` + hardening + e2e + totals + fa3 city | **172 PASS** |
| Semantyczne: 20×120, 50×120, FV/3-like, mixed, legacy, block | PASS + XSD |
| Pełny `test-ifg.sh` | 27 FAIL — **baseline** (identyczne na `a45f540` sprzed zmiany) |

### SKIP_TESTS przy deploy — uzasadnienie

Pełny suite failuje niezależnie od tej zmiany (regex komunikatu `number_local`, guardian handoff, pypdf/env, numbering purchase direction, itd.).  
Potwierdzono te same FAIL na rodzicu `a45f540`.  
Targetowane testy FA(3)/totals: PASS. Deploy: `SKIP_TESTS=1` z tą analizą.

## 5. Release

1. PR #32 merge → `production` `064608d`  
2. Deploy DS723+ (`SKIP_TESTS=1`, build FE + api recreate)  
3. Runtime SHA `064608d`, `/health` ok  
4. READ-ONLY XML FV/3,7,16,17 — XSD + semantyka PASS; **0 transmisji**

## 6. Weryfikacja produkcyjna XML (READ-ONLY)

| FV | P_9B | P_11A | P_15 | P_13_3 / P_14_3 |
|----|------|-------|------|----------------|
| FV/3 | 120×2 | 1200×2 | 2400.00 | 2285.72 / 114.28 |
| FV/7 | 120 | 6000 | 6000.00 | 5714.29 / 285.71 |
| FV/16 | 120 | 2400 | 2400.00 | 2285.71 / 114.29 |
| FV/17 | 120 | 2400 | 2400.00 | 2285.71 / 114.29 |

Brak P_9A/P_11 na tych pozycjach. Accepted / archiwa XML / UPO nietknięte.

## RELEASE STATE

- [ ] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [x] DEPLOYED_TO_DS723
- [x] PRODUCTION_VERIFIED

**Uwaga weryfikacji:** `PRODUCTION_VERIFIED` dotyczy technicznej weryfikacji generatora XML FA(3) na produkcji (XSD + semantyka FV/3,7,16,17). **Rzeczywista transmisja faktury BRUTTO do KSeF nie została wykonana** w ramach tego GWO (`KSEF_TRANSMISSIONS_INITIATED: 0`).

## Artefakty

- `docs/reports/assets/gwo-ifg-fa3-gross-mapping-0001/fv3_stamp_*.json`
- `docs/reports/assets/gwo-ifg-fa3-gross-mapping-0001/prod_xml_verify.json`
