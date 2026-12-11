// Bluebeam phase 3: the Markups Summary sent with a PDF, accepting checks with a reason (ILOVERRIDE) and
// the downloads offered after the import, on the schedule page and in the Desk import dialog.
const { test, afterEach } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { JSDOM } = require('jsdom');
const jquery = require('jquery');
const { TEMPLATE, read } = require('./schedule_source.cjs');

const DESK = fs.readFileSync(path.join(__dirname, '../../illumenate_lighting/public/js/desk_drawing_import.js'), 'utf8');
const BASE = 'illumenate_lighting.illumenate_lighting.portal.drawing_import.';
const OUTPUT = '/api/method/illumenate_lighting.illumenate_lighting.portal.bluebeam_output.';
const CONTEXT = { schedule_name: 'S-1', schedule_modified: 'rev-1', drawing_import: true, lines: [], i18n: {} };
const opened = [];
afterEach(() => { while (opened.length) opened.pop().window.close(); });

const ISSUES = [
  { code: 'BB_LENGTH_MISMATCH', ref: 'L1-01', severity: 'warning', text: 'Run L1-01: <b>measured</b> 72 in', source: 'reader', accepted: null, can_accept: true },
  { code: 'RUN_OVER_MAX', ref: 'L2-01', severity: 'error', text: 'Too long', source: 'check', accepted: 'Two feeds', can_accept: true },
  { code: 'BB_BAD_MARKUP', ref: 'Page 1 markup 3', severity: 'error', text: 'IL Jumper joins nothing', source: 'reader', accepted: null, can_accept: false },
];

const PREVIEW = {
  success: true,
  source: { tool: 'bluebeam', version: '0.1.0' },
  rows: [{ id: 'L1-01', fixture_type: 'L1', style: 'HD 27K', drawn_length_in: 72, action: 'add', status: 'ok', messages: [] }],
  other_lines: [],
  removals: [],
  counts: { ok: 1, needs_choice: 0, error: 0, add: 1, update: 0, unchanged: 0, remove: 0 },
  warnings: [],
  blocking: [],
  markups: { kit_version: '0.1.0', counts: { run: 1 }, pages: [], ignored: [], issues: [], summary: { file: 'markups.csv', rows: 4, matched: 3, unmatched: 1 } },
  issues: ISSUES,
  overrides: [{ code: 'RUN_OVER_MAX', ref: 'L2-01', note: 'Two feeds' }],
  overrides_source: 'previous',
};

function respond(call, message) {
  call.callback({ message });
  if (call.always) call.always();
}

function page() {
  const dom = new JSDOM(
    `<body><div id="importDrawingModal">
      <input type="file" id="importDrawingFile"><input type="file" id="importDrawingPlan"><a href="#" id="importDrawingReceipt"></a>
      <div id="importDrawingSummaryWrap" hidden><input type="file" id="importDrawingSummary"></div>
      <div id="importDrawingWarnings" hidden></div><p id="importDrawingCounts"></p>
      <div id="importDrawingPreview" hidden><table><tbody id="importDrawingRows"></tbody></table></div>
      <div id="importDrawingRemoveWrap" hidden><input type="checkbox" id="importDrawingRemove"><label id="importDrawingRemoveLabel"></label></div>
      <div id="importDrawingVersionWrap" hidden><input type="checkbox" id="importDrawingVersion"></div>
      <div id="importDrawingError" hidden></div>
      <p id="importDrawingSource" hidden></p>
      <div id="importDrawingMarkups" hidden><p id="importDrawingMarkupSummary"></p><table><tbody id="importDrawingMarkupRows"></tbody></table><ul id="importDrawingMarkupIssues"></ul></div>
      <div id="importDrawingIssues" hidden><ul id="importDrawingIssueRows"></ul></div>
      <div id="importDrawingDone" hidden><p id="importDrawingDoneText"></p><ul id="importDrawingBlockers"></ul>
        <p id="importDrawingOutputs" hidden><a id="importDrawingSchedulePdf" href="#"></a><a id="importDrawingCheckedPdf" href="#" hidden></a></p>
        <div id="importDrawingTags" hidden><div id="importDrawingTagKinds"></div><div id="importDrawingTagTypes"></div>
          <textarea id="importDrawingTagObjects"></textarea><div id="importDrawingTagsError" hidden></div><button type="button" id="importDrawingTagsDownload"></button></div>
        <button id="importDrawingQuote"></button><button id="importDrawingFinish"></button></div>
      <button type="button" id="importDrawingRefresh" hidden></button>
      <button type="button" id="importDrawingConfirm" disabled></button></div>
    <script type="application/json" id="schedule-context">${JSON.stringify(CONTEXT)}</script></body>`,
    { runScripts: 'outside-only', url: 'https://portal.test/portal/schedules/S-1' },
  );
  opened.push(dom);
  const w = dom.window;
  const requests = [];
  w.$ = w.jQuery = jquery(w);
  w.__ = text => text;
  w.frappe = { call: args => requests.push(args) };
  w.eval(read('context') + '\nvar schedule_name = scheduleContext.schedule_name;\n' + read('drawing_import'));
  return { w, $: w.$, requests };
}

async function waitFor(requests) {
  for (let i = 0; i < 50 && !requests.length; i += 1) await new Promise(resolve => setTimeout(resolve, 5));
  return requests.shift();
}

async function previewed() {
  const view = page();
  view.w.DrawingImport.choose(new view.w.File(['%PDF-1.7'], 'plan.pdf', { type: 'application/pdf' }));
  const call = await waitFor(view.requests);
  respond(call, PREVIEW);
  return { ...view, first: call };
}

test('the schedule template has the summary input, the checks list and the download links', () => {
  assert.match(TEMPLATE, /<div class="form-group" id="importDrawingSummaryWrap" hidden>[\s\S]*Markups Summary \(CSV or XML\) — optional[\s\S]*id="importDrawingSummary" accept="\.csv,\.xml/);
  assert.match(TEMPLATE, /<div id="importDrawingIssues" hidden>[\s\S]*id="importDrawingIssueRows"/);
  assert.match(TEMPLATE, /id="importDrawingOutputs" class="mb-2" hidden>[\s\S]*id="importDrawingSchedulePdf"[\s\S]*id="importDrawingCheckedPdf"[^>]*hidden/);
});

test('a PDF shows the optional summary input; the summary travels inline with the PDF', async () => {
  const { w, $, requests, first } = await previewed();
  assert.equal($('#importDrawingSummaryWrap').prop('hidden'), false);
  assert.equal(first.args.summary_content, undefined);
  assert.equal(JSON.parse(first.args.options || '{}').overrides, undefined);  // the server loads the last import's
  assert.match($('#importDrawingMarkupSummary').text(), /Markups Summary markups\.csv: 3 of 4 rows matched, 1 not matched\./);
  await w.DrawingImport.chooseSummary(new w.File(['ID,Subject\n'], 'markups.csv', { type: 'text/csv' }));
  const call = await waitFor(requests);
  assert.equal(call.method, BASE + 'preview_drawing_import');
  assert.equal(call.args.summary_filename, 'markups.csv');
  assert.equal(Buffer.from(call.args.summary_content, 'base64').toString(), 'ID,Subject\n');
  await w.DrawingImport.chooseSummary(new w.File(['x'], 'markups.xlsx'));
  assert.match($('#importDrawingError').text(), /CSV or XML/);
  assert.equal(requests.length, 0);
});

test('a non-PDF drawing hides the summary input and never sends one', async () => {
  const { w, $, requests } = page();
  w.DrawingImport.choose(new w.File(['{}'], 'job.ilq.json'));
  const call = await waitFor(requests);
  assert.equal($('#importDrawingSummaryWrap').prop('hidden'), true);
  assert.equal(call.args.summary_content, undefined);
});

test('checks are listed escaped with Accept, the accepted note and Undo', async () => {
  const { $ } = await previewed();
  assert.equal($('#importDrawingIssues').prop('hidden'), false);
  const items = $('#importDrawingIssueRows li');
  assert.equal(items.length, 3);
  assert.equal($('#importDrawingIssueRows b').length, 0);
  assert.match(items.eq(0).text(), /BB_LENGTH_MISMATCH on L1-01: Run L1-01: <b>measured<\/b> 72 in/);
  assert.equal(items.eq(0).find('[data-override-accept]').length, 1);
  assert.match(items.eq(1).find('[data-issue-accepted]').text(), /Accepted: Two feeds/);
  assert.equal(items.eq(1).find('[data-override-remove]').length, 1);
  assert.equal(items.eq(2).find('button').length, 0);  // a markup the reader could not read is fixed in Revu
});

test('Accept asks for a reason of 3 characters, then previews and imports with the overrides', async () => {
  const { $, requests } = await previewed();
  $('#importDrawingIssueRows [data-override-accept="0"]').trigger('click');
  const note = $('#importDrawingIssueRows [data-override-note="0"]');
  assert.equal(note.length, 1);
  note.val(' ok ');
  $('#importDrawingIssueRows [data-override-save="0"]').trigger('click');
  assert.match($('#importDrawingIssueRows [data-override-error]').text(), /at least 3 characters/);
  assert.equal(requests.length, 0);
  note.val('Field   measured');
  $('#importDrawingIssueRows [data-override-save="0"]').trigger('click');
  const call = requests.shift();
  assert.equal(call.method, BASE + 'preview_drawing_import');
  assert.deepEqual(JSON.parse(call.args.options).overrides, [
    { code: 'RUN_OVER_MAX', ref: 'L2-01', note: 'Two feeds' },
    { code: 'BB_LENGTH_MISMATCH', ref: 'L1-01', note: 'Field measured' },
  ]);
  const accepted = JSON.parse(call.args.options).overrides;
  respond(call, { ...PREVIEW, overrides: accepted, issues: [{ ...ISSUES[0], accepted: 'Field measured' }, ISSUES[1]] });
  $('#importDrawingConfirm').trigger('click');
  const commit = requests.shift();
  assert.equal(commit.method, BASE + 'commit_drawing_import');
  assert.deepEqual(JSON.parse(commit.args.options).overrides, accepted);
});

test('Undo sends the list without that override', async () => {
  const { $, requests } = await previewed();
  $('#importDrawingIssueRows [data-override-remove="1"]').trigger('click');
  const call = requests.shift();
  assert.deepEqual(JSON.parse(call.args.options).overrides, []);
});

test('after the import the schedule PDF is linked, and the checked PDF only for a Bluebeam PDF', () => {
  const { w, $ } = page();
  w.DrawingImport.done({ success: true, import: 'CADI-00007', source_tool: 'bluebeam', schedule: 'S-1', receipt: {} });
  assert.equal($('#importDrawingOutputs').prop('hidden'), false);
  assert.equal($('#importDrawingSchedulePdf').attr('href'), OUTPUT + 'download_drawing_schedule_pdf?cad_import=CADI-00007');
  assert.equal($('#importDrawingCheckedPdf').attr('href'), OUTPUT + 'download_checked_pdf?cad_import=CADI-00007');
  assert.equal($('#importDrawingCheckedPdf').prop('hidden'), false);
  w.DrawingImport.done({ success: true, import: 'CADI-00008', source_tool: 'autocad', schedule: 'S-1', receipt: {} });
  assert.equal($('#importDrawingCheckedPdf').prop('hidden'), true);
  assert.equal($('#importDrawingSchedulePdf').attr('href'), OUTPUT + 'download_drawing_schedule_pdf?cad_import=CADI-00008');
});

const TAG_DATA = {
  views: { kinds: { RUN: 'type' }, types: { L2: 'full' }, objects: { 'L1-02': 'type,length' } },
  kinds: [
    { kind: 'RUN', label: 'Runs', presets: [{ label: 'Standard', view: '' }, { label: 'Full', view: 'id,type,style,length,part' }, { label: 'Type only', view: 'type' }, { label: 'Type and length', view: 'type,length' }, { label: 'Tag only', view: 'id' }, { label: 'None', view: 'none' }], ids: ['L1-01', 'L1-02'] },
    { kind: 'GROUP', label: 'Groups', presets: [{ label: 'Standard', view: '' }], ids: [] },
    { kind: 'CABINET', label: 'Cabinets', presets: [{ label: 'Standard', view: '' }, { label: 'Tag only', view: 'id' }, { label: 'None', view: 'none' }], ids: ['CAB-1'] },
  ],
  types: ['L1', 'L2'],
};

test('a Bluebeam import shows the Tags panel; saving sends the views, then downloads the tagged PDF', async () => {
  const { w, $, requests } = page();
  assert.match(TEMPLATE, /id="importDrawingTags"[^>]*hidden>[\s\S]*id="importDrawingTagKinds"[\s\S]*id="importDrawingTagObjects"[\s\S]*id="importDrawingTagsDownload"/);
  w.DrawingImport.done({ success: true, import: 'CADI-00007', source_tool: 'bluebeam', schedule: 'S-1', receipt: {} });
  const call = requests.find(item => item.method === OUTPUT.replace('/api/method/', '') + 'get_tag_views');
  assert.deepEqual(JSON.parse(JSON.stringify(call.args)), { cad_import: 'CADI-00007' });
  assert.equal($('#importDrawingTags').prop('hidden'), true);
  respond(call, TAG_DATA);
  assert.equal($('#importDrawingTags').prop('hidden'), false);
  // Kinds the drawing has (no groups), each on its stored view; Types with "Drawing default" first.
  assert.deepEqual($('#importDrawingTagKinds select').map((i, el) => el.getAttribute('data-tag-kind')).get(), ['RUN', 'CABINET']);
  assert.equal($('[data-tag-kind="RUN"]').val(), 'type');
  assert.equal($('[data-tag-type="L1"]').val(), '');
  assert.equal($('[data-tag-type="L2"]').val(), 'full');
  assert.deepEqual($('[data-tag-type="L1"] option').map((i, el) => el.value).get(), ['', 'standard', 'full', 'type', 'type,length', 'id', 'none']);
  assert.equal($('#importDrawingTagObjects').val(), 'L1-02: type,length');
  $('[data-tag-kind="CABINET"]').val('none');
  $('[data-tag-type="L1"]').val('id');
  $('#importDrawingTagObjects').val('L1-01: Type, Length\nnot a rule\n CAB-1 : full ');
  assert.deepEqual(JSON.parse(JSON.stringify(w.DrawingImport.tagViews())), {
    kinds: { RUN: 'type', CABINET: 'none' }, types: { L1: 'id', L2: 'full' }, objects: { 'L1-01': 'type,length', 'CAB-1': 'full' },
  });
  requests.length = 0;
  $('#importDrawingTagsDownload').trigger('click');
  const save = requests.shift();
  assert.equal(save.method, OUTPUT.replace('/api/method/', '') + 'save_tag_views');
  assert.equal(save.type, 'POST');
  assert.equal(JSON.parse(save.args.views).kinds.CABINET, 'none');
  save.error({});
  assert.equal($('#importDrawingTagsError').prop('hidden'), false);
  assert.match($('#importDrawingTagsError').text(), /Could not save the tags\./);
  w.DrawingImport.done({ success: true, import: 'CADI-00008', source_tool: 'autocad', schedule: 'S-1', receipt: {} });
  assert.equal($('#importDrawingTags').prop('hidden'), true);
  // A Bluebeam import in the history opens the panel for that import.
  $('body').append('<details id="importDrawingHistory"><table><tbody id="importDrawingHistoryRows"></tbody></table></details>');
  requests.length = 0;
  w.DrawingImport.history();
  respond(requests.shift(), { imports: [{ name: 'CADI-00003', source_tool: 'bluebeam' }, { name: 'CADI-00002', source_tool: 'dxf' }] });
  assert.equal($('#importDrawingHistoryRows [data-tag-import]').length, 1);
  $('#importDrawingHistoryRows [data-tag-import]').trigger('click');
  const reopened = requests.shift();
  assert.equal(reopened.args.cad_import, 'CADI-00003');
  respond(reopened, TAG_DATA);
  assert.equal($('#importDrawingTags').prop('hidden'), false);
  assert.equal($('#importDrawingTags').prev().attr('id'), 'importDrawingHistory');
});

test('the Desk import offers the Tags dialog for a Bluebeam import and reads its values back', () => {
  const w = desk();
  const links = w.$('<div>').html(w.DeskDrawingImport.outputs({ import: 'CADI-1', source_tool: 'bluebeam' }));
  assert.equal(links.find('[data-output="tags"]').attr('data-cad-import'), 'CADI-1');
  assert.equal(w.$('<div>').html(w.DeskDrawingImport.outputs({ import: 'CADI-2', source_tool: 'dxf' })).find('[data-output="tags"]').length, 0);
  const fields = w.DeskDrawingImport.tagFields(TAG_DATA);
  const byName = Object.fromEntries(fields.filter(field => field.fieldname).map(field => [field.fieldname, field]));
  assert.deepEqual(Object.keys(byName), ['kind_RUN', 'kind_CABINET', 'type_0', 'type_1', 'objects']);
  assert.equal(byName.kind_RUN.default, 'type');
  assert.equal(byName.type_1.default, 'full');
  assert.equal(byName.type_0.options[0].value, '');
  assert.equal(byName.objects.default, 'L1-02: type,length');
  const views = w.DeskDrawingImport.tagViewsFrom({ kind_RUN: '', kind_CABINET: 'id', type_0: 'none', type_1: '', objects: 'L1-01: none' }, TAG_DATA);
  assert.deepEqual(JSON.parse(JSON.stringify(views)), { kinds: { CABINET: 'id' }, types: { L1: 'none' }, objects: { 'L1-01': 'none' } });
});

function desk() {
  const dom = new JSDOM('<body><div id="w"></div></body>', { runScripts: 'outside-only' });
  opened.push(dom);
  const w = dom.window;
  w.$ = w.jQuery = jquery(w);
  w.__ = (text, args) => String(text).replace(/\{(\d)\}/g, (_, i) => (args || [])[i]);
  w.frappe = { utils: { escape_html: value => String(value).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;') }, ui: { form: { on() {} } } };
  w.eval(DESK);
  return w;
}

test('the Desk import lists checks escaped with Accept and Undo and keeps one override per check', () => {
  const w = desk();
  const $w = w.$('#w').html(w.DeskDrawingImport.table(PREVIEW, {}, {}));
  assert.equal($w.find('b').length, 0);
  assert.equal($w.find('[data-override-accept]').length, 1);
  assert.equal($w.find('[data-override-remove]').length, 1);
  assert.match($w.text(), /Markups Summary markups\.csv: 3 of 4 rows matched/);
  const list = w.DeskDrawingImport.withOverride([{ code: 'A', ref: 'R', note: 'old' }], { code: 'A', ref: 'R' }, 'new one');
  assert.deepEqual(JSON.parse(JSON.stringify(list)), [{ code: 'A', ref: 'R', note: 'new one' }]);
  assert.deepEqual(JSON.parse(JSON.stringify(w.DeskDrawingImport.withOverride(list, { code: 'A', ref: 'R' }, null))), []);
  assert.deepEqual(JSON.parse(JSON.stringify(w.DeskDrawingImport.requestOptions({ types: {} }, { overrides: list, overridesTouched: true }))), { types: {}, overrides: JSON.parse(JSON.stringify(list)) });
  assert.deepEqual(JSON.parse(JSON.stringify(w.DeskDrawingImport.requestOptions({}, { overrides: list }))), {});
});

test('the Desk import sends the summary with a PDF only and links the downloads', () => {
  const w = desk();
  const state = { filename: 'plan.pdf', content: 'AAA', summary: { filename: 'm.xml', content: 'PD4=' } };
  assert.deepEqual(JSON.parse(JSON.stringify(w.DeskDrawingImport.fileArgs(state))), { content: 'AAA', summary_content: 'PD4=', summary_filename: 'm.xml' });
  assert.deepEqual(JSON.parse(JSON.stringify(w.DeskDrawingImport.fileArgs({ ...state, filename: 'job.dxf' }))), { content: 'AAA' });
  const links = w.$('<div>').html(w.DeskDrawingImport.outputs({ import: 'CADI-1', source_tool: 'bluebeam' }));
  assert.equal(links.find('[data-output="schedule"]').attr('href'), OUTPUT + 'download_drawing_schedule_pdf?cad_import=CADI-1');
  assert.equal(links.find('[data-output="checked"]').attr('href'), OUTPUT + 'download_checked_pdf?cad_import=CADI-1');
  assert.equal(w.$('<div>').html(w.DeskDrawingImport.outputs({ import: 'CADI-2', source_tool: 'dxf' })).find('[data-output="checked"]').length, 0);
});

test('the Desk import sends a budget quote as an option and shows its note', () => {
  const w = desk();
  assert.deepEqual(JSON.parse(JSON.stringify(w.DeskDrawingImport.requestOptions({ types: {} }, { budget: true }))), { types: {}, budget: 1 });
  assert.deepEqual(JSON.parse(JSON.stringify(w.DeskDrawingImport.requestOptions({}, { budget: false }))), {});
  const $w = w.$('#w').html(w.DeskDrawingImport.table({ ...PREVIEW, budget: true, budget_runs: 2 }, {}, {}));
  assert.match($w.find('.alert-warning').first().text(), /Budget quote: 2 run\(s\) or group\(s\) quoted without power supplies/);
  const plain = w.$('#w').html(w.DeskDrawingImport.table({ ...PREVIEW, budget: true, budget_runs: 0 }, {}, {}));
  assert.match(plain.text(), /Budget quote: power and control problems are warnings\./);
  assert.match(DESK, /fieldname: 'budget',/);
});

test('the Desk import leads a run row with its build watts', () => {
  const w = desk();
  const rows = [{ id: 'L1-01', fixture_type: 'L1', status: 'ok', action: 'add', watts: 34.65, messages: ['Builds 94.49 in'] }];
  const $w = w.$('#w').html(w.DeskDrawingImport.table({ ...PREVIEW, rows, other_lines: [], removals: [] }, {}, {}));
  assert.match($w.text(), /34\.65 W · Builds 94\.49 in/);
});
