import { useCallback, useEffect, useMemo, useState } from 'react';
import { invoiceBatchesApi } from '../../api/invoiceBatches';
import { warehouseItemsApi } from '../../api/warehouseItems';
import { invoicesApi } from '../../api/invoices';
import styles from './BatchInvoiceWizard.module.css';

const STATUS_LABEL = {
  ready: 'Gotowy',
  needs_input: 'Do uzupełnienia',
  amount_mismatch: 'Rozbieżność kwot',
  potential_duplicate: 'Potencjalny duplikat',
  skipped: 'Pominięty',
  error: 'Błąd',
};

const STATUS_CLASS = {
  ready: styles.statusReady,
  needs_input: styles.statusNeeds,
  amount_mismatch: styles.statusMismatch,
  potential_duplicate: styles.statusDup,
  skipped: styles.statusSkip,
  error: styles.statusError,
};

function todayISO() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

function errMessage(err) {
  const detail = err?.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map((x) => x.msg || JSON.stringify(x)).join('; ');
  return err?.message || 'Nieznany błąd';
}

/**
 * Trzyetapowy wizard: konfiguracja → walidacja → zatwierdzenie.
 */
export default function BatchInvoiceWizard({ open, onClose, onCommitted }) {
  const [step, setStep] = useState(1);
  const [catalog, setCatalog] = useState([]);
  const [history, setHistory] = useState([]);
  const [itemId, setItemId] = useState('');
  const [unit, setUnit] = useState('szt');
  const [unitPrice, setUnitPrice] = useState('');
  const [priceMode, setPriceMode] = useState('gross');
  const [vatRate, setVatRate] = useState('5');
  const [issueDate, setIssueDate] = useState(todayISO());
  const [saleDate, setSaleDate] = useState(todayISO());
  const [file, setFile] = useState(null);
  const [sheets, setSheets] = useState([]);
  const [sheetName, setSheetName] = useState('');
  const [batch, setBatch] = useState(null);
  const [selected, setSelected] = useState(() => new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [info, setInfo] = useState('');

  const selectedItem = useMemo(
    () => catalog.find((c) => String(c.id) === String(itemId)),
    [catalog, itemId]
  );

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
    setSelected(new Set());
    loadMeta().catch((e) => setError(errMessage(e)));
  }, [open, loadMeta]);

  useEffect(() => {
    if (!selectedItem) return;
    setUnit(selectedItem.unit || 'szt');
    const mode = selectedItem.suggested_sale_price_mode || 'net';
    setPriceMode(mode === 'gross' ? 'gross' : 'net');
    const price =
      mode === 'gross'
        ? selectedItem.suggested_sale_price
        : selectedItem.default_price_net ?? selectedItem.suggested_sale_price;
    if (price != null) setUnitPrice(String(price));
    if (selectedItem.vat_rate != null) setVatRate(String(selectedItem.vat_rate));
  }, [selectedItem]);

  if (!open) return null;

  async function onPickFile(f) {
    setFile(f);
    setSheets([]);
    setSheetName('');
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
    setBusy(true);
    try {
      if (!file) throw new Error('Wybierz plik XLS/XLSX.');
      if (!itemId) throw new Error('Wybierz towar z kartoteki.');
      if (!unitPrice || Number(unitPrice) <= 0) throw new Error('Podaj cenę jednostkową.');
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
    } catch (e) {
      setError(errMessage(e));
    } finally {
      setBusy(false);
    }
  }

  async function refreshBatch() {
    if (!batch?.id) return;
    const fresh = await invoiceBatchesApi.get(batch.id);
    setBatch(fresh);
  }

  async function patchRow(rowId, body) {
    setBusy(true);
    setError('');
    try {
      await invoiceBatchesApi.patchRow(batch.id, rowId, body);
      await refreshBatch();
    } catch (e) {
      setError(errMessage(e));
    } finally {
      setBusy(false);
    }
  }

  async function mergeSelected() {
    const ids = [...selected];
    if (ids.length < 2) {
      setError('Zaznacz co najmniej 2 wiersze tego samego nabywcy.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      await invoiceBatchesApi.merge(batch.id, ids);
      setSelected(new Set());
      await refreshBatch();
    } catch (e) {
      setError(errMessage(e));
    } finally {
      setBusy(false);
    }
  }

  async function commit() {
    setBusy(true);
    setError('');
    setInfo('');
    try {
      const committed = await invoiceBatchesApi.commit(batch.id);
      setBatch(committed);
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

  const summary = batch?.validation_summary || {};
  const counts = summary.counts || {};
  const totals = summary.totals || {};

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
          {error && <div className={styles.error} role="alert">{error}</div>}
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
                  <input value={unit} onChange={(e) => setUnit(e.target.value)} />
                </label>
                <label className={styles.field}>
                  <span>Cena jednostkowa (wspólna)</span>
                  <input
                    type="number"
                    step="0.01"
                    value={unitPrice}
                    onChange={(e) => setUnitPrice(e.target.value)}
                  />
                </label>
                <label className={styles.field}>
                  <span>Tryb NETTO/BRUTTO</span>
                  <select value={priceMode} onChange={(e) => setPriceMode(e.target.value)}>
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
                        {h.status} · {h.filename} · faktur: {h.invoice_count || 0}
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
                            setBatch(b);
                            setStep(2);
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
              <div className={styles.summaryBox}>
                <div className={styles.summaryItem}>
                  Wszystkie
                  <strong>{counts.total ?? batch.rows?.length ?? 0}</strong>
                </div>
                <div className={styles.summaryItem}>
                  Gotowe
                  <strong>{counts.ready ?? 0}</strong>
                </div>
                <div className={styles.summaryItem}>
                  Do poprawy
                  <strong>
                    {(counts.needs_input || 0) +
                      (counts.amount_mismatch || 0) +
                      (counts.potential_duplicate || 0) +
                      (counts.error || 0)}
                  </strong>
                </div>
                <div className={styles.summaryItem}>
                  Pominięte
                  <strong>{counts.skipped ?? 0}</strong>
                </div>
              </div>

              <div className={styles.tableWrap}>
                <table className={styles.table}>
                  <thead>
                    <tr>
                      <th />
                      <th>#</th>
                      <th>Miejscowość</th>
                      <th>Kontrahent</th>
                      <th>NIP</th>
                      <th>Ilość</th>
                      <th>Brutto Excel</th>
                      <th>Brutto IFG</th>
                      <th>Płatność</th>
                      <th>Wpłata</th>
                      <th>Termin</th>
                      <th>Status</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {(batch.rows || []).map((row) => (
                      <tr key={row.id}>
                        <td>
                          {row.status !== 'skipped' && (
                            <input
                              type="checkbox"
                              checked={selected.has(row.id)}
                              onChange={(e) => {
                                const next = new Set(selected);
                                if (e.target.checked) next.add(row.id);
                                else next.delete(row.id);
                                setSelected(next);
                              }}
                            />
                          )}
                        </td>
                        <td>{row.source_row_number}</td>
                        <td>
                          <input
                            defaultValue={row.locality || ''}
                            onBlur={(e) => {
                              if (e.target.value !== (row.locality || '')) {
                                patchRow(row.id, { locality: e.target.value });
                              }
                            }}
                          />
                        </td>
                        <td>
                          <input
                            defaultValue={row.contractor_name || ''}
                            onBlur={(e) => {
                              if (e.target.value !== (row.contractor_name || '')) {
                                patchRow(row.id, { contractor_name: e.target.value });
                              }
                            }}
                          />
                        </td>
                        <td>
                          <input
                            defaultValue={row.nip || ''}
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
                            defaultValue={row.quantity ?? ''}
                            onBlur={(e) => {
                              const v = e.target.value;
                              if (String(v) !== String(row.quantity ?? '')) {
                                patchRow(row.id, { quantity: v === '' ? null : v });
                              }
                            }}
                          />
                        </td>
                        <td>{row.excel_gross ?? '—'}</td>
                        <td>{row.computed_gross ?? '—'}</td>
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
                        <td>
                          <input
                            type="date"
                            defaultValue={row.due_date || ''}
                            onChange={(e) =>
                              patchRow(row.id, { due_date: e.target.value || null })
                            }
                          />
                        </td>
                        <td className={STATUS_CLASS[row.status] || ''}>
                          {STATUS_LABEL[row.status] || row.status}
                          {row.validation_messages?.length > 0 && (
                            <div className={styles.subtitle}>{row.validation_messages[0]}</div>
                          )}
                        </td>
                        <td>
                          {row.status === 'potential_duplicate' && (
                            <button
                              type="button"
                              className={styles.rowAction}
                              onClick={() =>
                                invoiceBatchesApi
                                  .acknowledgeDuplicate(batch.id, row.id)
                                  .then(refreshBatch)
                                  .catch((e) => setError(errMessage(e)))
                              }
                            >
                              Akceptuj
                            </button>
                          )}
                          {row.status !== 'skipped' && (
                            <button
                              type="button"
                              className={styles.rowAction}
                              onClick={() => patchRow(row.id, { included: !row.included })}
                            >
                              {row.included ? 'Wyłącz' : 'Włącz'}
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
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
              <div className={styles.summaryBox}>
                <div className={styles.summaryItem}>
                  Faktury (szacunek)
                  <strong>{summary.invoice_estimate ?? '—'}</strong>
                </div>
                <div className={styles.summaryItem}>
                  Ilość
                  <strong>{totals.quantity ?? '—'}</strong>
                </div>
                <div className={styles.summaryItem}>
                  Netto
                  <strong>{totals.net ?? '—'}</strong>
                </div>
                <div className={styles.summaryItem}>
                  VAT
                  <strong>{totals.vat ?? '—'}</strong>
                </div>
                <div className={styles.summaryItem}>
                  Brutto
                  <strong>{totals.gross ?? '—'}</strong>
                </div>
                <div className={styles.summaryItem}>
                  Wpłaty
                  <strong>{totals.amount_paid ?? '—'}</strong>
                </div>
                <div className={styles.summaryItem}>
                  Pozostało
                  <strong>{totals.remaining ?? '—'}</strong>
                </div>
                <div className={styles.summaryItem}>
                  Pominięte
                  <strong>{counts.skipped ?? 0}</strong>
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
                  disabled={busy}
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
                onClick={() => setStep(1)}
                disabled={busy}
              >
                Wstecz
              </button>
              <div className={styles.footerRight}>
                <button
                  type="button"
                  className={styles.secondaryBtn}
                  onClick={mergeSelected}
                  disabled={busy}
                >
                  Połącz zaznaczone
                </button>
                <button
                  type="button"
                  className={styles.primaryBtn}
                  disabled={busy}
                  onClick={() => setStep(3)}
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
                  onClick={() => setStep(2)}
                  disabled={busy}
                >
                  Wstecz
                </button>
                <div className={styles.footerRight}>
                  <button
                    type="button"
                    className={styles.primaryBtn}
                    disabled={busy}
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
