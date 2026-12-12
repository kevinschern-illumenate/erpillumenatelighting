import { useState } from 'react';
import { missingLink } from './findings-model.js';

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const STATUS = { new: 'Create', modified: 'Update', deactivating: 'Deactivate' };
const RESULT = { created: 'Created', updated: 'Updated', deactivated: 'Deactivated', checked: 'OK', unchanged: 'Already up to date', error: 'Failed', skipped: 'Skipped', conflict: 'Conflict' };

function AddMissing({ missing, onAdd }) {
  if (!missing) return null;
  return <> <button type="button" onClick={() => onAdd(missing)}>+ Add {missing.doctype} {missing.name}</button></>;
}

function Results({ response, onLocate }) {
  const { summary } = response;
  const applied = response.status === 'Applied';
  const headline = {
    Applied: `Applied: ${plural(summary.created, 'record')} created, ${summary.updated} updated, ${summary.deactivated} deactivated.`,
    Passed: `Dry run passed: every change saved cleanly and was rolled back. ${summary.unchanged ? `${summary.unchanged} already up to date.` : ''}`,
    Failed: 'Nothing was saved. Fix the problems below and try again.',
    'Rolled Back': 'Nothing was saved: at least one change failed, so the whole changeset was rolled back.',
    Refused: 'Not run.',
  }[response.status] || response.status;
  return <div className={`results results-${applied || response.status === 'Passed' ? 'ok' : 'bad'}`} role="status">
    <p><strong>{headline}</strong></p>
    {response.receipt && <p>Receipt: <a href={`/app/ill-catalog-import/${encodeURIComponent(response.receipt)}`} target="_blank" rel="noreferrer">{response.receipt}</a></p>}
    {response.errors?.length > 0 && <ul className="messages">{response.errors.map((message, i) => <li key={i} className="msg-error">{message}</li>)}</ul>}
    {response.results?.length > 0 && <table className="pick-table">
      <thead><tr><th>Result</th><th>Record</th><th>Message</th></tr></thead>
      <tbody>{response.results.map(row => <tr key={row.id} className={`result-${row.status}`}>
        <td>{RESULT[row.status] || row.status}</td>
        <td><button type="button" className="link" onClick={() => onLocate(row.id)}>{row.doctype} {row.name}</button></td>
        <td>{row.message}{row.warnings?.length ? <span className="muted small"> {row.warnings.join(' · ')}</span> : null}</td>
      </tr>)}</tbody>
    </table>}
  </div>;
}

/**
 * Every change, old → new, then Dry run or Apply. Apply checks everything again on the server in the
 * same transaction that commits (D3), so there is no separate Check step.
 */
export default function Review({ groups, counts, index, readOnly, changesetName, initial = null, onRun, onLocate, onClose, onAfterApply, onAddMissing, doctypes = [] }) {
  const [busy, setBusy] = useState('');
  const [response, setResponse] = useState(initial);
  const [failure, setFailure] = useState('');
  const blocking = index.errors;
  async function run(mode) {
    setBusy(mode);
    setFailure('');
    try {
      setResponse(await onRun(mode));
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
  const labels = new Map(groups.flatMap(group => group.items.map(item => [item.key, `${group.doctype} ${item.label}`])));
  return <div className="dialog-backdrop" role="presentation" onMouseDown={event => { if (event.target === event.currentTarget && !busy) onClose(); }}>
    <div className="dialog dialog-wide" role="dialog" aria-modal="true" aria-label="Review and apply" onKeyDown={event => event.key === 'Escape' && !busy && onClose()}>
      <header><h2>{applied ? 'Applied to ERPNext' : 'Review and apply'}</h2><button type="button" className="icon" aria-label="Close" disabled={Boolean(busy)} onClick={onClose}>×</button></header>
      <div className="dialog-body">
        {!response && <p>{changesetName ? <span className="muted">{changesetName} · </span> : null}
          {plural(counts.create, 'new record')}, {plural(counts.update, 'update')}, {plural(counts.deactivate, 'deactivation')}.</p>}
        {problems.length > 0 && !applied && <div className="problems" role="alert">
          <strong>{plural(problems.length, 'problem')} to fix first</strong>
          <ul>{problems.slice(0, 30).map((item, i) => <li key={i}>
            {item.key ? <button type="button" className="link" onClick={() => onLocate(item.key, item.field)}>{labels.get(item.key) || item.key}</button> : null} {item.message}
            <AddMissing missing={onAddMissing && !readOnly ? missingLink(item.raw || item.message, doctypes) : null} onAdd={onAddMissing} /></li>)}</ul>
        </div>}
        {response && <Results response={response} onLocate={onLocate} />}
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
        {!groups.length && !applied && <p className="muted">No changes yet.</p>}
      </div>
      <footer>
        {applied ? <>
          <button type="button" onClick={() => onAfterApply('continue')}>Keep working on these records</button>
          <button type="button" className="primary" onClick={() => onAfterApply('new')}>Start a new changeset</button>
        </> : <>
          <span className="muted small">{blocking ? 'Fix the problems above to apply.' : 'Apply checks everything again and saves all changes together, or none.'}</span>
          <span className="grid-tools-gap" />
          <button type="button" disabled={readOnly || Boolean(busy) || !counts.total} onClick={() => run('Dry Run')}>{busy === 'Dry Run' ? 'Running…' : 'Dry run'}</button>
          <button type="button" className="primary" disabled={readOnly || Boolean(busy) || !counts.total || blocking > 0} onClick={() => run('Apply')}>
            {busy === 'Apply' ? 'Applying…' : `Apply ${plural(counts.total, 'change')}`}</button>
        </>}
      </footer>
    </div>
  </div>;
}
