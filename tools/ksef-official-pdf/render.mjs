/**
 * Lokalny adapter CIRFMF/ksef-pdf-generator 1.1.48.
 * Czyta XML z pliku, pisze PDF i wyciągnięty tekst. Nic nie wysyła siecią.
 *
 *   node render.mjs --xml invoice.xml --pdf out.pdf --text out.txt --nr KSEF --qr URL
 */
import { readFileSync, writeFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = dirname(fileURLToPath(import.meta.url));

if (typeof globalThis.localStorage === 'undefined') {
  const store = new Map();
  globalThis.localStorage = {
    getItem: (key) => (store.has(key) ? store.get(key) : null),
    setItem: (key, value) => store.set(key, String(value)),
    removeItem: (key) => store.delete(key),
    clear: () => store.clear(),
    key: (index) => [...store.keys()][index] ?? null,
    get length() {
      return store.size;
    },
  };
}

globalThis.FileReader = class FileReader {
  constructor() {
    this.result = null;
    this.onload = null;
    this.onerror = null;
  }

  readAsText(blob, encoding = 'utf-8') {
    blob
      .arrayBuffer()
      .then((buffer) => {
        this.result = new TextDecoder(encoding).decode(buffer);
        this.onload?.({ target: this });
      })
      .catch((error) => {
        this.onerror?.(error);
      });
  }
};

function argument(name) {
  const index = process.argv.indexOf(name);
  if (index === -1 || index + 1 >= process.argv.length) {
    return '';
  }
  return process.argv[index + 1];
}

const xmlPath = argument('--xml');
const pdfPath = argument('--pdf');
const textPath = argument('--text');
const nrKSeF = argument('--nr');
const qrCode = argument('--qr');

if (!xmlPath || !pdfPath || !textPath || !nrKSeF) {
  console.error('missing arguments');
  process.exit(2);
}

const bundle = pathToFileURL(join(root, 'vendor', 'ksef-fe-invoice-converter.js')).href;
const { generateInvoice } = await import(bundle);
const { getDocument } = await import('pdfjs-dist/legacy/build/pdf.mjs');

const xml = readFileSync(xmlPath);
const file = new File([xml], 'invoice.xml', { type: 'application/xml' });
const additional = { nrKSeF };
if (qrCode) {
  additional.qrCode = qrCode;
}

let encoded;
try {
  encoded = await generateInvoice(file, additional, 'base64');
} catch (error) {
  const message = error instanceof Error ? error.message : 'renderer';
  console.error(message.slice(0, 180));
  process.exit(1);
}

const pdf = Buffer.from(encoded, 'base64');
if (!pdf.subarray(0, 5).equals(Buffer.from('%PDF-'))) {
  console.error('renderer did not return a pdf');
  process.exit(1);
}

const doc = await getDocument({
  data: new Uint8Array(pdf),
  disableWorker: true,
  isEvalSupported: false,
}).promise;
const pages = [];
for (let pageNumber = 1; pageNumber <= doc.numPages; pageNumber += 1) {
  const page = await doc.getPage(pageNumber);
  const content = await page.getTextContent();
  pages.push(content.items.map((item) => item.str).join(' '));
}

writeFileSync(pdfPath, pdf, { mode: 0o600 });
writeFileSync(textPath, pages.join('\n'), { encoding: 'utf8', mode: 0o600 });
console.error(`pages=${doc.numPages}`);
