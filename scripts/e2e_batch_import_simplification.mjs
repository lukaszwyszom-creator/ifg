/**
 * GWO-IFG-BATCH-INVOICE-IMPORT-0001-SIMPLIFICATION
 * Import → walidacja → cancel → reimport → commit (1 wiersz = 1 FV = 1 poz.) → PDF
 * Blokada starego API merge (410).
 */
import { createRequire } from 'module';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(__dirname, '..');
const { chromium } = createRequire(path.join(REPO, 'frontend-react/package.json'))(
  'playwright-core'
);

const FIXTURE_SRC = path.join(
  REPO,
  'tests/fixtures/batch_import/synthetic_jesionowo_fraczki.xlsx'
);
const FIXTURE = path.join('/tmp', `ifg_simp_${Date.now()}.xlsx`);
fs.copyFileSync(FIXTURE_SRC, FIXTURE);
fs.appendFileSync(FIXTURE, Buffer.from(`\n<!-- simp ${Date.now()} -->`));

const ASSET_DIR = path.join(
  REPO,
  'docs/reports/assets/gwo-ifg-batch-invoice-import-0001-simplification'
);
fs.mkdirSync(ASSET_DIR, { recursive: true });

const BASE = process.env.IFG_UI_BASE || 'http://127.0.0.1:3012/ui';
const API = process.env.IFG_API_BASE || 'http://127.0.0.1:8000/api/v1';
const USER = process.env.IFG_USER || 'admin';
const PASS = process.env.IFG_PASS || 'admin123';

function assert(cond, msg) {
  if (!cond) throw new Error(`ASSERT: ${msg}`);
}

async function apiLogin() {
  const r = await fetch(`${API}/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username: USER, password: PASS }),
  });
  assert(r.ok, `login ${r.status}`);
  return (await r.json()).access_token;
}

const token = await apiLogin();

// Merge API must be gone
{
  const r = await fetch(`${API}/invoice-batches/${crypto.randomUUID()}/merge`, {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${token}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      row_ids: [crypto.randomUUID(), crypto.randomUUID()],
    }),
  });
  assert(r.status === 410, `merge expected 410, got ${r.status}`);
  console.log('MERGE_API_GONE', r.status);
}

const executablePath = `${process.env.HOME}/Library/Caches/ms-playwright/chromium-1234/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing`;
const browser = await chromium.launch({
  headless: true,
  executablePath: fs.existsSync(executablePath) ? executablePath : undefined,
});
const page = await browser.newPage();
const errors = [];
page.on('pageerror', (e) => errors.push(e.message));

const items = await fetch(`${API}/warehouse/items`, {
  headers: { Authorization: `Bearer ${token}` },
}).then((r) => r.json());
const list = Array.isArray(items) ? items : items.items || [];
assert(list.length, 'brak towarów');
const item = list.find((x) => Number(x.vat_rate) === 5) || list[0];

await page.goto(`${BASE}/login`, { waitUntil: 'networkidle' });
await page.locator('input').nth(0).fill(USER);
await page.locator('input[type="password"]').fill(PASS);
await page.getByRole('button', { name: /Zaloguj/i }).click();
await page.waitForTimeout(1000);
await page.goto(`${BASE}/`, { waitUntil: 'networkidle' });
await page.getByRole('button', { name: /Faktury seryjne/i }).click();
await page.waitForSelector('text=Faktury seryjne');

await page.locator('select').first().selectOption({ value: String(item.id) });
await page.waitForTimeout(300);
await page.locator('input[type="number"]').nth(0).fill('120');
const modeSelect = page.locator('select').nth(1);
if (await modeSelect.count()) await modeSelect.selectOption('gross');
const vatInput = page.locator('input[type="number"]').nth(1);
if (await vatInput.count()) await vatInput.fill('5');

await page.setInputFiles('input[type="file"]', FIXTURE);
await page.waitForTimeout(500);
await page.getByRole('button', { name: /Dalej — walidacja/i }).click();
await page.waitForSelector('text=Sprzedażowe', { timeout: 60000 });
await page.screenshot({ path: `${ASSET_DIR}/01-validation.png`, fullPage: true });

const body1 = await page.locator('body').innerText();
assert(/Sprzedażowe|Gotowe|Do poprawy/i.test(body1), 'brak liczników');
assert(!/Połącz zaznaczone/i.test(body1), 'UI nadal pokazuje Połącz');
assert(/techniczne|RAZEM/i.test(body1) || /Plan:/i.test(body1), 'brak info o planie/technicznych');

// Cancel series
const cancelBtn = page.getByRole('button', { name: /Anuluj serię i nowy import/i });
assert(await cancelBtn.count(), 'brak Anuluj serię');
page.once('dialog', (d) => d.accept());
await cancelBtn.click();
await page.waitForTimeout(1000);
await page.screenshot({ path: `${ASSET_DIR}/02-after-cancel.png`, fullPage: true });

const body2 = await page.locator('body').innerText();
assert(/anulowan|nowy import|Wczytaj/i.test(body2), `brak potwierdzenia anulowania: ${body2.slice(0, 200)}`);

// Re-import same fixture (unique bytes already) — fill series params again
await page.locator('select').first().selectOption({ value: String(item.id) });
await page.waitForTimeout(300);
await page.locator('input[type="number"]').nth(0).fill('120');
if (await page.locator('select').nth(1).count()) {
  await page.locator('select').nth(1).selectOption('gross');
}
if (await page.locator('input[type="number"]').nth(1).count()) {
  await page.locator('input[type="number"]').nth(1).fill('5');
}
await page.setInputFiles('input[type="file"]', FIXTURE);
await page.waitForTimeout(400);
await page.getByRole('button', { name: /Dalej — walidacja/i }).click();
await page.waitForSelector('text=Sprzedażowe', { timeout: 60000 });
await page.screenshot({ path: `${ASSET_DIR}/03-reimport.png`, fullPage: true });

// Resolve via API for deterministic commit (exclude unresolved)
let batches = await fetch(`${API}/invoice-batches`, {
  headers: { Authorization: `Bearer ${token}` },
}).then((r) => r.json());
let draft = (batches || []).find((b) => b.status === 'draft' || b.status === 'ready');
assert(draft, 'brak draft po reimport');
let batch = await fetch(`${API}/invoice-batches/${draft.id}`, {
  headers: { Authorization: `Bearer ${token}` },
}).then((r) => r.json());

assert(!batch.validation_summary?.requires_reimport, 'requires_reimport na świeżej serii');
assert(
  batch.validation_summary?.plan?.contract === 'one_row_one_invoice_one_line',
  'brak kontraktu planu'
);

// Kartoteka dla poprawnego NIP Frączek (checksum OK)
{
  const nip = '7393417426';
  const get = await fetch(`${API}/contractors/by-nip/${nip}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!get.ok) {
    const created = await fetch(`${API}/contractors/`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        nip,
        name: 'Parafia Fraczki E2E',
        city: 'Frączki',
        postal_code: '11-001',
        street: 'ul. Kościelna',
        building_no: '26',
      }),
    });
    assert(created.ok || created.status === 409, `contractor create ${created.status}`);
  }
}

for (const row of batch.rows || []) {
  if (row.status === 'technical' || row.status === 'skipped') continue;
  if (!row.nip) {
    // Jesionowo bez NIP — świadomie pomijamy (kontrakt: popraw arkusz / nie merge)
    await fetch(`${API}/invoice-batches/${batch.id}/rows/${row.id}`, {
      method: 'PATCH',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ included: false }),
    });
    continue;
  }
  await fetch(`${API}/invoice-batches/${batch.id}/rows/${row.id}`, {
    method: 'PATCH',
    headers: {
      Authorization: `Bearer ${token}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      nip: row.nip,
      payment_method: row.payment_method || 'transfer',
      due_date: row.due_date || '2026-12-24',
      included: true,
    }),
  });
}

batch = await fetch(`${API}/invoice-batches/${batch.id}`, {
  headers: { Authorization: `Bearer ${token}` },
}).then((r) => r.json());

for (const row of batch.rows || []) {
  if (row.status === 'potential_duplicate' && row.included) {
    await fetch(`${API}/invoice-batches/${batch.id}/rows/${row.id}/acknowledge-duplicate`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
    });
  } else if (
    row.included &&
    row.status !== 'ready' &&
    row.status !== 'skipped' &&
    row.status !== 'technical'
  ) {
    await fetch(`${API}/invoice-batches/${batch.id}/rows/${row.id}`, {
      method: 'PATCH',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ included: false }),
    });
  }
}

batch = await fetch(`${API}/invoice-batches/${batch.id}`, {
  headers: { Authorization: `Bearer ${token}` },
}).then((r) => r.json());
const readyCount = Number(batch.validation_summary?.counts?.ready || 0);
assert(readyCount >= 1, `ready=${readyCount}`);
assert(batch.validation_summary?.can_commit, `can_commit false: ${JSON.stringify(batch.validation_summary?.commit_block_reasons)}`);

const committedRes = await fetch(`${API}/invoice-batches/${batch.id}/commit`, {
  method: 'POST',
  headers: { Authorization: `Bearer ${token}` },
});
const committedBody = await committedRes.text();
assert(committedRes.ok, `commit ${committedRes.status} ${committedBody}`);
const committed = JSON.parse(committedBody);
assert(committed.status === 'committed', 'not committed');
assert(committed.commit_summary?.ksef_transmissions_initiated === 0, 'KSeF!');
const invCount = Number(committed.commit_summary?.invoice_count || 0);
assert(invCount === readyCount, `invoice_count ${invCount} ≠ ready ${readyCount}`);
console.log('COMMIT_OK', committed.commit_summary);

// Verify one line per invoice via API
for (const invId of committed.commit_summary.invoice_ids || []) {
  const inv = await fetch(`${API}/invoices/${invId}`, {
    headers: { Authorization: `Bearer ${token}` },
  }).then((r) => r.json());
  const items = inv.items || inv.lines || [];
  assert(items.length === 1, `invoice ${invId} items=${items.length}`);
}

await page.screenshot({ path: `${ASSET_DIR}/04-committed.png`, fullPage: true });
assert(errors.length === 0, `JS errors: ${errors.join('; ')}`);
await browser.close();
console.log('E2E_SIMPLIFICATION_PASS');
console.log('ASSETS', ASSET_DIR);
