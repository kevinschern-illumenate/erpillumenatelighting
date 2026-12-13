// Retire family (speed PDR LC1) and Change status (LC3). Loaded on first use.
import { useEffect, useMemo, useState } from 'react';
import { Dialog } from './Dialog.jsx';
import { label as entryLabel } from './changeset-model.js';
import { PRODUCT, familyCode, lifecycleFields, retireAction, retireRoots, statusEdits } from './lifecycle-model.js';

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const isTemplate = doctype => doctype.endsWith('-Template');
// Relationship rows and Webflow Products go with the family; other records that link to it are offered, unticked.
const DEFAULT_ON = group => group.root || group.doctype.startsWith('ilL-Rel-') || group.doctype === PRODUCT;

/**
 * Retire family (LC1): the template (or the templates of a Webflow Product), the records that link to
 * it (driver, endcap and mounting rows, its Webflow Product) and, optionally, Items by code. Each
 * group can be left out. Quotations, orders and configured fixtures that use them are listed,
 * read-only. Nothing is deleted: Product Status becomes Discontinued, the rest is deactivated.
 */
export function RetireDialog({ api, entry, schema, ensureSchema, manager = false, onRetire, onClose }) {
  const roots = useMemo(() => retireRoots(entry.doctype, entry.values, entry.name, schema), [entry, schema]);
  const [groups, setGroups] = useState(null);
  const [error, setError] = useState('');
  const [off, setOff] = useState(() => new Set());
  const [pattern, setPattern] = useState(() => familyCode(roots[0]?.name || entry.name));
  const [withItems, setWithItems] = useState(false);
  const [impact, setImpact] = useState(null);
  const [rename, setRename] = useState(false);
  const [current, setCurrent] = useState(schema);

  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const byType = new Map();
        for (const root of roots) {
          if (!byType.has(root.doctype)) byType.set(root.doctype, []);
          byType.get(root.doctype).push(root.name);
        }
        const found = [...byType].map(([doctype, names]) => ({ doctype, label: 'the family', names, root: true }));
        if (entry.doctype === PRODUCT) found.push({ doctype: PRODUCT, label: 'this product', names: [entry.name], root: true });
        for (const [doctype, names] of byType) {
          for (const row of await api.related(doctype, names)) found.push({ doctype: row.doctype, label: row.label, names: row.names, more: row.more });
        }
        const loaded = await ensureSchema([...new Set(found.map(row => row.doctype))]);
        // One line per DocType; only records a retire changes.
        const merged = new Map();
        for (const row of found) {
          if (!loaded.doctypes[row.doctype]) continue;
          const action = retireAction(row.doctype, loaded, {});
          if (!action.edits.length && !action.deactivate && !isTemplate(row.doctype)) continue;
          const key = `${row.doctype}${row.root ? '\nroot' : ''}`;
          const item = merged.get(key) || { key, doctype: row.doctype, root: Boolean(row.root), labels: new Set(), names: new Set(), more: false };
          item.labels.add(row.label);
          row.names.forEach(name => item.names.add(name));
          item.more ||= Boolean(row.more);
          merged.set(key, item);
        }
        const rootNames = new Set(found.filter(row => row.root).flatMap(row => row.names.map(name => `${row.doctype}\n${name}`)));
        for (const item of merged.values()) if (!item.root) for (const name of [...item.names]) if (rootNames.has(`${item.doctype}\n${name}`)) item.names.delete(name);
        for (const [key, item] of merged) if (!item.names.size) merged.delete(key);
        if (!live) return;
        setCurrent(loaded);
        setGroups([...merged.values()].map(item => ({ ...item, labels: [...item.labels].join(', '), names: [...item.names] })));
        setOff(new Set([...merged.values()].filter(group => !DEFAULT_ON(group)).map(group => group.key)));
      } catch (failure) { if (live) setError(failure.message); }
    })();
    return () => { live = false; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const templates = roots.map(root => root.name);
  useEffect(() => {
    let live = true;
    setImpact(null);
    const timer = setTimeout(() => {
      api.retireImpact({ templates, itemPattern: withItems ? pattern.trim() : '' })
        .then(result => live && setImpact(result), failure => live && setImpact({ error: failure.message, items: [], uses: [] }));
    }, 300);
    return () => { live = false; clearTimeout(timer); };
  }, [withItems, pattern]); // eslint-disable-line react-hooks/exhaustive-deps

  const chosen = (groups || []).filter(group => !off.has(group.key));
  const items = withItems && impact && !impact.error ? impact.items : [];
  const records = [...chosen.flatMap(group => group.names.map(name => ({ doctype: group.doctype, name }))), ...items.map(name => ({ doctype: 'Item', name }))];
  const canRename = manager && roots.some(root => current.doctypes[root.doctype]?.allow_rename);
  const toggle = key => setOff(previous => { const next = new Set(previous); if (next.has(key)) next.delete(key); else next.add(key); return next; });

  return <Dialog title={`Retire ${roots.length === 1 ? roots[0].name : plural(roots.length, 'template')}`} wide={false} onClose={onClose}
    footer={<>
      <span className="muted small">{groups ? `${plural(records.length, 'record')} to retire` : 'Finding the family…'}</span>
      <button type="button" onClick={onClose}>Cancel</button>
      <button type="button" className="primary" disabled={!groups || !records.length || (withItems && !impact)}
        onClick={() => onRetire({ records, rename: canRename && rename, label: roots.map(root => root.name).join(', ') })}>Add to the changeset</button>
    </>}>
    {!roots.length && <p className="msg-error">This product names no template to retire.</p>}
    <p className="muted small">Templates become Discontinued (Is Active follows). Their rows and Webflow Products are deactivated. Nothing is deleted, and Revert undoes it.</p>
    {error && <p className="msg-error">{error}</p>}
    {!groups && !error && <p className="muted">Finding what links to {templates.join(', ')}…</p>}
    {groups && <ul className="retire-list" aria-label="Records to retire">{groups.map(group => <li key={group.key}>
      <label><input type="checkbox" checked={!off.has(group.key)} onChange={() => toggle(group.key)} />{' '}
        <b>{group.names.length}{group.more ? '+' : ''}</b> {group.doctype}</label> <span className="muted small">via {group.labels}</span></li>)}</ul>}
    <fieldset className="choice">
      <legend>Items</legend>
      <label><input type="checkbox" checked={withItems} onChange={event => setWithItems(event.target.checked)} /> Also turn off the enabled Items whose code contains</label>
      <input aria-label="Item code contains" value={pattern} disabled={!withItems} onChange={event => setPattern(event.target.value)} />
      {withItems && impact && !impact.error && <span className="muted small"> {plural(impact.items.length, 'Item')}{impact.more_items ? ' (the first 1,000)' : ''}</span>}
    </fieldset>
    {canRename && <label className="grid-toggle"><input type="checkbox" checked={rename} onChange={event => setRename(event.target.checked)} />
      {' '}Also rename the templates to zzz_… (sorts them last; slower, since every link follows)</label>}
    <div className="retire-impact" aria-label="Still in use">
      <strong>Still in use</strong>
      {!impact ? <p className="muted small">Checking quotations, orders and configured fixtures…</p>
        : impact.error ? <p className="msg-error">{impact.error}</p>
          : impact.uses.length ? <ul>{impact.uses.map(row => <li key={row.doctype}>{row.count}{row.more ? '+' : ''} {row.doctype}
            <span className="muted small"> ({row.names.slice(0, 5).join(', ')}{row.count > 5 ? '…' : ''})</span></li>)}</ul>
            : <p className="muted small">No open quotation, sales order or configured fixture uses them.</p>}
      <p className="muted small">These documents are not changed. Retired records can't be quoted again.</p>
    </div>
  </Dialog>;
}

/**
 * Change status (LC3): a lifecycle field (Product Status, Webflow Status, Active) on the chosen
 * rows, with the moves the field's rules don't allow left out and explained.
 */
export function StatusDialog({ doctype, keys, entries, schema, onApply, onClose }) {
  const fields = useMemo(() => lifecycleFields(doctype, schema), [doctype, schema]);
  const chosen = useMemo(() => keys.map(key => entries.find(entry => entry.key === key)).filter(Boolean), [keys, entries]);
  const [field, setField] = useState(fields[0]?.key || '');
  const target = fields.find(item => item.key === field);
  const [to, setTo] = useState(target?.options[0] || '');
  const plan = useMemo(() => statusEdits(doctype, chosen, field, to, schema), [doctype, chosen, field, to, schema]);
  const changes = plan.edits.length + plan.deactivate.length + plan.reactivate.length;
  const name = key => { const entry = chosen.find(item => item.key === key); return entry ? entryLabel(entry, schema) : key; };
  return <Dialog title={`Change status of ${plural(chosen.length, 'row')}`} wide={false} onClose={onClose}
    footer={<>
      <span className="muted small">{plural(changes, 'change')}{plan.same ? `; ${plan.same} already ${to}` : ''}{plan.skipped.length ? `; ${plan.skipped.length} left out` : ''}</span>
      <button type="button" onClick={onClose}>Cancel</button>
      <button type="button" className="primary" disabled={!changes} onClick={() => onApply(plan, `${target?.label || field} → ${to}`)}>Change {plural(changes, 'row')}</button>
    </>}>
    {!fields.length ? <p className="muted">{doctype} has no status field to change.</p> : <>
      <label className="stack">Field <select aria-label="Status field" value={field} onChange={event => {
        const next = fields.find(item => item.key === event.target.value);
        setField(event.target.value); setTo(next?.options[0] || '');
      }}>{fields.map(item => <option key={item.key} value={item.key}>{item.label}</option>)}</select></label>
      <label className="stack">New value <select aria-label="New status" value={to} onChange={event => setTo(event.target.value)}>
        {(target?.options || []).map(option => <option key={option} value={option}>{option}</option>)}</select></label>
      {field === 'product_status' && <p className="muted small">Is Active follows Product Status when the template is saved.</p>}
      {plan.skipped.length > 0 && <ul className="messages">{plan.skipped.map(item => <li key={item.key} className="msg-warning">{name(item.key)}: {item.reason}</li>)}</ul>}
    </>}
  </Dialog>;
}
