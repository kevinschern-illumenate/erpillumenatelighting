// The new layout (CC_BOOT.shell = 'new') against the same mock as smoke.js: every page renders in the shell,
// the sidebar follows the route and the roles, and the merged tab rows work.
//   npm i jsdom (or NODE_PATH=tests/portal_ui/node_modules), then node illumenate_lighting/command_center/tests/smoke_shell.js
const { JSDOM } = require('jsdom'); const fs = require('fs'); const path = require('path');
const js = require('./source.cjs')();
const smoke = fs.readFileSync(path.join(__dirname, 'smoke.js'), 'utf8').split('\n');
const from = smoke.findIndex(l => l.startsWith('const TODAY')), to = smoke.findIndex(l => l.startsWith('const sleep'));
const html = '<body>' + fs.readFileSync(path.join(__dirname, 'live_cc_html.fixture.html'), 'utf8').split('<footer class="web-footer"')[0] + '</body>';
const sleep = ms => new Promise(r => setTimeout(r, ms));
const errs = [];
const check = (name, cond) => { console.log((cond ? 'PASS ' : 'FAIL ') + name); if (!cond) errs.push(name); };

const MD_DATA = { user: 'kevins@x.com', first_name: 'Kevin', today: '2026-11-17', areas: ['To-dos', 'Purchasing'], built_at: '2026-11-17 09:00:00', cached: false,
  items: [
    { id: 'ToDo:TD-1', dt: 'ToDo', name: 'TD-1', title: 'Call Bob <b>', date: '2026-11-10', flag: 'late', area: 'To-dos', url: '/app/todo/TD-1', modified: 'm1', priority: 'High', ref: { dt: 'Sales Order', name: 'ilL-SAL-ORD-1', url: '/app/sales-order/ilL-SAL-ORD-1' } },
    { id: 'Purchase Order:PO-1', dt: 'Purchase Order', name: 'PO-1', title: 'Send PO-1 to the vendor', party: 'Acme', amount: 1200, why: 'Not sent', area: 'Purchasing', url: '/app/purchase-order/PO-1', modified: 'm2' } ],
  waiting: [ { id: 'Quotation:Q-1', dt: 'Quotation', name: 'Q-1', title: 'Follow up quote Q-1', waiting_on: 'Dealer', follow_up: '2026-11-20', url: '/app/quotation/Q-1' } ],
  brief: { late: 1, today: 0, follow_up: 0, open: 2, tickets: 0, shipped: { date: '2026-11-16', count: 2, amount: 20000 } } };
async function boot(roles, hash = '#pipeline', extra = {}) {
  const dom = new JSDOM(html, { url: 'https://x.test/command-center' + hash, runScripts: 'outside-only', pretendToBeVisual: true });
  const w = dom.window;
  w.addEventListener('error', e => errs.push('onerror: ' + e.message));
  w.console.error = (...a) => errs.push('console.error: ' + a.join(' '));
  w.scrollTo = () => {}; w.print = () => {}; w.prompt = () => 'x'; w.confirm = () => true;
  w.document.cookie = 'user_id=kevins%40x.com'; w.frappe = { csrf_token: 'tok' };
  w.CC_BOOT = Object.assign({ user: 'kevins@x.com', shell: 'new', roles, brief: true, tv_rotate: 20 }, extra);
  w.eval(`(function(){const w = window;\n${smoke.slice(from, to).join('\n')}\nwindow.__mock = { D, ST, BOARD, PUB, FLOW, saves };})();`);
  // My Desk endpoints (command_center.my_desk.*)
  const base = w.fetch; w.__md = [];
  w.fetch = async (url, opt) => {
    if (url.includes('command_center.my_desk.')) {
      const m = url.split('my_desk.')[1], body = opt && opt.body ? JSON.parse(opt.body) : {}; w.__md.push({ m, body });
      const ok = x => ({ ok: true, status: 200, json: async () => ({ message: x }) });
      if (m === 'get') return ok(JSON.parse(JSON.stringify(MD_DATA)));
      if (m === 'quick_add') return ok({ name: 'TD-9', date: '2026-11-18', ref: ['Sales Order', 'ilL-SAL-ORD-68552'], tag: 'sales' });
      if (m === 'set_state') return ok({ item_id: body.item_id, state: body.state, until: body.until || null });
      if (m === 'bulk') return ok({ done: body.item_ids.filter(i => i !== 'Purchase Order:PO-1' || body.state !== 'done'), failed: body.state === 'done' && body.item_ids.includes('Purchase Order:PO-1') ? [{ id: 'Purchase Order:PO-1', error: 'No permission' }] : [] });
      if (m.startsWith('waiting')) return ok({ today: '2026-11-17', team: body.team === 1, can_team: true, items: [
        { id: 'Quotation:Q-1', user: 'kevins@x.com', dt: 'Quotation', name: 'Q-1', title: 'Follow up <quote>', waiting_on: 'Dealer', note: 'sent rev B', follow_up: '2026-11-15', overdue: true, since: '2026-11-10', url: '/app/quotation/Q-1' },
        { id: 'ToDo:TD-7', user: 'jay@x.com', dt: 'ToDo', name: 'TD-7', title: 'Samples', waiting_on: 'Vendor', note: '', follow_up: '2026-11-25', overdue: false, since: '2026-11-12', url: '/app/todo/TD-7' } ] });
    }
    // phase 5: command bar search, bell, Order 360
    if (url.includes('command_center.search.') || url.includes('command_center.notifications.')) {
      const ok = x => ({ ok: true, status: 200, json: async () => ({ message: x }) });
      const m = url.split(/command_center\.(?:search|notifications)\./)[1].split('?')[0], body = opt && opt.body ? JSON.parse(opt.body) : {};
      (w.__p5 = w.__p5 || []).push({ m, url, body });
      if (m === 'search') return ok({ q: 'acme', hits: [ { dt: 'Sales Order', name: 'ilL-SAL-ORD-70001', title: 'Acme <Lighting>', sub: 'Completed', href: '#so-ilL-SAL-ORD-70001', inside: true },
        { dt: 'Customer', name: 'Acme', title: 'Acme', sub: 'Dealer', href: '/app/customer/Acme', inside: false } ] });
      if (m === 'get') return ok({ unread: 2, items: [ { name: 'N1', subject: 'Jay mentioned you on <b>SO</b>', type: 'Mention', from_user: 'jay@x.com', dt: 'Sales Order', doc: 'ilL-SAL-ORD-1', href: '#so-ilL-SAL-ORD-1', read: 0, at: '2026-11-17 08:00:00' },
        { name: 'N2', subject: 'Assigned PO-1', type: 'Assignment', from_user: '', dt: 'Purchase Order', doc: 'PO-1', href: '/app/purchase-order/PO-1', read: 0, at: '2026-11-16 08:00:00' } ] });
      if (m === 'mark_read') return ok({ marked: body.name ? 1 : 2 });
      if (m === 'order_360') { const so = decodeURIComponent(url.split('name=')[1] || '');
        return ok({ order: { name: so, customer: 'Acme', status: so.endsWith('70001') ? 'Completed' : 'To Deliver', transaction_date: '2026-10-01', grand_total: 5000, per_delivered: 100, per_billed: 50, po_no: 'PO-77', ill_estimated_ship_date: '2026-10-15', ill_floor_notes: '' },
          delivery_notes: [ { name: 'DN-1', docstatus: 1, posting_date: '2026-10-20', status: 'Completed', grand_total: 5000, tracking_number: '1Z9' } ],
          invoices: [ { name: 'ilL-ACC-SINV-1', docstatus: 1, posting_date: '2026-10-21', due_date: '2026-11-20', status: 'Unpaid', grand_total: 2500, outstanding_amount: 1000, custom_qbo_payment_link: 'https://pay.example/1' } ],
          payments: [ { name: 'PE-1', docstatus: 1, posting_date: '2026-10-25', paid_amount: 1500, mode_of_payment: 'ACH' } ],
          purchase_orders: [], work_orders: [ { name: 'WO-1', docstatus: 1, production_item: 'FIX-1', qty: 4, produced_qty: 4, status: 'Completed', planned_start_date: '2026-10-05' } ],
          comments: [ { name: 'C1', comment_type: 'Comment', content: 'Customer <i>happy</i>', owner: 'kevins@x.com', creation: '2026-10-26 10:00:00' } ],
          money: { billed: 2500, owed: 1000, paid: 1500 } }); }
    }
    return base(url, opt);
  };
  w.eval(js); await sleep(250);
  return w;
}
const go = async (w, h) => { w.location.hash = h; await sleep(150); };
const $ = (w, s) => w.document.querySelector(s);

(async () => {
  const w = await boot(['System Manager']);
  const cc = $(w, '#cc');
  check('shell class and sidebar are on', cc.classList.contains('shell') && !!$(w, '#ccside .side-i'));
  check('classic tabs are hidden behind the shell (still in the DOM)', !!$(w, '#ccnav'));
  check('pipeline overview is the active item', $(w, '#ccside .side-i.on').getAttribute('href') === '#pipeline');
  check('pipeline overview keeps the stage strip', !!$(w, '#ccmain .chev'));
  check('quick-link chips become an "Open in ERPNext" menu', !$(w, '#ccmain .qlinks') && !!$(w, '#ccmain details.ql-menu'));
  check('page description is a tooltip, not a paragraph', !$(w, '#ccmain .ph-h p') && !!$(w, '#ccmain .ph-info[title]'));
  check('groups render in job order', [...w.document.querySelectorAll('#ccside .side-gh')].map(x => x.textContent).join(',').startsWith('Today,Pipeline,Operations,Team,Insights,Admin'));
  await go(w, '#purch'); await sleep(200);
  check('purchasing: no stage strip off the overview', !$(w, '#ccmain .chev'));
  check('purchasing: sidebar follows the route', $(w, '#ccside .side-i.on').getAttribute('href') === '#purch');
  const putabs = [...w.document.querySelectorAll('.pu-tabs button')].map(b => b.dataset.putab);
  check('purchasing: flow strip is the tab row, Overview and Suppliers stay', putabs.join(',') === 'overview,suppliers' && !!$(w, '.pu-flow [data-putab="pos"]'));
  $(w, '.pu-flow [data-putab="pos"]').click(); await sleep(100);
  check('purchasing: a strip tile opens its tab', $(w, '.pu-flow [data-putab="pos"]').classList.contains('on'));
  await go(w, '#mfg'); await sleep(250);
  check('manufacturing: workbook views sit in a Reports menu', !!$(w, '.pb-tabs details.pb-rep [data-pbt="board"]') && !$(w, '.pb-tabs > [data-pbt="board"]'));
  $(w, '.pb-rep [data-pbt="report"]').click(); await sleep(150);
  check('manufacturing: picking a report opens it and names it', /Report: Monthly report/.test($(w, '.pb-rep summary').textContent));
  await go(w, '#so-ilL-SAL-ORD-1');
  check('a sales order page lights up Sales orders', $(w, '#ccside .side-i.on').getAttribute('href') === '#orders');
  await go(w, '#tasks');
  check('all tasks lights up Projects & tasks', $(w, '#ccside .side-i.on').getAttribute('href') === '#work');
  await go(w, '#wb');
  check('workbench lights up Workbench', $(w, '#ccside .side-i.on').getAttribute('href') === '#wb');
  check('document title follows the page', /Workbench · Command Center/.test(w.document.title));
  $(w, '#ccsidemini').click();
  check('collapse is remembered', cc.classList.contains('side-mini') && w.localStorage.getItem('cc.side.mini.kevins@x.com') === '1');
  $(w, '#ccsideopen').click();
  check('More opens the drawer', cc.classList.contains('side-open'));
  $(w, '.side-scrim').click();
  check('the scrim closes it', !cc.classList.contains('side-open'));

  // ---- phase 3: place kept on refresh, URL state, keys, view options ----
  await go(w, '#purch'); await sleep(150);
  const det = w.document.querySelector('#ccmain details:not(.ql-menu)') || w.document.querySelector('#ccmain details');
  if (det) det.open = true;
  w.document.querySelector('#ccrefresh').click(); await sleep(300);
  const det2 = w.document.querySelector('#ccmain details:not(.ql-menu)') || w.document.querySelector('#ccmain details');
  check('refresh keeps an open fold open', !det || (det2 && det2.open));
  $(w, '.pu-flow [data-putab="bills"]').click(); await sleep(50);
  check('the address bar follows the purchasing tab', w.location.hash === '#purch?tab=bills');
  await go(w, '#mfg?tab=paint'); await sleep(250);
  check('#mfg?tab=paint opens the Paint report', /Report: Paint/.test(($(w, '.pb-rep summary') || {}).textContent || ''));
  await go(w, '#orders?open=Quotation:QTN-9'); await sleep(250);
  check('?open= opens the record sheet', $(w, '#ccsheet2').classList.contains('on') && /QTN-9/.test($(w, '#ccsheet2').textContent));
  w.document.dispatchEvent(new w.KeyboardEvent('keydown', { key: 'Escape' })); await sleep(50);
  const key = k => w.document.dispatchEvent(new w.KeyboardEvent('keydown', { key: k, bubbles: true }));
  key('g'); key('u'); await sleep(150);
  check('g then u goes to Purchasing', w.location.hash.startsWith('#purch'));
  key('?'); check('? opens the shortcut list', $(w, '#cckeys').classList.contains('on') && /Next row/.test($(w, '#cckeys').textContent));
  key('Escape'); check('Esc closes it', !$(w, '#cckeys').classList.contains('on'));
  await go(w, '#inbox'); key('j'); key('j');
  check('j moves the row focus', w.document.querySelectorAll('#ccmain .kb-on').length === 1);
  key('/'); check('/ focuses the filter box', w.document.activeElement === $(w, '#ccq'));
  w.document.activeElement.blur();
  const pc = $(w, '#ccview [data-pref="compact"]'), pd = $(w, '#ccview [data-pref="dark"]');
  pc.checked = true; pc.onchange(); pd.checked = true; pd.onchange();
  check('compact rows and dark theme apply and persist', cc.classList.contains('compact') && cc.classList.contains('dark') && w.localStorage.getItem('cc.pref.dark.kevins@x.com') === '1');
  w.dispatchEvent(new w.Event('beforeprint')); check('printing drops the dark theme', !cc.classList.contains('dark'));
  w.dispatchEvent(new w.Event('afterprint')); check('and brings it back', cc.classList.contains('dark'));
  check('the stamp is relative', /updated (just now|\d+ min ago|\d)/.test($(w, '#ccstamp').textContent));

  // ---- phase 4: My Desk ----
  const wd = await boot(['System Manager'], '');
  await sleep(200);
  check('the new layout lands on My Desk', wd.location.hash === '' && $(wd, '#ccside .side-i.on').getAttribute('href') === '#desk');
  check('My Desk is first in the sidebar and the bottom bar', $(wd, '#ccside .side-i').getAttribute('href') === '#desk' && $(wd, '#ccbottom .side-i').getAttribute('href') === '#desk');
  const dt = () => $(wd, '#mdroot').textContent.replace(/\s+/g, ' ');
  check('daily brief: greeting, late count and yesterday shipped', /Kevin/.test(dt()) && /1 late/.test(dt()) && /\$20,000/.test(dt()));
  check('items grouped by area, titles escaped', /To-dos/.test(dt()) && /Purchasing/.test(dt()) && !$(wd, '#mdroot .md-b1 b') && /Call Bob <b>/.test(dt()));
  check('waiting on others lists the waiting item', /Waiting on others/.test(dt()) && /On Dealer/.test(dt()));
  $(wd, '#mdroot [data-mdf="late"]').click(); await sleep(30);
  check('Late filter shows only late items', wd.document.querySelectorAll('#mdroot .md-items li[data-mdid]').length === 1);
  $(wd, '#mdroot [data-mdf="all"]').click(); await sleep(30);
  $(wd, '#mdroot [data-mddone="ToDo:TD-1"]').click(); await sleep(30);
  check('Done strikes the row and offers Undo', !!$(wd, '#mdroot .md-pend [data-mdundo]'));
  $(wd, '#mdroot [data-mdundo]').click(); await sleep(30);
  check('Undo cancels it (nothing sent)', !$(wd, '#mdroot .md-pend') && !wd.__md.some(x => x.m === 'set_state'));
  $(wd, '#mdroot [data-mdid="Purchase Order:PO-1"] [data-mdsnooze="1"]').click(); await sleep(60);
  const sn = wd.__md.find(x => x.m === 'set_state');
  check('Later → Tomorrow snoozes to the next day', sn && sn.body.state === 'snooze' && sn.body.until === '2026-11-18' && !$(wd, '#mdroot [data-mdid="Purchase Order:PO-1"]'));
  $(wd, '#mdaddt').value = 'Call Acme re SO-68552 tomorrow #sales'; $(wd, '#mdadd').dispatchEvent(new wd.Event('submit', { cancelable: true })); await sleep(80);
  check('quick add posts the text', wd.__md.some(x => x.m === 'quick_add' && /SO-68552/.test(x.body.text)) && /linked to ilL-SAL-ORD-68552/.test($(wd, '#cctoast').innerHTML));
  $(wd, '#mdroot [data-mdwait]') && $(wd, '#mdroot [data-mdwait]').click(); await sleep(60);
  const sf = $(wd, '#sform');
  if (sf) { sf.querySelector('[name="on"]').value = 'Vendor'; sf.querySelector('[name="until"]').value = '2026-11-21'; sf.dispatchEvent(new wd.Event('submit', { cancelable: true })); await sleep(80); }
  check('Waiting on someone… saves who and when', wd.__md.some(x => x.m === 'set_state' && x.body.state === 'wait' && x.body.waiting_on === 'Vendor' && x.body.until === '2026-11-21'));

  // ---- phase 5: command bar, bell, Order 360 ----
  const wc = await boot(['System Manager'], '#pipeline');
  check('the top bar has a Search button and a bell', !!$(wc, '#cccmdb') && !!$(wc, '#ccbell'));
  await sleep(50);
  check('the bell shows the unread count', $(wc, '#ccbell .bell-n').textContent === '2');
  wc.document.dispatchEvent(new wc.KeyboardEvent('keydown', { key: 'k', ctrlKey: true })); await sleep(30);
  check('Ctrl+K opens the command bar with pages listed', $(wc, '#cccmd').classList.contains('on') && wc.document.activeElement === $(wc, '#cccmdq') && wc.document.querySelectorAll('#cccmdr .cmd-i').length > 10);
  const q = $(wc, '#cccmdq'); q.value = 'acme'; q.dispatchEvent(new wc.Event('input')); await sleep(300);
  const items = [...wc.document.querySelectorAll('#cccmdr .cmd-i')].map(x => x.textContent);
  check('typing searches ERPNext records and escapes titles', items[0].includes('Acme <Lighting>') && !$(wc, '#cccmdr b, #cccmdr Lighting') && (wc.__p5 || []).some(c => c.m === 'search' && c.url.includes('q=acme')));
  check('the quick-add action offers the typed text', items.some(t => t.includes('Add “acme” to My Desk')));
  q.dispatchEvent(new wc.KeyboardEvent('keydown', { key: 'Enter' })); await sleep(250);
  check('Enter opens the order inside the Command Center', wc.location.hash === '#so-ilL-SAL-ORD-70001' && !$(wc, '#cccmd').classList.contains('on'));
  check('a closed order shows Order 360 instead of "not open"', !!$(wc, '#so360[data-alone] .o3-t') && $(wc, '#ccmain').textContent.includes('still owed') && !$(wc, '#ccmain').textContent.includes('Order not open'));
  check('Order 360 lists shipped, invoiced, paid and building in date order', [...wc.document.querySelectorAll('#so360 .o3-t tbody tr td:nth-child(2)')].map(t => t.textContent).join(',') === 'Building,Shipped,Invoiced,Paid');
  check('Order 360 shows the pay link and escapes comments', !!$(wc, '#so360 a[href="https://pay.example/1"]') && !$(wc, '#so360 i') && $(wc, '#so360').textContent.includes('Customer <i>happy</i>'));
  await go(wc, '#so-ilL-SAL-ORD-1'); await sleep(150);
  check('an open order keeps its page and adds Order 360 below', !!$(wc, '#so360:not([data-alone]) .o3-t') && $(wc, '#ccmain').textContent.includes('Order lines'));
  $(wc, '#ccbellw').open = true; $(wc, '#ccbellw').dispatchEvent(new wc.Event('toggle')); await sleep(30);
  check('the bell lists notifications, escaped', wc.document.querySelectorAll('#ccbellpop .nt-i.unread').length === 2 && !$(wc, '#ccbellpop .nt-s b'));
  $(wc, '#ccbellpop [data-nt="N2"]').dispatchEvent(new wc.MouseEvent('click', { bubbles: true, cancelable: true })); await sleep(30);
  check('opening a notification marks it read', $(wc, '#ccbell .bell-n').textContent === '1' && wc.__p5.some(c => c.m === 'mark_read' && c.body.name === 'N2'));
  $(wc, '#ccbellw').open = true; $(wc, '#ccbellw').dispatchEvent(new wc.Event('toggle')); await sleep(30);
  $(wc, '#ccbellpop [data-ntall]').click(); await sleep(30);
  check('Mark all read clears the badge', $(wc, '#ccbell .bell-n').textContent === '' && !$(wc, '#ccbellpop .nt-i.unread'));
  wc.document.dispatchEvent(new wc.KeyboardEvent('keydown', { key: 'k', metaKey: true })); await sleep(20);
  $(wc, '#cccmdq').dispatchEvent(new wc.KeyboardEvent('keydown', { key: 'Escape' })); await sleep(20);
  check('Esc closes the command bar', !$(wc, '#cccmd').classList.contains('on'));

  // ---- phase 6: inline edit, bulk, waiting on, TV ----
  const w6 = await boot(['System Manager'], '#mfg?tab=board'); await sleep(250);
  const saves = w6.__mock.saves, esd = $(w6, '.ie[data-ie="Sales Order|ilL-SAL-ORD-67312|ill_estimated_ship_date|date"]');
  check('the order queue ship date can be edited in place', !!esd && !!$(w6, '.ie[data-ie="Sales Order|ilL-SAL-ORD-67312|ill_floor_notes|long"]'));
  if (esd) { esd.click(); await sleep(20); const inp = esd.querySelector('input'); check('clicking opens a date box with the current value', !!inp && inp.type === 'date' && inp.value === '2026-11-20');
    inp.value = '2026-11-24'; inp.dispatchEvent(new w6.KeyboardEvent('keydown', { key: 'Enter' })); await sleep(60);
    const last = saves[saves.length - 1] || {};
    check('Enter saves the one field through the gateway', last.dt === 'Sales Order' && last.name === 'ilL-SAL-ORD-67312' && JSON.stringify(last.values) === '{"ill_estimated_ship_date":"2026-11-24"}');
    check('the board keeps the new date', w6.__mock && esd.dataset.iev === '2026-11-24' && !esd.querySelector('input')); }
  const nt = $(w6, '.ie[data-ie="Sales Order|ilL-SAL-ORD-67312|ill_floor_notes|long"]'); const n0 = saves.length;
  if (nt) { nt.click(); await sleep(20); const ta = nt.querySelector('textarea'); ta.value = 'changed'; ta.dispatchEvent(new w6.KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); await sleep(30);
    check('Esc cancels an inline edit without saving', saves.length === n0 && !nt.querySelector('textarea') && nt.textContent.includes('A lns')); }
  check('Manufacturing links to TV mode', !!$(w6, '#ccmain a[href="#tv/mfg"]'));
  await go(w6, '#tv/mfg'); await sleep(250);
  check('TV mode hides the chrome and shows the floor', $(w6, '#cc').classList.contains('tv') && $(w6, '#tvroot h1').textContent === 'Today on the floor' && $(w6, '#tvroot').textContent.includes('past due'));
  check('TV mode hides dollars unless the setting is on', !$(w6, '#tvroot').textContent.includes('$'));
  w6.document.dispatchEvent(new w6.KeyboardEvent('keydown', { key: 'Escape' })); await sleep(200);
  check('Esc leaves TV mode', w6.location.hash.startsWith('#mfg') && !$(w6, '#cc').classList.contains('tv'));
  const tvm = await boot(['System Manager'], '#tv/exec', { tv_money: true }); await sleep(300);
  check('office TV shows the pipeline and, when allowed, the month goal panel', $(tvm, '#tvroot h1').textContent === 'Pipeline' && $(tvm, '#tvroot .tv-dots').children.length === 3);
  await go(w6, '#so-ilL-SAL-ORD-70001'); await sleep(200);
  check('Order 360 offers the order fields this site has for inline edit', w6.document.querySelectorAll('#so360 .o3-edit .ie').length === 2);
  await go(w6, '#desk'); await sleep(200);
  check('My Desk rows have checkboxes and a select-all hint', w6.document.querySelectorAll('#mdroot .md-sel').length === 2 && !!$(w6, '#mdroot [data-mdbulk="all"]'));
  $(w6, '#mdroot [data-mdbulk="all"]').click(); await sleep(30);
  check('select all shows the bulk bar', /2 selected/.test($(w6, '#mdroot .md-bulk').textContent));
  $(w6, '#mdroot [data-mdbulk="done"]').click(); await sleep(80);
  const bk = w6.__md.filter(c => c.m === 'bulk').pop();
  check('bulk done sends every selected row in one call', bk && bk.body.state === 'done' && bk.body.item_ids.length === 2);
  check('rows that failed stay selected, the rest leave', w6.document.querySelectorAll('#mdroot .md-item[data-mdid]').length === 1 && $(w6, '#mdroot .md-sel').checked && /1 could not be/.test($(w6, '#cctoast').textContent));
  $(w6, '#mdroot [data-mdbulk="1"]').click(); await sleep(80);
  const bk2 = w6.__md.filter(c => c.m === 'bulk').pop();
  check('bulk Tomorrow snoozes to the next day', bk2.body.state === 'snooze' && bk2.body.until === '2026-11-18');
  check('the sidebar has Waiting on under Today', !!$(w6, '#ccside a[href="#waiting"]'));
  await go(w6, '#waiting'); await sleep(200);
  check('Waiting on lists the marks, escaped, overdue first', /Follow up <quote>/.test($(w6, '#wtroot').textContent) && !!$(w6, '#wtroot tr.wt-due') && !$(w6, '#wtroot quote'));
  $(w6, '#wtroot [data-wtteam="1"]').click(); await sleep(150);
  check('System Managers can switch to the whole team', w6.__md.some(c => c.m.startsWith('waiting') && c.body.team === 1) && !!$(w6, '#wtroot th') && /Who/.test($(w6, '#wtroot thead').textContent));
  check('only your own rows offer Back to my list', w6.document.querySelectorAll('#wtroot [data-wtback]').length === 1);

  const viewer = await boot(['Command Center Viewer']);
  const names = [...viewer.document.querySelectorAll('#ccside .side-n')].map(x => x.textContent);
  check('a viewer without finance roles has no Finance item', !names.includes('Finance') && names.includes('Executive'));
  check('only System Manager gets the layout settings link', !names.includes('Layout settings'));

  const classic = await boot(['System Manager'], '#pipeline', { shell: 'classic' });
  check('classic boot: no shell, quick-link chips as before', !$(classic, '#cc').classList.contains('shell') && !$(classic, '#ccside') && !!$(classic, '#ccmain .qlinks'));

  console.log(errs.length ? 'ERRORS:\n' + errs.join('\n') : 'NO ERRORS');
  process.exit(errs.length ? 1 : 0);
})();
