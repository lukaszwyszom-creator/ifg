/**
 * GWO-IFG-INVOICE-EDIT-UX-0001 — widoczność Edycji / brak Podglądu / spójność widoków.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import { isInvoiceEditable, getInvoiceOpenMode } from './invoiceOpenMode.js';

const root = dirname(fileURLToPath(import.meta.url));
const cardList = readFileSync(join(root, 'InvoiceCardList.jsx'), 'utf-8');
const form = readFileSync(join(root, 'InvoiceForm.jsx'), 'utf-8');
const simpleView = readFileSync(
  join(root, '../../pages/simple/SimpleView.jsx'),
  'utf-8',
);
const advancedView = readFileSync(
  join(root, '../../pages/advanced/AdvancedDashboard.jsx'),
  'utf-8',
);

test('READY_FOR_SUBMISSION i REJECTED są edytowalne; SENDING/ACCEPTED nie', () => {
  assert.equal(isInvoiceEditable('ready_for_submission'), true);
  assert.equal(isInvoiceEditable('rejected'), true);
  assert.equal(isInvoiceEditable('sending'), false);
  assert.equal(isInvoiceEditable('accepted'), false);
  assert.equal(getInvoiceOpenMode('ready_for_submission'), 'edit');
  assert.equal(getInvoiceOpenMode('rejected'), 'edit');
  assert.equal(getInvoiceOpenMode('sending'), 'preview');
  assert.equal(getInvoiceOpenMode('accepted'), 'preview');
});

test('InvoiceCardList: Edycja tylko dla sale + editable + onOpenInvoice', () => {
  assert.match(cardList, /onOpenInvoice && isInvoiceEditable\(invoice\.status\)/);
  assert.match(cardList, /direction !== 'sale'/);
  assert.equal(cardList.includes("'Podgląd'"), false);
});

test('InvoiceForm: Zapisz zmiany + Anuluj w trybie edycji', () => {
  assert.match(form, /Zapisz zmiany/);
  assert.match(form, /Anuluj/);
  assert.match(form, /onCancel/);
  assert.match(form, /isNewInvoice \? 'Zapisz fakturę' : 'Zapisz zmiany'/);
});

test('SimpleView: pełne dane z API, bez fallbacku listy przy błędzie', () => {
  assert.match(simpleView, /Edycja faktury \$\{activeInvoice\.number_local/);
  assert.match(simpleView, /Nie udało się pobrać pełnych danych faktury/);
  assert.match(
    simpleView,
    /catch \{\s*if \(requestId !== openInvoiceRequestRef\.current\) return;\s*\/\/ Nie edytuj[\s\S]*?setActiveInvoice\(null\);/,
  );
  assert.match(simpleView, /onCancel=\{handleCloseActive\}/);
});

test('AdvancedDashboard: edycja sprzedaży bez edycji zakupów', () => {
  assert.match(advancedView, /onOpenInvoice=\{handleOpenInvoice\}/);
  assert.match(advancedView, /Edycja faktury \$\{activeInvoice\.number_local/);
  const purchaseBlock = advancedView.slice(
    advancedView.indexOf("tab === 'purchase'"),
    advancedView.indexOf("tab === 'open'"),
  );
  assert.equal(purchaseBlock.includes('onOpenInvoice'), false);
});
