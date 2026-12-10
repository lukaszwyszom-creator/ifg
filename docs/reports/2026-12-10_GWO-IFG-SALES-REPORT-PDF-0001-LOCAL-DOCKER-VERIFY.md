# GWO-IFG-SALES-REPORT-PDF-0001 — lokalna weryfikacja Docker

Data: 2026-12-10  
Branch: `gwo/ifg-sales-report-pdf-0001`  
Wykonawca: Cursor (lokalny smoke test)

## Wyniki skrócone

| Check | Wynik |
|-------|--------|
| `.env` | Istnieje (gitignored) — bez eksportu z kontenera |
| `docker compose build api` | OK |
| `docker compose up -d --force-recreate api` | OK |
| `GET /health` | 200, `status: ok` |
| Login `admin` / `admin123` | 200 |
| `product-options` (2026) | 200, **28** pozycji (`items`) |
| `sales.pdf` (2026-12) | 200, **19 338 B**, **~0,325 s**, `%PDF-1.7`, **1 strona** |
| Zakres od>do | **422** + komunikat PL |
| Import modułów w `docker-api-1` | `ok` |

## Dowody

### Health

```bash
curl -s http://127.0.0.1:8000/health
```

```json
{"status":"ok","app_name":"Imperium Faktur G","version":"1.0.0","environment":"local","db_timezone":"UTC","db_timezone_utc":true,"regon":{"environment":"production","configured":true}}
```

### product-options

```bash
curl -s -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:8000/api/v1/invoices/reports/sales/product-options?issue_date_from=2026-01-01&issue_date_to=2026-12-31"
```

- HTTP 200, czas ~0,005 s  
- `len(items) == 28`

### PDF (grudzień 2026)

```bash
curl -s -o docs/reports/assets/gwo-ifg-sales-report-pdf-0001/sample-sales-report.pdf \
  -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:8000/api/v1/invoices/reports/sales.pdf?issue_date_from=2026-12-01&issue_date_to=2026-12-31&sort_by=number"
```

- HTTP 200, `time_total` ≈ **0,325 s**
- Plik: `docs/reports/assets/gwo-ifg-sales-report-pdf-0001/sample-sales-report.pdf` (19 338 bytes)
- Nagłówek: `%PDF-1.7`
- Strony (pypdf w kontenerze): **1**

### 422 — nieprawidłowy zakres dat

```bash
curl -s -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:8000/api/v1/invoices/reports/sales.pdf?issue_date_from=2026-12-31&issue_date_to=2026-12-01"
```

```json
{"detail":"Zakres dat jest nieprawidłowy (data od > data do)."}
```

HTTP **422**

### Moduły w kontenerze

```bash
docker exec docker-api-1 python -c \
  "from app.services.sales_report_service import SalesReportService; from app.services.sales_report_pdf import render_sales_report_pdf; print('ok')"
```

Output: `ok`

## Uwagi

- Nie tworzono faktur na produkcji.
- Brak commita w ramach tego zadania.
- Guardian CLI v3 wymaga podkomendy (np. `deploy check`); nie uruchamiano pełnego audytu endpointów w tym smoke teście.