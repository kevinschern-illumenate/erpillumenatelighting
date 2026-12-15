import { lazy, startTransition, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import * as model from './changeset-model.js';
import { localFindings } from './checks.js';
import { indexFindings, recordLevel } from './findings-model.js';
import { review } from './diff-model.js';
import { deactivateField, editableField, identity, namedValues, naming } from './schema-model.js';
import { duplicateValues } from './sheet-model.js';
import { groupByDoctype, notifyParent, openList, parentMessage, startRequest } from './embed-bridge.js';
import { emptyMedia } from './media-model.js';
import { cleanUsage, emptyUsage, noteUsage } from './usage-model.js';
import { pushRecent, togglePin, typing } from './palette-model.js';
import { hasOldWork } from './file-model.js';
import { JsonListContext, LinkContext, PickFileContext, UploadContext } from './FieldInput.jsx';
import { applyReplace } from './rename-model.js';
import Grid from './Grid.jsx';
import Inspector from './Inspector.jsx';
import Review from './Review.jsx';
import { ChangesetsDialog, Explorer, Omnibox, OpenDialog } from './Explorer.jsx';
import { BulkDialog, Progress, RevertDialog, ShareDialog } from './Power.jsx';
import { Drawer, Menu, MenuItem, MenuSeparator, Splitter, TextSize } from './Layout.jsx';
import { clampInspector, DEFAULT_INSPECTOR, defaultFont, emptyPrefs, layoutMode, RAIL, readPrefs, sizeVars, SPLITTER, writePrefs } from './layout-model.js';
import { TWO_COLUMNS_AT } from './inspector-model.js';

// Autosave waits for a real pause: a short one (0.8 s) saved mid-thought and the redraw that
// followed got in the way of the next keystroke. Ctrl+S, leaving the page, Review and Apply
// still save at once.
const SAVE_DELAY = 2000;
const CHECK_DELAY = 1500;
const COALESCE_MS = 1500;
const HISTORY = 100;
const LOAD_CHUNK = 200;
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const time = at => (at ? new Date(at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '');
const short = doctype => doctype.replace(/^ilL-/, '');
const FAMILY_ROOT = doctype => doctype.endsWith('-Template') || doctype === 'ilL-Webflow-Product';
const POLL_MS = 1000;
const recordKey = (doctype, name) => `${doctype}\n${name}`;

// Dialogs load on first use, so the entry bundle stays inside its budget (speed PDR SD5).
const loadTools = () => import('./Tools.jsx');
const loadTables = () => import('./TableDialogs.jsx');
const later = (load, name) => lazy(() => load().then(module => ({ default: module[name] })));
const RecipesDialog = later(loadTools, 'RecipesDialog');
const CloneDialog = later(loadTools, 'CloneDialog');
const FamilyRecipeDialog = later(loadTools, 'FamilyRecipeDialog');
const loadPalette = () => import('./Palette.jsx');
const Palette = later(loadPalette, 'Palette');
const ShortcutsSheet = later(loadPalette, 'ShortcutsSheet');
const GenerateDialog = later(loadTools, 'GenerateDialog');
const FindReplaceDialog = later(loadTools, 'FindReplaceDialog');
const MediaDialog = later(loadTools, 'MediaDialog');
const FilesDialog = later(loadTools, 'FilesDialog');
const CopyTableDialog = later(loadTables, 'CopyTableDialog');
const PickRowsDialog = later(loadTables, 'PickRowsDialog');
const TableAcrossDialog = later(loadTables, 'TableAcrossDialog');
const FieldAcrossDialog = later(loadTables, 'FieldAcrossDialog');
const JsonListDialog = later(loadTables, 'JsonListDialog');
const loadSets = () => import('./SetDialogs.jsx');
const ApplySetDialog = later(loadSets, 'ApplySetDialog');
const SaveSetDialog = later(loadSets, 'SaveSetDialog');
const SetDrift = later(loadSets, 'SetDrift');
const loadCompare = () => import('./CompareDialogs.jsx');
const CompareDialog = later(loadCompare, 'CompareDialog');
const RelatedDialog = later(loadCompare, 'RelatedDialog');
const loadLifecycle = () => import('./LifecycleDialogs.jsx');
const RetireDialog = later(loadLifecycle, 'RetireDialog');
const StatusDialog = later(loadLifecycle, 'StatusDialog');
const loadMedia = () => import('./MediaCopyDialogs.jsx');
const MatchFilesDialog = later(loadMedia, 'MatchFilesDialog');
const PickFileDialog = later(loadMedia, 'PickFileDialog');
const TextDialog = later(loadMedia, 'TextDialog');
const FillDialog = later(loadMedia, 'FillDialog');
const ReadinessDialog = later(() => import('./ReadinessDialog.jsx'), 'ReadinessDialog');

function chunks(list, size) {
  const out = [];
  for (let i = 0; i < list.length; i += size) out.push(list.slice(i, i + size));
  return out;
}

/** The Studio. `api` is api.js's client; `win` is the window (a stand-in in tests). */
export default function App({ api, options = {}, win = window }) {
  const [schema, setSchema] = useState({ doctypes: {} });
  const schemaRef = useRef(schema);
  const [doctypes, setDoctypes] = useState(null);
  const [doctypesError, setDoctypesError] = useState('');
  const [state, setStateRaw] = useState(model.emptyState);
  const stateRef = useRef(state);
  const history = useRef({ past: [], future: [], coalesce: null, at: 0 });
  const [changeset, setChangesetRaw] = useState(null);
  const changesetRef = useRef(null);
  const [saveInfo, setSaveInfo] = useState({ phase: 'idle' });
  const [run, setRun] = useState(null);
  const [checking, setChecking] = useState(false);
  const [active, setActiveRaw] = useState(null);
  const activeRef = useRef(null);
  const [selected, setSelected] = useState(null);
  const [dialog, setDialog] = useState(null);
  const [notice, setNotice] = useState(null);
  const [busy, setBusy] = useState('');
  const [titleDraft, setTitleDraft] = useState(null);
  const [media, setMediaRaw] = useState(emptyMedia);
  const mediaRef = useRef(media);
  // What this changeset is made with (SD6): recipes and sets used, bulk edits, cells typed.
  const usageRef = useRef(emptyUsage());
  const typedCells = useRef(new Set());
  // ---- layout (tablet PDR 4.1, 4.4, 4.6): the mode follows the Studio's own width (in the Command
  // Center that is the iframe's), and preferences are kept per device.
  const rootRef = useRef(null);
  const mainRef = useRef(null);
  const [width, setWidth] = useState(() => win.innerWidth || 0);
  const [mainWidth, setMainWidth] = useState(0);
  const mode = layoutMode(width);
  const modeRef = useRef(mode);
  modeRef.current = mode;
  const touch = useMemo(() => { try { return Boolean(win.matchMedia?.('(pointer: coarse)').matches); } catch { return false; } }, [win]);
  const [prefs, setPrefs] = useState(() => { try { return readPrefs(win.localStorage); } catch { return emptyPrefs(); } });
  const [dragWidth, setDragWidth] = useState(null);
  const [drawer, setDrawer] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [view, setView] = useState('grid');
  const [keyboard, setKeyboard] = useState(null);
  const [allBanners, setAllBanners] = useState(false);
  const [offerOld, setOfferOld] = useState(() => { try { return hasOldWork(win.localStorage); } catch { return false; } });
  const [progress, setProgress] = useState(null);
  const [overlaps, setOverlaps] = useState(() => new Map());
  // The readiness worklist's store (made by its dialog on first use) and its error count for the toolbar.
  const readinessRef = useRef(null);
  const [readinessBadge, setReadinessBadge] = useState(null);
  const overlapKeys = useRef('');
  const runningRef = useRef(false);
  const dirty = useRef(false);
  const pendingTitle = useRef(null);
  const saveTimer = useRef(null);
  const checkTimer = useRef(null);
  const saving = useRef(null);
  const again = useRef(false);

  const readOnly = Boolean(changeset && !changeset.can_write);
  const setActive = doctype => {
    activeRef.current = doctype;
    setActiveRaw(doctype);
    // Recent DocTypes in the Explorer (K2).
    if (doctype) setPrefs(previous => { const recent = pushRecent(previous.recent, doctype); return recent === previous.recent ? previous : { ...previous, recent }; });
  };
  const say = (text, level = 'info') => setNotice(text ? { text, level, at: Date.now() } : null);

  // ------------------------------------------------------------ changeset and URL
  const adoptChangeset = useCallback(detail => {
    const previous = changesetRef.current;
    const next = detail ? {
      name: detail.name, title: detail.title ?? previous?.title ?? '', status: detail.status ?? previous?.status ?? 'Draft',
      revision: detail.revision ?? previous?.revision, can_write: detail.can_write ?? previous?.can_write ?? true,
      last_receipt: detail.last_receipt ?? previous?.last_receipt ?? null, owner: detail.owner ?? previous?.owner,
      reverts: detail.reverts ?? previous?.reverts ?? null, reverted_by: detail.reverted_by ?? previous?.reverted_by ?? null,
      assigned_to: detail.assigned_to ?? previous?.assigned_to ?? null,
    } : null;
    changesetRef.current = next;
    setChangesetRaw(next);
    try {
      const url = new URL(win.location.href);
      if (next) url.searchParams.set('changeset', next.name); else url.searchParams.delete('changeset');
      url.searchParams.delete('open');
      url.searchParams.delete('new');
      url.searchParams.delete('readiness');
      win.history.replaceState(win.history.state, '', url.toString());
    } catch { /* The address bar is a convenience. */ }
  }, [win]);

  // ------------------------------------------------------------ schema
  const ensureSchema = useCallback(async list => {
    const missing = [...new Set(list)].filter(doctype => doctype && !schemaRef.current.doctypes[doctype]);
    if (!missing.length) return schemaRef.current;
    const data = await api.schema(missing);
    const merged = { ...schemaRef.current, doctypes: { ...schemaRef.current.doctypes, ...data.doctypes } };
    schemaRef.current = merged;
    setSchema(merged);
    if (data.skipped?.length) say(`Not a catalog DocType you can edit here: ${data.skipped.join(', ')}`, 'warning');
    return merged;
  }, [api]);

  // ------------------------------------------------------------ saving and checking
  const scheduleCheck = useCallback(opsCount => {
    clearTimeout(checkTimer.current);
    if (!opsCount) { setRun(null); return; }
    checkTimer.current = setTimeout(async () => {
      const cs = changesetRef.current;
      if (!cs || !cs.can_write || dirty.current || saving.current) return; // A later save checks again.
      setChecking(true);
      try {
        const response = await api.run(cs.name, 'Validate', cs.revision);
        // A transition: typing that starts while the results draw is not held up by them.
        if (changesetRef.current?.name === cs.name && changesetRef.current.revision === response.revision) startTransition(() => setRun(response));
      } catch (error) {
        if (error.sessionExpired) setSaveInfo({ phase: 'error', message: error.message, session: true });
      } finally { setChecking(false); }
    }, CHECK_DELAY);
  }, [api]);

  /** Other open changesets that change the same records (R21). A hint only: failures are quiet. */
  const refreshOverlaps = useCallback(async (ops, force = false) => {
    const cs = changesetRef.current;
    const touched = (ops || []).filter(op => op.name).map(op => recordKey(op.doctype, op.name)).sort().join('|');
    if (!cs || !touched) { overlapKeys.current = ''; setOverlaps(new Map()); return; }
    if (!force && touched === overlapKeys.current) return;
    overlapKeys.current = touched;
    try {
      const data = await api.overlaps(cs.name);
      startTransition(() => setOverlaps(new Map(data.records.map(row => [recordKey(row.doctype, row.name), row.changesets]))));
    } catch { /* The hint can wait for the next save. */ }
  }, [api]);

  const save = useCallback(async () => {
    if (saving.current) { again.current = true; return saving.current; }
    clearTimeout(saveTimer.current);
    const attempt = (async () => {
      const cs = changesetRef.current;
      if (!dirty.current && pendingTitle.current === null) return true;
      if (cs && !cs.can_write) return false;
      const current = stateRef.current;
      const ops = model.toOps(current, schemaRef.current);
      const ui = model.serialize(current, { active: activeRef.current, usage: usageRef.current });
      const title = pendingTitle.current;
      const mediaNow = mediaRef.current;
      if (!cs && !ops.length && !mediaNow.rows.length) { dirty.current = false; setSaveInfo({ phase: 'idle' }); return true; } // Nothing worth keeping yet.
      dirty.current = false;
      pendingTitle.current = null;
      setSaveInfo({ phase: 'saving' });
      try {
        if (!cs) {
          adoptChangeset(await api.createChangeset({ title: title || undefined, ops, ui, media: mediaNow }));
        } else {
          const response = await api.saveChangeset({ name: cs.name, revision: cs.revision, ops, ui, title: title ?? undefined, media: mediaNow });
          if (!response.ok) {
            dirty.current = true;
            pendingTitle.current = title;
            setSaveInfo({ phase: 'stale', by: response.modified_by });
            return false;
          }
          adoptChangeset({ ...cs, ...response, can_write: cs.can_write });
        }
        setSaveInfo({ phase: 'saved', at: Date.now() });
        scheduleCheck(ops.length + mediaNow.rows.length);
        refreshOverlaps(ops);
        return true;
      } catch (error) {
        dirty.current = true;
        if (pendingTitle.current === null) pendingTitle.current = title;
        setSaveInfo({ phase: 'error', message: error.message, session: error.sessionExpired });
        return false;
      }
    })();
    saving.current = attempt;
    const ok = await attempt;
    saving.current = null;
    if (again.current) {
      again.current = false;
      if (ok && dirty.current) return save();
    }
    return ok;
  }, [api, adoptChangeset, scheduleCheck, refreshOverlaps]);

  const scheduleSave = useCallback(() => {
    clearTimeout(saveTimer.current);
    setSaveInfo(info => (info.phase === 'stale' ? info : { phase: 'pending' }));
    saveTimer.current = setTimeout(() => { save(); }, SAVE_DELAY);
  }, [save]);

  /** Replace the workspace. `record` keeps an undo step; `coalesce` merges typing into one step. */
  const commit = useCallback((next, { record = true, coalesce = null, markDirty = true } = {}) => {
    if (next === stateRef.current) return;
    const h = history.current;
    if (record) {
      const now = Date.now();
      if (!(coalesce && h.coalesce === coalesce && now - h.at < COALESCE_MS)) {
        h.past.push(stateRef.current);
        if (h.past.length > HISTORY) h.past.shift();
      }
      h.future = [];
      h.coalesce = coalesce;
      h.at = now;
    }
    stateRef.current = next;
    setStateRaw(next);
    if (markDirty) { dirty.current = true; scheduleSave(); }
  }, [scheduleSave]);

  const change = useCallback((fn, opts) => commit(fn(stateRef.current), opts), [commit]);

  const setMedia = useCallback((next, { markDirty = true } = {}) => {
    mediaRef.current = next;
    setMediaRaw(next);
    if (markDirty) { dirty.current = true; scheduleSave(); }
  }, [scheduleSave]);

  /** The changeset's name, creating it first when nothing was saved yet (for uploads). */
  const ensureChangeset = useCallback(async () => {
    await (saving.current || Promise.resolve());
    if (changesetRef.current) return changesetRef.current.name;
    const current = stateRef.current;
    const title = pendingTitle.current;
    pendingTitle.current = null;
    const detail = await api.createChangeset({ title: title || undefined, ops: model.toOps(current, schemaRef.current),
      ui: model.serialize(current, { active: activeRef.current, usage: usageRef.current }), media: mediaRef.current });
    adoptChangeset(detail);
    dirty.current = false;
    setSaveInfo({ phase: 'saved', at: Date.now() });
    return detail.name;
  }, [api, adoptChangeset]);

  const resetWorkspace = useCallback((next, usage = emptyUsage()) => {
    usageRef.current = usage;
    typedCells.current = new Set();
    clearTimeout(saveTimer.current);
    clearTimeout(checkTimer.current);
    dirty.current = false;
    pendingTitle.current = null;
    history.current = { past: [], future: [], coalesce: null, at: 0 };
    stateRef.current = next;
    setStateRaw(next);
    setRun(null);
    setSelected(null);
    setTitleDraft(null);
    setSaveInfo({ phase: 'idle' });
    mediaRef.current = emptyMedia();
    setMediaRaw(mediaRef.current);
    overlapKeys.current = '';
    setOverlaps(new Map());
  }, []);

  const newChangeset = useCallback(() => {
    resetWorkspace(model.emptyState());
    adoptChangeset(null);
    setActive(null);
    setDialog(null);
  }, [resetWorkspace, adoptChangeset]);

  /** Before changing an applied (read-only) changeset, start a new one. Returns true if it did. */
  const ensureWritable = useCallback(() => {
    const cs = changesetRef.current;
    if (!cs || cs.can_write) return false;
    const old = cs.title || cs.name;
    newChangeset();
    say(`Started a new changeset: "${old}" can no longer be changed.`);
    return true;
  }, [newChangeset]);

  // ------------------------------------------------------------ opening things
  /** Open existing records; `field` selects and focuses that field of the first. Returns the
   * records that could not be opened, or null when opening failed. */
  const openRecords = useCallback(async (doctype, names, { field = null } = {}) => {
    const list = openList((names || []).map(name => ({ doctype, name })));
    setDialog(null);
    if (!list.length) return;
    ensureWritable();
    setBusy(`Opening ${plural(list.length, `${short(doctype)} record`)}…`);
    try {
      await ensureSchema([doctype]);
      const failed = [];
      let firstKey = null;
      for (const part of chunks(list.map(row => row.name), LOAD_CHUNK)) {
        const response = await api.load(doctype, part);
        change(current => {
          const result = model.addExisting(current, doctype, response.records);
          failed.push(...result.failed);
          firstKey ||= result.added[0] || result.skipped[0] || null;
          return result.state;
        }, { coalesce: null });
      }
      setActive(doctype);
      if (firstKey) setSelected(field ? { key: firstKey, field, nonce: Date.now() } : { key: firstKey });
      if (firstKey && field && modeRef.current === 'narrow') setView('record');
      if (failed.length) say(`${plural(failed.length, 'record')} could not be opened: ${failed.map(row => `${row.name} (${row.error})`).slice(0, 5).join('; ')}`, 'warning');
      return failed;
    } catch (error) {
      say(error.message, 'error');
      return null;
    } finally { setBusy(''); }
  }, [api, change, ensureSchema, ensureWritable]);

  const addRecords = useCallback(async (doctype, valuesList = [{}]) => {
    setDialog(null);
    ensureWritable();
    try {
      const current = await ensureSchema([doctype]);
      let lastKey = null;
      change(state0 => {
        let next = state0;
        for (const values of valuesList) {
          const result = model.addNew(next, doctype, current, values);
          next = result.state;
          lastKey = result.key;
        }
        return next;
      });
      setActive(doctype);
      if (lastKey) setSelected({ key: lastKey });
    } catch (error) { say(error.message, 'error'); }
  }, [change, ensureSchema, ensureWritable]);

  /** "Item X not found": add X as a new record of that DocType, named so the link resolves. */
  const onAddMissing = useCallback(async ({ doctype, name }) => {
    const present = stateRef.current.records.find(entry => entry.kind === 'new' && entry.doctype === doctype && model.label(entry, schemaRef.current) === name);
    if (present) { setDialog(null); setActive(doctype); setSelected({ key: present.key, nonce: Date.now() }); return; }
    try {
      const current = await ensureSchema([doctype]);
      const values = namedValues(doctype, name, current);
      if (!values || !current.doctypes[doctype]) { say(`Add ${doctype} ${name} in the Desk: the Studio can't name it in advance.`, 'warning'); return; }
      await addRecords(doctype, [values]);
      say(`Added ${doctype} ${name}. Fill in its required fields, then apply both together.`);
    } catch (error) { say(error.message, 'error'); }
  }, [ensureSchema, addRecords]);

  /** Add new records of several DocTypes ([{doctype, values}]), from a recipe, a clone or a file. */
  const addMany = useCallback(async (records, title = '', used = {}) => {
    setDialog(null);
    if (!records.length) return;
    ensureWritable();
    if (used.recipe) usageRef.current = noteUsage(usageRef.current, 'recipes', used.recipe, { after: used.after, label: used.label || title });
    try {
      const doctypesInUse = [...new Set(records.map(row => row.doctype))];
      const current = await ensureSchema(doctypesInUse);
      const known = records.filter(row => current.doctypes[row.doctype]);
      let firstKey = null;
      change(state0 => known.reduce((next, row) => {
        const result = model.addNew(next, row.doctype, current, row.values);
        firstKey ||= result.key;
        return result.state;
      }, state0));
      if (title && !changesetRef.current && pendingTitle.current === null) pendingTitle.current = title;
      setActive(known[0]?.doctype || null);
      if (firstKey) setSelected({ key: firstKey });
      say(`Added ${plural(known.length, 'new record')}${known.length < records.length ? ` (${records.length - known.length} of DocTypes you can't edit here were left out)` : ''}. Review them, then apply.`);
    } catch (error) { say(error.message, 'error'); }
  }, [change, ensureSchema, ensureWritable]);

  /** Open every record of a template's or product's family. */
  const openFamily = useCallback(async (doctype, name) => {
    setBusy(`Finding the family of ${name}…`);
    try {
      const found = await api.family(doctype, name);
      const groups = groupByDoctype(found.nodes.map(node => ({ doctype: node.doctype, name: node.name })));
      setBusy('');
      for (const [target, names] of Object.entries(groups)) await openRecords(target, names);
      setActive(doctype);
      say(`Opened ${plural(found.nodes.length, 'record')} of the ${name} family${found.truncated ? ' (the family is larger; only the first part was opened)' : ''}${found.unreadable ? `; ${found.unreadable} could not be read` : ''}.`);
    } catch (error) { say(error.message, 'error'); } finally { setBusy(''); }
  }, [api, openRecords]);

  /** Records ticked in the readiness worklist; `field` focuses that field when only one is opened. */
  const openFromReadiness = useCallback(async (records, field = null) => {
    const list = openList(records);
    if (!list.length) return;
    const fresh = Boolean(changesetRef.current && !changesetRef.current.can_write);
    let complete = true;
    for (const [doctype, names] of Object.entries(groupByDoctype(list))) {
      const failed = await openRecords(doctype, names, { field: list.length === 1 ? field : null });
      if (!failed || failed.length) complete = false;
    }
    if (list.length > 1) setActive(list[0].doctype);
    // A failure or a new changeset already has its own notice; don't replace it.
    if (complete && !fresh && list.length > 1) say(`Opened ${plural(list.length, 'record')} from the readiness worklist. Readiness in the toolbar shows what is left.`);
  }, [openRecords]);
  /** After an Apply, read the reports the worklist has open again, so fixed records drop off. */
  const refreshReadiness = useCallback(() => {
    const store = readinessRef.current;
    if (store) import('./readiness-model.js').then(module => module.refreshLoaded(api, store)).catch(() => {});
  }, [api]);

  const openChangeset = useCallback(async name => {
    setDialog(null);
    if (!name) return;
    if (dirty.current) await save();
    setBusy('Opening changeset…');
    try {
      const detail = await api.changeset(name);
      const restored = model.restore(detail.ui, detail.ops);
      await ensureSchema(restored.state.records.map(entry => entry.doctype));
      let next = restored.state;
      const failed = [];
      for (const [doctype, names] of Object.entries(restored.reload)) {
        for (const part of chunks(names, LOAD_CHUNK)) {
          const response = await api.load(doctype, part);
          const result = model.adoptLoaded(next, doctype, response.records);
          next = result.state;
          failed.push(...result.failed);
        }
      }
      next = { ...next, records: next.records.filter(entry => !entry.pending) };
      resetWorkspace(next, cleanUsage(detail.ui?.usage));
      if (detail.media) { mediaRef.current = { rows: detail.media.rows || [], zip: detail.media.zip || null }; setMediaRaw(mediaRef.current); }
      adoptChangeset(detail);
      const doctypesInUse = model.doctypeSummary(next).map(row => row.doctype);
      setActive(doctypesInUse.includes(detail.ui?.active) ? detail.ui.active : doctypesInUse[0] || null);
      if (detail.validation && detail.validation.revision === detail.revision) setRun(detail.validation);
      else if (detail.can_write) scheduleCheck(model.toOps(next, schemaRef.current).length + (detail.media?.rows?.length || 0));
      refreshOverlaps(detail.ops, true);
      if (failed.length) say(`${plural(failed.length, 'record')} in this changeset no longer open: ${failed.map(row => row.name).slice(0, 5).join(', ')}`, 'warning');
      else say('');
    } catch (error) {
      say(error.message, 'error');
    } finally { setBusy(''); }
  }, [api, save, ensureSchema, resetWorkspace, adoptChangeset, scheduleCheck, refreshOverlaps]);

  // ------------------------------------------------------------ editing
  const note = useCallback((kind, name = '', extra = {}) => { usageRef.current = noteUsage(usageRef.current, kind, name, extra); }, []);
  const onEdit = useCallback((edits, opts = {}) => {
    if (changesetRef.current && !changesetRef.current.can_write) return;
    change(current => model.edit(current, edits), { coalesce: opts.coalesce || null });
    // A cell typed by hand counts once however many keystrokes it took; many cells at once are bulk.
    if (edits.length > 1) note('bulk');
    else if (edits[0] && !typedCells.current.has(`${edits[0].key}\n${edits[0].field}`)) {
      typedCells.current.add(`${edits[0].key}\n${edits[0].field}`);
      note('typed');
    }
  }, [change, note]);
  const onAddRows = useCallback(valuesList => {
    if (activeRef.current) addRecords(activeRef.current, valuesList);
  }, [addRecords]);
  const onSelect = useCallback((key, field = null, reveal = false) => {
    setSelected(previous => (previous?.key === key && previous?.field === field && !reveal ? previous : { key, field, nonce: reveal ? Date.now() : previous?.nonce }));
    if (reveal && modeRef.current === 'narrow') setView('record');
  }, []);
  /** The previous or next record of the selected record's DocType (Inspector arrows, Ctrl/Cmd+↑/↓). */
  const step = useCallback(delta => {
    setSelected(previous => {
      const entry = previous && model.find(stateRef.current, previous.key);
      if (!entry) return previous;
      const list = stateRef.current.records.filter(item => item.doctype === entry.doctype && item.values);
      const next = list[list.findIndex(item => item.key === entry.key) + delta];
      return next ? { key: next.key, field: null, nonce: Date.now() } : previous;
    });
  }, []);
  const onBulk = useCallback((action, keys) => {
    if (action === 'revert') change(current => keys.reduce((next, key) => model.revertRecord(next, key), current));
    if (action === 'remove') { change(current => model.remove(current, keys)); say(`Removed ${plural(keys.length, 'row')} from the changeset. Ctrl+Z brings them back.`); }
    if (action === 'deactivate') {
      let skipped = 0;
      change(current => keys.reduce((next, key) => {
        const entry = model.find(next, key);
        if (entry?.kind !== 'existing' || !deactivateField(entry.doctype, schemaRef.current)) { skipped += 1; return next; }
        return model.setDeactivate(next, key, true);
      }, current));
      if (skipped) say(`${plural(skipped, 'row')} skipped: only existing records with an Is Active, Disabled or Enabled field can be deactivated.`, 'warning');
    }
  }, [change]);
  /** A Steps recipe's plan (speed PDR C3): open, change, deactivate and create in one undoable step. */
  const onPlan = useCallback(async (plan, title = '', used = {}) => {
    setDialog(null);
    ensureWritable();
    if (used.recipe) usageRef.current = noteUsage(usageRef.current, 'recipes', used.recipe, { after: used.after, label: used.label || title });
    try {
      const { applyPlan, planCounts } = await import('./steps-model.js');
      const touched = [...new Set([...Object.keys(plan.opened || {}), ...plan.creates.map(row => row.doctype), ...plan.edits.map(row => row.doctype)])];
      const current = await ensureSchema(touched);
      const creates = plan.creates.filter(row => current.doctypes[row.doctype]);
      change(state0 => applyPlan(state0, current, { ...plan, creates }));
      if (title && !changesetRef.current && pendingTitle.current === null) pendingTitle.current = title;
      const first = creates[0]?.doctype || Object.keys(plan.opened || {})[0];
      if (first) setActive(first);
      const left = plan.creates.length - creates.length;
      say(`${title ? `${title}: ` : ''}${planCounts({ ...plan, creates }).sentence}.${left ? ` ${plural(left, 'record')} of DocTypes you can't edit here were left out.` : ''} Review, then apply.`, left ? 'warning' : 'info');
    } catch (error) { say(error.message, 'error'); }
  }, [change, ensureSchema, ensureWritable]);
  // Child-table tools (speed PDR A2-A4) and Duplicate rows (D2).
  const onTableTool = useCallback((kind, record, table) => {
    const entry = model.find(stateRef.current, record);
    if (!entry) return;
    setDialog({ type: kind === 'pick' ? 'table-pick' : 'table-copy', doctype: entry.doctype, table, targets: [record] });
  }, []);
  const onGridTool = useCallback((kind, payload) => {
    const doctype = activeRef.current;
    if (kind === 'duplicate') {
      const list = payload.keys.map(key => model.find(stateRef.current, key)).filter(Boolean);
      if (!list.length) { say('Select or check the rows to duplicate.', 'warning'); return; }
      const prompt = naming(list[0].doctype, schemaRef.current).kind === 'prompt';
      addRecords(list[0].doctype, list.map(entry => duplicateValues(entry.doctype, entry.values, schemaRef.current)));
      say(`Duplicated ${plural(list.length, 'row')} as new records${prompt ? '; give each a name before applying' : ''}.`);
    }
    if (kind === 'across') setDialog({ type: 'table-across', doctype, table: payload.table, keys: payload.keys });
    if (kind === 'set') setDialog({ type: 'set-apply', doctype, keys: payload.keys });
    if (kind === 'copy') setDialog({ type: 'table-copy', doctype, table: payload.table, targets: payload.keys || payload.targets });
    if (kind === 'compare') setDialog({ type: 'compare', doctype, keys: payload.keys });
    if (kind === 'related') setDialog({ type: 'related', doctype, keys: payload.keys });
    if (kind === 'status') setDialog({ type: 'status', doctype, keys: payload.keys });
    if (kind === 'fill') setDialog({ type: 'fill', doctype, keys: payload.keys, field: payload.field, pattern: payload.pattern });
  }, [addRecords]);
  // Retire family (LC1): open every record of the plan, then retire them in one undoable change.
  const onRetire = useCallback(async ({ records, rename, label }) => {
    setDialog(null);
    try {
      const groups = groupByDoctype(records);
      for (const [doctype, names] of Object.entries(groups)) await openRecords(doctype, names);
      const current = await ensureSchema(Object.keys(groups));
      const { retire } = await import('./lifecycle-model.js');
      let outcome = null;
      change(state0 => { outcome = retire(state0, current, records, { rename }); return outcome.state; });
      const first = records[0];
      if (first) setActive(first.doctype);
      say(`Retire ${label}: ${plural(outcome.retired, 'record')} to retire${outcome.renamed ? `, ${outcome.renamed} renamed to zzz_` : ''}${outcome.missing.length ? `; ${plural(outcome.missing.length, 'record')} could not be opened` : ''}. Review, then apply; Ctrl+Z undoes it.`,
        outcome.missing.length ? 'warning' : 'info');
    } catch (error) { say(error.message, 'error'); }
  }, [change, ensureSchema, openRecords]);
  // Change status (LC3): edits plus deactivations, as one undoable change.
  const onStatus = useCallback((plan, label) => {
    setDialog(null);
    change(state0 => {
      let next = plan.edits.length ? model.edit(state0, plan.edits) : state0;
      for (const key of plan.deactivate) next = model.setDeactivate(next, key, true);
      for (const key of plan.reactivate) next = model.setDeactivate(next, key, false);
      return next;
    });
    const total = plan.edits.length + plan.deactivate.length + plan.reactivate.length;
    say(`${label}: ${plural(total, 'record')} changed${plan.skipped.length ? `; ${plan.skipped.length} left out (see why in the dialog)` : ''}. Ctrl+Z undoes it.`, plan.skipped.length ? 'warning' : 'info');
  }, [change]);
  // Bring in line (B3): table edits by key, new relationship records, and the extra ones opened and
  // deactivated, as one undoable change.
  const onBringInLine = useCallback(async ({ edits = [], creates = [], removes = [] }, label) => {
    setDialog(null);
    ensureWritable();
    try {
      const { applyPlan } = await import('./steps-model.js');
      const opened = {};
      for (const doctype of new Set(removes.map(row => row.doctype))) {
        const names = removes.filter(row => row.doctype === doctype).map(row => row.name);
        opened[doctype] = [];
        for (const part of chunks(names, LOAD_CHUNK)) opened[doctype].push(...(await api.load(doctype, part)).records);
      }
      const current = await ensureSchema([...new Set([...Object.keys(opened), ...creates.map(row => row.doctype)])]);
      const known = creates.filter(row => current.doctypes[row.doctype]);
      change(state0 => applyPlan(edits.length ? model.edit(state0, edits) : state0, current, { opened, edits: [], creates: known, deactivate: removes }));
      const first = known[0]?.doctype || Object.keys(opened)[0];
      if (first) setActive(first);
      const parts = [known.length && `${plural(known.length, 'record')} to add`, removes.length && `${plural(removes.length, 'record')} to deactivate`,
        edits.length && `${plural(edits.length, 'table')} changed`].filter(Boolean);
      say(`${label}: ${parts.join(', ') || 'nothing to change'}. Review, then apply; Ctrl+Z undoes it.`);
    } catch (error) { say(error.message, 'error'); }
  }, [api, change, ensureSchema, ensureWritable]);
  const onSets = useCallback((action, key) => {
    const entry = model.find(stateRef.current, key);
    if (entry) setDialog({ type: action === 'save' ? 'set-save' : 'set-apply', doctype: entry.doctype, keys: [key] });
  }, []);
  const onViews = useCallback(list => {
    const doctype = activeRef.current;
    setPrefs(previous => ({ ...previous, views: { ...previous.views, [doctype]: list } }));
  }, []);
  const onTableApply = useCallback((edits, label, skipped = 0) => {
    setDialog(null);
    if (!edits.length) return;
    onEdit(edits, { label });
    say(`${label}.${skipped ? ` ${plural(skipped, 'row')} already there were skipped.` : ''} Ctrl+Z undoes it.`);
  }, [onEdit]);
  const onReload = useCallback(async key => {
    const entry = model.find(stateRef.current, key);
    if (!entry || entry.kind !== 'existing') return;
    try {
      const response = await api.load(entry.doctype, [entry.name]);
      const live = response.records[0];
      if (!live || live.error) { say(`${entry.name}: ${live?.error || 'could not be loaded'}`, 'error'); return; }
      change(current => model.rebase(current, key, live));
      setRun(previous => (previous ? { ...previous, conflicts: Object.fromEntries(Object.entries(previous.conflicts || {}).filter(([id]) => id !== key)) } : previous));
      say(`Reloaded ${entry.name} from ERPNext; your edits are kept on top.`);
    } catch (error) { say(error.message, 'error'); }
  }, [api, change]);
  const onResolve = useCallback((key, field, choice, theirs) => {
    change(current => model.resolveConflict(current, key, field, choice, theirs));
    setRun(previous => {
      if (!previous) return previous;
      const conflicts = { ...(previous.conflicts || {}) };
      if (conflicts[key]) { const rest = { ...conflicts[key] }; delete rest[field]; conflicts[key] = rest; }
      const results = (previous.results || []).map(row => (row.id === key && row.conflicts ? { ...row, conflicts: Object.fromEntries(Object.entries(row.conflicts).filter(([name]) => name !== field)) } : row));
      return { ...previous, conflicts, results, findings: (previous.findings || []).filter(item => !(item.op === key && item.field === field && /Changed in ERPNext/.test(item.message))) };
    });
  }, [change]);

  const undo = useCallback(() => {
    const h = history.current;
    if (!h.past.length || (changesetRef.current && !changesetRef.current.can_write)) return;
    h.future.push(stateRef.current);
    const previous = h.past.pop();
    h.coalesce = null;
    commit(previous, { record: false });
  }, [commit]);
  const redo = useCallback(() => {
    const h = history.current;
    if (!h.future.length || (changesetRef.current && !changesetRef.current.can_write)) return;
    h.past.push(stateRef.current);
    const next = h.future.pop();
    h.coalesce = null;
    commit(next, { record: false });
  }, [commit]);

  /** Poll a background run every second until it is done (R20). */
  const waitForJob = useCallback(async (name, alive = () => true) => {
    while (alive()) {
      const info = await api.runStatus(name);
      if (info.response) return info.response;
      if (info.stale) throw new Error('The background run stopped without finishing. Nothing was saved: run it again.');
      setProgress(info.job);
      await new Promise(resolve => win.setTimeout(resolve, POLL_MS));
    }
    return null;
  }, [api, win]);

  const runMode = useCallback(async (mode, { background = false } = {}) => {
    clearTimeout(checkTimer.current);
    if (dirty.current || pendingTitle.current !== null || saving.current) {
      await (saving.current || Promise.resolve());
      if (!(await save())) throw new Error('The changeset could not be saved first. Check the message at the top and try again.');
    }
    const cs = changesetRef.current;
    if (!cs) throw new Error('Nothing to apply yet.');
    let response = await api.run(cs.name, mode, cs.revision, background);
    if (response.queued) {
      runningRef.current = true;
      setProgress(response.job);
      if (mode === 'Apply') adoptChangeset({ ...cs, status: 'Applying', can_write: false });
      try {
        response = await waitForJob(cs.name);
      } finally { runningRef.current = false; setProgress(null); }
      if (mode === 'Apply' && response.status !== 'Applied') adoptChangeset({ ...changesetRef.current, status: 'Draft', can_write: true });
    }
    setRun(response);
    if (response.status === 'Applied') {
      adoptChangeset({ ...cs, status: 'Applied', can_write: false, last_receipt: response.receipt });
      notifyParent(win, { type: 'applied', changeset: cs.name, receipt: response.receipt });
      refreshReadiness();
    }
    return response;
  }, [api, save, adoptChangeset, win, waitForJob, refreshReadiness]);

  // A changeset opened while it applies in the background: follow it, then show the result.
  useEffect(() => {
    if (changeset?.status !== 'Applying' || runningRef.current) return undefined;
    let live = true;
    const name = changeset.name;
    (async () => {
      try {
        const response = await waitForJob(name, () => live);
        if (!live || !response) return;
        setProgress(null);
        await openChangeset(name);
        if (response.status === 'Applied') refreshReadiness();
        say(response.status === 'Applied' ? 'The background apply finished.' : `The background apply ended: ${response.status}. ${(response.errors || []).join(' ')}`, response.status === 'Applied' ? 'info' : 'warning');
      } catch (error) { if (live) say(error.message, 'error'); }
    })();
    return () => { live = false; };
  }, [changeset?.status, changeset?.name, waitForJob, openChangeset, refreshReadiness]);

  const onRevertMade = useCallback(async made => {
    setDialog(null);
    await openChangeset(made.name);
    const notes = made.notes || [];
    say(`${made.existing ? 'Opened the revert changeset already started' : 'Made a revert changeset'}: review it, then apply.${notes.length ? ` ${notes.join(' · ')}` : ''}`, notes.length ? 'warning' : 'info');
  }, [openChangeset]);

  const onAddBulk = useCallback(bulk => {
    setDialog(null);
    if (ensureWritable()) say('Started a new changeset for the bulk change.');
    change(current => model.addBulk(current, bulk).state);
    note('bulk');
    say(`Added: set ${Object.keys(bulk.set).join(', ')} on ${plural(bulk.expected, `${short(bulk.doctype)} record`)}. It shows in Review & apply.`);
  }, [change, ensureWritable, note]);

  const onReplace = useCallback(chosen => {
    setDialog(null);
    let renamed = [];
    change(current => {
      const result = applyReplace(current, schemaRef.current, chosen);
      renamed = result.renamed;
      return result.state;
    });
    say(`Replaced ${plural(chosen.length, 'value')}${renamed.length ? `; ${plural(renamed.length, 'record')} renamed with their links` : ''}. Ctrl+Z undoes it.`);
  }, [change]);

  const onImport = useCallback(async result => {
    setDialog(null);
    if (!result.ops.length && !result.media?.rows?.length) { say('The file has no changes to import.', 'warning'); return; }
    if (dirty.current) await save();
    setBusy('Importing…');
    try {
      const detail = await api.createChangeset({ title: result.title || 'Imported', ops: result.ops, media: result.media || undefined });
      setBusy('');
      await openChangeset(detail.name);
      say(`Imported ${plural(result.ops.length, 'change')} into a new changeset${result.skipped?.length ? `. Left out: ${result.skipped.slice(0, 3).join('; ')}` : ''}.`, result.skipped?.length ? 'warning' : 'info');
    } catch (error) { say(error.message, 'error'); } finally { setBusy(''); }
  }, [api, save, openChangeset]);

  const lookupLocal = useCallback((doctype, name) => {
    const entry = stateRef.current.records.find(item => item.doctype === doctype && item.values
      && (item.kind === 'existing' ? item.name === name : identity(doctype, item.values, schemaRef.current) === name));
    return entry ? entry.values : undefined;
  }, []);

  const loadImpact = useCallback(async () => {
    if (dirty.current || saving.current) await save();
    const cs = changesetRef.current;
    return cs ? api.impact(cs.name) : { products: [] };
  }, [api, save]);

  const upload = useCallback(async file => api.upload(await ensureChangeset(), file), [api, ensureChangeset]);
  // Reuse a file already on the site (G2): the dialog resolves the Attach input's promise.
  const pickFile = useCallback(field => new Promise(resolve => setDialog({ type: 'pick-file', field, resolve })), []);
  const editJsonList = useCallback((field, value) => new Promise(resolve => setDialog({ type: 'json-list', field, value, resolve })), []);

  const afterApply = useCallback(choice => {
    const results = run?.results || [];
    const existing = stateRef.current.records.filter(entry => entry.kind === 'existing').map(entry => ({ doctype: entry.doctype, name: entry.name }));
    newChangeset();
    if (choice === 'continue') {
      const records = openList([...existing.filter(row => !results.some(result => result.old_name === row.name && result.doctype === row.doctype)),
        ...results.filter(row => !row.where && ['created', 'updated', 'deactivated', 'renamed', 'unchanged'].includes(row.status) && row.name)
        .map(row => ({ doctype: row.doctype, name: row.name }))]);
      (async () => {
        for (const [doctype, names] of Object.entries(groupByDoctype(records))) await openRecords(doctype, names);
      })();
    }
  }, [run, newChangeset, openRecords]);

  const linkSearch = useMemo(() => {
    const unsupported = new Set();
    return {
      async search(target, txt, signal) {
        const own = stateRef.current.records.filter(entry => entry.kind === 'new' && entry.doctype === target)
          .map(entry => model.label(entry, schemaRef.current)).filter(name => name && !name.startsWith('New '));
        if (unsupported.has(target)) return own;
        try {
          const data = await api.search(target, { txt, pageLength: 20, signal });
          return [...new Set([...own, ...data.rows.map(row => row.name)])];
        } catch (error) {
          if (error.status && error.status !== 401) unsupported.add(target);
          return own;
        }
      },
    };
  }, [api]);

  // ------------------------------------------------------------ start, keys, frame
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    api.doctypes().then(setDoctypes, error => setDoctypesError(error.message));
    const request = startRequest(win.location.search);
    (async () => {
      if (request.changeset) await openChangeset(request.changeset);
      for (const [doctype, names] of Object.entries(groupByDoctype(request.open))) await openRecords(doctype, names);
      if (request.create) await addRecords(request.create);
      if (request.readiness) setDialog({ type: 'readiness' });
    })();
    notifyParent(win, { type: 'ready' });
  }, [api, win, openChangeset, openRecords, addRecords]);

  useEffect(() => {
    const onKey = event => {
      if (dialog) return;
      const mod = event.ctrlKey || event.metaKey;
      // K3: ? shows the shortcuts, unless it is being typed into a field.
      if (!mod && event.key === '?' && !typing(event.target)) { event.preventDefault(); setDialog({ type: 'shortcuts' }); return; }
      if (!mod) return;
      const key = event.key.toLowerCase();
      if (key === 'k') { event.preventDefault(); setDialog({ type: 'palette' }); return; }
      if ((key === 'arrowup' || key === 'arrowdown') && !event.target?.closest?.('.grid-scroll, textarea')) {
        event.preventDefault();
        step(key === 'arrowup' ? -1 : 1);
        return;
      }
      if (key === 'z' && !event.shiftKey) { event.preventDefault(); undo(); }
      else if (key === 'y' || (key === 'z' && event.shiftKey)) { event.preventDefault(); redo(); }
      else if (key === 's') { event.preventDefault(); save(); }
    };
    const onUnload = event => {
      if (dirty.current || saving.current) { event.preventDefault(); event.returnValue = ''; }
    };
    const onMessage = event => {
      const data = parentMessage(event, win);
      if (!data) return;
      if (data.type === 'open') for (const [doctype, names] of Object.entries(groupByDoctype(openList(data.records)))) openRecords(doctype, names);
      if (data.type === 'new' && typeof data.doctype === 'string') addRecords(data.doctype);
    };
    win.addEventListener('keydown', onKey);
    win.addEventListener('beforeunload', onUnload);
    win.addEventListener('message', onMessage);
    return () => {
      win.removeEventListener('keydown', onKey);
      win.removeEventListener('beforeunload', onUnload);
      win.removeEventListener('message', onMessage);
    };
  }, [win, dialog, undo, redo, save, step, openRecords, addRecords]);

  // ---- layout effects: measure, keep preferences, follow the on-screen keyboard
  useEffect(() => {
    const element = rootRef.current;
    if (!element) return undefined;
    const measure = () => {
      setWidth(element.clientWidth);
      if (mainRef.current) setMainWidth(mainRef.current.clientWidth);
    };
    measure();
    if (typeof win.ResizeObserver !== 'function') {
      win.addEventListener('resize', measure);
      return () => win.removeEventListener('resize', measure);
    }
    const observer = new win.ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [win]);
  useEffect(() => { try { writePrefs(win.localStorage, prefs); } catch { /* No storage: defaults next time. */ } }, [win, prefs]);
  useEffect(() => {
    // While the on-screen keyboard is up, the Studio fits above it and the focused field stays in view.
    const viewport = win.visualViewport;
    if (!viewport || !touch) return undefined;
    const onResize = () => {
      const open = win.innerHeight - viewport.height > 120;
      setKeyboard(open ? Math.round(viewport.height) : null);
      const focused = win.document.activeElement;
      if (open && focused && rootRef.current?.contains(focused)) win.setTimeout(() => focused.scrollIntoView?.({ block: 'nearest' }), 60);
    };
    viewport.addEventListener('resize', onResize);
    return () => viewport.removeEventListener('resize', onResize);
  }, [win, touch]);
  useEffect(() => { if (mode === 'wide') { setDrawer(false); setSearchOpen(false); } }, [mode]);

  useEffect(() => {
    notifyParent(win, { type: 'dirty', dirty: ['pending', 'saving', 'error', 'stale'].includes(saveInfo.phase) });
  }, [win, saveInfo.phase]);

  // ------------------------------------------------------------ derived
  const local = useMemo(() => localFindings(state, schema), [state, schema]);
  const keys = useMemo(() => new Set([...state.records.map(entry => entry.key), ...(state.bulk || []).map(item => item.key)]), [state]);
  const index = useMemo(() => indexFindings(local, run, keys), [local, run, keys]);
  const counts = useMemo(() => model.counts(state), [state]);
  const summary = useMemo(() => model.doctypeSummary(state), [state]);
  const activeEntries = useMemo(() => state.records.filter(entry => entry.doctype === active && entry.values), [state, active]);
  const selectedEntry = selected ? model.find(state, selected.key) : null;
  const doctypeNames = useMemo(() => (doctypes || []).map(row => row.doctype), [doctypes]);
  const authorable = useMemo(() => {
    const names = new Set((doctypes || []).map(row => row.doctype));
    return doctype => names.has(doctype);
  }, [doctypes]);
  const canCreate = doctype => Boolean((doctypes || []).find(row => row.doctype === doctype)?.can_create);
  const RANK = { '': 0, warning: 1, error: 2, conflict: 3 };
  const tabLevel = doctype => state.records.filter(entry => entry.doctype === doctype)
    .map(entry => recordLevel(index, entry.key)).reduce((worst, level) => (RANK[level] > RANK[worst] ? level : worst), '');

  useEffect(() => {
    if (active && !summary.some(row => row.doctype === active)) setActive(summary[0]?.doctype || null);
    if (!active && summary.length) setActive(summary[0].doctype);
  }, [summary, active]);
  useEffect(() => {
    if (selected && !keys.has(selected.key)) setSelected(null);
  }, [keys, selected]);

  const locate = useCallback((key, field = null) => {
    const entry = model.find(stateRef.current, key);
    if (!entry) return;
    setDialog(null);
    setActive(entry.doctype);
    setSelected({ key, field, nonce: Date.now() });
    if (modeRef.current === 'narrow') setView('record');
  }, []);

  const closeTab = doctype => {
    const rows = stateRef.current.records.filter(entry => entry.doctype === doctype);
    if (rows.some(model.isChanged)) { say(`Revert or apply the ${short(doctype)} changes before closing the tab.`, 'warning'); return; }
    change(current => model.remove(current, rows.map(entry => entry.key)));
  };

  const saveText = {
    idle: changeset ? '' : 'Not saved yet: the first change creates a changeset',
    pending: 'Unsaved changes…', saving: 'Saving…', saved: `Saved ${time(saveInfo.at)}`,
    error: `Not saved: ${saveInfo.message}`, stale: `Someone saved this changeset elsewhere${saveInfo.by ? ` (${saveInfo.by})` : ''}. Reload it to continue.`,
  }[saveInfo.phase];
  const reviewable = counts.total + (media.rows.length ? 1 : 0);
  const canRename = Boolean(options.manager && selectedEntry?.kind === 'existing' && schema.doctypes[selectedEntry.doctype]?.allow_rename);
  const status = changeset?.status;
  const checkText = !reviewable ? 'No changes yet'
    : checking ? 'Checking with ERPNext…'
      : run && changeset && run.revision === changeset.revision
        ? `${index.errors ? `${plural(index.errors, 'problem')}` : '✓ No problems'}${index.warnings ? ` · ${plural(index.warnings, 'warning')}` : ''} · checked ${time(run.at || Date.now())}`
        : index.errors ? `${plural(index.errors, 'problem')} found in the browser` : 'Will be checked after saving';

  const tool = (type, extra = {}) => setDialog({ type, ...extra });
  const tableDialogs = () => {
    const close = () => setDialog(null);
    if (dialog?.type === 'table-copy') {
      return <CopyTableDialog api={api} doctype={dialog.doctype} table={dialog.table} targets={dialog.targets} entries={state.records}
        schema={schema} onApply={onTableApply} onClose={close} />;
    }
    if (dialog?.type === 'table-pick') {
      return <PickRowsDialog api={api} doctype={dialog.doctype} table={dialog.table} targetKey={dialog.targets[0]} entries={state.records}
        schema={schema} ensureSchema={ensureSchema} doctypes={doctypeNames} onApply={onTableApply} onClose={close} />;
    }
    if (dialog?.type === 'set-apply') {
      return <ApplySetDialog api={api} doctype={dialog.doctype} keys={dialog.keys} entries={state.records} schema={schema}
        onEdit={(edits, opts) => { onEdit(edits, opts); say(`${opts.label}: ${plural(edits.length, 'record')} changed. Ctrl+Z undoes it.`); }}
        onAddRecords={addMany} onBringInLine={onBringInLine} onUsed={name => note('sets', name)} initialSet={dialog.initialSet} onClose={close} />;
    }
    if (dialog?.type === 'set-save') {
      const entry = model.find(state, dialog.keys[0]);
      return entry ? <SaveSetDialog api={api} entry={entry} schema={schema} entries={state.records} ensureSchema={ensureSchema}
        onSaved={row => { close(); say(`Saved the set ${row.recipe_name}. Apply it from Rows ▾ or Apply a set….`); }} onClose={close} /> : null;
    }
    if (dialog?.type === 'compare') {
      return <CompareDialog doctype={dialog.doctype} keys={dialog.keys} entries={state.records} schema={schema} readOnly={readOnly}
        onApply={onTableApply} onClose={close} />;
    }
    if (dialog?.type === 'status') {
      return <StatusDialog doctype={dialog.doctype} keys={dialog.keys} entries={state.records} schema={schema} onApply={onStatus} onClose={close} />;
    }
    if (dialog?.type === 'retire') {
      const entry = model.find(state, dialog.key);
      return entry ? <RetireDialog api={api} entry={entry} schema={schema} ensureSchema={ensureSchema} manager={Boolean(options.manager)}
        onRetire={onRetire} onClose={close} /> : null;
    }
    if (dialog?.type === 'related') {
      return <RelatedDialog api={api} doctype={dialog.doctype} keys={dialog.keys} entries={state.records} schema={schema}
        doctypes={doctypeNames} onOpen={openRecords} onClose={close} />;
    }
    if (dialog?.type === 'match-files') {
      return <MatchFilesDialog entries={state.records} schema={schema} upload={readOnly ? null : upload} win={win}
        onApply={(edits, label, opts = {}) => { if (!opts.keepOpen) close(); onEdit(edits, { label }); say(`${label}. Ctrl+Z undoes it.`); }} onClose={close} />;
    }
    if (dialog?.type === 'json-list') {
      const finish = value => { dialog.resolve(value); close(); };
      return <JsonListDialog field={dialog.field} value={dialog.value} onSave={finish} onClose={() => finish(null)} />;
    }
    if (dialog?.type === 'pick-file') {
      const finish = url => { dialog.resolve(url); close(); };
      return <PickFileDialog api={api} field={dialog.field} onPick={finish} onClose={() => finish(null)} />;
    }
    if (dialog?.type === 'text') {
      const entry = model.find(state, dialog.key);
      const field = entry && schema.doctypes[entry.doctype]?.fields.find(item => item.fieldname === dialog.field);
      return entry && field ? <TextDialog entry={entry} field={field} schema={schema} readOnly={readOnly || !editableField(field)}
        peers={state.records.filter(item => item.doctype === entry.doctype && item.values)}
        onSave={text => { close(); onEdit([{ key: entry.key, field: field.fieldname, value: text }], { label: `Edit ${field.label}` }); }} onClose={close} /> : null;
    }
    if (dialog?.type === 'fill') {
      return <FillDialog api={api} doctype={dialog.doctype} keys={dialog.keys} entries={state.records} schema={schema}
        initialField={dialog.field} initialPattern={dialog.pattern}
        ensureSchema={ensureSchema} lookupLocal={lookupLocal} onApply={onTableApply} onClose={close} />;
    }
    if (dialog?.type === 'field-across') {
      return <FieldAcrossDialog entries={state.records} schema={schema} initialField={dialog.field} onApply={onTableApply} onClose={close} />;
    }
    if (dialog?.type === 'table-across') {
      return <TableAcrossDialog doctype={dialog.doctype} table={dialog.table} keys={dialog.keys} entries={state.records}
        schema={schema} onApply={onTableApply} onClose={close} />;
    }
    return null;
  };
  // ---- layout
  const fontSize = prefs.font || defaultFont(touch);
  const total = mainWidth || width || 1500;
  const inspectorWidth = mode === 'narrow' ? 0 : clampInspector(dragWidth ?? (prefs.inspectorWidth[mode] || DEFAULT_INSPECTOR[mode]), total);
  const explorerOpen = mode === 'wide' && prefs.explorer !== 'collapsed';
  const columns = mode === 'narrow' ? 'minmax(0, 1fr)' : `${explorerOpen ? 230 : RAIL}px minmax(0, 1fr) ${SPLITTER}px ${inspectorWidth}px`;
  const showGrid = mode !== 'narrow' || view === 'grid';
  const showInspector = mode !== 'narrow' || view === 'record';
  const stepList = selectedEntry ? state.records.filter(entry => entry.doctype === selectedEntry.doctype && entry.values) : [];
  const stepAt = selectedEntry ? stepList.findIndex(entry => entry.key === selectedEntry.key) : -1;
  const closeDrawer = () => setDrawer(false);
  const saveShort = { idle: changeset ? '' : 'Not saved yet', pending: 'Unsaved', saving: 'Saving…', saved: 'Saved', error: 'Not saved', stale: 'Out of date' }[saveInfo.phase];
  const acrossReady = new Set(state.records.filter(entry => entry.values && !schema.doctypes[entry.doctype]?.istable).map(entry => entry.doctype)).size > 1;
  const toolItems = <>
    <MenuItem disabled={readOnly || !active || !schema.doctypes[active] || Boolean(schema.doctypes[active]?.istable)}
      onClick={() => tool('generate', { doctype: active })}>Generate {active ? short(active) : ''} rows…</MenuItem>
    <MenuItem disabled={readOnly || !state.records.length} onClick={() => tool('replace')}>Find &amp; replace…</MenuItem>
    <MenuItem disabled={readOnly} onClick={() => tool('bulk')}>Set field where…</MenuItem>
    <MenuItem disabled={readOnly || !acrossReady} onClick={() => tool('field-across')}
      title={acrossReady ? undefined : 'Open records of two or more DocTypes first'}>Set a field across DocTypes…</MenuItem>
    <MenuItem disabled={readOnly || !state.records.length} onClick={() => tool('match-files')}>Match files to records…</MenuItem>
    <MenuItem onClick={() => tool('media')}>Product images{media.rows.length ? ` (${media.rows.length})` : ''}…</MenuItem>
    <MenuItem onClick={() => tool('files')}>Export / import a file…</MenuItem>
    <MenuSeparator />
    <MenuItem onClick={() => tool('palette')} title="Ctrl/Cmd+K">Commands…</MenuItem>
    <MenuItem onClick={() => tool('shortcuts')} title="?">Keyboard shortcuts</MenuItem>
  </>;
  // K1: everything the palette can run, built when it opens.
  const jump = entry => { setDialog(null); setActive(entry.doctype); setSelected({ key: entry.key, nonce: Date.now() }); if (mode === 'narrow') setView('record'); };
  const paletteCommands = () => {
    const out = [];
    const add = (id, label, group, run, extra = {}) => out.push({ id, label, group, run, ...extra });
    const locked = readOnly ? { disabled: true, why: 'This changeset can no longer change' } : {};
    add('review', readOnly ? 'Results' : 'Review & apply', 'Changeset', () => setDialog({ type: 'review' }), { disabled: !reviewable && !readOnly, why: 'Nothing to review yet' });
    add('changesets', 'Changesets…', 'Changeset', () => setDialog({ type: 'changesets' }), { keywords: 'open history' });
    add('recipes', 'Recipes…', 'Changeset', () => tool('recipes'), { keywords: 'start save' });
    add('readiness', 'Readiness worklist…', 'Tool', () => tool('readiness'), { keywords: 'autocad cad spec sheet submittal designer products webflow fix missing ready' });
    if (changeset) add('share', 'Share…', 'Changeset', () => setDialog({ type: 'share' }), { keywords: 'assign comment' });
    add('new', 'Start a new changeset', 'Changeset', newChangeset);
    add('save', 'Save now', 'Changeset', () => save(), { hint: 'Ctrl/Cmd+S' });
    add('undo', 'Undo', 'Changeset', undo, { hint: 'Ctrl/Cmd+Z', disabled: readOnly || !history.current.past.length });
    add('redo', 'Redo', 'Changeset', redo, { hint: 'Ctrl/Cmd+Y', disabled: readOnly || !history.current.future.length });
    add('shortcuts', 'Keyboard shortcuts', 'Help', () => tool('shortcuts'), { hint: '?' });
    if (active && schema.doctypes[active] && !schema.doctypes[active].istable) add('generate', `Generate ${short(active)} rows…`, 'Tool', () => tool('generate', { doctype: active }), locked);
    add('replace', 'Find & replace…', 'Tool', () => tool('replace'), { keywords: 'rename', ...locked });
    add('bulk', 'Set field where…', 'Tool', () => tool('bulk'), { keywords: 'bulk filter', ...locked });
    if (acrossReady) add('field-across', 'Set a field across DocTypes…', 'Tool', () => tool('field-across'), { keywords: 'is_active bulk every all', ...locked });
    add('match-files', 'Match files to records…', 'Tool', () => tool('match-files'), { keywords: 'images upload zip', ...locked });
    add('media', 'Product images…', 'Tool', () => tool('media'), { keywords: 'media gallery' });
    add('files', 'Export / import a file…', 'Tool', () => tool('files'), { keywords: 'yaml excel csv' });
    if (selectedEntry) {
      const label = model.label(selectedEntry, schema);
      if (!readOnly) add('set-apply', `Apply a set to ${label}…`, 'Record', () => onSets('apply', selectedEntry.key));
      add('set-save', `Save rows of ${label} as a set…`, 'Record', () => onSets('save', selectedEntry.key));
      if (selectedEntry.kind === 'existing' && FAMILY_ROOT(selectedEntry.doctype)) {
        const root = { doctype: selectedEntry.doctype, name: selectedEntry.name };
        add('family', `Open the family of ${label}`, 'Record', () => openFamily(root.doctype, root.name));
        add('clone', `Clone the family of ${label}…`, 'Record', () => tool('clone', { root }));
        add('family-recipe', `Save the family of ${label} as a recipe…`, 'Record', () => tool('family-recipe', { root, values: selectedEntry.values || {} }));
        if (!readOnly) add('retire', `Retire the family of ${label}…`, 'Record', () => tool('retire', { key: selectedEntry.key }));
      }
    }
    for (const entry of state.records.filter(item => item.values).slice(0, 500)) {
      add(`rec:${entry.key}`, model.label(entry, schema), short(entry.doctype), () => jump(entry), { hint: `${short(entry.doctype)} · in this changeset`, keywords: entry.doctype });
    }
    for (const row of doctypes || []) {
      add(`open:${row.doctype}`, `Open ${short(row.doctype)} records…`, 'DocType', () => setDialog({ type: 'open', doctype: row.doctype }), { keywords: row.doctype });
      if (row.can_create && !readOnly) add(`new:${row.doctype}`, `New ${short(row.doctype)}`, 'DocType', () => addRecords(row.doctype), { keywords: `${row.doctype} add create` });
    }
    return out;
  };
  const recipeCommands = rows => rows.flatMap(row => {
    if (row.kind === 'Records' || row.kind === 'Steps') {
      return [{ id: `recipe:${row.name}`, label: row.recipe_name, group: 'Recipe', hint: `Recipe · ${row.product_type || row.kind}`, keywords: `recipe ${row.product_type || ''}`,
        run: () => tool('recipes', { initialRecipe: row.name }) }];
    }
    if (row.kind !== 'Set' || readOnly) return [];
    const target = row.target_doctype;
    const keys = selectedEntry?.doctype === target ? [selectedEntry.key] : state.records.filter(entry => entry.doctype === target && entry.values).map(entry => entry.key);
    return [{ id: `set:${row.name}`, label: `Apply set: ${row.recipe_name}`, group: 'Set', hint: `Set · ${keys.length ? `to ${plural(keys.length, short(target || ''))}` : short(target || '')}`,
      keywords: `set ${target || ''}`, disabled: !keys.length, why: `Open ${short(target || 'its DocType')} records first`,
      run: () => setDialog({ type: 'set-apply', doctype: target, keys, initialSet: row.name }) }];
  });
  const textSize = <TextSize size={fontSize} onChange={size => setPrefs(previous => ({ ...previous, font: size }))} />;
  const readinessButton = <button type="button" onClick={() => tool('readiness')}
    title={`Every record the readiness reports say needs work${readinessBadge ? `: ${plural(readinessBadge, 'record')} with errors` : ''}`}>
    Readiness{readinessBadge ? <> <span className="badge is-error">{readinessBadge}</span></> : null}</button>;
  const undoButtons = <>
    <button type="button" onClick={undo} disabled={readOnly || !history.current.past.length} title="Undo (Ctrl+Z)" aria-label="Undo">↶</button>
    <button type="button" onClick={redo} disabled={readOnly || !history.current.future.length} title="Redo (Ctrl+Y)" aria-label="Redo">↷</button>
  </>;
  const explorer = extra => <Explorer doctypes={doctypes} error={doctypesError} summary={summary} active={active} pinned={prefs.pinned} recent={prefs.recent}
    onPin={doctype => setPrefs(previous => ({ ...previous, pinned: togglePin(previous.pinned, doctype) }))} {...extra} />;
  // At most two notices show at once; the rest fold behind "+n more" (tablet PDR 4.2).
  const banners = [
    readOnly && status === 'Applying' && <div key="b0" className="banner banner-info"><Progress job={progress || { mode: 'Apply', stage: 'queued' }} /></div>,
    readOnly && ['Applied', 'Reverted'].includes(status) && <div key="b1" className="banner">This changeset was {status === 'Reverted' ? 'applied, then reverted' : 'applied'}{changeset.last_receipt ? <> (receipt <a href={`/app/ill-catalog-import/${encodeURIComponent(changeset.last_receipt)}`} target="_blank" rel="noreferrer">{changeset.last_receipt}</a>)</> : null}{changeset.reverted_by ? <> by <button type="button" className="link" onClick={() => openChangeset(changeset.reverted_by)}>{changeset.reverted_by}</button></> : null}. It can't change any more.
        <button type="button" onClick={() => afterApply('continue')}>Keep working on these records</button>
        {status === 'Applied' && <button type="button" onClick={() => setDialog({ type: 'revert', changeset })}>Revert…</button>}
        <button type="button" onClick={newChangeset}>Start a new changeset</button></div>,
    readOnly && !['Applying', 'Applied', 'Reverted'].includes(status) && <div key="b2" className="banner">{changeset.owner} shared this changeset with you to view. Copy what you need into a new changeset to change it.
        <button type="button" onClick={newChangeset}>Start a new changeset</button></div>,
    changeset?.reverts && !readOnly && <div key="b3" className="banner banner-info">This changeset reverts <button type="button" className="link" onClick={() => openChangeset(changeset.reverts)}>{changeset.reverts}</button>. Revert restores ERPNext records only: attached media, website publishes and emails sent are not undone.</div>,
    overlaps.size > 0 && !readOnly && <div key="b4" className="banner banner-warning">{plural(overlaps.size, 'record')} here {overlaps.size === 1 ? 'is' : 'are'} also edited in other open changesets
        ({[...new Set([...overlaps.values()].flat().map(row => row.name))].slice(0, 3).join(', ')}). The inspector shows which.</div>,
    notice && <div key="b5" className={`banner banner-${notice.level}`} role="status">{notice.text}<button type="button" className="icon" aria-label="Dismiss" onClick={() => say('')}>×</button></div>,
    busy && <div key="b6" className="banner banner-info" role="status">{busy}</div>,
    offerOld && !readOnly && <div key="b7" className="banner banner-info">You have drafts or starters from the old Catalog Builder in this browser.
        <button type="button" onClick={() => tool('files')}>Import my browser drafts</button>
        <button type="button" className="icon" aria-label="Dismiss" onClick={() => setOfferOld(false)}>×</button></div>,
  ].filter(Boolean);
  const shownBanners = allBanners || banners.length <= 2 ? banners : banners.slice(0, 2);

  return <LinkContext.Provider value={linkSearch}><UploadContext.Provider value={readOnly ? null : upload}><PickFileContext.Provider value={readOnly ? null : pickFile}><JsonListContext.Provider value={readOnly ? null : editJsonList}>
    <div ref={rootRef} className={`studio is-${mode}${touch ? ' is-touch' : ''}${keyboard ? ' is-keyboard' : ''}${options.embedded ? ' is-embedded' : ''}`}
      style={{ ...sizeVars(fontSize, touch), ...(keyboard ? { height: `${keyboard}px` } : {}) }}>
      <header className="studio-top">
        {mode === 'narrow' && <button type="button" className="icon nav-button" aria-label="Show DocTypes" title="DocTypes" onClick={() => setDrawer(true)}>☰</button>}
        {!options.embedded && mode !== 'narrow' && <a className="brand" href="/app" title="Back to the Desk">Catalog Studio</a>}
        <div className="changeset-bar">
          {changeset ? <input className="changeset-title" aria-label="Changeset title" value={titleDraft ?? changeset.title ?? ''} disabled={readOnly}
            onChange={event => setTitleDraft(event.target.value)}
            onBlur={() => {
              if (titleDraft !== null && titleDraft !== changeset.title) { pendingTitle.current = titleDraft; setChangesetRaw({ ...changeset, title: titleDraft }); changesetRef.current = { ...changesetRef.current, title: titleDraft }; save(); }
              setTitleDraft(null);
            }} /> : <span className="changeset-title muted">New changeset</span>}
          {changeset && mode === 'wide' && <span className={`chip chip-${String(changeset.status).toLowerCase()}`}>{changeset.status}</span>}
          {mode === 'wide'
            ? <span className={`save-state save-${saveInfo.phase}`} role="status">{saveText}</span>
            : <span className="save-wrap" role="status">{saveShort && <button type="button" className={`save-state is-short save-${saveInfo.phase}`} title={saveText}
              onClick={() => say(saveText, ['error', 'stale'].includes(saveInfo.phase) ? 'error' : 'info')}><span className="save-dot" aria-hidden="true" />{saveShort}</button>}</span>}
          {saveInfo.phase === 'stale' && <button type="button" onClick={() => { dirty.current = false; openChangeset(changeset.name); }}>Reload</button>}
          {saveInfo.phase === 'error' && !saveInfo.session && <button type="button" onClick={() => save()}>Retry</button>}
          {changeset && mode === 'wide' && <button type="button" onClick={() => setDialog({ type: 'share' })} title="Share, assign or comment on this changeset">Share</button>}
          {saveInfo.session && <a href={`/login?redirect-to=${encodeURIComponent(win.location.pathname + win.location.search)}`}>Log in again</a>}
        </div>
        {mode === 'wide'
          ? <Omnibox api={api} onOpen={openRecords} />
          : <button type="button" className="icon search-button" aria-label="Search any record" title="Search any record" onClick={() => setSearchOpen(true)}>
            <svg viewBox="0 0 20 20" width="18" height="18" aria-hidden="true"><circle cx="8.5" cy="8.5" r="5.5" fill="none" stroke="currentColor" strokeWidth="2" /><path d="M13 13l4.5 4.5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" /></svg></button>}
        {mode === 'narrow' && <div className="segmented view-switch" role="group" aria-label="View">
          <button type="button" aria-pressed={view === 'grid'} className={view === 'grid' ? 'is-active' : ''} onClick={() => setView('grid')}>Grid</button>
          <button type="button" aria-pressed={view === 'record'} className={view === 'record' ? 'is-active' : ''} onClick={() => setView('record')}>Record</button>
        </div>}
        <div className="top-actions">
          {mode === 'wide' && <>
            <button type="button" onClick={() => setDialog({ type: 'changesets' })}>Changesets</button>
            <button type="button" onClick={() => tool('recipes')} title="Start a product from a recipe, or save this changeset as one">Recipes</button>
            {readinessButton}
            <Menu label="Tools ▾">{toolItems}<MenuSeparator />{textSize}</Menu>
          </>}
          {touch && <button type="button" className="icon palette-button" aria-label="Commands" title="Commands" onClick={() => tool('palette')}>⌘</button>}
          {mode !== 'narrow' && undoButtons}
          <button type="button" className="primary" disabled={!reviewable && !readOnly} onClick={() => setDialog({ type: 'review' })}>
            {readOnly ? 'Results' : `${mode === 'narrow' ? 'Review' : 'Review & apply'}${counts.total ? ` (${counts.total})` : ''}`}</button>
          {mode !== 'wide' && <Menu label="⋯" ariaLabel="More" className="menu-more">
            <MenuItem onClick={() => setDialog({ type: 'changesets' })}>Changesets…</MenuItem>
            <MenuItem onClick={() => tool('recipes')}>Recipes…</MenuItem>
            <MenuItem onClick={() => tool('readiness')}>Readiness{readinessBadge ? ` (${readinessBadge} with errors)` : ''}…</MenuItem>
            {changeset && <MenuItem onClick={() => setDialog({ type: 'share' })}>Share…</MenuItem>}
            <MenuSeparator />
            {toolItems}
            {mode === 'narrow' && <><MenuSeparator />
              <MenuItem onClick={undo} disabled={readOnly || !history.current.past.length}>↶ Undo</MenuItem>
              <MenuItem onClick={redo} disabled={readOnly || !history.current.future.length}>↷ Redo</MenuItem></>}
            <MenuSeparator />
            {textSize}
          </Menu>}
        </div>
        {searchOpen && mode !== 'wide' && <div className="top-search">
          <Omnibox api={api} onOpen={openRecords} autoFocus onDone={() => setSearchOpen(false)} />
          <button type="button" className="icon" aria-label="Close search" onClick={() => setSearchOpen(false)}>×</button>
        </div>}
      </header>
      {shownBanners}
      {banners.length > 2 && <button type="button" className="banner-more link" onClick={() => setAllBanners(!allBanners)}>
        {allBanners ? 'Show fewer messages' : `+${banners.length - 2} more messages`}</button>}
      <div ref={mainRef} className={`studio-main is-${mode}`} style={{ gridTemplateColumns: columns }}>
        {mode !== 'narrow' && (explorerOpen
          ? explorer({ onPick: doctype => setDialog({ type: 'open', doctype }), onNew: doctype => addRecords(doctype), onTab: setActive,
            onHide: () => setPrefs(previous => ({ ...previous, explorer: 'collapsed' })) })
          : <nav className="explorer-rail" aria-label="Explorer">
            <button type="button" className="rail-button" aria-label="Show DocTypes" title="DocTypes"
              onClick={() => (mode === 'wide' ? setPrefs(previous => ({ ...previous, explorer: 'open' })) : setDrawer(true))}>☰</button>
          </nav>)}
        {showGrid && <section className="studio-center">
          {summary.length > 0 && <div className="tabs" role="tablist">
            {summary.map(row => {
              const level = tabLevel(row.doctype);
              return <div key={row.doctype} className={`tab${row.doctype === active ? ' is-active' : ''}`}>
                <button type="button" role="tab" aria-selected={row.doctype === active} onClick={() => setActive(row.doctype)}>
                  {short(row.doctype)} <span className="muted">{row.records}</span>
                  {row.changes ? <span className="badge">{row.changes}</span> : null}{level ? <span className={`dot dot-${level}`} title={level} /> : null}
                </button>
                <button type="button" className="icon" aria-label={`Close ${row.doctype}`} onClick={() => closeTab(row.doctype)}>×</button>
              </div>;
            })}
          </div>}
          {active && schema.doctypes[active]
            ? <Grid doctype={active} entries={activeEntries} schema={schema} index={index} readOnly={readOnly}
              mode={mode} touch={touch} selectedKey={selected?.key} reveal={selected?.nonce} onSelect={onSelect} onEdit={onEdit} onAddRows={onAddRows} onBulk={onBulk} onTool={readOnly ? null : onGridTool}
              views={prefs.views?.[active] || []} onViews={onViews} />
            : <div className="empty">
              <h2>Edit catalog records in ERPNext</h2>
              <ol>
                <li>Pick a DocType {mode === 'wide' ? 'on the left' : 'from ☰ DocTypes'} (or search any record above) and open existing records, or press <b>+</b> to add a new one. No template needed.</li>
                <li>Edit cells like a spreadsheet: paste from Excel, fill down, set a field on many rows. Your work saves itself as a changeset.</li>
                <li>Every change is checked with ERPNext as you go. <b>Review &amp; apply</b> saves everything in one step, or nothing.</li>
              </ol>
              <button type="button" onClick={() => setDialog({ type: 'changesets' })}>Open a changeset</button>
            </div>}
          {index.general.length > 0 && <ul className="messages general">{index.general.map((item, i) => <li key={i} className={`msg-${item.level}`}>{item.message}</li>)}</ul>}
        </section>}
        {mode !== 'narrow' && <Splitter width={inspectorWidth} total={total} onDrag={setDragWidth}
          onResize={next => { setDragWidth(null); setPrefs(previous => ({ ...previous, inspectorWidth: { ...previous.inspectorWidth, [mode]: next } })); }}
          onReset={() => { setDragWidth(null); setPrefs(previous => { const widths = { ...previous.inspectorWidth }; delete widths[mode]; return { ...previous, inspectorWidth: widths }; }); }} />}
        {showInspector && <Inspector mode={mode} touch={touch} wide={(mode === 'narrow' ? width : inspectorWidth) >= TWO_COLUMNS_AT}
          onBack={mode === 'narrow' ? () => setView('grid') : null} onStep={step} stepAt={stepAt} stepTotal={stepList.length}
          prefs={prefs} onPrefs={setPrefs} entry={selectedEntry} schema={schema} findings={selectedEntry ? index.byKey.get(selectedEntry.key) : null} readOnly={readOnly}
          api={api} focus={selected?.field} authorable={authorable} onEdit={onEdit}
          onRevertField={(key, field) => change(current => model.revertField(current, key, field))}
          onRevertRecord={key => change(current => model.revertRecord(current, key))}
          onDeactivate={(key, on) => change(current => model.setDeactivate(current, key, on))}
          onRemove={key => change(current => model.remove(current, key))}
          onReload={onReload} onResolve={onResolve} onOpen={openRecords} onAddMissing={onAddMissing} doctypes={doctypeNames}
          drift={selectedEntry?.kind === 'existing' ? <Suspense fallback={null}><SetDrift api={api} entry={selectedEntry} entries={state.records} schema={schema}
            readOnly={readOnly} onBringInLine={onBringInLine} onUsed={name => note('sets', name)} /></Suspense> : null}
          onTableTool={readOnly ? null : onTableTool} onSets={onSets} onLongText={(key, field) => tool('text', { key, field })}
          onRename={canRename ? (key, name) => change(current => model.setRename(current, key, name)) : null}
          alsoEdited={selectedEntry?.kind === 'existing' ? overlaps.get(recordKey(selectedEntry.doctype, selectedEntry.name)) : null}
          onFamily={selectedEntry?.kind === 'existing' && FAMILY_ROOT(selectedEntry.doctype)
            ? action => (action === 'clone' ? tool('clone', { root: { doctype: selectedEntry.doctype, name: selectedEntry.name } })
              : action === 'recipe' ? tool('family-recipe', { root: { doctype: selectedEntry.doctype, name: selectedEntry.name }, values: selectedEntry.values || {} })
              : action === 'retire' ? tool('retire', { key: selectedEntry.key }) : openFamily(selectedEntry.doctype, selectedEntry.name))
            : null} />}
      </div>
      {drawer && mode !== 'wide' && <Drawer onClose={closeDrawer}>
        {explorer({ onPick: doctype => { closeDrawer(); setDialog({ type: 'open', doctype }); }, onNew: doctype => { closeDrawer(); addRecords(doctype); },
          onTab: doctype => { closeDrawer(); setActive(doctype); if (mode === 'narrow') setView('grid'); }, onHide: closeDrawer, hideLabel: 'Close DocTypes' })}
      </Drawer>}
      <footer className="changes-bar">
        <button type="button" className="link" disabled={!reviewable && !readOnly} onClick={() => setDialog({ type: 'review' })}>
          <span className="mark-modified">● {counts.update} modified</span>
          <span className="mark-new">+ {counts.create} new</span>
          <span className="mark-deactivating">− {counts.deactivate} deactivated</span>
          {counts.rename > 0 && <span className="mark-renamed">↦ {counts.rename} renamed</span>}
          {counts.bulk > 0 && <span className="mark-modified">⋯ {plural(counts.bulk, 'bulk change')}</span>}
          {media.rows.length > 0 && <span className="mark-media">▣ {plural(media.rows.length, 'image')}</span>}
        </button>
        <span className={`check-state${index.errors ? ' has-errors' : ''}`}>{checkText}</span>
      </footer>
      <Suspense fallback={<div className="dialog-loading" role="status">Loading…</div>}>
      {dialog?.type === 'open' && <OpenDialog api={api} doctype={dialog.doctype} canCreate={canCreate(dialog.doctype)}
        onOpen={openRecords} onNew={doctype => addRecords(doctype)} onClose={() => setDialog(null)} />}
      {dialog?.type === 'changesets' && <ChangesetsDialog api={api} current={changeset?.name} onOpenChangeset={openChangeset}
        onNewChangeset={newChangeset} onRevert={row => setDialog({ type: 'revert', changeset: row })} onClose={() => setDialog(null)} />}
      {dialog?.type === 'revert' && <RevertDialog api={api} changeset={dialog.changeset} onOpen={onRevertMade} onClose={() => setDialog(null)} />}
      {dialog?.type === 'share' && changeset && <ShareDialog api={api} name={changeset.name} onClose={() => setDialog(null)} />}
      {dialog?.type === 'bulk' && <BulkDialog api={api} doctypes={doctypeNames} schema={schema} ensureSchema={ensureSchema} initialDoctype={active}
        onAdd={onAddBulk} onClose={() => setDialog(null)} />}
      {dialog?.type === 'review' && <Review groups={review(state, schema)} counts={counts} index={index} readOnly={readOnly}
        changesetName={changeset?.title || changeset?.name} onRun={runMode} onLocate={locate} onClose={() => setDialog(null)}
        onAfterApply={afterApply} onAddMissing={onAddMissing} doctypes={doctypeNames} initial={readOnly ? run : null}
        mediaCount={media.rows.length} loadImpact={reviewable ? loadImpact : null} after={usageRef.current.after} onFollowUp={api.followUp}
        bulk={state.bulk || []} onRemoveBulk={key => change(current => model.removeBulk(current, key))} progress={progress}
        onRevert={changesetRef.current && ['Applied'].includes(changesetRef.current.status) ? () => setDialog({ type: 'revert', changeset: changesetRef.current }) : null} />}
      {dialog?.type === 'recipes' && <RecipesDialog api={api} changeset={changeset?.name} hasNew={counts.create > 0} flush={save} initialRecipe={dialog.initialRecipe}
        onAdd={addMany} onPlan={onPlan} entries={state.records} ensureSchema={ensureSchema} onClose={() => setDialog(null)} />}
      {dialog?.type === 'palette' && <Palette api={api} commands={paletteCommands()} fromRecipes={recipeCommands} onClose={() => setDialog(null)} />}
      {dialog?.type === 'shortcuts' && <ShortcutsSheet onClose={() => setDialog(null)} />}
      {dialog?.type === 'readiness' && <ReadinessDialog api={api} storeRef={readinessRef} onBadge={setReadinessBadge}
        openKeys={new Set(state.records.filter(entry => entry.kind === 'existing').map(entry => `${entry.doctype}\n${entry.name}`))}
        onOpen={openFromReadiness} onClose={() => setDialog(null)} />}
      {dialog?.type === 'clone' && <CloneDialog api={api} root={dialog.root} onAdd={addMany} onClose={() => setDialog(null)} />}
      {dialog?.type === 'family-recipe' && <FamilyRecipeDialog api={api} root={dialog.root} values={dialog.values} onClose={() => setDialog(null)}
        onSaved={row => { setDialog(null); say(`Saved the recipe ${row.recipe_name}: ${plural(row.record_count || 0, 'record')}. Start from it in Recipes.`); }} />}
      {dialog?.type === 'generate' && <GenerateDialog api={api} doctype={dialog.doctype} schema={schema} entries={state.records}
        ensureSchema={ensureSchema} lookupLocal={lookupLocal} onAdd={addMany} onClose={() => setDialog(null)} />}
      {dialog?.type === 'replace' && <FindReplaceDialog state={state} schema={schema} onApply={onReplace} onClose={() => setDialog(null)} />}
      {dialog?.type === 'media' && <MediaDialog media={media} readOnly={readOnly} upload={upload} onChange={next => setMedia(next)} onClose={() => setDialog(null)} />}
      {dialog?.type === 'files' && <FilesDialog win={win} api={api} title={changeset?.title || changeset?.name || 'changeset'} ops={model.toOps(state, schema)} media={media}
        authorable={authorable} onImport={result => { setOfferOld(false); onImport(result); }} onClose={() => { setDialog(null); setOfferOld(old => old && hasOldWork(win.localStorage)); }} />}
      {tableDialogs()}
      </Suspense>
    </div>
  </JsonListContext.Provider></PickFileContext.Provider></UploadContext.Provider></LinkContext.Provider>;

}
