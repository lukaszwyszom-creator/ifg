/**
 * GWO-IFG-BATCH-INVOICE-IMPORT-0001-HOTFIX-04
 * BEFORE → MERGE → UNMERGE field-level business assertions + buyer identity.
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
const FIXTURE = path.join('/tmp', `ifg_hotfix04_${Date.now()}.xlsx`);
fs.copyFileSync(FIXTURE_SRC, FIXTURE);
fs.appendFileSync(FIXTURE, Buffer.from(`\n<!-- e2e04 ${Date.now()} -->`));

const ASSET_DIR = path.join(
  REPO,
  'docs/reports/assets/gwo-ifg-batch-invoice-import-0001-hotfix-04'
);
fs.mkdirSync(ASSET_DIR, { recursive: true });

const BASE = process.env.IFG_UI_BASE || 'http://127.0.0.1:3012';
const API = process.env.IFG_API_BASE || 'http://127.0.0.1:8000/api/v1';
const USER = process.env.IFG_USER || 'admin';
const PASS = process.env.IFG_PASS || 'admin123';
const NIP = '7393417426';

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

async function ensureContractor(token) {
  const get = await fetch(`${API}/contractors/by-nip/${NIP}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (get.ok) return get.json();
  const create = await fetch(`${API}/contractors/`, {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${token}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      nip: NIP,
      name: 'Parafia Fraczki E2E',
      city: 'Frączki',
      postal_code: '11-001',
      street: 'ul. Kościelna',
      building_no: '26',
    }),
  });
  if (create.ok) return create.json();
  const again = await fetch(`${API}/contractors/by-nip/${NIP}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  assert(again.ok, `contractor ${NIP} unavailable`);
  return again.json();
}

function rowByLocality(batch, loc) {
  return (batch.rows || []).find((r) => r.locality === loc);
}

function snap(row) {
  return {
    nip: row.nip || null,
    name: row.contractor_name || null,
    buyer_id: row.buyer_id || null,
    payment_method: row.payment_method || null,
    due_date: row.due_date || null,
    merge_group_id: row.merge_group_id || null,
  };
}

const executablePath = `${process.env.HOME}/Library/Caches/ms-playwright/chromium-1234/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing`;
const browser = await chromium.launch({
  headless: true,
  executablePath: fs.existsSync(executablePath) ? executablePath : undefined,
});
const page = await browser.newPage();
const errors = [];
page.on('pageerror', (e) => errors.push(e.message));

const token = await apiLogin();
const contractor = await ensureContractor(token);
const expectedName = contractor.name;
assert(expectedName, 'brak nazwy kontrahenta IFG');
assert(!/Marcin/i.test(expectedName), `kartoteka ma podejrzaną nazwę: ${expectedName}`);

const items = await fetch(`${API}/warehouse/items`, {
  headers: { Authorization: `Bearer ${token}` },
}).then((r) => r.json());
const list = Array.isArray(items) ? items : items.items || [];
assert(list.length, 'brak towarów');
const item = list.find((x) => Number(x.vat_rate) === 5) || list[0];

await page.goto(`${BASE}/ui/login`, { waitUntil: 'networkidle' });
await page.locator('input').nth(0).fill(USER);
await page.locator('input[type="password"]').fill(PASS);
await page.getByRole('button', { name: /Zaloguj/i }).click();
await page.waitForTimeout(1000);
await page.goto(`${BASE}/ui/`, { waitUntil: 'networkidle' });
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

const createRespPromise = page.waitForResponse(
  (r) =>
    r.url().includes('/invoice-batches') &&
    r.request().method() === 'POST' &&
    !r.url().includes('inspect'),
  { timeout: 120000 }
);
await page.getByRole('button', { name: /Dalej — walidacja/i }).click();
const createResp = await createRespPromise;
assert(createResp.ok(), `create ${createResp.status()}`);
const created = await createResp.json();
const batchId = created.id;

await page.waitForSelector('text=Sprzedażowe');
await page.screenshot({ path: `${ASSET_DIR}/01-before-merge.png`, fullPage: true });

let batch = await fetch(`${API}/invoice-batches/${batchId}`, {
  headers: { Authorization: `Bearer ${token}` },
}).then((r) => r.json());

const jesBefore = snap(rowByLocality(batch, 'Jesionowo'));
const fraBefore = snap(rowByLocality(batch, 'Frączki'));
console.log('BEFORE', { jesBefore, fraBefore });
assert(!jesBefore.nip, 'Jesionowo BEFORE powinno być bez NIP');
assert(fraBefore.nip === NIP || !fraBefore.nip, 'Frączki NIP unexpected');

// Manual edit before merge — must survive unmerge
await fetch(`${API}/invoice-batches/${batchId}/rows/${rowByLocality(batch, 'Jesionowo').id}`, {
  method: 'PATCH',
  headers: {
    Authorization: `Bearer ${token}`,
    'Content-Type': 'application/json',
  },
  body: JSON.stringify({
    payment_method: 'transfer',
    due_date: '2026-12-24',
  }),
});
batch = await fetch(`${API}/invoice-batches/${batchId}`, {
  headers: { Authorization: `Bearer ${token}` },
}).then((r) => r.json());
const jesEdited = snap(rowByLocality(batch, 'Jesionowo'));
assert(jesEdited.payment_method === 'transfer', 'ręczny przelew Jesionowo');
assert(jesEdited.due_date === '2026-12-24', 'ręczny termin Jesionowo');

async function checkRow(text) {
  const rows = page.locator('table tbody tr');
  const n = await rows.count();
  for (let i = 0; i < n; i++) {
    const row = rows.nth(i);
    const t = await row.innerText();
    const vals = await row.locator('input').evaluateAll((nodes) =>
      nodes.map((x) => x.value || '').join(' ')
    );
    if (`${t} ${vals}`.includes(text)) {
      const cb = row.locator('input[type="checkbox"]');
      if (await cb.count()) await cb.check();
      return true;
    }
  }
  return false;
}

assert(await checkRow('Jesionowo'), 'select Jesionowo');
assert(await checkRow('Frączki'), 'select Frączki');
await page.getByRole('button', { name: /Połącz zaznaczone/i }).click();
await page.waitForSelector('text=Uzgodnienie wspólnej faktury');
const dlg = page.getByRole('dialog', { name: /Uzgodnienie połączenia rekordów/i });
await dlg.locator('input').nth(0).fill(NIP);
await dlg.locator('input').nth(0).blur();
await page.waitForTimeout(1000);
await dlg.locator('select').selectOption('transfer');
await dlg.locator('input[type="date"]').fill('2026-12-24');
await dlg.getByRole('button', { name: /Zatwierdź połączenie/i }).click();
await page.waitForTimeout(1500);
await page.screenshot({ path: `${ASSET_DIR}/02-after-merge.png`, fullPage: true });

batch = await fetch(`${API}/invoice-batches/${batchId}`, {
  headers: { Authorization: `Bearer ${token}` },
}).then((r) => r.json());
const jesMerge = snap(rowByLocality(batch, 'Jesionowo'));
const fraMerge = snap(rowByLocality(batch, 'Frączki'));
console.log('MERGE', { jesMerge, fraMerge, expectedName });
assert(jesMerge.merge_group_id && jesMerge.merge_group_id === fraMerge.merge_group_id, 'brak grupy');
assert(jesMerge.nip === NIP && fraMerge.nip === NIP, 'NIP nieujednolicony');
assert(jesMerge.payment_method === 'transfer' && fraMerge.payment_method === 'transfer', 'płatność');
assert(jesMerge.due_date === '2026-12-24' && fraMerge.due_date === '2026-12-24', 'termin');
assert(jesMerge.name === expectedName, `Jesionowo name="${jesMerge.name}" ≠ "${expectedName}"`);
assert(fraMerge.name === expectedName, `Frączki name="${fraMerge.name}" ≠ "${expectedName}"`);
assert(!/Marcin/i.test(jesMerge.name || ''), 'nazwa Marcina po merge');
assert(jesMerge.buyer_id && jesMerge.buyer_id === fraMerge.buyer_id, 'buyer_id grupy');
assert(
  String(jesMerge.buyer_id) === String(contractor.id),
  `buyer_id ${jesMerge.buyer_id} ≠ kartoteka ${contractor.id}`
);

const uiText = await page.locator('body').innerText();
assert(/Wspólna faktura|Rozłącz/i.test(uiText), 'brak oznaczenia grupy w UI');
assert(!/Świętego Marcina/i.test(uiText), 'UI nadal pokazuje Marcina');

// UNMERGE
await page.getByRole('button', { name: /^Rozłącz$/i }).first().click();
await page.waitForTimeout(1500);
await page.screenshot({ path: `${ASSET_DIR}/03-after-unmerge.png`, fullPage: true });

batch = await fetch(`${API}/invoice-batches/${batchId}`, {
  headers: { Authorization: `Bearer ${token}` },
}).then((r) => r.json());
const jesUn = snap(rowByLocality(batch, 'Jesionowo'));
const fraUn = snap(rowByLocality(batch, 'Frączki'));
console.log('UNMERGE', { jesUn, fraUn });
assert(!jesUn.merge_group_id && !fraUn.merge_group_id, 'grupa po Rozłącz');
assert(!jesUn.nip, `Jesionowo NIP po unmerge: ${jesUn.nip}`);
assert(jesUn.name === jesBefore.name || jesUn.name === jesEdited.name, `Jesionowo name: ${jesUn.name}`);
assert(jesUn.payment_method === jesEdited.payment_method, 'Jesionowo payment restored');
assert(jesUn.due_date === jesEdited.due_date, 'Jesionowo due restored');
assert(fraUn.nip === fraBefore.nip, `Frączki NIP: ${fraUn.nip}`);
assert(fraUn.payment_method === fraBefore.payment_method, `Frączki payment: ${fraUn.payment_method}`);
assert(fraUn.due_date === fraBefore.due_date, `Frączki due: ${fraUn.due_date} ≠ ${fraBefore.due_date}`);
assert(String(fraUn.buyer_id || '') === String(fraBefore.buyer_id || ''), 'Frączki buyer_id');

// Re-merge + resolve + commit guard
assert(await checkRow('Jesionowo'), 'reselect Jesionowo');
assert(await checkRow('Frączki'), 'reselect Frączki');
await page.getByRole('button', { name: /Połącz zaznaczone/i }).click();
await page.waitForSelector('text=Uzgodnienie wspólnej faktury');
{
  const d = page.getByRole('dialog', { name: /Uzgodnienie połączenia rekordów/i });
  await d.locator('input').nth(0).fill(NIP);
  await d.locator('input').nth(0).blur();
  await page.waitForTimeout(800);
  await d.locator('select').selectOption('transfer');
  await d.locator('input[type="date"]').fill('2026-12-24');
  await d.getByRole('button', { name: /Zatwierdź połączenie/i }).click();
}
await page.waitForTimeout(1200);

batch = await fetch(`${API}/invoice-batches/${batchId}`, {
  headers: { Authorization: `Bearer ${token}` },
}).then((r) => r.json());
for (const row of batch.rows || []) {
  if (!row.included || row.status === 'skipped' || row.status === 'technical') continue;
  if (row.status === 'potential_duplicate') {
    await fetch(`${API}/invoice-batches/${batchId}/rows/${row.id}/acknowledge-duplicate`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
    });
  } else if (row.status !== 'ready' && !row.merge_group_id) {
    await fetch(`${API}/invoice-batches/${batchId}/rows/${row.id}`, {
      method: 'PATCH',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ included: false }),
    });
  }
}
batch = await fetch(`${API}/invoice-batches/${batchId}`, {
  headers: { Authorization: `Bearer ${token}` },
}).then((r) => r.json());
for (const row of batch.rows || []) {
  if (row.merge_group_id && row.status === 'potential_duplicate') {
    await fetch(`${API}/invoice-batches/${batchId}/rows/${row.id}/acknowledge-duplicate`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
    });
    break; // group ack
  }
}
batch = await fetch(`${API}/invoice-batches/${batchId}`, {
  headers: { Authorization: `Bearer ${token}` },
}).then((r) => r.json());
assert(batch.validation_summary?.counts?.partition_ok !== false, 'partition');
assert(
  Number(batch.validation_summary?.counts?.accounted) ===
    Number(batch.validation_summary?.counts?.total),
  'accounted≠total'
);

const blocked = await fetch(`${API}/invoice-batches/${batchId}/commit`, {
  method: 'POST',
  headers: { Authorization: `Bearer ${token}` },
});
const blockedBody = await blocked.text();
if (!batch.validation_summary?.can_commit) {
  assert(blocked.status === 422, `oczekiwano 422, jest ${blocked.status} ${blockedBody}`);
  console.log('COMMIT_BLOCKED_OK', blocked.status);
} else {
  // Izolowany commit tylko gdy can_commit — lokalna baza testowa
  assert(blocked.ok, `commit ${blocked.status} ${blockedBody}`);
  const committed = JSON.parse(blockedBody);
  assert(committed.status === 'committed', 'not committed');
  assert(committed.commit_summary?.ksef_transmissions_initiated === 0, 'KSeF!');
  assert(Number(committed.commit_summary?.invoice_count) >= 1, 'brak FV');
  console.log('COMMIT_OK', committed.commit_summary);
}

await page.screenshot({ path: `${ASSET_DIR}/04-final.png`, fullPage: true });
assert(errors.length === 0, `JS errors: ${errors.join('; ')}`);
await browser.close();
console.log('E2E_HOTFIX04_PASS');
console.log('ASSETS', ASSET_DIR);
