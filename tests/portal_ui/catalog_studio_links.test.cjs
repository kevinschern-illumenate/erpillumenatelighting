// The Desk's "Edit in Catalog Studio" form button and list action (Catalog Studio PDR WP 1.4).
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const jquery = require('jquery');
const { JSDOM } = require('jsdom');

const source = fs.readFileSync(path.join(__dirname, '../../illumenate_lighting/public/js/desk/catalog_studio_links.js'), 'utf8');
const flush = async () => { for (let i = 0; i < 5; i += 1) await new Promise(resolve => setImmediate(resolve)); };

function setup(t, { roles = ['ilL Catalog Publisher'], user = 'publisher@example.com', doctypes = ['ilL-Spec-Driver', 'Item'], ok = true } = {}) {
  const dom = new JSDOM('<html><body></body></html>', { runScripts: 'outside-only', url: 'https://site.test/app' });
  t.after(() => dom.window.close());
  const win = dom.window;
  const fetches = [];
  const opened = [];
  const routerHandlers = {};
  win.$ = jquery(win);
  win.__ = (text, args) => (args ? text.replace(/\{(\d+)\}/g, (_, i) => args[i]) : text);
  win.fetch = async url => { fetches.push(url); return { ok, json: async () => ({ message: doctypes.map(doctype => ({ doctype })) }) }; };
  win.open = (...args) => { opened.push(args); };
  win.frappe = {
    session: { user },
    user: { has_role: role => roles.includes(role) },
    router: { on: (event, handler) => { routerHandlers[event] = handler; } },
    msgprint: message => { win.__message = message; },
  };
  win.eval(source);
  return { win, fetches, opened, routerHandlers };
}

function form(win, doctype, name, { isNew = false } = {}) {
  const buttons = {};
  const frm = { doctype, doc: { name }, is_new: () => isNew, add_custom_button: (label, action) => { buttons[label] = action; } };
  win.cur_frm = frm;
  win.$(win.document).trigger('form-refresh', [frm]);
  return { frm, buttons };
}

test('staff see Edit in Catalog Studio on catalog forms; it opens the record in a new tab', async t => {
  const { win, fetches, opened } = setup(t);
  const { buttons } = form(win, 'ilL-Spec-Driver', 'PS-24V/60W');
  await flush();
  assert.deepEqual(Object.keys(buttons), ['Edit in Catalog Studio']);
  buttons['Edit in Catalog Studio']();
  assert.deepEqual(opened, [['/catalog-studio?open=ilL-Spec-Driver%3APS-24V%2F60W', '_blank', 'noopener']]);
  form(win, 'Item', 'X');
  await flush();
  assert.equal(fetches.length, 1, 'the DocType list is fetched once');
});

test('no button on other DocTypes, new records, stale forms or for non-staff', async t => {
  const staff = setup(t);
  const other = form(staff.win, 'Sales Order', 'SO-1');
  const fresh = form(staff.win, 'Item', 'new-item-1', { isNew: true });
  const stale = { buttons: {} };
  const frm = { doctype: 'Item', doc: { name: 'A' }, is_new: () => false, add_custom_button: (label, action) => { stale.buttons[label] = action; } };
  staff.win.$(staff.win.document).trigger('form-refresh', [frm]);
  staff.win.cur_frm = { doctype: 'Item' }; // The user moved on before the list arrived.
  await flush();
  assert.deepEqual([other.buttons, fresh.buttons, stale.buttons], [{}, {}, {}]);

  const dealer = setup(t, { roles: ['Dealer'] });
  const blocked = form(dealer.win, 'Item', 'X');
  await flush();
  assert.deepEqual(blocked.buttons, {});
  assert.equal(dealer.fetches.length, 0, 'non-staff never ask the Studio');

  const refused = setup(t, { ok: false });
  const none = form(refused.win, 'Item', 'X');
  await flush();
  assert.deepEqual(none.buttons, {});
});

test('the list Actions menu opens the ticked records, once per list, capped at 100', async t => {
  const { win, opened, routerHandlers } = setup(t, { user: 'Administrator', roles: [] });
  const actions = [];
  let checked = ['PS-1', 'PS-2'];
  win.cur_list = { doctype: 'ilL-Spec-Driver', page: { add_actions_menu_item: (label, action, standard) => actions.push({ label, action, standard }) }, get_checked_items: () => checked };
  win.illCatalogStudioLinks.addListAction();
  win.illCatalogStudioLinks.addListAction();
  await flush();
  assert.equal(actions.length, 1);
  assert.equal(actions[0].label, 'Edit in Catalog Studio');
  assert.equal(actions[0].standard, false);
  actions[0].action();
  assert.deepEqual(opened, [['/catalog-studio?open=ilL-Spec-Driver%3APS-1&open=ilL-Spec-Driver%3APS-2', '_blank', 'noopener']]);
  checked = Array.from({ length: 101 }, (_, i) => `PS-${i}`);
  actions[0].action();
  assert.equal(opened.length, 1);
  assert.match(win.__message, /up to 100/);
  checked = [];
  actions[0].action();
  assert.equal(opened.length, 1);
  assert.equal(typeof routerHandlers.change, 'function', 'route changes re-check the list');

  win.cur_list = { doctype: 'Sales Order', page: { add_actions_menu_item: () => actions.push('wrong') }, get_checked_items: () => [] };
  win.illCatalogStudioLinks.addListAction();
  await flush();
  assert.equal(actions.length, 1);
});

test('the Desk bundle loads the script', () => {
  const bundle = fs.readFileSync(path.join(__dirname, '../../illumenate_lighting/public/js/illumenate_desk.bundle.js'), 'utf8');
  assert.match(bundle, /import "\.\/desk\/catalog_studio_links\.js";/);
});
