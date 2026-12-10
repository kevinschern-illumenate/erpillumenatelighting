/* The publication panel, status pill and hero image preview live in public/js/gallery_publication.js. */
const CREDIT = "ilL-Child-Gallery-Credit";
const CREDIT_API = "illumenate_lighting.illumenate_lighting.api.gallery_credits.";

frappe.ui.form.on("ilL-Webflow-Gallery", {
	onload(frm) {
		frm.set_query("credit_name", "credits", () => ({ query: CREDIT_API + "credit_name_options" }));
		// The names are suggestions only: without this the field empties a name that is not in the list.
		frappe.meta.get_docfield(CREDIT, "credit_name").ignore_validation = 1;
		frm.fields_dict.credits.grid.update_docfield_property("credit_name", "ignore_validation", 1);
	},
	refresh(frm) {
		return window.IllGalleryPublication.refresh(frm);
	},
	// Adding, removing or dragging rows can change which image is first.
	gallery_images_add(frm) {
		window.IllGalleryPublication.setHeroPreview(frm);
	},
	gallery_images_remove(frm) {
		window.IllGalleryPublication.setHeroPreview(frm);
	},
	gallery_images_move(frm) {
		window.IllGalleryPublication.setHeroPreview(frm);
	}
});

frappe.ui.form.on("ilL-Child-Webflow-Gallery-Image", {
	image(frm) {
		window.IllGalleryPublication.setHeroPreview(frm);
	},
	alt_text(frm) {
		window.IllGalleryPublication.setHeroPreview(frm);
	}
});

frappe.ui.form.on(CREDIT, {
	// Fills the website for the picked name, but never replaces one that was typed by hand.
	async credit_name(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (row.website && row.website !== row.__filled_website) return;
		const name = row.credit_name;
		const found = name
			? (await frappe.call({ method: CREDIT_API + "credit_website", args: { name } })).message
			: "";
		// The name may have changed again while the request was running.
		if (row.credit_name !== name || (!found && !row.website)) return;
		row.__filled_website = found || "";
		await frappe.model.set_value(cdt, cdn, "website", row.__filled_website);
	}
});
