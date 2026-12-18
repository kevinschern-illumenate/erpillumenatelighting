import test from 'node:test';
import assert from 'node:assert/strict';
import * as cs from '../src/changeset-model.js';
import { localFindings } from '../src/checks.js';
import { indexFindings, recordLevel, cellFindings, topField, missingLink } from '../src/findings-model.js';
import { review, show } from '../src/diff-model.js';
import { columns, naming, identity, blankValues, deactivateField, deskUrl, childDoctypes, namedValues } from '../src/schema-model.js';
import { openParam, startRequest, openList, parentMessage, notifyParent, groupByDoctype } from '../src/embed-bridge.js';
import { coerceCell, parseTSV, toTSV } from '../src/grid-model.js';
import { createApi, frappeMessage, StudioError } from '../src/api.js';

const DRIVER = 'ilL-Spec-Driver';
const CHILD = 'ilL-Child-Driver-Input-Protocol';
export const schema = {
  doctypes: {
    [DRIVER]: { autoname: 'field:item', istable: 0, fields: [
      { fieldname: 'item', label: 'Driver Item', fieldtype: 'Link', options: 'Item', reqd: 1, in_list_view: 1 },
      { fieldname: 'input_voltage_min', label: 'Input Voltage Min', fieldtype: 'Int' },
      { fieldname: 'max_wattage', label: 'Max Wattage', fieldtype: 'Float' },
      { fieldname: 'dimming', label: 'Dimming', fieldtype: 'Select', options: '\n0-10V\nDALI' },
      { fieldname: 'is_active', label: 'Is Active', fieldtype: 'Check', default: '1' },
      { fieldname: 'created_on', label: 'Created On', fieldtype: 'Date', default_dynamic: 1 },
      { fieldname: 'notes', label: 'Notes', fieldtype: 'Small Text', hidden: 1 },
      { fieldname: 'locked', label: 'Locked', fieldtype: 'Data', read_only: 1, no_write_access: 1 },
      { fieldname: 'input_protocols', label: 'Input Protocols', fieldtype: 'Table', options: CHILD },
    ] },
    [CHILD]: { istable: 1, fields: [{ fieldname: 'protocol', label: 'Protocol', fieldtype: 'Link', options: 'ilL-Attribute-Dimming Protocol', reqd: 1 }] },
    UOM: { autoname: 'prompt', istable: 0, fields: [{ fieldname: 'uom_name', label: 'UOM Name', fieldtype: 'Data', reqd: 1 }, { fieldname: 'enabled', fieldtype: 'Check', default: '1' }] },
    'ilL-Rel-Thing': { autoname: 'format:REL-{a}-{b}', istable: 0, fields: [{ fieldname: 'a', fieldtype: 'Data' }, { fieldname: 'b', fieldtype: 'Data' }] },
    'Item Price': { autoname: 'hash', istable: 0, fields: [{ fieldname: 'price_list_rate', fieldtype: 'Currency', reqd: 1 }, { fieldname: 'disabled', fieldtype: 'Check' }] },
  },
};

const loaded = (name, record, modified = '2026-12-10 10:00:00.000001') => ({ name, modified, record });

function workspace() {
  let state = cs.emptyState();
  ({ state } = cs.addExisting(state, DRIVER, [
    loaded('PS-60', { item: 'PS-60', input_voltage_min: 100, max_wattage: 60, is_active: 1,
      input_protocols: [{ name: 'c1', protocol: '0-10V' }] }),
    loaded('PS-100', { item: 'PS-100', max_wattage: 96, is_active: 1 }),
  ]));
  return state;
}

test('schema helpers: naming, columns, defaults, identity and deactivation', () => {
  assert.deepEqual(naming(DRIVER, schema), { kind: 'field', field: 'item' });
  assert.equal(naming('UOM', schema).kind, 'prompt');
  assert.equal(naming('Item Price', schema).kind, 'auto');
  const cols = columns(DRIVER, schema);
  assert.equal(cols[0].key, 'item');
  assert.ok(cols[0].pinned);
  assert.ok(!cols.some(col => col.key === 'notes'), 'hidden fields are not columns');
  assert.ok(!cols.some(col => col.key === 'locked'), 'read-only fields only with withReadOnly');
  assert.ok(columns(DRIVER, schema, { withReadOnly: true }).some(col => col.key === 'locked' && col.readOnly));
  assert.equal(cols.find(col => col.key === 'input_protocols').kind, 'table');
  assert.equal(columns('UOM', schema)[0].kind, 'name');
  assert.equal(columns('Item Price', schema)[0].kind, 'computed');
  assert.deepEqual(blankValues(DRIVER, schema), { is_active: 1 });
  // A default on a field the user cannot write (Item's Restrict to Companies, permlevel 1) is not sent.
  const restricted = { doctypes: { Item: { autoname: 'field:item_code', istable: 0, fields: [
    { fieldname: 'item_code', fieldtype: 'Data', reqd: 1 },
    { fieldname: 'is_stock_item', fieldtype: 'Check', default: '1' },
    { fieldname: 'restrict_to_companies', fieldtype: 'Check', default: '0', permlevel: 1, read_only: 1, no_write_access: 1 },
  ] } } };
  assert.deepEqual(blankValues('Item', restricted), { is_stock_item: 1 });
  assert.equal(identity(DRIVER, { item: ' PS-1 ' }, schema), 'PS-1');
  assert.equal(identity('UOM', { name: 'Box' }, schema), 'Box');
  assert.equal(identity('ilL-Rel-Thing', { a: 'X', b: 'Y' }, schema), 'REL-X-Y');
  assert.equal(identity('ilL-Rel-Thing', { a: 'X' }, schema), '');
  assert.deepEqual(deactivateField(DRIVER, schema), { fieldname: 'is_active', value: 0 });
  assert.deepEqual(deactivateField('Item Price', schema), { fieldname: 'disabled', value: 1 });
  assert.deepEqual(deactivateField('UOM', schema), { fieldname: 'enabled', value: 0 });
  assert.equal(deactivateField('ilL-Rel-Thing', schema), null);
  assert.equal(deskUrl(DRIVER, 'A/B'), '/app/ill-spec-driver/A%2FB');
  assert.deepEqual([...childDoctypes(DRIVER, schema)], [CHILD]);
});

test('existing records: edits become update ops with field bases, reverts drop them', () => {
  let state = workspace();
  const [a, b] = state.records;
  assert.equal(cs.status(a), 'existing');
  assert.deepEqual(cs.toOps(state, schema), []);
  state = cs.edit(state, [{ key: a.key, field: 'max_wattage', value: 4.4 }, { key: b.key, field: 'max_wattage', value: 96.0 }]);
  assert.deepEqual(cs.changedFields(cs.find(state, a.key)), ['max_wattage']);
  assert.equal(cs.status(cs.find(state, b.key)), 'existing', '96 == 96.0');
  assert.deepEqual(cs.toOps(state, schema), [{ id: a.key, op: 'update', doctype: DRIVER, name: 'PS-60',
    base_modified: '2026-12-10 10:00:00.000001', set: { max_wattage: 4.4 }, base: { max_wattage: 60 } }]);
  state = cs.edit(state, [{ key: a.key, field: 'input_voltage_min', value: '' }]);
  const op = cs.toOps(state, schema)[0];
  assert.deepEqual(op.set, { input_voltage_min: '', max_wattage: 4.4 });
  assert.deepEqual(op.base, { input_voltage_min: 100, max_wattage: 60 });
  state = cs.revertField(state, a.key, 'input_voltage_min');
  state = cs.revertField(state, a.key, 'max_wattage');
  assert.deepEqual(cs.toOps(state, schema), []);
});

test('child tables are sent whole with their loaded rows as base', () => {
  let state = workspace();
  const key = state.records[0].key;
  state = cs.edit(state, [{ key, field: 'input_protocols', value: [{ name: 'c1', protocol: 'DALI' }, { protocol: '0-10V', extra: '' }] }]);
  const [op] = cs.toOps(state, schema);
  assert.deepEqual(op.tables, { input_protocols: { rows: [{ name: 'c1', protocol: 'DALI' }, { protocol: '0-10V' }], base: [{ name: 'c1', protocol: '0-10V' }] } });
  assert.deepEqual(op.set, {});
  assert.deepEqual(cs.tableChange(op.tables.input_protocols.base, op.tables.input_protocols.rows), { added: 1, removed: 0, changed: 1 });
});

test('deactivation is its own op, or folds into an update when the record is also edited', () => {
  let state = workspace();
  const key = state.records[1].key;
  state = cs.setDeactivate(state, key, true);
  assert.equal(cs.status(cs.find(state, key)), 'deactivating');
  assert.deepEqual(cs.toOps(state, schema), [{ id: key, op: 'deactivate', doctype: DRIVER, name: 'PS-100', base_modified: '2026-12-10 10:00:00.000001' }]);
  state = cs.edit(state, [{ key, field: 'max_wattage', value: 100 }]);
  const [op] = cs.toOps(state, schema);
  assert.equal(op.op, 'update');
  assert.deepEqual(op.set, { max_wattage: 100, is_active: 0 });
  assert.deepEqual(op.base, { max_wattage: 96, is_active: 1 });
  assert.deepEqual(cs.counts(state), { create: 0, update: 0, deactivate: 1, rename: 0, bulk: 0, total: 1 });
  state = cs.revertRecord(state, key);
  assert.deepEqual(cs.toOps(state, schema), []);
});

test('new records need no template: a lone driver spec is one create op without empty values', () => {
  let state = cs.emptyState();
  let key;
  ({ state, key } = cs.addNew(state, DRIVER, schema, { item: 'DRV-1', dimming: '' }));
  assert.deepEqual(cs.toOps(state, schema), [{ id: key, op: 'create', doctype: DRIVER, values: { is_active: 1, item: 'DRV-1' } }]);
  assert.equal(cs.label(cs.find(state, key), schema), 'DRV-1');
  assert.deepEqual(cs.counts(state), { create: 1, update: 0, deactivate: 0, rename: 0, bulk: 0, total: 1 });
  state = cs.remove(state, key);
  assert.equal(state.records.length, 0);
});

test('adding a record twice keeps the first and reports load errors', () => {
  let state = workspace();
  const result = cs.addExisting(state, DRIVER, [loaded('PS-60', { item: 'PS-60' }), { name: 'GONE', error: 'not found' }]);
  assert.deepEqual(result.added, []);
  assert.equal(result.skipped.length, 1);
  assert.deepEqual(result.failed, [{ doctype: DRIVER, name: 'GONE', error: 'not found' }]);
  state = result.state;
  assert.equal(state.records.length, 2);
});

test('conflicts: theirs takes the ERPNext value, mine keeps the edit; both move the base', () => {
  let state = workspace();
  const key = state.records[0].key;
  state = cs.edit(state, [{ key, field: 'max_wattage', value: 70 }]);
  const mine = cs.resolveConflict(state, key, 'max_wattage', 'mine', 65);
  assert.deepEqual(cs.toOps(mine, schema)[0].set, { max_wattage: 70 });
  assert.deepEqual(cs.toOps(mine, schema)[0].base, { max_wattage: 65 });
  const theirs = cs.resolveConflict(state, key, 'max_wattage', 'theirs', 65);
  assert.deepEqual(cs.toOps(theirs, schema), []);
});

test('rebase keeps edits on top of the reloaded record and takes its modified time', () => {
  let state = workspace();
  const key = state.records[0].key;
  state = cs.edit(state, [{ key, field: 'max_wattage', value: 70 }]);
  state = cs.rebase(state, key, loaded('PS-60', { item: 'PS-60', max_wattage: 65, input_voltage_min: 120, is_active: 1 }, '2026-12-12 09:00:00'));
  const entry = cs.find(state, key);
  assert.equal(entry.values.input_voltage_min, 120);
  assert.equal(entry.values.max_wattage, 70);
  assert.equal(entry.modified, '2026-12-12 09:00:00');
  assert.deepEqual(cs.toOps(state, schema)[0].base, { max_wattage: 65 });
});

test('serialize stores unchanged records by name and restore reloads them', () => {
  let state = workspace();
  const [a, b] = state.records;
  state = cs.edit(state, [{ key: a.key, field: 'max_wattage', value: 70 }]);
  let created;
  ({ state, key: created } = cs.addNew(state, 'UOM', schema, { name: 'Reel', uom_name: 'Reel' }));
  const ui = JSON.parse(JSON.stringify(cs.serialize(state, { active: DRIVER })));
  assert.equal(ui.active, DRIVER);
  assert.deepEqual(ui.records.find(row => row.key === b.key), { key: b.key, doctype: DRIVER, kind: 'existing', name: 'PS-100', reload: true });
  const restored = cs.restore(ui, []);
  assert.deepEqual(restored.reload, { [DRIVER]: ['PS-100'] });
  assert.equal(restored.state.seq, state.seq);
  const { state: full, failed } = cs.adoptLoaded(restored.state, DRIVER, [loaded('PS-100', { item: 'PS-100', max_wattage: 96 }, 'm2')]);
  assert.deepEqual(failed, []);
  assert.deepEqual(cs.toOps(full, schema), cs.toOps(state, schema));
  assert.ok(full.records.some(row => row.key === created));
  assert.ok(!full.records.some(row => row.pending));
});

test('a changeset saved without editor state is rebuilt from its operations', () => {
  const ops = [
    { id: 'o1', op: 'create', doctype: 'UOM', values: { name: 'Reel', uom_name: 'Reel' } },
    { id: 'o2', op: 'update', doctype: DRIVER, name: 'PS-60', base_modified: 'm1', set: { max_wattage: 70 }, base: { max_wattage: 60 } },
    { id: 'o3', op: 'deactivate', doctype: DRIVER, name: 'PS-100', base_modified: 'm1' },
    { id: 'o4', op: 'update', doctype: DRIVER, name: 'GONE', set: { max_wattage: 1 } },
  ];
  const restored = cs.restore(null, ops);
  assert.deepEqual(restored.reload, { [DRIVER]: ['PS-60', 'PS-100', 'GONE'] });
  const { state, failed } = cs.adoptLoaded(restored.state, DRIVER, [
    loaded('PS-60', { item: 'PS-60', max_wattage: 65 }, 'm2'), loaded('PS-100', { item: 'PS-100', is_active: 1 }, 'm2'), { name: 'GONE', error: 'missing' },
  ]);
  assert.deepEqual(failed.map(row => row.name), ['GONE']);
  const rebuilt = cs.toOps(state, schema);
  assert.equal(rebuilt.length, 3);
  assert.deepEqual(rebuilt[1], { id: rebuilt[1].id, op: 'update', doctype: DRIVER, name: 'PS-60', base_modified: 'm1', set: { max_wattage: 70 }, base: { max_wattage: 60 } });
  assert.equal(rebuilt[2].op, 'deactivate');
});

test('tier 1 checks: required, numbers, options, names, duplicates and read-only edits', () => {
  let state = workspace();
  const existing = state.records[0].key;
  state = cs.edit(state, [{ key: existing, field: 'item', value: '' }, { key: existing, field: 'locked', value: 'x' }]);
  let n1; let n2; let u;
  ({ state, key: n1 } = cs.addNew(state, DRIVER, schema, { item: 'DRV-1', input_voltage_min: 1.5, dimming: 'Triac', input_protocols: [{}] }));
  ({ state, key: n2 } = cs.addNew(state, DRIVER, schema, { item: 'drv-1', max_wattage: 'lots' }));
  ({ state, key: u } = cs.addNew(state, 'UOM', schema, { uom_name: 'Reel' }));
  const found = localFindings(state, schema);
  const at = (key, field) => found.filter(row => row.key === key && row.field === field).map(row => row.message);
  assert.deepEqual(at(existing, 'item'), ['Driver Item is required']);
  assert.match(at(existing, 'locked')[0], /read-only/);
  assert.equal(found.filter(row => row.key === existing).length, 2, 'unchanged fields of existing records are not checked');
  assert.deepEqual(at(n1, 'input_voltage_min'), ['Enter a whole number']);
  assert.match(at(n1, 'dimming')[0], /Choose one of: 0-10V, DALI/);
  assert.deepEqual(at(n1, 'input_protocols[0].protocol'), ['Protocol is required']);
  assert.match(at(n2, 'max_wattage')[0], /Enter a number/);
  assert.match(at(n2, 'item')[0], /already in this changeset/);
  assert.match(at(n1, 'item')[0], /also added by another row/);
  assert.deepEqual(at(u, 'name'), ['Give the record a name']);
  assert.ok(!found.some(row => row.field === 'created_on'), 'dynamic defaults are not required');
});

test('findings index merges local and server findings, results and conflicts by record key', () => {
  const run = {
    errors: ['Another changeset is being applied'],
    findings: [{ op: 'r1', field: 'input_protocols[0].protocol', message: 'ilL-Attribute-Dimming Protocol X not found', level: 'error' },
      { op: 'r2', field: '', message: 'Set this before channel approval', level: 'warning' }, { op: '', field: '', message: 'loose', level: 'warning' }],
    conflicts: { r1: { max_wattage: { base: 60, theirs: 65, mine: 70 } } },
    results: [{ id: 'r2', status: 'error', message: 'Item DRV-1 already exists', warnings: ['Saved with a note'] }, { id: 'r9', status: 'checked' }],
  };
  const index = indexFindings([{ key: 'r1', field: 'item', message: 'Driver Item is required', level: 'error' }], run, new Set(['r1', 'r2']));
  assert.equal(topField('input_protocols[0].protocol'), 'input_protocols');
  assert.equal(cellFindings(index, 'r1', 'input_protocols')[0].path, 'input_protocols[0].protocol');
  assert.equal(cellFindings(index, 'r1', 'item')[0].source, 'local');
  assert.equal(recordLevel(index, 'r1'), 'conflict');
  assert.equal(recordLevel(index, 'r2'), 'error');
  assert.equal(recordLevel(index, 'r3'), '');
  assert.deepEqual(index.general.map(row => row.message), ['Another changeset is being applied', 'loose']);
  assert.equal(index.errors, 1 + 2 + 1 + 1);
  assert.equal(index.warnings, 1 + 2);
});

test('review lists new values, old → new changes, table summaries and deactivations', () => {
  let state = workspace();
  const [a, b] = state.records;
  state = cs.edit(state, [{ key: a.key, field: 'max_wattage', value: 4.4 }, { key: a.key, field: 'input_protocols', value: [] }]);
  state = cs.setDeactivate(state, b.key, true);
  ({ state } = cs.addNew(state, DRIVER, schema, { item: 'DRV-1' }));
  const [group] = review(state, schema);
  assert.equal(group.doctype, DRIVER);
  assert.deepEqual(group.items.map(item => [item.label, item.status]), [['PS-60', 'modified'], ['PS-100', 'deactivating'], ['DRV-1', 'new']]);
  assert.deepEqual(group.items[0].changes, [
    { field: 'input_protocols', label: 'Input Protocols', before: '1 row', after: '1 removed' },
    { field: 'max_wattage', label: 'Max Wattage', before: '60', after: '4.4' },
  ]);
  assert.deepEqual(group.items[1].changes, [{ field: 'is_active', label: 'Is Active', before: '1', after: '0' }]);
  assert.deepEqual(group.items[2].changes.map(change => change.after), ['1', 'DRV-1']);
  assert.equal(show('x'.repeat(200)).length, 118);
});

test('embed bridge: open parameters, start request and parent messages', () => {
  assert.deepEqual(openParam('?open=ilL-Spec-Driver:PS:60&open=Item:X,Item:X,bad'), [{ doctype: 'ilL-Spec-Driver', name: 'PS:60' }, { doctype: 'Item', name: 'X' }]);
  assert.deepEqual(startRequest('?changeset=CS-2026-00001&new=UOM'), { changeset: 'CS-2026-00001', open: [], create: 'UOM', readiness: false });
  assert.equal(startRequest('?readiness=1').readiness, true);
  assert.equal(startRequest('?readiness=Yes').readiness, true);
  assert.equal(startRequest('?readiness=0').readiness, false);
  assert.equal(openList(Array.from({ length: 300 }, (_, i) => ({ doctype: 'Item', name: `I${i}` }))).length, 200);
  assert.deepEqual(groupByDoctype([{ doctype: 'Item', name: 'A' }, { doctype: 'UOM', name: 'B' }, { doctype: 'Item', name: 'C' }]), { Item: ['A', 'C'], UOM: ['B'] });
  const parent = { postMessage(message, origin) { this.sent = [message, origin]; } };
  const win = { parent, location: { origin: 'https://site' } };
  assert.equal(notifyParent(win, { type: 'ready' }), true);
  assert.deepEqual(parent.sent, [{ source: 'ill-catalog-studio', type: 'ready' }, 'https://site']);
  assert.equal(notifyParent({ parent: null }, { type: 'ready' }), false);
  const event = data => ({ origin: 'https://site', source: parent, data });
  assert.deepEqual(parentMessage(event({ source: 'ill-command-center', type: 'open' }), win), { source: 'ill-command-center', type: 'open' });
  assert.equal(parentMessage({ ...event({ source: 'ill-command-center' }), origin: 'https://evil' }, win), null);
  assert.equal(parentMessage(event({ source: 'someone-else' }), win), null);
});

test('grid helpers survive the port', () => {
  assert.deepEqual(parseTSV('a\t"b\tc"\n1\t2\n'), [['a', 'b\tc'], ['1', '2']]);
  assert.equal(toTSV([['a', 'b\tc']]), 'a\t"b\tc"');
  assert.deepEqual(coerceCell({ kind: 'field', fieldtype: 'Float' }, '1,234.5'), { ok: true, value: 1234.5 });
  assert.deepEqual(coerceCell({ kind: 'field', fieldtype: 'Select', options: '\nFeed-Through' }, 'feed through'), { ok: true, value: 'Feed-Through' });
  assert.deepEqual(coerceCell({ kind: 'field', fieldtype: 'Check' }, 'yes'), { ok: true, value: 1 });
});

test('api client: query and body encoding, CSRF, Frappe messages and expired sessions', async () => {
  const calls = [];
  const respond = (status, body) => ({ ok: status < 400, status, json: async () => body });
  let next = respond(200, { message: { ok: true } });
  const api = createApi({ csrfToken: 'tok', base: '/b.', fetchImpl: async (url, init) => { calls.push([url, init]); return next; } });
  await api.search('Item', { txt: 'CA01', page: 2 });
  assert.equal(calls[0][0], '/b.search?doctype=Item&txt=CA01&page=2&page_length=20');
  await api.saveChangeset({ name: 'CS-1', revision: 3, ops: [], ui: {} });
  assert.equal(calls[1][1].method, 'POST');
  assert.equal(calls[1][1].headers['X-Frappe-CSRF-Token'], 'tok');
  assert.deepEqual(JSON.parse(calls[1][1].body), { name: 'CS-1', base_revision: 3, ops: [], ui: {} });
  next = respond(417, { _server_messages: JSON.stringify([JSON.stringify({ message: '<b>Choose</b> a catalog DocType' })]) });
  await assert.rejects(api.doctypes(), error => error instanceof StudioError && error.message === 'Choose a catalog DocType' && !error.sessionExpired);
  next = respond(403, {});
  await assert.rejects(api.doctypes(), error => error.sessionExpired);
  next = respond(200, {});
  await assert.rejects(api.doctypes(), /unreadable/);
  assert.equal(frappeMessage({ exc_type: 'ValidationError' }), 'ValidationError');
});

test('missing links name the longest matching DocType, and new records get that name', () => {
  const doctypes = ['Item', 'Item Attribute', 'UOM'];
  assert.deepEqual(missingLink('Item Attribute CCT 27K not found: add it to this changeset or pick an existing one', doctypes), { doctype: 'Item Attribute', name: 'CCT 27K' });
  assert.deepEqual(missingLink('Item DRV-1 not found: add it to this changeset or pick an existing one', doctypes), { doctype: 'Item', name: 'DRV-1' });
  assert.equal(missingLink('Price List X not found: add it to this changeset', doctypes), null);
  assert.equal(missingLink('Driver Item is required', doctypes), null);
  assert.deepEqual(namedValues(DRIVER, 'DRV-1', schema), { item: 'DRV-1' });
  assert.deepEqual(namedValues('UOM', 'Reel', schema), { name: 'Reel' });
  assert.equal(namedValues('Item Price', 'x', schema), null);
});
