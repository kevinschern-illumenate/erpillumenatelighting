import test from 'node:test';
import assert from 'node:assert/strict';
import {
  clampWidth, defaultSheetWidth, duplicateTicked, mergeView, moveRows, readSheetWidths, rowMatches, setColumn, SHEET_WIDTHS_KEY, tickRange, writeSheetWidths,
} from '../src/sheet-view-model.js';

const cols = [{ key: 'tape_offering' }, { key: 'lens_appearance' }];

test('the filter matches every word; empty rows always show', () => {
  const row = { tape_offering: 'TO-SW-2700-HO', lens_appearance: 'Frosted' };
  assert.ok(rowMatches(row, '', cols));
  assert.ok(rowMatches(row, '2700 frosted', cols));
  assert.ok(!rowMatches(row, '2700 clear', cols));
  assert.ok(rowMatches({ name: 'x', tape_offering: '' }, 'clear', cols), 'a new, empty row stays in view');
  assert.ok(!rowMatches({ is_default: 1 }, 'clear', [...cols, { key: 'is_default' }]));
});

test('a paste or fill on the filtered rows goes back to the right places', () => {
  const list = ['a', 'b', 'c', 'd'].map(v => ({ v }));
  assert.deepEqual(mergeView(list, [1, 3], [{ v: 'B' }, { v: 'D' }, { v: 'E' }]).map(row => row.v), ['a', 'B', 'c', 'D', 'E']);
  assert.deepEqual(tickRange([0, 2, 5, 7], 7, 2), [2, 5, 7]);
  assert.deepEqual(tickRange([0, 2], 9, 2), [2]);
});

test('ticked rows are set, moved and duplicated; locked rows are left alone', () => {
  const list = [{ v: 'a', name: 'r1' }, { v: 'b', is_calculated: 1 }, { v: 'c' }, { v: 'd' }];
  const locked = row => (row.is_calculated ? 'calc' : '');
  assert.deepEqual(setColumn(list, [0, 1, 3], 'note', 'x', locked).map(row => row.note), ['x', undefined, undefined, 'x']);
  assert.deepEqual(moveRows(list, [2, 3], 'top').map(row => row.v), ['c', 'd', 'a', 'b']);
  assert.deepEqual(moveRows(list, [0], 'bottom').map(row => row.v), ['b', 'c', 'd', 'a']);
  const copied = duplicateTicked(list, [2, 0]);
  assert.deepEqual(copied.map(row => row.v), ['a', 'b', 'c', 'a', 'c', 'd']);
  assert.equal(copied[3].name, undefined, 'a copy is a new row');
  assert.equal(duplicateTicked(list, []), list);
});

test('column widths are clamped, kept per table and removed when reset', () => {
  const store = new Map();
  const storage = { getItem: key => store.get(key) ?? null, setItem: (key, value) => store.set(key, value) };
  assert.equal(defaultSheetWidth({ fieldtype: 'Check' }), 72);
  assert.equal(defaultSheetWidth({ fieldtype: 'Link' }), 200);
  assert.equal(clampWidth(5), 48);
  assert.equal(clampWidth(5000), 900);
  writeSheetWidths(storage, 'ilL-Child-Template-Allowed-TapeOffering', { tape_offering: 320 });
  writeSheetWidths(storage, 'other', { a: 100 });
  assert.deepEqual(readSheetWidths(storage, 'ilL-Child-Template-Allowed-TapeOffering'), { tape_offering: 320 });
  writeSheetWidths(storage, 'other', {});
  assert.deepEqual(Object.keys(JSON.parse(store.get(SHEET_WIDTHS_KEY))), ['ilL-Child-Template-Allowed-TapeOffering']);
  assert.deepEqual(readSheetWidths({ getItem: () => 'junk' }, 'x'), {});
});
