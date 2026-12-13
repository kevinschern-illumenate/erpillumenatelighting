import test from 'node:test';
import assert from 'node:assert/strict';
import { acrossEdits, arrangeColumns, cellPattern, cleanViews, dropView, frozenKey, saveView, sharedFields, viewFrom } from '../src/views-model.js';
import { readPrefs, PREFS_KEY } from '../src/layout-model.js';

const all = [
  { key: '__name', label: 'Name', kind: 'computed', pinned: true },
  { key: 'series', label: 'Series', kind: 'field' },
  { key: 'sublabel', label: 'Sublabel', kind: 'field' },
  { key: 'is_active', label: 'Active', kind: 'field', fieldtype: 'Check' },
  { key: 'rows', label: 'Rows', kind: 'table' },
];

test('a view keeps the columns shown, or none when every column shows', () => {
  const state = { all, frozen: null, sort: { key: 'series', dir: 'desc' }, group: 'is_active', filter: 'SL' };
  const some = viewFrom('  Short  ', { ...state, shown: ['__name', 'sublabel', 'series'] });
  assert.deepEqual(some, { name: 'Short', columns: ['sublabel', 'series'], frozen: null, sort: { key: 'series', dir: 'desc' }, group: 'is_active', filter: 'SL' });
  assert.equal(viewFrom('Every', { ...state, shown: all.map(column => column.key) }).columns, null);
  assert.equal(viewFrom(' ', { ...state, shown: [] }), null, 'a view needs a name');

  let list = saveView([], some);
  list = saveView(list, { ...some, name: 'Other' });
  list = saveView(list, { ...some, name: 'short', filter: '' });
  assert.deepEqual(list.map(view => [view.name, view.filter]), [['Other', 'SL'], ['short', '']], 'the same name, any case, replaces');
  assert.deepEqual(dropView(list, 'Other').map(view => view.name), ['short']);
  for (let i = 0; i < 20; i += 1) list = saveView(list, { name: `V${i}` });
  assert.equal(list.length, 12);
  assert.equal(list.at(-1).name, 'V19');
});

test('stored views are cleaned when the prefs are read', () => {
  assert.deepEqual(cleanViews({ A: [{ name: 'x', columns: ['a', 'a', 3], sort: { key: 'a', dir: 'up' }, group: 5 }, { name: '' }, 'junk'], B: 'no', C: [] }),
    { A: [{ name: 'x', columns: ['a'], frozen: null, sort: null, group: '', filter: '' }] });
  assert.deepEqual(cleanViews(['x']), {});
  const storage = { getItem: () => JSON.stringify({ v: 1, views: { 'ilL-Item': [{ name: 'Mine', columns: ['series'] }] } }) };
  assert.deepEqual(readPrefs(storage).views['ilL-Item'][0].columns, ['series']);
  assert.ok(PREFS_KEY);
});

test('the frozen column can be any field column, and goes first', () => {
  assert.equal(arrangeColumns(all, null), all, 'no choice keeps the same array');
  assert.equal(arrangeColumns(all, '__name'), all);
  assert.equal(arrangeColumns(all, 'rows'), all, 'a table column cannot be frozen');
  const moved = arrangeColumns(all, 'sublabel');
  assert.deepEqual(moved.map(column => [column.key, Boolean(column.pinned)]),
    [['sublabel', true], ['__name', false], ['series', false], ['is_active', false], ['rows', false]]);
  assert.equal(all[0].pinned, true, 'the schema columns are not changed');
  assert.equal(frozenKey(all, 'gone'), '__name');
});

test('=pattern in a cell names a fill; == and plain text do not', () => {
  assert.equal(cellPattern('={series} {sublabel}'), '{series} {sublabel}');
  assert.equal(cellPattern('= {series}-X '), '{series}-X');
  assert.equal(cellPattern('==x'), '');
  assert.equal(cellPattern('=1+2'), '', 'no field token: an ordinary value');
  assert.equal(cellPattern('{series}'), '');
  assert.equal(cellPattern(3), '');
});

test('a field shared by DocTypes is set on their open records', () => {
  const schema = { doctypes: {
    'ilL-A': { fields: [{ fieldname: 'is_active', label: 'Active', fieldtype: 'Check' }, { fieldname: 'notes', fieldtype: 'Small Text' }, { fieldname: 'code', fieldtype: 'Data', read_only: 1 }] },
    'ilL-B': { fields: [{ fieldname: 'is_active', label: 'Is Active', fieldtype: 'Check' }, { fieldname: 'notes', fieldtype: 'Text Editor' }, { fieldname: 'code', fieldtype: 'Data', read_only: 1 }] },
    'ilL-C': { fields: [{ fieldname: 'status', fieldtype: 'Select', options: 'A\nB' }] },
    'ilL-D': { fields: [{ fieldname: 'status', fieldtype: 'Select', options: 'A\nB' }, { fieldname: 'is_active', fieldtype: 'Check' }] },
    'ilL-Row': { istable: 1, fields: [{ fieldname: 'is_active', fieldtype: 'Check' }] },
  } };
  const shared = sharedFields(schema, ['ilL-A', 'ilL-B', 'ilL-C', 'ilL-D', 'ilL-Row']);
  assert.deepEqual(shared.map(item => [item.fieldname, item.doctypes]), [['is_active', ['ilL-A', 'ilL-B', 'ilL-D']], ['status', ['ilL-C', 'ilL-D']]]);
  assert.equal(shared[0].label, 'Active');
  const entries = [
    { key: 1, doctype: 'ilL-A', values: { is_active: 1 } },
    { key: 2, doctype: 'ilL-A', values: { is_active: 0 } },
    { key: 3, doctype: 'ilL-B', values: {} },
    { key: 4, doctype: 'ilL-D', values: { is_active: 1 } },
    { key: 5, doctype: 'ilL-D', values: null },
  ];
  assert.deepEqual(acrossEdits(entries, 'is_active', 0, ['ilL-A', 'ilL-B']),
    { edits: [{ key: 1, field: 'is_active', value: 0 }, { key: 3, field: 'is_active', value: 0 }], same: 1, byDoctype: { 'ilL-A': 1, 'ilL-B': 1 } });
});
