# GWO-IFG-SALES-REPORT-PDF-0001 — Playwright E2E (port 3012)

Data: 2026-12-10  
Target: `http://127.0.0.1:3012/ui/` (dist `index-CzImf746.js` + API proxy → `:8000`)  
Login: `admin` / `admin123`  
Runner: `node frontend-react/scripts/gwo-ifg-sales-report-pdf-0001-e2e.mjs`  
Chromium: `~/Library/Caches/ms-playwright/chromium-1234/.../Google Chrome for Testing`

## 🩷 STATUS KOŃCOWY

✅ Co działa  
- Widok prosty: przycisk „Zestawienie PDF”, dialog ze wszystkimi polami i hintem towaru  
- Generacja PDF `2026-01-01`…`2026-12-31`: HTTP 200, `%PDF-`, popup blob, dialog zamyka się  
- Guard double-submit: „Generowanie…” + disabled Generuj/Anuluj  
- Zakres pusty `2099-01-01`…`2099-01-31`: PDF ~17 KB (komunikat braku faktur w treści PDF)  
- Anuluj zamyka dialog  
- Widok zaawansowany (`/dashboard`): ten sam dialog + screenshot  
- Intercept `sales.pdf` → `e2e-sales-report.pdf` (**52 967 B**)  
- `pageerror` / uncaught JS: **0**

⚠️ Znane problemy  
- Przy zmianie „Data od” na 2099 przed „Data do” leci jednorazowy **HTTP 422** na `product-options` (od>do) — bez wpływu na flow generacji pustego PDF

❌ Co nie działa  
- Brak

## A. Root cause

N/A — weryfikacja E2E zakończona sukcesem.

## B. Zmienione pliki

| Plik | Uwagi |
|------|--------|
| `frontend-react/scripts/gwo-ifg-sales-report-pdf-0001-e2e.mjs` | Nowy skrypt E2E (nie commitowany) |
| `docs/reports/assets/gwo-ifg-sales-report-pdf-0001/01-dialog-simple.png` | Screenshot |
| `docs/reports/assets/gwo-ifg-sales-report-pdf-0001/02-dialog-advanced.png` | Screenshot |
| `docs/reports/assets/gwo-ifg-sales-report-pdf-0001/e2e-sales-report.pdf` | Intercept network |
| `frontend-react/node_modules/playwright` | `npm install playwright@1.49.1 --no-save` (lokalnie) |

## C. Deploy

Nie wykonano (zgodnie z GWO).

## D. Testy

```bash
# Serwer już działał na :3012 (HTTP 200 /ui/)
node frontend-react/scripts/gwo-ifg-sales-report-pdf-0001-e2e.mjs
# exit code 0, overall PASS
```

Checklist (skrót):

| # | Cel | Wynik |
|---|-----|-------|
| 1 | Dialog simple + `01-dialog-simple.png` | PASS |
| 2 | Pola + hint towaru + przyciski | PASS |
| 3 | PDF 2026 + double-submit + JS 0 | PASS |
| 4 | Dialog advanced + `02-dialog-advanced.png` | PASS |
| 5 | Pusty zakres 2099 | PASS (PDF pusty) |
| 6 | Anuluj | PASS |

**Tekst semantyki filtra towaru (w dialogu):**  
„Filtr towaru obejmuje całe faktury zawierające wskazany towar — w zestawieniu widać też pozostałe pozycje tych faktur.”

## E. Następny krok

- Opcjonalnie: debounce / pomijanie `product-options` gdy `dateFrom > dateTo` (UX debt).  
- Deploy GWO po review lokalnym (Guardian + release state).

## RELEASE STATE

- [x] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [ ] DEPLOYED_TO_DS723
- [ ] PRODUCTION_VERIFIED

## Decyzje dla ChatGPT

Brak.

## GENERATED REPORTS

- `/Volumes/WorkspaceSSD/projects/ifg_standalone/docs/reports/2026-12-10_GWO-IFG-SALES-REPORT-PDF-0001-PLAYWRIGHT-E2E.md`