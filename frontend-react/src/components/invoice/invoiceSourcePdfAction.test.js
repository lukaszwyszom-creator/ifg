/**
 * Zakup: jeden przycisk PDF otwierany inline. Sprzedaż zostaje przy Podgląd + PDF ↓.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const jsx = readFileSync(
  join(dirname(fileURLToPath(import.meta.url)), 'InvoiceCardList.jsx'),
  'utf-8',
);

test('zakup ma jeden przycisk PDF bez wymuszonego druku', () => {
  assert.match(jsx, /direction === 'purchase' \? \(/);
  assert.match(jsx, /handleOpenPurchasePdf/);
  assert.match(jsx, /Otwórz PDF zakupu/);
  assert.equal(jsx.includes('Otwórz PDF faktury źródłowej KSeF'), false);
  assert.match(jsx, /Brak zarchiwizowanego XML KSeF/);
  assert.equal(jsx.includes('win.print('), false);
  assert.match(jsx, /invoicesApi\.getPdf\(invoice\.id\)/);
  const purchaseButton = jsx.slice(
    jsx.indexOf("direction === 'purchase' ? ("),
    jsx.indexOf(': (', jsx.indexOf("direction === 'purchase' ? (")),
  );
  assert.equal(purchaseButton.includes('Podgląd'), false);
  assert.equal(purchaseButton.includes('PDF ↓'), false);
});

test('sprzedaż zachowuje Podgląd i pobieranie PDF', () => {
  assert.match(jsx, /handleOpenPreview/);
  assert.match(jsx, /handleDownloadPdf/);
  assert.match(jsx, /Podgląd/);
  assert.match(jsx, /PDF ↓/);
});

test('zapis zbiorczy zakupów pakuje tylko prawdziwy PDF i pokazuje błąd pozycji', () => {
  assert.match(jsx, /Zapisz zaznaczone/);
  assert.match(jsx, /new JSZip\(\)/);
  assert.match(jsx, /invoicesApi\.getPdf\(invoice\.id\)/);
  assert.match(jsx, /%PDF-/);
  assert.match(jsx, /Nie zapisano/);
  assert.match(jsx, /purchasePdfName/);
  assert.equal(jsx.includes('win.print('), false);
});
