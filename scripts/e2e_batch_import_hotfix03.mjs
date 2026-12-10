/**
 * GWO-IFG-BATCH-INVOICE-IMPORT-0001-HOTFIX-03
 * Playwright E2E with business-value assertions (not just DOM presence).
 */
import { createRequire } from 'module';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(__dirname, '..');
const requireFromFrontend = createRequire(
  path.join(REPO, 'frontend-react/package.json')
);
const { chromium } = requireFromFrontend('playwright-core');
const FIXTURE_SRC = path.join(
  REPO,
  'tests/fixtures/batch_import/synthetic_jesionowo_fraczki.xlsx'
);
// Unikalny SHA na każde uruchomienie — unikamy wznowienia starego draftu po hash.
const FIXTURE = path.join('/tmp', `ifg_hotfix03_${Date.now()}.xlsx`);
fs.copyFileSync(FIXTURE_SRC, FIXTURE);
fs.appendFileSync(FIXTURE, Buffer.from(`\n<!-- e2e ${Date.now()} -->`));
const ASSET_DIR = path.join(
  REPO,
  'docs/reports/assets/gwo-ifg-batch-invoice-import-0001-hotfix-03'
);
const BASE = process.env.IFG_UI_BASE || 'http://127.0.0.1:3012';
const API = process.env.IFG_API_BASE || 'http://127.0.0.1:8000/api/v1';
const USER = process.env.IFG_USER || 'admin';
const PASS = process.env.IFG_PASS || 'admin123';

fs.mkdirSync(ASSET_DIR, { recursive: true });

function assert(cond, msg) {
  if (!cond) throw new Error(`ASSERT: ${msg}`);
}

async function apiLogin() {
  const r = await fetch(`${API}/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username: USER, password: PASS }),
  });
  assert(r.ok, `login HTTP ${r.status}`);
  const j = await r.json();
  return j.access_token;
}

async function ensureContractor(token, nip, name) {
  const get = await fetch(`${API}/contractors/by-nip/${nip}`, {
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
      nip,
      name,
      city: 'Testowo',
      postal_code: '00-001',
      street: 'ul. Test',
      building_no: '1',
    }),
  });
  if (create.ok) return create.json();
  if (create.status === 409) {
    const again = await fetch(`${API}/contractors/by-nip/${nip}`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (again.ok) return again.json();
  }
  console.log('WARN ensureContractor', nip, create.status, await create.text());
  return null;
}

async function listWarehouseItems(token) {
  const r = await fetch(`${API}/warehouse/items`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  assert(r.ok, `warehouse items ${r.status}`);
  const j = await r.json();
  return Array.isArray(j) ? j : j.items || [];
}

const executablePath = `${process.env.HOME}/Library/Caches/ms-playwright/chromium-1234/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing`;
const browser = await chromium.launch({
  headless: true,
  executablePath: fs.existsSync(executablePath) ? executablePath : undefined,
});
const page = await browser.newPage();
const errors = [];
page.on('pageerror', (err) => errors.push(err.message));

const token = await apiLogin();
await ensureContractor(token, '7393417426', 'Parafia Fraczki IFG');
await ensureContractor(token, '5250000002', 'Parafia B');
await ensureContractor(token, '5250000003', 'Parafia C');
await ensureContractor(token, '5250000004', 'Parafia D');
const items = await listWarehouseItems(token);
assert(items.length > 0, 'brak towarów w kartotece');
const item = items.find((x) => Number(x.vat_rate) === 5) || items[0];

// --- Login UI ---
await page.goto(`${BASE}/ui/login`, { waitUntil: 'networkidle' });
await page.locator('input').nth(0).fill(USER);
await page.locator('input[type="password"]').fill(PASS);
await page.getByRole('button', { name: /Zaloguj/i }).click();
await page.waitForTimeout(1200);

await page.goto(`${BASE}/ui/`, { waitUntil: 'networkidle' });
await page.waitForTimeout(800);
await page.getByRole('button', { name: /Faktury seryjne/i }).click();
await page.waitForSelector('text=Faktury seryjne');
await page.screenshot({ path: `${ASSET_DIR}/01-wizard-open.png`, fullPage: true });

// Select item + wymuś cenę brutto 120 (zgodną z arkuszem syntetycznym)
await page.locator('select').first().selectOption({ value: String(item.id) });
await page.waitForTimeout(400);
await page.locator('input[type="number"]').nth(0).fill('120'); // cena
const modeSelect = page.locator('select').nth(1);
if (await modeSelect.count()) {
  await modeSelect.selectOption('gross');
}
const vatInput = page.locator('input[type="number"]').nth(1);
if (await vatInput.count()) {
  await vatInput.fill('5');
}
await page.waitForTimeout(200);

// Upload file
await page.setInputFiles('input[type="file"]', FIXTURE);
await page.waitForTimeout(800);
const createRespPromise = page.waitForResponse(
  (r) => r.url().includes('/invoice-batches') && r.request().method() === 'POST' && !r.url().includes('inspect'),
  { timeout: 120000 }
);
await page.getByRole('button', { name: /Dalej — walidacja/i }).click();
const createResp = await createRespPromise;
assert(createResp.ok(), `create batch HTTP ${createResp.status()}`);
const createdBatch = await createResp.json();
const batchId = createdBatch.id;
assert(batchId, 'brak id serii po imporcie');
console.log('CREATED_BATCH', createdBatch.public_id, batchId);
await page.waitForSelector('text=Sprzedażowe', { timeout: 120000 });
await page.waitForTimeout(1000);
await page.screenshot({ path: `${ASSET_DIR}/02-after-import.png`, fullPage: true });

// Read counter tiles from UI text
const bodyText = await page.locator('body').innerText();
const salesMatch = bodyText.match(/Sprzedażowe\s+(\d+)/);
const readyMatch = bodyText.match(/Gotowe\s+(\d+)/);
const fixMatch = bodyText.match(/Do poprawy\s+(\d+)/);
const noInvMatch = bodyText.match(/Bez faktury\s+(\d+)/);
const exclMatch = bodyText.match(/Wykluczone\s+(\d+)/);
assert(salesMatch, 'brak licznika Sprzedażowe');
const sales = Number(salesMatch[1]);
const ready = Number(readyMatch?.[1] || 0);
const toFix = Number(fixMatch?.[1] || 0);
const noInv = Number(noInvMatch?.[1] || 0);
const excl = Number(exclMatch?.[1] || 0);
console.log('COUNTERS', { sales, ready, toFix, noInv, excl });
assert(sales === ready + toFix + noInv + excl, `partition ${sales} != ${ready}+${toFix}+${noInv}+${excl}`);
assert(toFix >= 1, 'oczekiwano ≥1 do poprawy (Jesionowo bez NIP)');
const inputValues = await page.locator('table tbody input').evaluateAll((nodes) =>
  nodes.map((n) => n.value || '')
);
const tableBlob = `${bodyText}\n${inputValues.join('\n')}`;
assert(tableBlob.includes('Jesionowo'), 'brak Jesionowo w tabeli/inputach');
assert(tableBlob.includes('Frączki'), 'brak Frączek w tabeli/inputach');

// Select Jesionowo + Frączki checkboxes (first two sales rows typically)
const checkboxes = page.locator('table tbody tr input[type="checkbox"]');
const cbCount = await checkboxes.count();
assert(cbCount >= 2, `za mało checkboxów: ${cbCount}`);
// Find rows by locality text
async function checkRowContaining(text) {
  const rows = page.locator('table tbody tr');
  const n = await rows.count();
  for (let i = 0; i < n; i++) {
    const row = rows.nth(i);
    const t = await row.innerText();
    const vals = await row.locator('input').evaluateAll((nodes) =>
      nodes.map((n) => n.value || '').join(' ')
    );
    if (`${t} ${vals}`.includes(text)) {
      const cb = row.locator('input[type="checkbox"]');
      if (await cb.count()) await cb.check();
      return true;
    }
  }
  return false;
}
assert(await checkRowContaining('Jesionowo'), 'nie zaznaczono Jesionowo');
assert(await checkRowContaining('Frączki'), 'nie zaznaczono Frączek');
await page.screenshot({ path: `${ASSET_DIR}/03-selected-for-merge.png`, fullPage: true });

await page.getByRole('button', { name: /Połącz zaznaczone/i }).click();
await page.waitForSelector('text=Uzgodnienie wspólnej faktury');
await page.screenshot({ path: `${ASSET_DIR}/04-merge-dialog.png`, fullPage: true });

const mergeDlg = page.getByRole('dialog', { name: /Uzgodnienie połączenia rekordów/i });
// NIP from Frączki — lookup should set IFG name (not Jesionowo parish name alone)
const nipInput = mergeDlg.locator('input.nipInput, input').filter({ hasNot: page.locator('[type=checkbox]') }).first();
await mergeDlg.locator('input').nth(0).fill('7393417426');
await mergeDlg.locator('input').nth(0).blur();
await page.waitForTimeout(1200);
const dialogText = await mergeDlg.innerText();
assert(
  /HOTFIX02|Fraczki|Frączki|IFG|Parafia/i.test(dialogText),
  'dialog nie pokazuje rozpoznanego kontrahenta IFG'
);

// payment + due
await mergeDlg.locator('select').selectOption('transfer');
await mergeDlg.locator('input[type="date"]').fill('2026-12-24');
await mergeDlg.getByRole('button', { name: /Zatwierdź połączenie/i }).click();
await page.waitForTimeout(2000);
await page.screenshot({ path: `${ASSET_DIR}/05-after-merge.png`, fullPage: true });

const afterMerge = await page.locator('body').innerText();
assert(/Wspólna faktura|Rozłącz/i.test(afterMerge), 'brak oznaczenia grupy / Rozłącz');
assert(/7393417426/.test(afterMerge), 'po merge brak wspólnego NIP w UI');

// Verify backend canonical state for THIS import
const batch = await fetch(`${API}/invoice-batches/${batchId}`, {
  headers: { Authorization: `Bearer ${token}` },
}).then((r) => r.json());
const counts = batch.validation_summary?.counts || {};
assert(counts.partition_ok !== false, 'partition_ok false');
assert(
  Number(counts.accounted) === Number(counts.total),
  `accounted ${counts.accounted} != total ${counts.total}`
);
const mergedRows = (batch.rows || []).filter((r) => r.merge_group_id);
assert(mergedRows.length === 2, `merge group size ${mergedRows.length}`);
assert(mergedRows.every((r) => r.nip === '7393417426'), 'NIP nieujednolicony');
assert(
  mergedRows.every((r) => r.payment_method === 'transfer'),
  'payment nieujednolicony'
);
assert(
  mergedRows.every((r) => r.due_date === '2026-12-24'),
  'termin nieujednolicony'
);
assert(
  new Set(mergedRows.map((r) => r.contractor_name)).size === 1,
  'nazwy nabywców różne po merge'
);
assert(
  !mergedRows.some((r) => /św\. Jana/i.test(r.contractor_name || '')),
  'nazwa Jesionowo wciąż na wspólnym nabywcy'
);
console.log('MERGE_BACKEND_OK', {
  invoice_count: batch.validation_summary?.invoice_count,
  line_count: batch.validation_summary?.totals?.line_count,
  group: batch.validation_summary?.plan?.merge_groups?.[0],
});

// Unmerge via UI
await page.getByRole('button', { name: /^Rozłącz$/i }).first().click();
await page.waitForTimeout(1500);
await page.screenshot({ path: `${ASSET_DIR}/06-after-unmerge.png`, fullPage: true });
const afterUn = await fetch(`${API}/invoice-batches/${batchId}`, {
  headers: { Authorization: `Bearer ${token}` },
}).then((r) => r.json());
assert(
  (afterUn.rows || []).filter((r) => r.merge_group_id).length === 0,
  'po Rozłącz nadal merge_group'
);

// Re-merge
assert(await checkRowContaining('Jesionowo'), 'reselect Jesionowo');
assert(await checkRowContaining('Frączki'), 'reselect Frączki');
await page.getByRole('button', { name: /Połącz zaznaczone/i }).click();
await page.waitForSelector('text=Uzgodnienie wspólnej faktury');
{
  const dlg = page.getByRole('dialog', { name: /Uzgodnienie połączenia rekordów/i });
  await dlg.locator('input').nth(0).fill('7393417426');
  await dlg.locator('input').nth(0).blur();
  await page.waitForTimeout(800);
  await dlg.locator('select').selectOption('transfer');
  await dlg.locator('input[type="date"]').fill('2026-12-24');
  await dlg.getByRole('button', { name: /Zatwierdź połączenie/i }).click();
}
await page.waitForTimeout(1500);

// Exclude unresolved if any remain, acknowledge duplicates
async function refreshBatchState() {
  return fetch(`${API}/invoice-batches/${batchId}`, {
    headers: { Authorization: `Bearer ${token}` },
  }).then((r) => r.json());
}

async function resolveAllForCommit() {
  let cur = await refreshBatchState();
  console.log(
    'RESOLVE_START',
    (cur.rows || []).map((r) => ({
      loc: r.locality,
      st: r.status,
      inc: r.included,
      mg: !!r.merge_group_id,
      nip: r.nip,
      pay: r.payment_method,
      due: r.due_date,
      msgs: r.validation_messages,
    }))
  );
  for (let pass = 0; pass < 6; pass++) {
    let changed = false;
    for (const row of cur.rows || []) {
      if (row.status === 'technical' || row.status === 'skipped') continue;
      if (!row.included) continue;
      if (row.status === 'ready') continue;
      if (row.status === 'potential_duplicate') {
        const r = await fetch(
          `${API}/invoice-batches/${batchId}/rows/${row.id}/acknowledge-duplicate`,
          { method: 'POST', headers: { Authorization: `Bearer ${token}` } }
        );
        assert(r.ok, `ack dup ${row.locality} ${r.status}`);
        changed = true;
        continue;
      }
      // Rekordy w grupie merge — napraw; przy trwałej rozbieżności kwot świadomie wyklucz tylko poza grupą
      if (row.merge_group_id) {
        if (row.status === 'amount_mismatch') {
          // Zaakceptuj kwotę IFG poprzez wyrównanie excel_gross nie jest dostępne —
          // wykluczenie całej grupy uniemożliwi test commit; zamiast tego fail jasny.
          throw new Error(
            `MERGE amount_mismatch ${row.locality}: ${(row.validation_messages || []).join(' | ')} ` +
              '(ustaw cenę serii = 120 brutto przed importem)'
          );
        }
        const r = await fetch(`${API}/invoice-batches/${batchId}/rows/${row.id}`, {
          method: 'PATCH',
          headers: {
            Authorization: `Bearer ${token}`,
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            nip: row.nip || '7393417426',
            payment_method: row.payment_method || 'transfer',
            due_date: row.due_date || '2026-12-24',
          }),
        });
        assert(r.ok, `fix merge row ${row.locality} ${r.status}`);
        changed = true;
        continue;
      }
      // Pozostałe nierozwiązane — świadome wykluczenie
      const r = await fetch(`${API}/invoice-batches/${batchId}/rows/${row.id}`, {
        method: 'PATCH',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ included: false }),
      });
      assert(r.ok, `exclude ${row.locality} ${r.status}`);
      changed = true;
    }
    cur = await refreshBatchState();
    if (cur.validation_summary?.can_commit) return cur;
    if (!changed) break;
  }
  return cur;
}

let finalBatch = await resolveAllForCommit();
console.log('PRE_COMMIT_SUMMARY', finalBatch.validation_summary);

// Block path: corrupt one ready row and attempt API bypass
const readyRow = (finalBatch.rows || []).find(
  (r) => r.status === 'ready' && r.included && !r.merge_group_id
);
if (readyRow) {
  await fetch(`${API}/invoice-batches/${batchId}/rows/${readyRow.id}`, {
    method: 'PATCH',
    headers: {
      Authorization: `Bearer ${token}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ payment_method: null, due_date: null }),
  });
  const blocked = await fetch(`${API}/invoice-batches/${batchId}/commit`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${token}` },
  });
  assert(blocked.status === 422, `oczekiwano 422 bypass, jest ${blocked.status}`);
  console.log('COMMIT_BYPASS_BLOCKED', blocked.status);
  await fetch(`${API}/invoice-batches/${batchId}/rows/${readyRow.id}`, {
    method: 'PATCH',
    headers: {
      Authorization: `Bearer ${token}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ included: false }),
  });
}

finalBatch = await resolveAllForCommit();
assert(finalBatch.validation_summary?.can_commit === true, `can_commit false: ${JSON.stringify(finalBatch.validation_summary?.commit_block_reasons)}`);
assert(Number(finalBatch.validation_summary?.invoice_count) >= 1, 'plan faktur pusty');

const commitResp = await fetch(`${API}/invoice-batches/${batchId}/commit`, {
  method: 'POST',
  headers: { Authorization: `Bearer ${token}` },
});
const commitBodyText = await commitResp.text();
assert(commitResp.ok, `commit failed ${commitResp.status} ${commitBodyText}`);
const committed = JSON.parse(commitBodyText);
assert(committed.status === 'committed', `status=${committed.status}`);
assert(Number(committed.commit_summary?.invoice_count) >= 1, 'brak faktur po commit');
assert(committed.commit_summary?.ksef_transmissions_initiated === 0, 'KSeF initiated!');
console.log('COMMIT_OK', committed.commit_summary);

// Verify saved invoices have Jesionowo/Frączki line names when merged group committed
const invIds = committed.commit_summary?.invoice_ids || [];
assert(invIds.length >= 1, 'brak invoice_ids');
assert(Number(committed.validation_summary?.totals?.gross) === 2400 || Number(committed.validation_summary?.totals?.gross) === 2400.0, 'brutto serii ≠ 2400');
assert(Number(committed.validation_summary?.totals?.line_count) === 2, 'pozycje ≠ 2');
assert(Number(committed.validation_summary?.invoice_count) === 1, 'faktury ≠ 1');

await page.screenshot({ path: `${ASSET_DIR}/07-committed.png`, fullPage: true });

assert(errors.length === 0, `JS errors: ${errors.join('; ')}`);
await browser.close();
console.log('E2E_HOTFIX03_PASS');
console.log('ASSETS', ASSET_DIR);
