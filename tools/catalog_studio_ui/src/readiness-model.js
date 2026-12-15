// The readiness worklist (docs/CATALOG_STUDIO_READINESS_WORKLIST_PLAN.md): every readiness report's
// gaps, one entry per record, filtered, picked and opened in the Studio. Loaded with its dialog (or
// on demand after an Apply), never by the main chunk. The store keeps what was read, the filters and
// the ticked records while the dialog is closed, so reopening it is instant.

export const SEVERITIES = ['error', 'warning', 'info'];
const RANK = { error: 0, warning: 1, info: 2 };
const rank = severity => RANK[severity] ?? RANK.info;
/** The most records one Open loads (the Studio's MAX_OPEN). */
export const OPEN_CAP = 200;
/** Records drawn at a time; "Show more" adds the next page. */
export const PAGE = 150;
export const LINEAR = 'ilL-Fixture-Template';
export const recordId = (doctype, name) => `${doctype}\n${name}`;
export const short = doctype => String(doctype || '').replace(/^ilL-/, '');

export const emptyFilters = () => ({ query: '', severity: 'all', doctype: '', multi: false });

export function initialState() {
  return { sources: null, sourcesError: '', enabled: null, results: {}, filters: emptyFilters(), picked: [], expanded: [] };
}

/** A tiny store for useSyncExternalStore: get, set (a patch or a function) and subscribe. */
export function createStore(state = initialState()) {
  let current = state;
  const listeners = new Set();
  return {
    get: () => current,
    set(update) {
      const next = typeof update === 'function' ? update(current) : { ...current, ...update };
      if (next === current) return;
      current = next;
      for (const listener of [...listeners]) listener(current);
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => { listeners.delete(listener); };
    },
  };
}

// ------------------------------------------------------------ loading

let sequence = 0;

function setResult(store, key, change) {
  store.set(state => {
    const next = change(state.results[key]);
    return next === state.results[key] ? state : { ...state, results: { ...state.results, [key]: next } };
  });
}

/**
 * Read one report (from the server's short cache unless `refresh`). An answer that arrives after a
 * newer request for the same report is dropped. A failed request keeps the rows read before.
 */
export async function loadSource(api, store, key, { refresh = false } = {}) {
  sequence += 1;
  const token = sequence;
  setResult(store, key, previous => ({ rows: null, ...previous, loading: true, token }));
  let patch;
  try {
    const data = await api.readiness(key, { refresh });
    patch = {
      rows: Array.isArray(data?.rows) ? data.rows : [], error: data?.error || '',
      generatedAt: data?.generated_at || null, tookMs: data?.took_ms ?? null, cached: Boolean(data?.cached),
    };
  } catch (error) {
    patch = { error: error?.message || String(error) };
  }
  setResult(store, key, previous => (previous?.token !== token ? previous : { ...previous, ...patch, loading: false }));
}

const starting = new WeakMap();

/** Read the list of reports once, then every enabled report not read yet. */
export function start(api, store) {
  if (starting.has(store)) return starting.get(store);
  const run = (async () => {
    if (!store.get().sources) {
      try {
        const sources = await api.readinessSources();
        const list = Array.isArray(sources) ? sources : [];
        store.set(state => ({ ...state, sources: list, sourcesError: '', enabled: state.enabled || list.filter(row => row.default).map(row => row.key) }));
      } catch (error) {
        store.set({ sourcesError: error?.message || String(error) });
        return;
      }
    }
    const state = store.get();
    await Promise.all((state.enabled || []).filter(key => !state.results[key]).map(key => loadSource(api, store, key)));
  })();
  starting.set(store, run);
  return run.finally(() => starting.delete(store));
}

/** Turn a report on or off. Turning on a report not read yet reads it. */
export function toggleSource(api, store, key) {
  const state = store.get();
  const enabled = state.enabled || [];
  const on = !enabled.includes(key);
  store.set({ enabled: on ? [...enabled, key] : enabled.filter(item => item !== key) });
  return on && !state.results[key] ? loadSource(api, store, key) : Promise.resolve();
}

/**
 * Read the enabled reports again, bypassing the server's cache (Re-check, and after an Apply). Reports
 * that are off are forgotten, so turning one on later reads it fresh.
 */
export function refreshLoaded(api, store) {
  const state = store.get();
  const enabled = new Set(state.enabled || []);
  const keys = Object.keys(state.results);
  const dropped = keys.filter(key => !enabled.has(key));
  if (dropped.length) {
    store.set(current => ({ ...current, results: Object.fromEntries(Object.entries(current.results).filter(([key]) => enabled.has(key))) }));
  }
  return Promise.all(keys.filter(key => enabled.has(key)).map(key => loadSource(api, store, key, { refresh: true })));
}

// ------------------------------------------------------------ grouping and filtering (pure)

/**
 * The enabled reports' rows as one entry per record, worst first:
 * { id, doctype, name, label, family, access, sources: {key: {count, worst}}, problems, counts, worst, text }.
 * A problem two reports share (same field and text) is listed once with both reports.
 */
export function groupRecords(state) {
  const order = (state.sources || []).map(row => row.key);
  const at = key => { const i = order.indexOf(key); return i < 0 ? order.length : i; };
  const byId = new Map();
  for (const key of state.enabled || []) {
    for (const row of state.results?.[key]?.rows || []) {
      if (!row || !row.doctype || row.name === undefined || row.name === null || row.name === '') continue;
      const id = recordId(row.doctype, row.name);
      let record = byId.get(id);
      if (!record) {
        record = { id, doctype: row.doctype, name: String(row.name), label: '', family: '',
          access: row.access || (row.openable ? 'studio' : 'desk'), sources: {}, problems: new Map() };
        byId.set(id, record);
      }
      if (!record.label && row.label && row.label !== row.name) record.label = String(row.label);
      if (!record.family && row.family) record.family = String(row.family);
      const severity = SEVERITIES.includes(row.severity) ? row.severity : 'info';
      const source = record.sources[key] || (record.sources[key] = { count: 0, worst: 'info' });
      source.count += 1;
      if (rank(severity) < rank(source.worst)) source.worst = severity;
      const problemKey = `${row.field || ''}\n${row.problem || ''}`;
      const problem = record.problems.get(problemKey);
      if (problem) {
        if (!problem.sources.includes(key)) problem.sources.push(key);
        if (rank(severity) < rank(problem.severity)) problem.severity = severity;
        if (row.fix && !problem.fixes.includes(row.fix)) problem.fixes.push(row.fix);
        if (!problem.focus && row.focus) problem.focus = row.focus;
      } else {
        record.problems.set(problemKey, {
          key: problemKey, severity, sources: [key], field: row.field || null, focus: row.focus || null,
          fieldLabel: row.field_label || row.field || '', problem: String(row.problem || ''), fixes: row.fix ? [row.fix] : [],
        });
      }
    }
  }
  const records = [...byId.values()].map(record => {
    const problems = [...record.problems.values()].sort((a, b) => rank(a.severity) - rank(b.severity)
      || at(a.sources[0]) - at(b.sources[0]) || a.fieldLabel.localeCompare(b.fieldLabel) || a.problem.localeCompare(b.problem));
    const counts = { error: 0, warning: 0, info: 0 };
    for (const problem of problems) counts[problem.severity] += 1;
    const worst = SEVERITIES.find(severity => counts[severity]) || 'info';
    const text = [record.label, record.name, record.doctype, record.family,
      ...problems.map(problem => `${problem.fieldLabel} ${problem.problem}`)].join(' ').toLowerCase();
    return { ...record, problems, counts, worst, text };
  });
  return records.sort((a, b) => rank(a.worst) - rank(b.worst)
    || Object.keys(b.sources).length - Object.keys(a.sources).length
    || b.counts[a.worst] - a.counts[a.worst]
    || (a.label || a.name).localeCompare(b.label || b.name));
}

const THRESHOLD = { all: RANK.info, warning: RANK.warning, error: RANK.error };

/** Records that pass the filters: worst severity, record type, in two or more reports, and words typed. */
export function filterRecords(records, filters = emptyFilters()) {
  const limit = THRESHOLD[filters.severity] ?? RANK.info;
  const words = String(filters.query || '').toLowerCase().split(/\s+/).filter(Boolean);
  return records.filter(record => rank(record.worst) <= limit
    && (!filters.doctype || record.doctype === filters.doctype)
    && (!filters.multi || Object.keys(record.sources).length > 1)
    && words.every(word => record.text.includes(word)));
}

/** [{doctype, count}] of the records, most first. */
export function doctypeOptions(records) {
  const counts = new Map();
  for (const record of records) counts.set(record.doctype, (counts.get(record.doctype) || 0) + 1);
  return [...counts].map(([doctype, count]) => ({ doctype, count }))
    .sort((a, b) => b.count - a.count || a.doctype.localeCompare(b.doctype));
}

/** {sourceKey: records it lists}. */
export function sourceCounts(records) {
  const counts = {};
  for (const record of records) for (const key of Object.keys(record.sources)) counts[key] = (counts[key] || 0) + 1;
  return counts;
}

/** { records, error, warning, info }: problems by severity over the records. */
export function summarize(records) {
  const out = { records: records.length, error: 0, warning: 0, info: 0 };
  for (const record of records) for (const severity of SEVERITIES) out[severity] += record.counts[severity];
  return out;
}

/**
 * Tell `onBadge` how many records have an error, each time the reports read settle (none loading).
 * Returns the unsubscribe function.
 */
export function watchBadge(store, onBadge) {
  let seen = null;
  return store.subscribe(state => {
    const now = [state.results, state.enabled, state.sources];
    if (seen && now.every((part, i) => part === seen[i])) return;
    seen = now;
    if (Object.values(state.results).some(result => result?.loading)) return;
    onBadge(errorRecords(groupRecords(state)));
  });
}

/** Records with at least one error, for the toolbar badge. */
export const errorRecords = records => records.filter(record => record.counts.error > 0).length;

/** Whether a record can be ticked: the Studio can open it and it is not open already. */
export const pickable = (record, openKeys = new Set()) => record.access === 'studio' && !openKeys.has(record.id);

/** The ticked records to open, in list order: [{doctype, name}], all of them (the caller caps). */
export function toOpen(records, picked, openKeys = new Set()) {
  const wanted = new Set(picked);
  return records.filter(record => wanted.has(record.id) && pickable(record, openKeys))
    .map(record => ({ doctype: record.doctype, name: record.name }));
}

/** Tick (or untick, when every one is ticked) the pickable records shown. Returns the new id list. */
export function toggleShown(shown, picked, openKeys = new Set()) {
  const ids = shown.filter(record => pickable(record, openKeys)).map(record => record.id);
  const current = new Set(picked);
  if (ids.length && ids.every(id => current.has(id))) return picked.filter(id => !ids.includes(id));
  return [...picked, ...ids.filter(id => !current.has(id))];
}

/** Add or remove one id. */
export const toggleId = (list, id) => (list.includes(id) ? list.filter(item => item !== id) : [...list, id]);
