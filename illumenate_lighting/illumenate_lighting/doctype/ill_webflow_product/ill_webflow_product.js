// Copyright (c) 2026, ilLumenate Lighting and contributors
// For license information, please see license.txt

frappe.ui.form.on("ilL-Webflow-Product", {
	refresh(frm) {
		showProductName(frm);
		// Documents come from the template (its Other Documents and spec sheet fields), so no
		// file is added here (owner, 2026-11-25). The child table is shared with the templates,
		// whose File column stays editable.
		const documentsGrid = frm.fields_dict && frm.fields_dict.documents && frm.fields_dict.documents.grid;
		if (documentsGrid) documentsGrid.update_docfield_property('document_file', 'read_only', 1);

		if (is_duplicate_doc(frm)) {
			clear_only_webflow_sync_section(frm);
		}

		if (!frm.is_new()) {
			// Sync to Webflow (plan 4.19): stage through the publication pipeline and the W2
			// workflow only; no spec sheet is generated here (the template's button does that).
			let sync_btn = frm.add_custom_button(__('Sync to Webflow'), function() {
				if (frm.is_dirty()) {
					frappe.msgprint(__('Save the product first.'));
					return;
				}
				const dialog = new frappe.ui.Dialog({
					title: __('Syncing to Webflow'),
					fields: [{fieldtype: 'HTML', fieldname: 'body'}],
				});
				dialog.$wrapper.find('.modal-header .btn-modal-close').hide();
				dialog.$wrapper.modal({backdrop: 'static', keyboard: false});
				dialog.fields_dict.body.$wrapper.html(`<p class="sync-message">${__('Starting...')}</p>`);
				dialog.show();
				const say = text => dialog.fields_dict.body.$wrapper.find('.sync-message').text(text);
				window.illWebflowSync(frm.doc.name, say).then(result => {
					dialog.hide();
					if (result.ok) {
						frappe.show_alert({message: result.message, indicator: result.superseded ? 'orange' : 'green'});
					} else {
						frappe.msgprint({title: __('Webflow sync'), message: frappe.utils.escape_html(result.message), indicator: 'red'});
					}
					frm.reload_doc();
				}).catch(error => {
					dialog.hide();
					frappe.msgprint({
						title: __('Webflow sync'),
						message: frappe.utils.escape_html((error && error.message) || __('The sync could not start.')),
						indicator: 'red',
					});
				});
			});

			// Owner, 2026-11-11: primary (#172e48) with white text.
			sync_btn.css({
				'background-color': '#172e48',
				'color': '#ffffff',
				'font-weight': 'bold',
				'border-color': '#172e48'
			});

			// Display Target Brands in the Sidebar
		if (frm.doc.target_brands && frm.doc.target_brands.length > 0) {
			let active_brands = frm.doc.target_brands
				.filter(row => row.enabled)
				.map(row => {
					// Map backend codes to pretty names
					if (row.brand === "lighting_206") return "206 Lighting";
					if (row.brand === "illumenate") return "ilLumenate Lighting";
					return row.brand;
				});

			if (active_brands.length > 0) {
				let brand_html = `
					<div style="margin-top: 10px; margin-bottom: -10px; padding: 0 15px;">
						<div>
				`;
				
				active_brands.forEach(brand => {
					let color = brand === "206 Lighting" ? "#fdc757" : "#0052cc";
					let text_color = brand === "206 Lighting" ? "#172e48" : "white";
					brand_html += `<span class="badge" style="background-color: ${color}; color: ${text_color}; margin-right: 5px; font-weight: 500;">${brand}</span>`;
				});
				
				brand_html += `</div></div>`;
				
				// Inject into the top of the sidebar
				$('.layout-side-section').prepend(brand_html);
			}
		}
			
			// Direct link to open live product on Webflow site (Dynamic by Brand)
			const slug = frm.doc.product_slug || frm.doc.name;
			
			if (slug && frm.doc.target_brands && frm.doc.target_brands.length > 0) {
				let active_brands = frm.doc.target_brands.filter(row => row.enabled);
				
				if (active_brands.length === 1) {
					// Single brand -> Standard button
					let brandCode = active_brands[0].brand;
					let domain = brandCode === "lighting_206" ? "https://206.lighting" : "https://illumenate.lighting";
					
					frm.add_custom_button(__("Open in Webflow"), function() {
						window.open(`${domain}/products/${slug}`, "_blank");
					});
				} else if (active_brands.length > 1) {
					// Multiple brands -> Dropdown menu!
					active_brands.forEach(row => {
						let brandCode = row.brand;
						let brandName = brandCode === "lighting_206" ? "206 Lighting" : "ilLumenate Lighting";
						let domain = brandCode === "lighting_206" ? "https://206.lighting" : "https://illumenate.lighting";
						
						frm.add_custom_button(__(`View on ${brandName}`), function() {
							window.open(`${domain}/products/${slug}`, "_blank");
						}, __("Open in Webflow")); 
					});
				}
			} else if (slug) {
				// Safety fallback if no brands are set
				frm.add_custom_button(__("Open in Webflow"), function() {
					window.open(`https://illumenate.lighting/products/${slug}`, "_blank");
				});
			}

			// Actions > Apply Calculations (owner, 2026-11-05): recalculate the linked template, then
			// this product (attribute links, power supply links, features, mirrored data).
			frm.add_custom_button(__("Apply Calculations"), function() {
				if (frm.is_dirty()) {
					frappe.msgprint(__("Save the product first."));
					return;
				}
				frappe.call({
					method: "illumenate_lighting.illumenate_lighting.webflow_product_rules.apply_calculations",
					args: { product: frm.doc.name },
					freeze: true,
					freeze_message: __("Applying calculations..."),
				}).then(r => {
					if (!r || r.exc) return;
					frappe.show_alert({ message: __("Calculations applied."), indicator: "green" });
					frm.reload_doc();
				});
			}, __("Actions"));

			// Spec Sheet CSV export (Fixture Template with linked template,
			// or LED Tape/Neon with linked tape_neon_template)
			if (
				(frm.doc.product_type === "Fixture Template" && frm.doc.fixture_template)
				|| (["LED Tape", "COB Tape", "LED Neon"].includes(frm.doc.product_type) && frm.doc.tape_neon_template)
			) {
				frm.add_custom_button(__("Export Spec Sheet CSV"), function() {
					frappe.call({
						method: "illumenate_lighting.illumenate_lighting.api.spec_sheet_export.export_spec_sheet_csv",
						args: { webflow_product: frm.doc.name },
						freeze: true,
						freeze_message: __("Generating spec sheet CSV…"),
						callback(r) {
							if (r.message && r.message.success) {
								frappe.show_alert({
									message: __("CSV exported: {0}", [r.message.file_name]),
									indicator: "green"
								});
								window.open(r.message.file_url);
							} else {
								frappe.msgprint(r.message ? r.message.error : __("Export failed."));
							}
						}
					});
				}, __("Actions"));
			}

			// Toolbar order (owner, 2026-12-09): Sync to Webflow, Open in Webflow (a button or a
			// dropdown), then Actions and the rest.
			const $toolbar = sync_btn.parent();
			$toolbar.children(`[data-label="${encodeURIComponent(__("Open in Webflow"))}"]`).prependTo($toolbar);
			sync_btn.prependTo($toolbar);
		}

		// Show sync status indicator
		if (frm.doc.sync_status === "Synced") {
			frm.dashboard.set_headline_alert(
				`<span class="indicator green">Synced to Webflow</span> - Last sync: ${frm.doc.last_synced_at || "Unknown"}`
			);
		} else if (frm.doc.sync_status === "Pending") {
			frm.dashboard.set_headline_alert(
				`<span class="indicator orange">Pending Sync</span> - Changes need to be pushed to Webflow`
			);
		} else if (frm.doc.sync_status === "Error") {
			frm.dashboard.set_headline_alert(
				`<span class="indicator red">Sync Error</span> - ${frm.doc.sync_error_message || "Unknown error"}`
			);
		}


		// Limit Compatible Products to products matching this document's active brands
		frm.set_query("related_product", "compatible_products", function(doc, cdt, cdn) {
			let active_brands = [];
			if (doc.target_brands && doc.target_brands.length > 0) {
				active_brands = doc.target_brands.filter(b => b.enabled).map(b => b.brand);
			} else {
				active_brands = ["lighting_206"]; // Fallback 
			}

			return {
				query: "illumenate_lighting.illumenate_lighting.api.webflow_brand.get_brand_filtered_products",
				filters: {
					"brands": active_brands
				}
			};
		});
	},

	before_save(frm) {
		// Hard safety net: clear fields again right before saving a duplicate
		if (is_duplicate_doc(frm)) {
			clear_only_webflow_sync_section(frm);
		}
	},

	product_type(frm) {
		// Clear source references when product type changes
		[...Object.keys(TEMPLATE_LINKS), ...SPEC_LINKS].forEach((fieldname) => {
			if (frm.doc[fieldname]) {
				frm.set_value(fieldname, null);
			}
		});

		// Set appropriate category based on product type
		const category_map = {
			"Fixture Template": "linear-fixtures",
			"Driver": "drivers-power",
			"Controller": "controls",
			"Extrusion Kit": "extrusion-kits",
			"LED Tape": "components",
			"COB Tape": "components",
			"LED Neon": "components",
			"Component": "components",
			"Accessory": "components"
		};
		
		if (category_map[frm.doc.product_type]) {
			frm.set_value("product_category", category_map[frm.doc.product_type]);
		}
	},

	product_name(frm) {
		showProductName(frm);
		// Auto-generate slug from product name if slug is empty
		if (frm.doc.product_name && !frm.doc.product_slug) {
			const slug = frm.doc.product_name
				.toLowerCase()
				.replace(/[^a-z0-9]+/g, "-")
				.replace(/^-+|-+$/g, "");
			frm.set_value("product_slug", slug);
		}
	},

	featured_image(frm) {
		// After image upload, Frappe's File doc updates the parent's `modified`
		// timestamp via db.set_value, causing a stale-document error on save.
		// Refresh it so the next save passes the concurrency check.
		if (!frm.is_new() && frm.doc.featured_image) {
			frappe.xcall("frappe.client.get_value", {
				doctype: frm.doctype,
				filters: frm.docname,
				fieldname: "modified"
			}).then((r) => {
				if (r && r.modified) {
					frm.doc.modified = r.modified;
				}
			});
		}
	},

	dimensions_image(frm) {
		// After image upload, Frappe's File doc updates the parent's `modified`
		// timestamp via db.set_value, causing a stale-document error on save.
		// Refresh it so the next save passes the concurrency check.
		if (!frm.is_new() && frm.doc.dimensions_image) {
			frappe.xcall("frappe.client.get_value", {
				doctype: frm.doctype,
				filters: frm.docname,
				fieldname: "modified"
			}).then((r) => {
				if (r && r.modified) {
					frm.doc.modified = r.modified;
				}
			});
		}
	},

	series_family_image(frm) {
		// After image upload, Frappe's File doc updates the parent's `modified`
		// timestamp via db.set_value, causing a stale-document error on save.
		// Refresh it so the next save passes the concurrency check.
		if (!frm.is_new() && frm.doc.series_family_image) {
			frappe.xcall("frappe.client.get_value", {
				doctype: frm.doctype,
				filters: frm.docname,
				fieldname: "modified"
			}).then((r) => {
				if (r && r.modified) {
					frm.doc.modified = r.modified;
				}
			});
		}
	},

	fixture_template(frm) {
		on_template_change(frm, "fixture_template");
	},
	tape_neon_template(frm) {
		on_template_change(frm, "tape_neon_template");
	},
	led_sheet_template(frm) {
		on_template_change(frm, "led_sheet_template");
	},
	kit_template(frm) {
		on_template_change(frm, "kit_template");
	},
	driver_template(frm) {
		on_template_change(frm, "driver_template");
	},
	controller_template(frm) {
		on_template_change(frm, "controller_template");
	},
});

// Template link field -> template doctype. Mirrors WEBFLOW_PRODUCT_LINKS in
// web_listing_schema.py; each one is shown only for its product type.
const TEMPLATE_LINKS = {
	fixture_template: "ilL-Fixture-Template",
	tape_neon_template: "ilL-Tape-Neon-Template",
	led_sheet_template: "ilL-LED-Sheet-Template",
	kit_template: "ilL-Extrusion-Kit-Template",
	driver_template: "ilL-Driver-Template",
	controller_template: "ilL-Controller-Template",
};

const SPEC_LINKS = [
	"driver_spec",
	"controller_spec",
	"profile_spec",
	"lens_spec",
	"tape_spec",
	"accessory_spec",
];

function on_template_change(frm, fieldname) {
	showProductName(frm);
	// A template drives the configurator, so enable it, and carry the
	// template's category and series onto the product when it has them.
	if (!frm.doc[fieldname]) {
		return;
	}
	frm.set_value("is_configurable", 1);
	frappe.db
		.get_value(TEMPLATE_LINKS[fieldname], frm.doc[fieldname], ["series"])
		.then((r) => {
			// Product Category, Product Type and Series follow the template on save.
			const template = (r && r.message) || {};
			if (template.series) {
				frm.set_value("series", template.series);
			}
		});
}

// Re-sync modified timestamp after gallery image uploads in child table
frappe.ui.form.on("ilL-Child-Webflow-Gallery-Image", {
	image(frm) {
		if (!frm.is_new()) {
			frappe.xcall("frappe.client.get_value", {
				doctype: frm.doctype,
				filters: frm.docname,
				fieldname: "modified"
			}).then((r) => {
				if (r && r.modified) {
					frm.doc.modified = r.modified;
				}
			});
		}
	}
});

// Re-sync modified timestamp after document file uploads in child table
frappe.ui.form.on("ilL-Child-Webflow-Document", {
	document_file(frm) {
		if (!frm.is_new()) {
			frappe.xcall("frappe.client.get_value", {
				doctype: frm.doctype,
				filters: frm.docname,
				fieldname: "modified"
			}).then((r) => {
				if (r && r.modified) {
					frm.doc.modified = r.modified;
				}
			});
		}
	}
});

function is_duplicate_doc(frm) {
	// Frappe duplicate creates a new unsaved doc with copied values
	return frm.is_new() && !!frm.doc.__islocal && !!frm.doc.amended_from === false;
}

function clear_only_webflow_sync_section(frm) {
	// Parent sync fields only
	frm.set_value("webflow_item_id", null);
	frm.set_value("webflow_collection_slug", null);
	frm.set_value("last_synced_at", null);
	frm.set_value("sync_error_message", null);
	frm.set_value("sync_status", "Never Synced");

	// Only clear Sync Targets (per-brand webflow IDs)
	frm.set_value("sync_targets", []);

	// KEEP target_brands and all other product data untouched
	frm.refresh_fields([
		"webflow_item_id",
		"webflow_collection_slug",
		"last_synced_at",
		"sync_error_message",
		"sync_status",
		"sync_targets"
	]);
}

// The Product Name under the record name in the sidebar (owner, 2026-12-01), then a link to the
// linked template on its own row (owner, 2026-12-09), as the template links back here.
function showProductName(frm) {
	const $meta = $(frm.page.wrapper).find(".layout-side-section .sidebar-meta-details").first();
	$meta.find(".ill-product-name, .ill-product-template-link").remove();
	if (frm.is_new()) return;
	if (frm.doc.product_name) {
		$('<div class="ill-product-name text-muted"></div>')
			.text(frm.doc.product_name)
			.css({"word-break": "break-word", "margin-top": "2px"})
			.insertAfter($meta.children().first());
	}
	const field = Object.keys(TEMPLATE_LINKS).find((name) => frm.doc[name]);
	if (!field) return;
	const doctype = TEMPLATE_LINKS[field];
	const $name = $meta.find(".ill-product-name").first();
	$('<a class="ill-product-template-link"></a>')
		.text(__("Go to {0}", [doctype]))
		.attr("href", `/app/${frappe.router.slug(doctype)}/${encodeURIComponent(frm.doc[field])}`)
		.attr("title", frm.doc[field])
		.css({display: "block", "margin-top": "4px"})
		// Under the Product Name (or the record name), above the sidebar's icons.
		.insertAfter($name.length ? $name : $meta.children().first());
}
