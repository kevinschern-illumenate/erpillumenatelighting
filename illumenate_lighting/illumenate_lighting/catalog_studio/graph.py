"""Product families: Open family and Clone family (PDR R14, WP 2.2).

A family starts at a template or a Webflow Product. It holds every catalog record the root links to,
and every record *owned* by a record in the family: maps, offerings and submittal mappings owned by
a template, specs owned by their Item, Item variants owned by their template Item, and so on. A
record's owner is a template it links to, else a spec it links to, else the Item it describes
(``item`` or ``variant_of``). Shared masters (attributes, Item Groups, UOMs, Brands, Item Prices,
Webflow Categories) are never part of a family. These rules are the Catalog Builder's
``clone-model.js``, moved to the server so the browser no longer needs the whole catalog.

``Family`` is pure apart from the ``Site`` it reads through, so the rules are tested without a site.
"""

import re
from collections import deque

from illumenate_lighting.illumenate_lighting.catalog_authoring.catalog import links
from illumenate_lighting.illumenate_lighting.catalog_studio import ops

MASTERS = {"Item Group", "UOM", "Brand", "Item Attribute", "Item Price", "ilL-Webflow-Category"}
PRODUCT = "ilL-Webflow-Product"
DEFAULT_LIMIT = 300
TEXT = {"Data", "Small Text", "Text", "Long Text", "Text Editor"}
LINKS = {"Link", "Dynamic Link"}
# Cleared on every copy: Webflow identity and sync state, and back-links (api/product_clone.py).
COPY_CLEARS = {
	PRODUCT: (
		"webflow_item_id",
		"webflow_collection_slug",
		"last_synced_at",
		"sync_status",
		"sync_error_message",
		"sync_targets",
		"compatible_products",
	),
}
COPY_SETS = {PRODUCT: {"is_active": 0}}
TEMPLATE_SETS = {"product_status": "Draft"}


def is_template(doctype):
	return doctype.endswith("-Template")


def shared(doctype):
	return doctype in MASTERS or doctype.startswith("ilL-Attribute-")


def root_types(doctypes):
	return sorted({name for name in doctypes if is_template(name)} | ({PRODUCT} & set(doctypes)))


def owners(doctype, record, schema):
	"""[(doctype, name)] a record belongs to: templates it links, else specs, else its Item."""
	classes = ([], [], [])
	for field in schema["doctypes"].get(doctype, {}).get("fields", []):
		value = record.get(field["fieldname"])
		if field["fieldtype"] not in LINKS or value in (None, ""):
			continue
		target = field.get("options") if field["fieldtype"] == "Link" else record.get(field.get("options"))
		if not target:
			continue
		if is_template(target):
			classes[0].append((target, str(value)))
		elif target.startswith("ilL-Spec-"):
			classes[1].append((target, str(value)))
		elif target == "Item" and field["fieldname"] in ("item", "variant_of"):
			classes[2].append((target, str(value)))
	return next((found for found in classes if found), [])


def same_case(match, replace):
	"""Keep the case of what was matched: "ca01" → "ca02", "CA01" → "CA02"."""
	if match == match.lower() and match != match.upper():
		return replace.lower()
	if match == match.upper() and match != match.lower():
		return replace.upper()
	return replace


def rule_renamer(rules, match_case=False):
	"""A function applying rename rules [{find, replace}] in order (Clone family's rules)."""
	active = [
		(re.compile(re.escape(rule["find"]), 0 if match_case else re.IGNORECASE), rule.get("replace") or "")
		for rule in rules or []
		if isinstance(rule, dict) and rule.get("find")
	]

	def rename(text):
		for pattern, replace in active:
			text = pattern.sub(
				(lambda match, r=replace: r)
				if match_case
				else (lambda match, r=replace: same_case(match[0], r)),
				text,
			)
		return text

	return rename


class Family:
	"""Discover a family through ``site``, which provides:

	- ``schema(doctype)``: the authoring schema dict with that DocType (and its children) in it;
	- ``record(doctype, name)``: the projected record, or None if missing or unreadable;
	- ``owned(doctype, name)``: [(doctype, name)] of records linking to it that it may own;
	- ``exists(doctype, name)``: whether the record exists.
	"""

	def __init__(self, site, authorable, limit=DEFAULT_LIMIT):
		self.site = site
		self.authorable = set(authorable)
		self.limit = limit
		self._records = {}

	def record(self, doctype, name):
		key = (doctype, name)
		if key not in self._records:
			self._records[key] = self.site.record(doctype, name)
		return self._records[key]

	def member(self, doctype):
		return doctype in self.authorable and not shared(doctype)

	def walk(self, root, expand=lambda node: True, decide=None):
		"""Breadth first from ``root``. Returns (nodes, truncated); a node is
		{doctype, name, via, from, ...decision}. Only nodes ``expand`` accepts are followed."""
		nodes, queue, truncated, expanded = {}, deque(), False, 0

		def add(doctype, name, via, origin):
			key = (doctype, name)
			if key in nodes or not self.member(doctype):
				return
			node = {"doctype": doctype, "name": name, "via": via, "from": origin}
			if decide:
				node.update(decide(doctype, name, root))
			nodes[key] = node
			queue.append(node)

		add(root[0], root[1], "root", None)
		while queue:
			node = queue.popleft()
			record = self.record(node["doctype"], node["name"])
			node["missing"] = record is None
			if record is None or not expand(node):
				continue
			if expanded >= self.limit:
				truncated = True
				continue
			expanded += 1
			schema = self.site.schema(node["doctype"])
			origin = f"{node['doctype']} {node['name']}"
			for target, value, _path in links(node["doctype"], record, schema):
				if target:
					add(target, value, "link", origin)
			for doctype, name in self.site.owned(node["doctype"], node["name"]):
				add(doctype, name, "owned", origin)
		return list(nodes.values()), truncated

	# ------------------------------------------------------------ clone

	def plan(self, root, rename, rename_text=None, modes=None):
		"""Decide what Clone family does with each record: copy it under a new name, link to the
		original ('link'), or link to an existing record that already has the new name ('existing').

		``modes`` ({"doctype\\nname": mode}) overrides a record's default where allowed. A record is
		copied only when its name changes, since a copy keeping its name would collide.
		"""
		modes = modes or {}
		memo, resolving = {}, set()

		def decide(doctype, name, root_key):
			key = (doctype, name)
			if key in memo:
				return memo[key]
			if key in resolving:
				return {"new_name": name, "mode": "link", "modes": ["link"], "reason": "Circular name"}
			resolving.add(key)
			is_root = key == tuple(root_key)
			record = self.record(doctype, name)
			if record is None:
				result = {
					"new_name": name,
					"mode": "link",
					"modes": ["link"],
					"reason": "Not found or not readable",
				}
			else:
				schema = self.site.schema(doctype)
				new_name = self._new_name(
					doctype, name, record, schema, rename, rename_text, decide, root_key
				)
				if new_name == name:
					result = {
						"new_name": name,
						"mode": "link",
						"modes": ["link"],
						"reason": "Add a rename rule that changes this name"
						if is_root
						else "Name unchanged by the rules",
					}
				else:
					taken = self.site.exists(doctype, new_name)
					allowed = ["existing", "link"] if taken else ["copy", "link"]
					chosen = modes.get(f"{doctype}\n{name}")
					result = {
						"new_name": new_name,
						"mode": chosen if chosen in allowed else allowed[0],
						"modes": allowed,
						"reason": f"{new_name} already exists"
						if taken
						else "Family root"
						if is_root
						else "Renamed by the rules",
					}
			resolving.discard(key)
			memo[key] = result
			return result

		return self.walk(root, expand=lambda node: node["mode"] == "copy", decide=decide)

	def _new_name(self, doctype, name, record, schema, rename, rename_text, decide, root_key):
		meta = schema["doctypes"][doctype]
		fields = {field["fieldname"]: field for field in meta["fields"]}
		autoname = meta.get("autoname") or ""

		def linked(field, value):
			target = (
				field.get("options") if field["fieldtype"] == "Link" else record.get(field.get("options"))
			)
			if not target or value in (None, "") or not self.member(target):
				return str(value or "")
			decision = decide(target, str(value), root_key)
			return decision["new_name"] if decision["mode"] != "link" else str(value)

		if autoname.startswith("field:"):
			field = fields.get(autoname[6:])
			if field and field["fieldtype"] in LINKS:
				return linked(field, record.get(field["fieldname"]) or name)
			return rename(name)
		if autoname.startswith("format:"):

			def part(match):
				field = fields.get(match[1])
				value = record.get(match[1])
				if field and field["fieldtype"] in LINKS:
					return linked(field, value)
				text = str(value if value is not None else "")
				return rename_text(text) if rename_text and field and field["fieldtype"] in TEXT else text

			return re.sub(r"\{([^}]+)\}", part, autoname[7:])
		if autoname.startswith(("hash", "naming_series:", "autoincrement")):
			return name  # A new name is given on insert; such records are linked, not copied.
		return rename(name)

	def copies(self, nodes, rename_text=None):
		"""Create values for every copied node: new names, links between copies followed, Webflow
		identity cleared. Returns (records, cleared) where records is [{doctype, source, values}]."""
		new = {
			(node["doctype"], node["name"]): node["new_name"]
			for node in nodes
			if node.get("mode") in ("copy", "existing")
		}
		copied = [node for node in nodes if node.get("mode") == "copy"]
		products = {node["new_name"] for node in copied if node["doctype"] == PRODUCT}
		records, cleared = [], []
		for node in copied:
			doctype = node["doctype"]
			schema = self.site.schema(doctype)
			values = _strip_rows(doctype, dict(self.record(doctype, node["name"]) or {}), schema)
			autoname = schema["doctypes"][doctype].get("autoname") or ""
			naming = autoname[6:] if autoname.startswith("field:") else None
			if rename_text:
				values = _rename_text(doctype, values, schema, rename_text, skip=naming)
			values = _follow(doctype, values, schema, new)
			if naming:
				values[naming] = node["new_name"]
			elif not autoname.startswith("format:"):
				values["name"] = node["new_name"]
			for field in COPY_CLEARS.get(doctype, ()):
				values.pop(field, None)
			values.update(COPY_SETS.get(doctype, {}))
			if is_template(doctype) and any(
				f["fieldname"] == "product_status" for f in schema["doctypes"][doctype]["fields"]
			):
				values.update(TEMPLATE_SETS)
			# A copied template and its copied product would link each other: leave the template's
			# link empty, as Duplicate does; the product's own template link stays.
			if doctype != PRODUCT and values.get("webflow_product") in products:
				cleared.append(
					{"doctype": doctype, "name": node["new_name"], "product": values.pop("webflow_product")}
				)
			records.append({"doctype": doctype, "source": node["name"], "values": values})
		return records, cleared


def _strip_rows(doctype, values, schema):
	"""Child rows of a copy are new rows: drop their names."""
	for field in schema["doctypes"][doctype]["fields"]:
		rows = values.get(field["fieldname"])
		if field["fieldtype"] in ops.TABLES and isinstance(rows, list):
			values[field["fieldname"]] = [
				_strip_rows(field["options"], {k: v for k, v in row.items() if k != "name"}, schema)
				for row in rows
				if isinstance(row, dict)
			]
	return values


def _rename_text(doctype, values, schema, rename, skip=None):
	result = dict(values)
	for field in schema["doctypes"][doctype]["fields"]:
		key, value = field["fieldname"], values.get(field["fieldname"])
		if key == skip or value in (None, ""):
			continue
		if field["fieldtype"] in ops.TABLES and isinstance(value, list):
			result[key] = [_rename_text(field["options"], row, schema, rename) for row in value]
		elif field["fieldtype"] in TEXT and isinstance(value, str):
			result[key] = rename(value)
	return result


def _follow(doctype, values, schema, new):
	"""Point links at the copies' new names (and at existing records chosen instead)."""
	result = dict(values)
	for field in schema["doctypes"][doctype]["fields"]:
		key, value = field["fieldname"], values.get(field["fieldname"])
		if value in (None, ""):
			continue
		if field["fieldtype"] in ops.TABLES and isinstance(value, list):
			result[key] = [_follow(field["options"], row, schema, new) for row in value]
		elif field["fieldtype"] in LINKS:
			target = (
				field.get("options") if field["fieldtype"] == "Link" else values.get(field.get("options"))
			)
			if (target, str(value)) in new:
				result[key] = new[target, str(value)]
	return result


def summary(nodes):
	return [
		{
			key: node.get(key)
			for key in ("doctype", "name", "via", "from", "new_name", "mode", "modes", "reason", "missing")
			if key in node
		}
		for node in nodes
	]


class Site:
	"""The live site, as the user can read it."""

	def __init__(self, authorable):
		import frappe

		from illumenate_lighting.illumenate_lighting.catalog_studio import meta

		self.frappe = frappe
		self.meta = meta
		self.authorable = sorted(authorable)
		self._schema = {"doctypes": {}}
		self._sources = {}
		self._exists = {}

	def schema(self, doctype):
		if doctype not in self._schema["doctypes"]:
			self._schema["doctypes"].update(self.meta.schema([doctype])["doctypes"])
		return self._schema

	def record(self, doctype, name):
		frappe = self.frappe
		try:
			doc = frappe.get_doc(doctype, name)
			doc.check_permission("read")
			doc.apply_fieldlevel_read_permissions()
		except (frappe.DoesNotExistError, frappe.PermissionError):
			return None
		finally:
			frappe.local.message_log = []
		self._exists[doctype, name] = True
		return ops.project(doctype, doc.as_dict(), self.schema(doctype))

	def owned(self, doctype, name):
		frappe = self.frappe
		if doctype not in self._sources:
			candidates = [dt for dt in self.authorable if not shared(dt) and not is_template(dt)]
			self._sources[doctype] = [
				(parent, field)
				for parent, child, field, _label in self.meta.link_sources(
					doctype, candidates, frappe.get_meta
				)
				if child is None
			]
		found = []
		for parent, field in self._sources[doctype]:
			if not frappe.has_permission(parent, "read"):
				continue
			schema = self.schema(parent)
			fields = [
				f["fieldname"] for f in schema["doctypes"][parent]["fields"] if f["fieldtype"] == "Link"
			]
			dynamic = [f for f in schema["doctypes"][parent]["fields"] if f["fieldtype"] == "Dynamic Link"]
			wanted = sorted(
				{
					"name",
					*fields,
					*(f["fieldname"] for f in dynamic),
					*(f["options"] for f in dynamic if f.get("options")),
				}
			)
			for row in frappe.get_list(parent, filters={field: name}, fields=wanted, limit_page_length=500):
				if (doctype, name) in owners(parent, row, schema):
					found.append((parent, row["name"]))
		return found

	def exists(self, doctype, name):
		key = (doctype, name)
		if key not in self._exists:
			self._exists[key] = bool(self.frappe.db.exists(doctype, name))
		return self._exists[key]
