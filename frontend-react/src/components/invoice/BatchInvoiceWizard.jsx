import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { invoiceBatchesApi } from '../../api/invoiceBatches';
import { warehouseItemsApi } from '../../api/warehouseItems';
import { invoicesApi } from '../../api/invoices';
import { formatAmountNeutral } from '../../utils/amountFormatting';
import styles from './BatchInvoiceWizard.module.css';

const STATUS_LABEL = {
  ready: 'Gotowy',
  needs_input: 'Do uzupełnienia',
  amount_mismatch: 'Rozbieżność kwot',
  potential_duplicate: 'Potencjalny duplikat',
  skipped: 'Bez faktury (FV)',
  technical: 'Techniczny',
  error: 'Błąd',
};

const STATUS_CLASS = {
  ready: styles.statusReady,
  needs_input: styles.statusNeeds,
  amount_mismatch: styles.statusMismatch,
  potential_duplicate: styles.statusDup,
  skipped: styles.statusSkip,
  technical: styles.statusSkip,
  error: styles.statusError,
};

const UNRESOLVED = new Set([
  'needs_input',
  'amount_mismatch',
  'potential_duplicate',
  'error',
]);

function todayISO() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

function errMessage(err) {
  const data = err?.response?.data;
  const apiMsg = data?.error?.message;
  if (typeof apiMsg === 'string' && apiMsg.trim()) return apiMsg;
  const detail = data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map((x) => x.msg || JSON.stringify(x)).join('; ');
  const raw = err?.message || '';
  if (/request failed with status code/i.test(raw)) {
    const code = err?.response?.status;
    if (code === 422) {
      return 'Nie można wykonać operacji — dane wymagają poprawy lub uzgodnienia (walidacja).';
    }
    return `Operacja nie powiodła się (HTTP ${code || '?'}).`;
  }
  return raw || 'Nieznany błąd';
}

function formatQty(value) {
  if (value == null || value === '') return '—';
  const n = Number(value);
  if (!Number.isFinite(n)) return String(value);
  if (Number.isInteger(n) || Math.abs(n - Math.round(n)) < 1e-9) {
    return String(Math.round(n));
  }
  return n.toLocaleString('pl-PL', { maximumFractionDigits: 4 });
}

function formatMoney(value) {
  if (value == null || value === '') return '—';
  return formatAmountNeutral(value);
}

function formatVatRate(value) {
  if (value == null || value === '') return '—';
  const n = Number(value);
  if (!Number.isFinite(n)) return `${value}%`;
  if (Number.isInteger(n) || Math.abs(n - Math.round(n)) < 1e-9) {
    return `${Math.round(n)}%`;
  }
  return `${String(n).replace(/(\.\d*?[1-9])0+$|\.0+$/, '$1').replace('.', ',')}%`;
}

function formatPriceMode(mode) {
  if (mode === 'gross') return 'brutto';
  if (mode === 'net') return 'netto';
  return mode || '—';
}

function formatPaymentMethod(method) {
  if (method === 'cash') return 'gotówka';
  if (method === 'transfer') return 'przelew';
  return method || '—';
}

const KSEF_STATUS_PL = {
  ready_for_submission: 'gotowa do wysyłki',
  accepted: 'zaakceptowana',
  rejected: 'odrzucona',
  pending: 'oczekująca',
  sent: 'wysłana',
  failed: 'błąd',
  draft: 'szkic',
};

function localizeValidationMessage(msg) {
  if (!msg) return msg;
  let out = String(msg);
  for (const [en, pl] of Object.entries(KSEF_STATUS_PL)) {
    out = out.replace(new RegExp(`\\b${en}\\b`, 'gi'), pl);
  }
  out = out.replace(/status KSeF\/IFG:/gi, 'status KSeF:');
  return out;
}

function rowRemountKey(row) {
  // Wymusza remount inputów po odświeżeniu stanu z backendu (naprawa defaultValue).
  return [
    row.id,
    row.nip || '',
    row.contractor_name || '',
    row.payment_method || '',
    row.due_date || '',
    row.quantity ?? '',
    row.amount_paid ?? '',
    row.status,
    row.included ? '1' : '0',
    (row.validation_messages || []).length,
  ].join('|');
}

function computeUnresolved(counts) {
  if (counts.unresolved != null && counts.unresolved !== '') {
    return Number(counts.unresolved) || 0;
  }
  return (
    Number(counts.needs_input || 0) +
    Number(counts.amount_mismatch || 0) +
    Number(counts.potential_duplicate || 0) +
    Number(counts.error || 0)
  );
}

function remainingOf(row) {
  const gross = Number(row.computed_gross ?? row.excel_gross ?? 0);
  const paid = Number(row.amount_paid ?? 0);
  if (!Number.isFinite(gross)) return null;
  return gross - (Number.isFinite(paid) ? paid : 0);
}

function isSalesRow(row) {
  return row.status !== 'technical';
}

function isExplicitlyExcluded(row) {
  return !row.included && row.status !== 'skipped' && row.status !== 'technical';
}

/**
 * Trzyetapowy wizard: konfiguracja → walidacja → zatwierdzenie.
 */
export default function BatchInvoiceWizard({ open, onClose, onCommitted }) {
  const [step, setStep] = useState(1);
  const [catalog, setCatalog] = useState([]);
  const [history, setHistory] = useState([]);
  const [itemId, setItemId] = useState('');
  const [unit, setUnit] = useState('');
  const [unitPrice, setUnitPrice] = useState('');
  const [priceMode, setPriceMode] = useState('net');
  const [vatRate, setVatRate] = useState('');
  const [issueDate, setIssueDate] = useState(todayISO());
  const [saleDate, setSaleDate] = useState(todayISO());
  const [file, setFile] = useState(null);
  const [sheets, setSheets] = useState([]);
  const [sheetName, setSheetName] = useState('');
  const [batch, setBatch] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [info, setInfo] = useState('');
  const [statusFilter, setStatusFilter] = useState('active'); // active | all | ready | unresolved | excluded | no_invoice
  const stateGenRef = useRef(0);

  const selectedItem = useMemo(
    () => catalog.find((c) => String(c.id) === String(itemId)),
    [catalog, itemId]
  );

  function applyCanonicalBatch(fresh) {
    const gen = ++stateGenRef.current;
    setBatch(fresh);
    return gen;
  }

  function applyCanonicalBatchIfCurrent(fresh, gen) {
    if (gen !== stateGenRef.current) return false;
    setBatch(fresh);
    return true;
  }

  const loadMeta = useCallback(async () => {
    const [items, batches] = await Promise.all([
      warehouseItemsApi.list(false),
      invoiceBatchesApi.list().catch(() => []),
    ]);
    const list = Array.isArray(items) ? items : items?.items || [];
    setCatalog(list);
    setHistory(Array.isArray(batches) ? batches : []);
  }, []);

  useEffect(() => {
    if (!open) return;
    setStep(1);
    setBatch(null);
    setError('');
    setInfo('');
    setItemId('');
    setUnit('');
    setUnitPrice('');
    setPriceMode('net');
    setVatRate('');
    setFile(null);
    setSheets([]);
    setSheetName('');
    setStatusFilter('active');
    loadMeta().catch((e) => setError(errMessage(e)));
  }, [open, loadMeta]);

  useEffect(() => {
    if (!selectedItem) {
      setUnit('');
      setUnitPrice('');
      setVatRate('');
      setPriceMode('net');
      return;
    }
    setUnit(selectedItem.unit || 'szt');
    const mode = selectedItem.suggested_sale_price_mode || 'net';
    setPriceMode(mode === 'gross' ? 'gross' : 'net');
    const price =
      mode === 'gross'
        ? selectedItem.suggested_sale_price
        : selectedItem.default_price_net ?? selectedItem.suggested_sale_price;
    setUnitPrice(price != null && price !== '' ? String(price) : '');
    setVatRate(selectedItem.vat_rate != null ? String(selectedItem.vat_rate) : '');
  }, [selectedItem]);

  const canGoValidate = Boolean(
    itemId &&
      file &&
      unit &&
      unitPrice &&
      Number(unitPrice) > 0 &&
      vatRate !== '' &&
      Number.isFinite(Number(vatRate)) &&
      issueDate &&
      saleDate &&
      (sheets.length <= 1 || sheetName)
  );

  const summary = batch?.validation_summary || {};
  const counts = summary.counts || {};
  const totals = summary.totals || {};
  const unresolvedCount = computeUnresolved(counts);
  const commitBlockReasons = Array.isArray(summary.commit_block_reasons)
    ? summary.commit_block_reasons
    : [];
  const canCommit =
    Boolean(summary.can_commit) &&
    unresolvedCount === 0 &&
    Number(counts.ready || 0) > 0 &&
    commitBlockReasons.length === 0;
  const countersReconciled =
    counts.partition_ok !== false &&
    (counts.accounted == null ||
      Number(counts.accounted) === Number(counts.total || 0));

  const visibleRows = useMemo(() => {
    const rows = (batch?.rows || []).filter(isSalesRow);
    switch (statusFilter) {
      case 'ready':
        return rows.filter((r) => r.status === 'ready' && r.included);
      case 'unresolved':
        return rows.filter((r) => r.included && UNRESOLVED.has(r.status));
      case 'excluded':
        return rows.filter(isExplicitlyExcluded);
      case 'no_invoice':
        return rows.filter((r) => r.status === 'skipped');
      case 'all':
        return rows;
      case 'active':
      default:
        // domyślnie ukryj „bez faktury” i techniczne (już odfiltrowane)
        return rows.filter((r) => r.status !== 'skipped');
    }
  }, [batch, statusFilter]);

  if (!open) return null;

  async function onPickFile(f) {
    setFile(f);
    setSheets([]);
    setSheetName('');
    setError('');
    if (!f) return;
    try {
      const infoResp = await invoiceBatchesApi.inspect(f);
      setSheets(infoResp.sheets || []);
      if ((infoResp.sheets || []).length === 1) setSheetName(infoResp.sheets[0]);
    } catch (e) {
      setError(errMessage(e));
    }
  }

  async function goValidate() {
    setError('');
    setInfo('');
    if (!canGoValidate) {
      setError('Wybierz towar z kartoteki, plik oraz uzupełnij poprawne parametry serii.');
      return;
    }
    setBusy(true);
    try {
      const created = await invoiceBatchesApi.create({
        file,
        sheetName: sheetName || undefined,
        seriesParams: {
          warehouse_item_id: itemId,
          unit,
          unit_price: unitPrice,
          price_mode: priceMode,
          vat_rate: vatRate,
          issue_date: issueDate,
          sale_date: saleDate,
        },
      });
      setBatch(created);
      setStep(2);
      setStatusFilter('active');
    } catch (e) {
      setError(errMessage(e));
    } finally {
      setBusy(false);
    }
  }

  async function refreshBatch() {
    if (!batch?.id) return;
    const gen = ++stateGenRef.current;
    const fresh = await invoiceBatchesApi.get(batch.id);
    applyCanonicalBatchIfCurrent(fresh, gen);
  }

  async function patchRow(rowId, body) {
    setBusy(true);
    setError('');
    const gen = ++stateGenRef.current;
    try {
      // API zwraca kanoniczny stan serii
      const fresh = await invoiceBatchesApi.patchRow(batch.id, rowId, body);
      applyCanonicalBatchIfCurrent(fresh, gen);
    } catch (e) {
      setError(errMessage(e));
    } finally {
      setBusy(false);
    }
  }

  async function acknowledgeDuplicate(row) {
    const ok = window.confirm(
      'Wystawić ten rekord mimo wykrytego podobieństwa do istniejącej faktury?\n\n' +
        'To świadoma decyzja — system nie zablokuje zapisu tej pozycji z powodu duplikatu.'
    );
    if (!ok) return;
    const gen = ++stateGenRef.current;
    try {
      const fresh = await invoiceBatchesApi.acknowledgeDuplicate(batch.id, row.id);
      applyCanonicalBatchIfCurrent(fresh, gen);
      setInfo('Zaakceptowano wystawienie mimo podobieństwa.');
    } catch (e) {
      setError(errMessage(e));
    }
  }

  async function cancelCurrentSeries() {
    if (!batch?.id) return;
    const ok = window.confirm(
      'Anulować bieżącą serię roboczą i wrócić do konfiguracji?\n\n' +
        'Stan walidacji nie zostanie przywrócony. Możesz wczytać poprawiony arkusz od nowa.\n' +
        'Zatwierdzone faktury (jeśli były) nie są zmieniane.'
    );
    if (!ok) return;
    setBusy(true);
    setError('');
    try {
      await invoiceBatchesApi.cancel(batch.id);
      setBatch(null);
      setStep(1);
      setFile(null);
      setSheets([]);
      setSheetName('');
      setInfo('Seria anulowana. Wczytaj poprawiony arkusz, aby rozpocząć nowy import.');
      await loadMeta();
    } catch (e) {
      setError(errMessage(e));
    } finally {
      setBusy(false);
    }
  }

  function goSummary() {
    setError('');
    setInfo('');
    if (!countersReconciled) {
      setError(
        `Niespójne liczniki (suma kategorii ${counts.accounted ?? '?'} ≠ sprzedażowe ${counts.total ?? '?'}). Odśwież serię.`
      );
      return;
    }
    if (unresolvedCount > 0 || commitBlockReasons.length > 0) {
      setError(
        commitBlockReasons[0] ||
          `Nie można przejść do zatwierdzenia: ${unresolvedCount} nierozwiązanych rekordów. ` +
            'Popraw dane, zaakceptuj duplikat albo świadomie wyklucz rekord.'
      );
      setStatusFilter('unresolved');
      return;
    }
    if (!Number(counts.ready || 0)) {
      setError('Brak rekordów gotowych do wystawienia.');
      return;
    }
    setStep(3);
  }

  async function commit() {
    setBusy(true);
    setError('');
    setInfo('');
    if (!canCommit) {
      setError(
        commitBlockReasons.join(' ') ||
          'Seria nie jest w pełni zwalidowana — usuń nierozwiązane rekordy przed utworzeniem faktur.'
      );
      setBusy(false);
      return;
    }
    const gen = ++stateGenRef.current;
    try {
      const committed = await invoiceBatchesApi.commit(batch.id);
      applyCanonicalBatchIfCurrent(committed, gen);
      setStep(3);
      setInfo(
        `Utworzono ${committed.commit_summary?.invoice_count || 0} faktur (READY_FOR_SUBMISSION). Bez transmisji KSeF.`
      );
      onCommitted?.(committed);
      await loadMeta();
    } catch (e) {
      setError(errMessage(e));
    } finally {
      setBusy(false);
    }
  }

  async function openSeriesPdf(publicId) {
    const buf = await invoicesApi.getSalesReportPdf({
      issue_date_from: '2000-01-01',
      issue_date_to: '2100-12-31',
      series_id: publicId,
      sort_by: 'number',
    });
    const blob = new Blob([buf], { type: 'application/pdf' });
    const url = URL.createObjectURL(blob);
    window.open(url, '_blank');
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  }

  const dialogWidthClass =
    step === 2 ? styles.dialogWide : step === 3 ? styles.dialogSummary : styles.dialogCompact;


  return (
    <div className={styles.backdrop} role="presentation" onClick={onClose}>
      <div
        className={`${styles.dialog} ${dialogWidthClass}`}
        role="dialog"
        aria-modal="true"
        aria-label="Faktury seryjne"
        onClick={(e) => e.stopPropagation()}
      >
        <header className={styles.header}>
          <div className={styles.titleBlock}>
            <h2 className={styles.title}>Faktury seryjne</h2>
            <p className={styles.subtitle}>
              Excel → walidacja → zapis w IFG. Bez automatycznej wysyłki do KSeF.
            </p>
          </div>
          <button type="button" className={styles.closeBtn} onClick={onClose} aria-label="Zamknij">
            ✕
          </button>
        </header>

        <div className={styles.steps}>
          <span className={`${styles.step} ${step === 1 ? styles.stepActive : ''}`}>1. Konfiguracja</span>
          <span className={`${styles.step} ${step === 2 ? styles.stepActive : ''}`}>2. Walidacja</span>
          <span className={`${styles.step} ${step === 3 ? styles.stepActive : ''}`}>3. Zatwierdzenie</span>
        </div>

        <div className={styles.body}>
          {error && (
            <div className={styles.error} role="alert">
              {error}
            </div>
          )}
          {info && <div className={styles.warn}>{info}</div>}

          {step === 1 && (
            <>
              <div className={styles.grid}>
                <label className={styles.field}>
                  <span>Towar z kartoteki</span>
                  <select value={itemId} onChange={(e) => setItemId(e.target.value)}>
                    <option value="">— wybierz —</option>
                    {catalog.map((it) => (
                      <option key={it.id} value={it.id}>
                        {it.name} ({it.unit || 'szt'})
                      </option>
                    ))}
                  </select>
                </label>
                <label className={styles.field}>
                  <span>Jednostka</span>
                  <input value={unit} onChange={(e) => setUnit(e.target.value)} disabled={!itemId} />
                </label>
                <label className={styles.field}>
                  <span>Cena jednostkowa (z kartoteki)</span>
                  <input
                    type="number"
                    step="0.01"
                    value={unitPrice}
                    onChange={(e) => setUnitPrice(e.target.value)}
                    disabled={!itemId}
                  />
                </label>
                <label className={styles.field}>
                  <span>Tryb NETTO/BRUTTO</span>
                  <select
                    value={priceMode}
                    onChange={(e) => setPriceMode(e.target.value)}
                    disabled={!itemId}
                  >
                    <option value="gross">BRUTTO</option>
                    <option value="net">NETTO</option>
                  </select>
                </label>
                <label className={styles.field}>
                  <span>Stawka VAT %</span>
                  <input
                    type="number"
                    step="0.01"
                    value={vatRate}
                    onChange={(e) => setVatRate(e.target.value)}
                    disabled={!itemId}
                  />
                </label>
                <label className={styles.field}>
                  <span>Data wystawienia</span>
                  <input type="date" value={issueDate} onChange={(e) => setIssueDate(e.target.value)} />
                </label>
                <label className={styles.field}>
                  <span>Data sprzedaży</span>
                  <input type="date" value={saleDate} onChange={(e) => setSaleDate(e.target.value)} />
                </label>
                <label className={styles.field}>
                  <span>Plik XLS / XLSX</span>
                  <input
                    type="file"
                    accept=".xls,.xlsx,application/vnd.ms-excel,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                    onChange={(e) => onPickFile(e.target.files?.[0] || null)}
                  />
                </label>
                {sheets.length > 1 && (
                  <label className={styles.field}>
                    <span>Arkusz</span>
                    <select value={sheetName} onChange={(e) => setSheetName(e.target.value)}>
                      <option value="">— wybierz —</option>
                      {sheets.map((s) => (
                        <option key={s} value={s}>
                          {s}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
              </div>

              <h3 className={styles.sectionTitle}>Historia serii</h3>
              <div className={styles.historyList}>
                {history.length === 0 && (
                  <div className={styles.subtitle}>Brak wcześniejszych serii.</div>
                )}
                {history.map((h) => (
                  <div key={h.id} className={styles.historyItem}>
                    <div>
                      <strong>{h.public_id}</strong>
                      <div className={styles.historyMeta}>
                        {h.status === 'cancelled'
                          ? 'anulowana (robocza)'
                          : h.status === 'committed'
                            ? 'zatwierdzona'
                            : h.status}{' '}
                        · {h.filename} · faktur: {h.invoice_count || 0}
                      </div>
                    </div>
                    <div className={styles.footerRight}>
                      {h.status === 'committed' && (
                        <button
                          type="button"
                          className={styles.secondaryBtn}
                          onClick={() => openSeriesPdf(h.public_id).catch((e) => setError(errMessage(e)))}
                        >
                          Zestawienie PDF
                        </button>
                      )}
                      {(h.status === 'draft' || h.status === 'ready') && (
                        <button
                          type="button"
                          className={styles.secondaryBtn}
                          onClick={async () => {
                            const b = await invoiceBatchesApi.get(h.id);
                            applyCanonicalBatch(b);
                            setStep(2);
                            setError('');
                            setInfo('');
                          }}
                        >
                          Wznów
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </>
          )}

          {step === 2 && batch && (
            <>
              {summary.requires_reimport && (
                <div className={styles.error} role="alert">
                  Ta seria zawiera historyczne połączenia rekordów. Anuluj serię i zaimportuj arkusz
                  ponownie (1 wiersz XLS = 1 faktura).
                </div>
              )}
              <div className={styles.summaryBox}>
                <button
                  type="button"
                  className={`${styles.summaryItem} ${styles.summaryClickable}`}
                  onClick={() => setStatusFilter('all')}
                >
                  Sprzedażowe
                  <strong>{counts.total ?? 0}</strong>
                </button>
                <button
                  type="button"
                  className={`${styles.summaryItem} ${styles.summaryClickable}`}
                  onClick={() => setStatusFilter('ready')}
                >
                  Gotowe
                  <strong>{counts.ready ?? 0}</strong>
                </button>
                <button
                  type="button"
                  className={`${styles.summaryItem} ${styles.summaryClickable} ${
                    unresolvedCount ? styles.summaryAlert : ''
                  }`}
                  onClick={() => setStatusFilter('unresolved')}
                >
                  Do poprawy
                  <strong>{unresolvedCount}</strong>
                </button>
                <button
                  type="button"
                  className={`${styles.summaryItem} ${styles.summaryClickable}`}
                  onClick={() => setStatusFilter('no_invoice')}
                >
                  Bez faktury
                  <strong>{counts.no_invoice_needed ?? 0}</strong>
                </button>
                <button
                  type="button"
                  className={`${styles.summaryItem} ${styles.summaryClickable}`}
                  onClick={() => setStatusFilter('excluded')}
                >
                  Pominięte
                  <strong>{counts.excluded ?? 0}</strong>
                </button>
                <button
                  type="button"
                  className={`${styles.summaryItem} ${styles.summaryClickable}`}
                  onClick={() => setStatusFilter('active')}
                >
                  Do zafakturowania
                  <strong>
                    {Number(counts.total || 0) - Number(counts.no_invoice_needed || 0)}
                  </strong>
                </button>
              </div>

              {!countersReconciled && (
                <div className={styles.error} role="alert">
                  Niespójne liczniki: suma kategorii {counts.accounted ?? '?'} ≠ sprzedażowe{' '}
                  {counts.total ?? '?'}. Odśwież serię (Wznów) lub popraw rekordy.
                </div>
              )}

              {(counts.technical || 0) > 0 && (
                <div className={styles.subtitle}>
                  Wiersze techniczne arkusza (np. RAZEM): {counts.technical} — nie są rekordami sprzedaży.
                </div>
              )}
              <div className={styles.subtitle}>
                Plan: {summary.invoice_count ?? '—'} faktur (1 wiersz = 1 faktura = 1 pozycja)
                {counts.technical ? ` · wiersze techniczne arkusza: ${counts.technical}` : ''}
              </div>

              <div className={styles.tableWrap}>
                <table className={`${styles.table} ${styles.tableSticky}`}>
                  <thead>
                    <tr>
                      <th className={styles.stickyCol1}>#</th>
                      <th className={styles.stickyCol2}>Miejscowość</th>
                      <th className={`${styles.colContractor} ${styles.stickyCol3}`}>Kontrahent</th>
                      <th className={styles.colNip}>NIP</th>
                      <th>Ilość</th>
                      <th>Brutto Excel</th>
                      <th>Brutto IFG</th>
                      <th>Wpłata</th>
                      <th>Pozostało</th>
                      <th>Płatność</th>
                      <th>Termin</th>
                      <th className={styles.colStatus}>Status</th>
                      <th className={styles.colActions}>Akcje</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visibleRows.map((row) => {
                      const rem = remainingOf(row);
                      const mismatch =
                        row.status === 'amount_mismatch' ||
                        (row.excel_gross != null &&
                          row.computed_gross != null &&
                          Math.abs(Number(row.excel_gross) - Number(row.computed_gross)) > 0.05);
                      const balMismatch =
                        row.excel_balance != null &&
                        rem != null &&
                        Math.abs(Number(row.excel_balance) - rem) > 0.05;
                      const verifiedBuyer = Boolean(row.buyer_id);
                      const msgs = (row.validation_messages || []).map(localizeValidationMessage);
                      return (
                        <tr
                          key={rowRemountKey(row)}
                          className={`${styles.compactRow} ${!row.included ? styles.rowExcluded : ''} ${
                            mismatch || balMismatch ? styles.rowMismatch : ''
                          }`}
                        >
                          <td className={styles.stickyCol1}>{row.source_row_number}</td>
                          <td className={styles.stickyCol2}>
                            <input
                              defaultValue={row.locality || ''}
                              onBlur={(e) => {
                                if (e.target.value !== (row.locality || '')) {
                                  patchRow(row.id, { locality: e.target.value });
                                }
                              }}
                            />
                          </td>
                          <td
                            className={`${styles.colContractor} ${styles.stickyCol3}`}
                            title={[row.contractor_name, row.buyer_address].filter(Boolean).join(' · ')}
                          >
                            {verifiedBuyer ? (
                              <div className={styles.buyerLocked}>
                                <strong>{row.contractor_name || '—'}</strong>
                                {row.buyer_address && (
                                  <div className={styles.cellHint}>{row.buyer_address}</div>
                                )}
                                <div className={styles.cellHint}>z kartoteki IFG</div>
                              </div>
                            ) : (
                              <input
                                defaultValue={row.contractor_name || ''}
                                title={row.contractor_name || ''}
                                onBlur={(e) => {
                                  if (e.target.value !== (row.contractor_name || '')) {
                                    patchRow(row.id, { contractor_name: e.target.value });
                                  }
                                }}
                              />
                            )}
                          </td>
                          <td className={styles.colNip}>
                            <input
                              className={styles.nipInput}
                              defaultValue={row.nip || ''}
                              maxLength={10}
                              onBlur={(e) => {
                                if (e.target.value !== (row.nip || '')) {
                                  patchRow(row.id, { nip: e.target.value });
                                }
                              }}
                            />
                          </td>
                          <td>
                            <input
                              type="number"
                              defaultValue={
                                row.quantity == null || row.quantity === ''
                                  ? ''
                                  : Number.isInteger(Number(row.quantity)) ||
                                      Math.abs(Number(row.quantity) - Math.round(Number(row.quantity))) <
                                        1e-9
                                    ? String(Math.round(Number(row.quantity)))
                                    : String(row.quantity)
                              }
                              onBlur={(e) => {
                                const v = e.target.value;
                                if (String(v) !== String(row.quantity ?? '')) {
                                  patchRow(row.id, { quantity: v === '' ? null : v });
                                }
                              }}
                            />
                          </td>
                          <td className={mismatch ? styles.cellWarn : ''}>
                            {formatMoney(row.excel_gross)}
                          </td>
                          <td className={mismatch ? styles.cellWarn : ''}>
                            {formatMoney(row.computed_gross)}
                          </td>
                          <td>
                            <input
                              type="number"
                              step="0.01"
                              defaultValue={row.amount_paid ?? 0}
                              onBlur={(e) => {
                                if (String(e.target.value) !== String(row.amount_paid ?? 0)) {
                                  patchRow(row.id, { amount_paid: e.target.value });
                                }
                              }}
                            />
                          </td>
                          <td className={balMismatch ? styles.cellWarn : ''}>
                            {formatMoney(rem)}
                          </td>
                          <td>
                            <select
                              defaultValue={row.payment_method || ''}
                              onChange={(e) =>
                                patchRow(row.id, { payment_method: e.target.value || null })
                              }
                            >
                              <option value="">—</option>
                              <option value="cash">gotówka</option>
                              <option value="transfer">przelew</option>
                            </select>
                          </td>
                          <td>
                            <input
                              type="date"
                              defaultValue={row.due_date || ''}
                              onChange={(e) =>
                                patchRow(row.id, { due_date: e.target.value || null })
                              }
                            />
                          </td>
                          <td
                            className={`${STATUS_CLASS[row.status] || ''} ${styles.colStatus}`}
                            title={
                              msgs.length
                                ? [`${STATUS_LABEL[row.status] || row.status}`, ...msgs].join('\n')
                                : STATUS_LABEL[row.status] || row.status
                            }
                          >
                            <div className={styles.statusLabel}>
                              {STATUS_LABEL[row.status] || row.status}
                            </div>
                            {msgs.length > 0 && (
                              <div className={styles.statusMsgs} title={msgs.join('\n')}>
                                {msgs.map((m) => (
                                  <div key={m} className={styles.statusMsgLine}>
                                    {m}
                                  </div>
                                ))}
                              </div>
                            )}
                          </td>
                          <td className={styles.colActions}>
                            {row.status === 'potential_duplicate' && (
                              <button
                                type="button"
                                className={styles.rowAction}
                                onClick={() => acknowledgeDuplicate(row)}
                              >
                                Wystaw mimo podobieństwa
                              </button>
                            )}
                            {row.status !== 'skipped' && (
                              <button
                                type="button"
                                className={styles.rowAction}
                                onClick={() => patchRow(row.id, { included: !row.included })}
                              >
                                {row.included ? 'Pomiń rekord' : 'Przywróć'}
                              </button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </>
          )}

          {step === 3 && batch && (
            <>
              <div className={styles.warn}>
                Faktury zostaną zapisane w IFG ze statusem READY_FOR_SUBMISSION.
                <strong> Nie będą wysłane do KSeF.</strong>
              </div>
              {!canCommit && (
                <div className={styles.error} role="alert">
                  {commitBlockReasons.length > 0
                    ? commitBlockReasons.join(' ')
                    : unresolvedCount > 0
                      ? `Pozostaje ${unresolvedCount} nierozwiązanych rekordów — zatwierdzenie zablokowane.`
                      : 'Zapis zablokowany — seria nie jest w pełni zwalidowana.'}
                </div>
              )}
              <div className={styles.seriesHeader}>
                <div>
                  <span className={styles.seriesLabel}>Towar</span>
                  <strong title={selectedItem?.name || batch.series_params?.warehouse_item_id}>
                    {(catalog.find((c) => String(c.id) === String(batch.series_params?.warehouse_item_id))
                      ?.name || '—').slice(0, 48)}
                  </strong>
                </div>
                <div>
                  <span className={styles.seriesLabel}>Cena / tryb</span>
                  <strong>
                    {formatMoney(batch.series_params?.unit_price)}{' '}
                    {formatPriceMode(batch.series_params?.price_mode)}
                  </strong>
                </div>
                <div>
                  <span className={styles.seriesLabel}>VAT</span>
                  <strong>{formatVatRate(batch.series_params?.vat_rate)}</strong>
                </div>
                <div>
                  <span className={styles.seriesLabel}>Jednostka</span>
                  <strong>{batch.series_params?.unit || 'szt'}</strong>
                </div>
              </div>
              <div className={styles.summaryBox}>
                <div className={styles.summaryItem}>
                  Faktury (plan)
                  <strong>{summary.invoice_count ?? summary.invoice_estimate ?? '—'}</strong>
                </div>
                <div className={styles.summaryItem}>
                  Pozycje
                  <strong>{totals.line_count ?? '—'}</strong>
                </div>
                <div className={styles.summaryItem}>
                  Ilość
                  <strong>
                    {formatQty(totals.quantity)} {batch.series_params?.unit || ''}
                  </strong>
                </div>
                <div className={styles.summaryItem}>
                  Netto
                  <strong>{formatMoney(totals.net)}</strong>
                </div>
                <div className={styles.summaryItem}>
                  VAT kwota
                  <strong>{formatMoney(totals.vat)}</strong>
                </div>
                <div className={styles.summaryItem}>
                  Brutto
                  <strong>{formatMoney(totals.gross)}</strong>
                </div>
                <div className={styles.summaryItem}>
                  Wpłaty
                  <strong>{formatMoney(totals.amount_paid)}</strong>
                </div>
                <div className={styles.summaryItem}>
                  Saldo
                  <strong>{formatMoney(totals.remaining)}</strong>
                </div>
                <div className={styles.summaryItem}>
                  Bez faktury (FV)
                  <strong>{counts.no_invoice_needed ?? 0}</strong>
                </div>
                <div className={styles.summaryItem}>
                  Pominięte
                  <strong>{counts.excluded ?? 0}</strong>
                </div>
                <div className={styles.summaryItem}>
                  Nierozwiązane
                  <strong className={unresolvedCount ? styles.cellWarn : ''}>
                    {unresolvedCount}
                  </strong>
                </div>
                <div className={styles.summaryItem}>
                  Plan (1 wiersz = 1 FV)
                  <strong>{summary.invoice_count ?? counts.ready ?? 0}</strong>
                </div>
              </div>
            </>
          )}
        </div>

        <footer className={styles.footer}>
          {step === 1 && (
            <>
              <button type="button" className={styles.cancelBtn} onClick={onClose}>
                Anuluj
              </button>
              <div className={styles.footerRight}>
                <button
                  type="button"
                  className={styles.primaryBtn}
                  disabled={busy || !canGoValidate}
                  onClick={goValidate}
                >
                  {busy ? 'Analiza…' : 'Dalej — walidacja'}
                </button>
              </div>
            </>
          )}
          {step === 2 && batch && (
            <>
              <button
                type="button"
                className={styles.cancelBtn}
                onClick={() => {
                  setStep(1);
                  setError('');
                }}
                disabled={busy}
              >
                Wstecz
              </button>
              <div className={styles.footerRight}>
                <button
                  type="button"
                  className={styles.secondaryBtn}
                  onClick={cancelCurrentSeries}
                  disabled={busy || batch.status === 'committed'}
                >
                  Anuluj serię i nowy import
                </button>
                <button
                  type="button"
                  className={styles.primaryBtn}
                  disabled={busy || unresolvedCount > 0 || !counts.ready || summary.requires_reimport}
                  onClick={goSummary}
                >
                  Dalej — podsumowanie
                </button>
              </div>
            </>
          )}
          {step === 3 && batch && (
            batch.status === 'committed' ? (
              <>
                <button
                  type="button"
                  className={styles.secondaryBtn}
                  onClick={() => openSeriesPdf(batch.public_id).catch((e) => setError(errMessage(e)))}
                >
                  Zestawienie PDF
                </button>
                <div className={styles.footerRight}>
                  <button type="button" className={styles.primaryBtn} onClick={onClose}>
                    Zamknij
                  </button>
                </div>
              </>
            ) : (
              <>
                <button
                  type="button"
                  className={styles.cancelBtn}
                  onClick={() => {
                    setStep(2);
                    setError('');
                  }}
                  disabled={busy}
                >
                  Wstecz
                </button>
                <div className={styles.footerRight}>
                  {!canCommit && (
                    <span className={styles.commitHint}>
                      {(commitBlockReasons[0] || 'Uzupełnij walidację przed zapisem').slice(0, 120)}
                    </span>
                  )}
                  <button
                    type="button"
                    className={styles.primaryBtn}
                    disabled={busy || !canCommit}
                    title={
                      !canCommit
                        ? commitBlockReasons.join(' ') || 'Seria niegotowa'
                        : 'Utwórz faktury w IFG'
                    }
                    onClick={commit}
                  >
                    {busy ? 'Tworzenie…' : 'Utwórz faktury'}
                  </button>
                </div>
              </>
            )
          )}
        </footer>
      </div>

    </div>
  );
}
