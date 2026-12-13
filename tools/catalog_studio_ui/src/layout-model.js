// Layout modes, text sizes and the per-device layout preferences (tablet PDR 4.1, 4.4, 4.6).
// Pure, so the rules are tested without a browser.

import { cleanViews } from './views-model.js';

export const MODE_WIDE = 1280;
export const MODE_MEDIUM = 900;
export const RAIL = 44;
export const SPLITTER = 6;
export const MIN_INSPECTOR = 300;
export const DEFAULT_INSPECTOR = { wide: 360, medium: 420 };
export const FONT_STEPS = [
  { size: 13, label: 'Compact' },
  { size: 14, label: 'Default' },
  { size: 15, label: 'Large' },
  { size: 16, label: 'Larger' },
];
export const PREFS_KEY = 'ill-catalog-studio-layout';
const CHIPS = new Set(['all', 'filled', 'changed', 'required', 'problems']);

/** 'wide' (three panes), 'medium' (Explorer as a rail) or 'narrow' (one pane at a time). */
export function layoutMode(width) {
  if (!width || width >= MODE_WIDE) return 'wide';
  return width >= MODE_MEDIUM ? 'medium' : 'narrow';
}

/** The default text size: the desktop keeps its density, touch screens get Large (TD2). */
export const defaultFont = touch => (touch ? 15 : 13);

/** CSS variables for a text size. Help text never drops below 12 px; touch rows are 40 px. */
export function sizeVars(size, touch) {
  const fs = FONT_STEPS.some(step => step.size === size) ? size : 13;
  return {
    '--fs': `${fs}px`,
    '--fs-grid': `${fs - 1}px`,
    '--fs-small': `${Math.max(12, fs - 2)}px`,
    '--row-h': `${touch ? 40 : 28 + (fs - 13) * 2}px`,
  };
}

/** The Inspector's width within `total` px of the main area: at least 300, at most 60%. */
export function clampInspector(width, total) {
  const max = Math.max(MIN_INSPECTOR, Math.round(total * 0.6));
  return Math.min(max, Math.max(MIN_INSPECTOR, Math.round(Number(width) || 0)));
}

export function emptyPrefs() {
  return { v: 1, explorer: 'open', inspectorWidth: {}, font: null, sections: {}, filters: {}, pinned: [], recent: [], views: {} };
}

/** Read the stored preferences; anything unreadable falls back to the defaults. */
export function readPrefs(storage) {
  const prefs = emptyPrefs();
  let raw;
  try { raw = JSON.parse(storage?.getItem(PREFS_KEY) || 'null'); } catch { return prefs; }
  if (!raw || typeof raw !== 'object' || raw.v !== 1) return prefs;
  if (raw.explorer === 'collapsed') prefs.explorer = 'collapsed';
  for (const mode of ['wide', 'medium']) {
    const width = Number(raw.inspectorWidth?.[mode]);
    if (Number.isFinite(width) && width >= MIN_INSPECTOR && width < 4000) prefs.inspectorWidth[mode] = Math.round(width);
  }
  if (FONT_STEPS.some(step => step.size === raw.font)) prefs.font = raw.font;
  for (const [doctype, list] of Object.entries(raw.sections || {})) {
    if (Array.isArray(list)) prefs.sections[doctype] = list.filter(item => typeof item === 'string').slice(0, 200);
  }
  for (const [doctype, chip] of Object.entries(raw.filters || {})) if (CHIPS.has(chip)) prefs.filters[doctype] = chip;
  // Pinned and recent DocTypes in the Explorer (speed PDR K2).
  for (const key of ['pinned', 'recent']) if (Array.isArray(raw[key])) prefs[key] = raw[key].filter(item => typeof item === 'string').slice(0, 30);
  prefs.views = cleanViews(raw.views); // Saved grid views per DocType (D4).
  return prefs;
}

export function writePrefs(storage, prefs) {
  try { storage?.setItem(PREFS_KEY, JSON.stringify(prefs)); } catch { /* Private mode or full: the layout still works. */ }
}
