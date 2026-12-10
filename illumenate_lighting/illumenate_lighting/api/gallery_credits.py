"""Suggest gallery credit names, and their websites, from Customers and earlier galleries."""

import frappe
from frappe import _

from illumenate_lighting.illumenate_lighting.api.gallery_rules import https_website

GALLERY = "ilL-Webflow-Gallery"
CREDIT = "ilL-Child-Gallery-Credit"


def _require_gallery_editor():
	if not frappe.has_permission(GALLERY, "write"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)


def _customers(filters, fields, **kwargs) -> list:
	"""Customer rows the user may read; none for a gallery editor without Customer access."""
	if not frappe.has_permission("Customer", "read"):
		return []
	return frappe.get_list("Customer", filters={"disabled": 0, **filters}, fields=fields, **kwargs)


def _past_credits(filters, fields, limit) -> list:
	return frappe.get_all(
		CREDIT,
		filters={"parenttype": GALLERY, **filters},
		fields=fields,
		order_by="modified desc",
		limit=limit,
	)


@frappe.whitelist()
def credit_name_options(txt: str = "") -> list[dict]:
	"""Customers first, then names already credited on a gallery. A typed name is never stored as a Customer."""
	_require_gallery_editor()
	like = ["like", f"%{(txt or '').strip()}%"]
	found = [
		(row.customer_name, _("Customer"))
		for row in _customers(
			{"customer_name": like}, ["customer_name"], order_by="customer_name asc", limit=20
		)
	]
	found += [
		(row.credit_name, _("Used on another gallery"))
		for row in _past_credits({"credit_name": like}, ["credit_name"], 200)
	]
	options, seen = [], set()
	for name, source in found:
		key = (name or "").strip().casefold()
		if key and key not in seen:
			seen.add(key)
			options.append({"value": name, "label": name, "description": source})
	return options[:30]


@frappe.whitelist()
def credit_website(name: str = "") -> str:
	"""The https website of the Customer with this name, else the one last credited to it, else ""."""
	_require_gallery_editor()
	name = (name or "").strip()
	if not name:
		return ""
	for row in _customers({"customer_name": name}, ["website"], limit=5):
		if https_website(row.website):
			return https_website(row.website)
	for row in _past_credits({"credit_name": name, "website": ["is", "set"]}, ["website"], 5):
		if https_website(row.website):
			return https_website(row.website)
	return ""
