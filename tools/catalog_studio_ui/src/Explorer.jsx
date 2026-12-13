import { useEffect, useRef, useState } from 'react';

const GROUPS = ['Specs', 'Templates', 'Attributes', 'Maps', 'Items', 'Webflow', 'Other', 'Legacy'];
// Legacy DocTypes (submittal mappings, speed PDR L3) start folded and ask before a new record.
const LEGACY = 'Legacy';
const short = doctype => doctype.replace(/^ilL-/, '');

/** Every authorable DocType, grouped, with live counts. Clicking one opens its record list. */
/**
 * `onHide` adds a « button that collapses the Explorer to a rail (wide layout) or closes the drawer
 * (medium and narrow layouts, tablet PDR 4.1).
 */
export function Explorer({ doctypes, summary, active, error, onPick, onNew, onTab, onHide = null, hideLabel = 'Hide DocTypes', pinned = [], recent = [], onPin = null }) {
  const [filter, setFilter] = useState('');
  const [closed, setClosed] = useState(() => new Set([LEGACY]));
  const needle = filter.trim().toLowerCase();
  const rows = (doctypes || []).filter(row => !needle || row.doctype.toLowerCase().includes(needle));
  const groups = GROUPS.map(group => ({ group, rows: rows.filter(row => (GROUPS.includes(row.group) ? row.group : 'Other') === group) }))
    .filter(group => group.rows.length);
  const toggle = group => setClosed(previous => {
    const next = new Set(previous);
    if (next.has(group)) next.delete(group); else next.add(group);
    return next;
  });
  return <nav className="explorer" aria-label="Explorer">
    {onHide && <div className="explorer-head"><span className="muted small">DocTypes</span>
      <button type="button" className="icon" aria-label={hideLabel} title={hideLabel} onClick={onHide}>«</button></div>}
    {summary.length > 0 && <section>
      <h3>In this changeset</h3>
      <ul>{summary.map(row => <li key={row.doctype}>
        <button type="button" className={`explorer-item${row.doctype === active ? ' is-active' : ''}`} onClick={() => onTab(row.doctype)}>
          <span>{short(row.doctype)}</span><span className="count">{row.changes ? <b>{row.changes}</b> : null}{row.changes ? '/' : ''}{row.records}</span>
        </button></li>)}</ul>
    </section>}
    {!needle && (pinned.length > 0 || recent.length > 0) && <section className="explorer-quick">
      <h3>Pinned and recent</h3>
      <ul>{[...pinned, ...recent.filter(doctype => !pinned.includes(doctype))].map(doctype => <li key={doctype} className="explorer-row">
        <button type="button" className="explorer-item" title={`Open ${doctype} records`} aria-label={`${pinned.includes(doctype) ? 'Pinned' : 'Recent'}: ${doctype}`}
          onClick={() => onPick(doctype)}><span>{short(doctype)}</span></button>
        {onPin && <PinButton doctype={doctype} on={pinned.includes(doctype)} onPin={onPin} />}
      </li>)}</ul>
    </section>}
    <input type="search" className="explorer-filter" placeholder="Find a DocType" aria-label="Find a DocType" value={filter} onChange={event => setFilter(event.target.value)} />
    {error && <p className="msg-error small">{error}</p>}
    {!doctypes && !error && <p className="muted small">Loading DocTypes…</p>}
    {groups.map(({ group, rows: items }) => <section key={group}>
      <h3><button type="button" className="group-toggle" aria-expanded={!closed.has(group) || Boolean(needle)} onClick={() => toggle(group)}>
        {closed.has(group) && !needle ? '▸' : '▾'} {group} <span className="muted">{items.length}</span></button></h3>
      {(!closed.has(group) || needle) && <ul>{items.map(row => <li key={row.doctype} className="explorer-row">
        <button type="button" className="explorer-item" title={`Open ${row.doctype} records`} aria-label={`Open ${row.doctype} records`} onClick={() => onPick(row.doctype)}>
          <span>{short(row.doctype)}</span><span className="count">{row.count ?? ''}</span>
        </button>
        {onPin && <PinButton doctype={row.doctype} on={pinned.includes(row.doctype)} onPin={onPin} hover />}
        {row.can_create && <button type="button" className="icon" title={`New ${row.doctype}`} aria-label={`New ${row.doctype}`} onClick={() => {
          if (row.group === LEGACY && !window.confirm(`${row.doctype} is no longer used: spec submittals come from Generate Spec and the configured spec sheets. Add one anyway?`)) return;
          onNew(row.doctype);
        }}>+</button>}
      </li>)}</ul>}
    </section>)}
  </nav>;
}

function PinButton({ doctype, on, onPin, hover = false }) {
  const what = `${on ? 'Unpin' : 'Pin'} ${doctype}`;
  return <button type="button" className={`icon pin${on ? ' is-on' : ''}${hover && !on ? ' on-hover' : ''}`} aria-pressed={on} aria-label={what} title={what}
    onClick={() => onPin(doctype)}>{on ? '★' : '☆'}</button>;
}

/** Search names across every authorable DocType; Enter or a click opens the record. */
export function Omnibox({ api, onOpen, autoFocus = false, onDone = null }) {
  const [txt, setTxt] = useState('');
  const [results, setResults] = useState([]);
  const [open, setOpen] = useState(false);
  const [cursor, setCursor] = useState(0);
  const timer = useRef(null);
  const abort = useRef(null);
  useEffect(() => () => { clearTimeout(timer.current); abort.current?.abort(); }, []);
  const search = text => {
    clearTimeout(timer.current);
    abort.current?.abort();
    if (text.trim().length < 2) { setResults([]); return; }
    timer.current = setTimeout(() => {
      const controller = new AbortController();
      abort.current = controller;
      api.omnisearch(text.trim(), { signal: controller.signal }).then(rows => {
        if (!controller.signal.aborted) { setResults(rows); setCursor(0); setOpen(true); }
      }).catch(() => {});
    }, 250);
  };
  const choose = row => { onOpen(row.doctype, [row.name]); setOpen(false); setTxt(''); setResults([]); onDone?.(); };
  return <div className="omnibox" onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false); }}>
    <input type="search" placeholder="⌕ Search any record…" aria-label="Search any record" value={txt} role="combobox" aria-expanded={open} autoFocus={autoFocus}
      onChange={event => { setTxt(event.target.value); search(event.target.value); }}
      onFocus={() => results.length && setOpen(true)}
      onKeyDown={event => {
        if (event.key === 'ArrowDown') { event.preventDefault(); setCursor(Math.min(results.length - 1, cursor + 1)); }
        else if (event.key === 'ArrowUp') { event.preventDefault(); setCursor(Math.max(0, cursor - 1)); }
        else if (event.key === 'Enter' && results[cursor]) { event.preventDefault(); choose(results[cursor]); }
        else if (event.key === 'Escape') { setOpen(false); onDone?.(); }
      }} />
    {open && txt.trim().length >= 2 && <ul className="omnibox-results" role="listbox">
      {results.length ? results.map((row, i) => <li key={`${row.doctype}:${row.name}`} role="option" aria-selected={i === cursor}>
        <button type="button" className={i === cursor ? 'is-active' : ''} onMouseDown={event => event.preventDefault()} onClick={() => choose(row)}>
          <span>{row.name}</span><span className="muted">{short(row.doctype)}</span>
        </button></li>) : <li className="muted">No records match.</li>}
    </ul>}
  </div>;
}

/** The records of one DocType: search, page, tick and open them (or open everything matching). */
export function OpenDialog({ api, doctype, canCreate, onOpen, onNew, onClose }) {
  const [txt, setTxt] = useState('');
  const [page, setPage] = useState(0);
  const [result, setResult] = useState({ rows: [], fields: [], more: false, loading: true });
  const [picked, setPicked] = useState(() => new Set());
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    setResult(previous => ({ ...previous, loading: true }));
    const timer = setTimeout(() => {
      api.search(doctype, { txt, page, pageLength: 50, signal: controller.signal })
        .then(data => { setResult({ ...data, loading: false }); setError(''); })
        .catch(failure => { if (!controller.signal.aborted) { setError(failure.message); setResult({ rows: [], fields: [], more: false, loading: false }); } });
    }, 200);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [api, doctype, txt, page]);
  const toggle = name => setPicked(previous => {
    const next = new Set(previous);
    if (next.has(name)) next.delete(name); else next.add(name);
    return next;
  });
  async function openMatching() {
    setBusy(true);
    try {
      const names = [];
      for (let at = 0; at < 2; at += 1) {
        const data = await api.search(doctype, { txt, page: at, pageLength: 100 });
        names.push(...data.rows.map(row => row.name));
        if (!data.more) break;
      }
      onOpen(doctype, names.slice(0, 200));
    } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }
  const fields = (result.fields || []).filter(field => field !== 'name').slice(0, 5);
  return <div className="dialog-backdrop" role="presentation" onMouseDown={event => { if (event.target === event.currentTarget) onClose(); }}>
    <div className="dialog dialog-wide" role="dialog" aria-modal="true" aria-label={`Open ${doctype} records`} onKeyDown={event => event.key === 'Escape' && onClose()}>
      <header><h2>{doctype}</h2><button type="button" className="icon" aria-label="Close" onClick={onClose}>×</button></header>
      <div className="dialog-tools">
        <input type="search" autoFocus placeholder="Search names and title fields" aria-label="Search records" value={txt}
          onChange={event => { setTxt(event.target.value); setPage(0); }} />
        {canCreate && <button type="button" onClick={() => onNew(doctype)}>+ New {doctype}</button>}
      </div>
      {error && <p className="msg-error">{error}</p>}
      <div className="dialog-body">
        <table className="pick-table">
          <thead><tr><th /><th>Name</th>{fields.map(field => <th key={field}>{field}</th>)}<th>Modified</th></tr></thead>
          <tbody>{result.rows.map(row => <tr key={row.name} className={picked.has(row.name) ? 'is-checked' : ''} onClick={() => toggle(row.name)}>
            <td><input type="checkbox" aria-label={`Select ${row.name}`} checked={picked.has(row.name)} onChange={() => toggle(row.name)} onClick={event => event.stopPropagation()} /></td>
            <td><button type="button" className="link" onClick={event => { event.stopPropagation(); onOpen(doctype, [row.name]); }}>{row.name}</button></td>
            {fields.map(field => <td key={field}>{row[field] === undefined || row[field] === null ? '' : String(row[field])}</td>)}
            <td className="muted">{String(row.modified || '').slice(0, 16)}</td>
          </tr>)}</tbody>
        </table>
        {result.loading && <p className="muted">Loading…</p>}
        {!result.loading && !result.rows.length && !error && <p className="muted">No records match.</p>}
      </div>
      <footer>
        <button type="button" disabled={page === 0} onClick={() => setPage(page - 1)}>‹ Previous</button>
        <span className="muted">Page {page + 1}</span>
        <button type="button" disabled={!result.more} onClick={() => setPage(page + 1)}>Next ›</button>
        <span className="grid-tools-gap" />
        <button type="button" disabled={busy || !result.rows.length} onClick={openMatching}>{busy ? 'Opening…' : 'Open all matching (up to 200)'}</button>
        <button type="button" className="primary" disabled={!picked.size} onClick={() => onOpen(doctype, [...picked])}>Open {picked.size || ''} selected</button>
      </footer>
    </div>
  </div>;
}

/** The user's changesets and recent receipts. */
export function ChangesetsDialog({ api, current, onOpenChangeset, onNewChangeset, onRevert, onClose }) {
  const [rows, setRows] = useState(null);
  const [receipts, setReceipts] = useState([]);
  const [error, setError] = useState('');
  const [armed, setArmed] = useState(null);
  const refresh = () => {
    api.changesets().then(setRows, failure => setError(failure.message));
    api.history().then(setReceipts, () => setReceipts([]));
  };
  useEffect(refresh, [api]);
  const discard = name => {
    if (armed !== name) { setArmed(name); return; }
    setArmed(null);
    api.discardChangeset(name).then(() => { if (name === current) onNewChangeset(); refresh(); }, failure => setError(failure.message));
  };
  return <div className="dialog-backdrop" role="presentation" onMouseDown={event => { if (event.target === event.currentTarget) onClose(); }}>
    <div className="dialog dialog-wide" role="dialog" aria-modal="true" aria-label="Changesets" onKeyDown={event => event.key === 'Escape' && onClose()}>
      <header><h2>Changesets</h2><button type="button" className="icon" aria-label="Close" onClick={onClose}>×</button></header>
      {error && <p className="msg-error">{error}</p>}
      <div className="dialog-body">
        <button type="button" className="primary" onClick={onNewChangeset}>+ New changeset</button>
        {!rows && !error && <p className="muted">Loading…</p>}
        {rows && !rows.length && <p className="muted">No changesets yet. Edit any record and the Studio saves one for you.</p>}
        {rows && rows.length > 0 && <table className="pick-table">
          <thead><tr><th>Changeset</th><th>Status</th><th>Changes</th><th>Owner</th><th>Last saved</th><th /></tr></thead>
          <tbody>{rows.map(row => <tr key={row.name} className={row.name === current ? 'is-checked' : ''}>
            <td><button type="button" className="link" onClick={() => onOpenChangeset(row.name)}>{row.title || row.name}</button> <span className="muted small">{row.name}</span></td>
            <td><span className={`chip chip-${String(row.status).toLowerCase()}`}>{row.status}</span></td>
            <td>{[row.create_count && `+${row.create_count}`, row.update_count && `●${row.update_count}`, row.deactivate_count && `−${row.deactivate_count}`,
              row.rename_count && `↦${row.rename_count}`, row.bulk_count && `⋯${row.bulk_count}`].filter(Boolean).join(' ') || '—'}
              {row.reverts ? <span className="muted small"> reverts {row.reverts}</span> : null}</td>
            <td className="muted small">{row.owner}{row.assigned_to ? <><br />→ {row.assigned_to}</> : null}</td>
            <td className="muted small">{String(row.modified || '').slice(0, 16)}</td>
            <td>{['Draft', 'Failed'].includes(row.status) && <button type="button" className={armed === row.name ? 'danger' : ''} onClick={() => discard(row.name)}>
              {armed === row.name ? 'Click again to discard' : 'Discard'}</button>}
              {row.status === 'Applied' && onRevert && <button type="button" onClick={() => onRevert(row)}>Revert…</button>}</td>
          </tr>)}</tbody>
        </table>}
        {receipts.length > 0 && <>
          <h3>Recent runs</h3>
          <table className="pick-table">
            <thead><tr><th>Receipt</th><th>Mode</th><th>Status</th><th>Changeset</th><th>Created / updated / deactivated</th><th>When</th></tr></thead>
            <tbody>{receipts.map(row => <tr key={row.name}>
              <td><a href={`/app/ill-catalog-import/${encodeURIComponent(row.name)}`} target="_blank" rel="noreferrer">{row.name}</a></td>
              <td>{row.mode}</td><td>{row.status}</td>
              <td><button type="button" className="link" onClick={() => onOpenChangeset(row.changeset)}>{row.changeset}</button></td>
              <td>{row.created_count || 0} / {row.updated_count || 0} / {row.deactivated_count || 0}</td>
              <td className="muted small">{String(row.creation || '').slice(0, 16)}</td>
            </tr>)}</tbody>
          </table>
        </>}
      </div>
    </div>
  </div>;
}
