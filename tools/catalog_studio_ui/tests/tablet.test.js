import test from 'node:test';
import assert from 'node:assert/strict';
import { layoutMode, sizeVars, clampInspector, readPrefs, writePrefs, emptyPrefs, defaultFont, PREFS_KEY } from '../src/layout-model.js';
import { evaluateCondition, conditionMet } from '../src/depends-model.js';
import { groupSections, sectionOf, fieldMatches, chipCounts, isShort, FIRST_SECTION } from '../src/inspector-model.js';

test('layout modes follow the Studio width', () => {
  assert.equal(layoutMode(1500), 'wide');
  assert.equal(layoutMode(1280), 'wide');
  assert.equal(layoutMode(1180), 'medium');
  assert.equal(layoutMode(900), 'medium');
  assert.equal(layoutMode(820), 'narrow');
  assert.equal(layoutMode(590), 'narrow');
  assert.equal(layoutMode(0), 'wide', 'unmeasured: the desktop layout');
});

test('text sizes: desktop keeps 13 px, touch gets Large and 40 px rows, help text stays at least 12 px', () => {
  assert.equal(defaultFont(false), 13);
  assert.equal(defaultFont(true), 15);
  assert.deepEqual(sizeVars(13, false), { '--fs': '13px', '--fs-grid': '12px', '--fs-small': '12px', '--row-h': '28px' });
  assert.deepEqual(sizeVars(16, true), { '--fs': '16px', '--fs-grid': '15px', '--fs-small': '14px', '--row-h': '40px' });
  assert.equal(sizeVars(99, false)['--fs'], '13px', 'unknown sizes fall back');
});

test('the Inspector stays between 300 px and 60% of the main area', () => {
  assert.equal(clampInspector(200, 1200), 300);
  assert.equal(clampInspector(900, 1200), 720);
  assert.equal(clampInspector(420, 1200), 420);
  assert.equal(clampInspector(500, 400), 300, 'never below the minimum');
});

test('layout preferences round-trip and ignore anything unreadable', () => {
  const store = new Map();
  const storage = { getItem: key => store.get(key) ?? null, setItem: (key, value) => store.set(key, value) };
  assert.deepEqual(readPrefs(storage), emptyPrefs());
  const prefs = { ...emptyPrefs(), explorer: 'collapsed', inspectorWidth: { medium: 480 }, font: 15,
    sections: { 'ilL-Fixture-Template': ['Optics'] }, filters: { Item: 'changed' } };
  writePrefs(storage, prefs);
  assert.deepEqual(readPrefs(storage), prefs);
  store.set(PREFS_KEY, JSON.stringify({ v: 1, explorer: 'sideways', inspectorWidth: { wide: 'x', medium: 12 }, font: 99,
    sections: { A: 'nope', B: ['ok', 3] }, filters: { A: 'everything' } }));
  assert.deepEqual(readPrefs(storage), { ...emptyPrefs(), sections: { B: ['ok'] } });
  store.set(PREFS_KEY, '{not json');
  assert.deepEqual(readPrefs(storage), emptyPrefs());
  store.set(PREFS_KEY, JSON.stringify({ v: 2, explorer: 'collapsed' }));
  assert.equal(readPrefs(storage).explorer, 'open', 'another version is ignored');
  assert.doesNotThrow(() => writePrefs({ setItem() { throw new Error('quota'); } }, prefs));
  assert.deepEqual(readPrefs(null), emptyPrefs());
});

test('depends_on: the forms catalog DocTypes use', () => {
  const doc = { type: 'Linear', is_dimmable: 1, off: 0, finishes: [{ finish: 'BK' }], none: [], watts: 12, code: '12' };
  const cases = [
    ['is_dimmable', true], ['off', false], ['finishes', true], ['none', false], ['missing', false],
    ['eval:doc.type=="Linear"', true], ["eval:doc.type == 'Downlight'", false], ['eval:doc.type!="Linear"', false],
    ['eval:doc.is_dimmable', true], ['eval:!doc.off', true], ['eval:doc.is_dimmable && doc.off', false],
    ['eval:doc.is_dimmable || doc.off', true], ['eval:(doc.off || doc.is_dimmable) && doc.type === "Linear"', true],
    ['eval:doc.watts > 10', true], ['eval:doc.watts <= 10', false], ['eval:doc.code == 12', true],
    ['eval:in_list(["Linear", "Panel"], doc.type)', true], ['eval:["Panel"].includes(doc.type)', false],
    ['eval:doc.finishes.length', true], ['eval:doc.none.length > 0', false], ['eval:doc.missing == null', true],
    ['eval:doc.type.includes("Lin")', true], ['', true],
  ];
  for (const [expression, expected] of cases) assert.equal(evaluateCondition(expression, doc), expected, expression);
});

test('depends_on: anything not understood is unknown, and unknown shows the field', () => {
  for (const expression of ['eval:frappe.user.has_role("X")', 'eval:doc.a = 1', 'fn:custom', 'eval:doc.type ==', 'eval:parent.x', 'a b', 'eval:doc.x.foo()', 'eval:"unterminated']) {
    assert.equal(evaluateCondition(expression, {}), null, expression);
    assert.equal(conditionMet({ fieldname: 'f', depends_on: expression }, {}), true, expression);
  }
  assert.equal(conditionMet({ fieldname: 'f', depends_on: 'eval:doc.on' }, { on: 0 }), false);
  assert.equal(conditionMet({ fieldname: 'f' }, {}), true);
});

test('sections follow the Desk form: tabs, labelled sections and a first unlabelled group', () => {
  const fields = [
    { fieldname: 'code' }, { fieldname: 'lens', section: 'Optics' }, { fieldname: 'beam', section: 'Optics' },
    { fieldname: 'slug', tab: 'Website', section: 'Website' }, { fieldname: 'meta', tab: 'Website', section: 'SEO' },
  ];
  assert.equal(sectionOf(fields[0]), FIRST_SECTION);
  assert.deepEqual(groupSections(fields).map(group => [group.key, group.fields.map(field => field.fieldname)]), [
    ['Main', ['code']], ['Optics', ['lens', 'beam']], ['Website', ['slug']], ['Website › SEO', ['meta']],
  ]);
  assert.equal(groupSections([{ fieldname: 'a' }, { fieldname: 'b' }]).length, 1, 'no labels: one group');
});

test('find a field and the filter chips', () => {
  const fields = [
    { fieldname: 'code', label: 'Template Code', reqd: 1 }, { fieldname: 'lens', label: 'Lens Finish', description: 'Diffuser colour' },
    { fieldname: 'watts', label: 'Watts' },
  ];
  const values = { code: 'T1', lens: '', watts: 4 };
  const facts = { changed: new Set(['watts']), problems: new Set(['lens']) };
  const pick = options => fields.filter(field => fieldMatches(field, { values, facts, ...options })).map(field => field.fieldname);
  assert.deepEqual(pick({ needle: 'finish' }), ['lens']);
  assert.deepEqual(pick({ needle: 'colour' }), ['lens'], 'descriptions are searched');
  assert.deepEqual(pick({ chip: 'filled' }), ['code', 'watts']);
  assert.deepEqual(pick({ chip: 'changed' }), ['watts']);
  assert.deepEqual(pick({ chip: 'required' }), ['code']);
  assert.deepEqual(pick({ chip: 'problems', needle: 'watt' }), []);
  assert.deepEqual(chipCounts(fields, values, facts), { all: 3, filled: 2, changed: 1, required: 1, problems: 1 });
  assert.equal(isShort({ fieldtype: 'Int' }), true);
  assert.equal(isShort({ fieldtype: 'Small Text' }), false);
  assert.equal(isShort({ fieldtype: 'Table' }), false);
});
