  /* ---------------- new layout (v11): sidebar grouped by job ----------------
     On when the page boots with CC_BOOT.shell === 'new' (ilL-Command-Center-Settings, or ?shell=new).
     The classic top tabs stay in the DOM but are hidden; every view renders the same HTML, and
     header() swaps the quick-link chips for an "Open in ERPNext" menu and keeps the stepper for the
     pipeline overview only. Counts in the sidebar come from the same numbers as the classic tabs. */
  const BOOT = window.CC_BOOT || {};
  const SHELL = BOOT.shell === 'new';
  const ROLES = new Set(BOOT.roles || []);
  // no roles in the boot (an old page or a test) = show everything, the data calls gate anyway
  const hasRole = (...r) => !ROLES.size || ROLES.has('System Manager') || ROLES.has('Administrator') || r.some(x => ROLES.has(x));
  const FIN_ROLES = ['Command Center Finance', 'Accounts Manager', 'Accounts User'];
  const ICON = {
    desk: 'M4 5h12v8H4zM2 15h16', inbox: 'M3 11l2-6h10l2 6v4H3zM3 11h4l1 2h4l1-2h4', agenda: 'M4 4h12v13H4zM7 2v4M13 2v4M7 9h6M7 12h4',
    pipeline: 'M3 15l4-5 3 3 6-8', design: 'M4 16l3-1 9-9-2-2-9 9zM12 6l2 2', quotes: 'M5 3h7l3 3v11H5zM8 9h5M8 12h5', orders: 'M3 4h2l2 9h8l2-6H6M8 17h.01M15 17h.01',
    service: 'M10 3a6 6 0 0 0-6 6v3h3V9H5M15 9h-2v3h3V9a6 6 0 0 0-6-6M16 12v2a3 3 0 0 1-3 3h-2',
    purch: 'M3 6h14l-1 9H4zM7 6V4h6v2', mfg: 'M3 17V8l4 3V8l4 3V8l4 3V4h2v13z', ship: 'M2 6h10v8H2zM12 9h3l3 3v2h-6M5 17h.01M14 17h.01',
    work: 'M4 5h12M4 10h12M4 15h8', review: 'M3 10s3-5 7-5 7 5 7 5-3 5-7 5-7-5-7-5zM10 12a2 2 0 1 0 0-4', exec: 'M4 16V9M8 16V5M12 16v-4M16 16V7',
    finance: 'M10 3v14M14 6H8.5a2.5 2.5 0 0 0 0 5h3a2.5 2.5 0 0 1 0 5H6', rec: 'M10 3l2 4 4 .5-3 3 .8 4.5L10 13l-3.8 2 .8-4.5-3-3L8 7z',
    wb: 'M3 4h6v6H3zM11 4h6v6h-6zM3 12h6v5H3zM11 12h6v5h-6z', catalog: 'M4 3h9l3 3v11H4zM7 8h6M7 11h6M7 14h3', settings: 'M10 7a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM10 2v2M10 16v2M2 10h2M16 10h2M4.2 4.2l1.4 1.4M14.4 14.4l1.4 1.4M4.2 15.8l1.4-1.4M14.4 5.6l1.4-1.4',
    more: 'M4 10h.01M10 10h.01M16 10h.01', collapse: 'M12 5l-5 5 5 5',
  };
  const icon = k => `<svg class="ico" viewBox="0 0 20 20" width="18" height="18" aria-hidden="true"><path d="${ICON[k] || ICON.more}" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
  // [group label, [key, label, icon, show?]]; key = the #hash (or a full href for settings links)
  const SIDE = [
    ['Today', [['inbox', 'Inbox', 'inbox'], ['agenda', 'Agenda', 'agenda']]],
    ['Pipeline', [['pipeline', 'Overview', 'pipeline'], ['design', 'Design', 'design'], ['quotes', 'Quotes', 'quotes'], ['orders', 'Sales orders', 'orders'], ['service', 'Service', 'service']]],
    ['Operations', [['purch', 'Purchasing', 'purch'], ['mfg', 'Manufacturing', 'mfg'], ['ship', 'Shipping', 'ship']]],
    ['Team', [['work', 'Projects & tasks', 'work'], ['review', 'Review', 'review']]],
    ['Insights', [['exec', 'Executive', 'exec'], ['finance', 'Finance', 'finance', () => hasRole(...FIN_ROLES)], ['rec', 'Recommendations', 'rec']]],
    ['Admin', [['wb', 'Workbench', 'wb'], ['catalog', 'Catalog', 'catalog', () => catOK()], ['/app/ill-command-center-settings', 'Layout settings', 'settings', () => hasRole()]]],
  ];
  const SIDE_EXTRA = [];   // later phases push [groupIndex, position, item] here (My Desk, ...)
  function sideItems() {
    const groups = SIDE.map(([g, items]) => [g, items.slice()]);
    SIDE_EXTRA.forEach(([gi, pos, item]) => groups[gi][1].splice(pos, 0, item));
    return groups.map(([g, items]) => [g, items.filter(it => !it[3] || it[3]())]).filter(([, items]) => items.length);
  }
  // which sidebar item a #view belongs to
  function sideKey(v) {
    if (v.startsWith('so-')) return 'orders';
    if (v.startsWith('p-') || v === 'tasks' || v === 'work') return 'work';
    if (v.startsWith('design/')) return 'design';
    if (typeof wbIsView === 'function' && wbIsView()) return 'wb';
    if (typeof agIsView === 'function' && agIsView()) return 'agenda';
    return v.split('/')[0];
  }
  const SIDE_COUNT = {};   // key -> [count, tone], filled by shellCounts on every render
  function shellCounts(m) {
    let sum = {}; try { sum = stageSum(m); } catch (e) { }
    PIPE.forEach(k => { if (k === 'pipeline' || !sum[k]) return; try { const [v, , tone] = sum[k](); SIDE_COUNT[k] = [v, tone]; } catch (e) { } });
    SIDE_COUNT.inbox = [m.tOpen.length || null, m.tOld.length > 3 ? 'bad' : m.tOld.length ? 'warn' : null];
    SIDE_COUNT.work = [m.overdue.length || null, m.overdue.length ? 'warn' : null];
    SIDE_COUNT.agenda = [agNavCount(), null];
    SIDE_COUNT.finance = [null, D.fin && D.fin.mtd >= m.goalPace ? 'good' : 'warn'];
    SIDE_COUNT.catalog = [null, CAT.dirty ? 'warn' : null];
  }
  function sideLink([k, n, ic], cur) {
    const ext = k.startsWith('/'), [c, tone] = SIDE_COUNT[k] || [];
    const cnt = c === 0 || c === '0' || c == null || c === '…' ? '' : `<span class="side-ct ${tone || ''}">${esc(c)}</span>`;
    const dot = !cnt && tone && tone !== 'good' ? `<span class="dot ${tone}" aria-label="${tone === 'bad' ? 'needs attention' : 'check'}"></span>` : '';
    return `<a class="side-i ${cur === k ? 'on' : ''}" href="${ext ? k : '#' + k}"${ext ? ' target="_blank" rel="noopener"' : ''}${cur === k ? ' aria-current="page"' : ''} title="${esc(n)}">${icon(ic)}<span class="side-n">${esc(n)}</span>${cnt}${dot}</a>`;
  }
  function shellNav(v, m) {
    if (!SHELL) return;
    shellCounts(m);
    const cur = sideKey(v), side = $('#ccside');
    side.innerHTML = `<div class="side-scroll">${sideItems().map(([g, items]) => `<div class="side-g"><div class="side-gh">${esc(g)}</div>${items.map(it => sideLink(it, cur)).join('')}</div>`).join('')}</div>
      <button type="button" class="side-mini-b" id="ccsidemini" aria-label="Collapse the sidebar" title="Collapse the sidebar">${icon('collapse')}<span class="side-n">Collapse</span></button>`;
    $('#ccsidemini').onclick = () => { const on = !root.classList.contains('side-mini'); root.classList.toggle('side-mini', on); try { localStorage.setItem('cc.side.mini.' + USER, on ? '1' : ''); } catch (e) { } };
    const bottom = SIDE_EXTRA.filter(x => x[3]).map(x => x[2]).concat([['pipeline', 'Pipeline', 'pipeline'], ['inbox', 'Inbox', 'inbox'], ['mfg', 'Mfg', 'mfg'], ['work', 'Tasks', 'work']]);
    $('#ccbottom').innerHTML = bottom.slice(0, 4).map(it => sideLink(it, cur)).join('') +
      `<button type="button" class="side-i" id="ccsideopen" aria-label="All pages">${icon('more')}<span class="side-n">More</span></button>`;
    $('#ccsideopen').onclick = () => root.classList.toggle('side-open');
    side.querySelectorAll('a').forEach(a => a.addEventListener('click', () => root.classList.remove('side-open')));
    document.title = (BOOT.title_prefix || '') + (sideItems().flatMap(([, i]) => i).find(i => i[0] === cur) || [, 'Command Center'])[1] + ' · Command Center';
  }
  // "Open in ERPNext" menu for the page header (replaces the quick-link chips)
  function qlMenu(k) {
    let l = QL[k]; if (!l) return '';
    if (k === 'rec') l = [['All notes', '/app/note'], ['Edit “This week”', '/app/note/' + ((D.noteNames || {})['Command Center – This week'] || '')], ['Edit “Recommendations”', '/app/note/' + ((D.noteNames || {})['Command Center – Recommendations'] || '')]];
    return `<details class="ql-menu no-print"><summary class="cc-btn soft">Open in ERPNext ▾</summary><div class="ql-pop">${l.map(([n, u]) => `<a target="_blank" rel="noopener" href="${u}">${esc(n)}</a>`).join('')}</div></details>`;
  }
  const textOnly = h => String(h || '').replace(/<[^>]*>/g, '').replace(/\s+/g, ' ').trim();
  function shellInit() {
    if (!SHELL) return;
    root.classList.add('shell');
    try { if (localStorage.getItem('cc.side.mini.' + USER)) root.classList.add('side-mini'); } catch (e) { }
    const side = document.createElement('aside'); side.id = 'ccside'; side.className = 'cc-side no-print'; side.setAttribute('aria-label', 'Command Center pages');
    const bottom = document.createElement('nav'); bottom.id = 'ccbottom'; bottom.className = 'cc-bottom no-print'; bottom.setAttribute('aria-label', 'Main pages');
    const scrim = document.createElement('div'); scrim.className = 'side-scrim'; scrim.onclick = () => root.classList.remove('side-open');
    const top = $('.cc-top'); top.after(side); side.after(scrim); root.appendChild(bottom);
    const t = $('.cc-title'); if (t) t.textContent = 'Command Center';
  }
  // close the "Open in ERPNext" menu on an outside click
  document.addEventListener('click', e => { root.querySelectorAll('details.ql-menu[open]').forEach(d => { if (!d.contains(e.target)) d.open = false; }); });
