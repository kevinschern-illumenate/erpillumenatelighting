// Drive the committed Catalog Studio bundle in a real browser against mock-erp.mjs: the PDR's
// phase 1 flows (A: fix a value on several existing specs, B: one new spec without a template),
// autosave and reopening on "another browser", a conflict, Excel paste and Apply.
// CI: npm ci --prefix tests/portal_e2e, then BROWSER_EXECUTABLE=... npm run test:browser.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { createMockErp } from './mock-erp.mjs';

function playwright() {
  const attempts = [[new URL('../../../tests/portal_e2e/package.json', import.meta.url), '@playwright/test'], [import.meta.url, 'playwright'], [`${process.cwd()}/`, 'playwright']];
  for (const [base, name] of attempts) {
    try { return createRequire(base)(name); } catch { /* try the next install */ }
  }
  throw new Error('Playwright is not installed: run npm ci --prefix tests/portal_e2e');
}
const { chromium } = playwright();
const assets = new URL('../../../illumenate_lighting/public/catalog_studio/', import.meta.url);
const API = '/api/method/illumenate_lighting.illumenate_lighting.catalog_studio.api.';
const PAGE = '<!doctype html><html><head><meta charset="utf-8"><link rel="stylesheet" href="/assets/catalog-studio.css"></head>'
  + '<body class="studio-page"><div id="root"></div><script src="/assets/catalog-studio.js"></script>'
  + `<script>IllCatalogStudio.mount("root", {csrfToken: "test-token", apiBase: "${API}", user: "studio@example.com"})</script></body></html>`;

const erp = createMockErp();
const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE || undefined, args: ['--no-sandbox'] });
const errors = [];

async function open(path = '/catalog-studio') {
  const context = await browser.newContext({ viewport: { width: 1500, height: 950 } });
  await context.route('http://studio.test/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname.startsWith(API)) {
      const method = url.pathname.slice(API.length);
      const request = route.request();
      if (request.method() === 'POST') assert.equal(request.headers()['x-frappe-csrf-token'], 'test-token');
      const [status, body] = erp.handle(method, Object.fromEntries(url.searchParams), request.method() === 'POST' ? request.postDataJSON() : null);
      return route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
    }
    if (url.pathname.startsWith('/assets/')) {
      const file = url.pathname.slice('/assets/'.length);
      return route.fulfill({ contentType: file.endsWith('.js') ? 'text/javascript' : 'text/css', body: readFileSync(new URL(file, assets)) });
    }
    return route.fulfill({ contentType: 'text/html', body: PAGE });
  });
  const page = await context.newPage();
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
  await page.goto(`http://studio.test${path}`);
  return { context, page };
}

async function until(check, label, timeout = 6000) {
  const end = Date.now() + timeout;
  let last;
  while (Date.now() < end) {
    try { last = await check(); if (last) return last; } catch (error) { last = error; }
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  throw new Error(`Timed out waiting for ${label}${last instanceof Error ? `: ${last.message}` : ''}`);
}
const lastCall = method => erp.calls.filter(call => call.method === method).at(-1);
const cell = (page, label) => page.getByLabel(label, { exact: true });

try {
  // ---- Flow A: open three existing driver specs and set Max Wattage on all of them.
  const { context: first, page } = await open();
  await page.getByRole('button', { name: 'Open ilL-Spec-Driver records' }).click();
  await page.getByRole('dialog', { name: 'Open ilL-Spec-Driver records' }).getByRole('button', { name: 'Open all matching (up to 200)' }).click();
  await until(async () => (await page.locator('tbody .grid-row').count()) === 3, 'three rows');
  assert.equal(erp.calls.filter(call => call.method === 'create_changeset').length, 0, 'opening records alone saves nothing');
  await page.getByLabel('Select all rows').check();
  await page.getByRole('button', { name: 'Set field (3)…' }).click();
  await page.locator('.grid-setter select').selectOption('max_wattage');
  await page.locator('.grid-setter input').fill('4.4');
  await page.getByRole('button', { name: 'Set on 3 rows' }).click();
  await until(async () => (await page.locator('td.is-changed').count()) === 3, 'three changed cells');
  await until(() => lastCall('create_changeset'), 'the first autosave');
  const created = lastCall('create_changeset').body;
  // Rows are in the order the search listed them: PS-100, PS-150, PS-60.
  assert.deepEqual(created.ops.map(op => [op.op, op.name, op.set, op.base]), [
    ['update', 'PS-100', { max_wattage: 4.4 }, { max_wattage: 96 }],
    ['update', 'PS-150', { max_wattage: 4.4 }, { max_wattage: 150 }],
    ['update', 'PS-60', { max_wattage: 4.4 }, { max_wattage: 60 }],
  ]);
  assert.ok(created.ops.every(op => op.base_modified), 'updates carry the loaded modified time');
  await until(async () => /CS-2026-00001/.test(page.url()), 'the changeset in the address bar');
  await until(() => erp.calls.some(call => call.method === 'run' && call.body.mode === 'Validate'), 'the tier-2 check');
  await until(async () => /No problems/.test(await page.locator('.check-state').textContent()), 'a clean check');

  // ---- Excel paste: two cells down the Input Voltage Min column.
  await cell(page, 'Input Voltage Min, row 1').click();
  await page.evaluate(() => {
    const target = document.activeElement;
    const data = new DataTransfer();
    data.setData('text/plain', '110\n115\n');
    target.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }));
  });
  await until(async () => (await cell(page, 'Input Voltage Min, row 2').inputValue()) === '115', 'pasted values');
  assert.equal(await cell(page, 'Input Voltage Min, row 1').inputValue(), '110');

  // ---- Flow B: a new driver spec on its own, no template.
  await page.getByRole('button', { name: 'New ilL-Spec-Driver' }).click();
  await until(async () => (await page.locator('tbody .grid-row').count()) === 4, 'a fourth row');
  await cell(page, 'Driver Item, row 4').fill('DRV-NEW');
  await cell(page, 'Max Wattage, row 4').fill('40');
  await until(() => {
    const ops = erp.changesets['CS-2026-00001']?.ops || [];
    return ops.some(op => op.op === 'create' && op.values.item === 'DRV-NEW' && op.values.max_wattage === 40);
  }, 'the create op autosaved');
  const saved = erp.changesets['CS-2026-00001'].ops.find(op => op.op === 'create');
  assert.deepEqual(saved.values, { is_active: 1, item: 'DRV-NEW', max_wattage: 40 });

  // ---- Another browser opens the changeset: the edits are all there (WP 1.1 acceptance).
  await until(async () => /Saved/.test(await page.locator('.save-state').textContent()), 'saved');
  const { context: second, page: other } = await open('/catalog-studio?changeset=CS-2026-00001');
  await until(async () => (await other.locator('tbody .grid-row').count()) === 4, 'restored rows');
  assert.equal(await other.locator('td.is-changed').count(), 5, '3 wattage + 2 voltage cells');
  assert.equal(await cell(other, 'Driver Item, row 4').inputValue(), 'DRV-NEW');
  assert.match(await other.locator('.changes-bar').textContent(), /3 modified.*1 new/);
  await second.close();

  // ---- Someone edits PS-100 in the Desk: a conflict on the same field, then Keep mine.
  erp.db['ilL-Spec-Driver']['PS-100'].record.max_wattage = 90;
  erp.db['ilL-Spec-Driver']['PS-100'].modified = erp.stamp();
  await cell(page, 'Max Wattage, row 2').fill('150.5');
  await until(async () => (await page.locator('td.has-conflict').count()) === 1, 'a conflict cell');
  await page.locator('tbody .grid-row').nth(0).locator('.grid-mark').click();
  const inspector = page.getByRole('complementary', { name: 'Inspector' });
  await inspector.getByText('Changed in ERPNext since you opened it.').waitFor();
  await inspector.getByRole('button', { name: 'Keep mine' }).click();
  await until(() => {
    const op = erp.changesets['CS-2026-00001'].ops.find(item => item.name === 'PS-100');
    return op && op.base.max_wattage === 90 && op.set.max_wattage === 4.4;
  }, 'the resolved base saved');
  await until(async () => (await page.locator('td.has-conflict').count()) === 0, 'the conflict cleared');

  // ---- Used by, from the inspector.
  await inspector.getByRole('button', { name: 'Find what uses this record' }).click();
  await inspector.getByText('TPL-A-PS-100').waitFor();

  // ---- A lone spec whose Item doesn't exist yet: the review offers to add the Item too.
  await page.getByRole('tab', { name: /Spec-Driver/ }).click();
  await page.getByRole('button', { name: '+ New row' }).click();
  await cell(page, 'Driver Item, row 5').fill('ITEM-LONE');
  await until(async () => /1 problem/.test(await page.locator('.check-state').textContent()), 'the missing Item reported');
  await page.getByRole('button', { name: /Review & apply \(5\)/ }).click();
  const review = page.getByRole('dialog', { name: 'Review and apply' });
  await review.getByRole('button', { name: '+ Add Item ITEM-LONE' }).click();
  await until(async () => (await page.getByRole('tab', { name: /^Item/ }).count()) === 1, 'an Item tab');
  assert.equal(await cell(page, 'Item Code, row 1').inputValue(), 'ITEM-LONE');

  // ---- Review and apply.
  await until(async () => /No problems/.test(await page.locator('.check-state').textContent()), 'a clean check before apply');
  await page.getByRole('button', { name: /Review & apply \(6\)/ }).click();
  await review.getByText('4.4').first().waitFor();
  assert.match(await review.textContent(), /PS-150.*Max Wattage150→150\.5/s);
  await review.getByRole('button', { name: 'Apply 6 changes' }).click();
  await review.getByText(/Applied: 3 records created, 3 updated/).waitFor();
  assert.ok(erp.db.Item['ITEM-LONE'] && erp.db['ilL-Spec-Driver']['ITEM-LONE']);
  assert.equal(lastCall('run').body.mode, 'Apply');
  assert.equal(erp.db['ilL-Spec-Driver']['PS-150'].record.max_wattage, 150.5);
  assert.equal(erp.db['ilL-Spec-Driver']['PS-100'].record.max_wattage, 4.4);
  assert.equal(erp.db['ilL-Spec-Driver']['PS-100'].record.input_voltage_min, 110);
  assert.equal(erp.db['ilL-Spec-Driver']['PS-150'].record.input_voltage_min, 115);
  assert.equal(erp.db['ilL-Spec-Driver']['PS-60'].record.max_wattage, 4.4);
  assert.ok(erp.db['ilL-Spec-Driver']['DRV-NEW']);
  await review.getByRole('link', { name: 'CIMP-0001' }).waitFor();
  await review.getByRole('button', { name: 'Keep working on these records' }).click();
  await until(async () => /Spec-Driver\s*5/.test(await page.locator('.tabs').textContent()) && /Item\s*1/.test(await page.locator('.tabs').textContent()), 'the applied records reopened');
  await page.getByRole('tab', { name: /Spec-Driver/ }).click();
  await until(async () => (await page.locator('tbody .grid-row').count()) === 5, 'five driver rows');
  assert.equal(await page.locator('td.is-changed').count(), 0, 'reopened records are unchanged');
  assert.match(await page.locator('.changes-bar').textContent(), /0 modified.*0 new/);
  assert.ok(!/changeset=/.test(page.url()), 'a fresh changeset');
  await first.close();

  // ---- An applied changeset opens read-only.
  const { context: third, page: applied } = await open('/catalog-studio?changeset=CS-2026-00001');
  await applied.getByText('This changeset was applied').waitFor();
  await applied.getByRole('tab', { name: /Spec-Driver/ }).click();
  await until(async () => (await applied.locator('tbody .grid-row').count()) === 5, 'the applied rows');
  assert.equal(await applied.getByLabel('Driver Item, row 1', { exact: true }).count(), 1);
  assert.equal(await applied.locator('tbody input[aria-label="Max Wattage, row 1"]').count(), 0, 'no editable cells');
  await third.close();

  assert.deepEqual(errors, []);
  console.log('Catalog Studio browser flows passed.');
} finally {
  await browser.close();
}
