  /* ---------------- projects ---------------- */
  const TSTAT = { 'Open': '#98a2b3', 'Working': '#2a78d6', 'Pending Review': '#6250d6', 'Overdue': '#f04438', 'Completed': '#12b76a' };
  const COLS = ['Open', 'Working', 'Pending Review', 'Completed'];
  const tOver = t => t.status !== 'Completed' && t.end && t.end < TODAY;
  function prepProjects() {
    D.ptasks.forEach(t => { t.owners = JSON.parse(t._assign || '[]'); t.start = t.exp_start_date ? String(t.exp_start_date).slice(0, 10) : null; t.end = t.exp_end_date ? String(t.exp_end_date).slice(0, 10) : null; });
    D.projects.forEach(p => {
      p.tasks = D.ptasks.filter(t => t.project === p.name);
      p.done = p.tasks.filter(t => t.status === 'Completed').length;
      p.over = p.tasks.filter(tOver).length;
      p.team = [...new Set(p.tasks.flatMap(t => t.owners))];
      p.start = p.expected_start_date ? String(p.expected_start_date).slice(0, 10) : null; p.end = p.expected_end_date ? String(p.expected_end_date).slice(0, 10) : null;
      p.pct = p.tasks.length ? Math.round(p.done / p.tasks.length * 100) : Math.round(p.percent_complete || 0);
      p.next = p.tasks.filter(t => t.status !== 'Completed' && t.end).sort((a, b) => a.end.localeCompare(b.end))[0];
    });
  }
  const statusBar = tasks => { const n = tasks.length || 1, c = {}; tasks.forEach(t => { const k = tOver(t) ? 'Overdue' : t.status in TSTAT ? t.status : 'Open'; c[k] = (c[k] || 0) + 1; });
    return `<div class="stk" style="height:8px" title="${Object.entries(c).map(([k, v]) => v + ' ' + k).join(' · ')}">${['Completed', 'Working', 'Pending Review', 'Open', 'Overdue'].filter(k => c[k]).map(k => `<i style="flex:${c[k]};background:${TSTAT[k]}"></i>`).join('')}</div>`; };
  const statusLegend = () => `<div class="legend">${Object.entries(TSTAT).map(([k, v]) => `<span><i style="background:${v}"></i>${k}</span>`).join('')}</div>`;
  const pBtn = (label, attr, primary) => LOGGED ? `<button class="cc-btn ${primary ? 'primary' : 'soft'}" ${attr}>${label}</button>` : `<a class="cc-btn soft" href="/login?redirect-to=/command-center%23${S.view}" style="text-decoration:none">Log in to ${label.replace(/^\+ /, '').toLowerCase()}</a>`;

  V.projects = m => {
    const active = D.projects.filter(p => p.tasks.length && p.status === 'Open' && rowOK({ n: p.project_name, c: p.customer, t: p.tasks.map(t => t.subject) }));
    const empty = D.projects.filter(p => !p.tasks.length && p.status === 'Open' && rowOK({ n: p.project_name, c: p.customer }));
    const done = D.projects.filter(p => p.status === 'Completed');
    const open = D.ptasks.filter(t => t.status !== 'Completed'), over = open.filter(tOver), week = open.filter(t => t.end && t.end >= TODAY && t.end <= addDays(TODAY, 7));
    const ppl = TEAM.map(u => u.name), mat = active.map(p => ({ p, c: ppl.map(u => p.tasks.filter(t => t.status !== 'Completed' && t.owners.includes(u)).length) }));
    const mx = Math.max(1, ...mat.flatMap(r => r.c));
    return header('Projects & tasks', 'Every company project, its tasks and who owns them. Click a project for its board and timeline.', `<div class="toolbar">${pBtn('+ New task', 'data-newtask=""')}${pBtn('+ New project', 'data-newproj', true)}</div>`) + `
      <div class="grid" style="margin-bottom:20px">
        ${stat('Active projects', active.length, `${empty.length} more have no tasks yet`).replace('card stat', 'card stat s3')}
        ${stat('Open project tasks', open.length, `${D.ptasks.length - open.length} completed`).replace('card stat', 'card stat s3')}
        ${stat('Overdue', over.length, 'Past their end date', over.length ? 'bad' : '').replace('card stat', 'card stat s3')}
        ${stat('Due in the next 7 days', week.length, '').replace('card stat', 'card stat s3')}
      </div>
      <div class="pgrid">${active.map(p => `<a class="pcard" href="#p-${esc(p.name)}">
        <div class="r"><div style="min-width:0"><div class="eyebrow">${esc(p.name)}${p.customer ? ' · ' + esc(p.customer) : ''}</div><div class="pt">${esc(p.project_name)}</div></div>${ringPct(p.pct, 60)}</div>
        ${statusBar(p.tasks)}
        <div class="r" style="margin-top:12px"><span class="small">${p.done}/${p.tasks.length} tasks done${p.over ? ` · <b style="color:var(--badt)">${p.over} overdue</b>` : ''}</span>${avs(p.team)}</div>
        <div class="pn">${p.next ? `Next: <b>${esc(p.next.subject)}</b> · ${tOver(p.next) ? badge(fmtd(p.next.end), 'bad') : fmtd(p.next.end)}` : '<span class="calc">No open tasks with dates</span>'}</div>
        <div class="r small" style="margin-top:6px"><span>${p.start ? fmtd(p.start) : '—'} → ${p.end ? fmtd(p.end) : 'no end date'}</span>${p.priority ? `<span>${esc(p.priority)} priority</span>` : ''}</div></a>`).join('') || '<div class="card empty">No active projects with tasks yet. Create one with “New project”.</div>'}</div>
      ${active.length ? card('Who\'s on what', 'Open tasks per person per project. Darker = more tasks.', `<div class="tw"><table class="heat"><thead><tr><th>Project</th>${ppl.map(u => `<th class="num">${avatar(u)}</th>`).join('')}</tr></thead><tbody>
        ${mat.map(r => `<tr><td><a href="#p-${esc(r.p.name)}">${esc(r.p.project_name)}</a></td>${r.c.map(v => `<td class="num"><span class="hc" style="background:${v ? `rgba(42,120,214,${0.15 + 0.85 * v / mx})` : 'var(--line2)'};color:${v / mx > .5 ? '#fff' : 'var(--ink2)'}">${v || ''}</span></td>`).join('')}</tr>`).join('')}</tbody></table></div>`, 's12').replace('class="card s12"', 'class="card s12" style="margin-top:20px"') : ''}
      ${empty.length ? `<div class="card flush" style="margin-top:20px"><details class="more"><summary>Open projects with no tasks yet (${empty.length})</summary><div class="chipwrap">${empty.map(p => `<a class="pchip" href="#p-${esc(p.name)}">${esc(p.project_name)}</a>`).join('')}</div></details></div>` : ''}
      ${done.length ? `<div class="card flush" style="margin-top:20px"><details class="more"><summary>Recently completed (${done.length})</summary><div class="chipwrap">${done.map(p => `<a class="pchip" href="#p-${esc(p.name)}">✓ ${esc(p.project_name)}</a>`).join('')}</div></details></div>` : ''}`;
  };

  /* Task sort for a project's Board and List. Empty values always go last, whichever direction.
     Remembered per user in this browser. */
  const PSORT = [['', 'ERPNext order'], ['name', 'Name (A–Z)'], ['owner', 'Owner'], ['status', 'Status'], ['start', 'Start date'], ['due', 'Due date'], ['priority', 'Priority']];
  const P_STAT = ['Overdue', 'Open', 'Working', 'Pending Review', 'Completed', 'Cancelled'], P_PRI = ['Urgent', 'High', 'Medium', 'Low'];
  S.psort = { k: '', dir: 1 };
  try { const x = JSON.parse(localStorage.getItem('cc.proj.sort.' + USER) || 'null'); if (x && PSORT.some(o => o[0] === x.k)) S.psort = { k: x.k, dir: x.dir === -1 ? -1 : 1 }; } catch (e) { }
  const pSortKey = (t, k) => {
    if (k === 'name') return String(t.subject || '').toLowerCase();
    if (k === 'owner') return t.owners.length ? t.owners.map(u => String(SHORT[u] || u).toLowerCase()).sort()[0] : null;
    if (k === 'status') { const i = P_STAT.indexOf(tOver(t) ? 'Overdue' : t.status); return i < 0 ? P_STAT.length : i; }
    if (k === 'start') return t.start;
    if (k === 'due') return t.end;
    if (k === 'priority') { const i = P_PRI.indexOf(t.priority); return i < 0 ? null : i; }
    return null;
  };
  const pCmp = (a, b) => a == null ? (b == null ? 0 : 1) : b == null ? -1 : typeof a === 'number' ? a - b : String(a).localeCompare(String(b));
  function sortTasks(tasks) {
    const { k, dir } = S.psort; if (!k) return tasks;
    return tasks.map((t, i) => ({ t, i, v: pSortKey(t, k) })).sort((x, y) => {
      if (x.v == null || y.v == null) { const c = pCmp(x.v, y.v); if (c) return c; } else { const c = pCmp(x.v, y.v) * dir; if (c) return c; }
      return pCmp(x.t.end, y.t.end) || String(x.t.subject || '').localeCompare(String(y.t.subject || '')) || x.i - y.i;
    }).map(x => x.t);
  }
  function setPSort(k, toggle) {
    S.psort = toggle && S.psort.k === k ? { k, dir: -S.psort.dir } : { k, dir: S.psort.k === k ? S.psort.dir : 1 };
    try { localStorage.setItem('cc.proj.sort.' + USER, JSON.stringify(S.psort)); } catch (e) { }
    render();
  }
  const pSortCtl = () => `<div class="psort"><label class="small" for="psortk">Sort</label><select id="psortk" data-psortk>${PSORT.map(([k, n]) => `<option value="${k}" ${S.psort.k === k ? 'selected' : ''}>${n}</option>`).join('')}</select>${S.psort.k ? `<button class="cc-btn soft" data-psortdir title="Reverse the order" aria-label="${S.psort.dir === 1 ? 'Ascending, click for descending' : 'Descending, click for ascending'}">${S.psort.dir === 1 ? '↑' : '↓'}</button>` : ''}</div>`;
  const pSortTh = (k, label) => `<button class="psort-h ${S.psort.k === k ? 'on' : ''}" data-psorth="${k}" title="Sort by ${label.toLowerCase()}">${label}${S.psort.k === k ? (S.psort.dir === 1 ? ' ↑' : ' ↓') : ''}</button>`;

  V.project = (m, id) => {
    const p = D.projects.find(x => x.name === id);
    if (!p) return header('Project not found', `${esc(id)} isn't an open or recently completed project.`) + '<a href="#projects">← All projects</a>';
    const mode = S.pmode || 'board';
    let tasks = p.tasks.filter(t => (!S.pperson || t.owners.includes(S.pperson)) && rowOK(t));
    if (mode !== 'timeline') tasks = sortTasks(tasks);
    const tools = `<div class="toolbar"><div class="seg">${['board', 'timeline', 'list'].map(k => `<button data-pmode="${k}" class="${mode === k ? 'on' : ''}">${k[0].toUpperCase() + k.slice(1)}</button>`).join('')}</div>
      ${pBtn('+ Add task', `data-newtask="${esc(p.name)}"`, true)}<a class="cc-btn soft" target="_blank" rel="noopener" href="/app/project/${encodeURIComponent(p.name)}" style="text-decoration:none">Open in ERPNext</a></div>`;
    const people = `<div class="pfilter"><span class="small">Filter:</span><button data-pp="" class="${!S.pperson ? 'on' : ''}">Everyone</button>${p.team.map(u => `<button data-pp="${esc(u)}" class="${S.pperson === u ? 'on' : ''}">${avatar(u)}${esc(SHORT[u] || u)}</button>`).join('')}${mode !== 'timeline' ? pSortCtl() : ''}</div>`;
    let body = '';
    if (mode === 'board') {
      const cols = COLS.concat(tasks.some(t => t.status === 'Overdue') ? [] : []);
      body = `<div class="board">${cols.map(c => { const ts = tasks.filter(t => (t.status === c) || (c === 'Open' && t.status === 'Overdue'));
        return `<div class="bcol" data-col="${c}"><div class="lane-h"><span><span class="dot" style="background:${TSTAT[c]}"></span> ${c}</span><span class="ct">${ts.length}</span></div>
          ${ts.map(t => `<div class="tcard" draggable="${LOGGED}" data-task="${esc(t.name)}"><div class="tt">${esc(t.subject)}</div>
            <div class="r" style="margin-top:10px">${avs(t.owners)}<span>${t.end ? (tOver(t) ? badge(fmtd(t.end), 'bad') : `<span class="small">${fmtd(t.end)}</span>`) : ''}</span></div>
            ${t.priority === 'High' || t.deps.length ? `<div class="m" style="margin-top:6px">${t.priority === 'High' ? '<span style="color:var(--badt)">High</span>' : ''}${t.priority === 'High' && t.deps.length ? ' · ' : ''}${t.deps.length ? `Waits on ${t.deps.length} task${t.deps.length > 1 ? 's' : ''}` : ''}</div>` : ''}</div>`).join('') || '<div class="drop-hint">Nothing here</div>'}</div>`; }).join('')}</div>
        ${LOGGED ? '<p class="calc" style="margin-top:10px">Drag a card to another column to change its status. Click a card to edit it.</p>' : ''}`;
    } else if (mode === 'timeline') {
      const dated = tasks.filter(t => t.start || t.end).sort((a, b) => (a.start || a.end).localeCompare(b.start || b.end));
      const lo = Math.min(...dated.map(t => ts(t.start || t.end)), ts(TODAY)), hi = Math.max(...dated.map(t => ts(t.end || t.start)), ts(TODAY)) + 864e5;
      const X = d => (ts(d) - lo) / (hi - lo) * 100;
      const months = []; for (let d = new Date(lo); d <= hi; d.setDate(d.getDate() + 7)) months.push(new Date(d));
      body = `<div class="card">${statusLegend()}<div class="gantt">
        <div class="gscale">${months.map(d => `<span style="left:${X(d.toISOString().slice(0, 10))}%">${d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' })}</span>`).join('')}</div>
        <div class="gtoday" style="left:calc(260px + (100% - 260px) * ${X(TODAY) / 100})"><span>Today</span></div>
        ${dated.map(t => { const s = t.start || t.end, e = t.end || t.start, col = tOver(t) ? TSTAT.Overdue : TSTAT[t.status] || TSTAT.Open;
          return `<div class="grow" data-task="${esc(t.name)}"><div class="gl">${avs(t.owners)}<span title="${esc(t.subject)}">${esc(t.subject)}</span></div>
          <div class="gt"><i style="left:${X(s)}%;width:max(10px, ${X(addDays(e, 1)) - X(s)}%);background:${col}" title="${esc(t.subject)} · ${fmtd(s)} → ${fmtd(e)} · ${esc(t.status)}"></i></div></div>`; }).join('') || '<div class="empty">No tasks with dates</div>'}</div>
        ${tasks.length > dated.length ? `<p class="calc">${tasks.length - dated.length} task(s) without dates aren't shown.</p>` : ''}</div>`;
    } else {
      body = tableCard('Tasks', '', [pSortTh('name', 'Task'), pSortTh('owner', 'Owners'), pSortTh('status', 'Status'), pSortTh('start', 'Start'), pSortTh('due', 'Due'), pSortTh('priority', 'Priority')], tasks.map(t => `<tr data-task="${esc(t.name)}" style="cursor:pointer"><td><b style="font-weight:500">${esc(t.subject)}</b>${t.deps.length ? `<div class="m">Waits on ${t.deps.join(', ')}</div>` : ''}</td><td>${avs(t.owners)}</td>
        <td>${sdot(tOver(t) ? 'Overdue' : t.status, tOver(t) ? 'bad' : t.status === 'Completed' ? 'good' : t.status === 'Working' ? 'info' : 'mute')}</td><td>${fmtd(t.start)}</td><td>${tOver(t) ? badge(fmtd(t.end), 'bad') : fmtd(t.end)}</td><td>${esc(t.priority || '')}</td></tr>`), '', 's12');
    }
    return `<a href="#work" class="small" style="display:inline-block;margin-bottom:10px">← All projects</a>` + header(esc(p.project_name), `${esc(p.name)}${p.customer ? ' · ' + cust(p.customer) : ''} · ${p.start ? fmtd(p.start) : '—'} → ${p.end ? fmtd(p.end) : 'no end date'} · ${badge(p.status, p.status === 'Completed' ? 'good' : 'info')}`, tools) + `
      <div class="grid" style="margin-bottom:20px">
        <div class="card s3"><div class="eyebrow">Progress</div><div class="ring-wrap" style="margin-top:10px">${ringPct(p.pct, 92)}<div><div style="font-size:22px;font-weight:700">${p.done}<span class="small"> / ${p.tasks.length}</span></div><div class="small">tasks done</div>${p.over ? `<div class="small" style="color:var(--badt);margin-top:4px">${p.over} overdue</div>` : ''}</div></div></div>
        <div class="card s5"><div class="eyebrow">Task status</div><div style="margin:14px 0 10px">${statusBar(p.tasks)}</div>${statusLegend()}</div>
        <div class="card s4"><div class="eyebrow">Team</div><div style="margin-top:12px;display:flex;flex-direction:column;gap:8px">${p.team.map(u => { const n = p.tasks.filter(t => t.owners.includes(u) && t.status !== 'Completed').length, o = p.tasks.filter(t => t.owners.includes(u) && tOver(t)).length;
          return `<div style="display:flex;align-items:center;gap:10px">${avatar(u)}<span style="flex:1">${esc(SHORT[u] || u)}</span><span class="small">${n} open${o ? ` · <b style="color:var(--badt)">${o} overdue</b>` : ''}</span></div>`; }).join('') || '<span class="calc">Nobody assigned yet</span>'}</div></div>
      </div>${p.notes ? `<div class="card" style="margin-bottom:20px"><div class="eyebrow" style="margin-bottom:8px">About this project</div><div class="small" style="color:var(--ink2)">${p.notes}</div></div>` : ''}
      ${people}${body}`;
  };
  function ringPct(pct, size) { const R = size / 2 - 6, C = 2 * Math.PI * R, c = size / 2;
    return `<svg width="${size}" height="${size}" style="flex:none"><circle cx="${c}" cy="${c}" r="${R}" fill="none" stroke="#f2f4f7" stroke-width="7"/>${pct ? `<circle cx="${c}" cy="${c}" r="${R}" fill="none" stroke="#12b76a" stroke-width="7" stroke-linecap="round" stroke-dasharray="${C * pct / 100} ${C}" transform="rotate(-90 ${c} ${c})"/>` : ''}<text x="${c}" y="${c + size / 14}" text-anchor="middle" font-size="${size / 4.4}" font-weight="700" fill="#101828">${pct}%</text></svg>`; }
  const ts = d => +new Date(String(d).slice(0, 10) + 'T12:00');

  /* ---- forms ---- */
  function sheet(title, sub, inner, onSave, saveLabel = 'Save') {
    const el = $('#ccsheet2');
    el.innerHTML = `<div class="cc-sheet"><div class="cc-sheet-h"><div><h2>${title}</h2>${sub ? `<p>${sub}</p>` : ''}</div><button class="cc-x" data-close aria-label="Close">×</button></div>
      <form id="sform">${inner}<p class="cc-msg" id="sMsg"></p><div class="cc-sheet-f">${onSave ? `<button class="cc-btn primary" type="submit" id="sSave">${saveLabel}</button>` : ''}</div></form></div>`;
    el.classList.add('on');
    el.querySelector('[data-close]').onclick = closeSheet; el.onclick = e => { if (e.target === el) closeSheet(); };
    el.querySelector('#sform').onsubmit = async e => { e.preventDefault(); if (!onSave) return; const b = el.querySelector('#sSave'), msg = el.querySelector('#sMsg');
      b.disabled = true; const t = b.textContent; b.textContent = 'Saving…';
      try { await onSave(el); closeSheet(); await load(); } catch (err) { msg.textContent = 'Not saved: ' + err.message; } finally { b.disabled = false; b.textContent = t; } };
    setTimeout(() => { const f = el.querySelector('input[type=text]'); if (f) f.focus(); }, 50);
    return el;
  }
  function closeSheet() { $('#ccsheet2').classList.remove('on'); }
  const ownerChips = (sel = []) => `<div class="cc-owners">${TEAM.map(u => `<label><input type="checkbox" name="own" value="${esc(u.name)}" ${sel.includes(u.name) ? 'checked' : ''}>${avatar(u.name)}${esc(u.full_name || u.name)}</label>`).join('')}</div>`;
  const fld = (label, html) => `<label class="cc-field"><span>${label}</span>${html}</label>`;
  const sel = (name, opts, cur) => `<select name="${name}">${opts.map(o => { const [v, l] = Array.isArray(o) ? o : [o, o]; return `<option value="${esc(v)}" ${v === cur ? 'selected' : ''}>${esc(l)}</option>`; }).join('')}</select>`;
  const val = (el, n) => (el.querySelector(`[name="${n}"]`) || {}).value || '';
  const checked = el => [...el.querySelectorAll('input[name=own]:checked')].map(i => i.value);
  // A ToDo has a single allocated_to, so a to-do for several owners is one ToDo per owner (as the desk's
  // assign_to does). They share the "[ad-hoc] Owners:" line, so prep() folds them back into one task row.
  // Throws only if none was saved (the form stays open and a retry makes no duplicates); a partial save
  // is reported by todoToast instead.
  async function addTodos(base, owners) {
    const made = [], failed = []; let err = null;
    for (const o of owners) {
      try { await call('frappe.client.insert', { doc: Object.assign({}, base, { allocated_to: o }) }); made.push(o); }
      catch (e) { failed.push(o); err = err || e; }
    }
    if (!made.length) throw err;
    return { made, failed, err };
  }
  const ownerNames = list => list.map(o => esc(SHORT[o] || o)).join(', ');
  const todoToast = (lead, r) => `${lead} · ${r.made.length} to-do${r.made.length === 1 ? '' : 's'} for ${ownerNames(r.made)}` +
    (r.failed.length ? ` · <b>not saved for ${ownerNames(r.failed)}</b>: ${esc(r.err.message)}` : '');

  function newProject() {
    sheet('New project', 'Creates an ERPNext Project. Add tasks to it right after.', `
      ${fld('Project name', '<input type="text" name="pname" placeholder="e.g. Lutron 206 extrusion launch">')}
      <div class="cc-row2">${fld('Start', `<input type="date" name="pstart" value="${TODAY}">`)}${fld('Target end', '<input type="date" name="pend">')}</div>
      <div class="cc-row2">${fld('Priority', sel('ppri', ['Medium', 'High', 'Low'], 'Medium'))}${fld('Customer (optional)', `<input type="text" name="pcust" list="cccusts" placeholder="Start typing…"><datalist id="cccusts">${D.customers.map(c => `<option value="${esc(c)}">`).join('')}</datalist>`)}</div>
      ${fld('What is this project about?', '<textarea name="pnotes" rows="3"></textarea>')}`, async el => {
      const name = val(el, 'pname').trim(); if (!name) throw new Error('add a project name');
      const c = val(el, 'pcust').trim(); if (c && !D.customers.includes(c)) throw new Error('pick a customer from the list, or leave it blank');
      const doc = { doctype: 'Project', project_name: name, status: 'Open', priority: val(el, 'ppri'), expected_start_date: val(el, 'pstart') || null, expected_end_date: val(el, 'pend') || null, percent_complete_method: 'Task Completion' };
      if (c) doc.customer = c; if (val(el, 'pnotes').trim()) doc.notes = '<p>' + esc(val(el, 'pnotes').trim()) + '</p>';
      const r = await call('frappe.client.insert', { doc }); toast(`Project ${esc(r.name)} created`); location.hash = 'p-' + r.name;
    }, 'Create project');
  }
  function newTask(pid) {
    const projs = D.projects.filter(p => p.status === 'Open');
    sheet('New task', 'Creates an ERPNext Task. Each owner is assigned and notified.', `
      ${fld('Task', '<input type="text" name="tsub" placeholder="What needs to happen?">')}
      ${fld('Project', sel('tproj', projs.map(p => [p.name, p.project_name]), pid || (projs[0] || {}).name))}
      <div class="cc-field"><span>Owners</span>${ownerChips()}</div>
      <div class="cc-row2">${fld('Start', `<input type="date" name="tstart" value="${TODAY}">`)}${fld('Due', '<input type="date" name="tend">')}</div>
      <div class="cc-row2">${fld('Priority', sel('tpri', ['Medium', 'High', 'Low', 'Urgent'], 'Medium'))}${fld('Status', sel('tstat', ['Open', 'Working', 'Pending Review'], 'Open'))}</div>
      ${fld('Details', '<textarea name="tdesc" rows="3"></textarea>')}`, async el => {
      const sub = val(el, 'tsub').trim(), own = checked(el); if (!sub) throw new Error('add a task title');
      const start = val(el, 'tstart') || null, end = val(el, 'tend') || null; if (start && end && end < start) throw new Error('due date is before the start date');
      const doc = { doctype: 'Task', subject: sub, project: val(el, 'tproj'), status: val(el, 'tstat'), priority: val(el, 'tpri'), exp_start_date: start, exp_end_date: end };
      if (val(el, 'tdesc').trim()) doc.description = '<p>' + esc(val(el, 'tdesc').trim()) + '</p>';
      const r = await call('frappe.client.insert', { doc });
      if (own.length) await call('frappe.desk.form.assign_to.add', { doctype: 'Task', name: r.name, assign_to: own, date: end, priority: doc.priority === 'Urgent' ? 'High' : doc.priority, description: sub });
      toast(`Task ${esc(r.name)} created${own.length ? ' · ' + own.length + ' notified' : ''}`); if (!S.view.startsWith('p-')) location.hash = 'p-' + doc.project;
    }, 'Create task');
  }
  function editTask(id) {
    const t = D.ptasks.find(x => x.name === id); if (!t) return;
    const ro = !LOGGED;
    const el = sheet(esc(t.subject), `${esc(t.name)} · ${link('project', t.project, (D.projects.find(p => p.name === t.project) || {}).project_name || t.project)} · ${link('task', t.name, 'Open in ERPNext')}`, `
      ${ro ? `<p class="callout" style="margin:0 0 14px">You're viewing as a guest. <a href="/login?redirect-to=/command-center%23${S.view}">Log in</a> to edit.</p>` : ''}
      ${fld('Task', `<input type="text" name="tsub" value="${esc(t.subject)}" ${ro ? 'disabled' : ''}>`)}
      <div class="cc-row2">${fld('Status', sel('tstat', ['Open', 'Working', 'Pending Review', 'Completed', 'Cancelled'], t.status === 'Overdue' ? 'Open' : t.status))}${fld('Priority', sel('tpri', ['Low', 'Medium', 'High', 'Urgent'], t.priority))}</div>
      <div class="cc-row2">${fld('Start', `<input type="date" name="tstart" value="${t.start || ''}">`)}${fld('Due', `<input type="date" name="tend" value="${t.end || ''}">`)}</div>
      <div class="cc-field"><span>Owners</span>${ownerChips(t.owners)}</div>
      ${t.deps.length ? `<div class="cc-field"><span>Waits on</span><div class="small">${t.deps.map(d => { const x = D.ptasks.find(y => y.name === d); return `${x ? sdot(x.status, x.status === 'Completed' ? 'good' : 'mute') : ''} ${esc(x ? x.subject : d)}`; }).join('<br>')}</div></div>` : ''}
      ${t.description ? `<div class="cc-field"><span>Details</span><div class="small" style="color:var(--ink2);white-space:pre-wrap">${esc(t.description)}</div></div>` : ''}`, ro ? null : async el => {
      const f = { subject: val(el, 'tsub').trim(), status: val(el, 'tstat'), priority: val(el, 'tpri'), exp_start_date: val(el, 'tstart') || null, exp_end_date: val(el, 'tend') || null };
      if (f.exp_start_date && f.exp_end_date && f.exp_end_date < f.exp_start_date) throw new Error('due date is before the start date');
      if (f.status === 'Completed' && t.status !== 'Completed') f.completed_on = TODAY;
      const ch = {}; Object.entries(f).forEach(([k, v]) => { const old = k === 'exp_start_date' ? t.start : k === 'exp_end_date' ? t.end : t[k]; if ((v || null) !== (old || null)) ch[k] = v; });
      if (Object.keys(ch).length) await call('frappe.client.set_value', { doctype: 'Task', name: t.name, fieldname: ch });
      const own = checked(el), add = own.filter(u => !t.owners.includes(u)), rem = t.owners.filter(u => !own.includes(u));
      if (add.length) await call('frappe.desk.form.assign_to.add', { doctype: 'Task', name: t.name, assign_to: add, date: f.exp_end_date, priority: f.priority === 'Urgent' ? 'High' : f.priority, description: f.subject });
      for (const u of rem) await call('frappe.desk.form.assign_to.remove', { doctype: 'Task', name: t.name, assign_to: u });
      toast('Task updated in ERPNext');
    }, 'Save changes');
    if (ro) el.querySelectorAll('input,select,textarea').forEach(i => i.disabled = true);
  }
  async function moveTask(id, status) {
    const t = D.ptasks.find(x => x.name === id); if (!t || t.status === status) return;
    const f = { status }; if (status === 'Completed') f.completed_on = TODAY;
    t.status = status; render();
    try { await call('frappe.client.set_value', { doctype: 'Task', name: id, fieldname: f }); toast(`Moved to ${esc(status)}`); }
    catch (e) { toast('Could not move: ' + esc(e.message)); }
    await load();
  }
  function bindProjects() {
    root.querySelectorAll('[data-newproj]').forEach(b => b.onclick = newProject);
    root.querySelectorAll('[data-newtask]').forEach(b => b.onclick = () => newTask(b.dataset.newtask));
    root.querySelectorAll('[data-pmode]').forEach(b => b.onclick = () => { S.pmode = b.dataset.pmode; render(); });
    root.querySelectorAll('[data-pp]').forEach(b => b.onclick = () => { S.pperson = b.dataset.pp; render(); });
    root.querySelectorAll('[data-psortk]').forEach(x => x.onchange = () => setPSort(x.value));
    root.querySelectorAll('[data-psortdir]').forEach(b => b.onclick = () => setPSort(S.psort.k, true));
    root.querySelectorAll('[data-psorth]').forEach(b => b.onclick = () => setPSort(b.dataset.psorth, true));
    root.querySelectorAll('[data-task]').forEach(c => { c.onclick = () => editTask(c.dataset.task); c.ondragstart = e => { e.dataTransfer.setData('text/plain', c.dataset.task); c.classList.add('drag'); }; c.ondragend = () => c.classList.remove('drag'); });
    root.querySelectorAll('.bcol').forEach(col => { col.ondragover = e => { if (LOGGED) { e.preventDefault(); col.classList.add('over'); } }; col.ondragleave = () => col.classList.remove('over');
      col.ondrop = e => { e.preventDefault(); col.classList.remove('over'); moveTask(e.dataTransfer.getData('text/plain'), col.dataset.col); }; });
  }

