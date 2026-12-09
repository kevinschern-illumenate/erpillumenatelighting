  /* ---------------- render ---------------- */
  const agNavCount = () => { const m = (AG.list || []).find(x => x.name === agDefault()); return m && m.status === 'Open' && m.open ? m.open : null; };
  let WORK_SEG = false;
  const workSeg = () => `<div class="seg" style="margin:-8px 0 20px"><button data-go="work" class="${S.view === 'work' || S.view.startsWith('p-') ? 'on' : ''}">Projects</button><button data-go="tasks" class="${S.view === 'tasks' ? 'on' : ''}">All tasks &amp; to-dos</button></div>`;
  let LAST_VIEW = null;
  function render() {
    const m = M();
    $('#ccstamp').textContent = 'Live from ERPNext · updated ' + new Date(D.generated.replace(' ', 'T')).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' });
    if (REDIRECT[S.view]) { S.view = REDIRECT[S.view]; history.replaceState(null, '', '#' + S.view); }
    let v = S.view; const so = v.startsWith('so-') ? decodeURIComponent(v.slice(3)) : null, pid = v.startsWith('p-') ? v.slice(2) : null;
    const dsid = v.startsWith('design/') ? decodeURIComponent(v.slice(7)) : null;
    const tv = v === 'tv/mfg' || v === 'tv/exec'; root.classList.toggle('tv', tv);
    const known = PIPE.concat(['desk', 'waiting', 'inbox', 'finance', 'work', 'tasks', 'rec', 'exec', 'review', 'catalog']);
    if (v === 'catalog' && WHO && !catOK()) { v = S.view = 'pipeline'; history.replaceState(null, '', '#pipeline'); }
    if (!tv && !so && !pid && !dsid && !known.includes(v) && !wbIsView() && !agIsView()) { v = S.view = 'pipeline'; }
    if (plIsView() && ((!PL.data && !PL.err) || PL.stale)) { PL.stale = false; plLoad(true); }
    const group = wbIsView() ? 'wb' : agIsView() ? 'agenda' : so || dsid || PIPE.includes(v) ? 'pipeline' : (pid || v === 'work' || v === 'tasks') ? 'work' : v;
    const TOP = [['desk', 'My Desk', null, null], ['pipeline', 'Sales pipeline', null, null], ['exec', 'Executive', null, null], ['inbox', 'Inbox', m.tOpen.length, m.tOld.length > 3 ? 'bad' : m.tOld.length ? 'warn' : 'good'],
      ['finance', 'Finance', null, D.fin.mtd >= m.goalPace ? 'good' : 'warn'], ['work', 'Projects & tasks', m.overdue.length, m.overdue.length ? 'warn' : 'good'], ['review', 'Review', null, null], ['agenda', 'Agenda', agNavCount(), null], ['wb', 'Workbench', null, null]].concat(catOK() ? [['catalog', 'Catalog', null, CAT.dirty ? 'warn' : null]] : []).concat([['rec', 'Recommendations', null, 'info']]);
    shellNav(v, m);
    $('#ccnav').innerHTML = TOP.map(([k, n, c, s]) => `<a class="cc-tab ${group === k ? 'on' : ''}" href="#${k}">${s ? `<span class="dot ${s}"></span>` : ''}${n}${c ? `<span class="ct">${c}</span>` : ''}</a>`).join('');
    CUR_M = m; CUR_STEP = dsid ? 'design' : (PIPE.includes(v) && !so) ? v : null; WORK_SEG = group === 'work' && !pid; CUR_LINKS = so ? 'so' : pid ? 'project' : dsid ? 'design' : v;
    let html;
    if (tv) html = V.tv(v);
    else if (so) html = V.so(m, so);
    else if (pid) html = V.project(m, pid);
    else if (dsid) html = V.designSched(m, dsid);
    else if (wbIsView()) html = WB.html(v);
    else if (agIsView()) html = AG.html();
    else if (v === 'exec') html = EX.html();
    else if (v === 'review') html = RV.html();
    else if (v === 'catalog') html = V.catalog();
    else if (v === 'purch') html = V.purch(m);
    else html = ({ inbox: V.inbox, finance: V.fin, tasks: V.tasks })[v] ? ({ inbox: V.inbox, finance: V.fin, tasks: V.tasks })[v](m) : V[v](m);
    CUR_STEP = null; WORK_SEG = false; CUR_LINKS = null;
    // same page again (a refresh, a filter): keep open folds, scroll and focus; a new page starts fresh
    if (LAST_VIEW === S.view) keepPlace($('#ccmain'), () => { $('#ccmain').innerHTML = html; }); else $('#ccmain').innerHTML = html;
    LAST_VIEW = S.view;
    catShow(v === 'catalog' && catOK()); if (v === 'catalog') { catBind(); if (!WHO) whoami(); }
    bind(); bindProjects(); bindPipe(); bindStages(); if (wbIsView()) WB.mount();
    if (v === 'desk') MD.mount(); if (v === 'waiting') WT.mount(); if (tv) TV.mount(); if (v === 'exec') EX.mount(); if (v === 'review') RV.mount(); if (v === 'mfg') PB.mount(); if (v === 'ship') { FL.mount(); const fr = $('#flrefresh'); if (fr) fr.onclick = () => { FL.at = 0; flFetch(true); }; } if (v === 'purch') PU.mount(); if (agIsView()) AG.mount();
    if (so && !PU.data && !PU.busy && !PU.err) puFetch();
    if (so) o3Mount(so);
    root.querySelectorAll('[data-go]').forEach(b => b.onclick = () => { location.hash = b.dataset.go; });
    stampTick(); syncTabUrl(); openPending();
  }
  function bind() {
    bindSV();
    root.querySelectorAll('.tile[data-v]').forEach(el => el.onclick = () => { location.hash = el.dataset.v; });
    root.querySelectorAll('select[data-f]').forEach(el => el.onchange = () => { S[el.dataset.f] = el.value; S.limit = 30; render(); });
    root.querySelectorAll('input[data-f="mine"]').forEach(el => el.onchange = () => { S.mine = el.checked; render(); });
    root.querySelectorAll('.seg button[data-st]').forEach(el => el.onclick = () => { S.status = el.dataset.st; S.limit = 30; render(); });
    root.querySelectorAll('[data-more]').forEach(el => el.onclick = () => { S.limit += 30; render(); });
    root.querySelectorAll('[data-done]').forEach(b => b.onclick = async () => {
      b.disabled = true; b.textContent = '…';
      try { for (const id of b.dataset.done.split(',')) await call('frappe.client.set_value', { doctype: 'ToDo', name: id, fieldname: 'status', value: 'Closed' }); toast('Marked done in ERPNext'); await load(); }
      catch (e) { toast('Could not close: ' + esc(e.message)); b.disabled = false; b.textContent = '✓ Done'; }
    });
    mrBind(root);
  }
  // "Draft MR" buttons (shortage rows and low-stock rows): one draft Material Request through the purchasing
  // board endpoint (company and warehouse come from ilL-Purchasing-Settings). Nothing is submitted.
  function mrBind(scope) {
    const go = async (b, item, qty, date) => {
      b.disabled = true; b.textContent = '…';
      try { const res = await puPost('draft_material_request', { items: [{ item, qty, schedule_date: date }] });
        toast(`Draft ${esc(res.name)} created, not submitted · <a target="_blank" href="/app/material-request/${encodeURIComponent(res.name)}">Open</a>`); if (S.view === 'purch') puFetch(); else await load(); }
      catch (e) { toast('Could not create: ' + esc(e.message)); b.disabled = false; b.textContent = 'Draft MR'; }
    };
    scope.querySelectorAll('[data-mr]').forEach(b => b.onclick = () => { const r = puShort().find(x => x.item === b.dataset.mr); if (!r) return;
      go(b, r.item, Math.ceil(r.short_firm > 0 ? r.short_firm : r.short_all || 1), r.need_by && r.need_by > TODAY ? r.need_by : addDays(TODAY, r.lead || 14)); });
    scope.querySelectorAll('[data-mrlow]').forEach(b => b.onclick = () => go(b, b.dataset.mrlow, +b.dataset.qty || 1, addDays(TODAY, 14)));
  }
  const addDays = (d, n) => { const t = new Date(d + 'T12:00'); t.setDate(t.getDate() + n); return t.toISOString().slice(0, 10); };
  // A session that opened /command-center before the desk has no CSRF token on this page (the Web Page
  // renders "None"). The desk page always carries one, so read it from there once and reuse it.
  let csrfFetch = null;
  function ensureCsrf() {
    if (CSRF()) return Promise.resolve(CSRF());
    if (!csrfFetch) {
      csrfFetch = fetch('/app', { credentials: 'same-origin' })
        .then(r => (r.ok ? r.text() : ''))
        .then(html => { const m = html.match(/csrf_token\s*=\s*["']([0-9a-f]{16,})["']/); if (m) { window.frappe = window.frappe || {}; frappe.csrf_token = m[1]; } return m ? m[1] : null; })
        .catch(() => null)
        .finally(() => { csrfFetch = null; });
    }
    return csrfFetch;
  }
  async function call(method, args) {
    const tok = CSRF() || await ensureCsrf(); if (!tok) throw new Error('please log in to ERPNext first');
    const r = await fetch('/api/method/' + method, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-Frappe-CSRF-Token': tok }, body: JSON.stringify(args) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) { let msg = r.status + ''; try { msg = JSON.parse(JSON.parse(j._server_messages)[0]).message; } catch (e) { msg = j.exception || msg; } throw new Error(String(msg).replace(/<[^>]+>/g, '')); }
    return j.message;
  }
  function toast(html) { const t = $('#cctoast'); t.innerHTML = html; t.style.display = 'block'; clearTimeout(t._h); t._h = setTimeout(() => t.style.display = 'none', 6000); }

