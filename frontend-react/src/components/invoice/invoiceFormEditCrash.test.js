/**
 * GWO-IFG-INVOICE-EDIT-UX-0001-HOTFIX-01
 * Regresja: pusty/niepoprawny issueDate nie może wywalić renderu (czarny ekran).
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { describe, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const here = path.dirname(fileURLToPath(import.meta.url));
const source = readFileSync(path.join(here, 'InvoiceForm.jsx'), 'utf8');

test('InvoiceForm: addDays ma guard isIsoDate przed toISOString', () => {
  assert.match(source, /function isIsoDate\(/);
  assert.match(source, /function addDays\(isoDate, days\)/);
  assert.match(source, /if \(!isIsoDate\(isoDate\)/);
  assert.match(source, /if \(Number\.isNaN\(d\.getTime\(\)\)\) return ''/);
});

test('InvoiceForm: filterCatalogItems nie woła metod na null name/query', () => {
  assert.match(source, /String\(query \?\? ''\)\.trim\(\)\.toLowerCase\(\)/);
  assert.match(source, /String\(a\?\.name \?\? ''\)\.localeCompare/);
  assert.match(source, /String\(item\?\.name \?\? ''\)\.toLowerCase\(\)/);
});

test('InvoiceForm: remainingAfterPayment zawsze liczy na Number\(totalGross\)', () => {
  assert.match(source, /const grossNumber = Number\(totalGross\)/);
  assert.match(source, /const safeGross = Number\.isFinite\(grossNumber\) \? grossNumber : 0/);
});

test('InvoiceForm helpers: addDays/daysBetween nie rzucają na pustej dacie', async () => {
  // Lekka ewaluacja wyciętych helperów ze źródła — bez pełnego React mount.
  const start = source.indexOf('function isIsoDate');
  const end = source.indexOf('function inferDueDateState');
  assert.ok(start >= 0 && end > start);
  const snippet = source.slice(start, end);
  // eslint-disable-next-line no-new-func
  const fn = new Function(`${snippet}; return { isIsoDate, addDays, daysBetween };`);
  const { isIsoDate, addDays, daysBetween } = fn();

  assert.equal(isIsoDate('2026-05-23'), true);
  assert.equal(isIsoDate(''), false);
  assert.equal(addDays('', 14), '');
  assert.equal(addDays(null, 14), '');
  assert.equal(addDays('bogus', 7), '');
  assert.equal(addDays('2026-05-23', 14), '2026-06-06');
  assert.ok(Number.isNaN(daysBetween('', '2026-05-23')));
  assert.equal(daysBetween('2026-05-23', '2026-05-30'), 7);
  assert.equal(addDays('2026-05-23', 59), '2026-07-21');
});
