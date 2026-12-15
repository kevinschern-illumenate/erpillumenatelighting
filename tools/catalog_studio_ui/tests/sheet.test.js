import test from 'node:test';
import assert from 'node:assert/strict';
import {
  RECORD, clearRange, copyRange, copyTable, duplicateRows, duplicateValues, fillDown, filtersFrom, flatten, insertRows,
  moveRow, pasteRows, pickRows, pickableLinks, removeRows, sheetColumns, stripIdentity, unflatten,
} from '../src/sheet-model.js';

const cols = sheetColumns([
  { fieldname: 'protocol', label: 'Protocol', fieldtype: 'Data', reqd: 1 },
  { fieldname: 'watts', label: 'Watts', fieldtype: 'Float' },
  { fieldname: 'code', label: 'Code', fieldtype: 'Data', read_only: 1 },
]);
const sel = (ar, ac, fr, fc) => ({ ar, ac, fr, fc });

test('paste fills cells, adds rows past the end and skips read-only columns', () => {
  const rows = [{ name: 'r1', protocol: 'DALI' }];
  const { rows: next, changed } = pasteRows(rows, cols, { r: 0, c: 0 }, [['0-10V', '20', 'X'], ['DMX', '30', 'Y']]);
  assert.equal(next.length, 2);
  assert.deepEqual(next[0], { name: 'r1', protocol: '0-10V', watts: 20 });
  assert.deepEqual(next[1], { protocol: 'DMX', watts: 30 });
  assert.equal(changed, 4);
  assert.equal(rows[0].protocol, 'DALI', 'the input is not changed');
});

test('a paste keeps text in a number cell as the grid does, for the checks to flag', () => {
  const { rows } = pasteRows([{}], cols, { r: 0, c: 1 }, [['1,200'], ['lots']]);
  assert.equal(rows[0].watts, 1200);
  assert.equal(typeof rows[1].watts, 'string');
});

test('copy, fill down and clear work on the selected block', () => {
  const rows = [{ protocol: 'A', watts: 1 }, { protocol: 'B', watts: 2 }, { protocol: 'C', watts: 3 }];
  assert.deepEqual(copyRange(rows, cols, sel(0, 0, 1, 1)), [['A', '1'], ['B', '2']]);
  assert.deepEqual(fillDown(rows, cols, sel(0, 0, 2, 0)).map(row => row.protocol), ['A', 'A', 'A']);
  const cleared = clearRange(rows, cols, sel(1, 0, 2, 1));
  assert.deepEqual(cleared.slice(1), [{}, {}]);
  assert.equal(fillDown(rows, cols, sel(1, 1, 1, 1)), rows, 'one row selected: nothing to fill');
});

test('rows are inserted, duplicated without their names, moved and removed', () => {
  const rows = [{ name: 'a', idx: 1, protocol: 'A' }, { name: 'b', idx: 2, protocol: 'B' }];
  assert.deepEqual(insertRows(rows, 1, 2, { watts: 5 }).map(row => row.protocol ?? row.watts), ['A', 5, 5, 'B']);
  const doubled = duplicateRows(rows, [0]);
  assert.deepEqual(doubled.map(row => row.protocol), ['A', 'A', 'B']);
  assert.deepEqual(doubled[1], { protocol: 'A' });
  assert.deepEqual(moveRow(rows, 0, 5).map(row => row.name), ['b', 'a']);
  assert.equal(moveRow(rows, 0, 0), rows);
  assert.deepEqual(removeRows(rows, [0]).map(row => row.name), ['b']);
  assert.deepEqual(stripIdentity({ name: 'x', parent: 'P', parentfield: 't', protocol: 'A' }), { protocol: 'A' });
});

test('one table across records flattens and puts rows back where they belong', () => {
  const entries = [
    { key: 'k1', values: { input_protocols: [{ protocol: 'A' }] } },
    { key: 'k2', values: { input_protocols: [{ protocol: 'B' }, { protocol: 'C' }] } },
    { key: 'k3', values: {} },
  ];
  const flat = flatten(entries, 'input_protocols');
  assert.deepEqual(flat.map(row => row[RECORD]), ['k1', 'k2', 'k2']);
  assert.deepEqual(unflatten(entries, 'input_protocols', flat), [], 'unchanged: no edits');
  const moved = [...flat, { protocol: 'D' }, { protocol: 'E', [RECORD]: 'k3' }];
  moved[1] = { ...moved[1], [RECORD]: 'k1' };
  assert.deepEqual(unflatten(entries, 'input_protocols', moved), [
    { key: 'k1', field: 'input_protocols', value: [{ protocol: 'A' }, { protocol: 'B' }] },
    { key: 'k2', field: 'input_protocols', value: [{ protocol: 'C' }, { protocol: 'D' }] },
    { key: 'k3', field: 'input_protocols', value: [{ protocol: 'E' }] },
  ]);
});

test('copy a table replaces or appends only missing rows', () => {
  const source = [{ name: 's1', protocol: 'A' }, { name: 's2', protocol: 'B' }];
  assert.deepEqual(copyTable(source, [{ name: 't1', protocol: 'Z' }], 'replace'), [{ protocol: 'A' }, { protocol: 'B' }]);
  assert.deepEqual(copyTable(source, [{ name: 't1', protocol: 'A' }], 'append'), [{ name: 't1', protocol: 'A' }, { protocol: 'B' }]);
  assert.notEqual(copyTable(source, [])[0], source[0], 'rows are copies');
  assert.deepEqual(copyTable(source, [], 'fill_empty'), [{ protocol: 'A' }, { protocol: 'B' }], 'an empty table is filled');
  assert.deepEqual(copyTable(source, [{ name: 't1', protocol: 'Z' }], 'fill_empty'), [{ name: 't1', protocol: 'Z' }], 'a filled table is kept');
});

test('pick rows adds one row per new link and skips linked ones', () => {
  const result = pickRows([{ tape: 'T1' }], 'tape', ['T1', 'T2', 'T3', 'T2'], { is_active: 1 });
  assert.deepEqual(result.rows, [{ tape: 'T1' }, { is_active: 1, tape: 'T2' }, { is_active: 1, tape: 'T3' }]);
  assert.equal(result.added, 2);
  assert.equal(result.skipped, 2);
  const links = pickableLinks([{ fieldname: 'a', fieldtype: 'Link', options: 'X' }, { fieldname: 'b', fieldtype: 'Link', options: 'Y', reqd: 1 },
    { fieldname: 'c', fieldtype: 'Link', options: 'Z', read_only: 1 }, { fieldname: 'd', fieldtype: 'Data' }]);
  assert.deepEqual(links.map(link => link.fieldname), ['b', 'a']);
});

test('filters: one value is equals, a list is in, blanks are dropped', () => {
  assert.deepEqual(filtersFrom([{ field: 'cct', values: '3000K' }, { field: 'series', values: 'RA01, RA02 ,' }, { field: '', values: 'x' }, { field: 'y', values: ' ' }]),
    [['cct', '=', '3000K'], ['series', 'in', ['RA01', 'RA02']]]);
});

test('a duplicated record gets -COPY on its name field and loses child-row names', () => {
  const schema = { doctypes: {
    Tpl: { autoname: 'field:code', fields: [{ fieldname: 'code', fieldtype: 'Data' }] },
    Unit: { autoname: 'prompt', fields: [] },
  } };
  const copy = duplicateValues('Tpl', { name: 'RA01', code: 'RA01', rows: [{ name: 'c1', parent: 'RA01', protocol: 'A' }] }, schema);
  assert.deepEqual(copy, { code: 'RA01-COPY', rows: [{ protocol: 'A' }] });
  assert.deepEqual(duplicateValues('Unit', { name: 'Each', uom_name: 'Each' }, schema), { uom_name: 'Each' });
});
