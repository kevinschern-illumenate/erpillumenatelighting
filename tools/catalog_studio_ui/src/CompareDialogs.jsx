// Open related (speed PDR D3) and Compare / Make like (CM1, CM2). Loaded on first use.
import { useEffect, useMemo, useState } from 'react';
import { Dialog } from './Dialog.jsx';
import { shown } from './FieldInput.jsx';
import { label as entryLabel } from './changeset-model.js';
import { compareRecords, makeLike, outboundLinks } from './compare-model.js';

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

/**
 * Records that link to the chosen rows (from ERPNext) and records they link to (from their values),
 * by DocType, each with an Open button. Only DocTypes the Studio edits can be opened.
 */
export function RelatedDialog({ api, doctype, keys, entries, schema, doctypes, onOpen, onClose }) {
  const chosen = useMemo(() => keys.map(key => entries.find(entry => entry.key === key)).filter(Boolean), [keys, entries]);
  const names = chosen.filter(entry => entry.kind === 'existing').map(entry => entry.name);
  const [inbound, setInbound] = useState({ phase: names.length ? 'loading' : 'done', rows: [] });
  useEffect(() => {
    if (!names.length) return undefined;
    let live = true;
    api.related(doctype, names).then(rows => live && setInbound({ phase: 'done', rows }), error => live && setInbound({ phase: 'error', message: error.message, rows: [] }));
    return () => { live = false; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const outbound = useMemo(() => outboundLinks(doctype, chosen, schema), [doctype, chosen, schema]);
  const editable = target => doctypes.includes(target);
  const line = (row, key) => <li key={key}>
    <span><strong>{row.count ?? row.names.length}{row.more ? '+' : ''}</strong> {row.doctype} <span className="muted">via {row.label}</span></span>
    {editable(row.doctype)
      ? <button type="button" onClick={() => onOpen(row.doctype, row.names)}>Open {plural(row.names.length, 'record')}</button>
      : <span className="muted small">not edited in the Studio</span>}
  </li>;
  return <Dialog title={`Related to ${plural(chosen.length, `${doctype} row`)}`} wide={false} onClose={onClose}
    footer={<button type="button" onClick={onClose}>Close</button>}>
    <h3>Records that link to these</h3>
    {!names.length ? <p className="muted">New records have nothing linking to them yet.</p>
      : inbound.phase === 'loading' ? <p className="muted">Looking…</p>
        : inbound.phase === 'error' ? <p className="msg-error">{inbound.message}</p>
          : inbound.rows.length ? <ul className="related-list" aria-label="Records that link to these">{inbound.rows.map(row => line(row, `in-${row.doctype}-${row.field}`))}</ul>
            : <p className="muted">No catalog record links to {names.length === 1 ? names[0] : 'these'}.</p>}
    <h3>Records these link to</h3>
    {outbound.length ? <ul className="related-list" aria-label="Records these link to">{outbound.map(row => line(row, `out-${row.doctype}`))}</ul>
      : <p className="muted">No links set.</p>}
  </Dialog>;
}

function cellText(row, value) {
  if (row.kind === 'table') return plural(value.length, 'row');
  if (row.fieldtype === 'Check') return value ? '✓' : '';
  return shown(value);
}

/**
 * 2 to 6 records side by side (CM1). "Show only differences" is on by default. Choosing a source
 * and ticking fields copies them to the other records as ordinary edits (CM2, Make like).
 */
export function CompareDialog({ doctype, keys, entries, schema, readOnly = false, onApply, onClose }) {
  const chosen = useMemo(() => keys.map(key => entries.find(entry => entry.key === key)).filter(Boolean), [keys, entries]);
  const rows = useMemo(() => compareRecords(doctype, chosen, schema), [doctype, chosen, schema]);
  const [onlyDiff, setOnlyDiff] = useState(true);
  const [source, setSource] = useState(chosen[0]?.key || '');
  const [ticked, setTicked] = useState(() => new Set());
  const visible = rows.filter(row => !onlyDiff || row.differs);
  const sourceAt = chosen.findIndex(entry => entry.key === source);
  const plan = useMemo(() => makeLike(doctype, chosen, source, [...ticked], schema), [doctype, chosen, source, ticked, schema]);
  const differing = rows.filter(row => row.differs).length;
  const toggle = key => setTicked(previous => {
    const next = new Set(previous);
    if (next.has(key)) next.delete(key); else next.add(key);
    return next;
  });
  const sourceLabel = chosen[sourceAt] ? entryLabel(chosen[sourceAt], schema) : '';
  const apply = () => onApply(plan.edits, `Make like ${sourceLabel}: ${plural(ticked.size, 'field')} on ${plural(plan.changed, 'record')}`);

  return <Dialog title={`Compare ${plural(chosen.length, `${doctype} record`)}`} onClose={onClose}
    tools={<>
      <label className="grid-toggle"><input type="checkbox" checked={onlyDiff} onChange={event => setOnlyDiff(event.target.checked)} /> Show only differences</label>
      <span className="muted small">{differing ? `${plural(differing, 'field')} differ` : 'These records are the same'}</span>
    </>}
    footer={readOnly ? <button type="button" onClick={onClose}>Close</button> : <>
      <span className="muted small">{ticked.size ? `Copies ${plural(ticked.size, 'field')} from ${sourceLabel}; ${plural(plan.edits.length, 'value')} change` : 'Tick fields to copy them from the source record'}</span>
      <button type="button" onClick={onClose}>Cancel</button>
      <button type="button" className="primary" disabled={!plan.edits.length} onClick={apply}>
        Copy {plural(ticked.size, 'field')} to {plural(plan.changed, 'record')}</button>
    </>}>
    <div className="compare-wrap">
      <table className="compare" aria-label="Comparison">
        <thead><tr>
          <th>Field</th>
          {chosen.map(entry => <th key={entry.key}>
            {!readOnly ? <label className="compare-tick"><input type="radio" name="compare-source" checked={entry.key === source}
              aria-label={`Use ${entryLabel(entry, schema)} as the source`} onChange={() => setSource(entry.key)} /> {entryLabel(entry, schema) || '(new)'}</label>
              : entryLabel(entry, schema) || '(new)'}
            {!readOnly && entry.key === source && <span className="muted small"> · source</span>}
          </th>)}
        </tr></thead>
        <tbody>
          {visible.map(row => <tr key={row.key} className={row.differs ? 'is-different' : ''}>
            <th scope="row">{!readOnly && row.copyable && row.differs
              ? <label className="compare-tick"><input type="checkbox" checked={ticked.has(row.key)} onChange={() => toggle(row.key)}
                aria-label={`Copy ${row.label}`} /> {row.label}</label> : row.label}</th>
            {row.values.map((value, i) => <td key={chosen[i].key} className={i === sourceAt ? 'is-source' : ''}
              title={row.kind === 'table' ? value.map(item => Object.values(item).filter(v => typeof v !== 'object').join(' · ')).join('\n') : undefined}>
              {cellText(row, value)}</td>)}
          </tr>)}
        </tbody>
      </table>
      {!visible.length && <p className="muted">No fields differ. Untick "Show only differences" to see every field.</p>}
    </div>
  </Dialog>;
}
