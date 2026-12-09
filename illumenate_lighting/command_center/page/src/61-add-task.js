  /* ---------------- add task ---------------- */
  async function addTask(e) {
    e.preventDefault();
    const title = $('#tTitle').value.trim(), owners = [...root.querySelectorAll('#tOwners input:checked')].map(i => i.value), msg = $('#tMsg');
    if (!title || !owners.length) { msg.textContent = 'Add a title and at least one owner.'; return; }
    const due = $('#tDue').value || null, pri = $('#tPri').value, proj = $('#tProj').value, notes = $('#tNotes').value.trim();
    const doc = { doctype: 'ToDo', status: 'Open', priority: pri, assigned_by: USER,
      description: `<p><b>${esc(title)}</b></p>${notes ? `<p>${esc(notes)}</p>` : ''}<p>[ad-hoc] Owners: ${owners.join(', ')}</p>` };
    if (due) doc.date = due; if (proj) { doc.reference_type = 'Project'; doc.reference_name = proj; }
    const b = $('#tSave'); b.disabled = true; b.textContent = 'Saving…';
    try { const r = await addTodos(doc, owners); closeModal(); toast(todoToast('Saved to ERPNext', r)); location.hash = 'tasks'; await load(); }
    catch (err) { msg.textContent = 'Not saved: ' + err.message; }
    finally { b.disabled = false; b.textContent = 'Save to ERPNext'; }
  }
  function openModal() {
    if (!LOGGED) { toast('Log in to ERPNext to add tasks · <a href="/login?redirect-to=/command-center">Log in</a>'); return; }
    if (!D) return;
    $('#tOwners').innerHTML = TEAM.map(u => `<label><input type="checkbox" value="${esc(u.name)}">${avatar(u.name)}${esc(u.full_name || u.name)}</label>`).join('');
    $('#tProj').innerHTML = '<option value="">None</option>' + D.projects.map(p => `<option value="${esc(p.name)}">${esc(p.project_name)}</option>`).join('');
    $('#ccmodal').classList.add('on'); setTimeout(() => $('#tTitle').focus(), 50);
  }
  function closeModal() { $('#ccmodal').classList.remove('on'); $('#tform').reset(); $('#tMsg').textContent = ''; }

