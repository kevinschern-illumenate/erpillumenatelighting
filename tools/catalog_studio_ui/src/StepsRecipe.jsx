// A Steps recipe (speed PDR C1-C3) in the Recipes dialog: its inputs as a form, defaults read from
// the site, a preview with counts, then Add to the changeset.
import { useEffect, useMemo, useRef, useState } from 'react';
import { FieldInput } from './FieldInput.jsx';
import { choices, initialValues, missingInputs, planCounts, planDoctypes, runSteps, suggestTitle } from './steps-model.js';

const short = doctype => String(doctype || '').replace(/^ilL-/, '');
const asList = value => (Array.isArray(value) ? value : value ? [value] : []);

/** Several records of a DocType, ticked from a searchable list (C1 "pick … many"). */
function PickMany({ api, input, name, value, onChange }) {
  const [txt, setTxt] = useState('');
  const [rows, setRows] = useState([]);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(() => {
      api.search(input.doctype, { txt, filters: input.filters, pageLength: 100, signal: controller.signal })
        .then(data => { setRows(data.rows.map(row => row.name)); setError(''); }, failure => { if (failure.name !== 'AbortError') setError(failure.message); });
    }, 200);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [api, input.doctype, txt]); // eslint-disable-line react-hooks/exhaustive-deps
  const picked = asList(value);
  const shown = [...new Set([...picked, ...rows])];
  const toggle = item => onChange(picked.includes(item) ? picked.filter(other => other !== item) : [...picked, item]);
  return <div className="pick-many">
    <input type="search" aria-label={`Search ${input.label || name}`} placeholder={`Search ${short(input.doctype)}`} value={txt} onChange={event => setTxt(event.target.value)} />
    {error && <p className="msg-error small">{error}</p>}
    {shown.length > 0 && <div className="pick-many-list">{shown.map(item => <label key={item}>
      <input type="checkbox" checked={picked.includes(item)} onChange={() => toggle(item)} /> {item}</label>)}</div>}
    <span className="muted small">{picked.length} picked</span>
  </div>;
}

function InputField({ api, name, input, value, sets, onChange }) {
  const label = input.label || name;
  if (input.type === 'yes_no') {
    return <label className="check wide"><input type="checkbox" checked={Boolean(value)} onChange={event => onChange(event.target.checked)} /> {label}</label>;
  }
  let control;
  if (input.type === 'choice' && input.many) {
    const picked = asList(value);
    control = <span className="choice-row" role="group" aria-label={label}>{choices(input).map(option => <label key={option.value}>
      <input type="checkbox" checked={picked.includes(option.value)}
        onChange={() => onChange(picked.includes(option.value) ? picked.filter(item => item !== option.value) : [...picked, option.value])} /> {option.label}</label>)}</span>;
  } else if (input.type === 'choice') {
    // A select's value is text: hand back the option's own value (a number stays a number).
    control = <select aria-label={label} value={value ?? ''} onChange={event => onChange(choices(input).find(option => String(option.value) === event.target.value)?.value ?? '')}>
      <option value="">—</option>{choices(input).map(option => <option key={option.value} value={option.value}>{option.label}</option>)}</select>;
  } else if (input.type === 'set') {
    const list = sets.filter(row => !input.for || row.target_doctype === input.for);
    control = <select aria-label={label} value={value ?? ''} onChange={event => onChange(event.target.value)}>
      <option value="">—</option>{list.map(row => <option key={row.name} value={row.recipe_name}>{row.recipe_name}</option>)}
      {value && !list.some(row => row.recipe_name === value) && <option value={value}>{value} (not found)</option>}</select>;
  } else if (input.type === 'pick' && input.many) {
    control = <PickMany api={api} input={input} name={name} value={value} onChange={onChange} />;
  } else if (input.type === 'pick') {
    control = <FieldInput field={{ fieldname: name, fieldtype: 'Link', options: input.doctype }} value={value} label={label} onChange={onChange} />;
  } else if (input.many) {
    // Several texts or numbers: one per line.
    control = <textarea aria-label={label} rows={3} value={asList(value).join('\n')} placeholder="One per line"
      onChange={event => onChange(event.target.value.split('\n'))} />;
  } else {
    control = <input type={input.type === 'number' ? 'number' : 'text'} aria-label={label} value={value ?? ''}
      onChange={event => onChange(input.type === 'number' ? (event.target.value === '' ? '' : Number(event.target.value)) : event.target.value)} />;
  }
  return <label className={input.many ? 'wide' : ''}><span>{label}{input.required !== false && input.type !== 'yes_no' ? <span className="reqd">*</span> : null}</span>
    {control}{input.help && <span className="muted small">{input.help}</span>}</label>;
}

/** Inputs, preview and Add for one Steps recipe. `onPlan(plan, title)` adds it to the changeset. */
export function StepsRecipe({ api, recipe, entries, ensureSchema, onPlan }) {
  const [body, setBody] = useState(null);
  const [values, setValues] = useState({});
  const [sets, setSets] = useState([]);
  const [plan, setPlan] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const touched = useRef(new Set());

  useEffect(() => {
    let live = true;
    setBody(null); setPlan(null); setError(''); touched.current = new Set();
    Promise.all([api.recipe(recipe.name), api.recipeList({ kind: 'Set' }).catch(() => [])]).then(([detail, setList]) => {
      if (!live) return;
      setBody(detail.body);
      setSets(setList);
      setValues(initialValues(detail.body.inputs));
    }, failure => { if (live) setError(failure.message); });
    return () => { live = false; };
  }, [api, recipe.name]);

  // Defaults from the site follow the inputs they depend on, unless the user changed them.
  const dependsOn = useMemo(() => JSON.stringify(Object.entries(body?.inputs || {}).filter(([, input]) => input.default?.from)
    .flatMap(([, input]) => JSON.stringify(input.default.from.filters || []).match(/\{(\w+)\}/g) || [])
    .map(token => values[token.slice(1, -1)])), [body, values]);
  useEffect(() => {
    if (!body || !Object.values(body.inputs || {}).some(input => input.default?.from)) return undefined;
    let live = true;
    api.recipeInputs(recipe.name, values).then(found => {
      if (!live) return;
      setValues(previous => {
        const next = { ...previous };
        for (const [name, value] of Object.entries(found)) if (!touched.current.has(name)) next[name] = value;
        return next;
      });
    }, () => {});
    return () => { live = false; };
  }, [body, dependsOn]); // eslint-disable-line react-hooks/exhaustive-deps

  const change = (name, value) => { touched.current.add(name); setValues(previous => ({ ...previous, [name]: value })); setPlan(null); };
  const missing = body ? missingInputs(body.inputs, values) : [];

  const preview = async () => {
    setBusy(true); setError('');
    try {
      const schema = await ensureSchema(planDoctypes(body));
      const findSet = async wanted => {
        const row = sets.find(item => item.name === wanted || item.recipe_name === wanted)
          || sets.find(item => item.recipe_name.toLowerCase().includes(String(wanted).toLowerCase()));
        return row ? (await api.recipe(row.name)).body : null;
      };
      const io = {
        schema, entries,
        load: async (doctype, names) => (await api.load(doctype, names)).records,
        loadWhere: async (doctype, filters) => {
          const result = await api.loadWhere(doctype, filters);
          return Object.assign(result.records, { truncated: Boolean(result.truncated) });
        },
        relatedRows: async (doctype, field, names, fields) => (await api.relatedRows(doctype, field, names, fields)).rows,
        findSet,
      };
      setPlan(await runSteps(body, values, io));
    } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  };

  if (error && !body) return <p className="msg-error">{error}</p>;
  if (!body) return <p className="muted">Loading…</p>;
  const counts = plan ? planCounts(plan) : null;
  const empty = plan && !plan.creates.length && !plan.edits.length && !plan.deactivate.length;
  return <div className="steps-recipe">
    <div className="form-grid">
      {Object.entries(body.inputs || {}).map(([name, input]) => <InputField key={name} api={api} name={name} input={input} value={values[name]} sets={sets}
        onChange={value => change(name, value)} />)}
    </div>
    {error && <p className="msg-error" role="alert">{error}</p>}
    <div className="bulk-row">
      <button type="button" disabled={busy || missing.length > 0} onClick={preview}>{busy ? 'Working…' : plan ? 'Preview again' : 'Preview'}</button>
      <button type="button" className="primary" disabled={!plan || empty || busy} onClick={() => onPlan(plan, suggestTitle(recipe.recipe_name, body.inputs, values), { recipe: recipe.name, label: recipe.recipe_name, after: body.after })}>Add to the changeset</button>
      {missing.length > 0 && <span className="muted small">Fill in {missing.join(', ')}.</span>}
    </div>
    {plan && <div className="preview">
      <p><strong>This {counts.sentence}.</strong></p>
      {counts.rows.length > 0 && <table className="pick-table"><thead><tr><th>DocType</th><th>New</th><th>Changed</th><th>Deactivated</th></tr></thead>
        <tbody>{counts.rows.map(row => <tr key={row.doctype}><td>{short(row.doctype)}</td><td>{row.create || ''}</td><td>{row.change || ''}</td><td>{row.deactivate || ''}</td></tr>)}</tbody></table>}
      {plan.notes.length > 0 && <ul className="msg-warning small">{plan.notes.map((note, i) => <li key={i}>{note}</li>)}</ul>}
      {body.after?.length > 0 && <p className="muted small">After applying: {body.after.join(' · ')}</p>}
    </div>}
  </div>;
}
