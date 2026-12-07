import bundled from './catalog-schema.json';

/**
 * The authoring schema every component reads. It starts as the snapshot bundled at build time
 * (the only schema the static Vercel build has); in ERPNext, `adoptServerSchema` replaces its
 * contents with the schema Check and Import validate with, before the editor first renders.
 * Components import this one object, so they must read it when they render, not at import.
 */
const schema = structuredClone(bundled);
export default schema;

/** Where the schema came from: 'live' (ERPNext), 'bundled' (static build), or 'fallback' (ERPNext was unreachable). */
export const schemaStatus = { source: 'bundled', error: '' };

const isSchema = value => Boolean(value && typeof value === 'object'
  && value.products && typeof value.products === 'object'
  && value.doctypes && typeof value.doctypes === 'object'
  && Object.values(value.doctypes).every(meta => meta && Array.isArray(meta.fields)));

/** Adopt the server's schema in place; an unusable response keeps the bundled snapshot. */
export function adoptServerSchema(server) {
  if (!isSchema(server)) {
    keepBundledSchema('ERPNext returned an unreadable field list.');
    return false;
  }
  for (const key of Object.keys(schema)) delete schema[key];
  Object.assign(schema, structuredClone(server));
  schemaStatus.source = 'live';
  schemaStatus.error = '';
  return true;
}

/** Keep the bundled snapshot inside ERPNext, and say why. */
export function keepBundledSchema(error) {
  schemaStatus.source = 'fallback';
  schemaStatus.error = String(error || 'The field list could not be loaded.');
}

/** Field-list problems that only the server can settle while the editor runs on the bundled snapshot. */
export const isStaleSchemaIssue = issue => /: (unknown field|unsupported choice)$/.test(issue);

export const parentTypes = () => Object.keys(schema.doctypes).filter(name => !schema.doctypes[name].istable);
