import { Fragment, memo, useEffect, useRef, useState } from 'react';
import { FieldInput, shown } from './FieldInput.jsx';
import { missingLink } from './findings-model.js';
import { TABLE_TYPES } from './grid-model.js';
import { changedFields, label as entryLabel, setValue, status } from './changeset-model.js';
import { deactivateField, deskUrl, doctypeOf, editableField, naming, plainText } from './schema-model.js';
import { AlsoEdited } from './Power.jsx';
import { Menu } from './Layout.jsx';
import { conditionMet } from './depends-model.js';
import { chipCounts, CHIPS, fieldMatches, groupSections, isShort, sectionOf } from './inspector-model.js';
import { SheetTable } from './SheetTable.jsx';
import { CALCULATED_TABLES, calculatedRow } from './cells-model.js';
import { copyTable, pickableLinks, sheetColumns } from './sheet-model.js';
import { SIBLING_FIELDS, siblingHints } from './compare-model.js';

const TEXT_TYPES = new Set(['Small Text', 'Text', 'Long Text', 'Text Editor', 'Markdown Editor']);
const STATUS_TEXT = { new: 'New record', modified: 'Modified', deactivating: 'Will be deactivated', renamed: 'Will be renamed', existing: 'Unchanged' };

/** Rename an existing record (System Managers, D6): ERPNext rewrites every link to it on Apply. */
function Rename({ entry, onRename }) {
  const [draft, setDraft] = useState(null);
  if (draft === null) {
    return <p className="muted small">{entry.rename ? <>Will be renamed to <b>{entry.rename}</b>. <button type="button" className="link" onClick={() => onRename(entry.key, '')}>Keep the old name</button></>
      : <button type="button" className="link" onClick={() => setDraft(entry.name)}>Rename…</button>}</p>;
  }
  const done = () => { onRename(entry.key, draft); setDraft(null); };
  return <div className="bulk-row">
    <input aria-label="New name" value={draft} autoFocus onChange={event => setDraft(event.target.value)} onKeyDown={event => { if (event.key === 'Enter') done(); if (event.key === 'Escape') setDraft(null); }} />
    <button type="button" className="primary" disabled={!draft.trim() || draft.trim() === entry.name} onClick={done}>Rename</button>
    <button type="button" onClick={() => setDraft(null)}>Cancel</button>
    <span className="muted small">Every link to {entry.name} follows the new name when you apply.</span>
  </div>;
}

function Messages({ items, onAddMissing, doctypes }) {
  if (!items?.length) return null;
  return <ul className="messages">{items.map((item, i) => {
    const missing = onAddMissing ? missingLink(item.message, doctypes) : null;
    return <li key={i} className={`msg-${item.level}`}>
      {item.path && item.path.includes('[') ? <code>{item.path}</code> : null} {item.message}
      {missing && <> <button type="button" onClick={() => onAddMissing(missing)}>+ Add {missing.doctype} {missing.name}</button></>}</li>;
  })}</ul>;
}

/**
 * A child table as a small editable grid: rows keep their ERPNext `name`, so edits update in place.
 * Memoized: typing in another field (or a save) does not redraw every input of a large table.
 * `onChange` is a fresh closure each render and `issues` a fresh list, so they are compared by
 * `record` and by content instead.
 */
const ChildTable = memo(function ChildTable({ record, field, rows, schema, readOnly, onChange, issues, highlight, onTool, doctypes }) {
  const child = doctypeOf(schema, field.options);
  const ref = useRef(null);
  useEffect(() => { if (highlight) ref.current?.scrollIntoView({ block: 'nearest' }); }, [highlight]);
  if (!child) return <p className="muted">The {field.options} table is not in the schema.</p>;
  // J1: a table the controller fills is shown, not edited; calculated rows are greyed and kept.
  const calculated = CALCULATED_TABLES[field.fieldname] || '';
  const lockRow = child.fields.some(item => item.fieldname === 'is_calculated') ? calculatedRow : null;
  const anyLocked = lockRow && Array.isArray(rows) && rows.some(row => lockRow(row));
  const cols = sheetColumns(child.fields.filter(item => !item.hidden && !TABLE_TYPES.has(item.fieldtype)))
    .map(column => ({ ...column, readOnly: column.readOnly || column.key === 'is_calculated' || !editableField(child.fields.find(item => item.fieldname === column.key)) }));
  const messages = issues || [];
  // Findings name child cells as table[i].field.
  const cells = messages.map(message => /\[(\d+)\]\.(.+)$/.exec(message.path || ''))
    .map((match, i) => (match ? { index: Number(match[1]), field: match[2], message: messages[i].message } : null)).filter(Boolean);
  const links = pickableLinks(child.fields).filter(link => !doctypes || doctypes.includes(link.options));
  const tools = onTool && !readOnly && !calculated ? <>
    <button type="button" onClick={() => onTool('copy', record, field.fieldname)}>Copy from…</button>
    {links.length > 0 && <button type="button" onClick={() => onTool('pick', record, field.fieldname)}>Pick {links[0].label || links[0].fieldname} rows…</button>}
  </> : null;
  return <div className={`child-table${highlight ? ' is-highlighted' : ''}`} ref={ref}>
    {calculated && <p className="muted small calc-note">{calculated}</p>}
    {anyLocked && !readOnly && <p className="muted small calc-note">Grey rows are calculated and rebuilt when the template is saved; add a row to override one.</p>}
    <SheetTable rows={rows} cols={cols} readOnly={readOnly || Boolean(calculated)} onChange={onChange} issues={cells} label={field.label || field.fieldname} tools={tools} locked={lockRow} layoutKey={field.options} />
    <Messages items={messages.filter(message => !/\[\d+\]\./.test(message.path || ''))} />
  </div>;
}, (before, after) => before.record === after.record && before.field === after.field && before.rows === after.rows
  && before.schema === after.schema && before.readOnly === after.readOnly && before.highlight === after.highlight && before.onTool === after.onTool && before.doctypes === after.doctypes
  && JSON.stringify(before.issues) === JSON.stringify(after.issues));

function Conflict({ field, conflict, onResolve, readOnly }) {
  return <div className="conflict" role="alert">
    <strong>Changed in ERPNext since you opened it.</strong>
    <div className="conflict-choices">
      <div><span className="muted">ERPNext now</span><code>{shown(conflict.theirs) || '(empty)'}</code>
        {!readOnly && <button type="button" onClick={() => onResolve(field, 'theirs', conflict.theirs)}>Use ERPNext's value</button>}</div>
      <div><span className="muted">Yours</span><code>{shown(conflict.mine) || '(empty)'}</code>
        {!readOnly && <button type="button" className="primary" onClick={() => onResolve(field, 'mine', conflict.theirs)}>Keep mine</button>}</div>
    </div>
  </div>;
}

function UsedBy({ api, doctype, name, onOpen }) {
  const [state, setState] = useState({ phase: 'idle' });
  useEffect(() => { setState({ phase: 'idle' }); }, [doctype, name]);
  const load = () => {
    setState({ phase: 'loading' });
    api.references(doctype, name).then(rows => setState({ phase: 'done', rows }), error => setState({ phase: 'error', message: error.message }));
  };
  if (state.phase === 'idle') return <button type="button" onClick={load}>Find what uses this record</button>;
  if (state.phase === 'loading') return <p className="muted">Looking…</p>;
  if (state.phase === 'error') return <p className="msg-error">{state.message}</p>;
  if (!state.rows.length) return <p className="muted">No catalog record links to {name}.</p>;
  return <ul className="refs">{state.rows.map(row => <li key={`${row.doctype}.${row.label}`}>
    <span><strong>{row.count}{row.more ? '+' : ''}</strong> {row.doctype} <span className="muted">via {row.label}</span></span>
    <span className="ref-names">{row.names.map(other => <button type="button" className="link" key={other} onClick={() => onOpen(row.doctype, [other])}>{other}</button>)}
      {row.count > row.names.length && <button type="button" className="link" onClick={() => onOpen(row.doctype, row.names)}>open these</button>}</span>
  </li>)}</ul>;
}

// Siblings found per DocType and family value, so stepping through a family asks once (CM3).
const siblingCache = new Map();

/**
 * Sibling hints (CM3): a template whose table is empty while most templates of its profile family
 * have rows says so, and offers to copy the rows from the sibling with the most.
 */
function SiblingHints({ api, entry, schema, onEdit }) {
  const field = SIBLING_FIELDS[entry.doctype];
  const family = field ? entry.values?.[field] : '';
  const emptyTables = (doctypeOf(schema, entry.doctype)?.fields || []).some(item => TABLE_TYPES.has(item.fieldtype) && editableField(item)
    && !(entry.values?.[item.fieldname] || []).length);
  const cacheKey = `${entry.doctype}|${family}`;
  const [siblings, setSiblings] = useState(() => siblingCache.get(cacheKey) || null);
  useEffect(() => {
    if (!family || !emptyTables || !api?.loadWhere) { setSiblings(null); return undefined; }
    if (siblingCache.has(cacheKey)) { setSiblings(siblingCache.get(cacheKey)); return undefined; }
    let live = true;
    api.loadWhere(entry.doctype, [[field, '=', family]]).then(result => {
      const found = (result.records || []).filter(row => !row.error).map(row => ({ name: row.name, values: row.record }));
      siblingCache.set(cacheKey, found);
      if (live) setSiblings(found);
    }, () => live && setSiblings(null));
    return () => { live = false; };
  }, [cacheKey, emptyTables]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!siblings || !family) return null;
  const others = siblings.filter(row => row.name !== entry.name);
  const hints = siblingHints(entry.doctype, entry.values, others, schema);
  if (!hints.length) return null;
  return <div className="sibling-hint" role="note" aria-label="Sibling hints">{hints.map(hint => <p key={hint.table}>
    <b>{hint.label}</b> is empty, but {hint.having === hint.of ? `all ${hint.of}` : `${hint.having} of ${hint.of}`} other {family} templates have rows.{' '}
    <button type="button" onClick={() => onEdit([{ key: entry.key, field: hint.table,
      value: copyTable(others.find(row => row.name === hint.from).values[hint.table], [], 'replace') }], { label: `Copy ${hint.label} from ${hint.from}` })}>
      Copy from {hint.from} ({hint.rows} rows)</button></p>)}</div>;
}

/**
 * The selected record as a form, with every field and its description, change markers, conflicts,
 * child tables, and the records it links to and is used by.
 */
/**
 * The selected record, field by field (tablet PDR 4.3): fields grouped by their Desk sections
 * (collapsible, remembered per DocType), a find-a-field box, filter chips, a jump menu, fields hidden
 * by their `depends_on` condition (TD4) and two columns of short fields when the panel is wide.
 * In the medium and narrow layouts the header is compact and the record actions sit in a ⋯ menu.
 */
export default function Inspector({ entry, schema, findings, readOnly, api, focus, authorable, doctypes = [], onEdit, onRevertField, onRevertRecord, onDeactivate, onRemove, onReload, onResolve, onOpen, onAddMissing, onFamily = null, onLongText = null, onRename = null, alsoEdited = null, onTableTool = null, onSets = null, drift = null,
  mode = 'wide', wide = false, onBack = null, onStep = null, stepAt = -1, stepTotal = 0, prefs = null, onPrefs = null }) {
  const [showHidden, setShowHidden] = useState(false);
  const [needle, setNeedle] = useState('');
  const [opened, setOpened] = useState(() => new Set());
  const scroller = useRef(null);
  const meta = entry ? doctypeOf(schema, entry.doctype) : null;
  const doctype = entry?.doctype;

  // Sections holding a problem, or the field the review pointed at, open by themselves.
  useEffect(() => {
    if (!meta) return;
    const keys = new Set();
    for (const field of meta.fields) {
      if (findings?.cells?.get(field.fieldname)?.length || findings?.conflicts?.[field.fieldname] || field.fieldname === focus) keys.add(sectionOf(field));
    }
    setOpened(keys);
    if (focus && entry) win().requestAnimationFrame(() => document.getElementById(`fw-${entry.key}-${focus}`)?.scrollIntoView({ block: 'nearest' }));
  }, [entry?.key, focus, meta]); // eslint-disable-line react-hooks/exhaustive-deps

  const nav = <>
    {onBack && <button type="button" className="back-button" onClick={onBack}>‹ Grid</button>}
  </>;
  if (!entry) {
    return <aside className="inspector is-empty" aria-label="Inspector">{nav}
      <p className="muted">{onBack ? 'Pick a row in the grid' : 'Select a row'} to see all of its fields, what it links to and what uses it.</p></aside>;
  }
  if (!meta || !entry.values) return <aside className="inspector" aria-label="Inspector">{nav}<p className="muted">Loading {entry.doctype}…</p></aside>;
  const compact = mode !== 'wide';
  const kind = status(entry);
  const changed = new Set(changedFields(entry));
  const off = deactivateField(entry.doctype, schema);
  const rule = naming(entry.doctype, schema);
  const conflicts = findings?.conflicts || {};
  const problems = new Set([...(findings?.cells?.keys() || []), ...Object.keys(conflicts)]);
  const facts = { changed, problems };
  const chip = prefs?.filters?.[doctype] || 'all';
  const collapsed = new Set(prefs?.sections?.[doctype] || []);
  // Hidden: Desk-hidden fields and fields whose condition is false, unless they hold a change or a problem.
  const kept = field => changed.has(field.fieldname) || problems.has(field.fieldname);
  const visible = field => (!field.hidden && conditionMet(field, entry.values)) || kept(field);
  const fields = meta.fields.filter(field => showHidden || visible(field));
  const hiddenCount = meta.fields.length - meta.fields.filter(visible).length;
  const lowered = needle.trim().toLowerCase();
  const filtering = chip !== 'all' || Boolean(lowered);
  const matching = fields.filter(field => fieldMatches(field, { chip, needle: lowered, values: entry.values, facts }));
  const sections = groupSections(fields);
  const headed = sections.length > 1;
  const sectionIndex = new Map(sections.map((group, i) => [group.key, i]));
  const counts = chipCounts(fields, entry.values, facts);
  const links = meta.fields.filter(field => field.fieldtype === 'Link' && entry.values[field.fieldname]);
  const editField = (field, value) => onEdit([{ key: entry.key, field, value }], { label: `Edit ${field}`, coalesce: `${entry.key}.${field}` });
  const locked = field => readOnly || !editableField(field) || (entry.kind === 'existing' && rule.kind === 'field' && rule.field === field.fieldname);
  const setChip = next => onPrefs?.(previous => ({ ...previous, filters: { ...previous.filters, [doctype]: next } }));
  const setCollapsed = (key, on) => onPrefs?.(previous => {
    const list = (previous.sections[doctype] || []).filter(item => item !== key);
    return { ...previous, sections: { ...previous.sections, [doctype]: on ? [...list, key] : list } };
  });
  const toggleSection = (key, open) => {
    setCollapsed(key, open);
    setOpened(previous => { const next = new Set(previous); next.delete(key); return next; });
  };
  const jump = key => {
    setNeedle('');
    if (chip !== 'all') setChip('all');
    if (collapsed.has(key)) setCollapsed(key, false);
    setOpened(previous => new Set(previous).add(key));
    win().setTimeout(() => {
      const box = scroller.current;
      const target = document.getElementById(`sec-${entry.key}-${sectionIndex.get(key)}`);
      if (!box || !target) return;
      const head = box.querySelector('.inspector-head');
      box.scrollTop += target.getBoundingClientRect().top - box.getBoundingClientRect().top - (head?.offsetHeight || 0);
    }, 30);
  };

  const actions = [
    onFamily && <button key="family" type="button" onClick={() => onFamily('open')} title="Open the template or product with its specs, Items, maps and attributes">Open family</button>,
    onFamily && <button key="clone" type="button" onClick={() => onFamily('clone')} title="Copy the whole family under new names, as new records">Clone family…</button>,
    onFamily && <button key="recipe" type="button" onClick={() => onFamily('recipe')} title="Save this family as a recipe to start new products from">Save family as a recipe…</button>,
    onFamily && !readOnly && <button key="retire" type="button" onClick={() => onFamily('retire')} title="Discontinue the template and deactivate its rows, Webflow Product and, if you choose, its Items">Retire family…</button>,
    onSets && !readOnly && <button key="apply-set" type="button" onClick={() => onSets('apply', entry.key)} title="Add a standard set of rows (a driver list, an endcap pattern…) to this record">Apply a set…</button>,
    onSets && <button key="save-set" type="button" onClick={() => onSets('save', entry.key)} title="Save this record's rows as a set to apply to other records">Save rows as a set…</button>,
    entry.kind === 'existing' && !readOnly && <button key="reload" type="button" onClick={() => onReload(entry.key)} title="Load the latest version from ERPNext and keep your edits on top">Reload from ERPNext</button>,
    kind !== 'existing' && kind !== 'new' && !readOnly && <button key="revert" type="button" onClick={() => onRevertRecord(entry.key)}>Revert all changes</button>,
    entry.kind === 'existing' && off && !readOnly && <button key="deactivate" type="button" onClick={() => onDeactivate(entry.key, !entry.deactivate)}>
      {entry.deactivate ? 'Keep active' : 'Deactivate'}</button>,
    !readOnly && <button key="close" type="button" onClick={() => onRemove(entry.key)}>{entry.kind === 'new' ? 'Delete this new row' : kind === 'existing' ? 'Close' : 'Discard changes and close'}</button>,
  ].filter(Boolean);
  const desk = entry.kind === 'existing' && <a href={deskUrl(entry.doctype, entry.name)} target="_blank" rel="noreferrer">Open in Desk ↗</a>;

  const renderField = field => {
    const value = entry.values[field.fieldname];
    const isTable = TABLE_TYPES.has(field.fieldtype);
    const isChanged = changed.has(field.fieldname);
    const conflict = conflicts[field.fieldname];
    const cell = findings?.cells.get(field.fieldname) || [];
    const hidden = field.hidden || !conditionMet(field, entry.values);
    const short = wide && isShort(field) && !conflict;
    return <div key={field.fieldname} id={`fw-${entry.key}-${field.fieldname}`}
      className={`field${short ? ' field-short' : ''}${field.fieldtype === 'Check' ? ' field-check' : ''}${isChanged ? ' is-changed' : ''}${conflict ? ' has-conflict' : ''}${hidden ? ' is-hidden' : ''}`}>
      <label htmlFor={`f-${entry.key}-${field.fieldname}`}>{field.label || field.fieldname}{field.reqd ? <span className="reqd">*</span> : null}
        <span className="muted small"> {field.fieldtype}{field.options && field.fieldtype === 'Link' ? ` → ${field.options}` : ''}</span>
        {onLongText && TEXT_TYPES.has(field.fieldtype) && <button type="button" className="icon field-expand" title="Open in a roomy editor"
          aria-label={`Edit ${field.label || field.fieldname} in a larger editor`} onClick={event => { event.preventDefault(); onLongText(entry.key, field.fieldname); }}>⤢</button>}</label>
      {isTable
        ? <ChildTable record={entry.key} field={field} rows={value} schema={schema} readOnly={locked(field)} issues={cell} highlight={focus === field.fieldname} onTool={onTableTool} doctypes={doctypes}
          onChange={rows => onEdit([{ key: entry.key, field: field.fieldname, value: rows }], { label: `Edit ${field.label}` })} />
        : <FieldInput id={`f-${entry.key}-${field.fieldname}`} field={field} value={value} row={entry.values} readOnly={locked(field)}
          onChange={next => editField(field.fieldname, next)} />}
      {field.description && <p className="field-help">{plainText(field.description)}</p>}
      {isChanged && entry.kind === 'existing' && <p className="field-was">
        Was: <code>{isTable ? `${(entry.base?.[field.fieldname] || []).length} rows` : shown(entry.base?.[field.fieldname]) || '(empty)'}</code>
        {!readOnly && <button type="button" className="link" onClick={() => onRevertField(entry.key, field.fieldname)}>Revert</button>}</p>}
      {conflict && <Conflict field={field.fieldname} conflict={conflict} readOnly={readOnly} onResolve={(fieldname, choice, theirs) => onResolve(entry.key, fieldname, choice, theirs)} />}
      {!isTable && <Messages items={cell} doctypes={doctypes} onAddMissing={readOnly ? null : onAddMissing} />}
    </div>;
  };
  const tally = list => {
    const nChanged = list.filter(field => changed.has(field.fieldname)).length;
    const nProblems = list.filter(field => problems.has(field.fieldname)).length;
    return <span className="section-counts">
      {nChanged ? <span className="mark-modified" title={`${nChanged} changed`}>● {nChanged}</span> : null}
      {nProblems ? <span className="mark-error" title={`${nProblems} with problems`}>! {nProblems}</span> : null}
      <span className="muted">{list.length}</span></span>;
  };

  return <aside className={`inspector${compact ? ' is-compact' : ''}`} aria-label="Inspector" ref={scroller}>
    <header className="inspector-head">
      <div className="inspector-nav">
        {nav}
        <span className="muted inspector-doctype">{entry.doctype}</span>
        {onStep && stepTotal > 1 && <span className="stepper">
          <button type="button" className="icon" aria-label="Previous record" title="Previous record (Ctrl/Cmd+↑)" disabled={stepAt <= 0} onClick={() => onStep(-1)}>‹</button>
          <span className="muted small">{stepAt + 1} of {stepTotal}</span>
          <button type="button" className="icon" aria-label="Next record" title="Next record (Ctrl/Cmd+↓)" disabled={stepAt >= stepTotal - 1} onClick={() => onStep(1)}>›</button>
        </span>}
        {compact && actions.length > 0 && <Menu label="⋯" ariaLabel="Record actions" className="record-actions">{actions.map(button => <li key={button.key}>{button}</li>)}</Menu>}
      </div>
      <h2>{entryLabel(entry, schema)}</h2>
      <span className={`chip chip-${kind}`}>{STATUS_TEXT[kind]}</span>
      {compact ? desk && <span className="inspector-desk">{desk}</span>
        : <div className="inspector-actions">{desk}{actions}</div>}
      {entry.kind === 'existing' && !off && !compact && <p className="muted small">This DocType has no Is Active, Disabled or Enabled field, so it can't be deactivated here.</p>}
      <div className="field-tools">
        <input type="search" className="field-find" placeholder="Find a field" aria-label="Find a field" value={needle} onChange={event => setNeedle(event.target.value)} />
        <span className="chips" role="group" aria-label="Show fields">{CHIPS.map(item => <button key={item.key} type="button" aria-pressed={chip === item.key}
          className={`chip-button${chip === item.key ? ' is-active' : ''}${item.key === 'problems' && counts.problems ? ' has-problems' : ''}`} onClick={() => setChip(item.key)}>
          {item.label}{item.key === 'all' ? '' : ` ${counts[item.key]}`}</button>)}</span>
        {headed && <Menu label="Sections ▾" ariaLabel="Jump to a section" className="section-jump">
          {sections.map(group => <li key={group.key}><button type="button" role="menuitem" onClick={() => jump(group.key)}>
            <span>{group.key}</span>{tally(group.fields)}</button></li>)}
        </Menu>}
      </div>
    </header>
    {drift}
    <AlsoEdited items={alsoEdited} />
    <Messages items={findings?.row} doctypes={doctypes} onAddMissing={readOnly ? null : onAddMissing} />
    {!readOnly && SIBLING_FIELDS[entry.doctype] && <SiblingHints key={entry.key} api={api} entry={entry} schema={schema} onEdit={onEdit} />}
    {entry.kind === 'existing' && (onRename && !readOnly ? <Rename entry={entry} onRename={onRename} />
      : rule.kind === 'field' && <p className="muted small">The name comes from {rule.field}{onRename ? '' : '; a System Manager can rename it'}.</p>)}
    <div className={`inspector-fields${wide ? ' is-two-col' : ''}`}>
      {rule.kind === 'prompt' && <div className="field">
        <label>Record name<span className="reqd">*</span></label>
        {entry.kind === 'existing' ? <span className="field-text">{entry.name}</span>
          : <input type="text" value={entry.values.name || ''} aria-label="Record name" disabled={readOnly} onChange={event => editField('name', event.target.value)} />}
        <Messages items={findings?.cells.get('name')} />
      </div>}
      {groupSections(matching).map(group => {
        const body = <div className="section-body">{group.fields.map(renderField)}</div>;
        if (!headed) return <Fragment key={group.key}>{body}</Fragment>;
        const open = filtering || opened.has(group.key) || !collapsed.has(group.key);
        return <section key={group.key} id={`sec-${entry.key}-${sectionIndex.get(group.key)}`} className={`field-section${open ? ' is-open' : ''}`}>
          <h4><button type="button" className="section-toggle" aria-expanded={open} onClick={() => toggleSection(group.key, open)}>
            <span className="caret" aria-hidden="true">{open ? '▾' : '▸'}</span><span className="section-name">{group.key}</span>{tally(group.fields)}</button></h4>
          {open && body}
        </section>;
      })}
      {filtering && !matching.length && <p className="muted">No fields match. <button type="button" className="link" onClick={() => { setNeedle(''); setChip('all'); }}>Show all fields</button></p>}
      <label className="grid-toggle"><input type="checkbox" checked={showHidden} onChange={event => setShowHidden(event.target.checked)} /> Show hidden fields{hiddenCount ? ` (${hiddenCount})` : ''}</label>
    </div>
    <section className="inspector-section">
      <h3>Links to</h3>
      {links.length ? <ul className="refs">{links.map(field => <li key={field.fieldname}>
        <span className="muted">{field.label || field.fieldname}</span>
        {authorable(field.options)
          ? <button type="button" className="link" onClick={() => onOpen(field.options, [String(entry.values[field.fieldname])])}>{shown(entry.values[field.fieldname])}</button>
          : <span>{shown(entry.values[field.fieldname])}</span>}
      </li>)}</ul> : <p className="muted">No links set.</p>}
    </section>
    {entry.kind === 'existing' && <section className="inspector-section">
      <h3>Used by</h3>
      <UsedBy api={api} doctype={entry.doctype} name={entry.name} onOpen={onOpen} />
    </section>}
    {Object.keys(conflicts).filter(field => !meta.fields.some(item => item.fieldname === field)).map(field =>
      <Conflict key={field} field={field} conflict={conflicts[field]} readOnly={readOnly} onResolve={(fieldname, choice, theirs) => onResolve(entry.key, fieldname, choice, theirs)} />)}
  </aside>;
}

const win = () => window;
