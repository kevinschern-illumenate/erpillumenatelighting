  /* ---------------- shared bits for the executive and review pages ---------------- */
  const feedList = (rows, empty) => (rows = (rows || []).filter(a => !(S.meeting && a.reference_doctype === 'ToDo'))).length
    ? `<ul class="wb-audit">${rows.map(a => `<li><span>${fmtd(a.creation)}</span> <b>${esc(SHORT[a.owner] || String(a.owner || '').split('@')[0])}</b> · ${link(a.reference_doctype, a.reference_name)} — ${esc(wbPlain(a.content).replace(/^Command Center:\s*/, '').slice(0, 160))}</li>`).join('')}</ul>`
    : `<div class="empty" style="padding:8px">${empty}</div>`;
  const printBtn = id => `<button class="cc-btn soft" id="${id}">Print / PDF</button>`;

  /* ---------------- executive overview (phase 3) ----------------
     Pipeline value and "decisions" come from the gateway's overview action (so they respect each
     person's ERPNext permissions and the Finance role). Break-even, SPIF and ticket age come from
     the data the page already loads. Finance numbers fail closed: hidden until the gateway says yes. */
  const EX = { data: null, err: null, busy: false, at: 0, feed: null };
  const EX_OPEN = { 'Quotation': /^Open$/i, 'Sales Order': /^To Deliver/i, 'Purchase Order': /^To Receive/i, 'Sales Invoice': /^(Unpaid|Overdue|Partly Paid)/i };
  const exStage = dt => {
    const s = EX.data && EX.data.stats && EX.data.stats[dt]; if (!s || !EX_OPEN[dt]) return null;
    const open = s.statuses.filter(x => EX_OPEN[dt].test(x[0]));
    return { n: open.reduce((a, x) => a + x[1], 0), v: open.reduce((a, x) => a + x[2], 0) };
  };
  const lockedStat = (title, why) => stat(title, '🔒', why).replace('card stat', 'card stat locked');
  EX.body = () => {
    const m = CUR_M || M(), p = pipeData(m), X = EX.data, fin = X ? X.finance_ok : null;
    const qs = exStage('Quotation'), os = exStage('Sales Order');
    const finWhy = EX.err ? 'Unavailable right now' : fin === false ? 'Needs the Command Center Finance role' : 'Loading…';
    const kpis = [
      stat('New dealers this month', `${m.newThis.length}<span class="small"> / 8</span>`, `${m.new3k.length} at $3K+ · on pace by today: ${(8 * m.pace).toFixed(1)}`, '', meter(m.newThis.length / 8, m.pace)),
      stat('Quotes out', qs ? qs.n : p.qOut.length, money(qs ? qs.v : p.qVal) + ' waiting on dealers'),
      stat('Open sales orders', os ? os.n : D.ship.length, money(os ? os.v : p.soVal) + ' still to deliver'),
      fin === true ? stat('Invoiced this month', money(D.fin.mtd), `${Math.round(D.fin.mtd / D.fin.goal * 100)}% of ${money(D.fin.goal)} target`, '', meter(D.fin.mtd / D.fin.goal, m.pace)) : lockedStat('Invoiced this month', finWhy),
      fin === true ? stat('Receivables', money(D.fin.ar), `${D.ar.length} open invoices`) : lockedStat('Receivables', finWhy),
      stat('Tickets waiting over 2 days', m.tOld.length, `${m.tOpen.length} open in total`, m.tOld.length ? 'bad' : ''),
    ];
    const bars = [], add = (dt, label, color, status) => { const s = exStage(dt); if (s) bars.push({ html: `<a href="#wb/${encodeURIComponent(dt)}${status ? '/' + encodeURIComponent(status) : ''}">${label}</a>`, value: s.v, color, title: s.n + ' records' }); };
    add('Quotation', 'Quotes out', '#2a78d6', 'Open'); add('Sales Order', 'Open sales orders', '#4c90e1'); add('Purchase Order', 'Open purchase orders (spend)', '#eda100'); add('Sales Invoice', 'Invoices outstanding', '#067647');
    const dec = [];
    if (X) X.signals.forEach(s => dec.push({ n: s.count, l: s.label, href: '#wb/' + encodeURIComponent(s.dt) + (s.status ? '/' + encodeURIComponent(s.status) : ''), tone: s.count ? s.tone : 'clear' }));
    dec.push({ n: m.late.length, l: 'Material lines past their order-by date', href: '#purch', tone: m.late.length ? 'bad' : 'clear' });
    dec.push({ n: p.qDraft.length, l: 'Quote drafts not sent yet', href: '#quotes', tone: p.qDraft.length ? 'warn' : 'clear' });
    dec.push({ n: m.dup.length, l: 'Duplicate or stale work orders', href: '#mfg', tone: m.dup.length ? 'warn' : 'clear' });
    dec.push({ n: m.spifQ.length, l: 'Orders qualifying for SPIF', href: '#pipeline', tone: m.spifQ.length ? 'info' : 'clear' });
    const rank = { bad: 0, warn: 1, info: 2, clear: 3 };
    dec.sort((a, b) => rank[a.tone] - rank[b.tone] || b.n - a.n);
    const waiting = D.tk.filter(t => t.status === 'Open' || t.status === 'Replied');
    const ageRows = [['0–2 days', 0, 2], ['3–5 days', 3, 5], ['6–10 days', 6, 10], ['Over 10 days', 11, 1e9]].map(([l, a, b]) => ({ label: l, value: waiting.filter(t => t.age >= a && t.age <= b).length, color: b > 10 ? '#eb6834' : '#2a78d6' }));
    const note = (D.notes || {})['Command Center – This week'];
    return `<div class="ex-kpis">${kpis.join('')}</div><div class="grid">
      ${card('Pipeline value by stage', 'Open records only. Click a bar to see them in the Workbench.', hbars(bars, { lw: '220px', fmt: kfmt }) + (EX.err ? `<p class="small">Live stage values are unavailable: ${esc(EX.err)}</p>` : !X ? '<p class="small">Loading…</p>' : ''), 's8')}
      ${card('Break-even this month', '8 new dealers, each ordering $3K+', `<div class="ring-wrap" style="margin-top:4px">${ring(m.newThis.length, 8, '#2a78d6', 'new dealers', 112)}<div><div class="small">At $3K+ this month</div><div style="font-size:20px;font-weight:700">${m.new3k.length}</div><div class="small" style="margin-top:8px">Active dealers (90 days)</div><div style="font-size:20px;font-weight:700">${D.active90}</div><div class="small" style="margin-top:8px">SPIF qualifying orders</div><div style="font-size:20px;font-weight:700">${m.spifQ.length}</div></div></div>`, 's4')}
      ${card('Decisions this week', 'Late, expiring or stuck. Click one to see the records.', `<div class="dec-grid">${dec.map(d => `<a class="dec ${d.tone}" href="${d.href}"><span class="n">${d.n}</span><span class="l">${esc(d.l)}</span></a>`).join('')}</div>${EX.err ? `<p class="small" style="margin-top:10px">Some counts are missing: ${esc(EX.err)}</p>` : !X ? '<p class="small" style="margin-top:10px">Loading the rest…</p>' : ''}`, 's12')}
      ${card('How long tickets have waited', 'Open and replied tickets, business days since created', hbars(ageRows, { lw: '120px' }), 's4')}
      ${card('This week', '', `<div class="note">${note || '<div class="empty">No note yet</div>'}</div>`, 's4', `<span class="calc">${noteLink('Command Center – This week')}</span>`)}
      ${card('Recent changes', 'Made from the Command Center, newest first', EX.feed ? feedList(EX.feed.slice(0, 12), 'No changes made from the Command Center yet.') : (EX.err ? '<div class="empty">Unavailable</div>' : '<div class="empty">Loading…</div>'), 's4')}
    </div>`;
  };
  EX.html = () => header('Executive overview', 'Where the pipeline stands, how far we are from break-even, and what needs a decision this week.',
    `<div class="toolbar no-print"><a class="cc-btn soft" style="text-decoration:none" href="#tv/exec" title="Full-screen board for an office TV">TV mode</a><button class="cc-btn soft" id="exrefresh">Refresh</button>${printBtn('exprint')}</div>`) + `<div id="exroot">${EX.body()}</div>`;
  async function exFetch(manual) {
    if (EX.busy) return; EX.busy = true; EX.err = null;
    try { const [o, f] = await Promise.all([gw('overview'), gw('feed', { limit: 30 })]); EX.data = o; EX.feed = f.rows; EX.at = Date.now(); if (manual) toast('Executive view refreshed'); }
    catch (e) { EX.err = e.message; }
    EX.busy = false;
    if (S.view === 'exec') { const r = $('#exroot'); if (r) r.innerHTML = EX.body(); }
  }
  EX.mount = () => {
    const r = $('#exrefresh'); if (r) r.onclick = () => exFetch(true);
    const p = $('#exprint'); if (p) p.onclick = () => window.print();
    if (!EX.busy && (!EX.data || Date.now() - EX.at > 120000)) exFetch();
  };

  /* ---------------- project review mode (phase 4) ----------------
     Step 0 is the overview of every active project; then one page per project. Arrow keys move
     between them. "Print / PDF" lays every project out one per page for the meeting pack. */
  const RV = { i: 0, all: false, feed: null, fbusy: false };
  const rvProjects = () => D.projects.filter(p => p.status === 'Open' && p.tasks.length).sort((a, b) => b.over - a.over || String(a.end || '9').localeCompare(String(b.end || '9')));
  const rvLive = p => p.tasks.filter(t => t.status !== 'Completed' && t.status !== 'Cancelled');
  const rvWeek = t => t.end && t.end >= TODAY && t.end <= addDays(TODAY, 7);
  function rvOverview(ps) {
    const live = ps.flatMap(rvLive);
    const rows = ps.map((p, k) => { const lv = rvLive(p);
      return `<tr data-rvgo="${k + 1}" style="cursor:pointer"><td><b style="font-weight:600">${esc(p.project_name)}</b><div class="m">${esc(p.name)}${p.customer ? ' · ' + esc(p.customer) : ''}</div></td>
        <td style="min-width:140px">${statusBar(p.tasks)}<div class="m">${p.done}/${p.tasks.length} done · ${p.pct}%</div></td>
        <td class="num">${p.over ? badge(p.over, 'bad') : 0}</td><td class="num">${lv.filter(rvWeek).length}</td><td class="num">${lv.filter(t => !t.owners.length).length || 0}</td>
        <td>${p.next ? esc(p.next.subject) + `<div class="m">${fmtd(p.next.end)}</div>` : '<span class="calc">—</span>'}</td><td>${avs(p.team)}</td></tr>`; });
    return `<section class="rv-step"><div class="grid" style="margin-bottom:20px">
      ${stat('Active projects', ps.length, '').replace('card stat', 'card stat s3')}
      ${stat('Open tasks', live.length, '').replace('card stat', 'card stat s3')}
      ${stat('Overdue', live.filter(tOver).length, 'Past their end date', live.some(tOver) ? 'bad' : '').replace('card stat', 'card stat s3')}
      ${stat('Due in the next 7 days', live.filter(t => rvWeek(t) && !tOver(t)).length, '').replace('card stat', 'card stat s3')}
      ${tableCard('Every active project', 'Most overdue first. Click one to review it.', ['Project', 'Progress', '#Overdue', '#Due in 7 days', '#No owner', 'Next milestone', 'Team'], rows, '', 's12')}</div></section>`;
  }
  function rvProject(p, k, n) {
    const live = rvLive(p), over = live.filter(tOver), week = live.filter(t => rvWeek(t) && !tOver(t)), un = live.filter(t => !t.owners.length);
    const blocked = live.filter(t => (t.deps || []).some(d => { const x = D.ptasks.find(y => y.name === d); return x && x.status !== 'Completed'; }));
    const done = p.tasks.filter(t => t.status === 'Completed');
    const row = t => `<div class="todo-r rv-task" data-task="${esc(t.name)}" style="cursor:pointer"><span>${avs(t.owners)}</span><span>${esc(t.subject)}</span>${t.end ? (tOver(t) ? badge(fmtd(t.end), 'bad') : `<span class="small">${fmtd(t.end)}</span>`) : ''}</div>`;
    const lst = (title, sub, arr, empty) => card(title, sub, (arr.slice(0, 10).map(row).join('') || `<div class="empty" style="padding:8px">${empty}</div>`) + (arr.length > 10 ? `<div class="small" style="margin-top:6px">+ ${arr.length - 10} more · see the board</div>` : ''), 's6');
    const chg = (RV.feed || []).filter(r => (r.reference_doctype === 'Project' && r.reference_name === p.name) || (r.reference_doctype === 'Task' && p.tasks.some(t => t.name === r.reference_name))).slice(0, 8);
    const team = p.team.map(u => { const o = live.filter(t => t.owners.includes(u)), ov = o.filter(tOver);
      return `<div style="display:flex;align-items:center;gap:10px;padding:4px 0">${avatar(u)}<span style="flex:1">${esc(SHORT[u] || u)}</span><span class="small">${o.length} open${ov.length ? ` · <b style="color:var(--badt)">${ov.length} overdue</b>` : ''}</span></div>`; }).join('') || '<span class="calc">Nobody assigned yet</span>';
    return `<section class="rv-step">
      <div class="rv-head"><div><div class="eyebrow">Project ${k} of ${n} · ${esc(p.name)}${p.customer ? ' · ' + esc(p.customer) : ''}</div><h2 class="rv-title">${esc(p.project_name)}</h2>
        <div class="small">${p.start ? fmtd(p.start) : '—'} → ${p.end ? fmtd(p.end) : 'no end date'}${p.priority ? ' · ' + esc(p.priority) + ' priority' : ''}</div></div>${ringPct(p.pct, 84)}</div>
      <div class="toolbar no-print" style="margin:12px 0 16px">${pBtn('+ Add task', `data-newtask="${esc(p.name)}"`, true)}<a class="cc-btn soft" href="#p-${esc(p.name)}" style="text-decoration:none">Board &amp; timeline</a><a class="cc-btn soft" target="_blank" rel="noopener" href="/app/project/${encodeURIComponent(p.name)}" style="text-decoration:none">Open in ERPNext</a></div>
      <div class="grid" style="margin-bottom:20px">
        ${stat('Done', `${p.done}<span class="small"> / ${p.tasks.length}</span>`, 'tasks').replace('card stat', 'card stat s3')}
        ${stat('Overdue', over.length, 'Past their end date', over.length ? 'bad' : '').replace('card stat', 'card stat s3')}
        ${stat('Due in 7 days', week.length, '').replace('card stat', 'card stat s3')}
        ${stat('No owner', un.length, `${blocked.length} waiting on other tasks`, un.length ? 'bad' : '').replace('card stat', 'card stat s3')}
        ${lst('Overdue', 'Decide: re-date, reassign or drop', over, 'Nothing overdue')}
        ${lst('Due in the next 7 days', '', week, 'Nothing due this week')}
        ${lst('Needs an owner', 'Open tasks nobody is assigned to', un, 'Everything has an owner')}
        ${lst('Waiting on other tasks', 'Blocked until a dependency is completed', blocked, 'Nothing blocked')}
        ${card('Team load', 'Open tasks per person', team, 's6')}
        ${card('Recent changes', 'Made from the Command Center', RV.feed === null ? '<div class="empty">Loading…</div>' : feedList(chg, RV.feedErr ? 'Change log unavailable.' : 'No changes made from the Command Center yet.'), 's6')}
        ${p.notes ? card('About this project', '', `<div class="small" style="color:var(--ink2)">${p.notes}</div>`, 's12') : ''}
        ${done.length ? card('Completed', `${done.length} task${done.length > 1 ? 's' : ''}`, `<div class="small" style="color:var(--ink2);line-height:1.8">${done.slice(0, 12).map(t => '✓ ' + esc(t.subject)).join('<br>')}${done.length > 12 ? `<br>+ ${done.length - 12} more` : ''}</div>`, 's12') : ''}
      </div></section>`;
  }
  RV.html = () => {
    const ps = rvProjects(); if (RV.i > ps.length) RV.i = 0;
    const names = ['Overview'].concat(ps.map(p => p.project_name));
    const nav = `<div class="rv-nav no-print"><button class="cc-btn soft" data-rv="-1" ${RV.i === 0 || RV.all ? 'disabled' : ''}>◀ Previous</button>
      <select data-rvpick ${RV.all ? 'disabled' : ''}>${names.map((n, k) => `<option value="${k}" ${k === RV.i ? 'selected' : ''}>${k ? k + '. ' : ''}${esc(n)}</option>`).join('')}</select>
      <button class="cc-btn soft" data-rv="1" ${RV.i === ps.length || RV.all ? 'disabled' : ''}>Next ▶</button>
      <label class="cc-switch" style="color:var(--ink2)"><input type="checkbox" id="rvall" ${RV.all ? 'checked' : ''}><span style="background:${RV.all ? '#f39c12' : '#d0d5dd'}"></span>All projects on one page</label>
      <span class="small">Tip: use the ← → keys</span></div>`;
    const body = RV.all ? rvOverview(ps) + ps.map((p, k) => rvProject(p, k + 1, ps.length)).join('') : (RV.i === 0 ? rvOverview(ps) : rvProject(ps[RV.i - 1], RV.i, ps.length));
    return header('Project review', 'Walk through every active project for the Tuesday review: what is overdue, what is due, who has too much, who has nothing.',
      `<div class="toolbar no-print">${printBtn('rvprint')}</div>`) + nav + `<div id="rvroot">${body}</div>`;
  };
  function rvGo(i) { RV.i = Math.max(0, Math.min(rvProjects().length, i)); render(); window.scrollTo({ top: 0 }); }
  function rvPrint() { const was = RV.all; RV.all = true; render(); setTimeout(() => { window.print(); RV.all = was; render(); }, 60); }
  async function rvFeed() {
    RV.fbusy = true;
    try { RV.feed = (await gw('feed', { dts: ['Task', 'Project'], limit: 100 })).rows; RV.feedErr = null; } catch (e) { RV.feed = []; RV.feedErr = e.message; }
    RV.at = Date.now();
    RV.fbusy = false; if (S.view === 'review') render();
  }
  RV.mount = () => {
    root.querySelectorAll('[data-rv]').forEach(b => b.onclick = () => rvGo(RV.i + +b.dataset.rv));
    root.querySelectorAll('[data-rvgo]').forEach(el => el.onclick = () => rvGo(+el.dataset.rvgo));
    const sel = $('[data-rvpick]'); if (sel) sel.onchange = () => rvGo(+sel.value);
    const al = $('#rvall'); if (al) al.onchange = () => { RV.all = al.checked; render(); };
    const pr = $('#rvprint'); if (pr) pr.onclick = rvPrint;
    if (!RV.fbusy && (RV.feed === null || Date.now() - (RV.at || 0) > 120000)) rvFeed();
  };

