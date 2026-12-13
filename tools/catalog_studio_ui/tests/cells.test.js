import test from 'node:test';
import assert from 'node:assert/strict';
import { calculatedRow, isJsonList, jsonColumnType, keepLocked, readJsonList, tablePreview, writeJsonList } from '../src/cells-model.js';

test('a JSON list reads as rows and writes back as the cell held it', () => {
  const text = JSON.stringify([{ code: 'BK', value: 'Black', label: 'Black', is_default: true }, { value: 'White', label: 'White', code: 'WH', is_default: false, sort: 2 }], null, 1);
  const read = readJsonList(text);
  assert.ok(read.ok);
  assert.deepEqual(read.columns, ['value', 'label', 'code', 'is_default', 'sort']);
  assert.equal(jsonColumnType(read.rows, 'is_default'), 'Check');
  assert.equal(jsonColumnType(read.rows, 'sort'), 'Float');
  assert.equal(jsonColumnType(read.rows, 'label'), 'Data');
  const rows = [...read.rows, { value: '', label: '' }];
  rows[1] = { ...rows[1], is_default: 1 };
  const written = writeJsonList(rows, read.columns, text);
  assert.equal(typeof written, 'string');
  assert.deepEqual(JSON.parse(written), [
    { value: 'Black', label: 'Black', code: 'BK', is_default: true },
    { value: 'White', label: 'White', code: 'WH', is_default: true, sort: 2 },
  ], 'empty rows go; a flag that was true/false stays a boolean');
  assert.deepEqual(writeJsonList([{ value: 'A' }], ['value'], [{ value: 'B' }]), [{ value: 'A' }], 'a list stays a list');
  assert.equal(writeJsonList([], ['value'], 'x'), '');
});

test('plain lists, empty cells and shapes that are not lists', () => {
  assert.deepEqual(readJsonList('["2700K", "3000K"]'), { ok: true, plain: true, rows: [{ value: '2700K' }, { value: '3000K' }], columns: ['value'] });
  assert.deepEqual(writeJsonList([{ value: '2700K' }, { value: '' }], ['value'], '[]', true), '[\n "2700K"\n]');
  assert.deepEqual(readJsonList(''), { ok: true, rows: [], columns: ['value', 'label'], plain: false });
  assert.deepEqual(readJsonList(null).rows, []);
  assert.match(readJsonList('{"a": 1}').error, /one JSON object/);
  assert.match(readJsonList('[1, {"a": 1}]').error, /mixes/);
  assert.match(readJsonList('[{"a": {"b": 1}}]').error, /nested/);
  assert.match(readJsonList('[{').error, /^Not valid JSON/);
  assert.ok(isJsonList({ fieldname: 'allowed_values_json', fieldtype: 'JSON' }));
  assert.ok(isJsonList({ fieldname: 'attribute_options_json', fieldtype: 'Long Text' }));
  assert.ok(!isJsonList({ fieldname: 'notes', fieldtype: 'Long Text' }));
  assert.ok(!isJsonList({ fieldname: 'x_json', fieldtype: 'Table' }));
});

test('calculated rows are kept through paste, fill and clear; tables preview their rows', () => {
  const before = [{ spec: 'CRI', value: '90', is_calculated: 1 }, { spec: 'Lumens', value: '' }];
  const after = [{ spec: 'CRI', value: '' }, { spec: 'Lumens', value: '800' }, { spec: 'New', value: '1' }];
  assert.ok(calculatedRow(before[0]));
  assert.equal(calculatedRow(before[1]), '');
  assert.deepEqual(keepLocked(before, after, calculatedRow), [before[0], after[1], after[2]]);
  assert.equal(keepLocked(before, after, null), after);
  assert.equal(tablePreview([]), 'No rows');
  assert.equal(tablePreview([{ name: 'r1', idx: 1, driver: 'PS-100', note: '', extra: { a: 1 } }, { driver: 'PS-60', note: 'old' }]), '1. PS-100\n2. PS-60 · old');
  assert.equal(tablePreview(Array.from({ length: 7 }, (_, i) => ({ n: i })), 5).split('\n').at(-1), '…and 2 more');
});
