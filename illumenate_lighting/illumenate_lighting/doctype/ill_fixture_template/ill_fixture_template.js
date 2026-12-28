// Copyright (c) 2026, ilLumenate Lighting and contributors
// For license information, please see license.txt

frappe.ui.form.on("ilL-Fixture-Template", {
	refresh(frm) {
		// A Pre-Assembled template's part number is <SKU Series Code>-<Variant Code> (LIN-...): it has no
		// Part Number Builder to fill from tape offerings.
		if (!frm.is_new() && frm.doc.build_type !== "Pre-Assembled") {
			frm.add_custom_button(__("Populate Part Number Builder"), function () {
				frappe.call({
					method:
						"illumenate_lighting.illumenate_lighting.doctype.ill_fixture_template.ill_fixture_template.populate_part_number_builder",
					args: { docname: frm.doc.name },
					freeze: true,
					freeze_message: __("Populating Part Number Builder…"),
					callback: function (r) {
						if (r.message) {
							frm.reload_doc();
							frappe.show_alert({
								message: __("Part Number Builder populated."),
								indicator: "green",
							});
						}
					},
				});
			});
		}
		ill_tape_strips.refresh(frm);
	},
	tape_strip_count(frm) {
		if (cint(frm.doc.tape_strip_count) <= 1 && frm.doc.tape_strip_feed_mode) {
			frm.set_value("tape_strip_feed_mode", "");
		}
		ill_tape_strips.refresh(frm);
	},
	tape_strip_feed_mode(frm) {
		ill_tape_strips.refresh(frm);
	},
	build_type(frm) {
		// The Populate Part Number Builder button only applies to Built In-House templates.
		if (frm.doc.build_type === "Pre-Assembled") {
			frm.remove_custom_button(__("Populate Part Number Builder"));
		} else {
			frm.trigger("refresh");
		}
	},
	allowed_tape_offerings_remove(frm) {
		ill_tape_strips.refresh(frm);
	},
});

frappe.ui.form.on("ilL-Child-Template-Allowed-TapeOffering", {
	tape_offering(frm) {
		ill_tape_strips.refresh(frm);
	},
	is_default(frm) {
		ill_tape_strips.refresh(frm);
	},
});

// Tape strips per extrusion: the feed mode is only asked for above one strip, and a
// read-only summary shows the author what the strips do to the fixture's wattage.
const ill_tape_strips = {
	refresh(frm) {
		const count = cint(frm.doc.tape_strip_count) || 1;
		const multi = count > 1;
		frm.toggle_reqd("tape_strip_feed_mode", multi);
		const field = frm.get_field("tape_strip_summary");
		if (!field) return;
		if (!multi) {
			field.$wrapper.html("");
			return;
		}
		const mode = frm.doc.tape_strip_feed_mode;
		const feed = !mode
			? __("Choose how the strips are fed.")
			: mode === "Single Feed"
				? __("One leader feeds all {0} strips; the leader's watt limit applies to their combined load, so a run can be shorter than the tape's own limit.", [count])
				: __("Each strip has its own leader: {0} leaders per run, and the max run stays the tape's own limit.", [count]);
		const rows = frm.doc.allowed_tape_offerings || [];
		const row = rows.find((r) => r.is_default && r.tape_offering) || rows.find((r) => r.tape_offering);
		const render = (perStrip, offering) => {
			const parts = [];
			if (perStrip) {
				const total = Math.round(perStrip * count * 100) / 100;
				parts.push(
					__("{0} strips x {1} W/ft = {2} W/ft of fixture", [count, perStrip, total]) +
						(offering ? ` (${frappe.utils.escape_html(offering)})` : "") +
						"."
				);
			} else {
				parts.push(__("{0} strips per fixture.", [count]));
			}
			parts.push(feed);
			parts.push(__("Tape quantity and light output are {0}x one strip.", [count]));
			field.$wrapper.html(`<div class="text-muted small" style="margin-top:6px">${parts.join(" ")}</div>`);
		};
		if (!row) {
			render(null, null);
			return;
		}
		frappe.db
			.get_value("ilL-Rel-Tape Offering", row.tape_offering, ["tape_spec", "watts_per_ft_override"])
			.then((r) => {
				const offering = (r && r.message) || {};
				if (flt(offering.watts_per_ft_override)) {
					render(flt(offering.watts_per_ft_override), row.tape_offering);
					return;
				}
				if (!offering.tape_spec) {
					render(null, null);
					return;
				}
				frappe.db.get_value("ilL-Spec-LED Tape", offering.tape_spec, "watts_per_foot").then((spec) => {
					render(flt(spec && spec.message && spec.message.watts_per_foot) || null, row.tape_offering);
				});
			});
	},
};
