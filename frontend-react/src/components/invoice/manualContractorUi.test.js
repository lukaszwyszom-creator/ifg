import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const src = readFileSync(
  join(dirname(fileURLToPath(import.meta.url)), 'InvoiceForm.jsx'),
  'utf8',
);

test('InvoiceForm exposes REGON-not-found message and manual CTA', () => {
  assert.match(src, /Nie znaleziono kontrahenta w REGON/);
  assert.match(src, /Dodaj kontrahenta ręcznie/);
  assert.match(src, /sprawdznip\.podatki\.gov\.pl/);
  assert.match(src, /createManual/);
  assert.match(src, /Usługa REGON jest niedostępna/);
});

test('manual form keeps invoice context (no full-page navigation)', () => {
  assert.match(src, /ManualContractorForm/);
  assert.match(src, /Zapisz kontrahenta/);
  assert.match(src, /setShowManualForm\(false\)/);
  assert.doesNotMatch(src, /window\.location\s*=/);
  assert.doesNotMatch(src, /location\.reload\(/);
});
