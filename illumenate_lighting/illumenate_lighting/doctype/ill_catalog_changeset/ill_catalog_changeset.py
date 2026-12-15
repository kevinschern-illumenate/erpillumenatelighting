"""A Catalog Studio changeset: the server-side draft of creates, updates and deactivations.

Owners see their own changesets and those shared with them; System Managers see all. The
Studio API saves operations through ``revision`` checks, and the engine records results with
``frappe.db.set_value`` (see catalog_studio/engine.py).
"""

import json

import frappe
from frappe import _
from frappe.model.document import Document

from illumenate_lighting.illumenate_lighting.catalog_studio import ops

DOCTYPE = "ilL-Catalog-Changeset"
LOCKED = ("Applied", "Reverted")
UNDELETABLE = ("Applying", *LOCKED)


class ilLCatalogChangeset(Document):
	def validate(self):
		operations = _ops(self.ops_json)
		counts = ops.counts(operations)
		self.op_count = len(operations)
		self.create_count = counts["create"]
		self.update_count = counts["update"]
		self.deactivate_count = counts["deactivate"]
		self.rename_count = counts["rename"]
		self.bulk_count = counts["update_where"]
		if not (self.title or "").strip():
			self.title = ops.suggest_title(operations)
		before = self.get_doc_before_save()
		if before and before.status in UNDELETABLE and not self.flags.from_studio_engine:
			if (before.ops_json or "") != (self.ops_json or ""):
				if before.status == "Applying":
					frappe.throw(_("This changeset is being applied. Wait for it to finish."))
				frappe.throw(_("An applied changeset can't be edited. Start a new changeset instead."))

	def on_trash(self):
		if self.status in LOCKED:
			frappe.throw(_("Applied changesets are the record of what changed and can't be deleted."))
		if self.status in UNDELETABLE:
			frappe.throw(_("This changeset is being applied. Wait for it to finish."))


def _ops(text):
	try:
		value = json.loads(text or "[]")
	except ValueError:
		return []
	if isinstance(value, dict):
		value = value.get("ops", [])
	return value if isinstance(value, list) else []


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
		f"(`tab{DOCTYPE}`.owner = {escaped} OR `tab{DOCTYPE}`.name IN "
		f"(SELECT share_name FROM `tabDocShare` WHERE share_doctype = '{DOCTYPE}' AND user = {escaped}))"
	)


def has_permission(doc, ptype=None, user=None, debug=False):
	user = user or frappe.session.user
	if user == "Guest":
		return False
	if _manager(user) or doc.owner == user or doc.is_new():
		return True
	if ptype == "delete":
		return False  # Sharing lets others read or edit a changeset, never delete it.
	share = frappe.db.get_value(
		"DocShare",
		{"share_doctype": DOCTYPE, "share_name": doc.name, "user": user},
		["read", "write"],
		as_dict=True,
	)
	if not share:
		return False
	return bool(share.write) if ptype in ("write", "submit", "cancel") else bool(share.read or share.write)
