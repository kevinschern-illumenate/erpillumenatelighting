/* The publication panel, status pill and hero image preview live in public/js/gallery_publication.js. */
const CREDIT = "ilL-Child-Gallery-Credit";
const CREDIT_API = "illumenate_lighting.illumenate_lighting.api.gallery_credits.";
const BLOCK = "ilL-Child-Gallery-Case-Study-Block";
const PREVIEW_API =
	"illumenate_lighting.illumenate_lighting.api.gallery_case_study_preview.preview";
const RENDERER = "/assets/illumenate_lighting/js/case_study_layouts.js";

// The case study preview: the blocks drawn by the same file the Webflow page uses (public/js/case_study_layouts.js),
// built by the same server code the sync uses, so what shows here is what Webflow receives. Redrawn a moment after
// each change; "Phone" narrows the preview so the stacked layout shows.
const PREVIEW_KEY = "__ill_case_study_preview";

function esc(value) {
	return frappe.utils.escape_html(value == null ? "" : String(value));
}

function loadRenderer() {
	if (window.IllCaseStudy) return Promise.resolve();
	return new Promise((resolve) => frappe.require(RENDERER, resolve));
}

function previewHost(frm) {
	const field = frm.fields_dict && frm.fields_dict.case_study_preview;
	return field && field.$wrapper && field.$wrapper.length ? field.$wrapper : null;
}

async function drawCaseStudyPreview(frm) {
	const host = previewHost(frm);
	if (!host) return;
	const rows = (frm.doc.case_study_blocks || []).map((row) => ({ ...row }));
	if (!rows.length) {
		host.html("");
		return;
	}
	const state = (frm[PREVIEW_KEY] = frm[PREVIEW_KEY] || { phone: false });
	const token = (state.token = (state.token || 0) + 1);
	let result;
	try {
		await loadRenderer();
		result = (await frappe.call({ method: PREVIEW_API, args: { rows: JSON.stringify(rows) } }))
			.message;
	} catch (error) {
		host.html('<p class="text-muted">' + esc(__("The preview could not be drawn.")) + "</p>");
		return;
	}
	if (token !== state.token) return; // a newer change is already on its way
	const list = (items, css) =>
		items.length
			? '<ul class="' +
			  css +
			  '" style="margin:0 0 10px 18px">' +
			  items.map((m) => "<li>" + esc(m) + "</li>").join("") +
			  "</ul>"
			: "";
	const width = state.phone ? "390px" : "100%";
	host.html(
		'<div class="ill-cs-preview" style="border:1px solid var(--border-color);border-radius:var(--border-radius-md);padding:12px 16px">' +
			'<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px">' +
			"<strong>" +
			esc(__("Preview")) +
			"</strong>" +
			'<span><button type="button" class="btn btn-xs btn-default" data-view="desktop"' +
			(state.phone ? "" : " disabled") +
			">" +
			esc(__("Desktop")) +
			"</button> " +
			'<button type="button" class="btn btn-xs btn-default" data-view="phone"' +
			(state.phone ? " disabled" : "") +
			">" +
			esc(__("Phone")) +
			"</button></span></div>" +
			list(result.errors || [], "text-danger") +
			list(result.warnings || [], "text-warning") +
			'<div style="background:#fff;color:#111;padding:24px;overflow:auto"><div class="ill-cs-preview-page" style="margin:0 auto;max-width:' +
			width +
			'"></div></div></div>'
	);
	window.IllCaseStudy.mount(host.find(".ill-cs-preview-page")[0], result.blocks, result.images);
	host.find("[data-view]").on("click", function () {
		state.phone = this.getAttribute("data-view") === "phone";
		drawCaseStudyPreview(frm);
	});
}

function queuePreview(frm) {
	const state = (frm[PREVIEW_KEY] = frm[PREVIEW_KEY] || { phone: false });
	clearTimeout(state.timer);
	state.timer = setTimeout(() => drawCaseStudyPreview(frm), 400);
}

frappe.ui.form.on("ilL-Webflow-Gallery", {
	onload(frm) {
		frm.set_query("credit_name", "credits", () => ({
			query: CREDIT_API + "credit_name_options",
		}));
		// The names are suggestions only: without this the field empties a name that is not in the list.
		frappe.meta.get_docfield(CREDIT, "credit_name").ignore_validation = 1;
		frm.fields_dict.credits.grid.update_docfield_property(
			"credit_name",
			"ignore_validation",
			1
		);
	},
	refresh(frm) {
		drawCaseStudyPreview(frm);
		return window.IllGalleryPublication.refresh(frm);
	},
	case_study_blocks_add: queuePreview,
	case_study_blocks_remove: queuePreview,
	case_study_blocks_move: queuePreview,
	// Adding, removing or dragging rows can change which image is first.
	gallery_images_add(frm) {
		window.IllGalleryPublication.setHeroPreview(frm);
	},
	gallery_images_remove(frm) {
		window.IllGalleryPublication.setHeroPreview(frm);
	},
	gallery_images_move(frm) {
		window.IllGalleryPublication.setHeroPreview(frm);
	},
});

frappe.ui.form.on("ilL-Child-Webflow-Gallery-Image", {
	image(frm) {
		window.IllGalleryPublication.setHeroPreview(frm);
	},
	alt_text(frm) {
		window.IllGalleryPublication.setHeroPreview(frm);
	},
});

// A group gets the next free number the moment its row becomes a Group; elements pick that number from their Group
// dropdown. Numbers stay put when rows are dragged, so elements keep pointing at the same group.
function numberGroup(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	if (row.kind !== "Group" || row.group_no) return;
	const used = (frm.doc.case_study_blocks || []).map((r) => Number(r.group_no) || 0);
	frappe.model.set_value(cdt, cdn, "group_no", Math.max(0, ...used) + 1);
}

// Any edit to a block row redraws the preview.
const BLOCK_HANDLERS = {
	kind(frm, cdt, cdn) {
		numberGroup(frm, cdt, cdn);
		queuePreview(frm);
	},
};
for (const field of [
	"group_no",
	"group_columns",
	"group_rows",
	"column_widths",
	"element_group",
	"element_type",
	"element_column",
	"element_row",
	"element_span",
	"heading",
	"text",
	"quote",
	"quote_attribution",
	"image",
	"alt_text",
]) {
	BLOCK_HANDLERS[field] = queuePreview;
}
frappe.ui.form.on(BLOCK, BLOCK_HANDLERS);

frappe.ui.form.on(CREDIT, {
	// Fills the website for the picked name, but never replaces one that was typed by hand.
	async credit_name(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (row.website && row.website !== row.__filled_website) return;
		const name = row.credit_name;
		const found = name
			? (await frappe.call({ method: CREDIT_API + "credit_website", args: { name } }))
					.message
			: "";
		// The name may have changed again while the request was running.
		if (row.credit_name !== name || (!found && !row.website)) return;
		row.__filled_website = found || "";
		await frappe.model.set_value(cdt, cdn, "website", row.__filled_website);
	},
});
