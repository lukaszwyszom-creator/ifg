/**
 * GWO-IFG-BATCH-INVOICE-IMPORT-0001-FINAL-UX
 * Presentation-only: sticky contractor ellipsis + opaque frozen cols.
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
const FIXTURE = path.join('/tmp', `ifg_final_ux_${Date.now()}.xlsx`);
fs.copyFileSync(FIXTURE_SRC, FIXTURE);
fs.appendFileSync(FIXTURE, Buffer.from(`\n<!-- finalux ${Date.now()} -->`));

const ASSET_DIR = path.join(
  REPO,
  'docs/reports/assets/gwo-ifg-batch-invoice-import-0001-final-ux'
);
fs.mkdirSync(ASSET_DIR, { recursive: true });

const BASE = process.env.IFG_UI_BASE || 'http://127.0.0.1:3012/ui';
const API = process.env.IFG_API_BASE || 'http://127.0.0.1:8000/api/v1';
const USER = process.env.IFG_USER || 'admin';
const PASS = process.env.IFG_PASS || 'admin123';

function assert(cond, msg) {
  if (!cond) throw new Error(`ASSERT: ${msg}`);
}

const token = await fetch(`${API}/auth/login`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ username: USER, password: PASS }),
}).then(async (r) => {
  assert(r.ok, `login ${r.status}`);
  return (await r.json()).access_token;
});

const items = await fetch(`${API}/warehouse/items`, {
  headers: { Authorization: `Bearer ${token}` },
}).then((r) => r.json());
const list = Array.isArray(items) ? items : items.items || [];
const item = list.find((x) => Number(x.vat_rate) === 5) || list[0];
assert(item, 'brak towaru');

const executablePath = `${process.env.HOME}/Library/Caches/ms-playwright/chromium-1234/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing`;
const browser = await chromium.launch({
  headless: true,
  executablePath: fs.existsSync(executablePath) ? executablePath : undefined,
});
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });

await page.goto(`${BASE}/login`, { waitUntil: 'networkidle' });
await page.locator('input').nth(0).fill(USER);
await page.locator('input[type="password"]').fill(PASS);
await page.getByRole('button', { name: /Zaloguj/i }).click();
await page.waitForTimeout(900);
await page.goto(`${BASE}/`, { waitUntil: 'networkidle' });
await page.getByRole('button', { name: /Faktury seryjne/i }).click();
await page.waitForSelector('text=Faktury seryjne');
await page.locator('select').first().selectOption({ value: String(item.id) });
await page.waitForTimeout(250);
await page.locator('input[type="number"]').nth(0).fill('120');
if (await page.locator('select').nth(1).count()) {
  await page.locator('select').nth(1).selectOption('gross');
}
if (await page.locator('input[type="number"]').nth(1).count()) {
  await page.locator('input[type="number"]').nth(1).fill('5');
}
await page.setInputFiles('input[type="file"]', FIXTURE);
await page.getByRole('button', { name: /Dalej — walidacja/i }).click();
await page.waitForSelector('text=Sprzedażowe', { timeout: 60000 });

const metrics = await page.evaluate(() => {
  const table = document.querySelector('table');
  const sticky = table?.querySelector('tbody td[class*="stickyCol3"], tbody td[class*="colContractor"]');
  const label = sticky?.querySelector('strong, input');
  const status = table?.querySelector('tbody td[class*="colStatus"]');
  if (!sticky || !label) {
    return {
      ok: false,
      reason: 'missing sticky contractor cell',
      classes: sticky?.className || null,
      tableRows: table?.querySelectorAll('tbody tr').length || 0,
    };
  }
  const cs = getComputedStyle(sticky);
  const ss = getComputedStyle(label);
  const st = status ? getComputedStyle(status.querySelector('[class*="statusMsgs"]') || status) : null;
  const rect = sticky.getBoundingClientRect();
  const next = sticky.nextElementSibling?.getBoundingClientRect();
  const bg = cs.backgroundColor || '';
  const alphaMatch = bg.match(/rgba\([^,]+,[^,]+,[^,]+,\s*([0-9.]+)\)/);
  const opaque = !alphaMatch || Number(alphaMatch[1]) >= 0.99;
  return {
    ok: true,
    stickyOverflow: cs.overflow,
    stickyBg: bg,
    stickyOpaque: opaque,
    stickyWidth: Math.round(rect.width),
    stickyMaxWidth: cs.maxWidth,
    labelEllipsis: ss.textOverflow,
    labelOverflow: ss.overflow,
    labelWhiteSpace: ss.whiteSpace,
    statusTitle: status?.getAttribute('title') || '',
    statusCursor: st?.cursor || '',
    overlapsNext:
      next && rect.right > next.left + 1
        ? { stickyRight: rect.right, nextLeft: next.left }
        : null,
  };
});

assert(metrics.ok, metrics.reason || JSON.stringify(metrics));
assert(metrics.labelEllipsis === 'ellipsis', `ellipsis=${metrics.labelEllipsis}`);
assert(
  metrics.labelOverflow === 'hidden' || metrics.labelOverflow === 'clip',
  `overflow=${metrics.labelOverflow}`
);
assert(!metrics.overlapsNext, `sticky overlaps next: ${JSON.stringify(metrics.overlapsNext)}`);
assert(metrics.stickyOpaque, `bg not opaque: ${metrics.stickyBg}`);
assert(metrics.stickyWidth <= 200, `sticky too wide: ${metrics.stickyWidth}`);

await page.screenshot({ path: `${ASSET_DIR}/01-validation-table.png`, fullPage: true });
console.log('FINAL_UX_METRICS', metrics);
await browser.close();
console.log('E2E_FINAL_UX_PASS');
console.log('ASSETS', ASSET_DIR);
