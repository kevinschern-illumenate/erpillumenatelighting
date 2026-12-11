/* Actions > Preview Spec Sheet on the six templates (owner, 2026-12-11): the spec sheet page
   filled with the saved template's data, to check the data before Generate Spec. It runs the
   spec workflow's own scripts in the browser, so no n8n run and no PDF; nothing is saved.
   The PDF generator lays the page out in a 1920px-wide window, so the page's desktop styles
   apply; the preview's window is wide enough for them too (the page itself is 816px, 8.5in).
   Gray bars mark where each page starts. */
(() => {
    const METHOD = 'illumenate_lighting.illumenate_lighting.spec_sheet_preview.preview_inputs';
    // Wider than the page's last breakpoint (max-width: 991px).
    const VIEWPORT = 1024;

    const NOTES = [
        __('Preview only: nothing is saved, attached or synced, and no n8n run is used.'),
        __('The part number options are listed as on the real sheet; the PDF adds the clickable circles and fill-in boxes over them.'),
        __('Page breaks (gray bars) are worked out by your browser; the real PDF may break a little differently. Check the layout on the generated sheet.'),
        __('Fonts are drawn by your browser; the PDF embeds its own copies, so spacing may differ slightly.'),
        __('The tag and date at the bottom are new each time; the real sheet gets its own.'),
        __('Uses the saved template: save your changes before previewing.'),
    ];

    // The notes box at the top of the preview page.
    function notesHtml() {
        return `<b>${__('Preview: how this differs from the real spec sheet')}</b>`
            + `<ul>${NOTES.map(n => `<li>${frappe.utils.escape_html(n)}</li>`).join('')}</ul>`;
    }

    // After the page lays itself out (the Format script paginates on load, once fonts are
    // ready), put the notes above the first page, mark each page start and tell the dialog how
    // tall the page is. Added afterwards, so they don't move anything the pages measured.
    const markers = notes => `<style>
.ill-preview-break{font:600 12px/1.2 sans-serif;color:#555;background:#e3e5e8;border-top:1px dashed #9aa0a6;
border-bottom:1px dashed #9aa0a6;text-align:center;padding:6px;margin:0;letter-spacing:.02em}
.ill-preview-notes{box-sizing:border-box;width:816px;font:13px/1.45 sans-serif;color:#5c4400;
background:#fff4d6;border:1px solid #f0c75e;border-radius:6px;padding:10px 14px;margin:0 0 12px;text-align:left}
/* The page's own styles would restyle the box's text. */
.ill-preview-notes ul{margin:4px 0 0;padding-left:18px;list-style:disc}
.ill-preview-notes,.ill-preview-notes *{color:#5c4400 !important;font-family:sans-serif !important;
font-size:13px !important;line-height:1.45 !important;letter-spacing:normal !important;text-transform:none !important}
</style>
<script>
(() => {
    const NOTES = ${JSON.stringify(notes).split('</').join('<\\/')};
    const fontsReady = () => (document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve());
    const mark = () => {
        const pages = Array.from(document.querySelectorAll('.page-wrapper'));
        if (pages.length) {
            const box = document.createElement('div');
            box.className = 'ill-preview-notes';
            box.innerHTML = NOTES;
            pages[0].parentNode.insertBefore(box, pages[0]);
        }
        pages.slice(1).forEach((page, i) => {
            const bar = document.createElement('div');
            bar.className = 'ill-preview-break';
            bar.textContent = 'Page break: page ' + (i + 2) + ' of ' + pages.length + ' starts here';
            page.parentNode.insertBefore(bar, page);
        });
        const height = () => parent.postMessage({illSpecPreviewHeight: document.documentElement.scrollHeight}, '*');
        height();
        setTimeout(height, 1500);
    };
    if (document.readyState === 'complete') fontsReady().then(mark);
    else window.addEventListener('load', () => fontsReady().then(mark));
})();
<\/script>`;

    // The workflow's "Get Product Info" and "(ilL) Format Data to Inject" nodes, run here with
    // the inputs n8n would give them.
    function filledPage(inputs) {
        const $input = {first: () => ({json: {message: inputs.data}})};
        const record = new Function('$input', inputs.scripts.record)($input)[0].json;
        const nodes = {'Get Product Info': record, '(ilL) Fetch Webflow Template': {data: inputs.html}};
        const $ = name => ({first: () => ({json: nodes[name]})});
        const html = new Function('$', inputs.scripts.format)($).json.injected_html;
        const extra = markers(notesHtml());
        const end = html.lastIndexOf('</body>');
        return end === -1 ? html + extra : html.slice(0, end) + extra + html.slice(end);
    }

    // Above the preview: what Generate Spec would still refuse the template for.
    function missingHtml(inputs) {
        const missing = inputs.missing || [];
        return missing.length
            ? `<div class="alert alert-danger" style="margin-bottom:8px"><b>${__('Generate Spec will refuse this template until these are filled in:')}</b>`
                + `<ul style="margin:4px 0 0">${missing.map(m => `<li>${frappe.utils.escape_html(m)}</li>`).join('')}</ul></div>`
            : '';
    }

    function show(frm, inputs) {
        let page;
        try {
            page = filledPage(inputs);
        } catch (error) {
            frappe.msgprint({
                title: __('Preview failed'),
                message: frappe.utils.escape_html(String((error && error.message) || error)),
                indicator: 'red',
            });
            return;
        }
        const blocked = (inputs.missing || []).length > 0;
        const dialog = new frappe.ui.Dialog({
            title: __('Spec Sheet Preview: {0}', [frm.doc.name]),
            size: 'extra-large',
            fields: [{fieldtype: 'HTML', fieldname: 'body'}],
            primary_action_label: frm.doc.webflow_product ? __('Generate Spec & Sync to Webflow') : __('Generate Spec'),
            primary_action() {
                if (blocked) return;
                dialog.hide();
                window.illGenerateSpec(frm);
            },
        });
        // Generate Spec would refuse the template: the button says so instead of failing on click.
        if (blocked) {
            dialog.get_primary_btn().prop('disabled', true).text(__('Fill in the missing items to generate'));
        }
        const body = dialog.fields_dict.body.$wrapper;
        body.html(missingHtml(inputs)
            + `<div style="background:#8a8f96;padding:16px 0;text-align:center;max-height:70vh;overflow:auto">`
            + `<iframe sandbox="allow-scripts" style="width:${VIEWPORT}px;height:1100px;border:0;background:#fff;display:inline-block"></iframe></div>`);
        const frame = body.find('iframe')[0];
        const onMessage = event => {
            if (event.source === frame.contentWindow && event.data && event.data.illSpecPreviewHeight) {
                frame.style.height = event.data.illSpecPreviewHeight + 'px';
            }
        };
        window.addEventListener('message', onMessage);
        dialog.onhide = () => window.removeEventListener('message', onMessage);
        frame.srcdoc = page;
        dialog.show();
    }

    function preview(frm) {
        if (frm.is_dirty()) {
            frappe.msgprint(__('Save the template first.'));
            return;
        }
        frappe.call({
            method: METHOD,
            args: {template_doctype: frm.doctype, template_id: frm.doc.name},
            freeze: true,
            freeze_message: __('Building the preview...'),
        }).then(r => r && r.message && show(frm, r.message));
    }

    window.illSpecPreviewPage = filledPage;

    ['ilL-Fixture-Template', 'ilL-Tape-Neon-Template', 'ilL-LED-Sheet-Template', 'ilL-Driver-Template',
        'ilL-Controller-Template', 'ilL-Extrusion-Kit-Template'].forEach(doctype => {
        frappe.ui.form.on(doctype, {refresh(frm) {
            if (frm.is_new()) return;
            frm.add_custom_button(__('Preview Spec Sheet'), () => preview(frm), __('Actions'));
        }});
    });
})();
