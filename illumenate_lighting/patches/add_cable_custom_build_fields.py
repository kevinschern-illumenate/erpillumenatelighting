"""Custom-length build for fixed-length cable assemblies (e.g. a 24" DC jack pigtail).

A cable Item stocked in pieces covers only its assembly length. Any other leader
length is built from the named wire, cut to length, plus one connector per cut.
"""

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

SHOWN = "eval:doc.ill_cable_assembly_length_mm"


def execute():
	create_custom_fields(
		{
			"Item": [
				{
					"fieldname": "ill_cable_custom_wire_item",
					"fieldtype": "Link",
					"options": "Item",
					"label": "Custom Length Wire",
					"insert_after": "ill_cable_assembly_length_mm",
					"depends_on": SHOWN,
					"description": "Bulk wire cut to the requested length when a cut is not the fixed assembly length.",
				},
				{
					"fieldname": "ill_cable_custom_connector_item",
					"fieldtype": "Link",
					"options": "Item",
					"label": "Custom Length Connector",
					"insert_after": "ill_cable_custom_wire_item",
					"depends_on": SHOWN,
					"description": "Connector fitted to each custom-length cut (one per cut).",
				},
			]
		},
		update=True,
	)
