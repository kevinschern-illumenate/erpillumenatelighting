"""Standard sets (speed PDR B1, B2, B4): named lists of rows applied to many templates in one step.

A set is an ``ilL-Catalog-Recipe`` of kind ``Set``. Its body is one of two shapes:

``records``: rows of a relationship DocType bound to a target through one link field::

	{"shape": "records", "doctype": "ilL-Rel-Driver-Eligibility", "bind": "fixture_template",
	 "type_field": "template_type", "for": "ilL-Fixture-Template", "keys": ["driver_spec"],
	 "tokens": {"family": {"segment": 1}}, "rows": [{"driver_spec": "PS-UNIV-24V-30W", ...}]}

``table``: rows of one child table on the target itself::

        {
            "shape": "table",
            "doctype": "ilL-Fixture-Template",
            "table": "certifications",
            "for": "ilL-Fixture-Template",
            "keys": ["certification"],
            "rows": [...],
        }

Rows leave out the binding (and ``type_field``); the Studio adds them when it applies the set, and
skips rows whose ``keys`` the target already has. ``{family}`` in a value is filled from the target's
name: segment ``segment`` of the name split on "-" (``ILL-BN01-DW`` gives ``BN01``).

Seeding (B4) groups production rows by target, as the speed PDR's Appendix A did, and keeps the
most common groups as built-in sets for a person to name. Everything but ``seed`` and
``related_rows`` is pure, so it is tested without a site.
"""

import json
import re
from collections import defaultdict

SHAPES = ("records", "table")
TOKEN = "{family}"
IDENTITY = frozenset(
	{
		"name",
		"idx",
		"parent",
		"parentfield",
		"parenttype",
		"doctype",
		"owner",
		"creation",
		"modified",
		"modified_by",
		"docstatus",
	}
)
TEMPLATE = "ilL-Fixture-Template"

# What to seed from production (speed PDR 6.3). Submittal mappings are legacy and not seeded (L1).
SEEDS = (
	{
		"id": "driver-list",
		"label": "Driver list",
		"shape": "records",
		"doctype": "ilL-Rel-Driver-Eligibility",
		"bind": "fixture_template",
		"type_field": "template_type",
		"keys": ["driver_spec"],
		"fields": ["driver_spec", "is_allowed", "priority", "is_active"],
	},
	{
		"id": "endcap-pattern",
		"label": "Endcap pattern",
		"shape": "records",
		"doctype": "ilL-Rel-Endcap-Map",
		"bind": "fixture_template",
		"for": TEMPLATE,
		"keys": ["endcap_style", "endcap_color", "power_feed_type", "environment_rating"],
		"fields": [
			"endcap_style",
			"endcap_color",
			"power_feed_type",
			"environment_rating",
			"endcap_item",
			"is_default",
			"is_active",
		],
	},
	{
		"id": "mounting",
		"label": "Mounting",
		"shape": "records",
		"doctype": "ilL-Rel-Mounting-Accessory-Map",
		"bind": "fixture_template",
		"type_field": "template_type",
		"keys": ["mounting_method", "environment_rating", "accessory_item"],
		"fields": [
			"mounting_method",
			"environment_rating",
			"accessory_item",
			"qty_rule_type",
			"qty_rule_value",
			"min_qty",
			"rounding",
			"is_active",
		],
	},
	{
		"id": "certifications",
		"label": "Certifications",
		"shape": "table",
		"doctype": TEMPLATE,
		"table": "certifications",
		"child": "ilL-Child-Spec-Certification",
		"keys": ["certification"],
		"fields": ["certification", "badge_image"],
	},
	{
		"id": "feed-lengths",
		"label": "Feed lengths",
		"shape": "table",
		"doctype": TEMPLATE,
		"table": "feed_lengths",
		"child": "ilL-Child-Webflow-Feed-Length",
		"keys": ["code"],
		"fields": ["step", "label", "code", "display_order"],
	},
	{
		"id": "allowed-options",
		"label": "Allowed options",
		"shape": "table",
		"doctype": TEMPLATE,
		"table": "allowed_options",
		"child": "ilL-Child-Template-Allowed-Option",
		"keys": [
			"option_type",
			"finish",
			"lens_appearance",
			"mounting_method",
			"endcap_style",
			"power_feed_type",
			"environment_rating",
			"feed_direction",
		],
		"fields": [
			"option_type",
			"finish",
			"lens_appearance",
			"mounting_method",
			"endcap_style",
			"power_feed_type",
			"environment_rating",
			"feed_direction",
			"feed_position",
			"is_default",
			"is_active",
			"msrp_adder",
		],
	},
)


def _empty(value):
	return value is None or value == "" or value == []


def validate(body):
	"""Problems with a set body, as a list of messages (empty when it is fine)."""
	problems = []
	if not isinstance(body, dict):
		return ["A set must be a JSON object"]
	if body.get("shape") not in SHAPES:
		problems.append("A set's shape is records or table")
	if not body.get("doctype"):
		problems.append("A set needs a DocType")
	if body.get("shape") == "records" and not body.get("bind"):
		problems.append("A records set needs the link field that binds it")
	if body.get("shape") == "table" and not body.get("table"):
		problems.append("A table set needs the table field")
	if not body.get("for"):
		problems.append("A set needs the DocType it is applied to")
	rows = body.get("rows")
	if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) for row in rows):
		problems.append("A set needs at least one row")
	if not isinstance(body.get("keys", []), list):
		problems.append("A set's keys are a list of fields")
	return problems


# ---------------------------------------------------------------- seeding (B4)


def _segments(name):
	return str(name or "").split("-")


def family_segment(target, rows):
	"""The index of the target name segment that rows repeat (``BN01`` in ``EC-BN01-BK-NO``), or None."""
	hits = defaultdict(int)
	parts = _segments(target)
	for index, part in enumerate(parts):
		if len(part) < 3 or parts.count(part) > 1:
			continue
		pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(part)}(?![A-Za-z0-9])")
		for row in rows:
			for value in row.values():
				if isinstance(value, str) and pattern.search(value):
					hits[index] += 1
	if not hits:
		return None
	# The most repeated segment; on a tie, the later one (ILL-BN01-DW: BN01, not ILL).
	return max(hits, key=lambda index: (hits[index], index))


def tokenize(rows, target, segment):
	"""Rows with segment ``segment`` of ``target``'s name written as {family}."""
	if segment is None:
		return rows
	part = _segments(target)[segment]
	pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(part)}(?![A-Za-z0-9])")
	return [
		{key: pattern.sub(TOKEN, value) if isinstance(value, str) else value for key, value in row.items()}
		for row in rows
	]


def _row_key(row):
	return json.dumps(row, sort_keys=True, default=str)


def group(rows, seed, top=3, minimum=3):
	"""The most common sets of rows across targets: [{"for", "rows", "targets", "segment"}].

	``rows`` carry the seed's bind field (or ``parent`` for a table) and, for Dynamic Links, its
	type field. Retired targets (``zzz_``) are left out. A group needs ``minimum`` targets.
	"""
	bind = "parent" if seed["shape"] == "table" else seed["bind"]
	by_target = defaultdict(list)
	for row in rows:
		target = row.get(bind)
		if not target or str(target).lower().startswith("zzz"):
			continue
		for_doctype = row.get(seed.get("type_field") or "") or seed.get("for") or seed["doctype"]
		values = {field: row.get(field) for field in seed["fields"] if not _empty(row.get(field))}
		by_target[(for_doctype, target)].append(values)
	groups = {}
	for (for_doctype, target), values in sorted(by_target.items()):
		segment = family_segment(target, values)
		clean = sorted(tokenize(values, target, segment), key=_row_key)
		signature = (for_doctype, json.dumps(clean, sort_keys=True, default=str))
		entry = groups.setdefault(
			signature, {"for": for_doctype, "rows": clean, "targets": [], "segment": segment}
		)
		entry["targets"].append(target)
	ranked = sorted(
		(entry for entry in groups.values() if len(entry["targets"]) >= minimum),
		key=lambda entry: (-len(entry["targets"]), entry["for"], _row_key(entry["rows"])),
	)
	return ranked[:top]


def _summary(seed, rows):
	values = []
	for row in rows:
		shown = " ".join(str(row[key]) for key in seed["keys"] if not _empty(row.get(key)))
		if shown and shown not in values:
			values.append(shown)
	head = ", ".join(values[:3])
	return f"{head} +{len(values) - 3}" if len(values) > 3 else head


def seed_bodies(seed, rows, top=3, minimum=3):
	"""Recipe documents (without names) for the top groups of one seed."""
	documents = []
	for rank, entry in enumerate(group(rows, seed, top, minimum), start=1):
		body = {
			"shape": seed["shape"],
			"doctype": seed["doctype"],
			"for": entry["for"],
			"keys": list(seed["keys"]),
			"rows": entry["rows"],
			"seeded_from": len(entry["targets"]),
		}
		if seed["shape"] == "records":
			body["bind"] = seed["bind"]
			if seed.get("type_field"):
				body["type_field"] = seed["type_field"]
		else:
			body["table"] = seed["table"]
		if entry["segment"] is not None:
			body["tokens"] = {"family": {"segment": entry["segment"]}}
		examples = ", ".join(entry["targets"][:3])
		documents.append(
			{
				"source": f"seed:{seed['id']}:{rank}",
				"recipe_name": f"{seed['label']} {rank}: {_summary(seed, entry['rows'])}"[:140],
				"description": (
					f"Seeded from production: the {len(entry['rows'])} rows {len(entry['targets'])} "
					f"records share (for example {examples}). Rename it to say what it is."
				),
				"product_type": seed["label"],
				"body": body,
			}
		)
	return documents


def seed(top=3, minimum=3):
	"""Create the seeded built-in sets once. Run by a patch; a set already seeded is left alone, so
	names people gave them are kept."""
	import frappe

	from illumenate_lighting.illumenate_lighting.catalog_studio.recipes import DOCTYPE

	made = 0
	for spec in SEEDS:
		if spec["shape"] == "records":
			if not frappe.db.exists("DocType", spec["doctype"]):
				continue
			fields = [
				spec["bind"],
				*([spec["type_field"]] if spec.get("type_field") else []),
				*spec["fields"],
			]
			rows = frappe.get_all(spec["doctype"], fields=fields, limit_page_length=0)
		else:
			if not frappe.db.exists("DocType", spec["child"]):
				continue
			rows = frappe.get_all(
				spec["child"],
				filters={"parenttype": spec["doctype"], "parentfield": spec["table"]},
				fields=["parent", *spec["fields"]],
				order_by="parent asc, idx asc",
				limit_page_length=0,
			)
		for document in seed_bodies(spec, rows, top, minimum):
			if frappe.db.exists(DOCTYPE, {"source": document["source"], "builtin": 1}):
				continue
			body = document.pop("body")
			doc = frappe.new_doc(DOCTYPE)
			doc.update(
				{**document, "kind": "Set", "builtin": 1, "shared": 1, "body": json.dumps(body, indent=1)}
			)
			doc.flags.ignore_permissions = True
			doc.insert()
			made += 1
	return made


# ---------------------------------------------------------------- where sets come from (B2)


def sources(target, doctypes, get_meta):
	"""Relationship DocTypes whose records bind to ``target``: [{"doctype", "bind", "type_field"}].

	A plain Link to ``target`` binds; so does a Dynamic Link whose type field can be ``target``.
	"""
	found = []
	for doctype in doctypes:
		fields = get_meta(doctype).fields
		by_name = {df.fieldname: df for df in fields}
		for df in fields:
			if df.fieldtype == "Link" and df.options == target:
				found.append({"doctype": doctype, "bind": df.fieldname, "type_field": None})
			elif df.fieldtype == "Dynamic Link" and df.options in by_name:
				kind = by_name[df.options]
				choices = str(kind.options or "").split("\n") if kind.fieldtype == "Select" else []
				if target in choices:
					found.append({"doctype": doctype, "bind": df.fieldname, "type_field": df.options})
	return found
