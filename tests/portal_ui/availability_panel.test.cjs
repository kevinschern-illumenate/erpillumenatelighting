// Availability section on Quotation / Sales Order (docs/COMPONENT_AVAILABILITY_PDR_2026_12.md).
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const jquery = require('jquery');
const { JSDOM } = require('jsdom');

const script = fs.readFileSync(path.join(__dirname, '../../illumenate_lighting/public/js/availability_panel.js'), 'utf8');
const translate = (value, args) => String(value).replace(/\{(\d)\}/g, (_, i) => args[i]);
const tick = async () => { for (let i = 0; i < 5; i += 1) await new Promise(resolve => setImmediate(resolve)); };

const GROUP = {
  key: 'row1', rows: ['row1'], idx: 1, item_code: 'ILL-RA03-GRP(4D05)', item_name: 'Linear Fixture multi-run group (12 runs)',
  qty: 1, uom: 'Ea', kind: 'group', status: 'buildable', units_ready: 1, eta: null, overdue: false, source: 'bundle',
  finished: [], building: [],
  components: [
    { item_code: 'LED-HD-DW', item_name: 'Tape', uom: 'Inch', need: 566.93, on_hand: 6974.35, free: 6974.35, short: 0, cover: [], status: 'available', path: ['GRP', 'RUN'] },
    { item_code: 'FML-3C-GR', item_name: 'Leader', uom: 'Inch', need: 30, on_hand: 0, free: 0, short: 0, cover: [], status: 'untracked', path: ['GRP', 'RUN'] },
  ],
};
const TAPE = {
  key: 'row2', rows: ['row2'], idx: 2, item_code: 'LED-HD-TW-GRP(FE85)', item_name: 'Tape group (2 runs)', qty: 1, uom: 'Ea',
  kind: 'group', status: 'incoming', units_ready: 0, eta: '2026-12-18', overdue: true, source: 'bundle', finished: [], building: [],
  components: [{
    item_code: 'LED-HD-TW', item_name: 'Tape TW', uom: 'Inch', need: 374.95, on_hand: 0, free: 0, short: 374.95, status: 'incoming', path: ['GRP'],
    cover: [{ doctype: 'Purchase Order', name: 'PO-63', qty: 374.95, eta: '2026-12-18', eta_source: 'line', for_this_order: true, overdue: true }],
  }],
};
const DATA = {
  availability: 'known', as_of: '2026-12-03 10:42:00', scope: { warehouses: ['Stores - ilL'] },
  summary: { lines: 2, buildable: 1, incoming: 1, parts_eta: '2026-12-18', est_ship: '2026-12-23', overdue: true },
  lines: [GROUP, TAPE],
  shortages: [{ item_code: 'LED-HD-TW', item_name: 'Tape TW', uom: 'Inch', short: 374.95, uncovered: 0, cover: TAPE.components[0].cover, status: 'incoming' }],
  warnings: [{ code: 'untracked_component', item_code: 'FML-3C-GR', line: 1 }],
};

function load(t, reply = DATA) {
  const dom = new JSDOM('<html><body><div id="panel"></div></body></html>', { runScripts: 'outside-only' });
  t.after(() => dom.window.close());
  const w = dom.window;
  const $ = jquery(w);
  const forms = {};
  const calls = [];
  w.__ = translate;
  w.frappe = {
    utils: { escape_html: value => String(value).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;') },
    datetime: { str_to_user: value => value },
    model: { can_create: () => true },
    ui: { form: { on: (doctype, handlers) => { forms[doctype] = handlers; } } },
    call: args => { calls.push(args); return Promise.resolve({ message: typeof reply === 'function' ? reply(args) : reply }); },
    msgprint: () => {},
  };
  w.eval(script);
  const wrapper = $(w.document.getElementById('panel'));
  const frm = (doctype, doc = {}) => ({
    doctype,
    doc: { name: 'DOC-1', modified: '2026-12-03 10:00:00', docstatus: 0, ...doc },
    fields_dict: { ill_availability_panel: { $wrapper: wrapper } },
    is_new: () => false,
    cscript: {},
  });
  return { w, $, forms, calls, wrapper, frm };
}

test('registers on both forms and loads the saved document once per version', async t => {
  const { forms, calls, wrapper, frm } = load(t);
  assert.deepEqual(Object.keys(forms).sort(), ['Quotation', 'Sales Order']);
  const form = frm('Quotation');
  forms.Quotation.refresh(form);
  await tick();
  forms.Quotation.refresh(form);
  await tick();
  assert.equal(calls.length, 1);
  assert.deepEqual(JSON.parse(JSON.stringify(calls[0].args)), { doctype: 'Quotation', name: 'DOC-1' });
  assert.match(wrapper.text(), /Ready to build/);
  assert.match(wrapper.text(), /Waiting on parts/);
  form.doc.modified = '2026-12-03 11:00:00';
  forms.Quotation.refresh(form);
  await tick();
  assert.equal(calls.length, 2);
});

test('unsaved documents are not checked', t => {
  const { forms, calls, wrapper, frm } = load(t);
  const form = frm('Quotation');
  form.is_new = () => true;
  forms.Quotation.refresh(form);
  assert.equal(calls.length, 0);
  assert.match(wrapper.text(), /Save to check availability/);
});

test('summary, ETA, overdue flag, shortage cover and warnings are shown', t => {
  const { w } = load(t);
  const html = w.illumenate_availability.render_html(DATA, {});
  const dom = new JSDOM(html);
  const text = dom.window.document.body.textContent;
  assert.match(text, /2 lines/);
  assert.match(text, /1 ready/);
  assert.match(text, /parts ETA 2026-12-18/);
  assert.match(text, /could ship about 2026-12-23/);
  assert.match(text, /a PO is overdue/);
  assert.match(text, /Short across this document/);
  assert.match(text, /PO PO-63/);
  assert.match(text, /for this order/);
  assert.match(text, /FML-3C-GR is used in a BOM but is not a stock item/);
  assert.equal(dom.window.document.querySelector('a[href="/app/purchase-order/PO-63"]').textContent, 'PO-63');
  // Components stay collapsed until a line is opened.
  assert.equal(dom.window.document.querySelectorAll('.ill-av-parts').length, 0);
});

test('opening a line shows its component table with not-tracked parts', async t => {
  const { forms, wrapper, frm } = load(t);
  forms.Quotation.refresh(frm('Quotation'));
  await tick();
  wrapper.find('.ill-av-toggle[data-key="row1"]').trigger('click');
  const parts = wrapper.find('.ill-av-parts');
  assert.equal(parts.length, 1);
  assert.match(parts.text(), /566\.93 Inch/);
  assert.match(parts.text(), /not a stock item/);
  assert.match(parts.text(), /Not tracked/);
});

test('item codes and names are escaped', t => {
  const { w } = load(t);
  const evil = { ...DATA, lines: [{ ...GROUP, item_code: '<img src=x onerror=alert(1)>', item_name: '"><script>' }], shortages: [], warnings: [] };
  const html = w.illumenate_availability.render_html(evil, {});
  assert.doesNotMatch(html, /<img src=x/);
  assert.doesNotMatch(html, /<script>/);
});

test('unknown scope says so and shows no numbers', t => {
  const { w } = load(t);
  const html = w.illumenate_availability.render_html({ availability: 'unknown', lines: [{ key: 'r', status: 'unknown' }] }, {});
  assert.match(html, /Stock scope is not configured/);
  assert.doesNotMatch(html, /ill-av-line/);
});

test('submitted Sales Order with uncovered shortages offers ERPNext Request for Raw Materials', async t => {
  const short = { ...DATA, shortages: [{ ...DATA.shortages[0], uncovered: 10, cover: [] }] };
  const { forms, wrapper, frm } = load(t, short);
  const form = frm('Sales Order', { docstatus: 1 });
  let asked = 0;
  form.cscript.make_raw_material_request = () => { asked += 1; };
  forms['Sales Order'].refresh(form);
  await tick();
  const button = wrapper.find('.ill-av-request');
  assert.equal(button.length, 1);
  button.trigger('click');
  assert.equal(asked, 1);

  const quote = load(t, short);
  quote.forms.Quotation.refresh(quote.frm('Quotation'));
  await tick();
  assert.equal(quote.wrapper.find('.ill-av-request').length, 0);
});

test('refresh asks the server again', async t => {
  const { forms, calls, wrapper, frm } = load(t);
  forms.Quotation.refresh(frm('Quotation'));
  await tick();
  wrapper.find('.ill-av-refresh').trigger('click');
  await tick();
  assert.equal(calls.length, 2);
});

test('switching basis asks for the queue view and remembers each basis', async t => {
  const queued = {
    ...DATA, basis: 'queue', ahead: ['SO-EARLY'],
    lines: [{ ...TAPE, components: [{ ...TAPE.components[0], free: 50, free_then: 10 }] }],
  };
  const { forms, calls, wrapper, frm } = load(t, args => (args.args.basis === 'queue' ? queued : { ...DATA, basis: 'free' }));
  const form = frm('Quotation');
  forms.Quotation.refresh(form);
  await tick();
  assert.equal(wrapper.find('.ill-av-basis').val(), 'free');
  wrapper.find('.ill-av-basis').val('queue').trigger('change');
  await tick();
  assert.equal(calls.length, 2);
  assert.equal(calls[1].args.basis, 'queue');
  assert.match(wrapper.text(), /Checked after 1 open order\(s\) due earlier: SO-EARLY/);
  assert.equal(wrapper.find('a[href="/app/sales-order/SO-EARLY"]').length, 1);
  wrapper.find('.ill-av-toggle').first().trigger('click');
  // Free when its turn came, and how much earlier orders took.
  assert.match(wrapper.find('.ill-av-parts').text(), /10\s*40 to earlier orders/);
  forms.Quotation.refresh(form);
  await tick();
  assert.equal(calls.length, 2);
});

test('Sales Order dashboard shows the kept status, coloured by the worst line', async t => {
  const { w, forms, frm } = load(t);
  const { indicator } = w.illumenate_availability;
  const doc = status => ({ docstatus: 1, ill_avail_summary: '2 lines · 1 ready', items: [{ ill_avail_status: 'buildable' }, { ill_avail_status: status }] });
  assert.deepEqual(JSON.parse(JSON.stringify(indicator(doc('short')))), ['Parts: 2 lines · 1 ready', 'red']);
  assert.equal(indicator(doc('incoming'))[1], 'orange');
  assert.equal(indicator(doc('in_stock'))[1], 'green');
  assert.equal(indicator(doc('unknown'))[1], 'gray');
  assert.equal(indicator({ docstatus: 0, ill_avail_summary: 'x' }), null);

  const added = [];
  const form = frm('Sales Order', doc('incoming'));
  form.dashboard = { add_indicator: (text, color) => added.push([text, color]) };
  forms['Sales Order'].refresh(form);
  await tick();
  assert.deepEqual(added, [['Parts: 2 lines · 1 ready', 'orange']]);
});
