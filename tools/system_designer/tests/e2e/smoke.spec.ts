import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test, type Page } from '@playwright/test';

// Smoke test of the committed bundle exactly as the portal template loads it.
const OUT = resolve(import.meta.dirname, '../../../../illumenate_lighting/public/system_designer');
// HTTPS like the portal: crypto.randomUUID needs a secure context.
const ORIGIN = 'https://portal.test';
// Wide enough that the power board keeps the run pool beside the cabinets with the Checks panel open, so
// both ends of a drag are on screen: a synthetic drag does not autoscroll the way a person's does.
test.use({ viewport: { width: 1440, height: 900 } });
const EXPANSION = JSON.parse(
  readFileSync(resolve(import.meta.dirname, '../../packages/core-schemas/fixtures/open-design/expected.json'), 'utf8'),
);
const CATALOG = JSON.parse(
  readFileSync(resolve(import.meta.dirname, '../../packages/core-schemas/fixtures/catalog/payload.json'), 'utf8'),
);
const OPEN = {
  schedule: {
    name: 'SCH-0001',
    schedule_name: 'Test house',
    version: 1,
    is_locked: false,
    status: 'Draft',
    project: null,
  },
  ...EXPANSION,
  design: null,
  design_meta: null,
  reconcile: null,
  catalog_hash: 'c'.repeat(64),
  review_requirement: { required: false, reasons: [], satisfied: true },
  permissions: { can_edit: true, can_review: false, can_view_pricing: false },
  settings: { terms_text: 'Design aid. Verify against product documentation and local code.' },
  newer_version: null,
};

async function serve(page: Page) {
  await page.route(`${ORIGIN}/**`, async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/method/x.open_design')
      return route.fulfill({ json: { message: { success: true, data: OPEN } } });
    if (path === '/api/method/x.get_catalog')
      return route.fulfill({ json: { message: { success: true, data: { hash: OPEN.catalog_hash, ...CATALOG } } } });
    // The designer saves by itself when the step changes (SD-1.4).
    if (path === '/api/method/x.save_design')
      return route.fulfill({
        json: {
          message: {
            success: true,
            data: {
              name: 'SYSD-1',
              revision: 'A',
              modified: '2026-10-09 12:00:00',
              build_hash: 'b'.repeat(64),
              summary: {},
            },
          },
        },
      });
    if (path === '/api/method/x.list_comments')
      return route.fulfill({ json: { message: { success: true, data: [] } } });
    if (path === '/api/method/x.log_event')
      return route.fulfill({ json: { message: { success: true, data: { event_key: null } } } });
    if (path === '/api/method/x.eligible_supplies')
      return route.fulfill({
        json: {
          message: {
            success: true,
            data: [{ catalog_id: 'drv:TEST-PSU-96', item_code: 'TEST-PSU-96', rank: 2, location_rating: 'Dry' }],
          },
        },
      });
    if (path === '/portal/schedules/SCH-0001/design') {
      return route.fulfill({
        contentType: 'text/html',
        body: `<!doctype html><link rel="stylesheet" href="/assets/illumenate_lighting/system_designer/designer.css">
<div id="ill-system-designer-root"></div>
<script type="module">
import "/assets/illumenate_lighting/system_designer/designer.js";
window.IllSystemDesigner.mount(document.getElementById("ill-system-designer-root"), {schedule: "SCH-0001", csrfToken: "t", apiBase: "/api/method/x"});
</script>`,
      });
    }
    const file = path.replace('/assets/illumenate_lighting/system_designer/', '');
    const body = readFileSync(resolve(OUT, file));
    const type = file.endsWith('.css') ? 'text/css' : file.endsWith('.ttf') ? 'font/ttf' : 'text/javascript';
    return route.fulfill({ body, contentType: type });
  });
}

test('the committed bundle opens a schedule in the guided shell', async ({ page }) => {
  await serve(page);
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text());
  });
  await page.goto(`${ORIGIN}/portal/schedules/SCH-0001/design`);
  await expect(page.getByRole('heading', { name: 'ilLumenate System Designer' })).toBeVisible();
  await expect(page.getByTestId('schedule-name')).toHaveText('Test house · Version 1');
  await page.getByRole('button', { name: 'Accept and continue' }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.getByTestId('design-size')).toContainText('runs in');
  await page.getByRole('button', { name: 'Continue' }).click();
  await expect(page.getByRole('heading', { name: 'Spaces', level: 2 })).toBeVisible();
  expect(errors).toEqual([]);
});

test('runs are dragged onto a supply output on the power board', async ({ page }) => {
  await serve(page);
  await page.goto(`${ORIGIN}/portal/schedules/SCH-0001/design`);
  await page.getByRole('button', { name: 'Accept and continue' }).click();
  await page.getByRole('button', { name: 'Spaces' }).click();
  await page.getByTestId('space-space-kitchen').getByRole('button', { name: 'Add cabinet' }).click();
  await page.getByRole('button', { name: 'Power' }).click();
  await page.getByTestId('board-C-1').getByRole('button', { name: 'Add supply' }).click();
  await page.getByRole('button', { name: 'Add Test 96 W supply' }).click();
  // The schedule's own supplies (PS-1, PS-2) arrive already carrying the linear runs; the one added here is
  // PS-3. The wet tape run stays in the pool: no wire in the test catalog reaches it.
  await expect(page.getByTestId('assigned-count')).toContainText('5 of');
  await page.getByTestId('pool-d1group:1:2').dragTo(page.getByTestId('output-PS-3-OUT1'));
  await expect(page.getByTestId('output-PS-3-OUT1')).toContainText('TEST-TN-24-30K-6FT.1 · 26.4 W');
  await expect(page.getByTestId('assigned-count')).toContainText('6 of');
  // A 43.3 W run fits beside it; a 40 W one would pass the 76.8 W usable rating and is refused with the reason.
  await page.getByTestId('pool-b1tape:1:2').dragTo(page.getByTestId('output-PS-3-OUT1'));
  await page.getByTestId('pool-c1sheet:1:2').dragTo(page.getByTestId('output-PS-3-OUT1'));
  await expect(page.locator('.ill-sd__error[role="alert"]')).toHaveText(
    'PS-3/OUT1 would carry 109.7 W of its 76.8 W usable',
  );
});

test('the Check step runs the engine in a worker and sizes an assigned run', async ({ page }) => {
  await serve(page);
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto(`${ORIGIN}/portal/schedules/SCH-0001/design`);
  await page.getByRole('button', { name: 'Accept and continue' }).click();
  await page.getByRole('button', { name: 'Spaces' }).click();
  await page.getByTestId('space-space-kitchen').getByRole('button', { name: 'Add cabinet' }).click();
  await page.getByRole('button', { name: 'Power' }).click();
  await page.getByTestId('board-C-1').getByRole('button', { name: 'Add supply' }).click();
  await page.getByRole('button', { name: 'Add Test 96 W supply' }).click();
  await page.getByTestId('pool-d1group:1:2').dragTo(page.getByTestId('output-PS-3-OUT1'));
  await page.getByRole('navigation', { name: /Design steps|Design tabs/ }).getByRole('button', { name: 'Check' }).click();
  await expect(page.getByTestId('result-a1linear:1:1')).toContainText('18/2 CL3R');
  await expect(page.getByTestId('check-UNRESOLVED_REF-PS-1')).toContainText('PS-1 is not on a panel circuit yet.');
  expect(errors).toEqual([]);
});

async function assignOneRun(page: Page) {
  await page.getByRole('button', { name: 'Accept and continue' }).click();
  await page.getByRole('button', { name: 'Spaces' }).click();
  await page.getByTestId('space-space-kitchen').getByRole('button', { name: 'Add cabinet' }).click();
  await page.getByRole('button', { name: 'Power' }).click();
  await page.getByTestId('board-C-1').getByRole('button', { name: 'Add supply' }).click();
  await page.getByRole('button', { name: 'Add Test 96 W supply' }).click();
  await page.getByTestId('pool-d1group:1:2').dragTo(page.getByTestId('output-PS-3-OUT1'));
}

test('the Views step draws the riser in a worker and downloads a PDF with its fonts', async ({ page }) => {
  await serve(page);
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto(`${ORIGIN}/portal/schedules/SCH-0001/design`);
  await assignOneRun(page);
  await page.getByRole('navigation', { name: /Design steps|Design tabs/ }).getByRole('button', { name: 'Views' }).click();
  await page.getByRole('button', { name: 'Draw riser' }).click();
  await expect(page.getByRole('img', { name: /Riser sheet/ })).toBeVisible();
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Download PDF' }).click();
  const file = await download;
  // Changing step saved the design (the fake server calls it revision A), so the file carries that revision.
  expect(file.suggestedFilename()).toBe('ilLumenate-System-Designer_SCH-0001_revA_Tabloid.pdf');
  const bytes = readFileSync((await file.path())!);
  expect(bytes.subarray(0, 5).toString()).toBe('%PDF-');
  await expect(page.getByTestId('views-notice')).toHaveText('Downloaded. Save the design to keep its drawings on it.');
  expect(errors).toEqual([]);
});

test('a dealer turns on engineering mode and edits equipment in the grid', async ({ page }) => {
  await serve(page);
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto(`${ORIGIN}/portal/schedules/SCH-0001/design`);
  await assignOneRun(page);
  await page.getByRole('button', { name: 'View', exact: true }).click();
  await page.getByRole('menuitemcheckbox', { name: 'Engineering tools' }).click();
  await page.getByRole('navigation', { name: /Design steps|Design tabs/ }).getByRole('button', { name: 'Grids' }).click();
  await page.getByRole('tab', { name: 'Equipment' }).click();
  const grid = page.getByTestId('grid-equipment');
  await expect(grid.getByRole('gridcell', { name: 'PS-1', exact: true })).toBeVisible();
  await grid.getByRole('gridcell', { name: '1', exact: true }).first().dblclick();
  await page.keyboard.type('2');
  await page.keyboard.press('Enter');
  await expect(grid.getByRole('gridcell', { name: '2', exact: true }).first()).toBeVisible();
  expect(errors).toEqual([]);
});
