  /* ---------------- saved views (per person, per browser) ----------------
     Filters/search/sort can be named and re-applied. Stored in this browser's localStorage under the
     signed-in user's name, so they don't follow someone to another computer. */
  const SV = {
    key: s => 'cc.views.' + USER + '.' + s,
    list(scope) { try { return JSON.parse(localStorage.getItem(SV.key(scope)) || '[]'); } catch (e) { return []; } },
    put(scope, arr) { try { localStorage.setItem(SV.key(scope), JSON.stringify(arr)); return true; } catch (e) { return false; } }
  };
  const svOpts = scope => '<option value="">Saved views…</option>' + SV.list(scope).map((v, i) => `<option value="${i}">${esc(v.name)}</option>`).join('');
  const viewsBar = scope => `<span class="sv no-print" data-sv="${esc(scope)}"><select data-svpick>${svOpts(scope)}</select><button type="button" class="cc-btn soft" data-svsave>Save view</button><button type="button" class="cc-btn soft" data-svdel title="Delete the selected view">✕</button></span>`;
  function svHandlers(scope) {
    if (scope === 'tasks') return {
      get: () => ({ person: S.person, source: S.source, status: S.status, mine: S.mine }),
      apply: s => { Object.assign(S, { person: '', source: '', status: '', mine: false }, s); S.limit = 30; render(); }
    };
    if (scope.startsWith('wb:')) { const dt = scope.slice(3); return {
      get: () => { const L = wbL(dt); return { status: L.status, search: L.search, order: L.order }; },
      apply: s => { const L = wbL(dt); L.status = s.status || ''; L.search = s.search || ''; L.order = s.order || 'modified desc'; const q = $('#wbq'); if (q) q.value = L.search; wbFetch(dt, false); }
    }; }
    return null;
  }
  function bindSV() {
    root.querySelectorAll('.sv[data-sv]').forEach(el => {
      const scope = el.dataset.sv, h = svHandlers(scope), sel = el.querySelector('[data-svpick]'); if (!h) return;
      sel.onchange = () => { const v = SV.list(scope)[+sel.value]; if (sel.value !== '' && v) h.apply(v.state); };
      el.querySelector('[data-svsave]').onclick = () => {
        const name = (window.prompt('Name this view (for example "Overdue, mine")') || '').trim(); if (!name) return;
        const arr = SV.list(scope).filter(x => x.name !== name); arr.push({ name, state: h.get() });
        if (!SV.put(scope, arr)) { toast('This browser would not save the view'); return; }
        sel.innerHTML = svOpts(scope); sel.value = String(arr.length - 1); toast('Saved view “' + esc(name) + '”');
      };
      el.querySelector('[data-svdel]').onclick = () => {
        if (sel.value === '') return; const arr = SV.list(scope); arr.splice(+sel.value, 1); SV.put(scope, arr); sel.innerHTML = svOpts(scope); toast('View deleted');
      };
    });
  }

