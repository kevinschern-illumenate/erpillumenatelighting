  /* ---------------- Catalog tab (v8) ----------------
     The ERPNext Catalog Builder (/catalog-builder?embed=1) in a same-origin iframe, so the session, CSRF
     token, permission gate and localStorage drafts are the builder's own. The iframe lives OUTSIDE #ccmain
     (which render() replaces) and is only hidden on other tabs, so the grid, undo stack and a passing Check
     survive switching to Inbox and back. Tab shown to ilL Catalog Publisher / System Manager (gateway
     config.catalog.allowed); the builder page re-checks server-side. No new sync path: Check → Import. */
  let WHO = null, WHO_BUSY = false;
  async function whoami() {
    if (WHO || WHO_BUSY) return; WHO_BUSY = true;
    try { WHO = await gw('config', { lite: 1 }); } catch (e) { WHO = { catalog: { allowed: false }, err: e.message }; }
    WHO_BUSY = false; if (D) render();
  }
  const catOK = () => !!(WHO && WHO.catalog && WHO.catalog.allowed);
  const CAT = { host: null, frame: null, ready: false, dirty: false, queue: [] };
  const CAT_SRC = '/catalog-builder?embed=1';
  function catHost() {
    if (CAT.host) return CAT.host;
    const h = document.createElement('div'); h.id = 'cccatalog'; h.className = 'cc-catalog no-print';
    const f = document.createElement('iframe'); f.src = CAT_SRC; f.title = 'Catalog Builder'; f.setAttribute('loading', 'eager');
    h.appendChild(f); $('#ccmain').insertAdjacentElement('afterend', h);
    CAT.host = h; CAT.frame = f; return h;
  }
  function catShow(on) {
    if (!on) { if (CAT.host) CAT.host.style.display = 'none'; return; }
    const h = catHost(); h.style.display = '';
    try { const top = h.getBoundingClientRect().top + (window.scrollY || 0); if (top > 0) h.style.setProperty('--cat-top', Math.round(top) + 'px'); } catch (e) { }
  }
  function catPost(m) { try { CAT.frame.contentWindow.postMessage(m, location.origin); } catch (e) { } }
  // messages to the builder wait until it has said "ready"
  function catSend(msg) { const m = Object.assign({ source: 'ill-command-center' }, msg); if (CAT.ready && CAT.frame) catPost(m); else CAT.queue.push(m); }
  function catOpen(msg) {
    closeSheet();
    if (!catOK()) { window.open('/catalog-builder', '_blank', 'noopener'); return; }
    catSend(msg); location.hash = 'catalog';
  }
  function catNav() {
    const a = $('#ccnav a[href="#catalog"]'); if (!a) return; const d = a.querySelector('.dot');
    if (CAT.dirty && !d) a.insertAdjacentHTML('afterbegin', '<span class="dot warn" title="Catalog draft not imported yet"></span>');
    if (!CAT.dirty && d) d.remove();
  }
  window.addEventListener('message', e => {
    const m = e.data;
    if (e.origin !== location.origin || !m || typeof m !== 'object' || m.source !== 'ill-catalog-builder') return;
    if (!CAT.frame || (e.source && e.source !== CAT.frame.contentWindow)) return;
    if (m.type === 'ready') { CAT.ready = true; CAT.queue.splice(0).forEach(catPost); }
    else if (m.type === 'dirty') { CAT.dirty = !!m.dirty; catNav(); }
    else if (m.type === 'imported') {
      CAT.dirty = false; catNav();
      toast(`Imported ${+m.created || 0} record${+m.created === 1 ? '' : 's'} to ERPNext${m.name ? ` (receipt <a target="_blank" rel="noopener" href="/app/ill-catalog-import/${encodeURIComponent(m.name)}">${esc(m.name)}</a>)` : ''}`);
      // Workbench counts and catalog lists are stale now; the open sheet (if a catalog record) is re-read
      WB.counts = null; WB.icounts = {}; WB.igot = {};
      Object.keys(WB.lists).forEach(d => { const c = WB.cfg && WB.cfg.doctypes[d]; if (c && (c.builder || (c.sections || []).some(k => /^ill_/.test(k)))) WB.lists[d].loaded = false; });
      if (WB.sheet && $('#ccsheet2').classList.contains('on')) wbOpen(WB.sheet.dt, WB.sheet.name);
    }
  });
  window.addEventListener('beforeunload', e => { if (CAT.dirty) { e.preventDefault(); e.returnValue = ''; } });
  V.catalog = () => WHO ? `<div class="ph-h cat-h"><div><h1>Catalog Builder</h1><p>Builds sync to ERPNext through Check → Import, with the same permissions and audit receipts as the standalone builder. Drafts are kept in this browser and carry over to full screen.</p></div>
      <div class="toolbar no-print"><a class="cc-btn soft" style="text-decoration:none" href="/catalog-builder" target="_blank" rel="noopener">Open full screen ↗</a><a class="cc-btn soft" style="text-decoration:none" href="/app/ill-catalog-import" target="_blank" rel="noopener">Import history</a><button class="cc-btn soft" id="catreload">Reload builder</button></div></div>`
    : '<div class="cc-loading"><span class="cc-spin"></span>Checking catalog access…</div>';
  function catBind() {
    const b = $('#catreload'); if (!b) return;
    b.onclick = () => { if (CAT.dirty && !confirm('Reload the builder? Your draft is kept in this browser, but undo history and the last Check are lost.')) return;
      CAT.ready = false; CAT.dirty = false; catNav(); try { CAT.frame.contentWindow.location.reload(); } catch (e) { CAT.frame.src = CAT_SRC; } };
  }

