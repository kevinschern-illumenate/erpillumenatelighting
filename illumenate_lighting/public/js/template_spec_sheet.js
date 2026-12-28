/* The Spec Sheet menu on the six templates (owner, 2026-12-11), in the order of the work:
   1. Apply Spec Calculations (template_sidebar.js);
   2. Preview: the data on the spec sheet page, no n8n run (template_spec_preview.js);
   3. Generate: the real PDF, attached to the template but held in Spec Sheet (Pending
      Approval); the stable link, the portal and the configurators keep the current sheet;
   4. Sync to Webflow (with a Webflow Product) or Publish Spec Sheet (without one): publishes
      the waiting sheet, then syncs.
   Each step leads to the next (Preview's Generate, Generate's Publish & Sync), and each can be
   run on its own from the menu. The template must be saved first.
   A template with an outside Brand has no Preview or Generate: Upload Vendor Spec takes the vendor's
   PDF to the same approval step (vendor_spec.py). */
(() => {
    const JOB = 'illumenate_lighting.illumenate_lighting.spec_sheet_job.';
    const CHECK = 'illumenate_lighting.illumenate_lighting.spec_sheet_check.check_template';
    const VENDOR = 'illumenate_lighting.illumenate_lighting.vendor_spec.use_uploaded_pdf';
    const POLL_MS = 3000;
    const escape = text => frappe.utils.escape_html(String(text == null ? '' : text));
    const list = items => `<ul>${items.map(item => `<li>${escape(item)}</li>`).join('')}</ul>`;
    const vendor = frm => Boolean(frm.doc.__onload && frm.doc.__onload.vendor_spec);
    const args = frm => ({template_doctype: frm.doctype, template_id: frm.doc.name});

    function saved(frm) {
        if (!frm.is_dirty()) return true;
        frappe.msgprint(__('Save the template first.'));
        return false;
    }

    function blockingDialog(title, message, note) {
        const dialog = new frappe.ui.Dialog({title, fields: [{fieldtype: 'HTML', fieldname: 'body'}]});
        dialog.$wrapper.find('.modal-header .btn-modal-close').hide();
        dialog.$wrapper.modal({backdrop: 'static', keyboard: false});
        // Opaque, so the form cannot be read or edited while the job runs (4.13).
        dialog.$wrapper.css('background', 'rgba(20, 20, 20, 0.92)');
        dialog.fields_dict.body.$wrapper.html(
            `<p class="spec-sheet-message">${escape(message)}</p>`
            + (note ? `<p class="text-muted small">${escape(note)}</p>` : '')
        );
        dialog.say = text => dialog.fields_dict.body.$wrapper.find('.spec-sheet-message').text(text);
        dialog.show();
        return dialog;
    }

    // --- 3. Generate ------------------------------------------------------------------------

    function notReady(frm, missing) {
        const dialog = new frappe.ui.Dialog({
            title: __('Spec sheet not ready'),
            fields: [{fieldtype: 'HTML', fieldname: 'body'}],
            secondary_action_label: __('Close'),
            secondary_action() { dialog.hide(); },
            primary_action_label: __('Preview'),
            primary_action() {
                dialog.hide();
                window.illSpecPreview(frm);
            },
        });
        dialog.fields_dict.body.$wrapper.html(
            `<div class="alert alert-danger"><b>${__('Fill these in before generating the spec sheet:')}</b>${list(missing)}</div>`
        );
        dialog.show();
    }

    function poll(jobId, dialog) {
        return new Promise((resolve, reject) => {
            const tick = () => frappe.xcall(JOB + 'spec_sheet_job_status', {job_id: jobId}).then(status => {
                dialog.say(status.message || status.status);
                if (status.status === 'Done') resolve(status);
                else if (status.status === 'Failed' || status.status === 'Unknown') {
                    reject(new Error(status.message || __('The job was not found.')));
                } else setTimeout(tick, POLL_MS);
            }).catch(() => setTimeout(tick, POLL_MS * 2));
            tick();
        });
    }

    function generate(frm) {
        if (!saved(frm)) return;
        // The Spec Sheet Check first: a template that is not ready never reaches n8n.
        frappe.xcall(CHECK, args(frm)).then(check => {
            const missing = (check && check.missing) || [];
            if (missing.length) {
                notReady(frm, missing);
                return;
            }
            frappe.call({
                method: JOB + 'generate_spec_sheet',
                args: args(frm),
                freeze: true,
                freeze_message: __('Checking the template...'),
            }).then(r => {
                const result = r && r.message;
                if (!result || !result.job_id) return;
                const dialog = blockingDialog(
                    __('Generating Spec Sheet'),
                    __('Starting...'),
                    __('When it is done, the new spec sheet opens here for you to check before it is published.')
                );
                poll(result.job_id, dialog).then(status => {
                    dialog.hide();
                    frm.reload_doc();
                    showGenerated(frm, status, result.warnings || []);
                }).catch(error => {
                    dialog.hide();
                    frappe.msgprint({title: __('Spec sheet not generated'), message: escape(error.message), indicator: 'red'});
                });
            });
        });
    }

    function uploadVendor(frm) {
        if (!saved(frm)) return;
        new frappe.ui.FileUploader({
            doctype: frm.doctype,
            docname: frm.doc.name,
            allow_multiple: false,
            restrictions: {allowed_file_types: ['.pdf']},
            on_success(file) {
                frappe.call({
                    method: VENDOR,
                    args: {...args(frm), file: file.name},
                    freeze: true,
                    freeze_message: __('Checking the PDF...'),
                }).then(r => {
                    frm.reload_doc();
                    if (r && r.message) showGenerated(frm, r.message, []);
                });
            },
        });
    }

    function showGenerated(frm, status, warnings) {
        const linked = Boolean(frm.doc.webflow_product);
        const note = status.pending
            ? __('This spec sheet is waiting for approval. Until you publish it, the stable link, the portal and the configurators keep the current one.')
            : __('This spec sheet is live.');
        const primary = status.pending
            ? (linked ? __('Publish & Sync to Webflow') : __('Publish Spec Sheet'))
            : (linked ? __('Sync to Webflow') : null);
        const dialog = new frappe.ui.Dialog({
            title: vendor(frm) ? __('Vendor Spec Sheet: {0}', [frm.doc.name]) : __('Spec Sheet Generated: {0}', [frm.doc.name]),
            size: 'extra-large',
            fields: [{fieldtype: 'HTML', fieldname: 'body'}],
            secondary_action_label: __('Done'),
            secondary_action() { dialog.hide(); },
            ...(primary ? {
                primary_action_label: primary,
                primary_action() {
                    dialog.hide();
                    if (status.pending) publish(frm, linked);
                    else sync(frm);
                },
            } : {}),
        });
        dialog.fields_dict.body.$wrapper.html(
            `<div class="alert ${status.pending ? 'alert-warning' : 'alert-success'}" style="margin-bottom:8px">${escape(note)}</div>`
            + (warnings.length ? `<div class="alert alert-info" style="margin-bottom:8px"><b>${__('Notes')}</b>${list(warnings)}</div>` : '')
            + `<iframe src="${escape(status.file_url)}" style="width:100%;height:70vh;border:1px solid #d1d8dd;border-radius:6px"></iframe>`
            + `<div class="small" style="margin-top:6px"><a href="${escape(status.file_url)}" target="_blank" rel="noopener">${__('Open the PDF in a new tab')}</a></div>`
        );
        dialog.show();
    }

    // --- 4. Publish / Sync to Webflow -------------------------------------------------------

    function publish(frm, thenSync) {
        frappe.call({
            method: JOB + 'publish_spec_sheet',
            args: args(frm),
            freeze: true,
            freeze_message: __('Publishing the spec sheet...'),
        }).then(r => {
            if (!r || r.exc) return;
            frappe.show_alert({message: __('Spec sheet published.'), indicator: 'green'});
            if (thenSync) sync(frm);
            else frm.reload_doc();
        });
    }

    function sync(frm, note) {
        const dialog = blockingDialog(__('Syncing to Webflow'), __('Starting...'));
        const done = () => {
            dialog.hide();
            if (note) frappe.msgprint({title: __('Synced, with a note'), message: escape(note), indicator: 'orange'});
            frm.reload_doc();
        };
        window.illWebflowSync(frm.doc.webflow_product, dialog.say).then(result => {
            if (!result.ok) {
                frappe.msgprint({title: __('Webflow not synced'), message: escape(result.message), indicator: 'red'});
            } else {
                frappe.show_alert({message: result.message, indicator: result.superseded ? 'orange' : 'green'});
            }
            done();
        }).catch(error => {
            frappe.msgprint({
                title: __('Webflow not synced'),
                message: escape((error && error.message) || __('The sync could not start.')),
                indicator: 'red',
            });
            done();
        });
    }

    function confirm(title, html, buttons) {
        const dialog = new frappe.ui.Dialog({
            title,
            fields: [{fieldtype: 'HTML', fieldname: 'body'}],
            secondary_action_label: buttons.secondary[0],
            secondary_action() {
                dialog.hide();
                buttons.secondary[1]();
            },
            primary_action_label: buttons.primary[0],
            primary_action() {
                dialog.hide();
                buttons.primary[1]();
            },
        });
        dialog.fields_dict.body.$wrapper.html(html);
        dialog.show();
    }

    const STALE = () => `<div class="alert alert-warning" style="margin-bottom:8px">${__('The template was saved after this spec sheet was made, so it may be out of date.')}</div>`;

    function publishOrSync(frm) {
        if (!saved(frm)) return;
        const linked = Boolean(frm.doc.webflow_product);
        frappe.xcall(JOB + 'spec_sheet_state', args(frm)).then(state => {
            if (state.pending) {
                const when = state.pending_created ? frappe.datetime.str_to_user(state.pending_created) : '';
                confirm(
                    linked ? __('Publish & Sync to Webflow') : __('Publish Spec Sheet'),
                    (state.stale ? STALE() : '')
                    + `<p>${__('This publishes the spec sheet from {0}: the stable link, the portal and the configurators switch to it.', [escape(when)])}`
                    + (linked ? ` ${__('Then the Webflow Product is synced.')}` : '') + '</p>'
                    + `<p><a href="${escape(state.pending)}" target="_blank" rel="noopener">${__('View the spec sheet waiting for approval')}</a></p>`,
                    {
                        secondary: state.stale ? [__('Generate again'), () => generate(frm)] : [__('Cancel'), () => {}],
                        primary: [linked ? __('Publish & Sync') : __('Publish'), () => publish(frm, linked)],
                    }
                );
            } else if (!linked) {
                frappe.msgprint(vendor(frm)
                    ? __('No spec sheet is waiting for approval. Use Spec Sheet > Upload Vendor Spec to add one.')
                    : __('No spec sheet is waiting for approval. Use Spec Sheet > Generate to make one.'));
            } else if (!state.current) {
                sync(frm, __('This template has no spec sheet yet, so its spec sheet link on Webflow will not work until one is added and published.'));
            } else if (state.stale) {
                confirm(__('Sync to Webflow'), STALE() + `<p>${__('Generate a new spec sheet first, or sync with the current one?')}</p>`, {
                    secondary: [__('Generate first'), () => generate(frm)],
                    primary: [__('Sync anyway'), () => sync(frm)],
                });
            } else {
                sync(frm);
            }
        });
    }

    // --- The menu ---------------------------------------------------------------------------

    window.illGenerateSpec = generate;

    ['ilL-Fixture-Template', 'ilL-Tape-Neon-Template', 'ilL-LED-Sheet-Template', 'ilL-Driver-Template',
        'ilL-Controller-Template', 'ilL-Extrusion-Kit-Template'].forEach(doctype => {
        frappe.ui.form.on(doctype, {refresh(frm) {
            if (frm.is_new()) return;
            const group = __('Spec Sheet');
            const linked = Boolean(frm.doc.webflow_product);
            frm.add_custom_button(__('Apply Spec Calculations'), () => window.illApplySpecCalculations(frm), group);
            if (vendor(frm)) {
                frm.add_custom_button(__('Upload Vendor Spec'), () => uploadVendor(frm), group);
            } else {
                frm.add_custom_button(__('Preview'), () => window.illSpecPreview(frm), group);
                frm.add_custom_button(__('Generate'), () => generate(frm), group);
            }
            frm.add_custom_button(linked ? __('Sync to Webflow') : __('Publish Spec Sheet'), () => publishOrSync(frm), group);
            // Owner, 2026-11-11: accent with primary text when it also syncs; light blue with
            // secondary text when it only makes the spec. First in the toolbar, left of Actions.
            const $group = frm.page.get_inner_group_button && frm.page.get_inner_group_button(group);
            if ($group && $group.length) {
                const [background, color] = linked ? ['#fdc757', '#172e48'] : ['#e6eef4', '#00588c'];
                $group.find('> button, > .btn').first()
                    .css({'background-color': background, color, 'border-color': background, 'font-weight': 'bold'});
                $group.prependTo($group.parent());
            }
            if (frm.doc.spec_sheet_pending) {
                frm.dashboard.set_headline_alert(
                    __('A new spec sheet is waiting for approval: Spec Sheet > {0}.', [linked ? __('Sync to Webflow') : __('Publish Spec Sheet')]),
                    'yellow'
                );
            }
        }});
    });
})();
