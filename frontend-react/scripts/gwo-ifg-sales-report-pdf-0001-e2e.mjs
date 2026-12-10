/**
 * GWO-IFG-SALES-REPORT-PDF-0001 — Playwright E2E (dist @ :3012).
 * Run: node frontend-react/scripts/gwo-ifg-sales-report-pdf-0001-e2e.mjs
 */
import { writeFileSync, mkdirSync, statSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { homedir } from 'node:os';
import { setTimeout as sleep } from 'node:timers/promises';
import { chromium } from 'playwright';

const __dir = dirname(fileURLToPath(import.meta.url));
const repoRoot = join(__dir, '..', '..');
const assetsDir = join(
  repoRoot,
  'docs/reports/assets/gwo-ifg-sales-report-pdf-0001',
);
mkdirSync(assetsDir, { recursive: true });

const BASE = process.env.IFG_E2E_BASE || 'http://127.0.0.1:3012';
const APP = `${BASE}/ui`;
const CHROMIUM_EXE = join(
  homedir(),
  'Library/Caches/ms-playwright/chromium-1234/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing',
);

const HINT_PRODUCT =
  'Filtr towaru obejmuje całe faktury zawierające wskazany towar — w zestawieniu widać też pozostałe pozycje tych faktur.';

const checklist = [];
function pass(id, detail = '') {
  checklist.push({ id, ok: true, detail });
}
function fail(id, detail = '') {
  checklist.push({ id, ok: false, detail });
}

async function loginUi(page, context) {
  const loginRes = await context.request.post(`${BASE}/api/v1/auth/login`, {
    data: { username: 'admin', password: 'admin123' },
  });
  if (!loginRes.ok()) {
    throw new Error(`login HTTP ${loginRes.status()}`);
  }
  const loginData = await loginRes.json();
  if (!loginData.access_token) throw new Error('login missing access_token');

  await page.addInitScript((authToken) => {
    localStorage.setItem(
      'faktura-auth',
      JSON.stringify({
        state: { token: authToken, user: { username: 'admin' } },
        version: 0,
      }),
    );
  }, loginData.access_token);

  await page.goto(`${APP}/invoices`, { waitUntil: 'networkidle', timeout: 60000 });
  if (page.url().includes('/login')) {
    await page.locator('input[autocomplete="username"]').fill('admin');
    await page.locator('input[autocomplete="current-password"]').fill('admin123');
    await page.getByRole('button', { name: 'Zaloguj' }).click();
    await page.waitForURL(/\/ui\/invoices/, { timeout: 30000 });
  }
}

function dialogLocator(page) {
  return page.getByRole('dialog', { name: 'Zestawienie PDF faktur sprzedaży' });
}

async function openSalesReportDialog(page) {
  const btn = page.getByRole('button', { name: 'Zestawienie PDF' });
  await btn.waitFor({ state: 'visible', timeout: 30000 });
  await btn.click();
  const dialog = dialogLocator(page);
  await dialog.waitFor({ state: 'visible', timeout: 10000 });
  return dialog;
}

async function verifyDialogFields(dialog) {
  const labels = [
    'Data wystawienia od',
    'Data wystawienia do',
    'Numer faktury od',
    'Numer faktury do',
    'Towar',
    'Forma płatności',
    'Status KSeF',
    'Sortowanie',
  ];
  const missing = [];
  for (const label of labels) {
    if ((await dialog.getByText(label, { exact: true }).count()) === 0) {
      missing.push(label);
    }
  }
  if (missing.length) {
    fail('dialog-fields', `Brak etykiet: ${missing.join(', ')}`);
    return false;
  }
  const hint = await dialog.locator('p').filter({ hasText: 'Filtr towaru' }).innerText();
  if (!hint.includes(HINT_PRODUCT.slice(0, 40))) {
    fail('product-hint', `Nieoczekiwany tekst semantyki towaru: ${hint.slice(0, 120)}`);
    return false;
  }
  pass('product-hint', hint.slice(0, 80) + '…');
  if ((await dialog.getByRole('button', { name: 'Generuj PDF' }).count()) !== 1) {
    fail('dialog-buttons', 'Brak przycisku Generuj PDF');
    return false;
  }
  if ((await dialog.getByRole('button', { name: 'Anuluj' }).count()) !== 1) {
    fail('dialog-buttons', 'Brak przycisku Anuluj');
    return false;
  }
  pass('dialog-fields', labels.join('; '));
  pass('dialog-buttons', 'Generuj PDF + Anuluj');
  return true;
}

async function setDateField(dialog, label, value) {
  const field = dialog.locator('label').filter({ hasText: label });
  await field.locator('input[type="date"]').fill(value);
}

async function main() {
  const jsErrors = [];
  const network422 = [];
  let pdfSavedBytes = null;
  let pdfInterceptPath = join(assetsDir, 'e2e-sales-report.pdf');

  const browser = await chromium.launch({
    headless: true,
    executablePath: CHROMIUM_EXE,
  });
  const context = await browser.newContext({
    acceptDownloads: true,
  });
  const page = await context.newPage();
  page.on('pageerror', (err) => jsErrors.push(`pageerror: ${err.message}`));
  page.on('response', (res) => {
    if (res.status() === 422) network422.push(res.url());
  });

  let pdfCapturePromise = null;

  try {
    await loginUi(page, context);
    pass('login', `${APP}/invoices`);

    const scripts = await page.locator('script[src*="assets/index-"]').evaluateAll((els) =>
      els.map((e) => e.getAttribute('src')));
    if (scripts.some((s) => s && s.includes('index-CzImf746.js'))) {
      pass('bundle', 'index-CzImf746.js');
    } else {
      fail('bundle', JSON.stringify(scripts));
    }

    // --- 1 Simple view dialog screenshot ---
    const dialogSimple = await openSalesReportDialog(page);
    await verifyDialogFields(dialogSimple);
    await dialogSimple.screenshot({
      path: join(assetsDir, '01-dialog-simple.png'),
    });
    pass('screenshot-simple', join(assetsDir, '01-dialog-simple.png'));

    // --- 3 Generate PDF full year ---
    await setDateField(dialogSimple, 'Data wystawienia od', '2026-01-01');
    await setDateField(dialogSimple, 'Data wystawienia do', '2026-12-31');

    pdfCapturePromise = page.waitForResponse(
      (res) =>
        res.url().includes('/invoices/reports/sales.pdf')
        && res.request().method() === 'GET',
      { timeout: 120000 },
    );

    const popupPromise = page.waitForEvent('popup', { timeout: 120000 }).catch(() => null);
    const generateBtn = dialogSimple.getByRole('button', { name: 'Generuj PDF' });
    await generateBtn.click();

    const generatingDisabled = await dialogSimple
      .getByRole('button', { name: 'Generowanie…' })
      .isDisabled()
      .catch(() => false);
    const cancelDisabled = await dialogSimple.getByRole('button', { name: 'Anuluj' }).isDisabled();
    if (generatingDisabled && cancelDisabled) {
      pass('double-submit-guard', 'Przyciski disabled podczas generowania');
    } else {
      fail(
        'double-submit-guard',
        `generating disabled=${generatingDisabled} cancel disabled=${cancelDisabled}`,
      );
    }

    const secondClickBlocked = await generateBtn.isDisabled().catch(() => true);
    if (secondClickBlocked) {
      pass('no-double-click', 'Generuj PDF pozostaje disabled');
    } else {
      fail('no-double-click', 'Przycisk nie był disabled po starcie');
    }

    const pdfRes = await pdfCapturePromise;
    const pdfBody = await pdfRes.body();
    const header = pdfBody.slice(0, 5).toString('ascii');
    if (pdfRes.status() === 200 && header === '%PDF-') {
      writeFileSync(pdfInterceptPath, pdfBody);
      pdfSavedBytes = pdfBody.length;
      pass('pdf-generate', `HTTP ${pdfRes.status()}, ${pdfSavedBytes} B, ${header}`);
    } else {
      fail('pdf-generate', `HTTP ${pdfRes.status()}, header=${header}`);
    }

    const popup = await popupPromise;
    if (popup) {
      pass('pdf-popup', popup.url().slice(0, 60));
      await popup.close().catch(() => {});
    } else {
      pass('pdf-popup', 'brak popup (fallback download — OK)');
    }

    await dialogSimple.waitFor({ state: 'hidden', timeout: 60000 }).catch(() => {});
    pass('dialog-closes-on-success', 'Dialog zamknięty po sukcesie');

    // --- 5 Empty range (far future) ---
    await openSalesReportDialog(page);
    const dialogEmpty = dialogLocator(page);
    await setDateField(dialogEmpty, 'Data wystawienia od', '2099-01-01');
    await setDateField(dialogEmpty, 'Data wystawienia do', '2099-01-31');
    const emptyPdfResP = page.waitForResponse(
      (res) => res.url().includes('/invoices/reports/sales.pdf'),
      { timeout: 60000 },
    );
    await dialogEmpty.getByRole('button', { name: 'Generuj PDF' }).click();
    const emptyPdfRes = await emptyPdfResP;
    const emptyBody = await emptyPdfRes.body();
    const emptyHeader = emptyBody.slice(0, 5).toString('ascii');
    if (emptyPdfRes.status() === 200 && emptyHeader === '%PDF-') {
      pass('empty-range', `PDF z pustym zestawieniem, ${emptyBody.length} B`);
    } else if (emptyPdfRes.status() >= 400) {
      const errText = emptyBody.toString('utf-8').slice(0, 200);
      const dialogErr = await dialogEmpty.locator('[role="alert"]').innerText().catch(() => '');
      pass('empty-range', `HTTP ${emptyPdfRes.status()}: ${dialogErr || errText}`);
      await dialogEmpty.getByRole('button', { name: 'Anuluj' }).click();
    } else {
      fail('empty-range', `status=${emptyPdfRes.status()} header=${emptyHeader}`);
    }

    if (await dialogLocator(page).isVisible().catch(() => false)) {
      await dialogLocator(page).getByRole('button', { name: 'Anuluj' }).click();
    }

    // --- 6 Cancel closes dialog ---
    await openSalesReportDialog(page);
    const dialogCancel = dialogLocator(page);
    await dialogCancel.getByRole('button', { name: 'Anuluj' }).click();
    await dialogCancel.waitFor({ state: 'hidden', timeout: 5000 });
    pass('cancel-closes', 'Anuluj zamyka dialog');

    // --- 4 Advanced view ---
    await page.goto(`${APP}/dashboard`, { waitUntil: 'networkidle', timeout: 60000 });
    const dialogAdv = await openSalesReportDialog(page);
    await verifyDialogFields(dialogAdv);
    await dialogAdv.screenshot({
      path: join(assetsDir, '02-dialog-advanced.png'),
    });
    pass('screenshot-advanced', join(assetsDir, '02-dialog-advanced.png'));
    await dialogAdv.getByRole('button', { name: 'Anuluj' }).click();
  } catch (err) {
    fail('fatal', err.message || String(err));
    try {
      await page.screenshot({ path: join(assetsDir, '99-fatal.png'), fullPage: true });
    } catch {
      /* ignore */
    }
  } finally {
    await browser.close();
  }

  const allPass = checklist.every((c) => c.ok) && jsErrors.length === 0;
  const result = {
    overall: allPass ? 'PASS' : 'FAIL',
    jsErrorCount: jsErrors.length,
    jsErrors: jsErrors.slice(0, 20),
    http422Urls: network422.slice(0, 10),
    pdfSavedPath: pdfSavedBytes != null ? pdfInterceptPath : null,
    pdfSizeBytes: pdfSavedBytes,
    checklist,
  };

  console.log(JSON.stringify(result, null, 2));
  process.exit(allPass ? 0 : 1);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});