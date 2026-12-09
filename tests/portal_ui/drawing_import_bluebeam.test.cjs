// Bluebeam WP5/WP6: a PDF marked up in Revu on the schedule page and in the Desk import dialog.
const { test, afterEach } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { JSDOM } = require('jsdom');
const jquery = require('jquery');
const { TEMPLATE, read } = require('./schedule_source.cjs');

const DESK = fs.readFileSync(path.join(__dirname, '../../illumenate_lighting/public/js/desk_drawing_import.js'), 'utf8');
const BASE = 'illumenate_lighting.illumenate_lighting.portal.drawing_import.';
const CONTEXT = { schedule_name: 'S-1', schedule_modified: 'rev-1', drawing_import: true, lines: [], i18n: {} };
const opened = [];
afterEach(() => { while (opened.length) opened.pop().window.close(); });

const MARKUPS = {
  kit_version: '0.1.0',
  counts: { run: 3, fixture: 1, other: 1 },
  read: { runs: 2, fixtures: 1 },
  pages: [
    { page: 1, sheet: 'E-101', label: 'E-101', scale: 'declared', counts: { run: 2, fixture: 1 }, ignored: 2 },
    { page: 2, sheet: 'P2', label: null, scale: 'unverified', counts: { run: 1 }, ignored: 0 },
  ],
  ignored: [{ page: 1, subject: '<img src=x onerror=alert(1)>', count: 2 }],
  issues: [
    { code: 'BB_NO_SCALE', severity: 'error', ref: 'Page 2 markup 1', page: 2, text: 'IL Run HD27: no scale applies' },
    { code: 'BB_LENGTH_MISMATCH', severity: 'warning', ref: 'L1-01', page: 1, text: 'Run L1-01: measured 72 in' },
    { code: 'BB_IGNORED_MARKUPS', severity: 'info', ref: 'drawing', page: null, text: '2 markups without an IL Subject were ignored' },
  ],
};

const PREVIEW = {
  success: true,
  source: { tool: 'bluebeam', version: '0.1.0' },
  rows: [
    { id: 'L1-01', fixture_type: 'L1', style: 'HD 27K', drawn_length_in: 72, action: 'add', status: 'ok', messages: [] },
    { id: 'Page 2 markup 1', fixture_type: '', family: 'MARKUP', style: 'IL Run HD27', status: 'error', messages: ['no scale'], parts: [] },
  ],
  other_lines: [],
  removals: [],
  counts: { ok: 1, needs_choice: 0, error: 1, add: 1, update: 0, unchanged: 0, remove: 0 },
  warnings: [],
  blocking: [],
  markups: MARKUPS,
};

function respond(call, message) {
  call.callback({ message });
  if (call.always) call.always();
}

function page() {
  const dom = new JSDOM(
    `<body><div id="importDrawingModal">
      <input type="file" id="importDrawingFile"><input type="file" id="importDrawingPlan"><a href="#" id="importDrawingReceipt"></a>
      <div id="importDrawingWarnings" hidden></div><p id="importDrawingCounts"></p>
      <div id="importDrawingPreview" hidden><table><tbody id="importDrawingRows"></tbody></table></div>
      <div id="importDrawingRemoveWrap" hidden><input type="checkbox" id="importDrawingRemove"><label id="importDrawingRemoveLabel"></label></div>
      <div id="importDrawingVersionWrap" hidden><input type="checkbox" id="importDrawingVersion"></div>
      <div id="importDrawingError" hidden></div>
      <p id="importDrawingSource" hidden></p>
      <div id="importDrawingSheets" hidden><table><tbody id="importDrawingSheetRows"></tbody></table></div>
      <div id="importDrawingMarkups" hidden><p id="importDrawingMarkupSummary"></p><table><tbody id="importDrawingMarkupRows"></tbody></table><ul id="importDrawingMarkupIssues"></ul></div>
      <div id="importDrawingLayers" hidden><table><tbody id="importDrawingLayerRows"></tbody></table></div>
      <div id="importDrawingCustom" hidden><table><tbody id="importDrawingCustomRows"></tbody></table></div>
      <div id="importDrawingStyles" hidden><table><tbody id="importDrawingStyleRows"></tbody></table></div>
      <div id="importDrawingGroups" hidden><div id="importDrawingGroupList"></div></div>
      <button type="button" id="importDrawingRefresh" hidden></button>
      <button type="button" id="importDrawingConfirm" disabled></button></div>
    <script type="application/json" id="schedule-context">${JSON.stringify(CONTEXT)}</script></body>`,
    { runScripts: 'outside-only', url: 'https://portal.test/portal/schedules/S-1' },
  );
  opened.push(dom);
  const w = dom.window;
  const requests = [];
  const uploads = [];
  w.$ = w.jQuery = jquery(w);
  w.__ = text => text;
  w.frappe = { call: args => requests.push(args) };
  w.PortalUploads = { upload: async (file, parentType, parentName) => { uploads.push({ file, parentType, parentName }); return { file_id: 'FILE-9' }; } };
  w.eval(read('context') + '\nvar schedule_name = scheduleContext.schedule_name;\n' + read('drawing_import'));
  return { w, $: w.$, requests, uploads };
}

async function waitFor(requests) {
  for (let i = 0; i < 50 && !requests.length; i += 1) await new Promise(resolve => setTimeout(resolve, 5));
  return requests.shift();
}

test('the schedule template accepts PDFs and has the markups report', () => {
  assert.match(TEMPLATE, /id="importDrawingFile" accept="[^"]*\.pdf[^"]*"/);
  assert.match(TEMPLATE, /<div id="importDrawingMarkups" hidden>[\s\S]*id="importDrawingMarkupRows"[\s\S]*id="importDrawingMarkupIssues"/);
});

test('a small PDF travels inline and its markups are reported as text', async () => {
  const { w, $, requests, uploads } = page();
  w.DrawingImport.choose(new w.File(['%PDF-1.7'], 'plan.pdf', { type: 'application/pdf' }));
  const call = await waitFor(requests);
  assert.equal(call.method, BASE + 'preview_drawing_import');
  assert.equal(Buffer.from(call.args.content, 'base64').toString(), '%PDF-1.7');
  assert.equal(call.args.file_id, undefined);
  assert.equal(uploads.length, 0);
  respond(call, PREVIEW);
  assert.equal($('#importDrawingMarkups').prop('hidden'), false);
  assert.match($('#importDrawingMarkupSummary').text(), /0\.1\.0: Fixtures: 1 · Other: 1 · Runs: 3/);
  const pages = $('#importDrawingMarkupRows tr');
  assert.equal(pages.length, 2);
  assert.match(pages.eq(0).text(), /E-101Units only, not calibratedFixtures: 1 · Runs: 22/);
  assert.match(pages.eq(1).text(), /^Page 2Not verified/);
  assert.equal($('#importDrawingMarkupIssues img').length, 0);
  assert.match($('[data-markup-ignored]').text(), /<img src=x/);
  assert.deepEqual($('[data-markup-issue]').map((_, li) => li.getAttribute('data-markup-issue')).get(), ['BB_NO_SCALE', 'BB_LENGTH_MISMATCH']);
  assert.match($('[data-markup-issue="BB_NO_SCALE"]').text(), /^Error Page 2: IL Run HD27/);
  assert.equal($('#importDrawingConfirm').prop('disabled'), true);
});

test('a PDF over 5 MB is uploaded first and only its file id is sent', async () => {
  const { w, $, requests, uploads } = page();
  const big = new w.File(['%PDF-1.7'], 'plan.pdf', { type: 'application/pdf' });
  Object.defineProperty(big, 'size', { value: 8 * 1024 * 1024 });
  w.DrawingImport.choose(big);
  const call = await waitFor(requests);
  assert.equal(uploads.length, 1);
  assert.equal(uploads[0].parentType, undefined);
  assert.equal(call.args.file_id, 'FILE-9');
  assert.equal(call.args.content, undefined);
  assert.equal(call.args.filename, 'plan.pdf');
  respond(call, { ...PREVIEW, rows: [PREVIEW.rows[0]], counts: { ...PREVIEW.counts, error: 0 } });
  assert.equal($('#importDrawingConfirm').prop('disabled'), false);
  $('#importDrawingConfirm').trigger('click');
  const commit = requests.shift();
  assert.equal(commit.method, BASE + 'commit_drawing_import');
  assert.equal(commit.args.file_id, 'FILE-9');
  assert.equal(commit.args.content, undefined);
});

test('a PDF over 20 MB or another file type is refused before anything is sent', () => {
  const { w, $, requests, uploads } = page();
  const huge = new w.File(['x'], 'plan.pdf');
  Object.defineProperty(huge, 'size', { value: 21 * 1024 * 1024 });
  w.DrawingImport.choose(huge);
  assert.match($('#importDrawingError').text(), /20 MB/);
  w.DrawingImport.choose(new w.File(['x'], 'plan.dwg'));
  assert.match($('#importDrawingError').text(), /Bluebeam PDF/);
  assert.equal(requests.length + uploads.length, 0);
});

test('a package without markups hides the report', async () => {
  const { w, $, requests } = page();
  w.DrawingImport.choose(new w.File(['{}'], 'job.ilq.json'));
  respond(await waitFor(requests), { ...PREVIEW, markups: null });
  assert.equal($('#importDrawingMarkups').prop('hidden'), true);
});

test('the Desk import lists the markups escaped and sends a large PDF by its upload id', () => {
  const dom = new JSDOM('<body><div id="w"></div></body>', { runScripts: 'outside-only' });
  opened.push(dom);
  const w = dom.window;
  w.$ = w.jQuery = jquery(w);
  w.__ = (text, args) => String(text).replace(/\{(\d)\}/g, (_, i) => (args || [])[i]);
  w.frappe = { utils: { escape_html: value => String(value).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;') }, ui: { form: { on() {} } } };
  w.eval(DESK);
  const $w = w.$('#w').html(w.DeskDrawingImport.table(PREVIEW, {}, {}));
  assert.equal($w.find('img').length, 0);
  assert.equal($w.find('tr[data-markup-page]').length, 2);
  assert.match($w.text(), /Read with the Bluebeam kit 0\.1\.0/);
  assert.match($w.find('[data-markup-ignored]').text(), /<img src=x/);
  assert.equal($w.find('[data-markup-issue]').length, 2);
  assert.equal(w.DeskDrawingImport.markups({}), '');
  assert.deepEqual(JSON.parse(JSON.stringify(w.DeskDrawingImport.fileArgs({ file_id: 'FILE-9', content: null }))), { file_id: 'FILE-9' });
  assert.deepEqual(JSON.parse(JSON.stringify(w.DeskDrawingImport.fileArgs({ content: 'AAA' }))), { content: 'AAA' });
});
