// The readiness worklist (docs/CATALOG_STUDIO_READINESS_WORKLIST_PLAN.md): what every readiness
// report says each record still needs, ticked and opened in the Studio. Loaded on first use (speed PDR SD5).
import { useEffect, useMemo, useState, useSyncExternalStore } from 'react';
import { Dialog } from './Dialog.jsx';
import { deskUrl } from './schema-model.js';
import {
  createStore, doctypeOptions, filterRecords, groupRecords, LINEAR, OPEN_CAP, PAGE, pickable, recordId, refreshLoaded,
  short, sourceCounts, start, summarize, toggleId, toggleShown, toggleSource, toOpen, watchBadge,
} from './readiness-model.js';

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const SEVERITY_LABEL = { error: 'Error', warning: 'Warning', info: 'Note' };
const time = at => {
  const date = at ? new Date(String(at).replace(' ', 'T')) : null;
  return date && !Number.isNaN(date.getTime()) ? date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '';
};

/** The worklist's store, kept by the Studio in `storeRef` and made on first use. */
export function readinessStore(storeRef, onBadge) {
  if (!storeRef.current) {
    storeRef.current = createStore();
    watchBadge(storeRef.current, onBadge);
  }
  return storeRef.current;
}

function Problem({ problem, record, labels, onOpen }) {
  const jump = record.access === 'studio' && problem.focus;
  return <li className={`readiness-problem sev-${problem.severity}`}>
    <span className={`sev-dot sev-${problem.severity}`} role="img" aria-label={SEVERITY_LABEL[problem.severity]} title={SEVERITY_LABEL[problem.severity]} />
    {problem.fieldLabel && (jump
      ? <><button type="button" className="link" title={`Open ${record.name} at ${problem.fieldLabel}`}
        onClick={() => onOpen([{ doctype: record.doctype, name: record.name }], problem.focus)}>{problem.fieldLabel}</button>{' '}</>
      : <><code>{problem.fieldLabel}</code>{' '}</>)}
    <span>{problem.problem}</span>
    {problem.fixes.length > 0 && <span className="muted"> → {problem.fixes.join(' · ')}</span>}
    <span className="muted small"> ({problem.sources.map(key => labels[key] || key).join(', ')})</span>
  </li>;
}

/**
 * `storeRef` keeps what was read while the dialog is closed; `onBadge(n)` gets the number of records
 * with an error; `openKeys` holds recordId()s already open in the grid; `onOpen([{doctype, name}], field)`
 * opens records (and, for one record, focuses `field`).
 */
export function ReadinessDialog({ api, storeRef, onBadge, openKeys = new Set(), onOpen, onClose }) {
  const store = readinessStore(storeRef, onBadge);
  const state = useSyncExternalStore(store.subscribe, store.get);
  useEffect(() => { start(api, store); }, [api, store]);
  const [limit, setLimit] = useState(PAGE);
  const { sources, sourcesError, filters, picked, expanded, results } = state;
  const enabled = state.enabled || [];
  const records = useMemo(() => groupRecords({ sources, enabled: state.enabled, results }), [sources, state.enabled, results]);
  const shown = useMemo(() => filterRecords(records, filters), [records, filters]);
  const totals = useMemo(() => summarize(shown), [shown]);
  const perSource = useMemo(() => sourceCounts(records), [records]);
  const types = useMemo(() => doctypeOptions(records), [records]);
  const pickedSet = useMemo(() => new Set(picked), [picked]);
  const expandedSet = useMemo(() => new Set(expanded), [expanded]);
  const labels = Object.fromEntries((sources || []).map(row => [row.key, row.label]));
  const order = (sources || []).map(row => row.key);
  const loading = (sources || []).filter(row => results[row.key]?.loading).map(row => row.label);
  const failed = (sources || []).filter(row => enabled.includes(row.key) && results[row.key]?.error);
  const ready = toOpen(records, picked, openKeys);
  const shownPickable = shown.filter(record => pickable(record, openKeys));
  const allShown = shownPickable.length > 0 && shownPickable.every(record => pickedSet.has(record.id));
  const setFilters = patch => { setLimit(PAGE); store.set(current => ({ ...current, filters: { ...current.filters, ...patch } })); };
  const setPicked = change => store.set(current => ({ ...current, picked: change(current.picked) }));
  const open = (list, field = null) => {
    const opening = list.slice(0, OPEN_CAP);
    const ids = new Set(opening.map(row => recordId(row.doctype, row.name)));
    setPicked(current => current.filter(id => !ids.has(id)));
    onOpen(opening, field);
  };
  const typeOptions = filters.doctype && !types.some(row => row.doctype === filters.doctype) ? [...types, { doctype: filters.doctype, count: 0 }] : types;

  const tools = <>
    <div className="readiness-sources" role="group" aria-label="Reports">
      {(sources || []).map(source => {
        const on = enabled.includes(source.key);
        const result = results[source.key];
        const read = result?.generatedAt ? `. Read at ${time(result.generatedAt)}` : '';
        return <button key={source.key} type="button" aria-pressed={on}
          className={`readiness-chip${on ? ' is-on' : ''}${on && result?.error ? ' has-error' : ''}`}
          title={`${source.report}: ${source.description}${source.default ? '' : '. Reads every template, so it takes longer'}${read}`}
          onClick={() => toggleSource(api, store, source.key)}>
          {source.label}
          {on && result?.loading ? <span className="readiness-count"> …</span>
            : on && result?.error && !result.rows?.length ? <span className="readiness-count" aria-label="could not be read"> !</span>
              : on && result?.rows ? <span className="readiness-count"> {perSource[source.key] || 0}</span> : null}
        </button>;
      })}
    </div>
    <input type="search" aria-label="Search records, fields and problems" placeholder="Search records, fields and problems"
      value={filters.query} onChange={event => setFilters({ query: event.target.value })} />
    <select aria-label="Severity" value={filters.severity} onChange={event => setFilters({ severity: event.target.value })}>
      <option value="all">Errors, warnings and notes</option>
      <option value="warning">Errors and warnings</option>
      <option value="error">Errors only</option>
    </select>
    <select aria-label="Record type" value={filters.doctype} onChange={event => setFilters({ doctype: event.target.value })}>
      <option value="">Every record type</option>
      {typeOptions.map(row => <option key={row.doctype} value={row.doctype}>{short(row.doctype)} ({row.count})</option>)}
    </select>
    <button type="button" aria-pressed={filters.doctype === LINEAR} className={filters.doctype === LINEAR ? 'is-active' : ''}
      onClick={() => setFilters({ doctype: filters.doctype === LINEAR ? '' : LINEAR })}>Linear fixtures</button>
    <label className="readiness-check"><input type="checkbox" checked={filters.multi} onChange={event => setFilters({ multi: event.target.checked })} /> In 2+ reports</label>
    <button type="button" disabled={loading.length > 0 || !enabled.length} title="Read the reports again"
      onClick={() => refreshLoaded(api, store)}>Re-check</button>
  </>;

  const footer = <>
    <span className="muted small">{ready.length ? `${plural(ready.length, 'record')} ticked` : 'Tick records to open them together, or click one to open it'}</span>
    <button type="button" disabled={!ready.length} onClick={() => setPicked(() => [])}>Clear</button>
    <span className="grid-tools-gap" />
    <button type="button" className="primary" disabled={!ready.length} onClick={() => open(ready)}>
      {ready.length > OPEN_CAP ? `Open the first ${OPEN_CAP} of ${ready.length}` : `Open ${ready.length ? `${plural(ready.length, 'record')} ` : ''}in the Studio`}</button>
  </>;

  return <Dialog title="Readiness" label="Readiness worklist" onClose={onClose} tools={tools} footer={footer}>
    {sourcesError && <p className="msg-error readiness-message">{sourcesError}</p>}
    {failed.map(source => <p key={source.key} className="msg-error readiness-message">{source.label}: {results[source.key].error}{' '}
      <a href={source.url} target="_blank" rel="noreferrer">Open {source.report} ↗</a></p>)}
    {!sources && !sourcesError && <p className="muted">Loading the reports…</p>}
    {sources && !enabled.length && <p className="muted">Turn on a report above to see what it says needs work.</p>}
    {loading.length > 0 && <p className="muted" role="status">Reading {loading.join(', ')}…</p>}
    {enabled.length > 0 && <p className="readiness-summary" role="status">
      {plural(totals.records, 'record')}{shown.length < records.length ? ` of ${records.length}` : ''}
      {' · '}<span className="mark-error">{plural(totals.error, 'error')}</span>
      {' · '}<span className="sev-text-warning">{plural(totals.warning, 'warning')}</span>
      {' · '}<span className="muted">{plural(totals.info, 'note')}</span>
    </p>}
    {enabled.length > 0 && !loading.length && !records.length && !failed.length && <p className="msg-ok">Nothing to fix in the reports turned on.</p>}
    {shown.length > 0 && <table className="pick-table readiness-table">
      <thead><tr>
        <th><input type="checkbox" aria-label={`Tick every record shown (${shownPickable.length})`} title={`Tick every record shown (${shownPickable.length})`}
          checked={allShown} disabled={!shownPickable.length} onChange={() => setPicked(current => toggleShown(shown, current, openKeys))} /></th>
        <th>Record</th><th>Reports</th><th>What to fix</th>
      </tr></thead>
      <tbody>{shown.slice(0, limit).map(record => {
        const isOpen = openKeys.has(record.id);
        const canPick = pickable(record, openKeys);
        const more = expandedSet.has(record.id);
        const name = record.label || record.name;
        return <tr key={record.id} className={pickedSet.has(record.id) && canPick ? 'is-checked' : ''}>
          <td>{canPick
            ? <input type="checkbox" aria-label={`Tick ${name}`} checked={pickedSet.has(record.id)} onChange={() => setPicked(current => toggleId(current, record.id))} />
            : isOpen ? <span className="chip" title="Already open in the grid">open</span> : null}</td>
          <td className="readiness-record">
            {record.access === 'studio'
              ? <button type="button" className="link" title="Open it in the Studio" onClick={() => open([{ doctype: record.doctype, name: record.name }])}>{name}</button>
              : <span>{name}</span>}
            <div className="muted small">{record.label ? `${record.name} · ` : ''}{short(record.doctype)}{record.family ? ` · ${record.family}` : ''}</div>
            {record.access === 'desk' && <a className="small" href={deskUrl(record.doctype, record.name)} target="_blank" rel="noreferrer">Open in Desk ↗</a>}
            {record.access === 'missing' && <div className="small sev-text-warning">Not found: renamed, deleted or not visible to you</div>}
          </td>
          <td className="readiness-tags">{order.filter(key => record.sources[key]).map(key => <span key={key} className={`readiness-tag sev-${record.sources[key].worst}`}
            title={`${labels[key]}: ${plural(record.sources[key].count, 'problem')}, worst ${SEVERITY_LABEL[record.sources[key].worst].toLowerCase()}`}>
            {labels[key]} {record.sources[key].count}</span>)}</td>
          <td>
            <ul className="readiness-problems">{(more ? record.problems : record.problems.slice(0, 2)).map(problem =>
              <Problem key={problem.key} problem={problem} record={record} labels={labels} onOpen={open} />)}</ul>
            {record.problems.length > 2 && <button type="button" className="link small" aria-expanded={more}
              onClick={() => store.set(current => ({ ...current, expanded: toggleId(current.expanded, record.id) }))}>
              {more ? 'Show fewer' : `Show all ${record.problems.length}`}</button>}
          </td>
        </tr>;
      })}</tbody>
    </table>}
    {shown.length > limit && <p><button type="button" onClick={() => setLimit(limit + PAGE)}>
      Show {Math.min(PAGE, shown.length - limit)} more of {shown.length - limit}</button></p>}
    {records.length > 0 && !shown.length && <p className="muted">No record matches these filters.</p>}
  </Dialog>;
}
