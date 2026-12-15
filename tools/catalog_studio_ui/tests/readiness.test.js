import test from 'node:test';
import assert from 'node:assert/strict';
import {
  createStore, doctypeOptions, emptyFilters, errorRecords, filterRecords, groupRecords, initialState, loadSource, OPEN_CAP,
  pickable, recordId, refreshLoaded, sourceCounts, start, summarize, toggleId, toggleShown, toggleSource, toOpen, watchBadge,
} from '../src/readiness-model.js';

const SOURCES = [
  { key: 'cad', label: 'AutoCAD', default: true },
  { key: 'products', label: 'Products', default: true },
  { key: 'spec_sheet', label: 'Spec sheet', default: false },
  { key: 'listing', label: 'Website listing', default: false },
];
const row = (source, severity, doctype, name, problem, extra = {}) => ({
  source, severity, doctype, name, problem, label: name, family: '', field: null, fix: '', access: 'studio', openable: true,
  focus: null, field_label: '', ...extra,
});
const T = 'ilL-Fixture-Template';
const K = 'ilL-Extrusion-Kit-Template';

function stateWith(results, enabled = ['cad', 'products', 'spec_sheet', 'listing']) {
  return { ...initialState(), sources: SOURCES, enabled, results: Object.fromEntries(Object.entries(results).map(([key, rows]) => [key, { rows }])) };
}

test('readiness: one entry per record, shared gaps merged, worst first', () => {
  const state = stateWith({
    cad: [row('cad', 'warning', T, 'CA01', 'No side bend', { field: 'minimum_side_bend_diameter_mm', focus: 'minimum_side_bend_diameter_mm', field_label: 'Side Bend', fix: 'Set it' })],
    spec_sheet: [
      row('spec_sheet', 'error', T, 'CA01', 'Hero Image is missing', { field: 'hero_image', focus: 'hero_image', field_label: 'Hero Image', fix: 'Generate Spec stops' }),
      row('spec_sheet', 'error', K, 'KIT-1', 'Kit Components (at least one row)', { label: 'Kit one', field: 'kit_components' }),
    ],
    listing: [row('listing', 'warning', T, 'CA01', 'Hero Image is missing', { field: 'hero_image', field_label: 'Hero Image', fix: 'The sync reads it', label: 'Channel A' })],
    products: [row('products', 'info', 'ilL-Product-Publication', 'PUB-1', 'Publication: READY', { access: 'desk', openable: false })],
  });
  const records = groupRecords(state);
  assert.deepEqual(records.map(record => record.id), [recordId(T, 'CA01'), recordId(K, 'KIT-1'), recordId('ilL-Product-Publication', 'PUB-1')]);
  const [first, kit, publication] = records;
  assert.equal(first.label, 'Channel A');
  assert.equal(first.worst, 'error');
  assert.deepEqual(Object.keys(first.sources).sort(), ['cad', 'listing', 'spec_sheet']);
  assert.deepEqual(first.counts, { error: 1, warning: 1, info: 0 });
  const hero = first.problems[0];
  assert.equal(hero.problem, 'Hero Image is missing');
  assert.equal(hero.severity, 'error');
  assert.deepEqual(hero.sources, ['spec_sheet', 'listing']);
  assert.deepEqual(hero.fixes, ['Generate Spec stops', 'The sync reads it']);
  assert.equal(hero.focus, 'hero_image');
  assert.equal(first.problems[1].fieldLabel, 'Side Bend');
  assert.equal(kit.label, 'Kit one');
  assert.equal(kit.problems[0].fieldLabel, 'kit_components');
  assert.equal(publication.access, 'desk');
  assert.equal(errorRecords(records), 2);
  assert.deepEqual(sourceCounts(records), { cad: 1, spec_sheet: 2, listing: 1, products: 1 });
  assert.deepEqual(summarize(records), { records: 3, error: 2, warning: 1, info: 1 });
  assert.deepEqual(doctypeOptions(records), [{ doctype: K, count: 1 }, { doctype: T, count: 1 }, { doctype: 'ilL-Product-Publication', count: 1 }]);
});

test('readiness: only enabled reports count, and odd rows are skipped', () => {
  const state = stateWith({
    cad: [row('cad', 'error', T, 'CA01', 'No combination'), { severity: 'error', doctype: T, problem: 'no name' }, row('cad', 'loud', T, 'CA02', 'odd')],
    products: [row('products', 'error', 'ilL-Webflow-Product', 'P1', 'Images: none')],
  }, ['cad']);
  const records = groupRecords(state);
  assert.deepEqual(records.map(record => record.name), ['CA01', 'CA02']);
  assert.equal(records[1].worst, 'info');
  assert.deepEqual(groupRecords({ ...state, enabled: null }), []);
});

test('readiness: filters by severity, type, two reports and words', () => {
  const records = groupRecords(stateWith({
    cad: [row('cad', 'error', T, 'CA01', 'No combination'), row('cad', 'info', K, 'KIT-1', 'Excluded from the CAD catalog')],
    products: [row('products', 'warning', T, 'CA01', 'Spec sheet: No spec sheet', { field_label: 'Spec Sheet' }), row('products', 'warning', 'ilL-Webflow-Product', 'P1', 'Docs: No documents')],
  }));
  const names = filters => filterRecords(records, { ...emptyFilters(), ...filters }).map(record => record.name);
  assert.deepEqual(names({}), ['CA01', 'P1', 'KIT-1']);
  assert.deepEqual(names({ severity: 'error' }), ['CA01']);
  assert.deepEqual(names({ severity: 'warning' }), ['CA01', 'P1']);
  assert.deepEqual(names({ doctype: K }), ['KIT-1']);
  assert.deepEqual(names({ multi: true }), ['CA01']);
  assert.deepEqual(names({ query: 'spec SHEET' }), ['CA01']);
  assert.deepEqual(names({ query: 'excluded kit' }), ['KIT-1']);
  assert.deepEqual(names({ query: 'nothing-like-this' }), []);
});

test('readiness: ticking, opening and records already open', () => {
  const records = groupRecords(stateWith({
    cad: [row('cad', 'error', T, 'A', 'x'), row('cad', 'error', T, 'B', 'x'), row('cad', 'error', 'Item', 'GONE', 'x', { access: 'missing', openable: false })],
  }));
  const open = new Set([recordId(T, 'B')]);
  assert.equal(pickable(records.find(record => record.name === 'A'), open), true);
  assert.equal(pickable(records.find(record => record.name === 'B'), open), false);
  assert.equal(pickable(records.find(record => record.name === 'GONE'), open), false);
  const all = toggleShown(records, [], open);
  assert.deepEqual(all, [recordId(T, 'A')]);
  assert.deepEqual(toggleShown(records, all, open), []);
  assert.deepEqual(toOpen(records, [recordId(T, 'B'), recordId(T, 'A'), recordId('Item', 'GONE')], open), [{ doctype: T, name: 'A' }]);
  assert.deepEqual(toggleId(['a'], 'b'), ['a', 'b']);
  assert.deepEqual(toggleId(['a', 'b'], 'a'), ['b']);
  assert.equal(OPEN_CAP, 200);
});

function fakeApi(answers) {
  const calls = [];
  return {
    calls,
    readinessSources: async () => { calls.push(['sources']); return SOURCES; },
    readiness: (source, { refresh = false } = {}) => {
      calls.push([source, refresh]);
      const answer = answers[source];
      return typeof answer === 'function' ? answer(refresh) : Promise.resolve(answer);
    },
  };
}

test('readiness store: starts with the default reports, reads others on demand, refreshes after an Apply', async () => {
  const api = fakeApi({
    cad: { rows: [row('cad', 'error', T, 'A', 'x')], generated_at: '2026-12-15 10:00:00', took_ms: 12 },
    products: { rows: [], error: 'This report could not be read: boom' },
    spec_sheet: { rows: [row('spec_sheet', 'error', T, 'A', 'Hero Image is missing')] },
  });
  const store = createStore();
  const badges = [];
  watchBadge(store, count => badges.push(count));
  await Promise.all([start(api, store), start(api, store)]);
  assert.deepEqual(api.calls, [['sources'], ['cad', false], ['products', false]]);
  let state = store.get();
  assert.deepEqual(state.enabled, ['cad', 'products']);
  assert.equal(state.results.cad.rows.length, 1);
  assert.equal(state.results.cad.generatedAt, '2026-12-15 10:00:00');
  assert.equal(state.results.products.error, 'This report could not be read: boom');
  assert.equal(badges.at(-1), 1);
  await start(api, store);
  assert.equal(api.calls.length, 3, 'reports already read are not read again');

  await toggleSource(api, store, 'spec_sheet');
  assert.deepEqual(api.calls.at(-1), ['spec_sheet', false]);
  assert.equal(groupRecords(store.get())[0].problems.length, 2);
  await toggleSource(api, store, 'spec_sheet');
  assert.deepEqual(store.get().enabled, ['cad', 'products']);
  assert.equal(api.calls.length, 4, 'turning a report off reads nothing');

  await refreshLoaded(api, store);
  assert.deepEqual(api.calls.slice(4), [['cad', true], ['products', true]]);
  state = store.get();
  assert.equal(state.results.spec_sheet, undefined, 'a report turned off is forgotten, so it is read fresh next time');
});

test('readiness store: a late answer is dropped and a failed request keeps the rows', async () => {
  let release;
  const api = fakeApi({
    cad: refresh => (refresh
      ? Promise.resolve({ rows: [row('cad', 'error', T, 'NEW', 'x')] })
      : new Promise(resolve => { release = () => resolve({ rows: [row('cad', 'error', T, 'OLD', 'x')] }); })),
    products: () => Promise.reject(new Error('offline')),
  });
  const store = createStore({ ...initialState(), sources: SOURCES, enabled: ['cad', 'products'] });
  const slow = loadSource(api, store, 'cad');
  await loadSource(api, store, 'cad', { refresh: true });
  release();
  await slow;
  assert.deepEqual(store.get().results.cad.rows.map(item => item.name), ['NEW']);
  assert.equal(store.get().results.cad.loading, false);

  store.set(current => ({ ...current, results: { ...current.results, products: { rows: [row('products', 'error', T, 'KEEP', 'x')] } } }));
  await loadSource(api, store, 'products');
  assert.equal(store.get().results.products.error, 'offline');
  assert.deepEqual(store.get().results.products.rows.map(item => item.name), ['KEEP']);
});

test('readiness store: a failed report list is shown and nothing else is read', async () => {
  const api = { readinessSources: async () => { throw new Error('Your ERPNext session has expired'); }, readiness: async () => assert.fail('no report read') };
  const store = createStore();
  await start(api, store);
  assert.equal(store.get().sourcesError, 'Your ERPNext session has expired');
  assert.equal(store.get().sources, null);
});
