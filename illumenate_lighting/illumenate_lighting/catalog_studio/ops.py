"""Changeset operations: shape, merge, conflicts, validation and ordering. Pure: no Frappe import.

An operation is one of (PDR 7.2):

	{"id": "o1", "op": "create", "doctype": DT, "values": {...}}
	{"id": "o2", "op": "update", "doctype": DT, "name": N, "base_modified": "...",
	 "set": {field: new}, "base": {field: loaded},
	 "tables": {table: {"rows": [desired rows], "base": [loaded rows]}}}
	{"id": "o3", "op": "deactivate", "doctype": DT, "name": N, "base_modified": "..."}
	{"id": "o4", "op": "rename", "doctype": DT, "name": N, "new_name": M, "base_modified": "..."}
	{"id": "o5", "op": "update_where", "doctype": DT, "filters": [[field, operator, value]],
	 "set": {field: new}, "expected": 120}

A rename can share its record with one update or deactivation (they apply to the renamed record).
``update_where`` is expanded on the server into one update per matching record (``expand``); those
updates carry ``"where": "o5"`` and set their values whatever the record held (no conflict check).

Unlike the Catalog Builder, a changeset needs no product type and no template: any authorable
record can be created on its own, and existing records can be edited.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from ..api.authoring_contract import record_issues
from ..catalog_authoring.catalog import _record_errors, _variant_errors, identity, links, with_defaults
from . import item_rules

OPS = ("create", "update", "deactivate", "rename", "update_where")
TABLES = {"Table", "Table MultiSelect"}
MAX_OPS = 500  # operations in a run in the request (more run in the background, PDR R20)
MAX_SAVED = 5000  # operations a changeset can hold
MAX_WHERE = 5000  # records one update_where may change
WHERE_OPERATORS = ("=", "!=", "like", "not like", "in", "not in", ">", "<", ">=", "<=", "is")
VERSION = 1
ITEM = "Item"
ITEM_ATTRIBUTE = "Item Attribute"


class ShapeError(ValueError):
	"""The payload is not a list of well-formed operations. ``errors`` lists every problem."""

	def __init__(self, errors):
		super().__init__("\n".join(errors))
		self.errors = list(errors)


def finding(op_id, message, field="", level="error"):
	return {"op": op_id, "field": field, "message": message, "level": level}


# ---------------------------------------------------------------- shape


def parse(payload, limit=MAX_SAVED):
	"""Return the operations list, or raise ShapeError listing every problem found."""
	if isinstance(payload, str):
		try:
			payload = json.loads(payload or "[]")
		except ValueError as error:
			raise ShapeError(["Operations must be valid JSON"]) from error
	if isinstance(payload, dict):
		if payload.get("version", VERSION) != VERSION:
			raise ShapeError([f"Unsupported operations version {payload.get('version')!r}"])
		payload = payload.get("ops", [])
	if not isinstance(payload, list):
		raise ShapeError(["ops must be a list of operations"])
	if len(payload) > limit:
		raise ShapeError([f"Split the changeset: {len(payload)} operations, limit {limit}"])
	errors, ids, targets, new_names = [], set(), {}, {}
	for index, op in enumerate(payload):
		where = f"ops[{index}]"
		if not isinstance(op, dict):
			errors.append(f"{where}: expected an operation mapping")
			continue
		op_id = op.get("id")
		if not isinstance(op_id, str) or not op_id.strip():
			errors.append(f"{where}: id is required")
		elif op_id in ids:
			errors.append(f"{where}: duplicate id {op_id}")
		else:
			ids.add(op_id)
			where = op_id
		kind = op.get("op")
		if kind not in OPS:
			errors.append(f"{where}: op must be one of {', '.join(OPS)}")
			continue
		if not isinstance(op.get("doctype"), str) or not op["doctype"]:
			errors.append(f"{where}: doctype is required")
		if kind == "create":
			if not isinstance(op.get("values"), dict):
				errors.append(f"{where}: values must be a record mapping")
			continue
		if kind == "update_where":
			errors.extend(f"{where}: {problem}" for problem in where_problems(op))
			continue
		if not isinstance(op.get("name"), str) or not op["name"]:
			errors.append(f"{where}: name is required")
			continue
		key = (op.get("doctype"), op["name"], kind == "rename")
		if key in targets:
			errors.append(f"{where}: {key[0]} {key[1]} is also changed by {targets[key]}; combine them")
		targets[key] = where
		if op.get("base_modified") is not None and not isinstance(op["base_modified"], str):
			errors.append(f"{where}: base_modified must be text")
		if kind == "rename":
			new_name = op.get("new_name")
			if not isinstance(new_name, str) or not new_name.strip():
				errors.append(f"{where}: new_name is required")
			elif new_name != new_name.strip():
				errors.append(f"{where}: the new name can't start or end with a space")
			elif new_name == op["name"]:
				errors.append(f"{where}: the new name is the same as the old one")
			elif (op["doctype"], new_name) in new_names:
				errors.append(
					f"{where}: {new_name} is also the new name in {new_names[op['doctype'], new_name]}"
				)
			else:
				new_names[op["doctype"], new_name] = where
		elif kind == "update":
			changes, tables = op.get("set", {}), op.get("tables", {})
			if not isinstance(changes, dict) or not isinstance(op.get("base", {}), dict):
				errors.append(f"{where}: set and base must be field mappings")
			elif not isinstance(tables, dict) or any(
				not isinstance(table, dict) or not isinstance(table.get("rows"), list)
				for table in tables.values()
			):
				errors.append(f"{where}: tables must map table fields to {{rows: [...]}}")
			elif not changes and not tables:
				errors.append(f"{where}: an update must change at least one field")
	if errors:
		raise ShapeError(errors)
	return payload


def where_problems(op):
	"""Shape problems of an update_where operation (texts without the operation id)."""
	problems = []
	filters, changes = op.get("filters"), op.get("set")
	if not isinstance(filters, list) or not filters:
		problems.append("filters must be a non-empty list of [field, operator, value]")
	else:
		for index, row in enumerate(filters):
			if not isinstance(row, (list, tuple)) or len(row) != 3 or not isinstance(row[0], str):
				problems.append(f"filters[{index}] must be [field, operator, value]")
			elif row[1] not in WHERE_OPERATORS:
				problems.append(f"filters[{index}]: operator must be one of {', '.join(WHERE_OPERATORS)}")
			elif row[1] == "is" and row[2] not in ("set", "not set"):
				problems.append(f"filters[{index}]: 'is' takes set or not set")
			elif row[1] in ("in", "not in") and not (
				isinstance(row[2], list) and all(isinstance(value, (str, int, float)) for value in row[2])
			):
				problems.append(f"filters[{index}]: '{row[1]}' takes a list of values")
			elif row[1] not in ("in", "not in") and not isinstance(row[2], (str, int, float)):
				problems.append(f"filters[{index}]: the value must be text or a number")
	if not isinstance(changes, dict) or not changes:
		problems.append("set must name at least one field")
	elif any(isinstance(value, (list, dict)) for value in changes.values()):
		problems.append("set only takes plain values, not table rows")
	if op.get("expected") is not None and (
		not isinstance(op["expected"], int) or isinstance(op["expected"], bool) or op["expected"] < 0
	):
		problems.append("expected must be a count")
	return problems


def expand(op, names):
	"""One update per record an update_where matched."""
	return [
		{
			"id": f"{op['id']}:{name}",
			"op": "update",
			"doctype": op["doctype"],
			"name": name,
			"set": dict(op["set"]),
			"base": {},
			"where": op["id"],
		}
		for name in names
	]


def record_keys(ops):
	"""{(doctype, name)} of existing records the operations change (bulk updates excluded)."""
	return {
		(op["doctype"], op["name"])
		for op in ops
		if isinstance(op, dict) and op.get("op") in ("update", "deactivate", "rename") and op.get("name")
	}


# ---------------------------------------------------------------- records


def plain(value):
	"""A JSON-safe value, as the browser would send it back."""
	if isinstance(value, Decimal):
		return float(value)
	if isinstance(value, datetime):
		return value.isoformat(sep=" ")
	if isinstance(value, (date, time)):
		return value.isoformat()
	if isinstance(value, timedelta):
		return str(value)
	return value


def project(doctype, record, schema):
	"""Keep a record's schema fields (and child row names), as plain values. Empty values are dropped."""
	fields = {field["fieldname"]: field for field in schema["doctypes"][doctype]["fields"]}
	result = {}
	if record.get("name") and schema["doctypes"][doctype].get("istable"):
		result["name"] = record["name"]
	for key, value in record.items():
		field = fields.get(key)
		if not field or value in (None, "", []):
			continue
		if field["fieldtype"] in TABLES:
			if isinstance(value, list):
				result[key] = [
					project(field["options"], row if isinstance(row, dict) else dict(row), schema)
					for row in value
				]
		else:
			result[key] = plain(value)
	return result


def norm(value):
	"""Compare values the way a person would: empty is empty, 4 == 4.0, True == 1."""
	value = plain(value)
	if value in (None, "", []):
		return None
	if isinstance(value, bool):
		return int(value)
	if isinstance(value, (int, float)):
		return float(value) if math.isfinite(value) else value
	if isinstance(value, list):
		return [norm_row(row) if isinstance(row, dict) else norm(row) for row in value]
	return value


def is_default(field, value):
	"""True when ``value`` is blank or the value a new record of this field gets without it."""
	value = norm(value)
	if value is None:
		return True
	default = field.get("default")
	if field.get("fieldtype") in NUMBER_TYPES:
		try:
			return float(value) == float(default or 0)
		except (TypeError, ValueError):
			return False
	return default not in (None, "") and str(value) == str(default)


NUMBER_TYPES = {"Check", "Int", "Float", "Currency", "Percent"}


def norm_row(row):
	return {key: norm(value) for key, value in row.items() if norm(value) is not None}


def touched(op, schema=None):
	"""Top-level fields the operation writes."""
	if op["op"] in ("update", "update_where"):
		return set(op.get("set", {})) | set(op.get("tables", {}))
	if op["op"] == "deactivate" and schema is not None:
		field = deactivate_field(schema["doctypes"][op["doctype"]])
		return {field[0]} if field else set()
	return set()


def deactivate_field(doctype_schema):
	"""(fieldname, value) that takes a record out of use, or None (PDR 7.4.3)."""
	checks = {f["fieldname"] for f in doctype_schema["fields"] if f["fieldtype"] == "Check"}
	for fieldname, value in (("is_active", 0), ("disabled", 1), ("enabled", 0)):
		if fieldname in checks:
			return fieldname, value
	return None


def merged(op, current):
	"""The record as the operation would leave it. ``current`` is the projected live record."""
	record = {key: value for key, value in current.items()}
	for key, value in op.get("set", {}).items():
		if value in (None, "", []):
			record.pop(key, None)
		else:
			record[key] = value
	for key, table in op.get("tables", {}).items():
		rows = [row for row in table["rows"] if isinstance(row, dict)]
		if rows:
			record[key] = rows
		else:
			record.pop(key, None)
	return record


def conflicts(op, current, current_modified):
	"""{field: {base, theirs, mine}} for fields someone else changed differently since the load.

	When the record is unchanged since the load, or only other fields changed, there is no
	conflict and the operation applies on top of the newer record (an automatic merge).
	"""
	if op.get("where") or (op.get("base_modified") and str(current_modified) == str(op["base_modified"])):
		return {}
	found = {}
	base = op.get("base", {})
	for key, mine in op.get("set", {}).items():
		theirs = current.get(key)
		if key not in base:
			if norm(theirs) != norm(mine):
				found[key] = {"base": None, "theirs": plain(theirs), "mine": mine, "base_unknown": True}
			continue
		if norm(theirs) not in (norm(base[key]), norm(mine)):
			found[key] = {"base": base[key], "theirs": plain(theirs), "mine": mine}
	for key, table in op.get("tables", {}).items():
		theirs = current.get(key, [])
		if "base" not in table:
			if norm(theirs) != norm(table["rows"]):
				found[key] = {"base": None, "theirs": theirs, "mine": table["rows"], "base_unknown": True}
			continue
		if norm(theirs) not in (norm(table["base"]), norm(table["rows"])):
			found[key] = {"base": table["base"], "theirs": theirs, "mine": table["rows"]}
	return found


def unchanged(op, current):
	"""True when every field the update writes already has that value (nothing to save)."""
	return all(norm(current.get(key)) == norm(value) for key, value in op.get("set", {}).items()) and all(
		norm(current.get(key, [])) == norm(table["rows"]) for key, table in op.get("tables", {}).items()
	)


# ---------------------------------------------------------------- validation


def _split(text, op_id):
	"""'o1.allowed_options[0].finish: required' → ('allowed_options[0].finish', 'required')."""
	location, _, message = text.partition(": ")
	field = location[len(op_id) + 1 :] if location.startswith(op_id + ".") else ""
	return field, message or text


def _top(field):
	return field.split("[", 1)[0].split(".", 1)[0]


def _static(doctype, record, schema, op_id):
	"""(errors, warnings) as finding texts. Engineering checks only warn: by their own contract
	(api/authoring_contract.py) they block channel approval, not saving a draft record."""
	engineering = [f"{op_id}.{row['field']}: {row['message']}" for row in record_issues(doctype, record)]
	errors = _record_errors(doctype, record, schema, op_id)
	if any(error not in engineering for error in errors):
		# Type and required errors come first; engineering checks only run on a clean record.
		return [error for error in errors if error not in engineering], []
	return [error for error in errors if error not in engineering], engineering


def wanted_names(ops, schema, current):
	"""{DocType: names} to look up on the site: names of new records and every link they make."""
	wanted = defaultdict(set)
	for op in ops:
		meta = schema["doctypes"].get(op["doctype"])
		if not meta or meta.get("istable"):
			continue
		if op["op"] == "create":
			record = with_defaults(op["doctype"], op["values"], schema)
			if _record_errors(op["doctype"], record, schema, op["id"]):
				continue
			if name := identity(op["doctype"], record, schema):
				wanted[op["doctype"]].add(name)
			fields = None
		elif op["op"] == "rename":
			wanted[op["doctype"]].add(op["new_name"])
			continue
		elif op["op"] == "update" and (op["doctype"], op["name"]) in current:
			record = merged(op, current[op["doctype"], op["name"]]["record"])
			fields = touched(op)
		else:
			continue
		try:
			for target, value, path in links(op["doctype"], record, schema):
				if target and (fields is None or _top(path) in fields):
					wanted[target].add(value)
		except (AttributeError, TypeError):
			continue  # A malformed record is reported by validate().
	return wanted


def validate(ops, schema, current, existing, item_lookup=None):
	"""Findings for every operation, and the order to run the operations in.

	``current``: {(doctype, name): {"record": projected live record, "modified": str}} for updates
	and deactivations. ``existing``: {doctype: set(names)} on the site, from ``wanted_names``.
	``item_lookup``: an item_rules lookup for the site's Items and Item Attributes (optional).
	Returns (findings, order); ``order`` lists op ids and is only meaningful without errors.
	"""
	findings, creates, records, items, attributes, renamed = [], {}, {}, [], [], {}
	for op in ops:
		op_id, doctype = op["id"], op["doctype"]
		meta = schema["doctypes"].get(doctype)
		if not meta or meta.get("istable"):
			findings.append(finding(op_id, f"{doctype} is not a catalog DocType you can edit here"))
			continue
		fields = {field["fieldname"]: field for field in meta["fields"]}
		if op["op"] == "create":
			record = with_defaults(doctype, op["values"], schema)
			errors, warnings = _static(doctype, record, schema, op_id)
			findings.extend(
				finding(op_id, message, field) for field, message in (_split(e, op_id) for e in errors)
			)
			findings.extend(
				finding(op_id, message, field, "warning")
				for field, message in (_split(e, op_id) for e in warnings)
			)
			for key, value in op["values"].items():
				field = fields.get(key, {})
				# A blank or default value is what ERPNext gives the record anyway (Frappe resets fields
				# above the user's permission level on insert), so only a real choice is refused.
				if field.get("no_write_access") and not is_default(field, value):
					findings.append(finding(op_id, "You don't have permission to set this field", key))
			if errors:
				continue
			findings.extend(
				finding(op_id, message, field)
				for field, message in (_split(e, op_id) for e in _variant_errors(doctype, record, op_id))
			)
			name = identity(doctype, record, schema)
			autoname = meta.get("autoname", "")
			if not name and (autoname.startswith("field:") or autoname == "prompt"):
				naming = autoname[6:] if autoname.startswith("field:") else "name"
				findings.append(finding(op_id, "A record name is required", naming))
			elif name and (doctype, name) in creates:
				findings.append(finding(op_id, f"{name} is also created by {creates[doctype, name]}"))
			elif name and name in existing.get(doctype, ()):
				findings.append(
					finding(op_id, f"{doctype} {name} already exists in ERPNext; open it to edit it instead")
				)
			if name:
				creates[doctype, name] = op_id
			records[op_id] = (record, None)
		else:
			key = (doctype, op["name"])
			if key not in current:
				findings.append(
					finding(op_id, f"{doctype} {op['name']} no longer exists, or you can't read it")
				)
				continue
			if op["op"] == "rename":
				if not meta.get("allow_rename"):
					findings.append(finding(op_id, f"ERPNext doesn't allow renaming {doctype} records"))
				elif op["new_name"] in existing.get(doctype, ()):
					findings.append(finding(op_id, f"{doctype} {op['new_name']} already exists in ERPNext"))
				renamed[key] = (op["new_name"], op_id)
				continue
			live = current[key]["record"]
			if op["op"] == "deactivate":
				field = deactivate_field(meta)
				if not field:
					findings.append(finding(op_id, f"{doctype} has no Is Active, Disabled or Enabled field"))
				elif norm(live.get(field[0])) == norm(field[1]):
					findings.append(
						finding(op_id, "Already inactive; nothing to change", field[0], "warning")
					)
				continue
			writes = touched(op)
			for key_ in sorted(writes):
				field = fields.get(key_)
				if not field:
					findings.append(finding(op_id, "unknown field", key_))
				elif field.get("no_write_access"):
					findings.append(finding(op_id, "You don't have permission to change this field", key_))
				elif key_ in op.get("tables", {}) and field["fieldtype"] not in TABLES:
					findings.append(finding(op_id, "not a table field", key_))
				elif key_ in op.get("set", {}) and field["fieldtype"] in TABLES:
					findings.append(finding(op_id, "send table rows under tables", key_))
				elif field.get("read_only"):
					findings.append(
						finding(op_id, "Read-only field: ERPNext may set it again on save", key_, "warning")
					)
			record = merged(op, live)
			# Only problems in the fields this update writes: older records may not meet newer rules.
			errors, warnings = _static(doctype, with_defaults(doctype, record, schema), schema, op_id)
			for text, level in [(e, "error") for e in errors] + [(w, "warning") for w in warnings]:
				field, message = _split(text, op_id)
				if _top(field) in writes:
					findings.append(finding(op_id, message, field, level))
			for error in _variant_errors(doctype, record, op_id):
				field, message = _split(error, op_id)
				if _top(field) in writes:
					findings.append(finding(op_id, message, field))
			records[op_id] = (record, writes)
		if doctype == ITEM:
			items.append((op_id, records[op_id][0], records[op_id][1]))
		elif doctype == ITEM_ATTRIBUTE:
			attributes.append(records[op_id][0])

	for (doctype, _old), (new, op_id) in renamed.items():
		if (doctype, new) in creates:
			findings.append(finding(op_id, f"{new} is also created by {creates[doctype, new]}"))
	new_names = {(doctype, new) for (doctype, _old), (new, _id) in renamed.items()}

	dependencies = {}
	for op in ops:
		if op["id"] not in records:
			continue
		record, writes = records[op["id"]]
		dependencies[op["id"]] = set()
		try:
			found = list(links(op["doctype"], record, schema))
		except (AttributeError, TypeError):
			continue  # Reported as a type error above.
		for target, value, path in found:
			if writes is not None and _top(path) not in writes:
				continue
			if not target:
				findings.append(finding(op["id"], "Set the DocType this link points to", path))
			elif (target, value) in creates:
				if creates[target, value] != op["id"]:
					dependencies[op["id"]].add(creates[target, value])
			elif (target, value) in renamed:
				findings.append(
					finding(
						op["id"],
						f"{target} {value} is renamed to {renamed[target, value][0]} by this changeset: "
						"link to the new name",
						path,
					)
				)
			elif (target, value) in new_names:
				continue  # Renames run first.
			elif value not in existing.get(target, ()):
				findings.append(
					finding(
						op["id"],
						f"{target} {value} not found: add it to this changeset or pick an existing one",
						path,
					)
				)

	if item_lookup is not None and items:
		lookup = item_rules.ChangesetLookup(item_lookup, [record for _, record, _ in items], attributes)
		checked = [
			(op_id, record) for op_id, record, writes in items if writes is None or writes & item_rules.FIELDS
		]
		findings.extend(
			finding(op_id, message, field) for op_id, field, message in item_rules.findings(checked, lookup)
		)

	order, cycle = _order(ops, dependencies)
	if cycle:
		findings.append(
			finding(
				cycle[0],
				"Circular links between new records: "
				+ ", ".join(cycle)
				+ ". Leave one optional link (such as a template's Webflow Product) empty, apply, then set it.",
			)
		)
	return findings, order


def _order(ops, dependencies):
	"""Renames, then creates and updates in dependency order, then deactivations.
	Returns (order, cycle ids)."""
	pending = {
		op["id"]: set(dependencies.get(op["id"], ()))
		for op in ops
		if op["op"] not in ("deactivate", "rename")
	}
	order = [op["id"] for op in ops if op["op"] == "rename"]
	while pending:
		ready = [op_id for op_id, deps in pending.items() if not deps & pending.keys()]
		if not ready:
			return order, sorted(pending)
		for op_id in ready:
			del pending[op_id]
		order.extend(ready)
	order.extend(op["id"] for op in ops if op["op"] == "deactivate")
	return order, []


def counts(ops):
	result = dict.fromkeys(OPS, 0)
	for op in ops:
		if isinstance(op, dict) and op.get("op") in result:
			result[op["op"]] += 1
	return result


def link_targets(doctype, record, schema, writes=None):
	"""{(DocType, name)} the record links to; with ``writes``, only links in those fields."""
	found = set()
	try:
		for target, value, path in links(doctype, record, schema):
			if target and (writes is None or _top(path) in writes):
				found.add((target, value))
	except (AttributeError, TypeError):
		pass
	return found


def suggest_title(ops):
	"""A short title from what the changeset does: 'New ilL-Spec-Driver, 3 Item edits'."""
	groups = defaultdict(lambda: [0] * len(OPS))
	for op in ops:
		if isinstance(op, dict) and op.get("op") in OPS and op.get("doctype"):
			groups[op["doctype"]][OPS.index(op["op"])] += 1
	parts = []
	for doctype, (new, edits, off, renames, bulk) in sorted(groups.items(), key=lambda entry: -sum(entry[1])):
		short = doctype.removeprefix("ilL-")
		if new:
			parts.append(f"New {short}" if new == 1 else f"{new} new {short}")
		if edits:
			parts.append(f"{short} edit" if edits == 1 else f"{edits} {short} edits")
		if off:
			parts.append(f"Deactivate {short}" if off == 1 else f"Deactivate {off} {short}")
		if renames:
			parts.append(f"Rename {short}" if renames == 1 else f"Rename {renames} {short}")
		if bulk:
			parts.append(f"Set field on {short}")
	if not parts:
		return "Empty changeset"
	title = ", ".join(parts[:3]) + (f" +{len(parts) - 3} more" if len(parts) > 3 else "")
	return title[:140]
