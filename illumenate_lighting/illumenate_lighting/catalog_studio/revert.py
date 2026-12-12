"""Revert an applied changeset (PDR R18): the inverse operations, from the receipt's before-images.

Pure: no Frappe import. The engine records a before-image for every operation it applied
(engine._apply). Inverting them gives an ordinary changeset that is reviewed and applied like
any other:

- a created record is deactivated (D4: nothing is deleted). A DocType without an Is Active,
  Disabled or Enabled field can't be undone here, and a note says so;
- an update sets the fields and tables back to their before values;
- a deactivation sets the field back;
- a rename renames the record back.

Every inverse update carries the values the changeset wrote as its ``base`` and the record's
``modified`` right after the apply as ``base_modified``. A record that nobody changed since
reverts cleanly; one that a later changeset or a desk edit changed shows a conflict on exactly
the fields both touched.

Revert restores ERPNext records only: media files that were attached, website publishes and
emails sent are not undone.
"""

from __future__ import annotations

from . import ops

DATA_ONLY = (
	"Revert restores ERPNext records only. Attached media files, website publishes and emails sent "
	"since are not undone."
)


def _after(image, original):
	"""What the operation wrote: the after-image, or the original operation for older receipts."""
	if isinstance(image.get("after"), dict):
		return image["after"].get("values") or {}, image["after"].get("tables") or {}
	op = original.get(image.get("id")) or {}
	if op.get("op") == "update":
		return dict(op.get("set") or {}), {
			key: table.get("rows", []) for key, table in (op.get("tables") or {}).items()
		}
	return {}, {}


def _blank(value):
	return "" if value in (None, [], "") else value


def inverse(before, original_ops, schema):
	"""(operations, notes) that undo ``before`` (a receipt's before-images, in apply order).

	``original_ops``: the changeset's operations as applied (for receipts without after-images).
	``schema``: the live schema of the DocTypes involved (for deactivate fields).
	"""
	original = {op.get("id"): op for op in original_ops or [] if isinstance(op, dict)}
	operations, notes, seq = [], [], 0

	def add(op):
		nonlocal seq
		seq += 1
		operations.append({"id": f"r{seq}", **op})

	for image in before or []:
		if not isinstance(image, dict) or not image.get("doctype") or not image.get("name"):
			continue
		doctype, name, kind = image["doctype"], image["name"], image.get("op")
		meta = schema.get("doctypes", {}).get(doctype)
		if kind == "create":
			field = ops.deactivate_field(meta) if meta else None
			if not field:
				notes.append(
					f"{doctype} {name} was created by this changeset and has no Is Active, Disabled or "
					"Enabled field: delete it by hand if it should go"
				)
				continue
			add(
				{
					"op": "deactivate",
					"doctype": doctype,
					"name": name,
					**({"base_modified": image["modified_after"]} if image.get("modified_after") else {}),
				}
			)
		elif kind == "rename":
			if image.get("old_name"):
				add({"op": "rename", "doctype": doctype, "name": name, "new_name": image["old_name"]})
		elif kind in ("update", "deactivate"):
			values = image.get("values") or {}
			tables = image.get("tables") or {}
			if kind == "update":
				after_values, after_tables = _after(image, original)
			else:
				field = ops.deactivate_field(meta) if meta else None
				after_values = {field[0]: field[1]} if field else {}
				after_tables = {}
			op = {
				"op": "update",
				"doctype": doctype,
				"name": name,
				"set": {key: _blank(value) for key, value in values.items()},
				"base": {key: after_values.get(key) for key in values},
			}
			if image.get("modified_after"):
				op["base_modified"] = image["modified_after"]
			if tables:
				op["tables"] = {
					key: {"rows": list(rows or []), "base": list(after_tables.get(key) or [])}
					for key, rows in tables.items()
				}
			if op["set"] or op.get("tables"):
				add(op)
	return operations, notes


def summary(operations):
	"""{'deactivate': n, 'update': n, 'rename': n} for the revert dialog."""
	counts = ops.counts(operations)
	return {key: counts[key] for key in ("update", "deactivate", "rename")}
