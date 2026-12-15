// The Studio's client for catalog_studio/api.py. GETs may be retried by the caller; POSTs never are,
// because a lost response may follow a committed Apply.
export const DEFAULT_BASE = '/api/method/illumenate_lighting.illumenate_lighting.catalog_studio.api.';
const SESSION_MESSAGE = 'Your ERPNext session has expired or you lack access. Reload the page to log in again.';

/** Frappe sends a list of JSON-encoded message objects. Never render these as HTML. */
export function frappeMessage(data = {}) {
  try {
    const messages = JSON.parse(data._server_messages).map(entry => {
      try { return JSON.parse(entry).message; } catch { return entry; }
    }).filter(message => typeof message === 'string' && message);
    if (messages.length) return messages.map(message => message.replace(/<[^>]*>/g, '')).join('\n');
  } catch { /* Some HTTP errors have no Frappe body. */ }
  return data.exception || data.exc_type || '';
}

export class StudioError extends Error {
  constructor(status, message, sessionExpired = false) {
    super(message);
    this.name = 'StudioError';
    this.status = status;
    this.sessionExpired = sessionExpired;
  }
}

const json = value => JSON.stringify(value);

export function createApi({ csrfToken, base = DEFAULT_BASE, fetchImpl = (...args) => fetch(...args) }) {
  async function call(method, { body, query, signal } = {}) {
    const params = query ? new URLSearchParams(Object.entries(query).filter(([, value]) => value !== undefined && value !== null)) : null;
    const url = base + method + (params && String(params) ? `?${params}` : '');
    const response = await fetchImpl(url, body ? {
      method: 'POST', credentials: 'same-origin', signal,
      headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-Frappe-CSRF-Token': csrfToken },
      body: JSON.stringify(body),
    } : { credentials: 'same-origin', signal, headers: { Accept: 'application/json' } });
    return read(response);
  }
  async function read(response) {
    const data = await response.json().catch(() => ({})) || {};
    if (!response.ok) {
      const sessionExpired = response.status === 401 || data.exc_type === 'CSRFTokenError'
        || (response.status === 403 && !frappeMessage(data));
      throw new StudioError(response.status, sessionExpired ? SESSION_MESSAGE : frappeMessage(data) || `ERPNext returned ${response.status}`, sessionExpired);
    }
    if (data.message === undefined) throw new StudioError(response.status, 'ERPNext returned an unreadable response.');
    return data.message;
  }
  return {
    doctypes: () => call('doctypes'),
    schema: doctypes => call('schema', { query: { doctypes: json(doctypes) } }),
    search: (doctype, { txt = '', filters, page = 0, pageLength = 20, signal } = {}) => call('search', {
      query: { doctype, txt, filters: filters ? json(filters) : undefined, page, page_length: pageLength }, signal,
    }),
    omnisearch: (txt, { limit = 30, signal } = {}) => call('omnisearch', { query: { txt, limit }, signal }),
    load: (doctype, names) => call('load', { body: { doctype, names } }),
    loadWhere: (doctype, filters) => call('load', { body: { doctype, filters } }),
    references: (doctype, name) => call('references', { query: { doctype, name } }),
    files: (txt, images = false) => call('files', { query: { txt, images: images ? 1 : 0 } }),
    related: (doctype, names) => call('related', { body: { doctype, names } }),
    followUp: (action, doctype, names) => call('follow_up', { body: { action, doctype, names } }),
    retireImpact: ({ templates, itemPattern, items }) => call('retire_impact', { body: { templates, item_pattern: itemPattern, items } }),
    changesets: () => call('changesets'),
    changeset: name => call('changeset', { query: { name } }),
    createChangeset: ({ title, ops, ui, media }) => call('create_changeset', { body: { title, ops, ui, media_rows: media } }),
    saveChangeset: ({ name, revision, ops, ui, title, media }) => call('save_changeset', { body: { name, base_revision: revision, ops, ui, title, media_rows: media } }),
    discardChangeset: name => call('discard_changeset', { body: { name } }),
    run: (name, mode, revision, background = false) => call('run', { body: { name, mode, revision, background: background ? 1 : 0 } }),
    runStatus: name => call('run_status', { query: { name } }),
    revert: name => call('revert', { body: { name } }),
    wherePreview: (doctype, filters, fields) => call('where_preview', { body: { doctype, filters, fields } }),
    sharing: name => call('sharing', { query: { name } }),
    share: (name, user, { write = true, assign = false } = {}) => call('share', { body: { name, user, write: write ? 1 : 0, assign: assign ? 1 : 0 } }),
    unshare: (name, user) => call('unshare', { body: { name, user } }),
    comments: name => call('comments', { query: { name } }),
    comment: (name, text) => call('comment', { body: { name, text } }),
    overlaps: name => call('overlaps', { query: { name } }),
    history: () => call('history'),
    recipeList: ({ kind, doctype } = {}) => call('recipe_list', { query: { kind, doctype } }),
    recipe: name => call('recipe', { query: { name } }),
    recipeRun: ({ name, code, series, productName, picks }) => call('recipe_run', { body: { name, code, series, product_name: productName, picks } }),
    saveRecipe: recipe => call('save_recipe', { body: recipe }),
    deleteRecipe: name => call('delete_recipe', { body: { name } }),
    recipeInputs: (name, values) => call('recipe_inputs', { body: { name, values } }),
    setSources: doctype => call('set_sources', { query: { doctype } }),
    relatedRows: (doctype, field, names, fields) => call('related_rows', { body: { doctype, field, names, fields } }),
    family: (doctype, name) => call('family', { query: { doctype, name } }),
    clonePlan: ({ doctype, name, rules, matchCase, renameText, modes }) => call('clone_plan', {
      body: { doctype, name, rules, match_case: matchCase ? 1 : 0, rename_text: renameText ? 1 : 0, modes },
    }),
    impact: name => call('impact', { query: { name } }),
    readinessSources: () => call('readiness_sources'),
    readiness: (source, { refresh = false, signal } = {}) => call('readiness', { query: { source, refresh: refresh ? 1 : 0 }, signal }),
    /** Stage a file on a changeset (multipart, so it is not sent as JSON). */
    async upload(changeset, file) {
      const form = new FormData();
      form.append('changeset', changeset);
      form.append('file', file, file.name);
      const response = await fetchImpl(`${base}upload`, {
        method: 'POST', credentials: 'same-origin', body: form,
        headers: { Accept: 'application/json', 'X-Frappe-CSRF-Token': csrfToken },
      });
      return read(response);
    },
  };
}
