import test from 'node:test';
import assert from 'node:assert/strict';
import * as cs from '../src/changeset-model.js';
import { indexFindings, keyOf } from '../src/findings-model.js';
import { review } from '../src/diff-model.js';
import { bulkResults, describeFilters, typedValue } from '../src/bulk-model.js';

const SCHEMA = { doctypes: {
  Item: { autoname: 'field:item_code', allow_rename: 1, fields: [
    { fieldname: 'item_code', label: 'Item Code', fieldtype: 'Data', reqd: 1 },
    { fieldname: 'item_name', label: 'Item Name', fieldtype: 'Data' },
    { fieldname: 'disabled', label: 'Disabled', fieldtype: 'Check' },
  ] },
} };

function loaded(name, record = { item_code: name }) {
  return cs.addExisting(cs.emptyState(), 'Item', [{ name, modified: 'M1', record }]);
}

test('rename: an op of its own, before an edit of the same record, and undone by an empty name', () => {
  let { state, added: [key] } = loaded('OLD');
  state = cs.setRename(state, key, '  NEW ');
  assert.equal(cs.status(cs.find(state, key)), 'renamed');
  assert.equal(cs.label(cs.find(state, key), SCHEMA), 'OLD → NEW');
  state = cs.edit(state, [{ key, field: 'item_name', value: 'Renamed' }]);
  const ops = cs.toOps(state, SCHEMA);
  assert.deepEqual(ops.map(op => [op.id, op.op]), [[`${key}/rename`, 'rename'], [key, 'update']]);
  assert.equal(ops[0].new_name, 'NEW');
  assert.equal(cs.counts(state).rename, 1);
  assert.equal(review(state, SCHEMA)[0].items[0].changes[0].after, 'NEW');
  assert.equal(cs.setRename(state, key, 'OLD').records[0].rename, undefined);
  assert.equal(cs.revertRecord(state, key).records[0].rename, undefined);
});

test('rename and bulk changes survive a save and a reopen, with or without editor state', () => {
  let { state, added: [key] } = loaded('OLD');
  state = cs.setRename(state, key, 'NEW');
  state = cs.addBulk(state, { doctype: 'Item', filters: [['item_group', '=', 'Drivers']], set: { disabled: 1 }, expected: 12 }).state;
  const ops = cs.toOps(state, SCHEMA);
  assert.deepEqual(ops.at(-1), { id: state.bulk[0].key, op: 'update_where', doctype: 'Item', filters: [['item_group', '=', 'Drivers']], set: { disabled: 1 }, expected: 12 });
  const ui = JSON.parse(JSON.stringify(cs.serialize(state)));
  const restored = cs.restore(ui, ops);
  assert.equal(restored.state.bulk.length, 1);
  assert.equal(restored.state.records[0].rename, 'NEW', 'a renamed record is kept whole, not reloaded by name');
  // Made through the API (a revert): one entry per record, the bulk change in its list.
  const rebuilt = cs.restore(null, [{ id: 'r1', op: 'rename', doctype: 'Item', name: 'NEW', new_name: 'OLD' },
    { id: 'r2', op: 'update', doctype: 'Item', name: 'NEW', set: { item_name: 'x' }, base: { item_name: 'y' } }, ...ops.slice(-1)]);
  assert.equal(rebuilt.state.records.length, 1);
  assert.equal(rebuilt.state.records[0].rename, 'OLD');
  assert.equal(rebuilt.state.records[0].op.id, 'r2');
  assert.deepEqual(rebuilt.reload, { Item: ['NEW'] });
  assert.equal(rebuilt.state.bulk.length, 1);
  const adopted = cs.adoptLoaded(rebuilt.state, 'Item', [{ name: 'NEW', modified: 'M2', record: { item_code: 'NEW', item_name: 'y' } }]);
  assert.equal(adopted.state.records[0].values.item_name, 'x');
  assert.equal(adopted.state.records[0].rename, 'OLD');
  assert.equal(cs.removeBulk(state, state.bulk[0].key).bulk.length, 0);
});

test('findings: a rename reports on its record, a bulk change gathers its records\' problems', () => {
  const run = {
    findings: [{ op: 'r1/rename', field: '', message: 'Item NEW already exists in ERPNext', level: 'error' }],
    conflicts: { r1: { item_name: { base: 'a', theirs: 'b', mine: 'c' } } },
    results: [
      { id: 'r1/rename', op: 'rename', doctype: 'Item', name: 'NEW', old_name: 'OLD', status: 'renamed', message: '', warnings: [] },
      { id: 'r1', op: 'update', doctype: 'Item', name: 'NEW', status: 'updated', message: '', warnings: [] },
      { id: 'r2:A', op: 'update', doctype: 'Item', name: 'A', where: 'r2', status: 'updated', message: '', warnings: [] },
      { id: 'r2:B', op: 'update', doctype: 'Item', name: 'B', where: 'r2', status: 'error', message: 'Locked', warnings: [] },
    ],
  };
  const index = indexFindings([], run, new Set(['r1', 'r2']));
  assert.equal(keyOf('r1/rename'), 'r1');
  assert.equal(index.byKey.get('r1').row[0].message, 'Item NEW already exists in ERPNext');
  assert.equal(index.byKey.get('r1').result.op, 'update', 'the record\'s own update is its result');
  assert.ok(index.byKey.get('r1').conflicts.item_name);
  assert.deepEqual(index.byKey.get('r2').row.map(item => item.message), ['B: Locked']);
  assert.deepEqual(index.general, []);
  assert.deepEqual(bulkResults(run.results), [{ id: 'r2', doctype: 'Item', total: 2, counts: { updated: 1, error: 1 }, problems: ['B: Locked'] }]);
});

test('bulk values are typed from what was typed', () => {
  const check = { fieldtype: 'Check' };
  const text = { fieldtype: 'Data' };
  assert.equal(typedValue(check, '=', '1'), 1);
  assert.equal(typedValue(text, '=', '007'), '007');
  assert.deepEqual(typedValue({ fieldtype: 'Int' }, 'in', '1, 2,,3'), [1, 2, 3]);
  assert.equal(typedValue(text, 'is', 'not set'), 'not set');
  assert.equal(typedValue(text, 'is', ''), 'set');
  assert.equal(typedValue(check, '=', ''), '');
  assert.equal(describeFilters([['item_group', '=', 'Drivers'], ['name', 'in', ['A', 'B']]]), 'item_group = Drivers and name in A, B');
});
