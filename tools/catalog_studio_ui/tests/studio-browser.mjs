// Drive the committed Catalog Studio bundle in a real browser against mock-erp.mjs: the PDR's
// phase 1 flows (A: fix a value on several existing specs, B: one new spec without a template),
// autosave and reopening on "another browser", a conflict, Excel paste and Apply; then phase 2's
// tools: old drafts, recipes, find & replace, generate rows, uploads, media, Clone family and impact;
// then phase 3's: a bulk "Set field where…" applied in the background, revert, rename, sharing,
// comments and the "also edited in" hint; then the tablet PDR: an iPad in portrait (narrow: Grid/Record
// switch, drawer, sections, hidden fields, stepper) and landscape (medium: rail, splitter, text size).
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
const PAGE = '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><link rel="stylesheet" href="/assets/catalog-studio.css"></head>'
  + '<body class="studio-page"><div id="root"></div><script type="module" src="/assets/catalog-studio.js"></script>'
  + `<script type="module">IllCatalogStudio.mount("root", {csrfToken: "test-token", apiBase: "${API}", user: "studio@example.com", manager: location.search.includes("manager=1")})</script></body></html>`;

const erp = createMockErp();
const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE || undefined, args: ['--no-sandbox'] });
const errors = [];

// An iPad: touch, a coarse pointer and the viewport in CSS pixels.
const ipad = (width, height) => ({ viewport: { width, height }, isMobile: true, hasTouch: true, deviceScaleFactor: 1 });
async function open(path = '/catalog-studio', { storage = null, device = { viewport: { width: 1500, height: 950 } }, mock = erp } = {}) {
  const context = await browser.newContext(device);
  if (storage) await context.addInitScript(items => { for (const [key, value] of Object.entries(items)) localStorage.setItem(key, value); }, storage);
  await context.route('http://studio.test/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname.startsWith(API)) {
      const method = url.pathname.slice(API.length);
      const request = route.request();
      if (request.method() === 'POST') assert.equal(request.headers()['x-frappe-csrf-token'], 'test-token');
      if (method === 'upload') {
        const form = request.postData() || '';
        const changeset = /name="changeset"\r\n\r\n([^\r]+)/.exec(form)?.[1];
        const file = /filename="([^"]+)"/.exec(form)?.[1];
        mock.calls.push({ method, body: { changeset, file } });
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ message: { name: 'F1', file_url: `/private/files/${file}`, file_name: file, file_size: 3 } }) });
      }
      const [status, body] = mock.handle(method, Object.fromEntries(url.searchParams), request.method() === 'POST' ? request.postDataJSON() : null);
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
// SHOTS=dir saves screenshots of the dialogs, to look at them.
const shot = async (page, name) => { if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/${name}.png` }); };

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

  // ================================================================ phase 2
  const drafts = { 'illumenate-product-catalog-v2': JSON.stringify({ active: 'linear', drafts: { linear: { series_name: 'OLD', records: { Item: [{ item_code: 'OLD-1', item_name: 'Old draft item' }] } } } }),
    'illumenate-catalog-starters-v1': JSON.stringify([{ label: 'My starter', productType: 'linear', code: 'OLD', catalog: { records: { Item: [{ item_code: 'OLD-2' }] } } }]) };
  const { context: fourth, page: p2 } = await open('/catalog-studio', { storage: drafts });

  // ---- The old builder's drafts, once: the starter becomes a recipe, the draft a changeset.
  await p2.getByRole('button', { name: 'Import my browser drafts' }).click();
  const filesDialog = p2.getByRole('dialog', { name: 'Files' });
  await filesDialog.getByText('Starter: My starter').waitFor();
  await shot(p2, 'files');
  await filesDialog.getByRole('button', { name: 'Import selected' }).click();
  await until(() => erp.calls.some(call => call.method === 'save_recipe' && call.body.recipe_name === 'My starter' && call.body.kind === 'Records'), 'the starter saved as a recipe');
  await until(async () => (await p2.locator('tbody .grid-row').count()) === 1, 'the draft record opened');
  assert.equal(await cell(p2, 'Item Code, row 1').inputValue(), 'OLD-1');
  const imported = Object.keys(erp.changesets).at(-1);
  assert.equal(await p2.getByRole('button', { name: 'Import my browser drafts' }).count(), 0, 'the offer is gone');
  assert.ok(await p2.evaluate(() => Boolean(localStorage.getItem('illumenate-catalog-studio-imported-v1'))));

  // ---- Start from a recipe: renamed records are added to the changeset.
  await p2.getByRole('button', { name: 'Recipes' }).click();
  const recipesDialog = p2.getByRole('dialog', { name: 'Recipes' });
  await recipesDialog.getByRole('button', { name: /Driver kit/ }).click();
  await recipesDialog.getByLabel('New code').fill('K2');
  await recipesDialog.getByLabel(/New series/).fill('K2');
  await recipesDialog.getByRole('button', { name: 'Preview' }).click();
  await recipesDialog.getByText('2 new records').waitFor();
  await shot(p2, 'recipes');
  await recipesDialog.getByRole('button', { name: 'Add 2 records' }).click();
  await until(() => {
    const ops = erp.changesets[imported].ops;
    return ops.some(op => op.doctype === 'Item' && op.values.item_code === 'K2-ITEM') && ops.some(op => op.doctype === 'ilL-Spec-Driver' && op.values.item === 'K2-ITEM');
  }, 'the recipe records saved');

  // ---- Find & replace renames the new Item, and the spec's link follows.
  await p2.getByRole('button', { name: 'Tools ▾' }).click();
  await p2.getByRole('menuitem', { name: 'Find & replace…' }).click();
  const replaceDialog = p2.getByRole('dialog', { name: 'Find & replace' });
  await replaceDialog.getByLabel('Find', { exact: true }).fill('K2-');
  await replaceDialog.getByLabel('Replace with').fill('K3-');
  await replaceDialog.getByRole('button', { name: 'Replace 2 values' }).click();
  await until(() => {
    const ops = erp.changesets[imported].ops;
    return ops.some(op => op.doctype === 'Item' && op.values.item_code === 'K3-ITEM') && ops.some(op => op.doctype === 'ilL-Spec-Driver' && op.values.item === 'K3-ITEM')
      && !ops.some(op => JSON.stringify(op).includes('K2-'));
  }, 'the rename with its link');

  // ---- Generate rows: one Item per axis value.
  await p2.getByRole('tab', { name: /^Item/ }).click();
  await p2.getByRole('button', { name: 'Tools ▾' }).click();
  await p2.getByRole('menuitem', { name: /Generate Item rows/ }).click();
  const generate = p2.getByRole('dialog', { name: 'Generate Item rows' });
  await generate.getByLabel('Axis 1 values').fill('A\nB');
  await generate.getByLabel('Item Code').fill('GEN-{value}');
  await generate.getByLabel('Item Name').fill('Generated {value}');
  await shot(p2, 'generate');
  await generate.getByRole('button', { name: 'Add 2 rows' }).click();
  await until(() => erp.changesets[imported].ops.filter(op => /^GEN-[AB]$/.test(op.values?.item_code || '')).length === 2, 'two generated Items');

  // ---- Upload an image into an Attach Image field from the inspector.
  await p2.locator('tbody .grid-row').nth(0).locator('.grid-mark').click();
  const inspector2 = p2.getByRole('complementary', { name: 'Inspector' });
  await inspector2.getByLabel('Upload Image').setInputFiles({ name: 'old-1.png', mimeType: 'image/png', buffer: Buffer.from([137, 80, 78]) });
  await until(() => erp.changesets[imported].ops.some(op => op.values?.image === '/private/files/old-1.png'), 'the uploaded file in the record');
  assert.equal(lastCall('upload').body.changeset, imported);

  // ---- Product images: a manifest row saved with the changeset.
  await p2.getByRole('button', { name: 'Tools ▾' }).click();
  await p2.getByRole('menuitem', { name: /Product images/ }).click();
  const mediaDialog = p2.getByRole('dialog', { name: 'Product images' });
  await mediaDialog.getByLabel('Product (slug), row 1').fill('tpl-60-channel');
  await mediaDialog.getByLabel('Role, row 1').selectOption('hero');
  await mediaDialog.getByLabel('File (URL or path in the ZIP), row 1').fill('/files/hero.png');
  await mediaDialog.getByRole('button', { name: 'Done' }).click();
  await until(() => erp.changesets[imported].media?.rows?.[0]?.product_slug === 'tpl-60-channel', 'the media row saved');
  assert.match(await p2.locator('.changes-bar').textContent(), /1 image/);

  // ---- Clone family: TPL-60 → TPL-61, linking the original driver instead of copying it.
  await p2.getByRole('button', { name: 'Open ilL-Fixture-Template records' }).click();
  await p2.getByRole('dialog', { name: 'Open ilL-Fixture-Template records' }).getByRole('button', { name: 'TPL-60' }).click();
  await inspector2.getByRole('button', { name: 'Clone family…' }).click();
  const clone = p2.getByRole('dialog', { name: 'Clone family of TPL-60' });
  await clone.getByLabel('Find 1').fill('60');
  await clone.getByLabel('Replace 1').fill('61');
  await clone.getByRole('button', { name: 'Plan the copy' }).click();
  await clone.getByRole('button', { name: 'Add 2 copies' }).waitFor();
  await clone.getByLabel('Action for PS-60').selectOption('link');
  await shot(p2, 'clone');
  await clone.getByRole('button', { name: 'Add 1 copy' }).click();
  await until(() => erp.changesets[imported].ops.some(op => op.op === 'create' && op.values.template_code === 'TPL-61' && op.values.driver === 'PS-60'), 'the cloned template');
  // ---- Open family brings in the template's driver.
  await p2.getByRole('tab', { name: /Fixture-Template/ }).click();
  await p2.locator('tbody .grid-row').nth(0).locator('.grid-mark').click();
  await inspector2.getByRole('button', { name: 'Open family' }).click();
  await until(async () => (await p2.getByRole('tab', { name: /Spec-Driver/ }).count()) === 1, 'the family driver opened');

  // ---- Review shows the published product, Apply attaches the images and shows next steps.
  await until(async () => /No problems/.test(await p2.locator('.check-state').textContent()), 'a clean phase 2 check');
  await p2.getByRole('button', { name: /Review & apply/ }).click();
  const review2 = p2.getByRole('dialog', { name: 'Review and apply' });
  await review2.getByText(/1 published product on the website changes/).waitFor();
  assert.match(await review2.textContent(), /1 product image/);
  await shot(p2, 'review');
  await review2.getByRole('button', { name: /Apply \d+ changes and images/ }).click();
  await review2.getByText(/Applied:/).waitFor();
  await review2.getByText('Next steps').waitFor();
  // ---- Speed PDR J2: run the templates' own rebuilds from Next steps.
  await review2.getByRole('button', { name: /^Refresh compatible power supplies and specs \(\d+ templates?\)$/ }).click();
  await review2.getByText(/^ ?Done on \d+ templates?\.$/).first().waitFor();
  await review2.getByRole('button', { name: /^Rebuild part number builder/ }).click();
  await until(() => erp.calls.filter(call => call.method === 'follow_up').map(call => call.body.action).join() === 'calculations,part_numbers', 'both follow-ups ran');
  assert.ok(erp.calls.find(call => call.method === 'follow_up').body.names.includes('TPL-61'));
  await shot(p2, 'applied');
  assert.equal(await review2.getByRole('link', { name: 'preview on the portal' }).first().getAttribute('href'), '/portal/products/tpl-60-channel');
  assert.ok(erp.db['ilL-Fixture-Template']['TPL-61'] && erp.db.Item['K3-ITEM'] && erp.db.Item['GEN-B']);
  await fourth.close();

  // ================================================================ phase 3
  const { context: fifth, page: p3 } = await open('/catalog-studio?manager=1');

  // ---- Set field where…: disable every PS- Item without opening them, applied in the background.
  await p3.getByRole('button', { name: 'Tools ▾' }).click();
  await p3.getByRole('menuitem', { name: 'Set field where…' }).click();
  const bulk = p3.getByRole('dialog', { name: 'Set field where…' });
  await bulk.getByLabel('DocType').selectOption('Item');
  await bulk.getByLabel('Filter 1 field').selectOption('item_code');
  await bulk.getByLabel('Filter 1 operator').selectOption('like');
  await bulk.getByLabel('Filter 1 value').fill('PS-%');
  await bulk.getByLabel('Set 1 field').selectOption('disabled');
  await bulk.getByLabel('Set 1 value').selectOption('1');
  await bulk.getByRole('button', { name: 'Preview matches' }).click();
  await bulk.getByText('3 records match').waitFor();
  await shot(p3, 'bulk');
  await bulk.getByRole('button', { name: 'Add: set on 3 records' }).click();
  await until(() => {
    const cs = Object.values(erp.changesets).at(-1);
    return cs.ops.length === 1 && cs.ops[0].op === 'update_where' && cs.ops[0].expected === 3 && cs.ops[0].set.disabled === 1;
  }, 'the bulk change saved');
  const bulkName = Object.keys(erp.changesets).at(-1);
  assert.deepEqual(erp.changesets[bulkName].ops[0].filters, [['item_code', 'like', 'PS-%']]);
  await until(async () => /No problems/.test(await p3.locator('.check-state').textContent()), 'the bulk change checked');
  await p3.getByRole('button', { name: /Review & apply \(1\)/ }).click();
  const review3 = p3.getByRole('dialog', { name: 'Review and apply' });
  await review3.getByText('Item where item_code like PS-%').waitFor();
  await review3.getByLabel('in the background').check();
  await review3.getByRole('button', { name: 'Apply 1 change' }).click();
  await review3.getByText(/Apply in the background/).waitFor();
  await shot(p3, 'progress');
  await review3.getByText(/Applied:/).waitFor();
  assert.equal(lastCall('run').body.background, 1);
  assert.ok(erp.calls.filter(call => call.method === 'run_status').length >= 3, 'progress was polled');
  assert.match(await review3.textContent(), /Set field where….*3 Item records.*3 updated/s);
  assert.deepEqual(['PS-60', 'PS-100', 'PS-150'].map(name => erp.db.Item[name].record.disabled), [1, 1, 1]);

  // ---- Revert: the inverse opens as a new changeset, applies, and marks the original reverted.
  await review3.getByRole('button', { name: 'Revert…' }).click();
  const revertDialog = p3.getByRole('dialog', { name: /^Revert / });
  await revertDialog.getByText('Revert restores ERPNext records only.').waitFor();
  await revertDialog.getByRole('button', { name: 'Create the revert changeset' }).click();
  await p3.getByText(`This changeset reverts ${bulkName}`).waitFor();
  await until(async () => (await p3.locator('tbody .grid-row').count()) === 3, 'the three reverted Items');
  await until(async () => /No problems/.test(await p3.locator('.check-state').textContent()), 'the revert checked');
  await p3.getByRole('button', { name: /Review & apply \(3\)/ }).click();
  await review3.getByRole('button', { name: 'Apply 3 changes' }).click();
  await review3.getByText(/Applied: 0 records created, 3 updated/).waitFor();
  assert.deepEqual(['PS-60', 'PS-100', 'PS-150'].map(name => erp.db.Item[name].record.disabled), [undefined, undefined, undefined]);
  assert.equal(erp.changesets[bulkName].status, 'Reverted');
  await review3.getByRole('button', { name: 'Start a new changeset' }).click();

  // ---- Rename an existing Item (System Managers): the grid shows old → new, Apply renames it.
  await p3.getByRole('button', { name: 'Open Item records' }).click();
  await p3.getByRole('dialog', { name: 'Open Item records' }).getByRole('button', { name: 'GEN-A' }).click();
  const inspector3 = p3.getByRole('complementary', { name: 'Inspector' });
  await inspector3.getByRole('button', { name: 'Rename…' }).click();
  await inspector3.getByLabel('New name').fill('GEN-A2');
  await inspector3.getByRole('button', { name: 'Rename', exact: true }).click();
  await until(async () => /GEN-A → GEN-A2/.test(await p3.locator('tbody').textContent()), 'the rename in the grid');
  await until(() => Object.values(erp.changesets).at(-1).ops.some(op => op.op === 'rename' && op.name === 'GEN-A' && op.new_name === 'GEN-A2'), 'the rename saved');
  await until(async () => /No problems/.test(await p3.locator('.check-state').textContent()), 'the rename checked');
  await p3.getByRole('button', { name: /Review & apply \(1\)/ }).click();
  await review3.getByText('Rename', { exact: true }).waitFor();
  await review3.getByRole('button', { name: 'Apply 1 change' }).click();
  await review3.getByText(/1 renamed/).waitFor();
  assert.ok(erp.db.Item['GEN-A2'] && !erp.db.Item['GEN-A']);
  await review3.getByRole('button', { name: 'Start a new changeset' }).click();
  await fifth.close();

  // ---- Someone else's open changeset edits PS-100 too: the hint names it. Then share and comment.
  erp.changesets['CS-2099-00001'] = { name: 'CS-2099-00001', title: 'Pat work', owner: 'pat@example.com', status: 'Draft', revision: 1,
    ops: [{ id: 'x', op: 'update', doctype: 'Item', name: 'PS-100', set: { item_name: 'Pat' }, base: {} }] };
  const { context: sixth, page: p4 } = await open('/catalog-studio');
  await p4.getByRole('button', { name: 'Open Item records' }).click();
  await p4.getByRole('dialog', { name: 'Open Item records' }).getByRole('button', { name: 'PS-100' }).click();
  await cell(p4, 'Item Name, row 1').fill('Mine');
  await p4.getByText(/1 record here is also edited in other open changesets \(CS-2099-00001\)/).waitFor();
  const inspector4 = p4.getByRole('complementary', { name: 'Inspector' });
  await inspector4.getByText(/Also edited in CS-2099-00001 by pat@example.com/).waitFor();
  await p4.getByRole('button', { name: 'Share', exact: true }).click();
  const share = p4.getByRole('dialog', { name: 'Share and discuss' });
  await share.getByLabel('Publisher').selectOption('pat@example.com');
  await share.getByLabel('assign to them').check();
  await share.getByRole('button', { name: 'Share', exact: true }).click();
  await share.getByText('can edit · assigned').waitFor();
  await share.getByLabel('Comment').fill('Pat, check the item name please');
  await share.getByRole('button', { name: 'Comment', exact: true }).click();
  await share.getByText('Pat, check the item name please').waitFor();
  await shot(p4, 'share');
  const mine = Object.keys(erp.changesets).filter(name => name.startsWith('CS-2026')).at(-1);
  assert.equal(erp.changesets[mine].assigned_to, 'pat@example.com');
  await sixth.close();

  // ---- Speed PDR S1: child tables like a sheet, copy from, across records, duplicate, pick rows.
  const { context: seventh, page: p5 } = await open('/catalog-studio');
  await p5.getByRole('button', { name: 'Open ilL-Spec-Driver records' }).click();
  const openDrivers = p5.getByRole('dialog', { name: 'Open ilL-Spec-Driver records' });
  for (const name of ['PS-100', 'PS-150', 'PS-60']) await openDrivers.getByLabel(`Select ${name}`).check();
  await openDrivers.getByRole('button', { name: 'Open 3 selected' }).click();
  await until(async () => (await p5.locator('tbody .grid-row').count()) === 3, 'three drivers');
  await cell(p5, 'Max Wattage, row 1').click(); // PS-100, which has no input protocols.
  const inspector5 = p5.getByRole('complementary', { name: 'Inspector' });
  await inspector5.getByRole('button', { name: 'Copy from…' }).click();
  const copyDialog = p5.getByRole('dialog', { name: 'Copy Input Protocols from…' });
  await copyDialog.getByLabel('Copy from record').selectOption({ label: 'PS-60 · 1 row' });
  await copyDialog.getByRole('button', { name: 'Copy rows' }).click();
  await until(async () => (await cell(inspector5, 'Protocol, Input Protocols row 1').inputValue()) === '0-10V', 'the copied row');
  // Paste two lines into the table: the second line adds a row.
  await cell(inspector5, 'Protocol, Input Protocols row 1').click();
  await p5.evaluate(() => {
    const data = new DataTransfer();
    data.setData('text/plain', 'DALI\nDMX\n');
    document.activeElement.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }));
  });
  await until(async () => (await cell(inspector5, 'Protocol, Input Protocols row 2').inputValue()) === 'DMX', 'pasted child rows');
  assert.equal(await cell(inspector5, 'Protocol, Input Protocols row 1').inputValue(), 'DALI');
  await inspector5.getByLabel('Rows to add to Input Protocols').fill('2');
  await inspector5.getByRole('button', { name: 'Add rows' }).click();
  await until(async () => (await inspector5.locator('.sheet-table tbody tr').count()) === 4, 'two more rows');
  await shot(p5, 'child-sheet');
  await inspector5.getByRole('button', { name: 'Row 4 actions' }).click();
  await inspector5.getByRole('menuitem', { name: 'Remove row' }).click();
  await inspector5.getByRole('button', { name: 'Row 3 actions' }).click();
  await inspector5.getByRole('menuitem', { name: 'Remove row' }).click();
  await until(async () => (await inspector5.locator('.sheet-table tbody tr').count()) === 2, 'back to two rows');
  // One table across all three drivers.
  await p5.getByRole('button', { name: 'Row tools' }).click();
  await p5.getByRole('menuitem', { name: 'Edit Input Protocols across rows…' }).click();
  const across = p5.getByRole('dialog', { name: 'Input Protocols across 3 records' });
  await until(async () => (await across.locator('.sheet-table tbody tr').count()) === 3, 'every driver row in one sheet');
  await cell(across, 'Protocol, Input Protocols row 3').fill('0-10V PWM');
  await shot(p5, 'table-across');
  await across.getByRole('button', { name: 'Apply to 1 record' }).click();
  await until(async () => (await cell(p5, 'Max Wattage, row 3').count()) === 1, 'the dialog closed');
  // Duplicate PS-150 as a new record named PS-150-COPY, with its values.
  await p5.getByLabel('Select row 2').check();
  await p5.getByRole('button', { name: 'Row tools' }).click();
  await p5.getByRole('menuitem', { name: 'Duplicate 1 row' }).click();
  await until(async () => (await p5.locator('tbody .grid-row').count()) === 4, 'a duplicated row');
  assert.equal(await cell(p5, 'Driver Item, row 4').inputValue(), 'PS-150-COPY');
  assert.equal(await cell(p5, 'Max Wattage, row 4').inputValue(), '150.5');
  await until(() => {
    const ops = erp.changesets[Object.keys(erp.changesets).filter(name => name.startsWith('CS-2026')).at(-1)]?.ops || [];
    const ps100 = ops.find(op => op.op === 'update' && op.name === 'PS-100');
    const ps60 = ops.find(op => op.op === 'update' && op.name === 'PS-60');
    const copy = ops.find(op => op.op === 'create' && op.values.item === 'PS-150-COPY');
    return ps100 && JSON.stringify(ps100.tables?.input_protocols?.rows) === JSON.stringify([{ protocol: 'DALI' }, { protocol: 'DMX' }])
      && JSON.stringify(ps60?.tables?.input_protocols?.rows) === JSON.stringify([{ name: 'c1', protocol: '0-10V PWM' }]) && copy?.values.max_wattage === 150.5;
  }, 'the table edits and the duplicate autosaved');
  // Pick rows: allowed drivers on a template, from a filtered list.
  await p5.getByRole('button', { name: 'Open ilL-Fixture-Template records' }).click();
  await p5.getByRole('dialog', { name: 'Open ilL-Fixture-Template records' }).getByRole('button', { name: 'TPL-60' }).click();
  await cell(p5, 'Template Name, row 1').click();
  await inspector5.getByRole('button', { name: 'Pick Driver rows…' }).click();
  const pick = p5.getByRole('dialog', { name: 'Pick rows into Allowed Drivers' });
  await pick.getByLabel(`Search ilL-Spec-Driver`).fill('PS-');
  await pick.getByLabel('Filter 1 field').selectOption('max_wattage');
  await pick.getByLabel('Filter 1 values').fill('4.4');
  await pick.getByRole('button', { name: 'Find' }).click();
  await until(async () => (await pick.locator('tbody tr').count()) === 2, 'two 4.4 W drivers');
  await pick.getByLabel('Pick all shown').check();
  await shot(p5, 'pick-rows');
  await pick.getByRole('button', { name: 'Add 2 rows' }).click();
  await until(async () => (await cell(inspector5, 'Driver, Allowed Drivers row 2').inputValue()) === 'PS-60', 'picked rows');
  assert.equal(await cell(inspector5, 'Driver, Allowed Drivers row 1').inputValue(), 'PS-100');
  // ---- Speed PDR B3: the template's drift from its standard set, brought in line from the Inspector.
  const drift = inspector5.getByRole('region', { name: 'Standard sets' });
  await drift.getByText('Rel-Driver-Eligibility records: 2 missing against Driver list 1: PS-100, PS-150, PS-60').waitFor();
  await drift.getByRole('button', { name: 'Show' }).click();
  await drift.getByText('+ PS-100').waitFor();
  await shot(p5, 'set-drift');
  await drift.getByRole('button', { name: 'Bring in line' }).click();
  await until(async () => (await p5.getByRole('tab', { name: /Rel-Driver-Eligibility/ }).getAttribute('aria-selected')) === 'true'
    && (await p5.locator('tbody .grid-row').count()) === 2, 'two eligibility rows');
  await until(() => {
    const ops = erp.changesets[Object.keys(erp.changesets).filter(name => name.startsWith('CS-2026')).at(-1)]?.ops || [];
    const made = ops.filter(op => op.op === 'create' && op.doctype === 'ilL-Rel-Driver-Eligibility').map(op => op.values);
    return made.length === 2 && made.every(values => values.fixture_template === 'TPL-60' && values.template_type === 'ilL-Fixture-Template')
      && made.map(values => values.driver_spec).sort().join() === 'PS-100,PS-150';
  }, 'the set rows autosaved, bound to TPL-60');
  await p5.getByRole('tab', { name: /Fixture-Template/ }).click();
  await cell(p5, 'Template Name, row 1').click();
  await drift.getByText('Rel-Driver-Eligibility records: matches Driver list 1: PS-100, PS-150, PS-60').waitFor();
  // ---- Speed PDR S2: Apply a set now has nothing to add; Bring in line is offered.
  await inspector5.getByRole('button', { name: 'Apply a set…' }).click();
  const applySet = p5.getByRole('dialog', { name: 'Apply a set to 1 Fixture-Template' });
  await applySet.getByText('0 rows to add; 3 already there').waitFor();
  await applySet.getByLabel(/Bring in line: also take out rows/).check();
  await shot(p5, 'apply-set');
  assert.ok(await applySet.getByRole('button', { name: 'Add 0 rows' }).isDisabled());
  await applySet.getByRole('button', { name: 'Cancel' }).click();
  await inspector5.getByRole('button', { name: 'Save rows as a set…' }).click();
  const saveSet = p5.getByRole('dialog', { name: 'Save rows as a set' });
  await saveSet.getByText(/2 rows\. Rows are told apart by driver/).waitFor();
  await saveSet.getByLabel('Set name').fill('Allowed drivers: 4.4 W');
  await saveSet.getByRole('button', { name: 'Save set' }).click();
  await until(() => {
    const saved = erp.calls.filter(call => call.method === 'save_recipe').at(-1)?.body;
    return saved?.kind === 'Set' && saved.body.shape === 'table' && saved.body.table === 'allowed_drivers'
      && saved.body.rows.map(row => row.driver).join() === 'PS-100,PS-60' && saved.recipe_name === 'Allowed drivers: 4.4 W';
  }, 'the table saved as a set');
  // ---- Speed PDR S3: a Steps recipe with inputs, site defaults, a preview with counts, then Add.
  await p5.getByRole('button', { name: 'Recipes' }).click();
  const recipes5 = p5.getByRole('dialog', { name: 'Recipes' });
  await recipes5.getByRole('button', { name: /Templates for a driver/ }).click();
  await recipes5.getByLabel('Code', { exact: true }).fill('Z9');
  await recipes5.getByLabel('Driver', { exact: true }).fill('PS-150');
  await until(async () => (await recipes5.getByLabel('Watts', { exact: true }).inputValue()) === '150.5', 'watts read from the site');
  assert.equal(await recipes5.getByLabel('Driver list').inputValue(), 'Driver list 1: PS-100, PS-150, PS-60');
  await recipes5.getByRole('button', { name: 'Preview' }).click();
  await recipes5.getByText('This creates 2 Fixture-Template, 6 Rel-Driver-Eligibility; changes 1 Spec-Driver.').waitFor();
  await recipes5.getByText(/After applying: Generate Spec for each template/).waitFor();
  await shot(p5, 'steps-recipe');
  await recipes5.getByRole('button', { name: 'Add to the changeset' }).click();
  await until(() => {
    const ops = erp.changesets[Object.keys(erp.changesets).filter(name => name.startsWith('CS-2026')).at(-1)]?.ops || [];
    const templates = ops.filter(op => op.op === 'create' && op.doctype === 'ilL-Fixture-Template').map(op => op.values);
    const rows = ops.filter(op => op.op === 'create' && op.doctype === 'ilL-Rel-Driver-Eligibility' && /^TPL-Z9-/.test(op.values.fixture_template));
    const driver = ops.find(op => op.op === 'update' && op.doctype === 'ilL-Spec-Driver' && op.name === 'PS-150');
    return templates.some(values => values.template_code === 'TPL-Z9-TW' && values.template_name === 'Z9 Tunable White 150.5W' && values.driver === 'PS-150')
      && rows.length === 6 && driver?.set?.dimming === 'DALI';
  }, 'the recipe plan autosaved');
  // ---- Speed PDR S4: a library recipe (M2 Swap a driver) deactivates the old rows and adds new ones.
  await p5.getByRole('button', { name: 'Recipes' }).click();
  const library5 = p5.getByRole('dialog', { name: 'Recipes' });
  await library5.getByRole('heading', { name: 'Maintenance', exact: true }).waitFor();
  await library5.getByRole('button', { name: /Swap a driver/ }).click();
  await library5.getByLabel('Driver to replace', { exact: true }).fill('PS-60');
  await library5.getByLabel('New driver', { exact: true }).fill('PS-100');
  await library5.getByRole('button', { name: 'Preview' }).click();
  await library5.getByText(/^This creates \d+ Rel-Driver-Eligibility; deactivates \d+ Rel-Driver-Eligibility\.$/).waitFor();
  await library5.getByText(/After applying: Update the driver-list sets/).waitFor();
  await shot(p5, 'library-recipe');
  await library5.getByRole('button', { name: 'Add to the changeset' }).click();
  await until(() => {
    const ops = erp.changesets[Object.keys(erp.changesets).filter(name => name.startsWith('CS-2026')).at(-1)]?.ops || [];
    const gone = ops.filter(op => op.op === 'deactivate' && op.doctype === 'ilL-Rel-Driver-Eligibility');
    const added = ops.filter(op => op.op === 'create' && op.doctype === 'ilL-Rel-Driver-Eligibility' && op.values.driver_spec === 'PS-100');
    return gone.some(op => op.name === 'ilL-Fixture-Template-TPL-60-PS-60') && added.some(op => op.values.fixture_template === 'TPL-60' && op.values.is_active === 1);
  }, 'the swap autosaved');
  // ---- Speed PDR SD6, C5: the changeset keeps what it was made with, and each recipe's after-steps.
  await until(() => {
    const usage = erp.changesets[Object.keys(erp.changesets).filter(name => name.startsWith('CS-2026')).at(-1)]?.ui?.usage;
    return usage?.recipes?.['RCP-00003'] === 1 && usage.recipes['RCP-00004'] === 1 && usage.sets['RCP-00002'] === 1 && usage.typed > 0
      && usage.after.map(item => item.label).join() === 'Templates for a driver,Swap a driver';
  }, 'usage autosaved with the changeset');
  // ---- Speed PDR C4: save the template's family as a recipe.
  await p5.getByRole('tab', { name: /Fixture-Template/ }).click();
  await p5.getByLabel('Filter rows').fill('TPL-60 Channel');
  await cell(p5, 'Template Name, row 1').click();
  await inspector5.getByRole('button', { name: 'Save family as a recipe…' }).click();
  const familyRecipe = p5.getByRole('dialog', { name: 'Save the family as a recipe' });
  await familyRecipe.getByLabel('Family code').fill('TPL-60');
  await familyRecipe.getByLabel('Recipe name').fill('TPL-60 family');
  await familyRecipe.getByRole('button', { name: 'Save recipe' }).click();
  await p5.getByText('Saved the recipe TPL-60 family: 1 record. Start from it in Recipes.').waitFor();
  const familySaved = erp.calls.filter(call => call.method === 'save_recipe').at(-1).body;
  assert.deepEqual([familySaved.kind, familySaved.family, familySaved.code], ['Records', { doctype: 'ilL-Fixture-Template', name: 'TPL-60' }, 'TPL-60']);
  await p5.getByLabel('Filter rows').fill('');
  // ---- Speed PDR K1-K3: the command palette opens a recipe, ? shows the shortcuts, DocTypes pin.
  await p5.keyboard.press('Control+k');
  const palette = p5.getByRole('dialog', { name: 'Commands' });
  await palette.getByLabel('Type a command, recipe, set or record').fill('swap driver');
  await palette.getByRole('option', { name: /Swap a driver/ }).waitFor();
  await shot(p5, 'palette');
  await p5.keyboard.press('Enter');
  const viaPalette = p5.getByRole('dialog', { name: 'Recipes' });
  await viaPalette.getByLabel('Driver to replace', { exact: true }).waitFor();
  await viaPalette.getByRole('button', { name: 'Close' }).click();
  await p5.evaluate(() => document.activeElement?.blur());
  await p5.keyboard.press('?');
  const sheet = p5.getByRole('dialog', { name: 'Keyboard shortcuts' });
  await sheet.getByText('Fill down').waitFor();
  await sheet.getByRole('button', { name: 'Close' }).click();
  await p5.getByRole('button', { name: 'Recent: ilL-Fixture-Template' }).waitFor();
  await p5.getByRole('button', { name: 'Pin ilL-Fixture-Template' }).first().click();
  await p5.getByRole('button', { name: 'Pinned: ilL-Fixture-Template' }).waitFor();
  // ---- Speed PDR D4, D7: freeze another column, keep the columns shown as a view, bring it back.
  await p5.getByRole('tab', { name: /Fixture-Template/ }).click();
  const pinnedHead = async () => (await p5.locator('table.grid thead th.is-pinned').allTextContents()).join('|');
  await p5.getByRole('button', { name: 'Views' }).click();
  await p5.getByLabel('Frozen column').selectOption({ label: 'Template Name' });
  await until(async () => (await pinnedHead()).startsWith('Template Name'), 'Template Name is frozen');
  await p5.getByLabel('Find a column').fill('is active');
  const headCount = async () => p5.locator('table.grid thead th:not(.grid-rowhead)').count();
  await until(async () => (await headCount()) === 2, 'the frozen column and Is Active');
  await p5.getByRole('button', { name: 'Views' }).click();
  await p5.getByLabel('View name').fill('Active only');
  await p5.getByRole('button', { name: 'Save view' }).click();
  await p5.getByText('Saved the view Active only. Views ▾ brings it back on this device.').waitFor();
  const stored = await p5.evaluate(() => JSON.parse(localStorage.getItem('ill-catalog-studio-layout')).views['ilL-Fixture-Template']);
  assert.deepEqual(stored.map(view => [view.name, view.columns, view.frozen]), [['Active only', ['is_active'], 'template_name']]);
  await shot(p5, 'saved-view');
  await p5.getByRole('button', { name: 'Views' }).click();
  await p5.getByRole('menuitem', { name: 'Show every column again' }).click();
  await until(async () => (await headCount()) > 2 && !(await pinnedHead()).startsWith('Template Name'), 'every column again');
  await p5.getByRole('button', { name: 'Views' }).click();
  await p5.getByRole('menuitem', { name: 'Active only' }).click();
  await until(async () => (await headCount()) === 2 && (await pinnedHead()).startsWith('Template Name'), 'the view is back');
  await p5.getByRole('button', { name: 'Views' }).click();
  await p5.getByRole('menuitem', { name: 'Show every column again' }).click();
  // ---- Speed PDR D5: "={pattern}" typed in a cell opens the pattern fill; the cell keeps its value.
  // Not the row filter: the typed "=" text would hide the row it filters on.
  const nameLabel = await p5.locator('input[aria-label^="Template Name, row"]').evaluateAll(list => list.find(input => input.value === 'TPL-60 Channel')?.getAttribute('aria-label'));
  const nameCell = cell(p5, nameLabel);
  await nameCell.fill('={template_code} Special');
  await nameCell.press('Enter');
  const fillFromCell = p5.getByRole('dialog', { name: /^Fill a column from a pattern/ });
  assert.equal(await fillFromCell.getByLabel('Pattern').inputValue(), '{template_code} Special');
  assert.equal(await fillFromCell.getByLabel('Column').inputValue(), 'template_name');
  await fillFromCell.getByText('TPL-60 Special').waitFor();
  await fillFromCell.getByRole('button', { name: 'Cancel' }).click();
  await until(async () => (await nameCell.inputValue()) === 'TPL-60 Channel', 'the cell keeps its value');
  // ---- Speed PDR A5: a JSON list in a child cell, edited as rows.
  await cell(p5, nameLabel).click();
  await inspector5.getByRole('button', { name: 'Edit Values JSON, Allowed Drivers row 1 as rows' }).click();
  const jsonRows = p5.getByRole('dialog', { name: 'Values JSON as rows' });
  await jsonRows.getByRole('button', { name: '+ Add row' }).click();
  await cell(jsonRows, 'value, Values JSON row 1').fill('A');
  await cell(jsonRows, 'label, Values JSON row 1').fill('Amber');
  await shot(p5, 'json-rows');
  await jsonRows.getByRole('button', { name: 'Use these rows' }).click();
  await until(async () => JSON.stringify(JSON.parse(await cell(inspector5, 'Values JSON, Allowed Drivers row 1').inputValue())) === '[{"value":"A","label":"Amber"}]', 'the list is written back');
  // ---- Speed PDR A6: a table cell previews its rows on hover.
  const preview = await p5.locator('table.grid button.grid-table').first().getAttribute('title');
  assert.match(preview, /^1\. PS-100/);
  // ---- Child tables: tick rows, set a column on them, filter, remove; resize; open a row; full screen.
  const allowed = inspector5.locator('.sheet').filter({ has: p5.getByRole('table', { name: 'Allowed Drivers' }) });
  await allowed.getByLabel('Rows to add to Allowed Drivers').fill('6');
  await allowed.getByRole('button', { name: 'Add rows' }).click();
  await allowed.getByText('8 rows', { exact: true }).waitFor();
  await allowed.getByLabel('Tick Allowed Drivers row 3').check();
  await allowed.getByLabel('Tick Allowed Drivers row 8').click({ modifiers: ['Shift'] });
  await allowed.getByText('6 rows ticked').waitFor();
  await allowed.getByRole('button', { name: 'Set a column…' }).click();
  await allowed.getByLabel('Column to set').selectOption({ label: 'Note' });
  await allowed.getByLabel('Value to set').fill('spare');
  await allowed.getByRole('button', { name: 'Set on 6 rows' }).click();
  await until(async () => (await cell(allowed, 'Note, Allowed Drivers row 8').inputValue()) === 'spare', 'the column set on the ticked rows');
  await allowed.getByLabel('Filter Allowed Drivers rows').fill('PS-60');
  await allowed.getByText('1 of 8 rows').waitFor();
  await shot(p5, 'sheet-ticked');
  await allowed.getByLabel('Filter Allowed Drivers rows').fill('');
  await allowed.getByRole('button', { name: 'Remove 6 rows' }).click();
  await allowed.getByText('2 rows', { exact: true }).waitFor();
  assert.equal(await cell(allowed, 'Driver, Allowed Drivers row 2').inputValue(), 'PS-60');
  await allowed.locator('.sheet-scroll').evaluate(element => { element.scrollLeft = 0; });
  const handle = allowed.getByRole('separator', { name: 'Resize Driver column' });
  await handle.scrollIntoViewIfNeeded();
  const box = await handle.boundingBox();
  await p5.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await p5.mouse.down();
  await p5.mouse.move(box.x + box.width / 2 + 90, box.y + box.height / 2, { steps: 5 });
  await p5.mouse.up();
  const widths = await p5.evaluate(() => JSON.parse(localStorage.getItem('ill-catalog-studio-sheet-widths')));
  assert.ok(widths['ilL-Child-Template-Allowed-Driver']?.driver >= 280, `the Driver column is wider: ${JSON.stringify(widths)}`);
  await allowed.getByRole('button', { name: 'Open Allowed Drivers row 1' }).click();
  const rowCard = p5.getByRole('dialog', { name: 'Allowed Drivers row 1' });
  assert.equal(await cell(rowCard, 'Driver, Allowed Drivers row 1').inputValue(), 'PS-100');
  await shot(p5, 'sheet-row');
  await rowCard.getByRole('button', { name: 'Next row' }).click();
  await p5.getByRole('dialog', { name: 'Allowed Drivers row 2' }).getByRole('button', { name: 'Done' }).click();
  await allowed.getByRole('button', { name: '⤢ Full screen' }).click();
  await p5.getByRole('dialog', { name: 'Allowed Drivers, full screen' }).waitFor();
  await shot(p5, 'sheet-full');
  await p5.keyboard.press('Escape');
  await until(async () => (await p5.getByRole('dialog', { name: 'Allowed Drivers, full screen' }).count()) === 0, 'full screen closed');
  // ---- Speed PDR D6: one field across the open DocTypes.
  await p5.getByRole('button', { name: 'Tools ▾' }).click();
  await p5.getByRole('menuitem', { name: 'Set a field across DocTypes…' }).click();
  const fieldAcross = p5.getByRole('dialog', { name: 'Set a field across DocTypes' });
  assert.equal(await fieldAcross.getByLabel('Field').inputValue(), 'is_active');
  await fieldAcross.getByText('0 records will change; 17 already set').waitFor();
  await fieldAcross.getByRole('checkbox', { name: /^Fixture-Template/ }).uncheck();
  await fieldAcross.getByRole('checkbox', { name: /^Rel-Driver-Eligibility/ }).waitFor();
  await fieldAcross.getByRole('checkbox', { name: 'Value' }).uncheck();
  await fieldAcross.getByText('14 records will change').waitFor();
  await shot(p5, 'field-across');
  await fieldAcross.getByRole('button', { name: 'Cancel' }).click();
  // ---- Speed PDR S5: sort and group (D1), compare and make like (CM1, CM2), open related (D3).
  await p5.getByRole('tab', { name: /Spec-Driver/ }).click();
  await until(async () => (await p5.locator('tbody .grid-row').count()) === 4, 'four drivers');
  const shownWatts = async () => Promise.all((await p5.locator('tbody .grid-row').all())
    .map(async row => Number(await row.locator('input[aria-label^="Max Wattage, row"]').inputValue())));
  const unsorted = await shownWatts();
  await p5.getByRole('button', { name: /^Sort by Max Wattage/ }).click();
  await until(async () => JSON.stringify(await shownWatts()) === JSON.stringify([...unsorted].sort((a, b) => a - b)), 'sorted ascending');
  await p5.getByRole('button', { name: /^Sort by Max Wattage/ }).click();
  await until(async () => JSON.stringify(await shownWatts()) === JSON.stringify([...unsorted].sort((a, b) => b - a)), 'sorted descending');
  await p5.getByLabel('Group by').selectOption('input_voltage_min');
  // Earlier flows changed the voltages to 110, 115 and 115 (the fourth stays 100): one header per value.
  await until(async () => (await p5.locator('tbody .grid-group').allTextContents()).join('|') === '100 · 1 row|110 · 1 row|115 · 2 rows', 'grouped by input voltage');
  await shot(p5, 'grid-sort-group');
  await p5.getByLabel('Group by').selectOption('');
  await p5.getByRole('button', { name: /^Sort by Max Wattage/ }).click();
  await until(async () => JSON.stringify(await shownWatts()) === JSON.stringify(unsorted), 'the sort is cleared');
  const sourceWatts = unsorted[0];
  await p5.getByLabel('Select row 1').check();
  await p5.getByLabel('Select row 2').check();
  await p5.getByRole('button', { name: 'Row tools' }).click();
  await p5.getByRole('menuitem', { name: 'Compare 2 rows…' }).click();
  const compare = p5.getByRole('dialog', { name: 'Compare 2 ilL-Spec-Driver records' });
  await compare.getByLabel('Copy Max Wattage').check();
  await shot(p5, 'compare');
  await compare.getByRole('button', { name: 'Copy 1 field to 1 record' }).click();
  await until(async () => Number(await cell(p5, 'Max Wattage, row 2').inputValue()) === sourceWatts, 'make like copied the wattage');
  await p5.getByLabel('Select row 3').check();
  await p5.getByLabel('Select row 4').check();
  await p5.getByRole('button', { name: 'Row tools' }).click();
  await p5.getByRole('menuitem', { name: 'Open related to 4 rows…' }).click();
  const related = p5.getByRole('dialog', { name: 'Related to 4 ilL-Spec-Driver rows' });
  const inbound = related.getByRole('list', { name: 'Records that link to these' });
  await inbound.getByText('ilL-Rel-Driver-Eligibility').waitFor();
  assert.deepEqual(lastCall('related').body.names.sort(), ['PS-100', 'PS-150', 'PS-60'], 'new records are not looked up');
  await related.getByRole('list', { name: 'Records these link to' }).getByText('Item').waitFor();
  await shot(p5, 'open-related');
  await inbound.getByRole('listitem').filter({ hasText: 'ilL-Fixture-Template' }).getByRole('button', { name: /^Open \d+ records?$/ }).click();
  await until(async () => (await p5.getByRole('tab', { name: /Fixture-Template/ }).getAttribute('aria-selected')) === 'true', 'the linking template opened');
  // ---- Speed PDR S6: Retire family (LC1) on TPL-60 and Change status (LC3) on the drivers.
  await cell(p5, 'Template Name, row 1').click();
  await inspector5.getByRole('button', { name: 'Retire family…' }).click();
  const retireDialog = p5.getByRole('dialog', { name: 'Retire TPL-60' });
  const retireList = retireDialog.getByRole('list', { name: 'Records to retire' });
  await retireList.getByText('ilL-Rel-Driver-Eligibility').waitFor();
  await retireDialog.getByText('1 Quotation').waitFor();
  await retireDialog.getByLabel('Also turn off the enabled Items whose code contains').check();
  await retireDialog.getByLabel('Item code contains').fill('PS-60');
  await retireDialog.getByText('1 Item', { exact: true }).waitFor();
  await shot(p5, 'retire-family');
  await retireDialog.getByRole('button', { name: 'Add to the changeset' }).click();
  await until(() => {
    const ops = erp.changesets[Object.keys(erp.changesets).filter(name => name.startsWith('CS-2026')).at(-1)]?.ops || [];
    // A record with other edits is deactivated inside its update.
    const off = ops.filter(op => op.op === 'deactivate' || op.set?.is_active === 0 || op.set?.disabled === 1).map(op => `${op.doctype} ${op.name}`);
    return off.includes('ilL-Fixture-Template TPL-60') && off.includes('Item PS-60')
      && ops.some(op => op.doctype === 'ilL-Rel-Driver-Eligibility' && op.name === 'ilL-Fixture-Template-TPL-60-PS-60' && ['deactivate', 'update'].includes(op.op));
  }, 'the retire autosaved');
  await p5.getByRole('tab', { name: /Spec-Driver/ }).click();
  await p5.getByLabel('Select all rows').check();
  await p5.getByRole('button', { name: 'Row tools' }).click();
  await p5.getByRole('menuitem', { name: 'Change status of 4 rows…' }).click();
  const statusDialog = p5.getByRole('dialog', { name: 'Change status of 4 rows' });
  await statusDialog.getByLabel('New status').selectOption('Inactive');
  await shot(p5, 'change-status');
  await statusDialog.getByRole('button', { name: /^Change \d+ rows?$/ }).click();
  await until(() => {
    const ops = erp.changesets[Object.keys(erp.changesets).filter(name => name.startsWith('CS-2026')).at(-1)]?.ops || [];
    return ['PS-100', 'PS-150'].every(name => ops.some(op => op.doctype === 'ilL-Spec-Driver' && op.name === name && (op.op === 'deactivate' || op.set?.is_active === 0)));
  }, 'the drivers are deactivated');
  // ---- Speed PDR S7: match files by name (G1), reuse a file on the site (G2), fill from a pattern
  // (D5, H3) and the long-text editor (H2).
  const latestOps = () => erp.changesets[Object.keys(erp.changesets).filter(name => name.startsWith('CS-2026')).at(-1)]?.ops || [];
  await p5.getByRole('button', { name: 'Tools ▾' }).click();
  await p5.getByRole('menuitem', { name: 'Match files to records…' }).click();
  const matchDialog = p5.getByRole('dialog', { name: 'Match files to records' });
  await matchDialog.getByLabel('Choose files').setInputFiles([
    { name: 'ps-60.png', mimeType: 'image/png', buffer: Buffer.from('png') },
    { name: 'readme.txt', mimeType: 'text/plain', buffer: Buffer.from('text') },
  ]);
  await matchDialog.getByRole('cell', { name: 'ps-60.png' }).waitFor();
  await matchDialog.getByText('1 file matched no record').waitFor();
  await shot(p5, 'match-files');
  await matchDialog.getByRole('button', { name: 'Upload 1 file and fill 1 field' }).click();
  await until(() => latestOps().some(op => op.doctype === 'Item' && op.name === 'PS-60' && op.set?.image === '/private/files/ps-60.png'), 'the matched file in the Item');
  await p5.getByRole('tab', { name: /^Item/ }).click();
  await p5.getByRole('button', { name: 'Show row 1' }).click();
  await inspector5.getByRole('button', { name: 'Use an existing file for Image' }).click();
  const pickDialog = p5.getByRole('dialog', { name: /^Use a file already on the site/ });
  await pickDialog.getByLabel('Search files by name').fill('ps-60');
  await pickDialog.getByRole('button', { name: /PS-60_LIT\.png/ }).waitFor();
  assert.equal(await pickDialog.getByText('PS-60 Spec.pdf').count(), 0, 'an image field lists images only');
  assert.equal(lastCall('files').query.images, '1');
  await shot(p5, 'pick-file');
  await pickDialog.getByRole('button', { name: /PS-60_LIT\.png/ }).click();
  await until(() => latestOps().some(op => op.doctype === 'Item' && op.name === 'PS-60' && op.set?.image === '/files/PS-60_LIT.png'), 'the picked file in the Item');
  await p5.getByRole('tab', { name: /Spec-Driver/ }).click();
  await p5.getByRole('button', { name: 'Row tools' }).click();
  await p5.getByRole('menuitem', { name: /^Fill a column from a pattern/ }).click();
  const fillDialog = p5.getByRole('dialog', { name: /^Fill a column from a pattern · 4 rows$/ });
  await fillDialog.getByLabel('Column').selectOption('dali_address');
  await fillDialog.getByLabel('Pattern').fill('{nope}');
  await fillDialog.getByText('has no field {nope}').waitFor();
  await fillDialog.getByLabel('Pattern').fill('{item}-{input_voltage_min}V');
  await fillDialog.getByRole('cell', { name: 'PS-60-115V' }).or(fillDialog.getByRole('cell', { name: /^PS-60-\d+V$/ })).first().waitFor();
  await shot(p5, 'fill-pattern');
  await fillDialog.getByRole('button', { name: /^Fill \d+ rows?$/ }).click();
  await until(() => latestOps().some(op => op.doctype === 'ilL-Spec-Driver' && op.name === 'PS-100' && /^PS-100-\d+V$/.test(op.set?.dali_address || '')), 'the pattern filled the drivers');
  await p5.getByRole('tab', { name: /Fixture-Template/ }).click();
  await p5.getByRole('button', { name: 'Show row 1' }).click();
  await inspector5.getByRole('button', { name: 'Edit Notes in a larger editor' }).click();
  const textDialog = p5.getByRole('dialog', { name: /^Notes · / });
  await textDialog.getByLabel('Notes', { exact: true }).fill('Retired in favour of TPL-61.');
  await textDialog.getByText('28 characters · changed').waitFor();
  await shot(p5, 'long-text');
  await textDialog.getByRole('button', { name: 'Use this text' }).click();
  await until(() => latestOps().some(op => op.name === 'TPL-60' && op.set?.notes === 'Retired in favour of TPL-61.'), 'the notes saved');
  await seventh.close();

  // ---- Tablet PDR, iPad portrait (820 px): one pane at a time, DocTypes in a drawer.
  const { context: tablet, page: pad } = await open('/catalog-studio', { device: ipad(820, 1180) });
  const studio = pad.locator('.studio');
  await until(async () => /\bis-narrow\b/.test(await studio.getAttribute('class')), 'narrow mode');
  assert.match(await studio.getAttribute('class'), /\bis-touch\b/);
  assert.equal(await studio.evaluate(el => getComputedStyle(el).getPropertyValue('--fs').trim()), '15px', 'touch starts at 15 px text');
  const topBar = await pad.locator('.studio-top').boundingBox();
  assert.ok(topBar.height <= 64, `one-row top bar, got ${topBar.height}`);
  await pad.getByRole('button', { name: 'Show DocTypes' }).click();
  const drawer = pad.getByRole('dialog', { name: 'DocTypes' });
  await drawer.getByRole('button', { name: 'Open ilL-Spec-Driver records' }).click();
  await pad.getByRole('dialog', { name: 'Open ilL-Spec-Driver records' }).getByRole('button', { name: 'Open all matching (up to 200)' }).click();
  await until(async () => (await pad.locator('tbody .grid-row').count()) >= 3, 'rows on the iPad');
  await until(async () => !(await drawer.count()), 'the drawer closes');
  assert.equal(await pad.getByRole('complementary', { name: 'Inspector' }).count(), 0, 'grid view shows the grid alone');
  await pad.getByRole('button', { name: 'Show row 1' }).click();
  const padInspector = pad.getByRole('complementary', { name: 'Inspector' });
  await padInspector.waitFor();
  assert.equal(await pad.locator('.grid-scroll').count(), 0, 'record view shows the record alone');
  const padBox = await padInspector.boundingBox();
  assert.ok(padBox.width >= 800, `the record gets the full width, got ${padBox.width}`);
  for (const name of ['Electrical', 'Controls']) await padInspector.getByRole('button', { name: new RegExp(`^${name}`) }).waitFor();
  await padInspector.getByText('1 of', { exact: false }).waitFor();
  await padInspector.getByRole('button', { name: 'Next record' }).click();
  await padInspector.getByText(/^2 of \d+$/).waitFor();
  // depends_on: DALI Address shows only when Dimming is DALI.
  assert.equal(await padInspector.getByLabel('DALI Address', { exact: true }).count(), 0);
  await padInspector.getByText(/Show hidden fields \(1\)/).waitFor();
  await padInspector.getByLabel('Dimming', { exact: true }).selectOption('DALI');
  await padInspector.getByLabel('DALI Address', { exact: true }).waitFor();
  // Sections fold, and a chip narrows the fields to the changed one.
  const electrical = padInspector.getByRole('button', { name: /^Electrical/ });
  await electrical.click();
  assert.equal(await electrical.getAttribute('aria-expanded'), 'false');
  assert.equal(await padInspector.getByLabel('Max Wattage', { exact: true }).count(), 0, 'a folded section hides its fields');
  await electrical.click();
  await padInspector.getByRole('button', { name: /^Changed 1$/ }).click();
  assert.equal(await padInspector.getByLabel('Max Wattage', { exact: true }).count(), 0);
  await padInspector.getByLabel('Dimming', { exact: true }).waitFor();
  await padInspector.getByRole('button', { name: 'All', exact: true }).click();
  await padInspector.getByRole('button', { name: 'Record actions' }).click();
  await pad.locator('.record-actions').getByRole('button', { name: 'Reload from ERPNext' }).waitFor();
  await pad.keyboard.press('Escape');
  await padInspector.getByRole('button', { name: '‹ Grid' }).click();
  await pad.locator('.grid-scroll').waitFor();
  await shot(pad, 'ipad-portrait');
  await tablet.close();

  // ---- iPad landscape (1180 px): a rail, the grid and a 420 px Inspector; drag it wider; Aa.
  const { context: wideTablet, page: land } = await open('/catalog-studio', { device: ipad(1180, 820) });
  await until(async () => /\bis-medium\b/.test(await land.locator('.studio').getAttribute('class')), 'medium mode');
  await land.locator('.explorer-rail').getByRole('button', { name: 'Show DocTypes' }).click();
  await land.getByRole('dialog', { name: 'DocTypes' }).getByRole('button', { name: 'Open ilL-Spec-Driver records' }).click();
  await land.getByRole('dialog', { name: 'Open ilL-Spec-Driver records' }).getByRole('button', { name: 'Open all matching (up to 200)' }).click();
  await until(async () => (await land.locator('tbody .grid-row').count()) >= 3, 'rows in landscape');
  await land.getByRole('button', { name: 'Show row 1' }).click();
  const landInspector = land.getByRole('complementary', { name: 'Inspector' });
  await landInspector.waitFor();
  const before = await landInspector.boundingBox();
  assert.ok(Math.abs(before.width - 420) <= 2, `420 px Inspector, got ${before.width}`);
  assert.ok((await land.locator('.grid-scroll').boundingBox()).width >= 600, 'the grid keeps room beside it');
  const splitter = land.getByRole('separator', { name: 'Resize the inspector' });
  await splitter.focus();
  await land.keyboard.press('ArrowLeft');
  await until(async () => Math.abs((await landInspector.boundingBox()).width - 440) <= 2, 'a wider Inspector');
  await land.getByRole('button', { name: 'More' }).click();
  await land.getByRole('button', { name: 'Larger text' }).click();
  await until(async () => (await land.locator('.studio').evaluate(el => getComputedStyle(el).getPropertyValue('--fs').trim())) === '16px', 'larger text');
  const prefs = JSON.parse(await land.evaluate(() => localStorage.getItem('ill-catalog-studio-layout')));
  assert.equal(prefs.font, 16);
  assert.equal(prefs.inspectorWidth.medium, 440);
  await shot(land, 'ipad-landscape');
  await wideTablet.close();

  // ---- Readiness worklist: every report's records in one list, ticked and opened, a field jump, and
  // the fixed record gone after Apply. Its own mock ERP, so the earlier flows' edits don't matter.
  const ready = createMockErp();
  const readyCalls = (refresh = '0') => ready.calls.filter(call => call.method === 'readiness' && call.query.refresh === refresh).map(call => call.query.source);
  const { context: readyContext, page: work } = await open('/catalog-studio?readiness=1', { mock: ready });
  const worklist = work.getByRole('dialog', { name: 'Readiness worklist' });
  await worklist.waitFor();
  await until(async () => (await worklist.locator('tbody tr').count()) === 3, 'three records');
  await worklist.getByText('Products: This report could not be read: timeout').waitFor();
  assert.deepEqual(readyCalls().sort(), ['cad', 'products'], 'the slower reports are off until turned on');
  assert.deepEqual(await worklist.locator('tbody tr .readiness-record > :first-child').allTextContents(), ['GONE-1', 'TPL-60 Channel', 'PS-150']);
  await worklist.getByText('Not found: renamed, deleted or not visible to you').waitFor();
  await until(async () => /Readiness\s*2/.test(await work.locator('.top-actions').getByRole('button', { name: /^Readiness/ }).textContent()), 'two records with errors on the badge');
  await worklist.getByRole('button', { name: /^Spec sheet/ }).click();
  await until(() => readyCalls().includes('spec_sheet'), 'the spec sheet report read on demand');
  await until(async () => /Spec sheet 1/.test(await worklist.locator('tbody tr', { hasText: 'TPL-60' }).textContent()), 'TPL-60 in two reports');
  await worklist.getByLabel('In 2+ reports').check();
  await until(async () => (await worklist.locator('tbody tr').count()) === 1, 'only the record in two reports');
  await worklist.getByLabel('In 2+ reports').uncheck();
  await worklist.getByRole('button', { name: /^Spec sheet/ }).click();
  await worklist.getByRole('button', { name: 'Linear fixtures' }).click();
  await until(async () => (await worklist.locator('tbody tr').count()) === 1, 'linear fixtures only');
  await worklist.getByRole('button', { name: 'Linear fixtures' }).click();
  await shot(work, 'readiness');
  await worklist.getByRole('checkbox', { name: 'Tick every record shown (2)' }).check();
  await worklist.getByRole('button', { name: 'Open 2 records in the Studio' }).click();
  await worklist.waitFor({ state: 'detached' });
  await until(async () => /Fixture-Template\s*1/.test(await work.locator('.tabs').textContent()) && /Spec-Driver\s*1/.test(await work.locator('.tabs').textContent()), 'both records opened');
  await work.getByText('Opened 2 records from the readiness worklist.').waitFor();

  await work.locator('.top-actions').getByRole('button', { name: /^Readiness/ }).click();
  await until(async () => (await worklist.locator('tbody .chip', { hasText: 'open' }).count()) === 2, 'open records marked');
  assert.equal(await worklist.getByRole('button', { name: 'Open in the Studio' }).isDisabled(), true, 'nothing ticked any more');
  await worklist.locator('tbody tr', { hasText: 'TPL-60' }).getByRole('button', { name: 'Notes' }).click();
  const readyInspector = work.getByRole('complementary', { name: 'Inspector' });
  await until(async () => /TPL-60/.test(await readyInspector.locator('h2').textContent()), 'TPL-60 in the Inspector');
  const notes = readyInspector.locator('textarea[id^="f-"][id$="-notes"]');
  await until(() => notes.isVisible(), 'the Notes field in view');
  await notes.fill('Drafted for AutoCAD');
  await until(async () => /No problems/.test(await work.locator('.check-state').textContent()), 'a clean check');
  await work.getByRole('button', { name: /Review & apply \(1\)/ }).click();
  const readyReview = work.getByRole('dialog', { name: 'Review and apply' });
  await readyReview.getByRole('button', { name: 'Apply 1 change' }).click();
  await readyReview.getByText(/Applied/).first().waitFor();
  assert.equal(ready.db['ilL-Fixture-Template']['TPL-60'].record.notes, 'Drafted for AutoCAD');
  await until(() => readyCalls('1').length === 2, 'the reports read again after Apply');
  assert.deepEqual(readyCalls('1').sort(), ['cad', 'products'], 'a report turned off is not read again');
  await readyReview.getByRole('button', { name: 'Close' }).click();
  await until(async () => /Readiness\s*1/.test(await work.locator('.top-actions').getByRole('button', { name: /^Readiness/ }).textContent()), 'one record with errors left');
  await work.locator('.top-actions').getByRole('button', { name: /^Readiness/ }).click();
  await until(async () => (await worklist.locator('tbody tr').count()) === 2, 'the fixed record gone');
  assert.equal(await worklist.locator('tbody tr', { hasText: 'TPL-60' }).count(), 0);
  await readyContext.close();

  assert.deepEqual(errors, []);
  console.log('Catalog Studio browser flows passed.');
} finally {
  await browser.close();
}
