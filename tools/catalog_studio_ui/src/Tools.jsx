// Phase 2 tools (PDR 7.5–7.8): recipes, Clone family, Generate rows, Find & replace, media and files.
// Each dialog works on plain data and hands its result to the App, which adds it to the changeset.
import { useEffect, useMemo, useRef, useState } from 'react';
import { CORE_SCHEMA, dump, load } from 'js-yaml';
import { findReplace } from './rename-model.js';
import { axisDoctypes, blankRecipe, cleanRecipe, generateRows, patternColumns, presetsFor, recipeErrors, wanted } from './generator-model.js';
import { COLUMNS, MAX_ROWS, ROLES, blankRow, cleanRows, rowProblems, rowsFromText } from './media-model.js';
import * as files from './file-model.js';
import { Dialog } from './Dialog.jsx';
import { StepsRecipe } from './StepsRecipe.jsx';
import { groupRecipes, guessCode, usedText } from './usage-model.js';

export { Dialog };

const plural = (n, word, many = `${word}s`) => `${n} ${n === 1 ? word : many}`;
const short = doctype => doctype.replace(/^ilL-/, '');
// Core schema: dates and times stay text, as ERPNext sends them.
const parseYaml = text => load(text, { schema: CORE_SCHEMA });
const stringifyYaml = value => dump(value, { schema: CORE_SCHEMA, noRefs: true, lineWidth: 120 });
const byDoctype = records => records.reduce((counts, row) => ({ ...counts, [row.doctype]: (counts[row.doctype] || 0) + 1 }), {});

function Counts({ records }) {
  const counts = byDoctype(records);
  return <ul className="count-list">{Object.entries(counts).map(([doctype, n]) => <li key={doctype}><b>{n}</b> {short(doctype)}</li>)}</ul>;
}

// ---------------------------------------------------------------- recipes (WP 2.1)

/** Version and use (C6): "Version 3 · used 4 times, last 2 Dec". */
function RecipeMeta({ row }) {
  const parts = [Number(row.version) > 1 && `Version ${row.version}`, usedText(row)].filter(Boolean);
  return parts.length ? <p className="muted small recipe-meta">{parts.join(' · ')}</p> : null;
}

/** Start from a recipe (a product's records, renamed for a new code) or save this changeset as one. */
export function RecipesDialog({ api, changeset, hasNew, flush, onAdd, onPlan, entries = [], ensureSchema, onClose, initialTab = 'start', initialRecipe = '' }) {
  const [tab, setTab] = useState(initialTab);
  const [list, setList] = useState(null);
  const [error, setError] = useState('');
  const [chosen, setChosen] = useState(null);
  const [form, setForm] = useState({ code: '', series: '', productName: '' });
  const [picks, setPicks] = useState({});
  const [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState(false);
  const [save, setSave] = useState({ recipe_name: '', description: '', product_type: '', shared: false });
  const [saved, setSaved] = useState(null);
  const [armed, setArmed] = useState(null);
  const refresh = () => api.recipeList().then(rows => {
    const usable = rows.filter(row => row.kind === 'Records' || row.kind === 'Steps');
    setList(usable);
    // Opened from the command palette (K1) with a recipe chosen.
    const wanted = initialRecipe && usable.find(row => row.name === initialRecipe);
    if (wanted) setChosen(previous => previous || wanted);
  }, failure => setError(failure.message));
  useEffect(() => { refresh(); }, [api]);

  const choose = recipe => {
    setChosen(recipe);
    setPreview(null);
    setPicks({});
    setForm({ code: '', series: '', productName: '' });
    setError('');
  };
  async function run(nextPicks = picks) {
    setBusy(true);
    setError('');
    try {
      setPreview(await api.recipeRun({ name: chosen.name, code: form.code.trim(), series: form.series.trim(), productName: form.productName.trim(), picks: nextPicks }));
    } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }
  async function saveRecipe() {
    setBusy(true);
    setError('');
    try {
      if (!(await flush())) throw new Error('Save the changeset first (see the message at the top).');
      const row = await api.saveRecipe({ ...save, shared: save.shared ? 1 : 0, kind: 'Records', changeset });
      setSaved(row);
      refresh();
    } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }
  const remove = name => {
    if (armed !== name) { setArmed(name); return; }
    setArmed(null);
    api.deleteRecipe(name).then(() => { if (chosen?.name === name) setChosen(null); refresh(); }, failure => setError(failure.message));
  };
  // By job, most used first (C6).
  const groups = useMemo(() => groupRecipes(list), [list]);

  const steps = chosen?.kind === 'Steps';
  const footer = tab === 'start' && steps
    ? <span className="muted small">Nothing is saved until you add the changes and apply the changeset.</span>
    : tab === 'start'
    ? <>
      <span className="muted small">Nothing is saved until you add the records and apply the changeset.</span>
      <span className="grid-tools-gap" />
      <button type="button" disabled={!chosen || busy || !form.series.trim()} onClick={() => run()}>{busy ? 'Working…' : preview ? 'Preview again' : 'Preview'}</button>
      <button type="button" className="primary" disabled={!preview?.records.length || busy}
        onClick={() => onAdd(preview.records, `${chosen.recipe_name} → ${form.code || form.series}`, { recipe: chosen.name })}>Add {plural(preview?.records.length || 0, 'record')}</button>
    </>
    : <>
      <span className="grid-tools-gap" />
      <button type="button" className="primary" disabled={busy || !save.recipe_name.trim() || !changeset || !hasNew} onClick={saveRecipe}>{busy ? 'Saving…' : 'Save recipe'}</button>
    </>;

  return <Dialog title="Recipes" busy={busy} onClose={onClose} footer={footer}
    tools={<div className="segmented" role="tablist">
      <button type="button" role="tab" aria-selected={tab === 'start'} className={tab === 'start' ? 'is-active' : ''} onClick={() => setTab('start')}>Start from a recipe</button>
      <button type="button" role="tab" aria-selected={tab === 'save'} className={tab === 'save' ? 'is-active' : ''} onClick={() => setTab('save')}>Save this changeset as a recipe</button>
    </div>}>
    {error && <p className="msg-error" role="alert">{error}</p>}
    {tab === 'start' && <div className="split">
      <div className="split-list">
        {!list && !error && <p className="muted">Loading…</p>}
        {groups.map(([group, rows]) => <section key={group}>
          <h3>{group}</h3>
          <ul className="pick-list">{rows.map(row => <li key={row.name}>
            <button type="button" className={`pick-item${chosen?.name === row.name ? ' is-active' : ''}`} onClick={() => choose(row)}>
              <span>{row.recipe_name}</span><span className="muted small">{row.kind === 'Steps' ? plural(row.record_count || 0, 'step') : plural(row.record_count || 0, 'record')}{Number(row.use_count) ? ` · ${row.use_count}×` : ''}</span></button>
            {row.can_write && !row.builtin && <button type="button" className={armed === row.name ? 'danger' : 'icon'} aria-label={`Delete ${row.recipe_name}`}
              onClick={() => remove(row.name)}>{armed === row.name ? 'Delete?' : '×'}</button>}
          </li>)}</ul>
        </section>)}
      </div>
      <div className="split-detail">
        {!chosen && <p className="muted">Pick a recipe: a complete product (template, specs, Items, maps and attributes) that the Studio renames for your new product.</p>}
        {steps && <>
          <h3>{chosen.recipe_name}</h3>
          <RecipeMeta row={chosen} />
          {chosen.description && <p className="muted">{chosen.description}</p>}
          <StepsRecipe api={api} recipe={chosen} entries={entries} ensureSchema={ensureSchema} onPlan={onPlan} />
        </>}
        {chosen && !steps && <>
          <h3>{chosen.recipe_name}</h3>
          <RecipeMeta row={chosen} />
          {chosen.description && <p className="muted">{chosen.description}</p>}
          <p className="small muted">Written for code <code>{chosen.code || '—'}</code>, series <code>{chosen.series || '—'}</code>{chosen.product_name ? <>, product <code>{chosen.product_name}</code></> : null}. Every name containing them is renamed.</p>
          <div className="form-grid">
            <label>New code<input type="text" value={form.code} placeholder={chosen.code} onChange={event => setForm({ ...form, code: event.target.value })} /></label>
            <label><span>New series<span className="reqd">*</span></span><input type="text" value={form.series} placeholder={chosen.series} onChange={event => setForm({ ...form, series: event.target.value })} /></label>
            <label>Product name<input type="text" value={form.productName} placeholder={chosen.product_name} onChange={event => setForm({ ...form, productName: event.target.value })} /></label>
          </div>
          {preview && <div className="preview">
            <p><strong>{plural(preview.records.length, 'new record')}</strong>{preview.truncated ? ' (the first 500)' : ''}</p>
            <Counts records={preview.records} />
            {preview.reused.length > 0 && <p className="muted small">Already in ERPNext, so linked instead of created: {preview.reused.map(row => `${short(row.doctype)} ${row.name}`).join(', ')}</p>}
            {preview.skipped.length > 0 && <p className="msg-warning small">{preview.skipped.join('; ')}</p>}
            {preview.missing.length > 0 && <div className="missing">
              <p className="msg-warning">The recipe links to {plural(preview.missing.length, 'record')} this site does not have. Name an existing record to use instead, or add them later.</p>
              <table className="pick-table"><tbody>{preview.missing.map(row => {
                const id = `${row.doctype}\n${row.name}`;
                return <tr key={id}><td>{short(row.doctype)}</td><td><code>{row.name}</code></td>
                  <td><input type="text" aria-label={`Use instead of ${row.name}`} placeholder="Existing name" value={picks[id] || ''}
                    onChange={event => setPicks({ ...picks, [id]: event.target.value })} /></td></tr>;
              })}</tbody></table>
              <button type="button" disabled={busy} onClick={() => run(picks)}>Use these</button>
            </div>}
          </div>}
        </>}
      </div>
    </div>}
    {tab === 'save' && <div>
      {!changeset || !hasNew ? <p className="muted">Add new records to the changeset first: a recipe saves the new records (not updates) so you can make the next product from them.</p>
        : <>
          <p className="muted">Saves this changeset's new records. Starting from it later renames every name that carries the code or series below.</p>
          <div className="form-grid">
            <label><span>Recipe name<span className="reqd">*</span></span><input type="text" value={save.recipe_name} onChange={event => setSave({ ...save, recipe_name: event.target.value })} /></label>
            <label>Product type<input type="text" value={save.product_type} onChange={event => setSave({ ...save, product_type: event.target.value })} /></label>
            <label>Code it uses<input type="text" value={save.code || ''} onChange={event => setSave({ ...save, code: event.target.value })} /></label>
            <label>Series it uses<input type="text" value={save.series || ''} onChange={event => setSave({ ...save, series: event.target.value })} /></label>
            <label>Product name it uses<input type="text" value={save.product_name || ''} onChange={event => setSave({ ...save, product_name: event.target.value })} /></label>
            <label className="wide">Description<textarea rows={2} value={save.description} onChange={event => setSave({ ...save, description: event.target.value })} /></label>
            <label className="check"><input type="checkbox" checked={save.shared} onChange={event => setSave({ ...save, shared: event.target.checked })} /> Share with every catalog publisher</label>
          </div>
          {saved && <p className="msg-ok" role="status">Saved recipe {saved.recipe_name} ({plural(saved.record_count || 0, 'record')}).</p>}
        </>}
    </div>}
  </Dialog>;
}

// ---------------------------------------------------------------- Clone family (WP 2.2)

const MODE_TEXT = { copy: 'Copy', link: 'Link to original', existing: 'Link to existing' };

/** Copy a template's or product's family under new names; the copies are added as new records. */
/**
 * C4: save an open template's or product's family as a recipe. The records whose names carry the
 * family code are saved; running the recipe renames the code and series for a new product.
 */
export function FamilyRecipeDialog({ api, root, values = {}, onSaved, onClose }) {
  const code0 = guessCode(root.name);
  const [form, setForm] = useState({ recipe_name: `${values.series || code0} family`, code: code0, series: values.series || '', shared: true });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const set = (field, value) => setForm(previous => ({ ...previous, [field]: value }));
  async function save() {
    setBusy(true);
    setError('');
    try {
      const code = form.code.trim();
      const series = form.series.trim();
      const row = await api.saveRecipe({ recipe_name: form.recipe_name.trim(), kind: 'Records', family: { doctype: root.doctype, name: root.name },
        code, series, product_type: 'Saved family', shared: form.shared ? 1 : 0,
        description: `Saved from the ${root.name} family. Running it renames ${code}${series ? ` and ${series}` : ''} for the new product.` });
      onSaved(row);
    } catch (failure) { setError(failure.message); setBusy(false); }
  }
  return <Dialog title="Save the family as a recipe" busy={busy} onClose={onClose}
    footer={<>
      <button type="button" onClick={onClose}>Cancel</button>
      <button type="button" className="primary" disabled={busy || !form.recipe_name.trim() || !form.code.trim()} onClick={save}>{busy ? 'Saving…' : 'Save recipe'}</button>
    </>}>
    {error && <p className="msg-error" role="alert">{error}</p>}
    <p className="muted">The records of <b>{root.name}</b>'s family whose names carry the family code are saved: the template or product, its specs, Items and maps. Shared records such as drivers and attributes stay links. Starting from the recipe asks for a new code and series.</p>
    <div className="form-grid">
      <label>Recipe name<input type="text" aria-label="Recipe name" value={form.recipe_name} onChange={event => set('recipe_name', event.target.value)} /></label>
      <label><span>Family code<span className="reqd">*</span></span><input type="text" aria-label="Family code" value={form.code} onChange={event => set('code', event.target.value)} /></label>
      <label>Series<input type="text" aria-label="Series" value={form.series} placeholder="Renamed too, if given" onChange={event => set('series', event.target.value)} /></label>
    </div>
    <label><input type="checkbox" checked={form.shared} onChange={event => set('shared', event.target.checked)} /> Share with every catalog publisher</label>
  </Dialog>;
}

export function CloneDialog({ api, root, onAdd, onClose }) {
  const [rules, setRules] = useState([{ find: '', replace: '' }]);
  const [matchCase, setMatchCase] = useState(false);
  const [renameText, setRenameText] = useState(true);
  const [modes, setModes] = useState({});
  const [plan, setPlan] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function run(nextModes = modes) {
    setBusy(true);
    setError('');
    try {
      setPlan(await api.clonePlan({ doctype: root.doctype, name: root.name, rules: rules.filter(rule => rule.find), matchCase, renameText, modes: nextModes }));
    } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }
  const setMode = (node, mode) => {
    const next = { ...modes, [`${node.doctype}\n${node.name}`]: mode };
    setModes(next);
    run(next);
  };
  const editRule = (i, key, value) => setRules(rules.map((rule, at) => (at === i ? { ...rule, [key]: value } : rule)));
  const copies = plan?.records || [];
  return <Dialog title={`Clone family of ${root.name}`} busy={busy} onClose={onClose}
    footer={<>
      <span className="muted small">Copies are new records in this changeset; nothing changes in ERPNext until you apply.</span>
      <span className="grid-tools-gap" />
      <button type="button" disabled={busy || !rules.some(rule => rule.find)} onClick={() => run()}>{busy ? 'Planning…' : plan ? 'Plan again' : 'Plan the copy'}</button>
      <button type="button" className="primary" disabled={busy || !copies.length} onClick={() => onAdd(copies.map(row => ({ doctype: row.doctype, values: row.values })), `Clone of ${root.name}`)}>
        Add {plural(copies.length, 'copy', 'copies')}</button>
    </>}>
    <p className="muted">Rename rules turn names (and, if you choose, text) of the family into the new product's: for example <code>CA01</code> → <code>CA02</code>. Records whose name doesn't change are linked, not copied.</p>
    <table className="rules"><tbody>{rules.map((rule, i) => <tr key={i}>
      <td><input type="text" aria-label={`Find ${i + 1}`} placeholder="Find" value={rule.find} onChange={event => editRule(i, 'find', event.target.value)} /></td>
      <td>→</td>
      <td><input type="text" aria-label={`Replace ${i + 1}`} placeholder="Replace with" value={rule.replace} onChange={event => editRule(i, 'replace', event.target.value)} /></td>
      <td>{rules.length > 1 && <button type="button" className="icon" aria-label={`Remove rule ${i + 1}`} onClick={() => setRules(rules.filter((_, at) => at !== i))}>×</button>}</td>
    </tr>)}</tbody></table>
    <div className="dialog-tools">
      <button type="button" onClick={() => setRules([...rules, { find: '', replace: '' }])}>+ Rule</button>
      <label className="check"><input type="checkbox" checked={matchCase} onChange={event => setMatchCase(event.target.checked)} /> Match case</label>
      <label className="check"><input type="checkbox" checked={renameText} onChange={event => setRenameText(event.target.checked)} /> Also rename in text fields (names, descriptions)</label>
    </div>
    {error && <p className="msg-error" role="alert">{error}</p>}
    {plan && <>
      <p><strong>{plural(plan.nodes.length, 'record')}</strong> in the family, <strong>{plural(copies.length, 'copy', 'copies')}</strong>.
        {plan.truncated ? ' The family is larger than the limit; only the first part is shown.' : ''}</p>
      <p className="muted small">Copies start as drafts: copied products are inactive and lose their Webflow ids and sync state.
        {plan.cleared?.length > 0 ? ` The product link is left empty on ${plan.cleared.map(row => row.name).join(', ')}; saving the copied product sets it again.` : ''}</p>
      <table className="pick-table">
        <thead><tr><th>Record</th><th>Becomes</th><th>Action</th><th>Why</th></tr></thead>
        <tbody>{plan.nodes.map(node => <tr key={`${node.doctype}\n${node.name}`} className={node.mode === 'copy' ? 'row-new' : ''}>
          <td><span className="muted small">{short(node.doctype)}</span> {node.name}</td>
          <td>{node.mode === 'copy' || node.mode === 'existing' ? node.new_name : <span className="muted">—</span>}</td>
          <td>{node.modes?.length > 1
            ? <select aria-label={`Action for ${node.name}`} value={node.mode} disabled={busy} onChange={event => setMode(node, event.target.value)}>
              {node.modes.map(mode => <option key={mode} value={mode}>{MODE_TEXT[mode]}</option>)}</select>
            : MODE_TEXT[node.mode] || node.mode || (node.via === 'owned' ? 'Copy' : '')}</td>
          <td className="muted small">{node.reason || node.via}</td>
        </tr>)}</tbody>
      </table>
    </>}
  </Dialog>;
}

// ---------------------------------------------------------------- Generate rows (WP 2.3)

/** One new row per combination of axes, filled from patterns. */
export function GenerateDialog({ api, doctype, schema, entries, ensureSchema, lookupLocal, onAdd, onClose }) {
  const [recipe, setRecipe] = useState(() => blankRecipe(doctype));
  const [loaded, setLoaded] = useState({});
  const [saved, setSaved] = useState([]);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [recipeName, setRecipeName] = useState('');
  const presets = useMemo(() => presetsFor(doctype, entries, schema, lookupLocal), [doctype, entries, schema, lookupLocal]);
  const lookup = useMemo(() => (dt, name) => lookupLocal(dt, name) ?? loaded[`${dt}\n${name}`], [lookupLocal, loaded]);
  const present = useMemo(() => new Set(entries.filter(entry => entry.doctype === doctype)
    .map(entry => (entry.kind === 'existing' ? entry.name : null)).filter(Boolean)), [entries, doctype]);
  const fetched = useRef(new Set());
  const loadedRef = useRef({});
  useEffect(() => { api.recipeList({ kind: 'Rows', doctype }).then(setSaved, () => setSaved([])); }, [api, doctype]);

  // Load the records the patterns read ({template.series}), one link level per round.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      for (let round = 0; round < 4 && !cancelled; round += 1) {
        const missing = wanted(recipe, { lookup: (dt, name) => lookupLocal(dt, name) ?? loadedRef.current[`${dt}\n${name}`], schema })
          .filter(row => !fetched.current.has(`${row.doctype}\n${row.name}`));
        if (!missing.length) break;
        setBusy('Loading records the patterns read…');
        const groups = {};
        for (const row of missing) { fetched.current.add(`${row.doctype}\n${row.name}`); (groups[row.doctype] ||= []).push(row.name); }
        const next = {};
        try {
          await ensureSchema(Object.keys(groups));
          for (const [dt, names] of Object.entries(groups)) {
            const response = await api.load(dt, names.slice(0, 200));
            for (const row of response.records) if (!row.error) next[`${dt}\n${row.name}`] = row.record;
          }
        } catch (failure) { if (!cancelled) setError(failure.message); }
        if (cancelled) return;
        loadedRef.current = { ...loadedRef.current, ...next };
        setLoaded(loadedRef.current);
      }
      if (!cancelled) setBusy('');
    })();
    return () => { cancelled = true; };
  }, [api, recipe, schema, lookupLocal, ensureSchema]);

  const errors = recipeErrors(recipe);
  const rows = useMemo(() => generateRows(recipe, { lookup, present, schema }), [recipe, lookup, present, schema]);
  const fresh = rows.filter(row => row.status === 'new');
  const fields = patternColumns(doctype, schema);
  const targets = axisDoctypes(doctype, schema);
  const tokens = recipe.axes.map(axis => `{${axis.token}}`).join(' ');
  const setAxis = (i, change) => setRecipe({ ...recipe, axes: recipe.axes.map((axis, at) => (at === i ? { ...axis, ...change } : axis)) });
  const columnsShown = fields.filter(field => String(recipe.fields[field.key] ?? '').trim()).slice(0, 6);
  async function saveRows() {
    setBusy('Saving…');
    try {
      const row = await api.saveRecipe({ recipe_name: recipeName.trim(), kind: 'Rows', body: cleanRecipe(recipe) });
      setSaved([row, ...saved.filter(item => item.name !== row.name)]);
      setRecipeName('');
    } catch (failure) { setError(failure.message); } finally { setBusy(''); }
  }
  async function useSaved(name) {
    try {
      const row = await api.recipe(name);
      if (row.body?.doctype === doctype) setRecipe({ doctype, axes: row.body.axes.map(axis => ({ doctype: '', ...axis })), fields: row.body.fields || {} });
    } catch (failure) { setError(failure.message); }
  }

  return <Dialog title={`Generate ${short(doctype)} rows`} busy={busy === 'Saving…'} onClose={onClose}
    tools={<>
      <select aria-label="Start from" value="" onChange={event => {
        const preset = presets.find(item => item.id === event.target.value);
        if (preset) setRecipe(structuredClone(preset.recipe));
        else if (event.target.value.startsWith('saved:')) useSaved(event.target.value.slice(6));
        else if (event.target.value === 'blank') setRecipe(blankRecipe(doctype));
      }}>
        <option value="">Start from…</option>
        <option value="blank">Blank</option>
        {presets.length > 0 && <optgroup label="From the templates in this changeset">{presets.map(preset => <option key={preset.id} value={preset.id}>{preset.label}</option>)}</optgroup>}
        {saved.length > 0 && <optgroup label="Saved">{saved.map(row => <option key={row.name} value={`saved:${row.name}`}>{row.recipe_name}</option>)}</optgroup>}
      </select>
      <input type="text" aria-label="Recipe name" placeholder="Name, to save these axes and patterns" value={recipeName} onChange={event => setRecipeName(event.target.value)} />
      <button type="button" disabled={!recipeName.trim() || errors.length > 0 || Boolean(busy)} onClick={saveRows}>Save</button>
    </>}
    footer={<>
      <span className="muted small">{busy || (errors.length ? errors[0] : `${plural(rows.length, 'combination')}: ${fresh.length} new, ${rows.length - fresh.length} skipped`)}</span>
      <span className="grid-tools-gap" />
      <button type="button" className="primary" disabled={!fresh.length || errors.length > 0} onClick={() => onAdd(fresh.map(row => ({ doctype, values: row.values })), `Generated ${short(doctype)}`)}>
        Add {plural(fresh.length, 'row')}</button>
    </>}>
    {error && <p className="msg-error" role="alert">{error}</p>}
    <h3>Axes</h3>
    <p className="muted small">Every combination of the axes' values becomes a row. Put one value per line; a DocType lets patterns read the record's fields, as in <code>{'{finish.code}'}</code>.</p>
    <div className="axes">{recipe.axes.map((axis, i) => <div key={i} className="axis">
      <input type="text" aria-label={`Axis ${i + 1} name`} value={axis.token} onChange={event => setAxis(i, { token: event.target.value.trim() })} />
      <select aria-label={`Axis ${i + 1} DocType`} value={axis.doctype || ''} onChange={event => setAxis(i, { doctype: event.target.value })}>
        <option value="">Plain values</option>
        {[...new Set([...targets, ...(axis.doctype ? [axis.doctype] : [])])].map(target => <option key={target} value={target}>{short(target)}</option>)}
      </select>
      <textarea aria-label={`Axis ${i + 1} values`} rows={4} value={axis.values.join('\n')}
        onChange={event => setAxis(i, { values: event.target.value.split('\n').map(value => value.trim()).filter(Boolean) })} />
      {recipe.axes.length > 1 && <button type="button" className="icon" aria-label={`Remove axis ${i + 1}`} onClick={() => setRecipe({ ...recipe, axes: recipe.axes.filter((_, at) => at !== i) })}>×</button>}
    </div>)}
      <button type="button" onClick={() => setRecipe({ ...recipe, axes: [...recipe.axes, { token: `axis${recipe.axes.length + 1}`, doctype: '', values: [] }] })}>+ Axis</button>
    </div>
    <h3>Fields</h3>
    <p className="muted small">Use {tokens || 'the axis names'} in any field. Empty fields keep the DocType's default.</p>
    <div className="form-grid">{fields.map(field => <label key={field.key}><span>{field.label}{field.reqd ? <span className="reqd">*</span> : null}</span>
      <input type="text" value={recipe.fields[field.key] ?? ''} onChange={event => setRecipe({ ...recipe, fields: { ...recipe.fields, [field.key]: event.target.value } })} /></label>)}</div>
    <h3>Preview</h3>
    {rows.length > 0 ? <table className="pick-table">
      <thead><tr><th>Status</th>{columnsShown.map(field => <th key={field.key}>{field.label}</th>)}<th>Notes</th></tr></thead>
      <tbody>{rows.slice(0, 200).map((row, i) => <tr key={i} className={row.status === 'new' ? 'row-new' : 'muted'}>
        <td>{{ new: 'New', present: 'Already open', repeat: 'Repeats a row', unnamed: 'No name' }[row.status]}</td>
        {columnsShown.map(field => <td key={field.key}>{String(row.values[field.key] ?? '')}</td>)}
        <td className="small">{[...row.missing.map(path => `${path} is empty`), ...row.unknown.map(token => `{${token}} is not an axis`)].join('; ')}</td>
      </tr>)}</tbody>
    </table> : <p className="muted">Add values to the axes to see rows.</p>}
  </Dialog>;
}

// ---------------------------------------------------------------- Find & replace (WP 2.3)

export function FindReplaceDialog({ state, schema, onApply, onClose }) {
  const [options, setOptions] = useState({ find: '', replace: '', regex: false, matchCase: false, wholeValue: false, scope: 'names' });
  const [skip, setSkip] = useState(() => new Set());
  let changes = [];
  let problem = '';
  try { changes = findReplace(state, schema, options); } catch (failure) { problem = failure.message; }
  const chosen = changes.filter(change => !skip.has(change.id));
  const toggle = id => setSkip(previous => { const next = new Set(previous); if (next.has(id)) next.delete(id); else next.add(id); return next; });
  const set = change => { setOptions({ ...options, ...change }); setSkip(new Set()); };
  return <Dialog title="Find & replace" onClose={onClose}
    tools={<>
      <input type="text" autoFocus aria-label="Find" placeholder="Find" value={options.find} onChange={event => set({ find: event.target.value })} />
      <input type="text" aria-label="Replace with" placeholder="Replace with" value={options.replace} onChange={event => set({ replace: event.target.value })} />
      <select aria-label="Where" value={options.scope} onChange={event => set({ scope: event.target.value })}>
        <option value="names">Names of new records</option>
        <option value="text">Names and every text field</option>
      </select>
      <label className="check"><input type="checkbox" checked={options.matchCase} onChange={event => set({ matchCase: event.target.checked })} /> Match case</label>
      <label className="check"><input type="checkbox" checked={options.wholeValue} onChange={event => set({ wholeValue: event.target.checked })} /> Whole value</label>
      <label className="check"><input type="checkbox" checked={options.regex} onChange={event => set({ regex: event.target.checked })} /> Regular expression</label>
    </>}
    footer={<>
      <span className="muted small">Renamed records keep their links: every record pointing at them follows. Existing ERPNext names are not renamed yet.</span>
      <span className="grid-tools-gap" />
      <button type="button" className="primary" disabled={!chosen.length} onClick={() => onApply(chosen)}>Replace {plural(chosen.length, 'value')}</button>
    </>}>
    {problem && <p className="msg-error">{problem}</p>}
    {!options.find && <p className="muted">Type what to find. Names of new records are renamed with their links; choose “every text field” to change descriptions, titles and links to other records too.</p>}
    {options.find && !problem && !changes.length && <p className="muted">No matches.</p>}
    {changes.length > 0 && <table className="pick-table">
      <thead><tr><th /><th>Record</th><th>Field</th><th>Now</th><th>Becomes</th></tr></thead>
      <tbody>{changes.slice(0, 500).map(change => <tr key={change.id} className={skip.has(change.id) ? 'muted' : ''}>
        <td><input type="checkbox" aria-label={`Replace in ${change.record} ${change.path}`} checked={!skip.has(change.id)} onChange={() => toggle(change.id)} /></td>
        <td><span className="muted small">{short(change.doctype)}</span> {change.record}</td>
        <td>{change.kind === 'name' ? <b>Name</b> : change.path}</td>
        <td className="before">{change.from}</td><td className="after">{change.to}</td>
      </tr>)}</tbody>
    </table>}
  </Dialog>;
}


// ---------------------------------------------------------------- media manifest (WP 2.4)

/** Product images to attach on Apply, as a table: paste rows, upload files or a ZIP. */
export function MediaDialog({ media, readOnly, upload, onChange, onClose }) {
  const [rows, setRows] = useState(() => (media.rows.length ? media.rows : [blankRow()]));
  const [zip, setZip] = useState(media.zip || '');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const problems = rowProblems(rows.filter(row => Object.keys(cleanRows([row])[0] || {}).length));
  const edit = (i, key, value) => setRows(rows.map((row, at) => (at === i ? { ...row, [key]: value } : row)));
  async function send(file, target) {
    setBusy(`Uploading ${file.name}…`);
    setError('');
    try {
      const staged = await upload(file);
      if (target === 'zip') setZip(staged.file_url);
      else setRows(current => current.map((row, at) => (at === target ? { ...row, file_url_or_zip_path: staged.file_url } : row)));
    } catch (failure) { setError(failure.message); } finally { setBusy(''); }
  }
  const finish = () => { onChange({ rows: cleanRows(rows), zip: zip.trim() || null }); onClose(); };
  return <Dialog title="Product images" busy={Boolean(busy)} onClose={onClose}
    tools={!readOnly && <>
      <button type="button" onClick={() => setRows([...rows, blankRow()])}>+ Row</button>
      <label className="file-button">Upload a ZIP<input type="file" accept=".zip,application/zip" onChange={event => event.target.files[0] && send(event.target.files[0], 'zip')} /></label>
      {zip && <span className="small">ZIP: <code>{zip.split('/').pop()}</code> <button type="button" className="link" onClick={() => setZip('')}>remove</button></span>}
      <span className="muted small">Paste rows from a spreadsheet into the table (columns as shown, or with a header row).</span>
    </>}
    footer={<>
      <span className="muted small">{busy || `${plural(cleanRows(rows).length, 'image')}. They are checked with the changeset and attached on Apply, together with the records.`}</span>
      <span className="grid-tools-gap" />
      {!readOnly && <button type="button" className="primary" disabled={Boolean(busy) || cleanRows(rows).length > MAX_ROWS} onClick={finish}>Done</button>}
    </>}>
    {error && <p className="msg-error" role="alert">{error}</p>}
    <table className="pick-table media-table" onPaste={event => {
      if (readOnly) return;
      const text = event.clipboardData.getData('text/plain');
      if (!text.includes('\t') && !text.includes('\n')) return;
      event.preventDefault();
      const pasted = rowsFromText(text);
      if (pasted.length) setRows([...rows.filter(row => Object.keys(cleanRows([row])[0] || {}).length), ...pasted]);
    }}>
      <thead><tr>{COLUMNS.map(column => <th key={column.key}>{column.label}</th>)}<th /></tr></thead>
      <tbody>{rows.map((row, i) => <tr key={i} className={problems.has(i) ? 'has-error' : ''} title={problems.get(i)?.join('\n')}>
        {COLUMNS.map(column => <td key={column.key}>
          {column.key === 'role' ? <select aria-label={`Role, row ${i + 1}`} disabled={readOnly} value={row.role || ''} onChange={event => edit(i, 'role', event.target.value)}>
            {ROLES.map(role => <option key={role} value={role}>{role}</option>)}</select>
            : column.key === 'is_primary' || column.key === 'replace'
              ? <input type="checkbox" aria-label={`${column.label}, row ${i + 1}`} disabled={readOnly} checked={['1', 'true', 'yes', 1, true].includes(row[column.key])}
                onChange={event => edit(i, column.key, event.target.checked ? '1' : '')} />
              : <span className="cell-with-button"><input type="text" aria-label={`${column.label}, row ${i + 1}`} disabled={readOnly} value={row[column.key] ?? ''}
                onChange={event => edit(i, column.key, event.target.value)} />
                {column.key === 'file_url_or_zip_path' && !readOnly && <label className="file-button icon" title="Upload a file">⇪<input type="file" accept="image/*"
                  onChange={event => event.target.files[0] && send(event.target.files[0], i)} /></label>}</span>}
        </td>)}
        <td>{!readOnly && <button type="button" className="icon" aria-label={`Remove image row ${i + 1}`} onClick={() => setRows(rows.filter((_, at) => at !== i))}>×</button>}</td>
      </tr>)}</tbody>
    </table>
  </Dialog>;
}

// ---------------------------------------------------------------- files and old drafts (WP 2.6)

function download(win, name, text) {
  const url = win.URL.createObjectURL(new Blob([text], { type: 'application/yaml' }));
  const link = win.document.createElement('a');
  link.href = url;
  link.download = name;
  win.document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => win.URL.revokeObjectURL(url), 1000);
}

/** Export the changeset as YAML, import a changeset or catalog file, and bring in old builder drafts. */
export function FilesDialog({ win, title, ops, media, authorable, api, onImport, onClose }) {
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  const [done, setDone] = useState('');
  const storage = (() => { try { return win.localStorage; } catch { return null; } })();
  const old = useMemo(() => files.oldWork(storage), [storage]);
  const [picked, setPicked] = useState(() => new Set([...old.drafts.map(draft => draft.id), ...old.starters.map((_, i) => `starter:${i}`), ...old.recipes.map((_, i) => `rows:${i}`)]));
  async function read(file) {
    setError('');
    try {
      const text = await file.text();
      const doc = /\.json$/i.test(file.name) ? JSON.parse(text) : parseYaml(text);
      onImport(files.importDoc(doc, authorable));
    } catch (failure) { setError(`${file.name}: ${failure.message}`); }
  }
  async function bringOld() {
    setBusy('Importing…');
    setError('');
    try {
      let recipes = 0;
      for (const [i, starter] of old.starters.entries()) if (picked.has(`starter:${i}`)) { await api.saveRecipe(files.starterRecipe(starter)); recipes += 1; }
      for (const [i, recipe] of old.recipes.entries()) if (picked.has(`rows:${i}`)) { await api.saveRecipe(files.rowsRecipe(recipe)); recipes += 1; }
      const drafts = old.drafts.filter(draft => picked.has(draft.id));
      files.markImported(storage);
      const ops = [];
      const skipped = [];
      for (const draft of drafts) {
        const result = files.catalogOps(draft.catalog.records, authorable);
        ops.push(...result.ops);
        skipped.push(...result.skipped);
      }
      setDone(`Saved ${plural(recipes, 'recipe')}.${drafts.length ? ` Added ${plural(ops.length, 'record')} from ${plural(drafts.length, 'draft')}.` : ''}`);
      if (ops.length) onImport({ kind: 'catalog', title: drafts.length === 1 ? drafts[0].label : 'Catalog Builder drafts', ops: ops.map((op, i) => ({ ...op, id: `r${i + 1}` })), media: null, skipped });
    } catch (failure) { setError(failure.message); } finally { setBusy(''); }
  }
  const togglePick = id => setPicked(previous => { const next = new Set(previous); if (next.has(id)) next.delete(id); else next.add(id); return next; });
  const hasOld = old.drafts.length || old.starters.length || old.recipes.length;
  return <Dialog title="Files" busy={Boolean(busy)} onClose={onClose}>
    {error && <p className="msg-error" role="alert">{error}</p>}
    {done && <p className="msg-ok" role="status">{done}</p>}
    <section>
      <h3>Export</h3>
      <p className="muted">Download this changeset as a YAML file, to keep, review or send. Importing it later recreates the same changes.</p>
      <button type="button" disabled={!ops.length && !media?.rows?.length} onClick={() => download(win, files.fileName(title), stringifyYaml(files.exportDoc({ title, ops, media })))}>Download YAML</button>
    </section>
    <section>
      <h3>Import</h3>
      <p className="muted">A Studio changeset file, or a Catalog Builder catalog (YAML or JSON): its records become new records in a new changeset.</p>
      <label className="file-button">Choose a file<input type="file" accept=".yaml,.yml,.json" onChange={event => event.target.files[0] && read(event.target.files[0])} /></label>
    </section>
    {hasOld ? <section>
      <h3>From the old Catalog Builder in this browser</h3>
      <p className="muted">Drafts become a new changeset; saved starters and row recipes become your recipes. This browser forgets the offer once you import.</p>
      <ul className="pick-list">
        {old.drafts.map(draft => <li key={draft.id}><label className="check"><input type="checkbox" checked={picked.has(draft.id)} onChange={() => togglePick(draft.id)} /> {draft.label} <span className="muted">{plural(draft.count, 'record')}</span></label></li>)}
        {old.starters.map((starter, i) => <li key={`s${i}`}><label className="check"><input type="checkbox" checked={picked.has(`starter:${i}`)} onChange={() => togglePick(`starter:${i}`)} /> Starter: {starter.label} <span className="muted">{plural(starter.count, 'record')}</span></label></li>)}
        {old.recipes.map((recipe, i) => <li key={`r${i}`}><label className="check"><input type="checkbox" checked={picked.has(`rows:${i}`)} onChange={() => togglePick(`rows:${i}`)} /> Row recipe: {recipe.name} <span className="muted">{short(recipe.doctype || '')}</span></label></li>)}
      </ul>
      <button type="button" className="primary" disabled={Boolean(busy) || !picked.size} onClick={bringOld}>{busy || 'Import selected'}</button>
    </section> : null}
  </Dialog>;
}
