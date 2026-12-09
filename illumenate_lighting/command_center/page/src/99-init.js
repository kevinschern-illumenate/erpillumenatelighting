  /* ---------------- init ---------------- */
  shellInit(); applyPrefs(); viewMenu(); cmdInit(); S.view = routeFromHash();
  $('#ccwho').innerHTML = LOGGED ? `Signed in as ${esc(USER)}` : `Viewing as guest · <a href="/login?redirect-to=/command-center">Log in</a> to add tasks, close ToDos and draft orders`;
  $('#ccrefresh').onclick = () => { AG.at = 0; load(true); };   // AG.at = 0: the agenda re-reads too
  $('#ccadd').onclick = openModal; $('#tCancel').onclick = closeModal; $('#tform').onsubmit = addTask;
  $('#ccmodal').onclick = e => { if (e.target.id === 'ccmodal') closeModal(); };
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') { closeModal(); closeSheet(); }
    if (S.view === 'review' && D && !$('#ccsheet2').classList.contains('on') && !$('#ccmodal').classList.contains('on') && !/INPUT|TEXTAREA|SELECT/.test((document.activeElement || {}).tagName || '')) {
      if (e.key === 'ArrowRight') rvGo(RV.i + 1); else if (e.key === 'ArrowLeft') rvGo(RV.i - 1);
    }
  });
  $('#ccmeeting').onchange = e => { S.meeting = e.target.checked; root.classList.toggle('meeting', S.meeting); if (S.meeting && S.source === 'kevins@') S.source = ''; if (D) render(); };
  let qt; $('#ccq').oninput = e => { clearTimeout(qt); qt = setTimeout(() => { S.q = e.target.value.toLowerCase(); if (D) render(); }, 150); };
  window.addEventListener('hashchange', () => { WB.preApplied = null; S.view = routeFromHash(); if (D) { render(); window.scrollTo({ top: 0, behavior: 'smooth' }); } });
  let rt; window.addEventListener('resize', () => { clearTimeout(rt); rt = setTimeout(() => { if (D && ['pipeline', 'finance', 'inbox'].includes(S.view)) render(); }, 200); });
  load();
  // the agenda is shared during the meeting: pick up others' changes every 30 s (not while typing)
  setInterval(() => {
    const a = document.activeElement, typing = a && $('#agroot') && $('#agroot').contains(a) && /INPUT|TEXTAREA|SELECT/.test(a.tagName);
    if (D && agIsView() && AG.cur && !AG.dbusy && !document.hidden && !typing && !$('#ccsheet2').classList.contains('on') && !$('#ccmodal').classList.contains('on')) agLoad(AG.cur);
  }, 30000);
  setInterval(() => { if (!document.hidden && !$('#ccmodal').classList.contains('on') && !$('#ccsheet2').classList.contains('on')) load(); }, 5 * 60 * 1000);
})();
