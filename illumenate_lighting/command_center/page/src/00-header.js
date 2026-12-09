/* ilLumenate Command Center v9 — base v2/v3 by Claude, Nov 17 2026.
   v4: Workbench. v5: Executive overview, Project review mode, saved views, activity feed, print.
   v6: Meeting agenda (weekly meeting, items linked to any Command Center record).
   v7: Pipeline restructure: Design stage before Quotes, portal requests inside their stages
       (Requests tab retired), Service after Shipping, Inbox as a help desk portal.
   v8: Purchasing desk (flow strip, lanes for requests / quotes / POs / shipments / bills, landed cost) from
       the app endpoint purchasing_board.get_board; Catalog tab (the Catalog Builder embedded, kept alive across
       tabs); Workbench ilLumenate area (every app doctype, grouped), child tables, builder hand-off.
   v9: Manufacturing "Flow" tab (sales orders → work orders → picks → shipping, with the warehouse's to-do list) and the
       Shipping pick list, from the app endpoint warehouse_flow.get_flow. The workbook views stay as reports.
   v10: Manufacturing "Labels" (the print station: batches per roll, confirm before Printed) and "Reel count" tabs, from
       the app endpoints labels.* and reels.*; hidden unless their flag is on in ilL-Production-Settings.
   Workbench/Executive/Review feed: /api/method/ill_cc_gateway (Server Script "ilL Command Center Gateway").
   Original header: ilLumenate Command Center v2 — live page on ERPNext. Built by Claude, Nov 17 2026.
   Data: /api/method/ill_command_center (Server Script "ilL Command Center API", read-only).
   Writes (signed-in users only): ToDo create/close, draft Material Request. Nothing is submitted. */
(function () {
  const API = '/api/method/ill_command_center';
  const root = document.getElementById('cc'); if (!root) return;
  const $ = s => root.querySelector(s);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const slug = s => String(s).toLowerCase().replace(/ /g, '-');
  const docUrl = (dt, name) => slug(dt) === 'hd-ticket' ? `/helpdesk/tickets/${encodeURIComponent(name)}` : `/app/${slug(dt)}/${encodeURIComponent(name)}`;
  const link = (dt, name, label) => name ? `<a target="_blank" rel="noopener" href="${docUrl(dt, name)}">${esc(label || name)}</a>` : '';
  const cust = c => c ? link('customer', c) : '<span class="calc">—</span>';
  const money = v => v == null ? '—' : (v < 0 ? '−' : '') + '$' + Math.abs(v).toLocaleString('en-US', { maximumFractionDigits: 0 });
  const kfmt = v => Math.abs(v) >= 1000 ? '$' + (v / 1000).toFixed(Math.abs(v) >= 10000 ? 0 : 1) + 'K' : '$' + Math.round(v);
  const fmtd = d => d ? new Date(String(d).slice(0, 10) + 'T12:00').toLocaleDateString('en-US', { month: 'short', day: 'numeric' }) : '—';
  const badge = (t, k) => `<span class="badge ${k}">${esc(t)}</span>`;
  const sdot = (t, k) => `<span class="st"><span class="dot ${k}"></span>${esc(t)}</span>`;
  const short = s => String(s || '').replace('ilL-SAL-ORD-', '').replace('ilL-ACC-SINV-', '');
  const cookie = n => (document.cookie.split('; ').find(c => c.startsWith(n + '=')) || '').split('=').slice(1).join('=');
  const USER = decodeURIComponent(cookie('user_id') || 'Guest'), LOGGED = USER && USER !== 'Guest';
  const CSRF = () => (window.frappe && frappe.csrf_token && frappe.csrf_token !== 'None') ? frappe.csrf_token : null;
  const SYS = /api|worker|integration|^sales@|^info@|^hi@|^administrator$|^guest$/i;
  const PCOL = ['#2a78d6', '#eb6834', '#1baf7a', '#6250d6', '#e87ba4', '#008300', '#eda100'];
  const S = { view: (location.hash || '#pipeline').slice(1), q: '', person: '', source: '', status: '', mine: false, meeting: false, showDone: false, limit: 30 };
  let D = null, NAMES = {}, SHORT = {}, COLOR = {}, TEAM = [], TODAY = '';

