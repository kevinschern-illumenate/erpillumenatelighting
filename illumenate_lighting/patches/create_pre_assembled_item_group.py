"""The Item Group for Pre-Assembled (vendor-built) fixture Items: "Pre-Assembled Fixtures".

docs/PRE_ASSEMBLED_LINEAR_FIXTURES_PDR_2026_12.md (6.7, WP4). The Catalog Studio recipe files each
Stock Variant's purchased Item here. It sits beside "Linear Fixtures" (under "Products" on
production), and its name avoids "linear fixture", which the portal's add-line picker reads as
"show fixture templates" (``api.portal.get_product_types``). Inserted only when missing.
"""

import frappe

GROUP = "Pre-Assembled Fixtures"


def execute():
	ensure_item_group()


def ensure_item_group():
	if frappe.db.exists("Item Group", GROUP):
		return
	parent = next(
		(
			name
			for name in (
				frappe.db.get_value("Item Group", "Linear Fixtures", "parent_item_group"),
				"Products",
				"All Item Groups",
			)
			if name and frappe.db.exists("Item Group", name)
		),
		None,
	)
	if not parent:
		return
	frappe.get_doc(
		{"doctype": "Item Group", "item_group_name": GROUP, "parent_item_group": parent, "is_group": 0}
	).insert(ignore_permissions=True)
