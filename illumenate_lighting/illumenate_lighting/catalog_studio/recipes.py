"""Recipes: saved sets of new records that start a product, a spec or a family (PDR R13).

A recipe of kind ``Records`` holds ``{"records": {doctype: [values]}, "external_links": {doctype:
[names]}}``. Its records are named with a code, a series and a product name (for example DEMO,
"Example Series" and "Example Series Universal Dimming Power Supply"). Running it for a new
product rewrites those everywhere in one pass, so every name and every link follows.
A recipe of kind ``Rows`` is a row generator saved from the Generate rows dialog
(``{"doctype", "axes", "fields"}``); the Studio runs those itself.

Everything except ``sync_builtin`` is pure, so the renaming is tested without a site.
"""

import json
import re
from pathlib import Path

from illumenate_lighting.illumenate_lighting.catalog_authoring.catalog import identity, links
from illumenate_lighting.illumenate_lighting.catalog_studio import ops

DOCTYPE = "ilL-Catalog-Recipe"
KINDS = ("Records", "Rows", "Set", "Steps")
MAX_RECORDS = 500
# The starter library and minimal examples, loaded as built-in recipes. Rebuilt from
# tools/catalog_recipes (python -m tools.catalog_recipes.starters / .examples).
BUILTIN = Path(__file__).resolve().parent / "builtin"
STARTERS = BUILTIN / "starters.json"
EXAMPLES = BUILTIN / "examples.json"
LIBRARY = BUILTIN / "library.json"
# The recipe library's jobs (speed PDR, section 6), as the Recipes dialog groups them.
JOB_LABELS = {
	"New": "New products",
	"Extend": "Extend a family",
	"Sets": "Standard sets",
	"Website": "Website",
	"Components": "Components",
	"Maintenance": "Maintenance",
}
PRODUCT_LABELS = {
	"fixture": "Linear fixture",
	"tape": "LED tape",
	"neon": "LED neon",
	"led-sheet": "LED sheet",
	"extrusion-kit": "Extrusion kit",
	"driver": "Driver",
	"controller": "Controller",
}
_WORD = "A-Za-z0-9"
# Spec submittals come from Generate Spec and the configured spec sheets now, so recipes never make
# submittal mappings: a saved recipe that has them runs without them (speed PDR L1).
LEGACY_SUFFIX = "-Submittal-Mapping"


def is_legacy(doctype):
	return str(doctype or "").endswith(LEGACY_SUFFIX)


def _escape(text):
	return re.escape(text)


def renamer(source, values):
	"""A function renaming text written for ``source`` (its code, series, name and prefix) to ``values``.

	One pass, so a replacement is never renamed again, and the longest match wins. A code only
	matches where it is not part of a longer code (LX2 never matches inside LX20 or FLX2), in upper
	and lower case, so slugs follow. Ported from the Catalog Builder's ``starterRenamer``.
	"""
	series = (values.get("series") or "").strip()
	code = (values.get("code") or "").strip()
	name = (values.get("product_name") or "").strip() or default_name(source, series)
	rules = []

	def add(find, replace, after):
		if find and find != replace and not any(rule[0] == find for rule in rules):
			rules.append((find, replace, after))

	add(source.get("product_name"), name, f"(?![{_WORD}])")
	add(source.get("series"), series, f"(?![{_WORD}])")
	if source.get("prefix"):
		add(source["prefix"], series, f"(?![{_WORD}])")
	if source.get("code") and code:
		add(source["code"], code, "(?![0-9])")
		add(source["code"].lower(), code.lower(), "(?![0-9])")
	if not rules:
		return lambda text: text
	rules.sort(key=lambda rule: -len(rule[0]))
	pattern = re.compile("|".join(f"(?<![{_WORD}])({_escape(find)}){after}" for find, _, after in rules))

	def rename(text):
		return pattern.sub(lambda match: rules[match.lastindex - 1][1], text)

	return rename


def default_name(source, series):
	"""The product name when none is typed: the recipe's name under the new series."""
	base = source.get("product_name") or ""
	prefix = source.get("prefix")
	if prefix:
		base = re.sub(rf"^{_escape(prefix)}\s*", "", base)
	if source.get("series") and source["series"] in base:
		return base.replace(source["series"], series)
	return f"{series} {base}".strip()


def rewrite(value, rename):
	if isinstance(value, str):
		return rename(value)
	if isinstance(value, list):
		return [rewrite(item, rename) for item in value]
	if isinstance(value, dict):
		return {key: rewrite(item, rename) for key, item in value.items()}
	return value


def relink(doctype, row, schema, target, old, new):
	"""Point Link fields (and child rows) of ``row`` that hold ``old`` for ``target`` at ``new``."""
	result = dict(row)
	for field in schema["doctypes"].get(doctype, {}).get("fields", []):
		key, kind = field["fieldname"], field["fieldtype"]
		value = row.get(key)
		if kind in ops.TABLES and isinstance(value, list):
			result[key] = [
				relink(field["options"], child, schema, target, old, new)
				if isinstance(child, dict)
				else child
				for child in value
			]
		elif value == old and (
			(kind == "Link" and field.get("options") == target)
			or (kind == "Dynamic Link" and row.get(field.get("options")) == target)
		):
			result[key] = new
	return result


def _named_by_prompt(doctype, schema):
	autoname = schema["doctypes"][doctype].get("autoname") or ""
	return not autoname.startswith(("field:", "format:", "hash", "naming_series:", "autoincrement"))


def _clean(doctype, row, schema):
	"""The row's schema fields, as a create sends them; a typed name is kept where the name is typed."""
	values = ops.project(doctype, row, schema)
	if row.get("name") and _named_by_prompt(doctype, schema):
		values["name"] = row["name"]
	return values


def placeholders(body, source, exists):
	"""Existing records the recipe links to that this site does not have, such as EXISTING-96W-DRIVER.

	Names carrying the recipe's code are renamed with the product, so they are not placeholders.
	``exists(doctype, names)`` returns the set of names that exist. Returns [{doctype, name}].
	"""
	code = source.get("code") or ""
	renamed = (
		re.compile(rf"(?<![{_WORD}])({_escape(code)}|{_escape(code.lower())})(?![0-9])") if code else None
	)
	found = []
	for doctype, names in sorted((body.get("external_links") or {}).items()):
		names = [name for name in names if isinstance(name, str) and not (renamed and renamed.search(name))]
		have = exists(doctype, names) if names else set()
		found.extend({"doctype": doctype, "name": name} for name in names if name not in have)
	return found


def run(body, source, values, schema, exists, picks=None):
	"""The records a ``Records`` recipe makes for a new product.

	``source``: the code, series, product_name and prefix the recipe is written with. ``values``: the
	new code, series and product_name. ``picks``: {"doctype\\nname": existing name} for placeholders.
	Attribute records whose new name already exists on the site (the series, a finish) are left out,
	so links use the existing record. Returns {records: [{doctype, values}], reused, skipped, missing}.
	"""
	rename = renamer(source, values)
	records = rewrite(body.get("records") or {}, rename)
	picks = picks or {}
	skipped = []
	for doctype in list(records):
		if is_legacy(doctype):
			count = len(records.pop(doctype) or [])
			skipped.append(f"{doctype}: {count} rows left out; spec submittals come from Generate Spec now")
		elif doctype not in schema["doctypes"]:
			skipped.append(f"{doctype}: not a catalog DocType on this site")
			records.pop(doctype)
	for key, chosen in picks.items():
		target, _, old = key.partition("\n")
		new = rename(old)
		if not chosen or chosen == new:
			continue
		records = {
			doctype: [relink(doctype, row, schema, target, new, chosen) for row in rows]
			for doctype, rows in records.items()
		}
	reused, made = [], []
	for doctype, rows in records.items():
		named = [(row, identity(doctype, row, schema)) for row in rows if isinstance(row, dict)]
		have = (
			exists(doctype, [name for _, name in named if name])
			if doctype.startswith("ilL-Attribute-")
			else set()
		)
		for row, name in named:
			if name and name in have:
				reused.append({"doctype": doctype, "name": name})
				continue
			made.append({"doctype": doctype, "values": _clean(doctype, row, schema)})
	missing = placeholders(body, source, exists)
	missing = [row for row in missing if not picks.get(f"{row['doctype']}\n{row['name']}")]
	return {
		"records": made[:MAX_RECORDS],
		"reused": reused,
		"skipped": skipped,
		"missing": missing,
		"truncated": len(made) > MAX_RECORDS,
	}


def from_ops(operations, schema):
	"""A ``Records`` recipe body from a changeset's creates. Links to records it does not create
	become ``external_links``, so running the recipe on another site can report missing ones."""
	records, made = {}, set()
	for op in operations:
		if (
			op.get("op") != "create"
			or op.get("doctype") not in schema["doctypes"]
			or is_legacy(op["doctype"])
		):
			continue
		values = op.get("values") or {}
		records.setdefault(op["doctype"], []).append(values)
		if name := identity(op["doctype"], values, schema):
			made.add((op["doctype"], name))
	external = {}
	for doctype, rows in records.items():
		for row in rows:
			try:
				found = list(links(doctype, row, schema))
			except (AttributeError, TypeError):
				continue
			for target, value, _ in found:
				if target and (target, value) not in made:
					external.setdefault(target, set()).add(value)
	return {
		"records": records,
		"external_links": {doctype: sorted(names) for doctype, names in sorted(external.items())},
	}


def count(body):
	return sum(len(rows) for rows in (body.get("records") or {}).values() if isinstance(rows, list))


# Starters that copy one product as it is, and the library recipe that asks for your own values
# instead (speed PDR C7): their descriptions point to it.
SUCCESSORS = {
	"fixture-family": "New profile family (complete)",
	"fixture-packages": "LED packages for an existing profile",
	"extrusion-kit": "Extrusion kit for an existing fixture profile",
	"tape-static-white": "Static white tape family",
	"neon-static-white": "Static white neon family",
	"tape-tunable-white": "Tunable white tape family",
	"driver-family": "Power supply family",
	"controller-decoder": "Controller",
	"controller-wall": "Controller",
}


def _with_successor(item):
	description = item.get("description") or ""
	successor = SUCCESSORS.get(item.get("id"))
	if not successor:
		return description
	return f'{description} To choose your own options, CCTs and outputs, use "{successor}".'.strip()


def builtin_rows(starters, examples):
	"""Built-in recipe documents from the builder's starter library and minimal examples."""
	rows = []
	for item in starters or []:
		catalog = item.get("catalog") or {}
		if not isinstance(catalog.get("records"), dict):
			continue
		rows.append(
			{
				"source": f"library:{item['id']}",
				"recipe_name": item["label"],
				"description": _with_successor(item),
				"product_type": PRODUCT_LABELS.get(item.get("product_type"), item.get("product_type") or ""),
				"code": item.get("code") or "DEMO",
				"series": item.get("series") or catalog.get("series_name") or "",
				"product_name": item.get("name") or "",
				"prefix": "",
				"body": {
					"records": catalog["records"],
					"external_links": catalog.get("external_links") or {},
				},
			}
		)
	for product_type, catalog in sorted((examples or {}).items()):
		if not isinstance(catalog.get("records"), dict):
			continue
		label = PRODUCT_LABELS.get(product_type, product_type)
		rows.append(
			{
				"source": f"example:{product_type}",
				"recipe_name": f"Minimal {label.lower()} example",
				"description": "The smallest complete product: one of each record, with illustrative values.",
				"product_type": label,
				"code": "DEMO",
				"series": catalog.get("series_name") or "",
				"product_name": f"Example {label}",
				"prefix": "Example",
				"body": {
					"records": catalog["records"],
					"external_links": catalog.get("external_links") or {},
				},
			}
		)
	return rows


def library_rows(library):
	"""Built-in recipes of kind Steps from the recipe library (``tools/catalog_recipes/library``)."""
	return [
		{
			"source": f"library3:{item['id']}",
			"kind": "Steps",
			"recipe_name": item["label"],
			"description": item.get("description") or "",
			"product_type": JOB_LABELS.get(item.get("job"), item.get("job") or ""),
			"body": item["body"],
		}
		for item in library or []
		if isinstance(item.get("body"), dict)
	]


def sync_builtin():
	"""Create or refresh the built-in recipes. Run by a patch; safe to run again."""
	import frappe

	rows = []
	if STARTERS.exists() and EXAMPLES.exists():
		rows += builtin_rows(
			json.loads(STARTERS.read_text(encoding="utf8")), json.loads(EXAMPLES.read_text(encoding="utf8"))
		)
	if LIBRARY.exists():
		rows += library_rows(json.loads(LIBRARY.read_text(encoding="utf8")))
	for row in rows:
		body = row.pop("body")
		kind = row.pop("kind", "Records")
		name = frappe.db.get_value(DOCTYPE, {"source": row["source"], "builtin": 1})
		doc = frappe.get_doc(DOCTYPE, name) if name else frappe.new_doc(DOCTYPE)
		# A built-in recipe whose body changed in this release gets a new version (C6).
		if not name:
			doc.version = 1
		elif json.loads(doc.body or "{}") != body:
			doc.version = (frappe.utils.cint(doc.version) or 1) + 1
		doc.update({**row, "kind": kind, "builtin": 1, "shared": 1, "body": json.dumps(body, indent=1)})
		doc.flags.ignore_permissions = True
		doc.save()
	return len(rows)
