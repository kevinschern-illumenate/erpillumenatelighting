import React from 'react';
import ReactDOM from 'react-dom/client';
import Workspace from './Workspace.jsx';
import { createErpApi } from './erp-api.js';
import { adoptServerSchema, keepBundledSchema } from './schema.js';
import './index.css';

/**
 * Load ERPNext's field list, then render. `embedded` is set when the page is opened as
 * /catalog-builder?embed=1 (the Command Center's Catalog tab). If the field list cannot be
 * loaded the editor still opens on the bundled snapshot and says so. Resolves once rendered.
 */
export function mount(elementId, { csrfToken, embedded = false }) {
  const api = createErpApi({ csrfToken });
  const root = ReactDOM.createRoot(document.getElementById(elementId));
  const render = () => root.render(
    <React.StrictMode><Workspace api={api} mode="erp" embedded={Boolean(embedded)} /></React.StrictMode>
  );
  return api.schema().then(adoptServerSchema, error => keepBundledSchema(error?.message)).then(render);
}
