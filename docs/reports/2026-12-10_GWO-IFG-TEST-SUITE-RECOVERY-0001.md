# GWO-IFG-TEST-SUITE-RECOVERY-0001

**Data:** 2026-12-10  
**Sprint:** LAMUS SPRINT 01 / GDD-0025  
**Baseline tip (start):** `261a25f` (docs) / runtime `064608d`

## STATUS KOŃCOWY

```
BASELINE_FAILED: 27
REAL_APPLICATION_BUGS: 4
OBSOLETE_TESTS: 8+ (cluster)
FIXTURE_ISSUES: 2
ENVIRONMENT_ISSUES: 1
OTHER_ISSUES: 0
ROOT_CAUSES_RESOLVED: 6 clusters
FINAL_TEST_COUNT: 1673 passed
FINAL_FAILED: 0
NEW_SKIPPED: 0
NEW_XFAIL: 0
REPEATED_FULL_SUITE: 2/2 PASS (identical 1673)
SKIP_TESTS_REQUIRED: false
DEPLOY_GATE_RESTORED: true (deploy-ds723.sh path bez SKIP_TESTS=1)
RUNTIME_REPO_INTEGRITY: worktree CRLF-only drift (3 pliki); HEAD==origin/production@064608d przed tym deployem
ACCOUNTING_DATA_UNCHANGED: true (brak zmian danych księgowych / brak KSeF live)
GDD_0025_STATUS: DONE
FINAL_REPO_SHA: e55cbca
FINAL_RUNTIME_SHA: e55cbca
VERDICT: SUCCESS — pełna suite zielona ×2; bramka deploy bez SKIP_TESTS przywrócona; health ok
```

## 1. Domknięcie GWO-IFG-FA3-GROSS-MAPPING-0001

- RELEASE STATE: **PRODUCTION_VERIFIED** w zakresie **technicznej weryfikacji XML** FA(3) na produkcji.
- `KSEF_GROSS_LIVE_SEND: NOT_DONE` — **rzeczywista transmisja faktury BRUTTO do KSeF nie została wykonana** w ramach FA3 GWO.
- Raport: `docs/reports/2026-12-10_GWO-IFG-FA3-GROSS-MAPPING-0001.md`.

## 2. Baseline (przed naprawą)

| Metryka | Wartość |
|---------|---------|
| Runtime | `064608d` |
| Production tip (Mac) | `261a25f` |
| Targeted FA3 | 172 PASS |
| Full `test-ifg.sh` | **27 FAILED** |

## 3. Klasyfikacja 27 faili → klastry

### A. REAL_APPLICATION_BUGS

| # | Przyczyna | Naprawa |
|---|-----------|---------|
| 1 | Brak `InvoiceNumberPolicy.can_delete_sale_draft` / `compute_draft_renumbering` / `is_sale_number_locked` mimo wywołań w `InvoiceService` | Uzupełnienie policy wg `docs/FV_DRAFT_LOCKED_NUMBERING_MODEL.md` |
| 2 | Brak `InvoiceRepository.list_sale_in_month` / `update_number_local` / `delete_by_id`; `get_next_sequence_number` = COUNT zamiast MAX(seq) | Repo + MAX(seq)+1 |
| 3 | Brak `TransmissionRepository.get_invoice_ids_with_transmissions` | Metoda zbiorcza |
| 4 | Legacy gross trap w `InvoiceTotalsCalculator` przy zmianie `unit_price_net` bez mode | Explicit unit_net change → NET |

### B. OBSOLETE_TESTS (kontrakt się zmienił — testy zaktualizowane, asercje nie osłabione)

| Obszar | Zmiana kontraktu |
|--------|------------------|
| Guardian handoff | Tylko `GWO-IFG-*`; brak fallbacku do starszych unsent |
| Guardian preflight | Decision render jako ``\| **Decision** \| `GO` \|`` |
| Guardian plugins | `ifg.deploy.run.depends_on == [release.plan, release.evaluate]`; lista workflowów Sprint 5B+ |
| Domain invoice | Komunikat PL „numeru lokalnego” |
| Invoice API PDF | Wymaga `SettingsService` + mock renderer / bez real TX DB |
| Invoice transitions | Dostosowanie do aktualnych komunikatów/statusów |

### C. FIXTURE_ISSUES

| Test | Problem | Fix |
|------|---------|-----|
| `TestInvoiceNumberSequential` | `mark_as_ready` wymaga pozycji ze spójnymi sumami | Seed `InvoiceItemORM` |
| PDF / settings fixtures | Brak override settings service | Mock `get_settings_service` |

### D. ENVIRONMENT_ISSUES

| Problem | Fix |
|---------|-----|
| `tools/ksef-official-pdf` bez `node_modules` → fail renderer Node | `scripts/test-ifg.sh` robi `npm ci` gdy brak `node_modules` |

## 4. Integralność chronionych funkcji

Nie ruszano importu XLS / live KSeF / danych produkcyjnych. Naprawy ograniczone do:

- numeracji draft/locked (przywrócenie brakującej implementacji z modelu 2026-05),
- totals NET przy jawnej edycji ceny,
- TX id helper,
- testów + gate `test-ifg.sh`.

Chronione obszary (PDF CIRFMF, archiwum XML, edycja FV, kontrahenci, zestawienia, NETTO/BRUTTO, FA3, rozliczenia/magazyn) — brak regresji w 1673 PASS ×2.

## 5. Weryfikacja

```text
Run1: 1673 passed, 14 warnings — [test-ifg] OK (frontend build PASS)
Run2: 1673 passed, 14 warnings — [test-ifg] OK (frontend build PASS)
FAILED=0  NEW_SKIPPED=0  NEW_XFAIL=0
```

`deploy-ds723.sh` ponownie uruchamia `test-ifg.sh` gdy `SKIP_TESTS!=1`.

## 6. Audyt DS723+ (CRLF / dirty) — bez resetu

**HEAD (przed tym deployem):** `064608d` (= `origin/production` na NAS).

**Tracked dirty (3):**

- `app/api/routers/contractors.py`
- `app/persistence/models/invoice_item.py`
- `app/schemas/contractor.py`

**Ustalenie:** worktree ma CRLF; index/HEAD mają znormalizowane LF (`.gitattributes`: `* text=auto eol=lf`). Po normalizacji EOL treść **identyczna** z HEAD (diff 1:1 linii to artefakt EOL). Ostrzeżenie Git: „CRLF will be replaced by LF the next time Git touches it”.

**Przyczyna:** drift końców linii w worktree NAS (timestamps ~2026-12-09/10 — okolice operacji deploy/SMB/narzędzi), **nie** lokalna zmiana logiki aplikacji względem GitHub `064608d`.

**Untracked (operacyjne, poza Git):** `.env.production.bak*`, `backups/`, `logs/`, `frontend-react/._dist`, PDF raportu — nie wpływają na immutable snapshot kodu.

**Działanie:** **bez** `git reset --hard`. Deploy `git pull` + rebuild obrazu; CRLF worktree nie jest treściową rozbieżnością względem repo.

## 7. Release

- Review → commit → PR → merge do `production`.
- Deploy DS723+ **bez** `SKIP_TESTS=1` (zmiany aplikacji: policy/repo/totals).
- GDD-0025 → DONE.

## RELEASE STATE

- [ ] LOCAL_REVIEW_REQUIRED
- [ ] READY_FOR_DEPLOY
- [x] DEPLOYED_TO_DS723
- [x] PRODUCTION_VERIFIED

**Dowód:** PR https://github.com/lukaszwyszom-creator/ifg/pull/34 merged → `e55cbca`; deploy-ds723.sh bez `SKIP_TESTS=1`; `/health` → `"status":"ok"`; runtime HEAD `e55cbca`.

## Decyzje dla ChatGPT

Brak.
