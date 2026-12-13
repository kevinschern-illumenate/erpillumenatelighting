import test from 'node:test';
import assert from 'node:assert/strict';
import { cleanUsage, emptyUsage, groupRecipes, guessCode, noteUsage, usedText } from '../src/usage-model.js';

test('usage counts recipes, sets, bulk edits and typed cells, and keeps after-steps once', () => {
  let usage = emptyUsage();
  usage = noteUsage(usage, 'recipes', 'RCP-1', { after: ['Generate Spec', ' '], label: 'New family' });
  usage = noteUsage(usage, 'recipes', 'RCP-1', { after: ['Generate Spec'], label: 'New family' });
  usage = noteUsage(usage, 'sets', 'RCP-2');
  usage = noteUsage(usage, 'bulk');
  usage = noteUsage(usage, 'typed');
  assert.equal(noteUsage(usage, 'recipes', ''), usage, 'a recipe needs a name');
  assert.equal(noteUsage(usage, 'other'), usage);
  assert.deepEqual(usage, { recipes: { 'RCP-1': 2 }, sets: { 'RCP-2': 1 }, bulk: 1, typed: 1, after: [{ name: 'RCP-1', label: 'New family', steps: ['Generate Spec'] }] });
  assert.deepEqual(cleanUsage({ recipes: { a: 2, b: -1, '': 3 }, sets: 'x', bulk: '2', typed: 'many', after: [{ label: 'L', steps: [] }, 'junk'] }),
    { recipes: { a: 2 }, sets: {}, bulk: 2, typed: 0, after: [{ label: 'L', steps: [] }] });
  assert.deepEqual(cleanUsage(undefined), emptyUsage());
});

test('the library groups by job, most used first', () => {
  const rows = [
    { recipe_name: 'Swap a driver', builtin: 1, product_type: 'Maintenance', use_count: 1 },
    { recipe_name: 'Retire a family', builtin: 1, product_type: 'Maintenance', use_count: 7 },
    { recipe_name: 'New profile family', builtin: 1, product_type: 'New products' },
    { recipe_name: 'Linear', builtin: 1, product_type: 'Linear fixture' },
    { recipe_name: 'Mine', builtin: 0, product_type: '' },
  ];
  assert.deepEqual(groupRecipes(rows).map(([group, list]) => [group, list.map(row => row.recipe_name)]), [
    ['Yours and shared', ['Mine']],
    ['New products', ['New profile family']],
    ['Maintenance', ['Retire a family', 'Swap a driver']],
    ['Built in · Linear fixture', ['Linear']],
  ]);
  const now = new Date(2026, 11, 13);
  assert.equal(usedText({ use_count: 0 }), '');
  assert.match(usedText({ use_count: 1, last_used: '2026-12-03 10:00:00' }, now), /^used once, last \S+/);
  assert.match(usedText({ use_count: 4, last_used: '2025-12-03 10:00:00' }, now), /^used 4 times, last .*2025/);
});

test('a family code is guessed from the name', () => {
  assert.equal(guessCode('ILL-RA01-SW'), 'RA01');
  assert.equal(guessCode('cascade-ca01'), 'ca01');
  assert.equal(guessCode('ILL-DEMO-SW'), 'DEMO');
  assert.equal(guessCode('TPL'), 'TPL');
});
