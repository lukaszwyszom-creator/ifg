import { useState, useEffect, useMemo, useRef, useCallback } from 'react';
import { contractorsApi } from '../../api/contractors';
import { warehouseItemsApi } from '../../api/warehouseItems';
import { catalogItemToLineFields } from './catalogItemLineFromWarehouse';
import { canBuildAdresL1, formatAdresL1, shouldShowBuyerAddressEditor } from './partyAddress';
import { isValidNipChecksum, nipFormalError, normalizeNip } from '../../utils/nip';
import styles from './InvoiceForm.module.css';

const MF_NIP_SEARCH_URL = 'https://sprawdznip.podatki.gov.pl/';

const BUYER_ADDRESS_FIELDS = ['street', 'building_no', 'apartment_no', 'postal_code', 'city'];
const FOCUS_BUYER_ADDRESS_KEY = 'ifgFocusBuyerAddress';

function emptyBuyerAddress() {
  return {
    street: '',
    building_no: '',
    apartment_no: '',
    postal_code: '',
    city: '',
  };
}

function addressFromSource(source) {
  const src = source || {};
  return {
    street: String(src.street || ''),
    building_no: String(src.building_no || ''),
    apartment_no: String(src.apartment_no || ''),
    postal_code: String(src.postal_code || ''),
    city: String(src.city || ''),
  };
}

function addressDiffers(a, b) {
  return BUYER_ADDRESS_FIELDS.some(
    (key) => String(a?.[key] || '').trim() !== String(b?.[key] || '').trim(),
  );
}

const TODAY = new Date().toISOString().split('T')[0];

const DUE_DATE_PRESET_DAYS = [3, 7, 14, 21, 30, 59];
const MAX_DUE_DAYS = 59;
const DEFAULT_DUE_PRESET = 14;

const PAYMENT_METHODS = [
  { value: 'transfer', label: 'Przelew' },
  { value: 'cash', label: 'Gotówka' },
];

function isIsoDate(value) {
  return /^\d{4}-\d{2}-\d{2}$/.test(String(value ?? '').trim());
}

function addDays(isoDate, days) {
  if (!isIsoDate(isoDate) || !Number.isFinite(Number(days))) return '';
  const d = new Date(`${String(isoDate).trim()}T12:00:00`);
  if (Number.isNaN(d.getTime())) return '';
  d.setDate(d.getDate() + Number(days));
  if (Number.isNaN(d.getTime())) return '';
  return d.toISOString().split('T')[0];
}

function daysBetween(startIso, endIso) {
  if (!isIsoDate(startIso) || !isIsoDate(endIso)) return NaN;
  const start = new Date(`${String(startIso).trim()}T12:00:00`);
  const end = new Date(`${String(endIso).trim()}T12:00:00`);
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) return NaN;
  return Math.round((end - start) / 86400000);
}

function maxDueDate(issueDate) {
  return addDays(issueDate, MAX_DUE_DAYS);
}

function inferDueDateState(issueDate, dueDate) {
  const safeIssue = isIsoDate(issueDate) ? String(issueDate).trim() : TODAY;
  if (!isIsoDate(dueDate)) {
    return {
      mode: 'preset',
      preset: DEFAULT_DUE_PRESET,
      custom: addDays(safeIssue, DEFAULT_DUE_PRESET) || addDays(TODAY, DEFAULT_DUE_PRESET),
    };
  }
  const safeDue = String(dueDate).trim();
  const diffDays = daysBetween(safeIssue, safeDue);
  if (Number.isFinite(diffDays) && DUE_DATE_PRESET_DAYS.includes(diffDays)) {
    return { mode: 'preset', preset: diffDays, custom: safeDue };
  }
  return { mode: 'custom', preset: DEFAULT_DUE_PRESET, custom: safeDue };
}

function validateDueDate(issueDate, dueDate) {
  if (!dueDate) return 'Termin płatności jest wymagany';
  if (!isIsoDate(issueDate)) return 'Data wystawienia jest wymagana';
  if (!isIsoDate(dueDate)) return 'Termin płatności jest wymagany';
  if (dueDate < issueDate) {
    return 'Termin płatności nie może być wcześniejszy niż data wystawienia';
  }
  const maxDue = maxDueDate(issueDate);
  if (maxDue && dueDate > maxDue) {
    return `Termin płatności nie może być późniejszy niż ${MAX_DUE_DAYS} dni od daty wystawienia`;
  }
  return '';
}

function sanitizeAmountInput(value) {
  const normalized = String(value ?? '').replace(',', '.').replace(/[^\d.]/g, '');
  const parts = normalized.split('.');
  if (parts.length <= 1) return normalized;
  return `${parts[0]}.${parts.slice(1).join('').slice(0, 2)}`;
}

function parseAmountInput(value) {
  const trimmed = String(value ?? '').trim();
  if (!trimmed) return null;
  const num = Number(trimmed.replace(',', '.'));
  return Number.isFinite(num) ? num : NaN;
}

function inferPaidAmountFromInvoice(invoice) {
  if (!invoice) return null;
  if (invoice.form_paid_amount != null && invoice.form_paid_amount !== '') {
    const formPaid = Number(invoice.form_paid_amount);
    if (Number.isFinite(formPaid)) return Math.max(0, formPaid);
  }
  return null;
}

function formatPaidAmountInput(value) {
  if (value == null || value <= 0) return '';
  return value.toFixed(2);
}

const EMPTY_ITEM = {
  name: '',
  isbn: '',
  quantity: '1',
  unit: 'szt.',
  price_mode: 'net',
  unit_price_net: '',
  unit_price_gross: '',
  vat_rate: '23',
};
const INVOICE_CURRENCY = 'PLN';

// ISBN format: 123-45-678912-3-4
function formatIsbn(raw) {
  const digits = raw.replace(/\D/g, '').slice(0, 13);
  if (!digits) return '';
  let r = digits.slice(0, 3);
  if (digits.length > 3) r += '-' + digits.slice(3, 5);
  if (digits.length > 5) r += '-' + digits.slice(5, 11);
  if (digits.length > 11) r += '-' + digits.slice(11, 12);
  if (digits.length > 12) r += '-' + digits.slice(12, 13);
  return r;
}

const VAT_RATES = ['0', '5', '8', '23', 'zw'];

/** Mapuje wartość z API (np. "23.00") na wartość opcji w <select>. */
function normalizeVatRateForSelect(value) {
  if (value === 'zw' || value === 'np') return value;
  const text = String(value ?? '').trim();
  if (!text) return '23';
  const n = Number.parseFloat(text.replace(',', '.'));
  if (!Number.isFinite(n)) return '23';
  if (n <= 0.5) return '0';
  if (n >= 22.5 && n <= 23.5) return '23';
  if (n >= 7.5 && n <= 8.5) return '8';
  if (n >= 4.5 && n <= 5.5) return '5';
  const rounded = String(Math.round(n));
  return VAT_RATES.includes(rounded) ? rounded : '23';
}

function parseVatRatePercent(value) {
  if (value === 'zw' || value === 'np') return 0;
  const n = Number.parseFloat(String(value ?? '').replace(',', '.'));
  return Number.isFinite(n) ? n : 0;
}

const ITEM_TYPE_LABELS = { goods: 'Towar', service: 'Usługa' };

function filterCatalogItems(catalogItems, query) {
  const q = String(query ?? '').trim().toLowerCase();
  const sorted = [...(catalogItems ?? [])].sort((a, b) =>
    String(a?.name ?? '').localeCompare(String(b?.name ?? ''), 'pl'),
  );
  if (!q) return sorted.slice(0, 12);
  return sorted
    .filter((item) => {
      const name = String(item?.name ?? '').toLowerCase();
      const isbn = String(item?.isbn ?? '').toLowerCase();
      return name.includes(q) || isbn.includes(q);
    })
    .slice(0, 12);
}

function useWarehouseCatalog() {
  const [catalogItems, setCatalogItems] = useState([]);
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [catalogError, setCatalogError] = useState('');

  useEffect(() => {
    let cancelled = false;
    setCatalogLoading(true);
    setCatalogError('');

    warehouseItemsApi
      .list()
      .then((data) => {
        if (!cancelled) setCatalogItems(data.items ?? []);
      })
      .catch(() => {
        if (!cancelled) {
          setCatalogItems([]);
          setCatalogError('Nie udało się pobrać katalogu magazynu — wpisz nazwę ręcznie');
        }
      })
      .finally(() => {
        if (!cancelled) setCatalogLoading(false);
      });

    return () => { cancelled = true; };
  }, []);

  return { catalogItems, catalogLoading, catalogError };
}

function ItemNameCombobox({
  value,
  onNameChange,
  onSelectCatalog,
  catalogItems,
  catalogLoading,
}) {
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const wrapRef = useRef(null);
  const suggestions = useMemo(
    () => filterCatalogItems(catalogItems, value),
    [catalogItems, value],
  );

  const pickSuggestion = useCallback((item) => {
    onSelectCatalog(item);
    setOpen(false);
    setActiveIndex(-1);
  }, [onSelectCatalog]);

  const handleKeyDown = (e) => {
    if (!open && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
      setOpen(true);
      return;
    }
    if (!open || suggestions.length === 0) return;

    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setActiveIndex((i) => (i + 1) % suggestions.length);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActiveIndex((i) => (i <= 0 ? suggestions.length - 1 : i - 1));
    } else if (e.key === 'Enter' && activeIndex >= 0) {
      e.preventDefault();
      pickSuggestion(suggestions[activeIndex]);
    } else if (e.key === 'Escape') {
      setOpen(false);
      setActiveIndex(-1);
    }
  };

  useEffect(() => {
    setActiveIndex(-1);
  }, [value, suggestions.length]);

  return (
    <div className={styles.nameCombobox} ref={wrapRef}>
      <input
        className="input"
        placeholder={catalogLoading ? 'Ładowanie katalogu…' : 'Wybierz z magazynu lub wpisz nazwę'}
        value={value}
        onChange={(e) => {
          onNameChange(e.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => {
          window.setTimeout(() => setOpen(false), 150);
        }}
        onKeyDown={handleKeyDown}
        autoComplete="off"
        required
      />
      {open && suggestions.length > 0 && (
        <ul className={styles.nameSuggestions} role="listbox">
          {suggestions.map((item, idx) => (
            <li key={item.id} role="option" aria-selected={idx === activeIndex}>
              <button
                type="button"
                className={`${styles.nameSuggestionBtn} ${idx === activeIndex ? styles.nameSuggestionBtnActive : ''}`}
                onMouseDown={(e) => {
                  e.preventDefault();
                  pickSuggestion(item);
                }}
              >
                <span className={styles.nameSuggestionTitle}>{item.name}</span>
                <span className={styles.nameSuggestionMeta}>
                  <span className={styles.nameSuggestionType}>
                    {ITEM_TYPE_LABELS[item.item_type] ?? item.item_type}
                  </span>
                  {item.isbn ? <span>{item.isbn}</span> : null}
                  {item.unit ? <span>{item.unit}</span> : null}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function useDebounce(value, delay) {
  const [dv, setDv] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setDv(value), delay);
    return () => clearTimeout(t);
  }, [value, delay]);
  return dv;
}

function sanitizeQuantityInput(value) {
  const digits = String(value ?? '').replace(/\D/g, '');
  if (!digits) return '';
  return String(Math.min(999999, Number.parseInt(digits, 10)));
}

function parseQuantity(value) {
  const n = Number.parseInt(String(value ?? '').trim(), 10);
  return Number.isFinite(n) && n > 0 ? n : NaN;
}

function normalizeInitialItems(initialItems) {
  if (!initialItems?.length) {
    return [{ ...EMPTY_ITEM }];
  }
  return initialItems.map((i) => {
    const qty = Math.max(1, Math.round(Number(i?.quantity)) || 1);
    const storedGross = Number(i?.gross_total);
    const storedNet = Number(i?.net_total);
    let priceMode = null;
    if (i?.price_mode === 'gross' || i?.price_mode === 'net') {
      priceMode = i.price_mode;
    }

    let unitPriceGross =
      i?.unit_price_gross != null && i.unit_price_gross !== ''
        ? String(i.unit_price_gross)
        : '';
    let unitPriceNet =
      i?.unit_price_net != null && i.unit_price_net !== ''
        ? String(i.unit_price_net)
        : '';

    // Legacy (mode unknown): reconstruct edit basis from stored line totals only —
    // not from warehouse assumptions. Prefer gross unit when qty × unitGross == gross_total.
    if (!priceMode && Number.isFinite(storedGross) && qty > 0) {
      const derivedGross = roundMoney(storedGross / qty);
      if (roundMoney(derivedGross * qty) === roundMoney(storedGross)) {
        priceMode = 'gross';
        unitPriceGross = derivedGross.toFixed(2);
      }
    }
    if (!priceMode) {
      priceMode = 'net';
    }

    return {
      name: String(i?.name ?? ''),
      isbn: i?.isbn != null ? String(i.isbn) : '',
      quantity: String(qty),
      unit: String(i?.unit || 'szt.'),
      price_mode: priceMode,
      unit_price_net: unitPriceNet,
      unit_price_gross: unitPriceGross,
      vat_rate: normalizeVatRateForSelect(i?.vat_rate),
      // Keep stored totals for display until user edits (legacy reopen safety).
      _stored_net: Number.isFinite(storedNet) ? storedNet.toFixed(2) : null,
      _stored_vat: i?.vat_total != null ? String(i.vat_total) : null,
      _stored_gross: Number.isFinite(storedGross) ? storedGross.toFixed(2) : null,
    };
  });
}

function roundMoney(value) {
  return Math.round((Number(value) + Number.EPSILON) * 100) / 100;
}

function calcNet(it) {
  const amounts = calcLineAmounts(it);
  return amounts.net;
}

function calcLineAmounts(it) {
  const q = parseQuantity(it.quantity);
  const qty = Number.isFinite(q) ? q : 0;
  const rate = parseVatRatePercent(it.vat_rate);
  if (it.price_mode === 'gross') {
    const unitGross = parseFloat(it.unit_price_gross) || 0;
    const gross = roundMoney(qty * unitGross);
    const net = rate > 0 ? roundMoney(gross / (1 + rate / 100)) : gross;
    const vat = roundMoney(gross - net);
    return {
      net: net.toFixed(2),
      vat: vat.toFixed(2),
      gross: gross.toFixed(2),
    };
  }
  const unitNet = parseFloat(it.unit_price_net) || 0;
  const net = roundMoney(qty * unitNet);
  const vat = roundMoney((net * rate) / 100);
  return {
    net: net.toFixed(2),
    vat: vat.toFixed(2),
    gross: roundMoney(net + vat).toFixed(2),
  };
}

function calcUnitPriceGross(it) {
  const rate = parseVatRatePercent(it.vat_rate);
  if (it.price_mode === 'gross') {
    const unitGross = parseFloat(it.unit_price_gross) || 0;
    return unitGross.toFixed(2);
  }
  const unitNet = parseFloat(it.unit_price_net) || 0;
  if (rate <= 0) return unitNet.toFixed(2);
  return roundMoney(unitNet * (1 + rate / 100)).toFixed(2);
}

function calcUnitPriceNet(it) {
  const rate = parseVatRatePercent(it.vat_rate);
  if (it.price_mode === 'net') {
    const unitNet = parseFloat(it.unit_price_net) || 0;
    return unitNet.toFixed(2);
  }
  const unitGross = parseFloat(it.unit_price_gross) || 0;
  if (rate <= 0) return unitGross.toFixed(2);
  return roundMoney(unitGross / (1 + rate / 100)).toFixed(2);
}

function formatVatRateLabel(value) {
  if (value === 'zw' || value === 'np') return 'zw.';
  const n = Number.parseFloat(String(value ?? '').replace(',', '.'));
  if (!Number.isFinite(n)) return `${value}%`;
  if (n === Math.round(n)) return `${Math.round(n)}%`;
  return `${n}%`;
}

function useBuyerLookup(initialBuyerNip) {
  const [buyerNip, setBuyerNip] = useState(normalizeNip(initialBuyerNip));
  const [buyerInfo, setBuyerInfo] = useState(null);
  const [nipError, setNipError] = useState('');
  /** @type {[null|'not_found'|'service_unavailable', Function]} */
  const [lookupState, setLookupState] = useState(null);
  const [lookupBusy, setLookupBusy] = useState(false);
  const debouncedNip = useDebounce(buyerNip, 600);

  useEffect(() => {
    const nip = normalizeNip(initialBuyerNip);
    if (nip.length !== 10 || !isValidNipChecksum(nip)) return undefined;

    let cancelled = false;
    contractorsApi.getByNip(nip)
      .then((contractor) => {
        if (!cancelled) {
          setBuyerInfo(contractor);
          setLookupState(null);
          setNipError('');
        }
      })
      .catch(() => {});

    return () => { cancelled = true; };
  }, [initialBuyerNip]);

  useEffect(() => {
    if (debouncedNip.length !== 10) {
      setBuyerInfo(null);
      setLookupState(null);
      setNipError('');
      setLookupBusy(false);
      return undefined;
    }

    const formal = nipFormalError(debouncedNip);
    if (formal) {
      setBuyerInfo(null);
      setLookupState(null);
      setNipError(formal);
      setLookupBusy(false);
      return undefined;
    }

    let cancelled = false;
    setNipError('');
    setLookupState(null);
    setLookupBusy(true);

    const lookup = async () => {
      // Próba 1: lokalna baza (w tym ręcznie dodani) + świeży cache REGON
      try {
        const c = await contractorsApi.getByNip(debouncedNip);
        if (!cancelled) {
          setBuyerInfo(c);
          setLookupState(null);
          setNipError('');
        }
        return;
      } catch (err) {
        if (cancelled) return;
        const status = err.response?.status;
        if (status && status !== 404) {
          setBuyerInfo(null);
          setLookupState('service_unavailable');
          const apiMessage = err.response?.data?.error?.message;
          setNipError(
            apiMessage || 'Usługa REGON jest niedostępna — możesz dodać kontrahenta ręcznie',
          );
          return;
        }
      }

      // Próba 2: wymuszone odświeżenie REGON
      try {
        const c = await contractorsApi.refresh(debouncedNip);
        if (!cancelled) {
          setBuyerInfo(c);
          setLookupState(null);
          setNipError('');
        }
      } catch (err) {
        if (cancelled) return;
        setBuyerInfo(null);
        const status = err.response?.status;
        const apiMessage = err.response?.data?.error?.message;
        if (status === 404) {
          setLookupState('not_found');
          setNipError('Nie znaleziono kontrahenta w REGON');
        } else {
          setLookupState('service_unavailable');
          setNipError(
            apiMessage || 'Usługa REGON jest niedostępna — możesz dodać kontrahenta ręcznie',
          );
        }
      }
    };

    lookup().finally(() => {
      if (!cancelled) setLookupBusy(false);
    });
    return () => { cancelled = true; };
  }, [debouncedNip]);

  return {
    buyerNip,
    setBuyerNip,
    buyerInfo,
    setBuyerInfo,
    nipError,
    setNipError,
    lookupState,
    setLookupState,
    lookupBusy,
  };
}

function emptyManualContractorForm(nip = '') {
  return {
    nip: normalizeNip(nip),
    name: '',
    street: '',
    building_no: '',
    apartment_no: '',
    postal_code: '',
    city: '',
    country: 'Polska',
  };
}

function ManualContractorForm({
  initialNip,
  onSaved,
  onCancel,
  busy,
  setBusy,
}) {
  const [form, setForm] = useState(() => emptyManualContractorForm(initialNip));
  const [formError, setFormError] = useState('');

  useEffect(() => {
    setForm((prev) => ({ ...prev, nip: normalizeNip(initialNip) }));
  }, [initialNip]);

  const update = (field, value) => {
    setForm((prev) => ({ ...prev, [field]: value }));
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    e.stopPropagation();
    setFormError('');

    const formal = nipFormalError(form.nip);
    if (formal) {
      setFormError(formal);
      return;
    }
    if (!String(form.name || '').trim()) {
      setFormError('Podaj pełną nazwę kontrahenta');
      return;
    }
    if (!String(form.city || '').trim()) {
      setFormError('Podaj miejscowość');
      return;
    }
    if (!String(form.postal_code || '').trim()) {
      setFormError('Podaj kod pocztowy');
      return;
    }
    if (!String(form.street || '').trim() && !String(form.building_no || '').trim()) {
      setFormError('Podaj ulicę lub numer budynku');
      return;
    }

    setBusy(true);
    try {
      const countryRaw = String(form.country || '').trim();
      const country = !countryRaw || /^polska$/i.test(countryRaw) ? 'PL' : countryRaw;
      const created = await contractorsApi.createManual({
        nip: normalizeNip(form.nip),
        name: String(form.name).trim(),
        street: String(form.street || '').trim() || null,
        building_no: String(form.building_no || '').trim() || null,
        apartment_no: String(form.apartment_no || '').trim() || null,
        postal_code: String(form.postal_code).trim(),
        city: String(form.city).trim(),
        country,
      });
      onSaved(created);
    } catch (err) {
      const status = err.response?.status;
      const apiMessage = err.response?.data?.error?.message
        || err.response?.data?.detail
        || (Array.isArray(err.response?.data?.detail)
          ? err.response.data.detail.map((d) => d.msg || d).join('; ')
          : null);
      if (status === 409) {
        setFormError(apiMessage || 'Kontrahent o tym NIP już istnieje w bazie IFG');
      } else {
        setFormError(apiMessage || 'Nie udało się zapisać kontrahenta');
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className={styles.manualContractorBlock}
      id="manual-contractor-form"
      role="region"
      aria-label="Dodaj kontrahenta ręcznie"
    >
      <div className={styles.manualContractorTitle}>Dodaj kontrahenta ręcznie</div>
      <p className={styles.manualContractorHint}>
        Dane zostaną zapisane w bazie IFG (źródło: ręczne). Poprawna suma kontrolna NIP
        nie potwierdza nadania numeru przez KAS.
      </p>
      <div className={styles.manualContractorGrid}>
        <div className={`form-group ${styles.compactField}`}>
          <label className="form-label">NIP *</label>
          <input className="input" type="text" value={form.nip} readOnly />
        </div>
        <div className={`form-group ${styles.compactField} ${styles.manualContractorName}`}>
          <label className="form-label">Pełna nazwa *</label>
          <input
            className="input"
            type="text"
            value={form.name}
            onChange={(e) => update('name', e.target.value)}
            autoComplete="organization"
          />
        </div>
        <div className={`form-group ${styles.compactField}`}>
          <label className="form-label">Ulica</label>
          <input
            className="input"
            type="text"
            value={form.street}
            onChange={(e) => update('street', e.target.value)}
            autoComplete="address-line1"
          />
        </div>
        <div className={`form-group ${styles.compactField}`}>
          <label className="form-label">Nr budynku</label>
          <input
            className="input"
            type="text"
            value={form.building_no}
            onChange={(e) => update('building_no', e.target.value)}
          />
        </div>
        <div className={`form-group ${styles.compactField}`}>
          <label className="form-label">Nr lokalu</label>
          <input
            className="input"
            type="text"
            value={form.apartment_no}
            onChange={(e) => update('apartment_no', e.target.value)}
          />
        </div>
        <div className={`form-group ${styles.compactField}`}>
          <label className="form-label">Kod pocztowy *</label>
          <input
            className="input"
            type="text"
            value={form.postal_code}
            onChange={(e) => update('postal_code', e.target.value)}
            autoComplete="postal-code"
          />
        </div>
        <div className={`form-group ${styles.compactField}`}>
          <label className="form-label">Miejscowość *</label>
          <input
            className="input"
            type="text"
            value={form.city}
            onChange={(e) => update('city', e.target.value)}
            autoComplete="address-level2"
          />
        </div>
        <div className={`form-group ${styles.compactField}`}>
          <label className="form-label">Kraj</label>
          <input
            className="input"
            type="text"
            value={form.country}
            onChange={(e) => update('country', e.target.value)}
            autoComplete="country-name"
          />
        </div>
      </div>
      {formError && <div className={`alert alert-error ${styles.manualContractorError}`}>{formError}</div>}
      <div className={styles.manualContractorActions}>
        <button
          type="button"
          className="btn btn-primary"
          disabled={busy}
          onClick={handleSubmit}
        >
          {busy ? <span className="spinner" /> : null}
          Zapisz kontrahenta
        </button>
        <button
          type="button"
          className="btn btn-ghost"
          disabled={busy}
          onClick={onCancel}
        >
          Anuluj
        </button>
      </div>
    </div>
  );
}

function useInvoiceItems(initialItems, invoiceId) {
  const [items, setItems] = useState(() => normalizeInitialItems(initialItems));

  useEffect(() => {
    setItems(normalizeInitialItems(initialItems));
  }, [invoiceId]);

  const addItem = () => setItems((prev) => [...prev, { ...EMPTY_ITEM }]);
  const removeItem = (idx) => setItems((prev) => prev.filter((_, i) => i !== idx));
  const updateItem = (idx, field, val) => {
    setItems((prev) => prev.map((it, i) => (i === idx ? { ...it, [field]: val } : it)));
  };
  const updateItemFields = (idx, fields) => {
    setItems((prev) => prev.map((it, i) => (i === idx ? { ...it, ...fields } : it)));
  };
  const applyCatalogItem = (idx, catalogItem) => {
    updateItemFields(idx, catalogItemToLineFields(catalogItem));
  };

  const totals = useMemo(() => {
    const totalNet = items.reduce((sum, item) => sum + parseFloat(calcLineAmounts(item).net), 0);
    const totalVat = items.reduce((sum, item) => sum + parseFloat(calcLineAmounts(item).vat), 0);
    const totalGross = items.reduce((sum, item) => sum + parseFloat(calcLineAmounts(item).gross), 0);
    return { totalNet, totalVat, totalGross };
  }, [items]);

  return {
    items,
    addItem,
    removeItem,
    updateItem,
    applyCatalogItem,
    totals,
  };
}

function mapItemsToPayload(items) {
  return items.map((it) => ({
    name: it.name,
    isbn: it.isbn || null,
    quantity: parseQuantity(it.quantity),
    unit: it.unit || 'szt.',
    price_mode: it.price_mode === 'gross' ? 'gross' : 'net',
    unit_price_net: it.price_mode === 'gross' ? 0 : parseFloat(it.unit_price_net),
    unit_price_gross: it.price_mode === 'gross' ? parseFloat(it.unit_price_gross) : null,
    vat_rate: parseVatRatePercent(it.vat_rate),
  }));
}

function BuyerFields({
  buyerNip,
  setBuyerNip,
  nipError,
  lookupState,
  lookupBusy,
  buyerInfo,
  buyerNameFallback = '',
  buyerAddress,
  setBuyerAddress,
  addressIncomplete,
  addressPreview,
  showAddressEditor,
  showManualForm,
  setShowManualForm,
  onManualContractorSaved,
  manualBusy,
  setManualBusy,
}) {
  const updateAddress = (field, value) => {
    setBuyerAddress((prev) => ({ ...prev, [field]: value }));
  };

  const displayName = buyerInfo
    ? `${buyerInfo.name}${buyerAddress.city ? ` (${buyerAddress.city})` : ''}`
    : buyerNameFallback;

  const canOfferManualAdd = Boolean(
    !buyerInfo
    && buyerNip.length === 10
    && isValidNipChecksum(buyerNip)
    && (lookupState === 'not_found' || lookupState === 'service_unavailable')
    && !lookupBusy,
  );

  return (
    <div className={styles.buyerFieldsWrap}>
      <div className={styles.buyerFieldsTop}>
        <div className={`form-group ${styles.compactField}`}>
          <label className="form-label">NIP nabywcy *</label>
          <input
            className="input"
            type="text"
            placeholder="10 cyfr"
            maxLength={10}
            value={buyerNip}
            onChange={(e) => {
              setShowManualForm(false);
              setBuyerNip(e.target.value.replace(/\D/g, ''));
            }}
          />
          {nipError && <span className="form-error">{nipError}</span>}
        </div>
        <div className={`form-group ${styles.compactField}`}>
          <label className="form-label">Nabywca</label>
          <input
            className="input"
            type="text"
            readOnly
            value={displayName}
            placeholder={
              lookupBusy && buyerNip.length === 10
                ? 'Pobieranie...'
                : '—'
            }
          />
        </div>
      </div>
      {canOfferManualAdd && !showManualForm && (
        <div className={styles.manualContractorCta} data-testid="manual-contractor-cta">
          <p className={styles.manualContractorCtaText}>
            {lookupState === 'not_found'
              ? 'Nie znaleziono kontrahenta w REGON.'
              : 'Usługa REGON jest niedostępna lub zwróciła błąd.'}
          </p>
          <div className={styles.manualContractorCtaActions}>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => setShowManualForm(true)}
            >
              Dodaj kontrahenta ręcznie
            </button>
            <a
              className={styles.mfNipLink}
              href={MF_NIP_SEARCH_URL}
              target="_blank"
              rel="noopener noreferrer"
            >
              Sprawdź NIP w wyszukiwarce MF
            </a>
          </div>
        </div>
      )}
      {showManualForm && (
        <ManualContractorForm
          initialNip={buyerNip}
          onSaved={onManualContractorSaved}
          onCancel={() => setShowManualForm(false)}
          busy={manualBusy}
          setBusy={setManualBusy}
        />
      )}
      {showAddressEditor && (
        <div
          className={`${styles.buyerAddressBlock}${addressIncomplete ? ` ${styles.buyerAddressBlockIncomplete}` : ''}`}
          id="buyer-address-edit"
        >
          <div className={styles.buyerAddressTitle}>Adres nabywcy</div>
          {addressIncomplete && (
            <div className={`alert alert-error ${styles.buyerAddressHint}`} role="alert">
              REGON nie zwrócił pełnego adresu. Uzupełnij poniższe pola (nr budynku wystarczy
              przy adresie bez ulicy), aby powstała poprawna linia AdresL1 dla KSeF.
            </div>
          )}
          <div className={styles.buyerAddressGrid}>
            <div className={`form-group ${styles.compactField}`}>
              <label className="form-label">Kod pocztowy *</label>
              <input
                className="input"
                type="text"
                value={buyerAddress.postal_code}
                onChange={(e) => updateAddress('postal_code', e.target.value)}
                autoComplete="postal-code"
              />
            </div>
            <div className={`form-group ${styles.compactField}`}>
              <label className="form-label">Miejscowość *</label>
              <input
                className="input"
                type="text"
                value={buyerAddress.city}
                onChange={(e) => updateAddress('city', e.target.value)}
                autoComplete="address-level2"
              />
            </div>
            <div className={`form-group ${styles.compactField}`}>
              <label className="form-label">Ulica / miejscowość</label>
              <input
                className="input"
                type="text"
                value={buyerAddress.street}
                onChange={(e) => updateAddress('street', e.target.value)}
                placeholder="opcjonalnie — nie wymagane przy adresie wiejskim"
                autoComplete="street-address"
              />
            </div>
            <div className={`form-group ${styles.compactField}`}>
              <label className="form-label">Nr budynku</label>
              <input
                className="input"
                type="text"
                value={buyerAddress.building_no}
                onChange={(e) => updateAddress('building_no', e.target.value)}
              />
            </div>
            <div className={`form-group ${styles.compactField}`}>
              <label className="form-label">Nr lokalu</label>
              <input
                className="input"
                type="text"
                value={buyerAddress.apartment_no}
                onChange={(e) => updateAddress('apartment_no', e.target.value)}
              />
            </div>
          </div>
          {addressPreview && (
            <div className={styles.buyerAddressPreview}>
              AdresL1: <strong>{addressPreview}</strong>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function DateFields({ issueDate, saleDate, setIssueDate, setSaleDate }) {
  return (
    <>
      <div className={`form-group ${styles.compactField}`}>
        <label className="form-label">Data wystawienia *</label>
        <input
          type="date"
          className="input"
          value={issueDate}
          onChange={(e) => setIssueDate(e.target.value)}
          required
        />
      </div>
      <div className={`form-group ${styles.compactField}`}>
        <label className="form-label">Data sprzedaży *</label>
        <input
          type="date"
          className="input"
          value={saleDate}
          onChange={(e) => setSaleDate(e.target.value)}
          required
        />
      </div>
    </>
  );
}

function InvoiceHeaderSection(props) {
  return (
    <div className={styles.block}>
      <h3 className={styles.blockTitle}>Dane faktury</h3>
      <div className={styles.headerGrid}>
        <div className={styles.headerRow}>
          <DateFields {...props} />
        </div>
        <div className={`${styles.headerRow} ${styles.headerRowBuyer}`}>
          <BuyerFields {...props} />
        </div>
      </div>
    </div>
  );
}

function PaymentSection({
  paymentMethod,
  setPaymentMethod,
  dueDateMode,
  setDueDateMode,
  dueDatePreset,
  setDueDatePreset,
  dueDateCustom,
  setDueDateCustom,
  dueDateSet,
  setDueDateSet,
  issueDate,
  dueDateError,
  paymentMethodError,
  amountPaid,
  setAmountPaid,
  amountPaidError,
  totalGross,
}) {
  const resolvedDueDate = dueDateSet
    ? (dueDateMode === 'preset' ? addDays(issueDate, dueDatePreset) : dueDateCustom)
    : '';
  const parsedAmountPaid = parseAmountInput(amountPaid);
  const grossNumber = Number(totalGross);
  const safeGross = Number.isFinite(grossNumber) ? grossNumber : 0;
  const remainingAfterPayment = parsedAmountPaid != null && parsedAmountPaid >= 0
    ? Math.max(0, safeGross - parsedAmountPaid)
    : safeGross;

  return (
    <div className={styles.block}>
      <div className={styles.paymentGrid}>
        <div className={styles.paymentMethodColumn}>
          <div className={`form-group ${styles.compactField}`}>
            <label className="form-label">Sposób płatności *</label>
            <div className={styles.radioGroup}>
              {PAYMENT_METHODS.map(({ value, label }) => (
                <label key={value} className={styles.radioOption}>
                  <input
                    type="radio"
                    name="payment_method"
                    value={value}
                    checked={paymentMethod === value}
                    onChange={() => setPaymentMethod(value)}
                  />
                  <span>{label}</span>
                </label>
              ))}
            </div>
            {paymentMethodError && <span className="form-error">{paymentMethodError}</span>}
          </div>
          <div className={`form-group ${styles.compactField} ${styles.amountPaidField}`}>
            <label className="form-label" htmlFor="amount_paid">Wpłacono</label>
            <div className={styles.amountPaidRow}>
              <input
                id="amount_paid"
                type="text"
                inputMode="decimal"
                className="input"
                value={amountPaid}
                onChange={(e) => setAmountPaid(sanitizeAmountInput(e.target.value))}
                placeholder="0,00"
              />
              <span className={styles.amountPaidCurrency}>{INVOICE_CURRENCY}</span>
            </div>
            <span className={styles.amountPaidHint}>
              Pozostanie: {remainingAfterPayment.toFixed(2)} {INVOICE_CURRENCY}
            </span>
            {amountPaidError && <span className="form-error">{amountPaidError}</span>}
          </div>
        </div>
        <div className={`form-group ${styles.compactField}`}>
          <label className="form-label">
            Termin płatności *
            <span className={styles.dueDateInline}>
              → {resolvedDueDate || '—'}
            </span>
          </label>
          <div className={styles.presetRow}>
            {DUE_DATE_PRESET_DAYS.map((days) => (
              <button
                key={days}
                type="button"
                className={`${styles.presetBtn} ${dueDateSet && dueDateMode === 'preset' && dueDatePreset === days ? styles.presetBtnActive : ''}`}
                onClick={() => {
                  setDueDateSet(true);
                  setDueDateMode('preset');
                  setDueDatePreset(days);
                  setDueDateCustom(addDays(issueDate, days));
                }}
              >
                {days}d
              </button>
            ))}
            <button
              type="button"
              className={`${styles.presetBtn} ${dueDateSet && dueDateMode === 'custom' ? styles.presetBtnActive : ''}`}
              onClick={() => {
                setDueDateSet(true);
                setDueDateMode('custom');
                if (!dueDateCustom || dueDateCustom < issueDate) {
                  setDueDateCustom(addDays(issueDate, DEFAULT_DUE_PRESET));
                }
              }}
            >
              Inna
            </button>
            {dueDateSet && dueDateMode === 'custom' && (
              <input
                type="date"
                className={`input ${styles.customDueInput}`}
                value={dueDateCustom}
                min={issueDate}
                max={maxDueDate(issueDate)}
                onChange={(e) => {
                  setDueDateSet(true);
                  setDueDateCustom(e.target.value);
                }}
                required
              />
            )}
          </div>
          {dueDateError && <span className="form-error">{dueDateError}</span>}
        </div>
      </div>
    </div>
  );
}

function ItemsSection({
  items,
  addItem,
  removeItem,
  updateItem,
  applyCatalogItem,
  catalogItems,
  catalogLoading,
  catalogError,
}) {
  return (
    <div className={styles.block}>
      <div className={styles.blockHeader}>
        <h3 className={styles.blockTitle}>Pozycje faktury</h3>
        <button type="button" className={`btn btn-sm ${styles.addItemBtn}`} onClick={addItem}>
          + Dodaj pozycję
        </button>
      </div>
      {catalogError && (
        <div className={`alert alert-warning ${styles.catalogAlert}`}>{catalogError}</div>
      )}

      <div className={styles.itemsHeader}>
        <span>Nazwa</span>
        <span>Ilość</span>
        <span>J.m.</span>
        <span>Cena netto</span>
        <span>Cena brutto</span>
        <span>Tryb</span>
        <span>VAT</span>
        <span>Kwota netto</span>
        <span>Kwota VAT</span>
        <span>Kwota brutto</span>
        <span></span>
      </div>

      {items.map((it, idx) => {
        const amounts = calcLineAmounts(it);
        const unitNetDisplay = calcUnitPriceNet(it);
        const unitGrossDisplay = calcUnitPriceGross(it);
        return (
        <div key={idx} className={styles.itemRow}>
          <div className={styles.itemNameCell}>
            <ItemNameCombobox
              value={it.name}
              onNameChange={(val) => updateItem(idx, 'name', val)}
              onSelectCatalog={(catalogItem) => applyCatalogItem(idx, catalogItem)}
              catalogItems={catalogItems}
              catalogLoading={catalogLoading}
            />
            <input
              className={`input ${styles.isbnSubInput}`}
              placeholder="ISBN (opcjonalnie)"
              value={it.isbn}
              maxLength={17}
              onChange={(e) => updateItem(idx, 'isbn', formatIsbn(e.target.value))}
            />
          </div>
          <input
            className={`input ${styles.itemInputCompact}`}
            type="number"
            min="1"
            step="1"
            inputMode="numeric"
            pattern="[0-9]*"
            value={it.quantity}
            onChange={(e) => updateItem(idx, 'quantity', sanitizeQuantityInput(e.target.value))}
            required
          />
          <input
            className={`input ${styles.itemInputCompact}`}
            placeholder="szt."
            value={it.unit}
            onChange={(e) => updateItem(idx, 'unit', e.target.value)}
          />
          <input
            className={`input ${styles.itemInputCompact}`}
            type="number"
            min="0"
            step="0.01"
            placeholder="0.00"
            value={it.price_mode === 'net' ? it.unit_price_net : unitNetDisplay}
            readOnly={it.price_mode === 'gross'}
            onChange={(e) => updateItem(idx, 'unit_price_net', e.target.value)}
            required={it.price_mode === 'net'}
            aria-label="Cena netto"
          />
          <input
            className={`input ${styles.itemInputCompact}`}
            type="number"
            min="0"
            step="0.01"
            placeholder="0.00"
            value={it.price_mode === 'gross' ? it.unit_price_gross : unitGrossDisplay}
            readOnly={it.price_mode === 'net'}
            onChange={(e) => updateItem(idx, 'unit_price_gross', e.target.value)}
            required={it.price_mode === 'gross'}
            aria-label="Cena brutto"
          />
          <select
            className={`select ${styles.itemInputCompact}`}
            value={it.price_mode ?? 'net'}
            onChange={(e) => updateItem(idx, 'price_mode', e.target.value)}
            aria-label="Tryb ceny"
          >
            <option value="net">Netto</option>
            <option value="gross">Brutto</option>
          </select>
          <select
            className={`select ${styles.itemInputCompact}`}
            value={it.vat_rate}
            onChange={(e) => updateItem(idx, 'vat_rate', e.target.value)}
          >
            {VAT_RATES.map((r) => (
              <option key={r} value={r}>{formatVatRateLabel(r)}</option>
            ))}
          </select>
          <input
            className={`input ${styles.amountField}`}
            readOnly
            tabIndex={-1}
            value={amounts.net}
            aria-label="Kwota netto"
          />
          <input
            className={`input ${styles.amountField}`}
            readOnly
            tabIndex={-1}
            value={amounts.vat}
            aria-label="Kwota VAT"
          />
          <input
            className={`input ${styles.amountField}`}
            readOnly
            tabIndex={-1}
            value={amounts.gross}
            aria-label="Kwota brutto"
          />
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => removeItem(idx)}
            disabled={items.length === 1}
          >
            ✕
          </button>
        </div>
        );
      })}

    </div>
  );
}

function InvoiceFooter({ totals, loading, submitLabel, onCancel }) {
  return (
    <div className={styles.footer}>
      <div className={styles.totals}>
        <span>Netto: <strong>{totals.totalNet.toFixed(2)} {INVOICE_CURRENCY}</strong></span>
        <span>VAT: <strong>{totals.totalVat.toFixed(2)} {INVOICE_CURRENCY}</strong></span>
        <span>Brutto: <strong>{totals.totalGross.toFixed(2)} {INVOICE_CURRENCY}</strong></span>
      </div>
      <div className={styles.footerActions}>
        {onCancel && (
          <button
            type="button"
            className="btn btn-ghost"
            onClick={onCancel}
            disabled={loading}
          >
            Anuluj
          </button>
        )}
        <button type="submit" className="btn btn-primary" disabled={loading}>
          {loading ? <span className="spinner" /> : null}
          {submitLabel}
        </button>
      </div>
    </div>
  );
}

/**
 * @param {object|null} initial   - wypełnij przy edycji
 * @param {Function}    onSubmit  - (formData) => Promise
 * @param {Function}    [onCancel] - rezygnacja z edycji bez zapisu
 * @param {bool}        loading
 */
export default function InvoiceForm({ initial = null, onSubmit, onCancel = null, loading = false }) {
  const isNewInvoice = !initial?.id;
  const {
    buyerNip,
    setBuyerNip,
    buyerInfo,
    setBuyerInfo,
    nipError,
    setNipError,
    lookupState,
    setLookupState,
    lookupBusy,
  } = useBuyerLookup(
    initial?.buyer_snapshot?.nip ?? '',
  );
  const [showManualForm, setShowManualForm] = useState(false);
  const [manualBusy, setManualBusy] = useState(false);
  const [buyerAddress, setBuyerAddress] = useState(() => (
    addressFromSource(initial?.buyer_snapshot) || emptyBuyerAddress()
  ));
  const [issueDate, setIssueDate] = useState(initial?.issue_date ?? TODAY);
  const [saleDate, setSaleDate] = useState(initial?.sale_date ?? TODAY);
  const initialDue = inferDueDateState(
    initial?.issue_date ?? TODAY,
    initial?.due_date ?? addDays(initial?.issue_date ?? TODAY, DEFAULT_DUE_PRESET),
  );
  const [paymentMethod, setPaymentMethod] = useState(
    isNewInvoice ? '' : (initial?.payment_method ?? 'transfer'),
  );
  const [dueDateSet, setDueDateSet] = useState(!isNewInvoice);
  const [dueDateMode, setDueDateMode] = useState(initialDue.mode);
  const [dueDatePreset, setDueDatePreset] = useState(initialDue.preset);
  const [dueDateCustom, setDueDateCustom] = useState(initialDue.custom);
  const { catalogItems, catalogLoading, catalogError } = useWarehouseCatalog();
  const { items, addItem, removeItem, updateItem, applyCatalogItem, totals } = useInvoiceItems(initial?.items, initial?.id);
  const [error, setError] = useState('');
  const [paymentMethodError, setPaymentMethodError] = useState('');
  const [dueDateFieldError, setDueDateFieldError] = useState('');
  const [amountPaid, setAmountPaid] = useState(() => (
    isNewInvoice ? '' : formatPaidAmountInput(inferPaidAmountFromInvoice(initial))
  ));
  const [amountPaidError, setAmountPaidError] = useState('');
  const syncedInvoiceKeyRef = useRef('');
  const syncedBuyerIdRef = useRef(null);

  useEffect(() => {
    if (!buyerInfo?.id) {
      if (!buyerNip || buyerNip.length !== 10) {
        setBuyerAddress(emptyBuyerAddress());
        syncedBuyerIdRef.current = null;
      }
      return;
    }
    if (syncedBuyerIdRef.current === buyerInfo.id) return;
    syncedBuyerIdRef.current = buyerInfo.id;
    setBuyerAddress(addressFromSource(buyerInfo));
  }, [buyerInfo, buyerNip]);

  const addressIncomplete = Boolean(
    (buyerInfo || buyerNip.length === 10) && !canBuildAdresL1(buyerAddress),
  );
  const addressPreview = canBuildAdresL1(buyerAddress) ? formatAdresL1(buyerAddress) : '';
  const showAddressEditor = shouldShowBuyerAddressEditor({
    buyerInfo,
    buyerNip,
    buyerAddress,
  });
  const buyerNameFallback = String(initial?.buyer_snapshot?.name || '');

  const handleManualContractorSaved = useCallback((created) => {
    setBuyerInfo(created);
    setBuyerAddress(addressFromSource(created));
    syncedBuyerIdRef.current = created.id;
    setShowManualForm(false);
    setLookupState(null);
    setNipError('');
    setError('');
  }, [setBuyerInfo, setLookupState, setNipError]);

  useEffect(() => {
    let focusRequested = false;
    try {
      focusRequested = sessionStorage.getItem(FOCUS_BUYER_ADDRESS_KEY) === '1';
      if (focusRequested) sessionStorage.removeItem(FOCUS_BUYER_ADDRESS_KEY);
    } catch {
      focusRequested = false;
    }
    if (!focusRequested && !addressIncomplete) return undefined;
    if (!showAddressEditor) return undefined;
    const timer = window.setTimeout(() => {
      document.getElementById('buyer-address-edit')?.scrollIntoView({
        behavior: 'smooth',
        block: 'center',
      });
    }, 80);
    return () => window.clearTimeout(timer);
  }, [addressIncomplete, showAddressEditor, initial?.id]);

  useEffect(() => {
    if (dueDateSet && dueDateMode === 'preset') {
      setDueDateCustom(addDays(issueDate, dueDatePreset));
    }
  }, [issueDate, dueDateMode, dueDatePreset, dueDateSet]);

  useEffect(() => {
    if (!initial?.id) return;
    const syncKey = [
      initial.id,
      initial.updated_at ?? '',
      initial.form_paid_amount ?? '',
      initial.remaining_amount ?? '',
      initial.total_gross ?? '',
      initial.issue_date ?? '',
      initial.due_date ?? '',
      initial.payment_method ?? '',
    ].join('|');
    if (syncedInvoiceKeyRef.current === syncKey) return;
    syncedInvoiceKeyRef.current = syncKey;

    const due = inferDueDateState(initial.issue_date, initial.due_date);
    setPaymentMethod(initial.payment_method ?? 'transfer');
    setDueDateSet(true);
    setDueDateMode(due.mode);
    setDueDatePreset(due.preset);
    setDueDateCustom(due.custom);
    setAmountPaid(formatPaidAmountInput(inferPaidAmountFromInvoice(initial)));
  }, [initial]);

  const resolvedDueDate = dueDateSet
    ? (dueDateMode === 'preset' ? addDays(issueDate, dueDatePreset) : dueDateCustom)
    : '';
  const dueDateValidationError = dueDateSet ? validateDueDate(issueDate, resolvedDueDate) : '';
  const dueDateError = dueDateFieldError || dueDateValidationError;

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setPaymentMethodError('');
    setDueDateFieldError('');
    setAmountPaidError('');
    if (!buyerNip || buyerNip.length !== 10) {
      setError('NIP nabywcy jest wymagany (10 cyfr)');
      return;
    }
    if (!buyerInfo?.id) {
      setError(
        lookupState === 'not_found' || lookupState === 'service_unavailable'
          ? 'Dodaj kontrahenta ręcznie albo wybierz istniejącego z bazy IFG'
          : 'Najpierw pobierz dane nabywcy po NIP (REGON / baza lokalna)',
      );
      return;
    }
    if (!canBuildAdresL1(buyerAddress)) {
      setError('Uzupełnij dane nabywcy — brakuje danych do linii adresowej KSeF (AdresL1).');
      document.getElementById('buyer-address-edit')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
      return;
    }
    if (!paymentMethod) {
      setPaymentMethodError('Wybierz sposób płatności');
      setError('Wybierz sposób płatności');
      return;
    }
    if (!dueDateSet || !resolvedDueDate) {
      setDueDateFieldError('Wybierz termin płatności');
      setError('Wybierz termin płatności');
      return;
    }
    if (dueDateValidationError) {
      setDueDateFieldError(dueDateValidationError);
      setError(dueDateValidationError);
      return;
    }
    const parsedItems = mapItemsToPayload(items);

    if (parsedItems.some((i) => !Number.isInteger(i.quantity) || i.quantity < 1)) {
      setError('Ilość musi być liczbą całkowitą większą od zera');
      return;
    }

    if (parsedItems.some((i) => {
      if (isNaN(i.vat_rate)) return true;
      if (i.price_mode === 'gross') return isNaN(i.unit_price_gross);
      return isNaN(i.unit_price_net);
    })) {
      setError('Sprawdź ceny i stawki VAT');
      return;
    }

    const parsedAmountPaid = parseAmountInput(amountPaid);
    if (amountPaid.trim()) {
      if (Number.isNaN(parsedAmountPaid)) {
        setAmountPaidError('Podaj poprawną kwotę wpłaty');
        setError('Podaj poprawną kwotę wpłaty');
        return;
      }
      if (parsedAmountPaid < 0) {
        setAmountPaidError('Kwota wpłaty nie może być ujemna');
        setError('Kwota wpłaty nie może być ujemna');
        return;
      }
      if (parsedAmountPaid > totals.totalGross) {
        setAmountPaidError('Kwota wpłaty nie może przekraczać kwoty brutto faktury');
        setError('Kwota wpłaty nie może przekraczać kwoty brutto faktury');
        return;
      }
    }

    const payload = {
      buyer_id: buyerInfo?.id ?? initial?.buyer_id ?? null,
      issue_date: issueDate,
      sale_date: saleDate,
      due_date: resolvedDueDate,
      payment_method: paymentMethod,
      currency: INVOICE_CURRENCY,
      items: parsedItems,
      amount_paid: isNewInvoice
        ? (parsedAmountPaid != null && parsedAmountPaid > 0 ? parsedAmountPaid : undefined)
        : (amountPaid.trim() ? parsedAmountPaid : 0),
    };
    try {
      const baseAddr = addressFromSource(buyerInfo);
      if (addressDiffers(buyerAddress, baseAddr) || !canBuildAdresL1(baseAddr)) {
        const updated = await contractorsApi.updateOverride(buyerInfo.id, {
          street: buyerAddress.street || null,
          building_no: buyerAddress.building_no || null,
          apartment_no: buyerAddress.apartment_no || null,
          postal_code: buyerAddress.postal_code || null,
          city: buyerAddress.city || null,
          override_reason: 'manual_address_for_ksef',
        });
        setBuyerInfo(updated);
        syncedBuyerIdRef.current = updated.id;
        setBuyerAddress(addressFromSource(updated));
      }
      await onSubmit(payload);
    } catch (err) {
      setError(err.response?.data?.detail ?? err.response?.data?.error?.message ?? 'Błąd zapisu');
    }
  };

  return (
    <form className={styles.form} onSubmit={handleSubmit}>
      {error && <div className="alert alert-error">{error}</div>}

      <div className={styles.card}>
        <InvoiceHeaderSection
          buyerNip={buyerNip}
          setBuyerNip={setBuyerNip}
          nipError={nipError}
          lookupState={lookupState}
          lookupBusy={lookupBusy}
          buyerInfo={buyerInfo}
          buyerNameFallback={buyerNameFallback}
          buyerAddress={buyerAddress}
          showManualForm={showManualForm}
          setShowManualForm={setShowManualForm}
          onManualContractorSaved={handleManualContractorSaved}
          manualBusy={manualBusy}
          setManualBusy={setManualBusy}
          setBuyerAddress={setBuyerAddress}
          addressIncomplete={addressIncomplete}
          addressPreview={addressPreview}
          showAddressEditor={showAddressEditor}
          issueDate={issueDate}
          saleDate={saleDate}
          setIssueDate={setIssueDate}
          setSaleDate={setSaleDate}
        />

        <ItemsSection
          items={items}
          addItem={addItem}
          removeItem={removeItem}
          updateItem={updateItem}
          applyCatalogItem={applyCatalogItem}
          catalogItems={catalogItems}
          catalogLoading={catalogLoading}
          catalogError={catalogError}
        />

        <PaymentSection
          paymentMethod={paymentMethod}
          setPaymentMethod={setPaymentMethod}
          dueDateMode={dueDateMode}
          setDueDateMode={setDueDateMode}
          dueDatePreset={dueDatePreset}
          setDueDatePreset={setDueDatePreset}
          dueDateCustom={dueDateCustom}
          setDueDateCustom={setDueDateCustom}
          dueDateSet={dueDateSet}
          setDueDateSet={setDueDateSet}
          issueDate={issueDate}
          dueDateError={dueDateError}
          paymentMethodError={paymentMethodError}
          amountPaid={amountPaid}
          setAmountPaid={setAmountPaid}
          amountPaidError={amountPaidError}
          totalGross={totals.totalGross}
        />

        <InvoiceFooter
          totals={totals}
          loading={loading}
          submitLabel={isNewInvoice ? 'Zapisz fakturę' : 'Zapisz zmiany'}
          onCancel={isNewInvoice ? null : onCancel}
        />
      </div>
    </form>
  );
}
