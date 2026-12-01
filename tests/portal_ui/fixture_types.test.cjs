// Fixture types: other manufacturers' fixtures drawn as CAD blocks, the import preview's "Fixture types"
// section, the "Drawn" badge and "From library" on the schedule page, the library page and its symbols.
const { test, afterEach } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { JSDOM } = require('jsdom');
const jquery = require('jquery');
const { TEMPLATE, read } = require('./schedule_source.cjs');

const JS = path.join(__dirname, '../../illumenate_lighting/public/js');
const PAGES = path.join(__dirname, '../../illumenate_lighting/templates/pages');
const PORTAL_UI = fs.readFileSync(path.join(JS, 'portal_ui.js'), 'utf8');
const SYMBOL = fs.readFileSync(path.join(JS, 'portal/fixture_types/symbol.js'), 'utf8');
const LIBRARY = fs.readFileSync(path.join(JS, 'portal/fixture_types/page.js'), 'utf8');
const LIBRARY_TEMPLATE = fs.readFileSync(path.join(PAGES, 'fixture_types.html'), 'utf8');
const DESK = fs.readFileSync(path.join(JS, 'desk_drawing_import.js'), 'utf8');
const DRAWING = 'illumenate_lighting.illumenate_lighting.portal.drawing_import.';
const TYPES_API = 'illumenate_lighting.illumenate_lighting.portal.fixture_types.';

const opened = [];
afterEach(() => { while (opened.length) opened.pop().window.close(); });
const flush = async () => { for (let i = 0; i < 10; i += 1) await new Promise(resolve => setTimeout(resolve, 0)); };
const plain = value => JSON.parse(JSON.stringify(value));

function respond(call, message) {
  call.callback({ message });
  if (call.always) call.always();
}

// ---------------------------------------------------------------- import preview

const TYPES = [
  {
    id: 'OTHER.D1', code: 'D1', family: 'TYPE', base: null, description: '<b>4in downlight</b>', summary: 'Acme <script>x()</script> DL4',
    count: 5, rooms: [{ room: 'Lobby', count: 3 }, { room: '<i>Office</i>', count: 2 }], location: 'Ceiling',
    action: 'update', status: 'ok', messages: [],
    changes: [{ field: 'fixture_model_number', label: 'Fixture Model Number', line: 'DL4-OLD', drawing: '<img src=x onerror=alert(1)>' }],
    spec_sheet: { state: 'line', file_name: 'dl4.pdf' }, library: null, line_key: 'k-d1',
  },
  {
    id: 'OTHER.D1A', code: 'D1A', family: 'TYPE', base: 'D1', description: 'Wet location', summary: 'Acme DL4-W',
    count: 2, rooms: [], action: 'add', status: 'warning', messages: ['No spec sheet <yet>'],
    spec_sheet: { state: 'missing', file_name: null },
    library: { id: 'FT-0001', version: 2, latest_version: 3, code: 'D1A' }, line_key: null,
  },
  {
    id: 'OTHER.P1', code: 'P1', family: 'TYPE', base: null, summary: 'Lumen P', count: 1, rooms: [{ room: 'Bar', count: 1 }],
    action: 'add', status: 'ok', messages: [], spec_sheet: { state: 'library', file_name: 'p.pdf' },
    library: { id: 'FT-0002', version: 1, latest_version: 1, code: 'P1' },
  },
];

const PREVIEW = {
  success: true,
  rows: [{ id: 'L1-01', fixture_type: 'L1', style: 'HD', action: 'add', status: 'ok', messages: [] }],
  other_lines: [],
  removals: [],
  fixture_types: TYPES,
  counts: { ok: 4, needs_choice: 0, error: 0, add: 3, update: 1, unchanged: 0, remove: 0 },
  warnings: [],
  blocking: [],
  new_version_required: false,
};

function importPage() {
  const json = JSON.stringify({ schedule_name: 'S-1', schedule_modified: 'rev-1', drawing_import: true, lines: [], i18n: {} });
  const dom = new JSDOM(
    `<body><div id="importDrawingModal">
      <input type="file" id="importDrawingFile"><input type="file" id="importDrawingPlan">
      <div id="importDrawingWarnings" hidden></div><p id="importDrawingCounts"></p>
      <div id="importDrawingPreview" hidden><table><tbody id="importDrawingRows"></tbody></table></div>
      <div id="importDrawingTypes" hidden><p id="importDrawingTypeCounts"></p><table><tbody id="importDrawingTypeRows"></tbody></table></div>
      <div id="importDrawingRemoveWrap" hidden><input type="checkbox" id="importDrawingRemove"><label id="importDrawingRemoveLabel"></label></div>
      <div id="importDrawingVersionWrap" hidden><input type="checkbox" id="importDrawingVersion"></div>
      <div id="importDrawingError" hidden></div>
      <button type="button" id="importDrawingRefresh" hidden></button>
      <button type="button" id="importDrawingConfirm" disabled></button></div>
    <script type="application/json" id="schedule-context">${json}</script></body>`,
    { runScripts: 'outside-only', url: 'https://portal.test/portal/schedules/S-1' },
  );
  opened.push(dom);
  const w = dom.window;
  const requests = [];
  const uploads = [];
  w.$ = w.jQuery = jquery(w);
  w.__ = text => text;
  w.frappe = { call: args => requests.push(args) };
  w.PortalUploads = { upload: (file, parentType, parentName) => { uploads.push({ name: file.name, parentType, parentName }); return Promise.resolve({ success: true, file_id: 'FILE-' + uploads.length }); } };
  w.eval(read('context') + '\nvar schedule_name = scheduleContext.schedule_name;\n' + read('drawing_import'));
  w.DrawingImport.done = () => {};
  w.DrawingImport.save = () => {};
  return { w, $: w.$, requests, uploads };
}

async function previewed(message = PREVIEW) {
  const page = importPage();
  page.w.DrawingImport.choose(new page.w.File(['{"schema":"ilq/2"}'], 'job.ilq.json', { type: 'application/json' }));
  for (let i = 0; i < 50 && !page.requests.length; i += 1) await new Promise(resolve => setTimeout(resolve, 5));
  respond(page.requests.shift(), message);
  return page;
}

test('the import modal has a Fixture types section after the runs table', () => {
  const runs = TEMPLATE.indexOf('id="importDrawingPreview"');
  const types = TEMPLATE.indexOf('id="importDrawingTypes"');
  assert.ok(runs > 0 && types > runs);
  assert.match(TEMPLATE, /<tbody id="importDrawingTypeRows"><\/tbody>/);
});

test('fixture types are listed as text: variant, product, counted rooms, changes, status, spec sheet and library', async () => {
  const { $ } = await previewed();
  assert.equal($('#importDrawingTypes').prop('hidden'), false);
  const rows = $('#importDrawingTypeRows tr[data-type-code]');
  assert.equal(rows.length, 3);
  assert.equal($('#importDrawingTypeRows script, #importDrawingTypeRows img, #importDrawingTypeRows b, #importDrawingTypeRows i').length, 0);
  const d1 = rows.eq(0);
  assert.match(d1.text(), /Acme <script>x\(\)<\/script> DL4/);
  assert.match(d1.text(), /<b>4in downlight<\/b>/);
  assert.equal(d1.find('details summary').text(), '5');
  assert.equal(d1.find('details').attr('title'), 'Lobby: 3 · <i>Office</i>: 2');
  assert.match(d1.find('details li').eq(1).text(), /<i>Office<\/i>: 2/);
  assert.match(d1.text(), /Fixture Model Number: portal “DL4-OLD”, drawing “<img src=x onerror=alert\(1\)>”/);
  assert.equal(d1.find('input[data-type-keep="D1"]').length, 1);
  assert.match(d1.text(), /On the line/);
  assert.equal(d1.find('input[data-type-save="D1"]').length, 1, 'a type not in the library can be saved to it');
  const variant = rows.eq(1);
  assert.match(variant.find('td').first().text(), /D1Avariant of D1/);
  assert.equal(variant.find('input[data-type-keep]').length, 0, 'only update rows keep portal values');
  assert.equal(variant.find('.badge-warning').first().text(), 'Warning');
  assert.match(variant.text(), /No spec sheet <yet>/);
  assert.match(variant.text(), /Missing/);
  assert.equal(variant.find('[data-type-upload-button="D1A"]').length, 1);
  assert.match(variant.text(), /From library v2/);
  assert.match(variant.text(), /newer v3 available/);
  assert.equal(variant.find('input[data-type-save]').length, 0);
  const library = rows.eq(2);
  assert.match(library.text(), /From the library/);
  assert.equal(library.find('[data-type-upload-button]').length, 0, 'a library spec sheet needs no upload');
  assert.doesNotMatch(library.text(), /newer/);
  assert.match($('#importDrawingTypeCounts').text(), /3 fixture type\(s\), 8 fixture\(s\) counted/);
  assert.equal($('#importDrawingRefresh').prop('hidden'), false);
  assert.equal($('#importDrawingConfirm').prop('disabled'), false);
});

test('keep portal values, save to library and an uploaded spec sheet travel as options.type_options', async () => {
  const { w, $, requests, uploads } = await previewed();
  assert.equal(requests.length, 0);
  assert.equal(w.DrawingImport.layerOptions(), null, 'nothing is sent until a type has an answer');
  $('#importDrawingTypeRows input[data-type-keep="D1"]').prop('checked', true);
  $('#importDrawingTypeRows input[data-type-save="P1"]').length || $('#importDrawingTypeRows input[data-type-save="D1"]').prop('checked', true);
  const file = new w.File(['%PDF'], 'd1a.pdf', { type: 'application/pdf' });
  const input = $('#importDrawingTypeRows input[data-type-upload="D1A"]')[0];
  Object.defineProperty(input, 'files', { value: [file] });
  $(input).trigger('change');
  assert.equal($('#importDrawingConfirm').prop('disabled'), true, 'the import waits for the upload');
  await flush();
  assert.deepEqual(uploads, [{ name: 'd1a.pdf', parentType: 'ilL-Project-Fixture-Schedule', parentName: 'S-1' }]);
  assert.match($('#importDrawingTypeRows tr[data-type-code="D1A"]').text(), /Uploaded d1a\.pdf/);
  assert.equal($('#importDrawingTypeRows input[data-type-replace]').length, 0, 'a new line has no spec sheet to replace');
  assert.equal($('#importDrawingTypeRows input[data-type-keep="D1"]').prop('checked'), true, 'answers survive the re-render');
  assert.equal($('#importDrawingConfirm').prop('disabled'), false);
  $('#importDrawingRefresh').trigger('click');
  const again = requests.shift();
  assert.equal(again.method, DRAWING + 'preview_drawing_import');
  assert.deepEqual(JSON.parse(again.args.options), {
    presets: {}, types: {},
    type_options: {
      D1: { keep_portal_values: true, save_to_library: true, spec_sheet_file_id: null, replace_spec_sheet: false },
      D1A: { keep_portal_values: false, save_to_library: false, spec_sheet_file_id: 'FILE-1', replace_spec_sheet: false },
    },
  });
  respond(again, PREVIEW);
  assert.equal($('#importDrawingTypeRows input[data-type-keep="D1"]').prop('checked'), true, 'a re-preview keeps the answers');
  assert.equal($('#importDrawingTypeRows input[data-type-save="D1"]').prop('checked'), true);
  assert.match($('#importDrawingTypeRows tr[data-type-code="D1A"]').text(), /Uploaded d1a\.pdf/);
  $('#importDrawingConfirm').trigger('click');
  const commit = requests.shift();
  assert.equal(commit.method, DRAWING + 'commit_drawing_import');
  assert.equal(JSON.parse(commit.args.options).type_options.D1A.spec_sheet_file_id, 'FILE-1');
});

test('an upload for a line that already has a spec sheet offers Replace', async () => {
  const { w, $, requests } = await previewed();
  const input = $('#importDrawingTypeRows input[data-type-upload="D1"]')[0];
  assert.equal($('#importDrawingTypeRows input[data-type-replace]').length, 0);
  Object.defineProperty(input, 'files', { value: [new w.File(['%PDF'], 'new.pdf')] });
  $(input).trigger('change');
  await flush();
  const replace = $('#importDrawingTypeRows input[data-type-replace="D1"]');
  assert.equal(replace.length, 1);
  replace.prop('checked', true);
  assert.deepEqual(plain(w.DrawingImport.typeOptions()), {
    D1: { keep_portal_values: false, save_to_library: false, spec_sheet_file_id: 'FILE-1', replace_spec_sheet: true },
  });
  assert.equal(requests.length, 0);
});

test('a failed upload is reported and sends no id', async () => {
  const { w, $ } = await previewed();
  w.PortalUploads.upload = () => Promise.reject(new Error('Use PDF, JPEG, PNG or HEIC files.'));
  await w.DrawingImport.uploadSpecSheet('D1A', new w.File(['x'], 'a.exe'));
  assert.equal($('#importDrawingError').text(), 'Use PDF, JPEG, PNG or HEIC files.');
  assert.deepEqual(plain(w.DrawingImport.typeOptions()), {});
  assert.equal($('#importDrawingConfirm').prop('disabled'), false);
});

test('a fixture type with an error blocks the import', async () => {
  const broken = { ...PREVIEW, fixture_types: [{ ...TYPES[2], status: 'error', messages: ['Unknown base type'] }] };
  const { $ } = await previewed(broken);
  assert.equal($('#importDrawingConfirm').prop('disabled'), true);
  assert.equal($('#importDrawingTypeRows .badge-danger').text(), 'Error');
});

// ---------------------------------------------------------------- Desk import

test('the Desk import lists fixture types escaped and sends their options', () => {
  const dom = new JSDOM('<body><div id="w"></div></body>', { runScripts: 'outside-only' });
  opened.push(dom);
  const w = dom.window;
  w.$ = w.jQuery = jquery(w);
  w.__ = (text, args) => String(text).replace(/\{(\d)\}/g, (_, i) => (args || [])[i]);
  w.frappe = { utils: { escape_html: value => String(value).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;') }, ui: { form: { on() {} } } };
  w.eval(DESK);
  const html = w.DeskDrawingImport.table(PREVIEW, { D1: { keep_portal_values: true } }, { D1A: { file_id: 'FILE-9', file_name: 'x.pdf' } });
  const $w = w.$('#w').html(html);
  assert.equal($w.find('script, img, b').length, 0);
  assert.equal($w.find('tr[data-type-code]').length, 3);
  assert.match($w.text(), /variant of D1/);
  assert.match($w.text(), /newer v3 available/);
  assert.equal($w.find('input[data-type-keep="D1"]').prop('checked'), true);
  $w.find('input[data-type-save="D1"]').prop('checked', true);
  const answers = w.DeskDrawingImport.collect($w, { D1A: { file_id: 'FILE-9', file_name: 'x.pdf' } });
  assert.deepEqual(plain(answers.options.type_options), {
    D1: { keep_portal_values: true, save_to_library: true, spec_sheet_file_id: null, replace_spec_sheet: false },
    D1A: { keep_portal_values: false, save_to_library: false, spec_sheet_file_id: 'FILE-9', replace_spec_sheet: false },
  });
});

// ---------------------------------------------------------------- schedule page

const DRAWN = {
  line_id: 'D1', line_key: 'k-d1', qty: 5, manufacturer_type: 'OTHER', manufacturer_name: 'Acme', fixture_model_number: 'DL4',
  cad_run_id: 'OTHER.D1', cad_type_code: 'D1', cad_count_detail: 'Sheet A1: 5\nLobby: 3\n<b>Office</b>: 2', fixture_type_ref: 'FT-0001', fixture_type_version: 2,
};
const TYPED = { line_id: 'X1', line_key: 'k-x1', qty: 2, manufacturer_type: 'OTHER', manufacturer_name: 'Other', cad_run_id: null };

function lineRow(index, line) {
  return `<tr data-line-idx="${index}" data-line-key="${line.line_key}">
    <td class="col-type"><span class="badge badge-secondary">Other</span></td>
    <td class="text-center col-qty">${line.qty}</td>
    <td class="col-fixture-details"><div class="fixture-details"><strong>${line.manufacturer_name}</strong>
      <div class="small text-muted"><i class="fa fa-tag"></i> SPEC: <strong>${line.fixture_model_number || ''}</strong></div></div></td>
    <td class="col-actions"><button type="button" data-fixture-type-action="save" data-line-key="${line.line_key}">Save as library type</button></td></tr>`;
}

function schedulePage(lines = [DRAWN, TYPED]) {
  const json = JSON.stringify({ schedule_name: 'S-1', schedule_modified: 'rev-1', lines, i18n: {} }).replace(/</g, '\\u003c');
  const dom = new JSDOM(
    `<body><table>${lines.map((line, i) => lineRow(i, line)).join('')}</table>
    <div id="addLineModal"><form id="addLineForm">
      <input name="line_id" value=""><input name="qty" value="1"><input name="location" value=""><textarea name="notes"></textarea>
      <select name="manufacturer_type"><option value="ILLUMENATE">i</option><option value="OTHER">o</option></select>
      <select name="product_type"></select>
      <div id="addLineLibrary"><input id="addLineLibrarySearch"><div id="addLineLibraryResults"></div>
        <div id="addLineLibraryChosen" hidden><span id="addLineLibraryChosenText"></span><button type="button" id="addLineLibraryClear"></button></div>
        <input type="hidden" name="fixture_type_ref" value=""></div>
      ${['manufacturer_name', 'fixture_model_number', 'trim_info', 'housing_model_number', 'driver_model_number', 'lamp_info', 'dimming_protocol', 'input_voltage', 'other_finish', 'watts_each', 'third_party_ma'].map(n => `<input name="${n}" value="old">`).join('')}
      <select name="input_voltage_v"><option value=""></option><option value="24">24</option><option value="120">120</option></select>
      <select name="voltage_class"><option value=""></option><option value="Low Voltage">L</option><option value="Line Voltage">H</option></select>
      <select name="third_party_drive" class="dealer-drive"><option value=""></option><option value="CV">CV</option><option value="CC">CC</option></select>
      <select name="third_party_dimming"><option value=""></option><option value="DALI">DALI</option></select>
      <input type="file" id="add_spec_sheet_file">
    </form></div>
    <script type="application/json" id="schedule-context">${json}</script></body>`,
    { runScripts: 'outside-only', url: 'https://portal.test/portal/schedules/S-1' },
  );
  opened.push(dom);
  const w = dom.window;
  w.$ = w.jQuery = jquery(w);
  w.$.fn.popover = w.$.fn.modal = function () { return this; };
  const requests = [];
  const alerts = [];
  const messages = [];
  w.frappe = {
    call: args => requests.push(args),
    msgprint: text => messages.push(text),
    show_alert: value => alerts.push(value),
    utils: { escape_html: value => String(value).replace(/</g, '&lt;').replace(/>/g, '&gt;') },
  };
  w.__ = text => text;
  w.eval(read('context') + '\n' + read('lines') + '\n' + read('fixture_types'));
  w.ScheduleFixtureTypes.decorate();
  return { w, $: w.$, requests, alerts, messages };
}

test('the schedule page passes the drawing fields through and loads fixture_types.js', () => {
  const controller = fs.readFileSync(path.join(PAGES, 'schedule.py'), 'utf8');
  for (const field of ['cad_run_id', 'cad_type_code', 'cad_count_detail', 'fixture_type_ref', 'fixture_type_version']) {
    assert.match(controller, new RegExp(`"${field}": line\\.get\\("${field}"\\)`));
  }
  assert.match(TEMPLATE, /"keyboard", "fixture_types"\] %\}/);
  assert.match(TEMPLATE, /\{% if line\.get\('manufacturer_type'\) == 'OTHER' %\}\s*<button class="btn btn-sm btn-outline-secondary" type="button" data-fixture-type-action="save"/);
});

test('a line drawn from a fixture type shows a Drawn badge, its count detail and "from drawing" hints', () => {
  const { $ } = schedulePage();
  const drawn = $('tr[data-line-idx="0"]');
  const badge = drawn.find('[data-drawn-badge]');
  assert.equal(badge.length, 1);
  assert.equal(badge.text(), 'Drawn: 5');
  assert.equal(badge.attr('title'), DRAWN.cad_count_detail);
  assert.equal(drawn.find('[data-count-detail] .ill-count-detail').text(), DRAWN.cad_count_detail);
  assert.equal(drawn.find('[data-count-detail] b').length, 0, 'the detail is text');
  assert.equal(drawn.find('.col-qty [data-from-drawing]').length, 1);
  assert.equal(drawn.find('.fixture-details > [data-from-drawing]').length, 1, 'maker');
  assert.equal(drawn.find('.fixture-details .small [data-from-drawing]').length, 1, 'model');
  const typed = $('tr[data-line-idx="1"]');
  assert.equal(typed.find('[data-drawn-badge], [data-from-drawing]').length, 0, 'lines typed in the portal have no badge');
});

test('decorating twice adds nothing, and a plain other-line import (no count) gets no badge', () => {
  const { w, $ } = schedulePage([{ ...DRAWN, cad_count_detail: null, cad_type_code: null }]);
  w.ScheduleFixtureTypes.decorate();
  assert.equal($('[data-drawn-badge]').length, 0);
  const second = schedulePage();
  second.w.ScheduleFixtureTypes.decorate();
  assert.equal(second.$('[data-drawn-badge]').length, 1);
});

test('Save as library type calls save_line_as_fixture_type once and toasts the code', () => {
  const { $, requests, alerts, messages } = schedulePage();
  const button = $('tr[data-line-idx="1"] [data-fixture-type-action="save"]');
  button.trigger('click');
  button[0].click();
  assert.equal(requests.length, 1);
  assert.equal(requests[0].method, TYPES_API + 'save_line_as_fixture_type');
  assert.deepEqual(plain(requests[0].args), { schedule: 'S-1', line_key: 'k-x1' });
  respond(requests[0], { name: 'FT-0009', code: 'X1<b>' });
  assert.equal(alerts[0].message, 'Saved to your library as X1&lt;b&gt;.');
  button.trigger('click');
  respond(requests[1], { success: false, error: 'Not allowed' });
  assert.deepEqual(messages, ['Not allowed']);
});

const LIBRARY_TYPE = {
  name: 'FT-0001', code: 'D1', description: '4in', scope: 'Company', active: 1, version: 2, editable: true,
  manufacturer_name: 'Acme', fixture_model_number: 'DL4', trim_info: 'White', housing_model_number: 'H4', driver_model_number: 'DR1',
  lamp_info: 'LED 3000K', other_finish: 'Matte', dimming_protocol: '0-10V', input_voltage: '120V',
  watts_each: 12.5, input_voltage_v: '120.0', voltage_class: 'Line Voltage', third_party_drive: 'CC', third_party_ma: 700, third_party_dimming: 'Lutron <x>',
  spec_sheet: '/private/files/dl4.pdf', spec_sheet_name: 'dl4.pdf',
};

test('From library searches the library, fills every OTHER field and sends fixture_type_ref with the new line', async () => {
  const { w, $, requests } = schedulePage([]);
  $('#addLineForm [name="manufacturer_type"]').val('OTHER').trigger('change');
  const search = requests.shift();
  assert.equal(search.method, TYPES_API + 'list_fixture_types');
  assert.equal(search.args.search, '');
  respond(search, [LIBRARY_TYPE, { ...LIBRARY_TYPE, name: 'FT-0002', code: '<b>G1</b>', scope: 'Global', spec_sheet: null }]);
  const results = $('#addLineLibraryResults [data-library-type]');
  assert.equal(results.length, 2);
  assert.equal($('#addLineLibraryResults b').length, 0);
  assert.match(results.eq(1).text(), /<b>G1<\/b>/);
  $('#addLineLibrarySearch').val('acme').trigger('input');
  await new Promise(resolve => setTimeout(resolve, 300));
  const narrowed = requests.shift();
  assert.equal(narrowed.args.search, 'acme');
  respond(narrowed, { fixture_types: [LIBRARY_TYPE] });
  assert.equal($('#addLineLibraryResults [data-library-type]').length, 1);
  $('#addLineLibraryResults [data-library-type]').first().trigger('click');
  const form = $('#addLineForm');
  const value = name => form.find(`[name="${name}"]`).val();
  assert.equal(value('manufacturer_name'), 'Acme');
  assert.equal(value('fixture_model_number'), 'DL4');
  assert.equal(value('trim_info'), 'White');
  assert.equal(value('housing_model_number'), 'H4');
  assert.equal(value('driver_model_number'), 'DR1');
  assert.equal(value('lamp_info'), 'LED 3000K');
  assert.equal(value('other_finish'), 'Matte');
  assert.equal(value('dimming_protocol'), '0-10V');
  assert.equal(value('input_voltage'), '120V');
  assert.equal(value('watts_each'), '12.5');
  assert.equal(value('input_voltage_v'), '120');
  assert.equal(value('voltage_class'), 'Line Voltage');
  assert.equal(value('third_party_drive'), 'CC');
  assert.equal(value('third_party_ma'), '700');
  assert.equal(value('third_party_dimming'), 'Lutron <x>', 'an unknown protocol is added as an option');
  assert.equal(value('line_id'), 'D1', 'an unnamed line is named after the type');
  assert.equal(value('fixture_type_ref'), 'FT-0001');
  assert.equal($('#addLineLibraryChosen').prop('hidden'), false);
  assert.match($('#addLineLibraryChosenText').text(), /spec sheet comes from the library/);
  form.find('[name="qty"]').val('3');
  w.addLine();
  const add = requests.shift();
  assert.equal(add.method, 'illumenate_lighting.illumenate_lighting.api.portal.add_schedule_line');
  assert.equal(add.args.line_data.fixture_type_ref, 'FT-0001');
  assert.equal(add.args.line_data.manufacturer_type, 'OTHER');
  assert.equal(add.args.line_data.manufacturer_name, 'Acme');
  $('#addLineLibraryClear').trigger('click');
  assert.equal(value('fixture_type_ref'), '');
  assert.equal($('#addLineLibraryChosen').prop('hidden'), true);
  w.addLine();
  assert.equal(requests.shift().args.line_data.fixture_type_ref, undefined);
});

test('a type without a spec sheet says so, and a typed line name is kept', () => {
  const { w, $ } = schedulePage([]);
  $('#addLineForm [name="line_id"]').val('A7');
  w.ScheduleFixtureTypes.choose({ ...LIBRARY_TYPE, spec_sheet: null });
  assert.equal($('#addLineForm [name="line_id"]').val(), 'A7');
  assert.match($('#addLineLibraryChosenText').text(), /no spec sheet/);
});

// ---------------------------------------------------------------- symbol renderer

function symbolDom() {
  const dom = new JSDOM('<body></body>', { runScripts: 'outside-only' });
  opened.push(dom);
  dom.window.eval(SYMBOL);
  return dom.window;
}

test('a symbol is scaled to fit 64x64, centred, with y flipped', () => {
  const w = symbolDom();
  const svg = w.FixtureTypeSymbol.svg({ entities: [
    { kind: 'line', a: [0, 0], b: [10, 0] },
    { kind: 'line', a: [0, 0], b: [0, 5] },
  ] });
  assert.equal(svg.getAttribute('viewBox'), '0 0 64 64');
  assert.equal(svg.getAttribute('aria-hidden'), 'true');
  const lines = svg.querySelectorAll('line');
  assert.equal(lines.length, 2);
  // 10 units span 56 px (4 px padding); 5 units tall are centred vertically and y=0 is at the bottom.
  assert.deepEqual(['x1', 'y1', 'x2', 'y2'].map(k => Number(lines[0].getAttribute(k))), [4, 46, 60, 46]);
  assert.deepEqual(['x1', 'y1', 'x2', 'y2'].map(k => Number(lines[1].getAttribute(k))), [4, 46, 4, 18]);
});

test('circles, arcs from degrees, polylines and text are drawn; text is text', () => {
  const w = symbolDom();
  const svg = w.FixtureTypeSymbol.svg({ entities: [
    { kind: 'circle', c: [0, 0], r: 2 },
    { kind: 'arc', c: [0, 0], r: 2, start: 0, end: 90 },
    { kind: 'arc', c: [0, 0], r: 1, start: 270, end: 90 },
    { kind: 'pline', points: [[-2, -2], [2, -2], [2, 2]], closed: true },
    { kind: 'pline', points: [[-2, 2], [-1, 1]], closed: false },
    { kind: 'text', at: [-1, -1], height: 0.5, text: 'A', rotation: 90 },
    { kind: 'bogus' }, { kind: 'line', a: ['x', 0], b: [1, 1] }, null,
  ] }, { label: 'Symbol of <D1>' });
  assert.equal(svg.getAttribute('role'), 'img');
  assert.equal(svg.getAttribute('aria-label'), 'Symbol of <D1>');
  assert.equal(svg.querySelector('title').textContent, 'Symbol of <D1>');
  assert.equal(svg.querySelectorAll('circle').length, 1);
  const circle = svg.querySelector('circle');
  assert.deepEqual(['cx', 'cy', 'r'].map(k => Number(circle.getAttribute(k))), [32, 32, 28]);
  const [quarter, half] = svg.querySelectorAll('path');
  // 0 -> 90 degrees counter-clockwise: from (2,0) to (0,2), i.e. right-middle to top-centre on screen.
  assert.equal(quarter.getAttribute('d'), 'M 60 32 A 28 28 0 0 1 32 4');
  // 270 -> 90 wraps through 0: a 180 degree sweep from the bottom to the top on the right.
  assert.equal(half.getAttribute('d'), 'M 32 46 A 14 14 0 0 1 32 18');
  assert.equal(svg.querySelectorAll('polygon').length, 1);
  assert.equal(svg.querySelector('polygon').getAttribute('points'), '4,60 60,60 60,4');
  assert.equal(svg.querySelectorAll('polyline').length, 1);
  const text = svg.querySelector('text');
  assert.equal(text.textContent, 'A');
  assert.match(text.getAttribute('transform'), /^rotate\(-90 /);
  assert.equal(svg.querySelectorAll('line').length, 0, 'a malformed line is skipped');
  const hostile = w.FixtureTypeSymbol.svg({ entities: [{ kind: 'text', at: [0, 0], height: 1, text: '<script>x()</script><img src=x>' }] });
  assert.equal(hostile.querySelector('text').textContent, '<script>x()</script><img src=x>');
  assert.equal(hostile.querySelectorAll('script, img').length, 0);
});

test('an arc bounds only the quadrants it passes, and an empty symbol draws nothing', () => {
  const w = symbolDom();
  const box = w.FixtureTypeSymbol.bounds({ entities: [{ kind: 'arc', c: [0, 0], r: 1, start: 0, end: 90 }] });
  assert.deepEqual(Object.fromEntries(Object.entries(box).map(([k, v]) => [k, Math.round(v * 1e9) / 1e9])), { minX: 0, minY: 0, maxX: 1, maxY: 1 });
  assert.equal(w.FixtureTypeSymbol.svg(null), null);
  assert.equal(w.FixtureTypeSymbol.svg({ entities: [] }), null);
  const dot = w.FixtureTypeSymbol.svg({ entities: [{ kind: 'line', a: [3, 3], b: [3, 3] }] });
  assert.ok(dot, 'a zero-size symbol still renders');
});

// ---------------------------------------------------------------- library page

function libraryPage({ staff = false } = {}) {
  const i18n = {};
  const context = JSON.stringify({ is_staff: staff, i18n }).replace(/</g, '\\u003c');
  const formFields = LIBRARY_TEMPLATE.slice(LIBRARY_TEMPLATE.indexOf('<section id="fixtureTypeEditor"'), LIBRARY_TEMPLATE.indexOf('</section>') + 10)
    .replace(/\{%[^%]*%\}/g, '').replace(/\{\{[^}]*\}\}/g, '');
  const dom = new JSDOM(
    `<body><button id="fixtureTypeAdd"></button><input id="fixtureTypeSearch"><input type="checkbox" id="fixtureTypeRetired">
    ${formFields}
    <p id="fixtureTypeCount"></p><ul id="fixtureTypeList"></ul>
    <script type="application/json" id="fixture-types-context">${context}</script></body>`,
    { runScripts: 'outside-only', url: 'https://portal.test/portal/fixture-types' },
  );
  opened.push(dom);
  const w = dom.window;
  // The template's option loops render server values; the page gets the same choices here.
  for (const volts of [12, 24, 48, 120, 208, 240, 277]) w.document.getElementById('ft_input_voltage_v').add(new w.Option(`${volts} V`, String(volts)));
  w.document.getElementById('ft_third_party_dimming').add(new w.Option('DALI', 'DALI'));
  const requests = [];
  const alerts = [];
  w.frappe = { call: args => requests.push(args), show_alert: value => alerts.push(value) };
  w.$ = w.jQuery = jquery(w);
  w.eval(PORTAL_UI);
  w.PortalUploads = { upload: file => Promise.resolve({ success: true, file_id: 'FILE-' + file.name }) };
  w.eval(SYMBOL + '\n' + LIBRARY);
  return { w, $: w.$, requests, alerts };
}

test('every library page string is in the page i18n block, and the route and links exist', () => {
  const literals = new Set([...LIBRARY.matchAll(/\bt\(("(?:[^"\\]|\\.)*")\)/g)].map(m => JSON.parse(m[1])));
  const block = LIBRARY_TEMPLATE.slice(LIBRARY_TEMPLATE.indexOf('"i18n": {'));
  const keys = new Set([...block.matchAll(/^\t\t("(?:[^"\\]|\\.)*"): _\(/gm)].map(m => JSON.parse(m[1])));
  for (const text of literals) assert.ok(keys.has(text), `missing i18n entry: ${text}`);
  for (const text of keys) assert.ok(literals.has(text) || ['Low Voltage', 'Line Voltage'].includes(text), `unused i18n entry: ${text}`);
  const hooks = fs.readFileSync(path.join(__dirname, '../../illumenate_lighting/hooks.py'), 'utf8');
  assert.match(hooks, /\{"from_route": "\/portal\/fixture-types", "to_route": "fixture_types"\}/);
  assert.match(fs.readFileSync(path.join(PAGES, 'fixture_types.py'), 'utf8'), /require_login\(\)/);
  assert.match(fs.readFileSync(path.join(PAGES, 'resources.html'), 'utf8'), /href="\/portal\/fixture-types"/);
  assert.match(TEMPLATE, /href="\/portal\/fixture-types"/);
});

test('the library lists types with their symbol, scope, version and actions, as text', async () => {
  const { w, $, requests } = libraryPage();
  await flush();
  const list = requests.shift();
  assert.equal(list.method, TYPES_API + 'list_fixture_types');
  assert.deepEqual(plain(list.args), { search: '', include_retired: 0 });
  list.callback({ message: [
    { ...LIBRARY_TYPE, description: '<b>4in</b>', symbol: { entities: [{ kind: 'circle', c: [0, 0], r: 1 }] } },
    { ...LIBRARY_TYPE, name: 'FT-0002', code: 'G1', scope: 'Global', editable: false, symbol: null, spec_sheet: 'javascript:alert(1)', version: 4 },
    { ...LIBRARY_TYPE, name: 'FT-0003', code: 'R1', active: 0 },
  ] });
  await flush();
  const rows = $('#fixtureTypeList [data-fixture-type]');
  assert.equal(rows.length, 3);
  assert.equal($('#fixtureTypeList b').length, 0);
  assert.equal(rows.eq(0).find('svg circle').length, 1);
  assert.equal(rows.eq(0).find('svg').attr('aria-label'), 'Symbol of D1');
  assert.match(rows.eq(0).text(), /<b>4in<\/b>/);
  assert.match(rows.eq(0).text(), /Acme · DL4/);
  assert.match(rows.eq(0).text(), /12\.5 W · 120 V · Line Voltage · CC 700 mA/);
  assert.equal(rows.eq(0).find('[data-scope]').text(), 'Company');
  assert.equal(rows.eq(0).find('a').attr('href'), '/private/files/dl4.pdf');
  assert.equal(rows.eq(0).find('[data-type-action="edit"]').length, 1);
  assert.equal(rows.eq(0).find('[data-type-action="retire"]').length, 1);
  assert.equal(rows.eq(1).find('[data-scope]').text(), 'Global');
  assert.match(rows.eq(1).text(), /v4/);
  assert.match(rows.eq(1).text(), /No symbol/);
  assert.equal(rows.eq(1).find('a').length, 0, 'only site and http(s) links are followed');
  assert.equal(rows.eq(1).find('[data-type-action]').length, 0, 'read-only types have no actions');
  assert.ok(rows.eq(2).hasClass('is-retired'));
  assert.equal(rows.eq(2).find('[data-type-action="restore"]').length, 1);
  assert.match($('#fixtureTypeCount').text(), /3 fixture type/);
  $('#fixtureTypeRetired').prop('checked', true).trigger('change');
  assert.equal(requests.shift().args.include_retired, 1);
});

test('the library form checks watts, volts, class and mA like the schedule line', () => {
  const { w } = libraryPage();
  const base = { code: 'D1', manufacturer_name: 'Acme', watts_each: null, input_voltage_v: null, voltage_class: null, third_party_drive: null, third_party_ma: null };
  const check = values => Object.keys(plain(w.FixtureTypesPage.validate({ ...base, ...values })));
  assert.deepEqual(check({}), []);
  assert.deepEqual(check({ code: ' ', manufacturer_name: null }), ['code', 'manufacturer_name']);
  assert.deepEqual(check({ code: 'd1-w' }), [], 'codes are compared in capitals');
  assert.deepEqual(check({ code: 'D 1' }), ['code']);
  assert.deepEqual(check({ code: 'X'.repeat(21) }), ['code']);
  assert.deepEqual(check({ watts_each: 0 }), ['watts_each']);
  assert.deepEqual(check({ watts_each: 2001 }), ['watts_each']);
  assert.deepEqual(check({ watts_each: 2000 }), []);
  assert.deepEqual(check({ input_voltage_v: 110 }), ['input_voltage_v']);
  assert.deepEqual(check({ input_voltage_v: 24, voltage_class: 'Line Voltage' }), ['voltage_class']);
  assert.deepEqual(check({ input_voltage_v: 48, voltage_class: 'Low Voltage' }), []);
  assert.deepEqual(check({ third_party_drive: 'CC' }), ['third_party_ma']);
  assert.deepEqual(check({ third_party_drive: 'CC', third_party_ma: 700 }), []);
});

test('adding a type derives the class, uploads the spec sheet and saves the values as JSON', async () => {
  const { w, $, requests, alerts } = libraryPage({ staff: true });
  await flush();
  requests.shift().callback({ message: [] });
  await flush();
  assert.match($('#fixtureTypeList').text(), /No fixture types yet/);
  $('#fixtureTypeAdd').trigger('click');
  assert.equal($('#fixtureTypeEditor').prop('hidden'), false);
  $('#ft_code').val('d9');
  $('#ft_manufacturer_name').val('Acme');
  $('#ft_watts_each').val('3000');
  $('#ft_input_voltage_v').val('24').trigger('change');
  assert.equal($('#ft_voltage_class').val(), 'Low Voltage', 'the class follows the voltage');
  $('#ft_third_party_drive').val('CC').trigger('change');
  assert.equal($('#ft_ma_group').prop('hidden'), false);
  $('#fixtureTypeForm').trigger('submit');
  await flush();
  assert.equal(requests.length, 0, 'invalid values are not sent');
  assert.equal($('#ft_watts_each').hasClass('is-invalid'), true);
  assert.equal($('#ft_third_party_ma').hasClass('is-invalid'), true);
  $('#ft_watts_each').val('12');
  $('#ft_third_party_ma').val('350');
  $('#ft_scope').val('Global');
  Object.defineProperty($('#ft_spec_sheet')[0], 'files', { value: [new w.File(['%PDF'], 'd9.pdf')] });
  $('#fixtureTypeForm').trigger('submit');
  await flush();
  const save = requests.shift();
  assert.equal(save.method, TYPES_API + 'save_fixture_type');
  assert.equal(save.args.name, undefined);
  const values = JSON.parse(save.args.values);
  assert.equal(values.code, 'D9');
  assert.equal(values.size_rule, 'symbol');
  assert.equal(values.watts_each, 12);
  assert.equal(values.input_voltage_v, 24);
  assert.equal(values.voltage_class, 'Low Voltage');
  assert.equal(values.third_party_ma, 350);
  assert.equal(values.scope, 'Global');
  assert.equal(values.spec_sheet_file_id, 'FILE-d9.pdf');
  save.callback({ message: { name: 'FT-0010', code: 'D9' } });
  await flush();
  assert.equal(alerts.at(-1).message, 'Saved D9.');
  assert.equal($('#fixtureTypeEditor').prop('hidden'), true);
  assert.equal(requests.shift().method, TYPES_API + 'list_fixture_types', 'the list reloads');
});

test('editing fills the form and saves by name; dealers never send a scope; retire asks first', async () => {
  const { w, $, requests, alerts } = libraryPage();
  await flush();
  requests.shift().callback({ message: [LIBRARY_TYPE] });
  await flush();
  $('#fixtureTypeList [data-type-action="edit"]').trigger('click');
  assert.match($('#fixtureTypeEditorTitle').text(), /Edit fixture type D1/);
  assert.equal($('#ft_manufacturer_name').val(), 'Acme');
  assert.equal($('#ft_input_voltage_v').val(), '120');
  assert.equal($('#ft_third_party_dimming').val(), 'Lutron <x>');
  assert.match($('#ft_spec_sheet_current').text(), /dl4\.pdf/);
  $('#ft_description').val('Changed');
  $('#fixtureTypeForm').trigger('submit');
  await flush();
  const save = requests.shift();
  assert.equal(save.args.name, 'FT-0001');
  const values = JSON.parse(save.args.values);
  assert.equal(values.description, 'Changed');
  assert.equal('scope' in values, false);
  assert.equal('spec_sheet_file_id' in values, false);
  save.callback({ message: { name: 'FT-0001', code: 'D1' } });
  await flush();
  requests.shift().callback({ message: [LIBRARY_TYPE] });
  await flush();
  $('#fixtureTypeList [data-type-action="retire"]').trigger('click');
  assert.equal(requests.length, 0, 'retiring asks first');
  const confirm = w.document.querySelector('.ill-confirm__dialog .btn-danger') || [...w.document.querySelectorAll('.ill-dialog button')].pop();
  confirm.click();
  await flush();
  const retire = requests.shift();
  assert.equal(retire.method, TYPES_API + 'retire_fixture_type');
  assert.deepEqual(plain(retire.args), { name: 'FT-0001' });
  retire.callback({ message: { success: true } });
  await flush();
  assert.equal(alerts.at(-1).message, 'Retired D1.');
});
