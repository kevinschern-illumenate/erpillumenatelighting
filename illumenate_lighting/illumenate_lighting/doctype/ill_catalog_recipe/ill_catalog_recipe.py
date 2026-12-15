"""A Catalog Studio recipe (PDR R13): new records to start a product from, a Generate rows pattern,
or a standard set of rows (speed PDR B, ``catalog_studio/sets.py``).

Owners see their own recipes; shared and built-in recipes are visible to every catalog publisher.
Only the owner (or a System Manager) changes or deletes a recipe, and only System Managers change a
built-in one. ``catalog_studio/recipes.py`` runs them.
"""

import json

import frappe
from frappe import _
from frappe.model.document import Document

DOCTYPE = "ilL-Catalog-Recipe"


class ilLCatalogRecipe(Document):
	def validate(self):
		try:
			body = json.loads(self.body or "{}")
		except ValueError:
			frappe.throw(_("The recipe body must be JSON"))
		if not isinstance(body, dict):
			frappe.throw(_("The recipe body must be a JSON object"))
		if self.kind == "Set":
			from illumenate_lighting.illumenate_lighting.catalog_studio import sets

			problems = sets.validate(body)
			if problems:
				frappe.throw("; ".join(problems))
			self.target_doctype = body["for"]
			self.record_count = len(body["rows"])
		elif self.kind == "Steps":
			from illumenate_lighting.illumenate_lighting.catalog_studio import steps

			problems = steps.validate(body)
			if problems:
				frappe.throw("; ".join(problems))
			self.target_doctype = steps.target_doctype(body)
			self.record_count = len(body["steps"])
		elif self.kind == "Rows":
			if not body.get("doctype") or not isinstance(body.get("axes"), list):
				frappe.throw(_("A Rows recipe needs a DocType and its axes"))
			self.target_doctype = body["doctype"]
			self.record_count = 0
		else:
			records = body.get("records")
			if not isinstance(records, dict):
				frappe.throw(_("A Records recipe needs records"))
			self.record_count = sum(len(rows) for rows in records.values() if isinstance(rows, list))
		if (
			self.builtin
			and not self.is_new()
			and not _manager(frappe.session.user)
			and not self.flags.ignore_permissions
		):
			frappe.throw(_("Built-in recipes can only be changed by a System Manager. Save a copy instead."))


def _manager(user):
	return user == "Administrator" or "System Manager" in frappe.get_roles(user)


def get_permission_query_conditions(user=None):
	user = user or frappe.session.user
	if user == "Guest":
		return "1=0"
	if _manager(user):
		return ""
	escaped = frappe.db.escape(user)
	return (
		f"(`tab{DOCTYPE}`.owner = {escaped} OR `tab{DOCTYPE}`.shared = 1 OR `tab{DOCTYPE}`.builtin = 1 "
		f"OR `tab{DOCTYPE}`.name IN (SELECT share_name FROM `tabDocShare` "
		f"WHERE share_doctype = '{DOCTYPE}' AND user = {escaped}))"
	)


def has_permission(doc, ptype=None, user=None, debug=False):
	user = user or frappe.session.user
	if user == "Guest":
		return False
	if _manager(user) or doc.is_new():
		return True
	if doc.owner == user and not doc.builtin:
		return True
	if ptype in ("write", "delete", "submit", "cancel", "share"):
		if doc.builtin:
			return False
		share = frappe.db.get_value(
			"DocShare", {"share_doctype": DOCTYPE, "share_name": doc.name, "user": user}, "write"
		)
		return bool(share) and ptype == "write"
	if doc.shared or doc.builtin or doc.owner == user:
		return True
	return bool(
		frappe.db.exists("DocShare", {"share_doctype": DOCTYPE, "share_name": doc.name, "user": user})
	)
