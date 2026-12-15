  /* ---------------- Catalog tab (v9) ----------------
     Catalog Studio (/catalog-studio?embed=1) in a same-origin iframe, so the session, CSRF token and
     permission gate are the Studio's own; its work autosaves as a changeset on the server. The iframe lives
     OUTSIDE #ccmain (which render() replaces) and is only hidden on other tabs, so the grid, undo stack and
     the open changeset survive switching to Inbox and back. Tab shown to ilL Catalog Publisher / System
     Manager (gateway config.catalog.allowed); the Studio re-checks server-side. Changes reach ERPNext only
     through the Studio's Review & apply, with an ilL-Catalog-Import receipt. */
  let WHO = null, WHO_BUSY = false;
  async function whoami() {
    if (WHO || WHO_BUSY) return; WHO_BUSY = true;
    try { WHO = await gw('config', { lite: 1 }); } catch (e) { WHO = { catalog: { allowed: false }, err: e.message }; }
    WHO_BUSY = false; if (D) render();
  }
  const catOK = () => !!(WHO && WHO.catalog && WHO.catalog.allowed);
  const CAT = { host: null, frame: null, ready: false, dirty: false, queue: [] };
  const CAT_SRC = '/catalog-studio?embed=1', CAT_FULL = '/catalog-studio';
  function catHost() {
    if (CAT.host) return CAT.host;
    const h = document.createElement('div'); h.id = 'cccatalog'; h.className = 'cc-catalog no-print';
    const f = document.createElement('iframe'); f.src = CAT_SRC; f.title = 'Catalog Studio'; f.setAttribute('loading', 'eager');
    h.appendChild(f); $('#ccmain').insertAdjacentElement('afterend', h);
    CAT.host = h; CAT.frame = f; return h;
  }
  function catShow(on) {
    if (!on) { if (CAT.host) CAT.host.style.display = 'none'; return; }
    const h = catHost(); h.style.display = '';
    try { const top = h.getBoundingClientRect().top + (window.scrollY || 0); if (top > 0) h.style.setProperty('--cat-top', Math.round(top) + 'px'); } catch (e) { }
  }
  function catPost(m) { try { CAT.frame.contentWindow.postMessage(m, location.origin); } catch (e) { } }
  // messages to the Studio wait until it has said "ready"
  function catSend(msg) { const m = Object.assign({ source: 'ill-command-center' }, msg); if (CAT.ready && CAT.frame) catPost(m); else CAT.queue.push(m); }
  function catOpen(msg) {
    closeSheet();
    if (!catOK()) { window.open(CAT_FULL, '_blank', 'noopener'); return; }
    catSend(msg); location.hash = 'catalog';
  }
  function catNav() {
    const a = $('#ccnav a[href="#catalog"]'); if (!a) return; const d = a.querySelector('.dot');
    if (CAT.dirty && !d) a.insertAdjacentHTML('afterbegin', '<span class="dot warn" title="Catalog changes not saved yet"></span>');
    if (!CAT.dirty && d) d.remove();
  }
  window.addEventListener('message', e => {
    const m = e.data;
    if (e.origin !== location.origin || !m || typeof m !== 'object' || m.source !== 'ill-catalog-studio') return;
    if (!CAT.frame || (e.source && e.source !== CAT.frame.contentWindow)) return;
    if (m.type === 'ready') { CAT.ready = true; CAT.queue.splice(0).forEach(catPost); }
    else if (m.type === 'dirty') { CAT.dirty = !!m.dirty; catNav(); }
    else if (m.type === 'applied') {
      CAT.dirty = false; catNav();
      const r = typeof m.receipt === 'string' ? m.receipt : '';
      toast(`Applied ${esc(String(m.changeset || 'the changeset'))} to ERPNext${r ? ` (receipt <a target="_blank" rel="noopener" href="/app/ill-catalog-import/${encodeURIComponent(r)}">${esc(r)}</a>)` : ''}`);
      // Workbench counts and catalog lists are stale now; the open sheet (if a catalog record) is re-read
      WB.counts = null; WB.icounts = {}; WB.igot = {};
      Object.keys(WB.lists).forEach(d => { const c = WB.cfg && WB.cfg.doctypes[d]; if (c && (c.builder || (c.sections || []).some(k => /^ill_/.test(k)))) WB.lists[d].loaded = false; });
      if (WB.sheet && $('#ccsheet2').classList.contains('on')) wbOpen(WB.sheet.dt, WB.sheet.name);
    }
  });
  window.addEventListener('beforeunload', e => { if (CAT.dirty) { e.preventDefault(); e.returnValue = ''; } });
  V.catalog = () => WHO ? `<div class="ph-h cat-h"><div><h1>Catalog Studio</h1><p>Open, edit and create any catalog record. Work saves itself as a changeset on the server (also in full screen and on other computers); Review &amp; apply checks everything and saves it to ERPNext in one step, with an audit receipt.</p><p class="cat-touch">On a tablet, <a href="${CAT_FULL}" target="_blank" rel="noopener">open it full screen ↗</a> for the most room.</p></div>
      <div class="toolbar no-print"><a class="cc-btn soft" style="text-decoration:none" href="${CAT_FULL}" target="_blank" rel="noopener">Open full screen ↗</a><a class="cc-btn soft" style="text-decoration:none" href="/app/ill-catalog-import" target="_blank" rel="noopener">Import history</a><button class="cc-btn soft" id="catreload">Reload studio</button></div></div>`
    : '<div class="cc-loading"><span class="cc-spin"></span>Checking catalog access…</div>';
  function catBind() {
    const b = $('#catreload'); if (!b) return;
    b.onclick = () => { if (CAT.dirty && !confirm('Reload the Studio? Changes from the last second may not be saved yet, and undo history is lost.')) return;
      CAT.ready = false; CAT.dirty = false; catNav(); try { CAT.frame.contentWindow.location.reload(); } catch (e) { CAT.frame.src = CAT_SRC; } };
  }

