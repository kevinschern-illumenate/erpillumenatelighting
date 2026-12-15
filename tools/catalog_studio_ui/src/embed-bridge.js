/**
 * Opening records in the Studio from elsewhere, and talking to the Command Center when the Studio
 * runs inside it (an iframe on the same site). Ported from the Catalog Builder's bridge.
 *
 * Studio → Command Center (only when framed, always to our own origin):
 *   {source: 'ill-catalog-studio', type: 'ready' | 'dirty' (dirty: bool) | 'applied' (changeset, receipt)}
 * Command Center → Studio (same origin, from the parent frame only):
 *   {source: 'ill-command-center', type: 'open', records: [{doctype, name}, ...]}
 *   {source: 'ill-command-center', type: 'new', doctype}
 * `/catalog-studio?open=<doctype>:<name>` (repeatable, or comma-separated) behaves like `open`, and
 * `?new=<doctype>` like `new`. `?changeset=<name>` opens a saved changeset. `?readiness=1` opens the
 * readiness worklist.
 */
export const STUDIO_SOURCE = 'ill-catalog-studio';
export const PARENT_SOURCE = 'ill-command-center';
export const MAX_OPEN = 200;

export function notifyParent(win, message) {
  try {
    if (!win || !win.parent || win.parent === win) return false;
    win.parent.postMessage({ source: STUDIO_SOURCE, ...message }, win.location.origin);
    return true;
  } catch { return false; }
}

/** The message's data when it is from the framing Command Center on this site, else null. */
export function parentMessage(event, win) {
  if (!event || !win || !win.parent || win.parent === win) return null;
  if (event.origin !== win.location.origin || event.source !== win.parent) return null;
  const data = event.data;
  if (!data || typeof data !== 'object' || data.source !== PARENT_SOURCE) return null;
  return data;
}

/** [{doctype, name}] deduplicated and capped. */
export function openList(records) {
  const out = [];
  const seen = new Set();
  for (const row of Array.isArray(records) ? records : []) {
    const doctype = typeof row?.doctype === 'string' ? row.doctype.trim() : '';
    const name = typeof row?.name === 'string' ? row.name.trim() : '';
    const key = JSON.stringify([doctype, name]);
    if (!doctype || !name || seen.has(key)) continue;
    seen.add(key);
    out.push({ doctype, name });
    if (out.length >= MAX_OPEN) break;
  }
  return out;
}

/** `?open=ilL-Spec-Driver:ABC&open=Item:X,Item:Y` → [{doctype, name}]. The first ":" splits. */
export function openParam(search) {
  const params = new URLSearchParams(search || '');
  const rows = params.getAll('open').flatMap(value => value.split(',')).map(part => {
    const at = part.indexOf(':');
    return at > 0 ? { doctype: part.slice(0, at), name: part.slice(at + 1) } : null;
  });
  return openList(rows);
}

/** What the page URL asks for: { changeset, open, create, readiness }. */
export function startRequest(search) {
  const params = new URLSearchParams(search || '');
  return {
    changeset: (params.get('changeset') || '').trim() || null,
    open: openParam(search),
    create: (params.get('new') || '').trim() || null,
    readiness: ['1', 'true', 'yes'].includes((params.get('readiness') || '').trim().toLowerCase()),
  };
}

/** {doctype: [names]} from [{doctype, name}], in first-seen order. */
export function groupByDoctype(records) {
  const groups = {};
  for (const { doctype, name } of records) (groups[doctype] ||= []).push(name);
  return groups;
}
