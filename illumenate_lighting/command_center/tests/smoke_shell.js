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

async function boot(roles, hash = '#pipeline', extra = {}) {
  const dom = new JSDOM(html, { url: 'https://x.test/command-center' + hash, runScripts: 'outside-only', pretendToBeVisual: true });
  const w = dom.window;
  w.addEventListener('error', e => errs.push('onerror: ' + e.message));
  w.console.error = (...a) => errs.push('console.error: ' + a.join(' '));
  w.scrollTo = () => {}; w.print = () => {}; w.prompt = () => 'x'; w.confirm = () => true;
  w.document.cookie = 'user_id=kevins%40x.com'; w.frappe = { csrf_token: 'tok' };
  w.CC_BOOT = Object.assign({ user: 'kevins@x.com', shell: 'new', roles, brief: true, tv_rotate: 20 }, extra);
  w.eval(`(function(){const w = window;\n${smoke.slice(from, to).join('\n')}\nwindow.__mock = { D, ST, BOARD, PUB, FLOW };})();`);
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

  const viewer = await boot(['Command Center Viewer']);
  const names = [...viewer.document.querySelectorAll('#ccside .side-n')].map(x => x.textContent);
  check('a viewer without finance roles has no Finance item', !names.includes('Finance') && names.includes('Executive'));
  check('only System Manager gets the layout settings link', !names.includes('Layout settings'));

  const classic = await boot(['System Manager'], '#pipeline', { shell: 'classic' });
  check('classic boot: no shell, quick-link chips as before', !$(classic, '#cc').classList.contains('shell') && !$(classic, '#ccside') && !!$(classic, '#ccmain .qlinks'));

  console.log(errs.length ? 'ERRORS:\n' + errs.join('\n') : 'NO ERRORS');
  process.exit(errs.length ? 1 : 0);
})();
