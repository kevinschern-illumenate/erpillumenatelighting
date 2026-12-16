// Copyright (c) 2026, ilLumenate Lighting and contributors
// For license information, please see license.txt

frappe.ui.form.on("ilL-Export-Job", {
	refresh(frm) {
		// Packet issues are logged here for staff; the customer's PDF never shows them.
		if (frm.doc.issue_log) {
			const errors = frm.doc.issue_count || 0;
			frm.set_intro(
				errors
					? __(
							"{0} issue(s) kept documents out of this packet. The customer received it with those left blank. See Submittal Issues below.",
							[errors]
					  )
					: __("This packet was generated with warnings. See Submittal Issues below."),
				errors ? "orange" : "blue"
			);
		}
		// Staff fallback: the documents the packet prepared, to put together by hand if it failed.
		if (
			["SPEC_SUBMITTAL", "SPEC_SUBMITTAL_FULL"].includes(frm.doc.export_type) &&
			frm.doc.manifest_json
		) {
			frm.add_custom_button(__("Download Source Documents (ZIP)"), () => {
				window.open(
					"/api/method/illumenate_lighting.illumenate_lighting.portal.packet_jobs.source_documents?job_name=" +
						encodeURIComponent(frm.doc.name)
				);
			});
		}
	},
});
