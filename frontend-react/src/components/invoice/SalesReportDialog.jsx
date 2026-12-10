import { useCallback, useEffect, useMemo, useState } from 'react';
import { invoicesApi } from '../../api/invoices';
import styles from './SalesReportDialog.module.css';

const KSEF_OPTIONS = [
  { value: '', label: 'Wszystkie' },
  { value: 'ready_for_submission', label: 'Gotowe' },
  { value: 'sending', label: 'W toku' },
  { value: 'accepted', label: 'Zaakceptowane' },
  { value: 'rejected', label: 'Odrzucone' },
];

const PAYMENT_OPTIONS = [
  { value: '', label: 'Wszystkie' },
  { value: 'cash', label: 'Gotówka' },
  { value: 'transfer', label: 'Przelew' },
  { value: 'other', label: 'Pozostałe' },
];

const SORT_OPTIONS = [
  { value: 'number', label: 'Numer faktury' },
  { value: 'buyer', label: 'Kontrahent' },
  { value: 'product', label: 'Towar' },
];

function monthBounds(monthKey) {
  const raw = String(monthKey || '');
  if (!/^\d{4}-\d{2}$/.test(raw)) {
    const now = new Date();
    const y = now.getFullYear();
    const m = now.getMonth() + 1;
    const last = new Date(y, m, 0).getDate();
    return {
      from: `${y}-${String(m).padStart(2, '0')}-01`,
      to: `${y}-${String(m).padStart(2, '0')}-${String(last).padStart(2, '0')}`,
    };
  }
  const [yRaw, mRaw] = raw.split('-');
  const y = Number(yRaw);
  const m = Number(mRaw);
  const last = new Date(y, m, 0).getDate();
  return {
    from: `${raw}-01`,
    to: `${raw}-${String(last).padStart(2, '0')}`,
  };
}

function openPdfBlob(arrayBuffer, filename) {
  const header = new TextDecoder('ascii').decode(new Uint8Array(arrayBuffer).slice(0, 5));
  if (header !== '%PDF-') {
    let detail = 'Serwer nie zwrócił pliku PDF.';
    try {
      const json = JSON.parse(new TextDecoder('utf-8').decode(arrayBuffer));
      if (json?.detail) detail = typeof json.detail === 'string' ? json.detail : JSON.stringify(json.detail);
    } catch {
      /* ignore */
    }
    throw new Error(detail);
  }
  const blob = new Blob([arrayBuffer], { type: 'application/pdf' });
  const url = URL.createObjectURL(blob);
  const w = window.open('', '_blank');
  if (w) {
    w.document.write(
      `<title>${filename}</title><p>Ładowanie PDF…</p>`
    );
    w.location = url;
  } else {
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    a.click();
  }
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

/**
 * Dialog konfiguracji zestawienia PDF sprzedaży.
 * series_id reserved in payload shape for future serial issuance (not shown).
 */
export default function SalesReportDialog({
  open,
  onClose,
  defaultMonthKey,
  defaultDateFrom,
  defaultDateTo,
}) {
  const bounds = useMemo(
    () => monthBounds(defaultMonthKey),
    [defaultMonthKey]
  );
  const [dateFrom, setDateFrom] = useState(defaultDateFrom || bounds.from);
  const [dateTo, setDateTo] = useState(defaultDateTo || bounds.to);
  const [numberFrom, setNumberFrom] = useState('');
  const [numberTo, setNumberTo] = useState('');
  const [productKey, setProductKey] = useState('');
  const [paymentMethod, setPaymentMethod] = useState('');
  const [ksefStatus, setKsefStatus] = useState('');
  const [sortBy, setSortBy] = useState('number');
  const [seriesId, setSeriesId] = useState('');
  const [products, setProducts] = useState([]);
  const [loadingProducts, setLoadingProducts] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open) return;
    const b = monthBounds(defaultMonthKey);
    setDateFrom(defaultDateFrom || b.from);
    setDateTo(defaultDateTo || b.to);
    setNumberFrom('');
    setNumberTo('');
    setProductKey('');
    setPaymentMethod('');
    setKsefStatus('');
    setSortBy('number');
    setSeriesId('');
    setError('');
  }, [open, defaultMonthKey, defaultDateFrom, defaultDateTo]);

  useEffect(() => {
    if (!open || !dateFrom || !dateTo) return undefined;
    if (dateFrom > dateTo) {
      setProducts([]);
      setLoadingProducts(false);
      return undefined;
    }
    let cancelled = false;
    setLoadingProducts(true);
    invoicesApi
      .salesReportProductOptions({
        issue_date_from: dateFrom,
        issue_date_to: dateTo,
      })
      .then((data) => {
        if (cancelled) return;
        setProducts(Array.isArray(data?.items) ? data.items : []);
      })
      .catch(() => {
        if (!cancelled) setProducts([]);
      })
      .finally(() => {
        if (!cancelled) setLoadingProducts(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, dateFrom, dateTo]);

  const handleGenerate = useCallback(async () => {
    if (generating) return;
    setError('');
    if (!dateFrom || !dateTo) {
      setError('Podaj zakres dat wystawienia.');
      return;
    }
    if (dateFrom > dateTo) {
      setError('Data „od” nie może być późniejsza niż data „do”.');
      return;
    }
    setGenerating(true);
    try {
      const params = {
        issue_date_from: dateFrom,
        issue_date_to: dateTo,
        sort_by: sortBy,
      };
      if (numberFrom.trim()) params.number_from = numberFrom.trim();
      if (numberTo.trim()) params.number_to = numberTo.trim();
      if (productKey) params.product_key = productKey;
      if (paymentMethod) params.payment_method = paymentMethod;
      if (ksefStatus) params.ksef_status = ksefStatus;
      if (seriesId.trim()) params.series_id = seriesId.trim();

      const buf = await invoicesApi.getSalesReportPdf(params);
      const filename = `IFG_Zestawienie_sprzedazy_${dateFrom}_${dateTo}.pdf`;
      openPdfBlob(buf, filename);
      onClose?.();
    } catch (err) {
      const msg =
        err?.response?.data?.detail
        || err?.message
        || 'Nie udało się wygenerować zestawienia PDF.';
      setError(typeof msg === 'string' ? msg : JSON.stringify(msg));
    } finally {
      setGenerating(false);
    }
  }, [
    generating,
    dateFrom,
    dateTo,
    numberFrom,
    numberTo,
    productKey,
    paymentMethod,
    ksefStatus,
    sortBy,
    seriesId,
    onClose,
  ]);

  if (!open) return null;

  return (
    <div className={styles.backdrop} role="presentation" onClick={onClose}>
      <div
        className={styles.dialog}
        role="dialog"
        aria-modal="true"
        aria-label="Zestawienie PDF faktur sprzedaży"
        onClick={(e) => e.stopPropagation()}
      >
        <header className={styles.header}>
          <h2 className={styles.title}>Zestawienie PDF</h2>
          <button type="button" className={styles.closeBtn} onClick={onClose} aria-label="Zamknij">
            ✕
          </button>
        </header>

        <p className={styles.hint}>
          Generowane jest szczegółowe zestawienie wszystkich faktur spełniających filtry
          (niezależnie od paginacji listy). Filtr towaru obejmuje całe faktury zawierające
          wskazany towar — w zestawieniu widać też pozostałe pozycje tych faktur.
        </p>

        <div className={styles.grid}>
          <label className={styles.field}>
            <span>Data wystawienia od</span>
            <input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} />
          </label>
          <label className={styles.field}>
            <span>Data wystawienia do</span>
            <input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} />
          </label>
          <label className={styles.field}>
            <span>Numer faktury od</span>
            <input
              type="text"
              placeholder="np. FV/1/12/2026"
              value={numberFrom}
              onChange={(e) => setNumberFrom(e.target.value)}
            />
          </label>
          <label className={styles.field}>
            <span>Numer faktury do</span>
            <input
              type="text"
              placeholder="np. FV/32/12/2026"
              value={numberTo}
              onChange={(e) => setNumberTo(e.target.value)}
            />
          </label>
          <label className={styles.fieldWide}>
            <span>Towar</span>
            <select
              value={productKey}
              onChange={(e) => setProductKey(e.target.value)}
              disabled={loadingProducts}
            >
              <option value="">Wszystkie</option>
              {products.map((p) => (
                <option key={p.key} value={p.key}>{p.label}</option>
              ))}
            </select>
          </label>
          <label className={styles.field}>
            <span>Forma płatności</span>
            <select value={paymentMethod} onChange={(e) => setPaymentMethod(e.target.value)}>
              {PAYMENT_OPTIONS.map((o) => (
                <option key={o.value || 'all'} value={o.value}>{o.label}</option>
              ))}
            </select>
          </label>
          <label className={styles.field}>
            <span>Status KSeF</span>
            <select value={ksefStatus} onChange={(e) => setKsefStatus(e.target.value)}>
              {KSEF_OPTIONS.map((o) => (
                <option key={o.value || 'all'} value={o.value}>{o.label}</option>
              ))}
            </select>
          </label>
          <label className={styles.field}>
            <span>Sortowanie</span>
            <select value={sortBy} onChange={(e) => setSortBy(e.target.value)}>
              {SORT_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>{o.label}</option>
              ))}
            </select>
          </label>
          <label className={styles.field}>
            <span>Identyfikator serii</span>
            <input
              type="text"
              placeholder="np. IB-20261210-A1B2C3D4"
              value={seriesId}
              onChange={(e) => setSeriesId(e.target.value)}
            />
          </label>
        </div>

        {error && <div className={styles.error} role="alert">{error}</div>}

        <footer className={styles.footer}>
          <button type="button" className={styles.cancelBtn} onClick={onClose} disabled={generating}>
            Anuluj
          </button>
          <button
            type="button"
            className={styles.generateBtn}
            onClick={handleGenerate}
            disabled={generating}
          >
            {generating ? 'Generowanie…' : 'Generuj PDF'}
          </button>
        </footer>
      </div>
    </div>
  );
}
