# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Remove duplicate Related Products from ilL-Webflow-Product Compatible Products.

ilL-Webflow-Product now refuses a Compatible Products table that lists the same
related_product twice. This keeps the first row per related_product (lowest idx),
carries over is_calculated if any duplicate had it, deletes the rest, and renumbers idx.
Rows are changed directly in the database so the two-way compatibility sync is not run.
"""

import frappe

CHILD = "ilL-Child-Webflow-Compatibility"
PARENT = "ilL-Webflow-Product"


def execute():
	rows = frappe.get_all(
		CHILD,
		filters={"parenttype": PARENT, "parentfield": "compatible_products"},
		fields=["name", "parent", "related_product", "is_calculated", "idx"],
		order_by="parent asc, idx asc, creation asc",
	)

	seen = {}
	to_delete = []
	touched_parents = set()
	for row in rows:
		if not row.related_product:
			continue
		key = (row.parent, row.related_product)
		if key not in seen:
			seen[key] = row
			continue
		keeper = seen[key]
		if row.is_calculated and not keeper.is_calculated:
			frappe.db.set_value(CHILD, keeper.name, "is_calculated", 1, update_modified=False)
			keeper.is_calculated = 1
		to_delete.append(row.name)
		touched_parents.add(row.parent)

	for name in to_delete:
		frappe.db.delete(CHILD, {"name": name})

	for parent in touched_parents:
		remaining = frappe.get_all(
			CHILD,
			filters={"parent": parent, "parenttype": PARENT, "parentfield": "compatible_products"},
			pluck="name",
			order_by="idx asc, creation asc",
		)
		for i, name in enumerate(remaining, start=1):
			frappe.db.set_value(CHILD, name, "idx", i, update_modified=False)

	if to_delete:
		frappe.logger().info(
			f"dedupe_webflow_product_compatible_products: removed {len(to_delete)} duplicate rows "
			f"from {len(touched_parents)} products"
		)
