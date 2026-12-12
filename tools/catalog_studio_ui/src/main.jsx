import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App.jsx';
import { createApi, DEFAULT_BASE } from './api.js';
import './studio.css';

/**
 * Render the Studio into `elementId`. Options come from templates/pages/catalog_studio.py:
 * { csrfToken, apiBase, user, manager, embedded }.
 */
export function mount(elementId, options = {}) {
  const api = createApi({ csrfToken: options.csrfToken, base: options.apiBase || DEFAULT_BASE });
  const root = ReactDOM.createRoot(document.getElementById(elementId));
  root.render(<React.StrictMode><App api={api} options={options} /></React.StrictMode>);
  return root;
}
