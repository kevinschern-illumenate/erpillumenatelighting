import { useEffect, useState } from 'react';
import { cascadeGroups, missingLink } from './findings-model.js';
import { deskUrl } from './schema-model.js';
import { Progress } from './Power.jsx';
import { bulkResults, describeFilters } from './bulk-model.js';

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const STATUS = { new: 'Create', modified: 'Update', deactivating: 'Deactivate', renamed: 'Rename' };
const RESULT = { created: 'Created', updated: 'Updated', deactivated: 'Deactivated', renamed: 'Renamed', checked: 'OK', unchanged: 'Already up to date', error: 'Failed', skipped: 'Skipped', conflict: 'Conflict' };

function AddMissing({ missing, onAdd }) {
  if (!missing) return null;
  return <> <button type="button" onClick={() => onAdd(missing)}>+ Add {missing.doctype} {missing.name}</button></>;
}

const PRODUCT = 'ilL-Webflow-Product';
const isTemplate = doctype => doctype.endsWith('-Template');
const MEDIA = { ok: 'Ready', attached: 'Attached', skipped: 'Skipped', error: 'Problem' };

function MediaResults({ rows }) {
  if (!rows?.length) return null;
  return <><h3>Product images</h3>
    <table className="pick-table"><thead><tr><th>Row</th><th>Product</th><th>Role</th><th>Result</th><th>Message</th></tr></thead>
      <tbody>{rows.map(row => <tr key={row.row} className={`result-${row.status === 'error' ? 'error' : 'ok'}`}>
        <td>{row.row}</td><td>{row.product_slug}</td><td>{row.role}</td><td>{MEDIA[row.status] || row.status}</td><td>{row.message}</td>
      </tr>)}</tbody></table></>;
}

/** Products on the website that this changeset touches (PDR R23). */
function Impact({ impact }) {
  if (!impact) return <p className="muted small">Checking which website products this touches…</p>;
  if (impact.error) return <p className="muted small">Could not check the website products: {impact.error}</p>;
  if (!impact.products.length) return null;
  const published = impact.products.filter(row => row.published);
  return <div className={`impact${published.length ? ' impact-live' : ''}`}>
    <strong>{published.length ? `${plural(published.length, 'published product')} on the website change${published.length === 1 ? 's' : ''}` : `${plural(impact.products.length, 'product')} affected (not published)`}</strong>
    <ul>{impact.products.map(row => <li key={row.name}>
      <a href={deskUrl(PRODUCT, row.name)} target="_blank" rel="noreferrer">{row.product_name || row.name}</a>{' '}
      {row.published ? <span className="chip chip-modified">Published</span> : <span className="chip">Not published</span>}
      {!row.active && <span className="chip chip-deactivating">Inactive</span>}
      {row.sync_status && <span className="muted small"> sync: {row.sync_status}</span>}
      <span className="muted small"> because of {row.because.join(', ')}</span>
    </li>)}</ul>
    {published.length > 0 && <p className="muted small">Applying changes what the configurator, spec sheets and the next Webflow sync show for these products.</p>}
  </div>;
}

/** After Apply: the usual next steps for what was created or changed (PDR 7.9), and the after-steps
 * of the recipes the changeset was made with (C5). */
const FIXTURE = 'ilL-Fixture-Template';
const FOLLOW_UP_CAP = 50;

/**
 * J2: run a template's own rebuild from here, on the templates this changeset touched: Apply
 * Calculations (specifications, compatible power supplies, the Webflow Product) and, for fixture
 * templates, filling the Part Number Builder.
 */
function FollowUps({ templates, onFollowUp }) {
  const [state, setState] = useState({});
  const fixtures = templates.filter(row => row.doctype === FIXTURE);
  async function run(action, rows) {
    setState(previous => ({ ...previous, [action]: { busy: true } }));
    const groups = {};
    for (const row of rows.slice(0, FOLLOW_UP_CAP)) (groups[row.doctype] ||= []).push(row.name);
    const done = [];
    const failed = [];
    try {
      for (const [doctype, names] of Object.entries(groups)) {
        const result = await onFollowUp(action, doctype, names);
        done.push(...result.done);
        failed.push(...result.failed);
      }
      setState(previous => ({ ...previous, [action]: { done, failed } }));
    } catch (error) { setState(previous => ({ ...previous, [action]: { error: error.message } })); }
  }
  const line = (action, label, rows) => {
    const at = state[action] || {};
    return <li className="follow-up">
      <button type="button" disabled={at.busy || Boolean(at.done)} onClick={() => run(action, rows)}>
        {at.busy ? 'Working…' : `${label} (${plural(Math.min(rows.length, FOLLOW_UP_CAP), 'template')})`}</button>
      {rows.length > FOLLOW_UP_CAP && <span className="muted small"> The first {FOLLOW_UP_CAP}; run the rest from Desk.</span>}
      {at.done && <span className="small" role="status"> Done on {plural(at.done.length, 'template')}.{at.failed.length ? ` Not done: ${at.failed.map(item => `${item.name} (${item.error})`).join(', ')}.` : ''}</span>}
      {at.error && <span className="msg-error small"> {at.error}</span>}
    </li>;
  };
  return <>
    {line('calculations', 'Refresh compatible power supplies and specs', templates)}
    {fixtures.length > 0 && line('part_numbers', 'Rebuild part number builder', fixtures)}
  </>;
}

export function NextSteps({ results = [], impact, after = [], onFollowUp = null }) {
  const done = results.filter(row => ['created', 'updated', 'deactivated'].includes(row.status) && row.name);
  const templates = done.filter(row => isTemplate(row.doctype));
  const products = new Map(done.filter(row => row.doctype === PRODUCT).map(row => [row.name, row.name]));
  for (const row of impact?.products || []) if (!products.has(row.name)) products.set(row.name, row.product_name || row.name);
  if (!templates.length && !products.size && !after.length) return null;
  return <section className="next-steps">
    <h3>Next steps</h3>
    <ul>
      {after.map(item => <li key={item.name} className="next-recipe">
        <b>{item.label}</b> <span className="muted small">recipe</span>:
        <ul>{item.steps.map(step => <li key={step}><label><input type="checkbox" /> {step}</label></li>)}</ul>
      </li>)}
      {onFollowUp && templates.length > 0 && <FollowUps templates={templates} onFollowUp={onFollowUp} />}
      {templates.map(row => <li key={`${row.doctype}:${row.name}`}>
        <b>{row.name}</b> <span className="muted small">{row.doctype}</span>:{' '}
        <a href={deskUrl(row.doctype, row.name)} target="_blank" rel="noreferrer">open the template</a> to <i>Generate Spec</i> and check <i>Readiness and Publication</i>.
      </li>)}
      {[...products].map(([name, label]) => <li key={name}>
        <b>{label}</b>: <a href={`/portal/products/${encodeURIComponent(name)}`} target="_blank" rel="noreferrer">preview on the portal</a>
        {' · '}<a href={deskUrl(PRODUCT, name)} target="_blank" rel="noreferrer">open the product</a> to check readiness and sync to Webflow.
      </li>)}
    </ul>
  </section>;
}

/** Records skipped because one they depend on failed, once per record that failed (I3). */
function Cascades({ groups, label, onLocate }) {
  return <ul className="cascades" aria-label="Skipped because another record failed">{groups.map(group => <li key={group.root}>
    <details><summary><b>{group.root}</b> failed, so {plural(group.count, 'record')} that depend{group.count === 1 ? 's' : ''} on it {group.count === 1 ? 'was' : 'were'} skipped. Fix it first.</summary>
      <ul>{group.items.slice(0, 200).map((item, i) => <li key={i}><button type="button" className="link" onClick={() => onLocate(item)}>{label(item)}</button></li>)}</ul>
    </details></li>)}</ul>;
}

function Results({ response, onLocate }) {
  const { summary } = response;
  const applied = response.status === 'Applied';
  const headline = {
    Applied: `Applied: ${plural(summary.created, 'record')} created, ${summary.updated} updated, ${summary.deactivated} deactivated${summary.renamed ? `, ${summary.renamed} renamed` : ''}.`,
    Passed: `Dry run passed: every change saved cleanly and was rolled back. ${summary.unchanged ? `${summary.unchanged} already up to date.` : ''}`,
    Failed: 'Nothing was saved. Fix the problems below and try again.',
    'Rolled Back': 'Nothing was saved: at least one change failed, so the whole changeset was rolled back.',
    Refused: 'Not run.',
    Error: 'Nothing was saved: the run stopped on an unexpected error.',
  }[response.status] || response.status;
  const { rest: rows, groups: cascades } = cascadeGroups((response.results || []).filter(row => !row.where),
    row => (row.name ? `${row.doctype} ${row.name}` : ''), row => (row.status === 'skipped' ? row.message : ''));
  const bulk = bulkResults(response.results);
  return <div className={`results results-${applied || response.status === 'Passed' ? 'ok' : 'bad'}`} role="status">
    <p><strong>{headline}</strong></p>
    {response.receipt && <p>Receipt: <a href={`/app/ill-catalog-import/${encodeURIComponent(response.receipt)}`} target="_blank" rel="noreferrer">{response.receipt}</a></p>}
    {response.errors?.length > 0 && <ul className="messages">{response.errors.map((message, i) => <li key={i} className="msg-error">{message}</li>)}</ul>}
    {cascades.length > 0 && <Cascades groups={cascades} label={row => `${row.doctype} ${row.name}`} onLocate={row => onLocate(String(row.id).split('/')[0])} />}
    {(rows.length > 0 || bulk.length > 0) && <table className="pick-table">
      <thead><tr><th>Result</th><th>Record</th><th>Message</th></tr></thead>
      <tbody>{rows.map(row => <tr key={row.id} className={`result-${row.status}`}>
        <td>{RESULT[row.status] || row.status}</td>
        <td><button type="button" className="link" onClick={() => onLocate(String(row.id).split('/')[0])}>{row.doctype} {row.old_name ? `${row.old_name} → ` : ''}{row.name}</button></td>
        <td>{row.message}{row.warnings?.length ? <span className="muted small"> {row.warnings.join(' · ')}</span> : null}</td>
      </tr>)}
      {bulk.map(group => <tr key={group.id} className={`result-${group.problems.length ? 'error' : 'updated'}`}>
        <td>Set field where…</td>
        <td>{plural(group.total, `${group.doctype} record`)}</td>
        <td>{Object.entries(group.counts).map(([status, n]) => `${n} ${(RESULT[status] || status).toLowerCase()}`).join(', ')}
          {group.problems.length ? <span className="muted small"> {group.problems.slice(0, 5).join(' · ')}</span> : null}</td>
      </tr>)}</tbody>
    </table>}
    <MediaResults rows={response.media} />
  </div>;
}

/**
 * Every change, old → new, then Dry run or Apply. Apply checks everything again on the server in the
 * same transaction that commits (D3), so there is no separate Check step.
 */
export default function Review({ groups, counts, index, readOnly, changesetName, initial = null, after = [], mediaCount = 0, loadImpact = null, onRun, onLocate, onClose, onAfterApply, onAddMissing, doctypes = [], bulk = [], onRemoveBulk = null, progress = null, onRevert = null, onFollowUp = null }) {
  const [busy, setBusy] = useState('');
  const [background, setBackground] = useState(false);
  const [response, setResponse] = useState(initial);
  const [failure, setFailure] = useState('');
  const [impact, setImpact] = useState(null);
  useEffect(() => {
    if (!loadImpact) return undefined;
    let live = true;
    loadImpact().then(data => live && setImpact(data || { products: [] }), error => live && setImpact({ products: [], error: error.message }));
    return () => { live = false; };
  }, [loadImpact]);
  const total = counts.total + (mediaCount ? 1 : 0);
  const blocking = index.errors;
  async function run(mode) {
    setBusy(mode);
    setFailure('');
    try {
      setResponse(await onRun(mode, { background }));
    } catch (error) {
      setFailure(error.message || String(error));
    } finally { setBusy(''); }
  }
  const applied = response?.status === 'Applied';
  const problems = [...index.general.filter(item => item.level === 'error').map(item => ({ key: null, label: '', message: item.message })),
    ...[...index.byKey.entries()].flatMap(([key, target]) => [
      ...Object.keys(target.conflicts).map(field => ({ key, field, message: `${field}: changed in ERPNext since you opened it` })),
      ...target.row.filter(item => item.level === 'error').map(item => ({ key, message: item.message })),
      ...[...target.cells.entries()].flatMap(([field, items]) => items.filter(item => item.level === 'error').map(item => ({ key, field, message: `${item.path || field}: ${item.message}`, raw: item.message }))),
    ])];
  const labels = new Map([...groups.flatMap(group => group.items.map(item => [item.key, `${group.doctype} ${item.label}`])),
    ...bulk.map(item => [item.key, `Set field where… on ${item.doctype}`])]);
  const { rest: listed, groups: blockedBy } = cascadeGroups(problems, item => (item.key && !item.field ? labels.get(item.key) || '' : ''), item => (item.field ? '' : item.message));
  return <div className="dialog-backdrop" role="presentation" onMouseDown={event => { if (event.target === event.currentTarget && !busy) onClose(); }}>
    <div className="dialog dialog-wide" role="dialog" aria-modal="true" aria-label="Review and apply" onKeyDown={event => event.key === 'Escape' && !busy && onClose()}>
      <header><h2>{applied ? 'Applied to ERPNext' : 'Review and apply'}</h2><button type="button" className="icon" aria-label="Close" disabled={Boolean(busy)} onClick={onClose}>×</button></header>
      <div className="dialog-body">
        {!response && <p>{changesetName ? <span className="muted">{changesetName} · </span> : null}
          {plural(counts.create, 'new record')}, {plural(counts.update, 'update')}, {plural(counts.deactivate, 'deactivation')}
          {counts.rename ? `, ${plural(counts.rename, 'rename')}` : ''}{counts.bulk ? `, ${plural(counts.bulk, 'bulk change')}` : ''}{mediaCount ? `, ${plural(mediaCount, 'product image')}` : ''}.</p>}
        {busy && <Progress job={progress} />}
        {!applied && loadImpact && <Impact impact={impact} />}
        {problems.length > 0 && !applied && <div className="problems" role="alert">
          <strong>{plural(listed.length + blockedBy.length, 'problem')} to fix first</strong>
          {blockedBy.length > 0 && <Cascades groups={blockedBy} label={item => labels.get(item.key) || item.key} onLocate={item => onLocate(item.key)} />}
          <ul>{listed.slice(0, 30).map((item, i) => <li key={i}>
            {item.key ? <button type="button" className="link" onClick={() => onLocate(item.key, item.field)}>{labels.get(item.key) || item.key}</button> : null} {item.message}
            <AddMissing missing={onAddMissing && !readOnly ? missingLink(item.raw || item.message, doctypes) : null} onAdd={onAddMissing} /></li>)}</ul>
        </div>}
        {response && <Results response={response} onLocate={onLocate} />}
        {applied && <NextSteps results={response.results} impact={impact} after={after} onFollowUp={onFollowUp} />}
        {failure && <p className="msg-error" role="alert">{failure}</p>}
        {!applied && groups.map(group => <section key={group.doctype} className="review-group">
          <h3>{group.doctype} <span className="muted">{group.items.length}</span></h3>
          {group.items.map(item => <div key={item.key} className={`review-item row-${item.status}`}>
            <div className="review-head"><span className={`chip chip-${item.status}`}>{STATUS[item.status]}</span>
              <button type="button" className="link" onClick={() => onLocate(item.key)}>{item.label}</button></div>
            <table className="review-changes"><tbody>{item.changes.map(change => <tr key={change.field}>
              <th>{change.label}</th>
              {item.status !== 'new' && <td className="before">{change.before}</td>}
              {item.status !== 'new' && <td className="arrow">→</td>}
              <td className="after">{change.after}</td>
            </tr>)}</tbody></table>
          </div>)}
        </section>)}
        {!applied && bulk.length > 0 && <section className="review-group">
          <h3>Set field where… <span className="muted">{bulk.length}</span></h3>
          {bulk.map(item => <div key={item.key} className="review-item row-modified">
            <div className="review-head"><span className="chip chip-modified">Bulk update</span>
              <span>{item.doctype} where {describeFilters(item.filters)}</span>
              {Number.isInteger(item.expected) && <span className="muted small">{plural(item.expected, 'record')} matched when added</span>}
              {onRemoveBulk && !readOnly && <button type="button" className="link" onClick={() => onRemoveBulk(item.key)}>Remove</button>}</div>
            <table className="review-changes"><tbody>{Object.entries(item.set).map(([field, value]) => <tr key={field}>
              <th>{field}</th><td className="arrow">→</td><td className="after">{value === '' ? '—' : String(value)}</td></tr>)}</tbody></table>
            {index.byKey.get(item.key)?.row.map((finding, i) => <p key={i} className={`msg-${finding.level} small`}>{finding.message}</p>)}
          </div>)}
        </section>}
        {!groups.length && !bulk.length && !applied && !mediaCount && <p className="muted">No changes yet.</p>}
      </div>
      <footer>
        {applied ? <>
          {onRevert && <button type="button" onClick={onRevert}>Revert…</button>}
          <span className="grid-tools-gap" />
          <button type="button" onClick={() => onAfterApply('continue')}>Keep working on these records</button>
          <button type="button" className="primary" onClick={() => onAfterApply('new')}>Start a new changeset</button>
        </> : <>
          <span className="muted small">{blocking ? 'Fix the problems above to apply.' : 'Apply checks everything again and saves all changes together, or none.'}</span>
          <span className="grid-tools-gap" />
          <label className="grid-toggle" title="Large changesets (over 150 records) always run in the background">
            <input type="checkbox" checked={background} disabled={readOnly || Boolean(busy)} onChange={event => setBackground(event.target.checked)} /> in the background</label>
          <button type="button" disabled={readOnly || Boolean(busy) || !total} onClick={() => run('Dry Run')}>{busy === 'Dry Run' ? 'Running…' : 'Dry run'}</button>
          <button type="button" className="primary" disabled={readOnly || Boolean(busy) || !total || blocking > 0} onClick={() => run('Apply')}>
            {busy === 'Apply' ? 'Applying…' : counts.total ? `Apply ${plural(counts.total, 'change')}${mediaCount ? ' and images' : ''}` : 'Attach images'}</button>
        </>}
      </footer>
    </div>
  </div>;
}
