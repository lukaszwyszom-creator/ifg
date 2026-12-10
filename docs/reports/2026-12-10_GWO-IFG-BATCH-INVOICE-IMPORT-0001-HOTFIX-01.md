# GWO-IFG-BATCH-INVOICE-IMPORT-0001-HOTFIX-01 — RAPORT KOŃCOWY

**Data zamknięcia formalnego:** 2026-12-10  
**Baseline runtime (przed hotfixem):** `74f726e`  
**Runtime aplikacji hotfixu (deploy):** `03ad4f4`  
**Aktualny HEAD git na DS723+:** `2df4626` (docs RELEASE STATE; ancestor zawiera `03ad4f4`)  
**Bez ponownego wdrożenia** — aktualny deploy uznany za prawidłowy.

---

## 1. Przyczyna błędów interfejsu

| Objaw | Root cause |
|-------|------------|
| Sidebar zasłania lewą część okna importera | Backdrop/dialog wizarda miał `z-index` poniżej Sidebara (`100`) |
| Nieprawidłowe pozycjonowanie / warstwowanie | Własny modal bez wzorca `SalesReportDialog` (fixed backdrop + center + `z-index: 1200`) |
| Białe pola w ciemnym motywie | Style inputów/selectów jak light theme; brak `color-scheme: dark` |
| Słaby kontrast etykiet | Kolory etykiet niedostosowane do chrome `#1a1d24` |
| Niespójne przyciski | Brak tokenów cancel / secondary / gold primary jak w zestawieniu PDF |
| Słabe wykorzystanie przestrzeni | Jedna szerokość na wszystkie etapy; brak sticky footer przy scrollu body |

Logika importera (API / commit / KSeF) **nie była przyczyną** FAIL UI.

---

## 2. Zakres wykonanych poprawek

Pliki:

- `frontend-react/src/components/invoice/BatchInvoiceWizard.jsx`
- `frontend-react/src/components/invoice/BatchInvoiceWizard.module.css`

Zmiany UI (bez zmiany logiki biznesowej):

1. Backdrop `position: fixed; inset: 0; z-index: 1200` — wzór `SalesReportDialog`.
2. Chrome IFG: tło `#1a1d24`, złoto `#c9a227` / `#f5d78e`, pola `#0f1218`, etykiety `#d0d5dd`.
3. `color-scheme: dark` na input/select.
4. Przyciski: `cancelBtn`, `secondaryBtn`, `primaryBtn`, `rowAction`.
5. Szerokości etapów: compact `640` → walidacja `1180` → podsumowanie `720`.
6. Layout: przewijane `body` + sticky `footer` (nawigacja zawsze dostępna).
7. Struktura dialogu: header / steps / body / footer; `stopPropagation` na dialogu.

PR aplikacji: [#38](https://github.com/lukaszwyszom-creator/ifg/pull/38) → merge `03ad4f4`.  
PR docs state: [#39](https://github.com/lukaszwyszom-creator/ifg/pull/39) → merge `2df4626`.

---

## 3. Wyniki Playwright E2E (rzeczywista aplikacja)

**Środowisko:** live `http://127.0.0.1:3012` (production dist) + lokalne API Docker (`environment: local`).  
**Nie** makieta HTML.  
**Dane izolowane** (tylko lokalna DB): Excel `hotfix01_isolated_series_b.xlsx`, NIP `85020020**`, bez transmisji KSeF.

### Rozdzielczości × tryby IFG

| Rozdzielczość | Simple `/ui/invoices` | Advanced `/ui/dashboard` |
|---------------|------------------------|---------------------------|
| 1280×720 | PASS (step1) | PASS (step1) |
| 1440×900 | PASS (step1) | PASS step1–3 |
| 1920×1080 | PASS full flow | PASS (step1) |
| 2560×1440 | PASS (step1) | PASS (step1) |

### Metryki UI (przykłady z `e2e-report.json`)

- `backdropZ: "1200"`, `sidebarZ: "100"`
- inputBg `rgb(15, 18, 24)`, dialogBg `rgb(26, 29, 36)`
- primaryBg `rgb(201, 162, 39)`
- szerokości: step1 `640`, step2 `1180`, step3 `720`
- footer widoczny na wszystkich etapach

**Uwaga:** na szerokim etapie 2 przy 1440×900 dialog geometrycznie nachodzi na pas sidebara, ale warstwa modalu jest **nad** sidebar (`1200 > 100`) — pełna widoczność potwierdzona zrzutem.

---

## 4. Trzy etapy importera — wynik kompletnego przepływu

| Etap | Dowód | Wynik |
|------|-------|-------|
| 1. Konfiguracja | wybór towaru, cena brutto 120, upload XLSX | PASS — `flow-01-config.png` |
| 2. Walidacja + edycja | tabela, edit `AlphaHF` → `AlphaHF-EDIT` | PASS — `flow-02*.png` |
| 3. Zatwierdzenie | podsumowanie → **Utwórz faktury** | PASS — commit HTTP **200**, `status: committed`, **3** faktury |
| Zapis serii | faktury `ready_for_submission` | PASS — bez KSeF |
| Zestawienie PDF | przycisk w historii serii | PASS — `flow-05/06-*.png` |

---

## 5. Zrzuty rzeczywistego interfejsu

Katalog: `docs/reports/assets/gwo-ifg-batch-invoice-import-0001-hotfix-01/` (19 PNG + Excel + `e2e-report.json`)

**Flow:**

- `flow-01-config.png`
- `flow-02-validation.png`
- `flow-02b-after-edit.png`
- `flow-03-summary-before-commit.png`
- `flow-04-after-commit.png`
- `flow-05-history-with-pdf.png`
- `flow-06-after-pdf-click.png`

**Multi-res / tryby:** `simple-*-step1.png`, `advanced-*-step1.png`, `advanced-1440-step2.png`, `advanced-1440-step3.png`

---

## 6. Pełna suite `test-ifg.sh`

| Moment | Wynik |
|--------|-------|
| Przed PR | **1689 passed**, 14 warnings, `[test-ifg] OK` (~40.6 s) |
| W trakcie `deploy-ds723.sh` | **1689 passed**, `[test-ifg] OK` (~39.2 s) |
| `SKIP_TESTS` | **nie użyto** (`SKIP_TESTS=1` nie ustawione) |

---

## 7. Deploy bez `SKIP_TESTS=1`

```text
[deploy] Deploy commit 03ad4f4 → DS723+ (branch production)
… test-ifg.sh → 1689 passed …
[deploy] Deploy zakończony (commit: 03ad4f4)
```

Frontend zbudowany na Mac mini i zsynchronizowany `dist/` → NAS.  
**Ponowne wdrożenie przy domknięciu: NIE** (runtime prawidłowy).

---

## 8. Zgodność SHA i health (stan przy domknięciu)

| Element | Wartość |
|---------|---------|
| Deploy aplikacji | `03ad4f4` (merge PR #38) |
| HEAD git DS723+ | `2df4626` (docs PR #39; zawiera `03ad4f4`) |
| Ancestor check | `03ad4f4` ⊂ HEAD → **YES** |
| Dist CSS | `index-B4ZwZShk.css` — zawiera `dialogWide`, `z-index:1200` |
| Dist JS | `index-BPgYilB-.js` |
| Health | `{"status":"ok","environment":"production",…}` |
| Kontenery | `api` / `worker` / `db` — healthy |

---

## 9. Integralność danych produkcyjnych

| Kontrola | Wynik |
|----------|-------|
| E2E commit / kontrahenci hotfix | **tylko lokalna DB** (Docker local), nie DS723+ |
| Probe prod DB: NIP `8501001*` / `8502002*` | **0 wierszy** |
| Transmisja KSeF w przepływie | **brak** (status `ready_for_submission`) |
| Modyfikacja danych produkcyjnych | **brak** |
| Cursor On-Demand | **nie użyto** |

---

## 10. Procesy tymczasowe

Zamknięte lokalne serwery testowe: porty **3012**, **3011**, **8765** (oraz sprawdzenie 3000 / 18765 — idle).

---

## RELEASE STATE

- [ ] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [x] DEPLOYED_TO_DS723
- [ ] PRODUCTION_VERIFIED

**`PRODUCTION_VERIFIED` dopiero po jawnej akceptacji użytkownika.**

---

## Decyzje dla ChatGPT

Brak.
