import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { parse, stringify } from 'yaml';
import schema, { isStaleSchemaIssue, parentTypes, schemaStatus } from './schema.js';
import examples from './catalog-examples.json';
import starterLibrary from './catalog-starters.json';
import ImportResults, { ApiError } from './ImportResults.jsx';
import ImportHistory from './ImportHistory.jsx';
import ConfirmDialog from './ConfirmDialog.jsx';
import FindReplaceDialog from './FindReplaceDialog.jsx';
import CloneFamilyDialog from './CloneFamilyDialog.jsx';
import GenerateRowsDialog from './GenerateRowsDialog.jsx';
import NewProductDialog, { SaveStarterDialog } from './NewProductDialog.jsx';
import { mediaBody, recordCounts } from './erp-api.js';
import {
  blankRecord, emptyCatalog, recordName, catalogIssues, parseCatalog, unresolvedLinks, makeMissingRecords, canCreate,
  referenceSummary, withReferenceLinks, unconfirmedLinks, isComplete,
  catalogAddition, mergeAdditions, excludeCatalog, referenceOrigin, catalogKey, familyTypes,
} from './catalog-model.js';
import { issueIndex, findingGroups } from './grid-model.js';
import { renameRecords, applyReplace } from './rename-model.js';
import { withRecipe } from './generator-model.js';
import { builtinStarters, draftStarter, readStarters, writeStarters } from './starter-model.js';
import { addAsIs, editable, notifyParent, openList, openParam, parentMessage, productFor } from './embed-bridge.js';
import { RecordFields } from './RecordFields.jsx';
import { RecordGrid, GridData } from './RecordGrid.jsx';
import './catalog.css';

export { RecordFields };

const STORAGE = 'illumenate-product-catalog-v2';
// Catalogs downloaded with "Add to ERPNext reference", until the checked-in reference includes them.
const PENDING = 'illumenate-erp-reference-pending';
const VIEW = 'illumenate-catalog-view';
const shortName = name => name.replace(/^ilL-/, '');
// The server timestamp is already in the site's timezone; keep that clock time.
const loadedTime = timestamp => timestamp?.slice(11, 16) || 'unknown';
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const recordPrefix = doctype => `catalog-record-${encodeURIComponent(doctype)}-`;
const recordId = (doctype, index) => `${recordPrefix(doctype)}${index}`;

function restore() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE));
    if (saved && schema.products[saved.active]) {
      for (const draft of Object.values(saved.drafts)) parseCatalog(JSON.stringify(draft), JSON.parse, schema);
      return saved;
    }
  } catch { /* An unreadable draft never prevents opening the editor. */ }
  return { active: 'fixture', drafts: { fixture: emptyCatalog('fixture') } };
}

/** Copy a record for editing as a new one; its naming field is cleared. */
function asNewRecord(doctype, row) {
  const rule = schema.doctypes[doctype].autoname || '';
  const copy = structuredClone(row);
  if (rule.startsWith('field:')) copy[rule.slice(6)] = '';
  else if (!rule.startsWith('format:')) copy.name = '';
  return copy;
}

function restoreView() {
  const defaults = { table: true, types: 'pinned' };
  try { return { ...defaults, ...JSON.parse(localStorage.getItem(VIEW)) }; } catch { return defaults; }
}

/** True for a moment after `value` grows, so a badge can draw the eye to a new problem. */
function useBump(value) {
  const [bump, setBump] = useState(false);
  const previous = useRef(value);
  useEffect(() => {
    const grew = value > previous.current;
    previous.current = value;
    if (!grew) return undefined;
    setBump(true);
    const timer = setTimeout(() => setBump(false), 1600);
    return () => clearTimeout(timer);
  }, [value]);
  return bump;
}

/** Close a popover on Escape or a press outside the given elements. */
function useDismiss(open, close, refs) {
  useEffect(() => {
    if (!open) return undefined;
    const press = event => { if (!refs.some(ref => ref.current?.contains(event.target))) close(); };
    const key = event => { if (event.key === 'Escape') close(); };
    document.addEventListener('mousedown', press);
    document.addEventListener('keydown', key);
    return () => { document.removeEventListener('mousedown', press); document.removeEventListener('keydown', key); };
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
}

function Badge({ tone, label, children, bump = false }) {
  return <span className={`catalog-badge is-${tone}${bump ? ' is-bump' : ''}`} title={label}>
    <span aria-hidden="true">{children}</span><span className="catalog-sr">{label}</span></span>;
}

function restorePending() {
  try {
    const saved = JSON.parse(localStorage.getItem(PENDING));
    return Array.isArray(saved) ? saved.filter(row => row && typeof row.catalog === 'string' && row.records) : [];
  } catch { return []; }
}

function download(text, filename) {
  const url = URL.createObjectURL(new Blob([text], { type: 'application/yaml;charset=utf-8' }));
  const anchor = document.createElement('a');
  anchor.href = url; anchor.download = filename; anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Existing ERPNext records of one DocType, from a snapshot or the live site. */
function ReferencePanel({ doctype, reference, onCopy, copying }) {
  const [query, setQuery] = useState('');
  const entry = reference?.doctypes?.[doctype];
  if (!entry) return null;
  const names = Object.keys(entry.records);
  const needle = query.trim().toLowerCase();
  const matches = names.filter(name => !needle || `${name} ${JSON.stringify(entry.records[name])}`.toLowerCase().includes(needle));
  const partial = !isComplete(entry);
  return <details className="catalog-reference">
    <summary>{names.length} existing in ERPNext <span>{entry.source === 'live' ? `Live from ERPNext · loaded ${loadedTime(entry.exported_on)}` : `export of ${entry.exported_on || reference.exported_on}`}{partial ? ' · only records that exported records link to' : ''}</span></summary>
    <p>Link to these from your new records instead of re-creating them; linked names count as existing ERPNext records.
      {partial ? '' : ' Copy one to start a new record from its values.'}</p>
    <input aria-label={`Search existing ${shortName(doctype)} records`} placeholder="Search existing records…" value={query} onChange={e => setQuery(e.target.value)} />
    <div className="catalog-reference-list">{matches.slice(0, 100).map(name => <div className="catalog-link" key={name}>
      <strong>{name}</strong><small>{referenceSummary(doctype, entry.records[name], schema)}</small>
      {referenceOrigin(reference, doctype, name) && <small className="catalog-origin">
        {referenceOrigin(reference, doctype, name).pending ? 'Pending import · ' : ''}added from catalog {referenceOrigin(reference, doctype, name).catalog}</small>}
      {!partial && <button disabled={Boolean(copying)} onClick={() => onCopy(name, entry.records[name])}>{copying === name ? 'Copying…' : 'Copy as new record'}</button>}
    </div>)}</div>
    {matches.length > 100 && <p>Showing 100 of {matches.length}. Refine the search to see more.</p>}
  </details>;
}

export default function CatalogApp({ onLegacy, loadReference, api, mode = 'vercel', embedded = false }) {
  const [workspace, setWorkspace] = useState(restore);
  const [selected, setSelected] = useState('Item');
  const [search, setSearch] = useState('');
  const [fieldSearch, setFieldSearch] = useState('');
  const [message, setMessage] = useState('');
  const [showPreview, setShowPreview] = useState(false);
  const [confirm, setConfirm] = useState(null);
  const [findOpen, setFindOpen] = useState(false);
  const [cloneOpen, setCloneOpen] = useState(false);
  const [generateOpen, setGenerateOpen] = useState(false);
  const [newOpen, setNewOpen] = useState(false);
  const [saveStarterOpen, setSaveStarterOpen] = useState(false);
  const [savedStarters, setSavedStarters] = useState(readStarters);
  // Snapshots of the active product's draft; catalogs are never mutated, so snapshots share unchanged records.
  const [history, setHistory] = useState({ product: null, past: [], future: [] });
  const [view, setView] = useState(restoreView);
  const [exported, setExported] = useState(null);
  const [pending, setPending] = useState(restorePending);
  const [referenceLoading, setReferenceLoading] = useState(false);
  const [referenceError, setReferenceError] = useState('');
  const [copying, setCopying] = useState(null);
  const [opening, setOpening] = useState(false);
  const [run, setRun] = useState({ phase: 'idle' });
  // Optional media manifest (plan 5.7): CSV text and an uploaded ZIP's File name or URL.
  const [media, setMedia] = useState({ manifest: '', zip: '' });
  const currentRun = useRef(run);
  currentRun.current = run;
  const [historyRevision, setHistoryRevision] = useState(0);
  const [selection, setSelection] = useState(null);
  const [drawer, setDrawer] = useState(false);
  const [readinessOpen, setReadinessOpen] = useState(false);
  const [designReadiness, setDesignReadiness] = useState(null);
  const drawerRef = useRef(null);
  const drawerToggle = useRef(null);
  const readinessRef = useRef(null);
  const readinessToggle = useRef(null);
  const runBusy = useRef(false);
  const busy = ['checking', 'importing'].includes(run.phase);
  const fileInput = useRef(null);
  const referenceRequest = useRef(0);
  const loadExisting = useCallback(async (options) => {
    const request = ++referenceRequest.current;
    setReferenceLoading(true);
    setReferenceError('');
    try {
      const data = api ? await api.reference(Boolean(options?.refresh)) : await loadReference(options);
      if (request !== referenceRequest.current) return;
      if (data?.unavailable) throw new Error('Existing ERPNext records are unavailable. Declare existing records manually.');
      setExported(data);
    } catch (error) {
      if (request === referenceRequest.current) setReferenceError(error);
    } finally {
      if (request === referenceRequest.current) setReferenceLoading(false);
    }
  }, [loadReference, api]);
  useEffect(() => {
    loadExisting();
    return () => { referenceRequest.current += 1; };
  }, [loadExisting]);
  const catalog = useMemo(() => workspace.drafts[workspace.active] || emptyCatalog(workspace.active), [workspace]);
  const currentDraft = useRef(null);
  currentDraft.current = { catalog, active: workspace.active, selected };
  const product = schema.products[workspace.active];
  const writeCatalog = next => setWorkspace(previous => ({ ...previous, drafts: { ...previous.drafts, [previous.active]: next } }));
  const timeline = history.product === workspace.active ? history : { past: [], future: [] };
  /** Change the draft as one undo step; consecutive changes with the same `key` (typing in one cell) share a step. */
  const setCatalog = (next, change = {}) => {
    const top = timeline.past.at(-1);
    if (!(change.key && top?.key === change.key)) {
      setHistory({ product: workspace.active, past: [...timeline.past, { catalog, label: change.label || 'Edit', key: change.key }].slice(-100), future: [] });
    } else if (timeline.future.length) setHistory({ ...timeline, product: workspace.active, future: [] });
    writeCatalog(next);
  };
  const undo = () => {
    const entry = timeline.past.at(-1);
    if (!entry || busy) return;
    // The step before it is closed, so typing again starts a new step.
    const past = timeline.past.slice(0, -1).map((step, i, steps) => i === steps.length - 1 ? { ...step, key: undefined } : step);
    setHistory({ product: workspace.active, past, future: [...timeline.future, { catalog, label: entry.label }] });
    writeCatalog(entry.catalog);
  };
  const redo = () => {
    const entry = timeline.future.at(-1);
    if (!entry || busy) return;
    setHistory({ product: workspace.active, past: [...timeline.past, { catalog, label: entry.label }], future: timeline.future.slice(0, -1) });
    writeCatalog(entry.catalog);
  };
  const clearHistory = () => setHistory({ product: null, past: [], future: [] });
  const saveView = next => {
    setView(next);
    try { localStorage.setItem(VIEW, JSON.stringify(next)); } catch { /* The view choice is a convenience. */ }
  };
  useEffect(() => {
    try { localStorage.setItem(STORAGE, JSON.stringify(workspace)); }
    catch { setMessage('Browser storage is full or unavailable. Download YAML to save your work.'); }
  }, [workspace]);
  useEffect(() => {
    // System Designer readiness is a count of live ERP records; it only exists inside ERPNext.
    if (mode !== 'erp' || !api?.designReadiness) return;
    let current = true;
    api.designReadiness().then(summary => { if (current) setDesignReadiness(summary); }).catch(() => {});
    return () => { current = false; };
  }, [api, mode]);
  useEffect(() => {
    if (mode === 'erp') return;
    try { localStorage.setItem(PENDING, JSON.stringify(pending)); } catch { /* Pending additions are a convenience. */ }
  }, [pending, mode]);
  const known = useMemo(() => mergeAdditions(exported, mode === 'erp' ? [] : pending, schema), [exported, pending, mode]);
  // This catalog's own earlier additions must not count as existing records while it is edited.
  const reference = useMemo(() => excludeCatalog(known, catalog), [known, catalog]);
  const ownPending = known?.catalog_additions?.filter(row => row.pending) || [];
  const resolved = useMemo(() => withReferenceLinks(catalog, schema, reference), [catalog, reference]);
  const payload = useMemo(() => {
    const next = { ...resolved };
    if (mode === 'erp') delete next.add_to_reference;
    // Editor settings (saved recipes) are never imported, so editing them needs no new Check.
    delete next.builder;
    return next;
  }, [resolved, mode]);
  const mediaKeys = mediaBody(media);
  const hasMedia = Boolean(mediaKeys.media);
  // Editing the manifest also needs a new Check, because the checked hash covers it.
  const payloadKey = JSON.stringify(payload) + (hasMedia ? JSON.stringify(mediaKeys) : '');
  const currentPayloadKey = useRef(payloadKey);
  currentPayloadKey.current = payloadKey;
  // Once changed, even undoing an edit requires another Check.
  useEffect(() => {
    if (run.phase === 'checked' && run.payloadKey !== payloadKey && !run.stale) {
      setRun(previous => ({ ...previous, stale: true }));
    }
  }, [payloadKey, run]);
  const canImport = run.phase === 'checked' && run.response?.status === 'Passed' && !run.stale && run.payloadKey === payloadKey;
  // Serializing a large catalog is slow, so it happens only for the preview and downloads.
  const toYaml = () => '# ilLumenate product catalog — validate and generate with tools.fixture_builder\n' + stringify(resolved, { lineWidth: 0 });
  const yaml = useMemo(() => (showPreview ? toYaml() : ''), [resolved, showPreview]); // eslint-disable-line react-hooks/exhaustive-deps
  const allIssues = useMemo(() => catalogIssues(mode === 'erp' ? { ...catalog, add_to_reference: false } : catalog, schema, reference), [catalog, reference, mode]);
  // On the bundled fallback the field list may be older than ERPNext: Check, not the editor, settles unknown fields.
  const fallbackSchema = mode === 'erp' && schemaStatus.source === 'fallback';
  const issues = useMemo(() => (fallbackSchema ? allIssues.filter(issue => !isStaleSchemaIssue(issue)) : allIssues), [allIssues, fallbackSchema]);
  const deferredIssues = fallbackSchema ? allIssues.length - issues.length : 0;
  const missing = useMemo(() => unresolvedLinks(catalog, schema, reference), [catalog, reference]);
  const unconfirmed = useMemo(() => unconfirmedLinks(catalog, reference), [catalog, reference]);
  const cellIssues = useMemo(() => issueIndex(issues, missing, catalog, schema), [issues, missing, catalog]);
  const findings = useMemo(() => findingGroups(issues, cellIssues, schema), [issues, cellIssues]);
  const findingCounts = Object.fromEntries(findings.groups.map(group => [group.doctype, group.count]));
  const fromErp = Object.values(resolved.external_links).reduce((sum, names) => sum + names.length, 0)
    - Object.values(catalog.external_links).reduce((sum, names) => sum + names.length, 0);
  const total = Object.values(catalog.records).reduce((sum, rows) => sum + rows.length, 0);
  const typeFilter = name => name.toLowerCase().includes(search.toLowerCase());
  // The records this product is built from (its starter's, and those linking its template) come
  // first, as a checklist of what is still empty. Linking existing records counts as done.
  const productTypes = [...new Set([product.template, 'Item', product.spec, ...Object.keys(examples[workspace.active]?.records || {}),
    ...familyTypes(product, schema), 'ilL-Webflow-Product'])].filter(name => schema.doctypes[name]);
  const productStarted = name => Boolean(catalog.records[name]?.length || resolved.external_links[name]?.length);
  const otherTypes = [...new Set([...Object.keys(catalog.records), ...parentTypes()])].filter(name => !productTypes.includes(name)).filter(typeFilter);
  const shownProductTypes = productTypes.filter(typeFilter);
  const productDone = productTypes.filter(productStarted).length;
  const starters = useMemo(() => [...builtinStarters(examples, schema, starterLibrary), ...savedStarters], [savedStarters]);
  const creatable = missing.filter(link => canCreate(link.doctype, schema)).length;
  const createMissing = () => {
    const result = makeMissingRecords(catalog, schema, reference);
    if (!result.added.length) return;
    setCatalog(result.catalog, { label: 'Create missing records' });
    const types = [...new Set(result.added.map(row => shortName(row.doctype)))];
    setMessage(`Created ${plural(result.added.length, 'record')} (${types.join(', ')}) for links that pointed at nothing. Fill in their values; Undo removes them.`);
  };
  const startProduct = (result, values) => {
    setCatalog(result.catalog, { label: 'New product' });
    setSelected(product.template); setFieldSearch(''); setRun({ phase: 'idle' });
    setMessage(`Created ${plural(result.count, 'record')} for ${values.code.trim()}${result.reused.length ? `, linked to existing ${result.reused.map(row => row.name).join(', ')}` : ''}.`
      + ' Review the values copied from the starter, then use Import readiness for what is left. Undo brings back the previous draft.');
  };
  const saveStarters = next => {
    setSavedStarters(next);
    if (!writeStarters(next)) setMessage('Browser storage is full or unavailable, so the starter is kept only until you reload.');
  };
  const saveStarter = values => {
    const starter = draftStarter(catalog, values, new Date().toISOString().slice(0, 10));
    saveStarters([...savedStarters.filter(item => !(item.productType === starter.productType && item.label === starter.label)), starter]);
    setMessage(`Saved starter ${starter.label}. Use New product to start the next ${product.label.toLowerCase()} product from it.`);
  };
  const rows = catalog.records[selected] || [];
  const filename = `${(catalog.series_name || workspace.active).toLowerCase().replace(/[^a-z0-9]+/g, '-')}-catalog.yaml`;
  const replaceRows = (next, change) => setCatalog({ ...catalog, records: { ...catalog.records, [selected]: next } }, change);
  const executeRun = async (importing, checked = null) => {
    if (runBusy.current) return;
    if (importing && (!canImport || checked.payloadKey !== currentPayloadKey.current || checked !== currentRun.current)) {
      setMessage('Catalog changed since the last check — run Check again');
      return;
    }
    runBusy.current = true;
    // A media-only run sends no catalog, so an empty draft is not checked as one.
    const submitted = { payload: hasMedia && !total ? null : payload, payloadKey, media: hasMedia ? media : null };
    setRun({ ...submitted, phase: importing ? 'importing' : 'checking' });
    try {
      const response = importing ? await api.importCatalog(checked.payload, checked.response.catalog_hash, checked.media) : await api.check(submitted.payload, submitted.media);
      setRun({ ...submitted, response, phase: response.status === 'Imported' ? 'imported' : importing ? 'idle' : 'checked', stale: submitted.payloadKey !== currentPayloadKey.current });
      if (response.status === 'Imported') {
        markClean();
        notifyParent(window, { type: 'imported', name: response.log || null, created: response.summary?.created || 0 });
        // A failed reference refresh must never obscure an already committed import.
        await loadExisting({ refresh: true });
      }
    } catch (error) {
      setRun({ ...submitted, phase: 'error', error, uncertainImport: importing });
    } finally {
      runBusy.current = false;
      setHistoryRevision(value => value + 1);
    }
  };
  const confirmImport = () => {
    if (!canImport || runBusy.current) return;
    const checked = run;
    setConfirm({ title: 'Create these records in ERPNext?', label: 'Import to ERPNext', body: <>
      <ul>{checked.payload && recordCounts(checked.payload).map(({ doctype, count }) => <li key={doctype}>{count} {shortName(doctype)}</li>)}
        {checked.response.media && <li>{plural(checked.response.summary.media_checked, 'media row')} to attach</li>}</ul>
      <p>This cannot be undone from the builder.</p>
    </>, run: () => executeRun(true, checked) });
  };
  const selectResult = (doctype, name) => {
    const index = (catalog.records[doctype] || []).findIndex(row => recordName(doctype, row, schema) === name);
    if (index < 0) { setMessage('This record is no longer in the current draft.'); return; }
    setSelected(doctype); setFieldSearch(''); setSelection({ doctype, index, nonce: Date.now() });
  };
  /** Show a finding's record, and in the table its cell, opening child tables as needed. */
  const goToFinding = item => {
    setReadinessOpen(false); setDrawer(false);
    setSelected(item.doctype); setFieldSearch('');
    setSelection({ doctype: item.doctype, index: item.index, rest: item.rest, nonce: Date.now() });
  };
  const chooseDoctype = doctype => {
    setSelected(doctype); setFieldSearch('');
    if (view.types !== 'pinned') setDrawer(false);
  };
  useDismiss(drawer, () => setDrawer(false), [drawerRef, drawerToggle]);
  useDismiss(readinessOpen, () => setReadinessOpen(false), [readinessRef, readinessToggle]);
  const issueBump = useBump(issues.length);
  const unconfirmedBump = useBump(unconfirmed.length);
  useEffect(() => {
    // The table focuses its own rows and cells; cards focus the record.
    if (!selection || view.table) return;
    const element = document.getElementById(recordId(selection.doctype, selection.index));
    element?.focus({ preventScroll: true });
    element?.scrollIntoView({ block: 'center' });
  }, [selection]); // eslint-disable-line react-hooks/exhaustive-deps
  /** After a record name is edited in the table, point links (and records named from it) at the new name. */
  const followRename = (from, to, key) => {
    const named = name => (catalog.records[selected] || []).filter(row => recordName(selected, row, schema) === name).length;
    // Another record still holding the old name, or sharing the new one, makes the links ambiguous.
    if (named(from) > 0) return;
    if (named(to) > 1) { setMessage(`Another ${shortName(selected)} record is already named ${to}, so links to ${from} were left unchanged.`); return; }
    const result = renameRecords(catalog, schema, [{ doctype: selected, from, to }]);
    if (!result.changes.length) return;
    setCatalog(result.catalog, { label: 'Edit cell', key });
    const dependents = result.renamed.length - 1;
    setMessage(`Renamed ${from} to ${to} and updated ${plural(result.changes.length, 'link')}`
      + `${dependents ? `, including ${plural(dependents, 'record')} named from it` : ''}. Undo reverses it.`);
  };
  const replaceAll = changes => {
    const result = applyReplace(catalog, schema, changes);
    setCatalog(result.catalog, { label: 'Find and replace' });
    const values = changes.filter(change => change.kind === 'value').length;
    const links = result.changes.filter(change => !change.rename).length;
    setMessage([values && `Replaced ${plural(values, 'value')}`, result.renamed.length && `renamed ${plural(result.renamed.length, 'record')}`,
      links && `updated ${plural(links, 'link')}`].filter(Boolean).join(', ').replace(/^./, letter => letter.toUpperCase()) + '. Undo reverses all of it.');
  };
  const addFamily = result => {
    setCatalog(result.catalog, { label: 'Clone family' });
    setRun({ phase: 'idle' });
    if (result.root && schema.doctypes[result.root.doctype]) chooseDoctype(result.root.doctype);
    setMessage([result.asIs
      ? `Imported ${plural(result.added, 'record')} from ${result.root.name} as-is. They keep their ERPNext names, so Check reports them as existing until you rename them with Find & replace (Ctrl+H).`
      : `Added ${plural(result.added, 'record')} cloned from ${result.root.name}${result.newRoot ? ` as ${result.newRoot}` : ''}.`,
      result.skipped.length ? `Skipped ${plural(result.skipped.length, 'record')} already in the draft: ${result.skipped.slice(0, 5).map(item => item.name).join(', ')}${result.skipped.length > 5 ? '…' : ''}.` : '',
      result.cleared.length ? `Cleared the Webflow product link on ${result.cleared.map(item => item.name).join(', ')} to avoid a circular import; set it in ERPNext after importing.` : '',
      'Review the copies, then Undo if anything looks wrong.'].filter(Boolean).join(' '));
  };
  const addGenerated = (generated, left) => {
    replaceRows([...rows, ...generated], { label: `Generate ${generated.length} rows` });
    setMessage(`Added ${plural(generated.length, `${shortName(selected)} row`)}${left ? `; ${left} other ${left === 1 ? 'combination was' : 'combinations were'} not added` : ''}. Review them in the table; Undo removes them.`);
  };
  const copyRecord = async (name, summary) => {
    const target = currentDraft.current;
    setCopying(name);
    try {
      const record = api ? await api.record(selected, name) : summary;
      const latest = currentDraft.current;
      if (runBusy.current || latest.catalog !== target.catalog || latest.active !== target.active || latest.selected !== target.selected) {
        setMessage('The draft changed while the record was loading. Copy again to add it to the current draft.');
        return;
      }
      replaceRows([...rows, asNewRecord(selected, record)], { label: 'Copy existing record' });
      setMessage(`Copied into a new ${shortName(selected)} record. Give it a new name before importing.`);
    } catch (error) { setMessage(error); }
    finally { setCopying(null); }
  };
  const importFile = async event => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    setOpening(true);
    try {
      const incoming = parseCatalog(await file.text(), text => parse(text, { maxAliasCount: 50, uniqueKeys: true }), schema);
      setConfirm({ title: 'Replace this product draft with the imported catalog?', run: () => {
        setWorkspace(previous => ({ active: incoming.product_type, drafts: { ...previous.drafts, [incoming.product_type]: incoming } }));
        setSelected(schema.products[incoming.product_type].template); clearHistory(); setRun({ phase: 'idle' }); markClean();
        setMessage(`Loaded ${file.name}`);
      } });
    } catch (error) { setMessage(error.message); }
    finally { setOpening(false); }
  };
  const findAllowed = useRef(true);
  findAllowed.current = !busy && !confirm;
  // Find and replace works from anywhere on the page, not only with focus inside the editor.
  useEffect(() => {
    const open = event => {
      if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey || event.key.toLowerCase() !== 'h') return;
      if (!findAllowed.current || event.target.closest?.('dialog')) return;
      event.preventDefault();
      setFindOpen(true);
    };
    document.addEventListener('keydown', open);
    return () => document.removeEventListener('keydown', open);
  }, []);
  const onShortcut = event => {
    // Cells handle their own shortcuts; this covers focus on buttons and the page.
    if (event.defaultPrevented || !(event.ctrlKey || event.metaKey) || event.altKey) return;
    const letter = event.key.toLowerCase();
    if (event.target.closest?.('input, textarea, select, [contenteditable="true"]')) return;
    if (letter === 'z') { event.preventDefault(); if (event.shiftKey) redo(); else undo(); }
    if (letter === 'y') { event.preventDefault(); redo(); }
  };
  // ---- Command Center bridge (embed-bridge.js) ----
  // Dirty = the active draft holds records and differs from its last clean point. A draft is clean
  // when first shown in this page, after a successful Import, after Open YAML and after "Start a new
  // draft"; undoing back to that point is clean again (drafts are immutable, so identity compares).
  const clean = useRef({});
  const cleanPending = useRef(false);
  const sentDirty = useRef(null);
  const markClean = () => { cleanPending.current = true; clean.current[currentDraft.current.active] = currentDraft.current.catalog; };
  useEffect(() => {
    const active = workspace.active;
    if (cleanPending.current || !(active in clean.current)) { clean.current[active] = catalog; cleanPending.current = false; }
    const dirty = total > 0 && clean.current[active] !== catalog;
    if (dirty !== sentDirty.current) { sentDirty.current = dirty; notifyParent(window, { type: 'dirty', dirty }); }
  }, [catalog, workspace.active, run.phase, total]);
  /** Apply a change to a product's draft as one undo step, switching to that product when needed. */
  const applyToProduct = (key, change, label) => {
    const base = workspace.drafts[key] || emptyCatalog(key);
    const next = change(base);
    if (key === workspace.active) { setCatalog(next, { label }); return; }
    // The other product's stored draft is its clean point, so this change makes it dirty.
    if (!(key in clean.current)) clean.current[key] = base;
    setWorkspace(previous => ({ ...previous, active: key, drafts: { ...previous.drafts, [key]: next } }));
    setHistory({ product: key, past: [{ catalog: base, label }], future: [] });
    setRun({ phase: 'idle' });
  };
  const bridge = useRef({});
  bridge.current.applyToProduct = applyToProduct;
  bridge.current.busy = busy || copying !== null || opening;
  bridge.current.newRecord = doctype => {
    if (bridge.current.busy) { setMessage('Wait for the current check, import or copy to finish, then try again.'); return; }
    if (!editable(doctype, schema)) { setMessage(`${doctype} isn't a catalog DocType the builder creates.`); return; }
    const key = productFor(doctype, schema, workspace.active, familyTypes);
    applyToProduct(key, base => ({ ...base, records: { ...base.records, [doctype]: [...(base.records[doctype] || []), blankRecord(doctype, schema)] } }),
      `New ${shortName(doctype)}`);
    setSelected(doctype); setFieldSearch('');
    setMessage(`Added a blank ${shortName(doctype)} record to the ${schema.products[key].label} draft. Fill it in, then Check in ERPNext. Undo removes it.`);
  };
  bridge.current.open = async requested => {
    const wanted = openList(requested);
    if (!wanted.length) return;
    if (bridge.current.busy) { setMessage('Wait for the current check, import or copy to finish, then open the records again.'); return; }
    const usable = wanted.filter(row => editable(row.doctype, schema));
    const refused = wanted.filter(row => !editable(row.doctype, schema)).map(row => `${row.name} (${row.doctype} isn't a catalog DocType)`);
    if (!usable.length) { setMessage(`Couldn't open ${refused.join(', ')}.`); return; }
    if (!api) { setMessage('Opening ERPNext records needs the Catalog Builder in ERPNext.'); return; }
    setOpening(true);
    try {
      const results = await api.records(usable.map(row => [row.doctype, row.name]));
      const fetched = [];
      usable.forEach((row, i) => {
        const result = results?.[i];
        if (result?.record) fetched.push({ ...row, record: result.record });
        else refused.push(`${row.name} (${result?.error || 'ERPNext returned no record'})`);
      });
      bridge.current.applyOpened(fetched, refused);
    } catch (error) { setMessage(error); }
    finally { setOpening(false); }
  };
  bridge.current.applyOpened = (fetched, refused) => {
    const problems = refused.length ? ` Couldn't open ${refused.join(', ')}.` : '';
    if (!fetched.length) { setMessage(`Nothing was opened.${problems}`); return; }
    const key = productFor(fetched[0].doctype, schema, workspace.active, familyTypes);
    const result = addAsIs(workspace.drafts[key] || emptyCatalog(key), fetched, schema);
    if (result.added.length) applyToProduct(key, () => result.catalog, 'Open from ERPNext');
    else if (key !== workspace.active) setWorkspace(previous => ({ ...previous, active: key }));
    setSelected(fetched[0].doctype); setFieldSearch('');
    const names = result.added.map(row => row.name);
    setMessage([
      names.length ? `Opened ${plural(names.length, 'record')} from ERPNext into the ${schema.products[key].label} draft under their current names: ${names.slice(0, 5).join(', ')}${names.length > 5 ? '…' : ''}.`
        + ' Check reports them as already existing until you rename them with Find & replace (Ctrl+H). Undo removes them.' : '',
      result.skipped.length ? `Already in the draft: ${result.skipped.map(row => row.name).join(', ')}.` : '',
      problems.trim(),
    ].filter(Boolean).join(' '));
  };
  useEffect(() => {
    // Listen before announcing "ready", so a queued "open" from the Command Center is never lost.
    const receive = event => {
      const data = parentMessage(event, window);
      if (!data) return;
      if (data.type === 'open') bridge.current.open(data.records);
      else if (data.type === 'new' && typeof data.doctype === 'string') bridge.current.newRecord(data.doctype);
    };
    window.addEventListener('message', receive);
    notifyParent(window, { type: 'ready' });
    // /catalog-builder?open=<doctype>:<name> opens records too (full screen or framed).
    const requested = openParam(window.location.search);
    if (requested.length && mode === 'erp') {
      bridge.current.open(requested);
      try {
        const url = new URL(window.location.href);
        url.searchParams.delete('open');
        window.history.replaceState(window.history.state, '', url);
      } catch { /* Keeping the parameter only re-offers the same records, which are skipped. */ }
    }
    return () => window.removeEventListener('message', receive);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return <div className="catalog-app" onKeyDown={onShortcut}>
    <fieldset className="catalog-controls" disabled={busy} aria-busy={busy}>
    <header className={`catalog-header${embedded ? ' is-embedded' : ''}`}>
      {/* Inside the Command Center's Catalog tab the page already has a title, so only the actions show. */}
      {!embedded && <div><span className="catalog-eyebrow">ilLumenate · Product tools</span><h1>YAML Builder</h1><p>Author the product records your ERPNext configurators need.</p></div>}
      <div className="catalog-actions">
        <button onClick={onLegacy}>Family expansion editor</button>
        <button onClick={() => fileInput.current.click()}>Open YAML</button>
        <button onClick={() => download(toYaml(), filename)}>Save draft</button>
        <button className="catalog-primary" disabled={issues.length > 0} onClick={() => {
          download(toYaml(), filename);
          if (mode !== 'erp' && catalog.add_to_reference) {
            const addition = catalogAddition(catalog, schema, new Date().toISOString().slice(0, 10));
            setPending(previous => [...previous.filter(row => row.catalog !== addition.catalog), addition]);
          }
          setMessage(mode !== 'erp' && catalog.add_to_reference
            ? 'Catalog downloaded and added to the ERPNext reference in this browser. The CLI adds it to the shared reference when it generates the import package.'
            : mode === 'erp' ? 'Catalog downloaded. Use Check in ERPNext to validate it before importing.'
              : 'Catalog downloaded. Run the command below for engineering validation and CSV generation.');
        }}>Download catalog</button>
        {mode === 'erp' && <>
          <button disabled={(issues.length > 0 && (total > 0 || !hasMedia)) || busy || copying !== null || opening || referenceLoading} onClick={() => executeRun(false)}>Check in ERPNext</button>
          <button className="catalog-primary" disabled={!canImport || busy || referenceLoading || copying !== null || opening} onClick={confirmImport}>Import to ERPNext</button>
        </>}
        <input ref={fileInput} type="file" accept=".yaml,.yml,.json" hidden onChange={importFile} />
      </div>
    </header>
    {mode !== 'erp' && <div className="catalog-offline-notice">
      To check and import, use the builder in ERPNext: <a href="https://illumenatelighting.v.frappe.cloud/catalog-builder" target="_blank" rel="noopener">Open ERPNext Catalog Builder</a>.
      {' '}Save draft here, then Open YAML there to move your work.
    </div>}
    <nav className="catalog-products" aria-label="Product families">
      {Object.entries(schema.products).map(([key, value]) => <button key={key} aria-pressed={workspace.active === key}
        onClick={() => { setWorkspace(previous => ({ ...previous, active: key })); setSelected(value.template); setMessage(''); setFieldSearch(''); setRun({ phase: 'idle' }); }}>
        {value.label}
      </button>)}
    </nav>
    {fallbackSchema && <p className="catalog-stale" role="status">Couldn't load the current field list from ERPNext ({schemaStatus.error}), so the editor is using the one built into this page, which may be older.
      {deferredIssues > 0 && ` ${plural(deferredIssues, 'unknown field or choice')} will be checked by ERPNext when you click Check.`} Reload the page to try again.</p>}
    {message && <div className="catalog-notice" role="status">{typeof message === 'string' ? message : <ApiError error={message} />}<button onClick={() => setMessage('')} aria-label="Dismiss message">×</button></div>}
    <div className="catalog-toolbar">
      <label>Catalog name <input value={catalog.series_name} onChange={e => setCatalog({ ...catalog, series_name: e.target.value }, { label: 'Rename catalog', key: 'series_name' })} placeholder="Your product family" /></label>
      {mode !== 'erp' && <label className="catalog-add-reference" title="Use this when you will import the package, so later catalogs can link to these records">
        <input type="checkbox" checked={Boolean(catalog.add_to_reference)} onChange={e => {
          const next = { ...catalog };
          if (e.target.checked) next.add_to_reference = true; else delete next.add_to_reference;
          setCatalog(next, { label: 'Add to reference setting' });
        }} /> Add to ERPNext reference after import</label>}
      <span>{total} records · {issues.length} checks to resolve</span>
      <button className="catalog-primary" onClick={() => setNewOpen(true)} title="Create every record a new product needs, named from its product code">New product</button>
      {creatable > 0 && <button onClick={createMissing} title="Add a record for each link that points at nothing yet, such as a spec or accessory you named">
        Create {plural(creatable, 'missing record')}</button>}
      <button disabled={!total} onClick={() => setSaveStarterOpen(true)} title="Keep this draft as a starting point for the next product">Save as starter</button>
      <button onClick={() => setConfirm({ title: 'Replace this draft with an illustrative example? Review engineering values before using it.', run: () => {
        setCatalog(structuredClone(examples[workspace.active]), { label: 'Load example' }); setSelected(product.template); setRun({ phase: 'idle' });
      } })}>Load example</button>
      <button disabled={!reference} title={reference ? 'Copy an existing ERPNext family under new names' : 'Existing ERPNext records have not loaded'}
        onClick={() => setCloneOpen(true)}>Clone existing family</button>
      <button onClick={() => setConfirm({ title: 'Clear this product draft?', run: () => { setCatalog(emptyCatalog(workspace.active), { label: 'Clear draft' }); setRun({ phase: 'idle' }); } })}>Clear draft</button>
    </div>
    {mode === 'erp' && <div className="catalog-run">
      <details className="catalog-media" open={hasMedia || undefined}>
        <summary>Media manifest (optional)</summary>
        <p>One row per image: product_slug, role (hero, featured, dimensions, series_family or gallery), file_url_or_zip_path, alt_text, display_order, is_primary, replace.
          {' '}Use existing File names or /files/… and /private/files/… paths, or paths inside an uploaded ZIP. Rows that would replace an image are skipped unless replace is 1.</p>
        <label>Manifest CSV <textarea rows={4} value={media.manifest} disabled={busy} spellCheck={false}
          placeholder="product_slug,role,file_url_or_zip_path,alt_text,display_order,is_primary,replace"
          onChange={e => setMedia({ ...media, manifest: e.target.value })} /></label>
        <label>Media ZIP (File name or /private/files/… URL of an uploaded ZIP) <input value={media.zip} disabled={busy}
          onChange={e => setMedia({ ...media, zip: e.target.value })} /></label>
      </details>
      {busy && <p className="catalog-progress" role="status"><span className="catalog-spinner" aria-hidden="true" />{run.phase === 'checking' ? 'Checking' : 'Importing'} {total} records…</p>}
      {(run.stale || (run.phase === 'checked' && run.payloadKey !== payloadKey)) && <p className="catalog-stale" role="status">Catalog changed since the last check — run Check again</p>}
      {run.error && <><ApiError error={run.error} />{run.uncertainImport && <p>Import confirmation was not received. Records may have been saved. Review recent checks and imports and refresh ERPNext records before checking again.</p>}</>}
      {run.response && <ImportResults key={historyRevision} response={run.response} onSelect={selectResult} />}
      {run.phase === 'imported' && <div className="catalog-imported" role="status">
        <p>Import complete. Re-checking this draft will report duplicates for the records just created. Start a new draft for your next catalog.</p>
        <button onClick={() => setConfirm({ title: 'Start a new draft for this product?', label: 'Start a new draft', run: () => {
          setCatalog(emptyCatalog(workspace.active)); clearHistory(); setRun({ phase: 'idle' }); markClean();
        } })}>Start a new draft</button>
      </div>}
    </div>}
    <div className={`catalog-layout ${view.types === 'pinned' ? '' : 'is-collapsed'}`}>
      {(view.types === 'pinned' || drawer) && <aside className={`catalog-sidebar ${view.types === 'pinned' ? '' : 'is-drawer'}`} ref={drawerRef}
        aria-label="ERPNext records">
        <div className="catalog-sidebar-head"><h2>ERPNext records</h2>
          <button onClick={() => { saveView({ ...view, types: view.types === 'pinned' ? 'hidden' : 'pinned' }); setDrawer(false); }}
            title={view.types === 'pinned' ? 'Hide this list to give the table the full width' : 'Keep this list open beside the table'}>
            {view.types === 'pinned' ? '« Hide' : 'Pin'}</button></div>
        <input aria-label="Find a DocType" placeholder="Find a DocType…" value={search} onChange={e => setSearch(e.target.value)} autoFocus={drawer} />
        <div className="catalog-type-list">
          {shownProductTypes.length > 0 && <h3 className="catalog-type-group">This product <small>{productDone} of {productTypes.length} started</small></h3>}
          {[...shownProductTypes, ...otherTypes].map((doctype, i) => <Fragment key={doctype}>
            {i === shownProductTypes.length && otherTypes.length > 0 && <h3 className="catalog-type-group">Other DocTypes</h3>}
            <button aria-pressed={selected === doctype} onClick={() => chooseDoctype(doctype)}>
              {i < shownProductTypes.length && <span className={`catalog-type-mark ${productStarted(doctype) ? 'is-done' : ''}`}
                title={catalog.records[doctype]?.length ? 'Records in this draft' : productStarted(doctype) ? 'Links to existing ERPNext records' : 'Nothing yet'}>
                {productStarted(doctype) ? '✓' : '○'}</span>}
              <span className="catalog-type-name">{shortName(doctype)}</span> <span className="catalog-type-counts">
              {findingCounts[doctype] ? <Badge tone="error" label={`${findingCounts[doctype]} to fix`}>{findingCounts[doctype]}</Badge> : null}
              <span>{catalog.records[doctype]?.length || ''}</span></span></button></Fragment>)}</div>
      </aside>}
      <main className="catalog-editor">
        <div className="catalog-bar">
          {view.types !== 'pinned' && <button ref={drawerToggle} className="catalog-types-toggle" aria-expanded={drawer} onClick={() => setDrawer(!drawer)}
            title="Choose a DocType">☰ ERPNext records</button>}
          <div className="catalog-bar-title"><h2>{shortName(selected)}</h2>
            {findingCounts[selected] ? <Badge tone="error" label={`${findingCounts[selected]} to fix in ${shortName(selected)}`}>{findingCounts[selected]}</Badge> : null}
            <p>{rows.length} {rows.length === 1 ? 'record' : 'records'}</p></div>
          <div className="catalog-segmented" role="group" aria-label="Record view">
            <button aria-pressed={view.table} onClick={() => saveView({ ...view, table: true })} title="One row per record, one column per field">Table</button>
            <button aria-pressed={!view.table} onClick={() => saveView({ ...view, table: false })} title="One card per record, with field descriptions">Cards</button>
          </div>
          <button disabled={!timeline.past.length} onClick={undo} title={timeline.past.length ? `Undo ${timeline.past.at(-1).label.toLowerCase()} (Ctrl+Z)` : 'Nothing to undo'}>↶ Undo</button>
          <button disabled={!timeline.future.length} onClick={redo} title={timeline.future.length ? `Redo ${timeline.future.at(-1).label.toLowerCase()} (Ctrl+Y)` : 'Nothing to redo'}>↷ Redo</button>
          <button onClick={() => setGenerateOpen(true)} title={`Add ${shortName(selected)} rows for every combination of chosen values`}>Generate rows</button>
          <button className="catalog-danger" disabled={!rows.length} title={`Remove every ${shortName(selected)} row from this draft`}
            onClick={() => setConfirm({ title: `Clear all ${rows.length} ${shortName(selected)} ${rows.length === 1 ? 'row' : 'rows'}?`, label: `Clear ${shortName(selected)}`,
              body: <p>Removes every {shortName(selected)} record from this draft, for example rows copied in by a starter or clone that this product does not need.
                Other DocTypes and declared existing ERPNext records stay. Undo brings the rows back.</p>,
              run: () => replaceRows([], { label: `Clear ${shortName(selected)}` }) })}>Clear all</button>
          <button onClick={() => setFindOpen(true)} title="Rename records or replace text across the draft; links follow renamed records (Ctrl+H)">Find &amp; replace</button>
          {!view.table && <button className="catalog-primary" onClick={() => replaceRows([...rows, blankRecord(selected, schema)], { label: 'Add record' })}>+ Add record</button>}
          <button ref={readinessToggle} className="catalog-readiness-toggle" aria-expanded={readinessOpen} aria-controls="catalog-readiness"
            onClick={() => setReadinessOpen(!readinessOpen)}>
            Import readiness
            {issues.length > 0 && <Badge tone="error" bump={issueBump} label={`${issues.length} ${issues.length === 1 ? 'check' : 'checks'} to resolve`}>{issues.length}</Badge>}
            {unconfirmed.length > 0 && <Badge tone="warn" bump={unconfirmedBump} label={`${unconfirmed.length} declared ${unconfirmed.length === 1 ? 'record' : 'records'} not found`}>{unconfirmed.length}?</Badge>}
            {referenceError && <Badge tone="error" label="Existing ERPNext records did not load">!</Badge>}
            {mode === 'erp' && (run.stale || (run.phase === 'checked' && run.payloadKey !== payloadKey)) && <Badge tone="warn" label="Changed since the last check">Re-check</Badge>}
            {mode === 'erp' && run.response?.status === 'Failed' && !run.stale && <Badge tone="error" label="The last check failed">Check failed</Badge>}
            {!issues.length && !unconfirmed.length && !referenceError && <Badge tone="ok" label="Ready">✓</Badge>}
            <span aria-hidden="true"> ▾</span>
          </button>
          {designReadiness && <a className="catalog-design-readiness" href="/app/design-readiness" title="Catalog records the System Designer cannot use yet">
            Design readiness
            {designReadiness.incomplete > 0
              ? <Badge tone="warn" label={`${designReadiness.incomplete} of ${designReadiness.total} records incomplete for the System Designer`}>{designReadiness.incomplete}</Badge>
              : <Badge tone="ok" label="Every record is ready for the System Designer">✓</Badge>}
          </a>}
          <div className="catalog-review" id="catalog-readiness" ref={readinessRef} role="region" aria-label="Import readiness details" hidden={!readinessOpen}>
            <div className="catalog-review-head"><strong>Import readiness</strong><button onClick={() => setReadinessOpen(false)}>Close</button></div>
            {issues.length > 0 ? <section className="catalog-findings" aria-label="Checks to resolve">
              <h3>{issues.length} {issues.length === 1 ? 'check' : 'checks'} to resolve</h3>
              <p>Select one to go to the cell.</p>
              {findings.general.map(text => {
                const missingType = /^Add at least one (.+)$/.exec(text)?.[1];
                return <div className="catalog-finding is-general" key={text}><span>{text}</span>
                  {missingType && schema.doctypes[missingType] && <button onClick={() => { chooseDoctype(missingType); setReadinessOpen(false); }}>Open {shortName(missingType)}</button>}</div>;
              })}
              {findings.groups.map(group => <details key={group.doctype} open={group.doctype === selected || findings.groups.length <= 3 || undefined}>
                <summary>{shortName(group.doctype)} <Badge tone="error" label={`${group.count} to fix`}>{group.count}</Badge></summary>
                {group.items.map(item => <button className="catalog-finding" key={item.path} onClick={() => goToFinding(item)}>
                  <strong>{item.label}</strong><span>{item.messages.join('; ')}</span></button>)}
              </details>)}
            </section> : <p className="catalog-ok">Structure and references are ready for {mode === 'erp' ? 'Check in ERPNext' : 'CLI engineering validation'}.</p>}
            <p>Each link must point to a record in this catalog, a record in {mode === 'erp' ? 'the live ERPNext list' : 'the ERPNext export'}, or a record you confirm already exists in ERPNext.</p>
            <p>{reference ? `${fromErp} links resolve to existing ERPNext records (${reference.source === 'live' ? `live from ERPNext, loaded ${loadedTime(reference.exported_on)}` : `export of ${reference.exported_on}`}).` : referenceLoading ? 'Loading existing ERPNext records…' : 'Existing ERPNext records have not loaded.'}</p>
            {referenceError && <ApiError error={referenceError} />}
            {mode === 'erp' && <button disabled={referenceLoading} onClick={() => loadExisting({ refresh: true })}>{referenceLoading ? 'Loading ERPNext records…' : 'Refresh ERPNext records'}</button>}
            {reference?.skipped?.length > 0 && <details><summary>No read access to {reference.skipped.length} DocTypes</summary><p>No read access to: {reference.skipped.join(', ')}</p></details>}
            {mode !== 'erp' && catalog.add_to_reference && <p className="catalog-ok">On download, this catalog's records become existing ERPNext records for your other catalogs. Import the package into ERPNext and commit the reference file the CLI updates.</p>}
            {mode !== 'erp' && ownPending.length > 0 && <details><summary>{ownPending.length} {ownPending.length === 1 ? 'catalog' : 'catalogs'} pending in this browser</summary>
              <p>These count as existing until the shared reference includes them.</p>
              {ownPending.map(row => <div className="catalog-link" key={row.catalog}><strong>{row.catalog}</strong>
                <small>{Object.values(row.records).reduce((sum, names) => sum + names.length, 0)} records · {row.added_on}{row.catalog === catalogKey(catalog) ? ' · this catalog' : ''}</small>
                <button onClick={() => setPending(previous => previous.filter(item => item.catalog !== row.catalog))}>Remove from this browser</button></div>)}</details>}
            {creatable > 0 && <button onClick={createMissing}>Create {plural(creatable, 'missing record')}</button>}
            {missing.length > 0 && <details open><summary>{missing.length} unresolved links</summary>{missing.map(link => <div className="catalog-link" key={JSON.stringify([link.doctype, link.name])}>
              <strong>{link.name}</strong><small>{link.doctype || 'Select the Dynamic Link DocType first'}</small>
              {link.doctype && <button onClick={() => setCatalog({ ...catalog, external_links: { ...catalog.external_links, [link.doctype]: [...(catalog.external_links[link.doctype] || []), link.name] } }, { label: 'Declare existing record' })}>Use existing ERPNext record</button>}
            </div>)}</details>}
            {unconfirmed.length > 0 && <details open><summary>{unconfirmed.length} declared records not in {mode === 'erp' ? 'the live ERPNext list' : 'the ERPNext export'}</summary>
              <p>{mode === 'erp' ? 'Check for a typo, refresh the list, or confirm you have read access to the record.' : 'Check for a typo, or confirm the record was created after the export.'}</p>
              {unconfirmed.map(link => <div className="catalog-link" key={`${link.doctype}/${link.name}`}><strong>{link.name}</strong><small>{link.doctype}</small></div>)}</details>}
            <details><summary>Declared existing ERPNext records ({Object.values(catalog.external_links).reduce((sum, names) => sum + names.length, 0)})</summary>
              {Object.entries(catalog.external_links).flatMap(([doctype, names]) => names.map(name => <div className="catalog-link" key={`${doctype}/${name}`}><strong>{name}</strong><small>{doctype}</small>
                <button onClick={() => setCatalog({ ...catalog, external_links: { ...catalog.external_links, [doctype]: names.filter(value => value !== name) } }, { label: 'Remove declaration' })}>Remove declaration</button></div>))}</details>
            {mode === 'erp' ? <>
              <h3>Check and import in ERPNext</h3>
              <p>Check is a full dry run with ERPNext validation. Import is all-or-nothing. Publication remains separate, through Readiness and Publication.</p>
              <ImportHistory api={api} revision={historyRevision} />
            </> : <>
              <h3>Generate the import package</h3><code>python -m tools.fixture_builder --config "{filename}" --output ./output/{workspace.active}/</code>
              <p>The CLI validates engineering values and creates ordered CSVs plus an import manifest. Run it from the repository root.</p>
            </>}
            <button onClick={() => setShowPreview(!showPreview)}>{showPreview ? 'Hide YAML' : 'Preview YAML'}</button>
            {showPreview && <pre>{yaml}</pre>}
          </div>
        </div>
        <ReferencePanel key={selected} doctype={selected} reference={reference}
          onCopy={copyRecord} copying={copying} />
        <input className="catalog-field-search" aria-label="Find a field" placeholder={view.table ? 'Show columns matching…' : 'Find a field by name…'} value={fieldSearch} onChange={e => setFieldSearch(e.target.value)} />
        {view.table ? <GridData.Provider value={{ catalog, reference, issues: cellIssues, undo, redo }}>
          <RecordGrid key={selected} doctype={selected} rows={rows} columnFilter={fieldSearch} onChange={replaceRows}
            copyRow={row => asNewRecord(selected, row)} rowIdPrefix={recordPrefix(selected)}
            focus={view.table && selection?.doctype === selected ? selection : null} onRename={followRename} />
        </GridData.Provider> : <>
          {!rows.length && <div className="catalog-empty"><h3>Add your first {shortName(selected)} record</h3><p>Use the current ERPNext fields below, or load an example to explore a complete product setup.</p></div>}
          {rows.map((row, index) => <section className="catalog-record" id={recordId(selected, index)} tabIndex={-1} key={index}>
            <div className="catalog-record-title"><h3>{recordName(selected, row, schema) || `New record ${index + 1}`}</h3>
              <button onClick={() => replaceRows([...rows, asNewRecord(selected, row)], { label: 'Duplicate record' })}>Duplicate</button>
              <button className="catalog-danger" onClick={() => replaceRows(rows.filter((_, i) => i !== index), { label: 'Remove record' })}>Remove</button></div>
            <RecordFields doctype={selected} row={row} catalog={catalog} reference={reference} filter={fieldSearch}
              onChange={next => replaceRows(rows.map((item, i) => i === index ? next : item), { label: 'Edit record', key: `form:${selected}[${index}]` })} />
          </section>)}
        </>}
      </main>
    </div>
    </fieldset>
    {confirm && <ConfirmDialog confirm={confirm} onClose={() => setConfirm(null)} />}
    {cloneOpen && <CloneFamilyDialog catalog={catalog} product={product} reference={reference} api={api} onApply={addFamily} onClose={() => setCloneOpen(false)} />}
    {generateOpen && <GenerateRowsDialog doctype={selected} catalog={catalog} reference={reference} onApply={addGenerated}
      onSaveRecipe={recipe => setCatalog(withRecipe(catalog, selected, recipe.name, recipe), { label: 'Save recipe' })}
      onDeleteRecipe={name => setCatalog(withRecipe(catalog, selected, name, null), { label: 'Delete recipe' })}
      onClose={() => setGenerateOpen(false)} />}
    {newOpen && <NewProductDialog product={product} productType={workspace.active} starters={starters} reference={reference}
      onApply={startProduct} onDelete={id => saveStarters(savedStarters.filter(item => item.id !== id))} onClose={() => setNewOpen(false)} />}
    {saveStarterOpen && <SaveStarterDialog catalog={catalog} product={product} onSave={saveStarter} onClose={() => setSaveStarterOpen(false)} />}
    {findOpen && <FindReplaceDialog catalog={catalog} reference={reference} doctype={selected} onApply={replaceAll} onClose={() => setFindOpen(false)} />}
  </div>;
}
