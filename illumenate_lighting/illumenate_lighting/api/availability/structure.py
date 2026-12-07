# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Explode Quotation / Sales Order lines into component demand trees.

Order of truth for a node (PDR R4):

1. A Product Bundle explodes into its rows. That covers group bundles,
   ship-in-pieces bundles, KIT bundles and plain bundles.
2. A BOM explodes into its rows. The line's pinned BOM (``ill_bom``/``bom_no``) is
   used only when it is submitted, active and belongs to that Item; otherwise the
   Item's default BOM is used, with a warning.
3. A configured line with no BOM yet falls back to its configuration snapshot
   (``source="snapshot"``).
4. Anything else is a component.

A BOM row that has its own default BOM (e.g. black profile painted from silver)
stays a component. Its BOM is attached as ``make_from`` and is only used when the
component runs short.

Everything is loaded level by level in batches: one query each per level for Items,
bundles, BOM headers and BOM rows. The cost does not grow with the number of lines.
"""

from uuid import uuid4

import frappe

MAX_DEPTH = 4
KIT_FIELDS = ("ill_kit_key", "ill_kit_template", "ill_kit_qty")
CONFIGURED_LINKS = (
	("ill_configured_group", "group"),
	("ill_configured_fixture", "fixture"),
	("ill_configured_tape_neon", "tape"),
	("ill_configured_led_sheet", "sheet"),
)


def kit_stamp(key, template, kits):
	"""Row fields tying one extrusion kit's component rows together (PDR 5.6)."""
	return {
		"ill_kit_key": key or uuid4().hex[:10],
		"ill_kit_template": template,
		"ill_kit_qty": _num(kits) or 1.0,
	}


def _num(value):
	try:
		return float(value or 0)
	except (TypeError, ValueError):
		return 0.0


class Catalog:
	"""Items, bundles and BOMs needed to explode a document, loaded in batches."""

	def __init__(self):
		self.items = {}
		self.bundles = {}
		self.boms = {}
		self._bundle_checked = set()

	def load(self, codes, bom_names=()):
		"""Load ``codes`` and everything below them, level by level."""
		pending, wanted_boms = set(filter(None, codes)), set(filter(None, bom_names))
		for _level in range(MAX_DEPTH + 1):
			new = pending - set(self.items)
			if new:
				self._load_items(new)
			unchecked = pending - self._bundle_checked
			if unchecked:
				self._load_bundles(unchecked)
			for code in pending:
				meta = self.items.get(code)
				if meta and meta.get("default_bom"):
					wanted_boms.add(meta["default_bom"])
			missing_boms = wanted_boms - set(self.boms)
			if missing_boms:
				self._load_boms(missing_boms)
			wanted_boms = set()
			children = set()
			for code in pending:
				children.update(child for child, _qty in self.bundles.get(code, ()))
				meta = self.items.get(code) or {}
				bom = self.boms.get(meta.get("default_bom") or "")
				if bom:
					children.update(row["item_code"] for row in bom["rows"])
			for bom in self.boms.values():
				children.update(row["item_code"] for row in bom["rows"])
			pending = children - set(self.items)
			if not pending:
				break

	def _load_items(self, codes):
		for row in frappe.get_all(
			"Item",
			filters={"name": ["in", sorted(codes)]},
			fields=["name", "item_name", "is_stock_item", "default_bom", "stock_uom", "item_group"],
			limit_page_length=0,
		):
			self.items[row.name] = dict(row)
		for code in codes:
			self.items.setdefault(code, {"name": code, "missing": True})

	def _load_bundles(self, codes):
		self._bundle_checked.update(codes)
		parents = frappe.get_all(
			"Product Bundle",
			filters={"new_item_code": ["in", sorted(codes)], "disabled": 0},
			fields=["name", "new_item_code"],
			limit_page_length=0,
		)
		if not parents:
			return
		owner = {p.name: p.new_item_code for p in parents}
		for row in frappe.get_all(
			"Product Bundle Item",
			filters={"parent": ["in", list(owner)], "parenttype": "Product Bundle"},
			fields=["parent", "item_code", "qty"],
			order_by="idx asc",
			limit_page_length=0,
		):
			self.bundles.setdefault(owner[row.parent], []).append((row.item_code, _num(row.qty)))

	def _load_boms(self, names):
		heads = frappe.get_all(
			"BOM",
			filters={"name": ["in", sorted(names)]},
			fields=["name", "item", "quantity", "docstatus", "is_active"],
			limit_page_length=0,
		)
		for head in heads:
			self.boms[head.name] = {
				"name": head.name,
				"item": head.item,
				"quantity": _num(head.quantity) or 1.0,
				"usable": head.docstatus == 1 and bool(head.is_active),
				"rows": [],
			}
		for name in names:
			self.boms.setdefault(
				name, {"name": name, "item": None, "quantity": 1.0, "usable": False, "rows": []}
			)
		if heads:
			for row in frappe.get_all(
				"BOM Item",
				filters={"parent": ["in", [h.name for h in heads]], "parenttype": "BOM"},
				fields=["parent", "item_code", "item_name", "stock_qty", "stock_uom"],
				order_by="idx asc",
				limit_page_length=0,
			):
				self.boms[row.parent]["rows"].append(
					{
						"item_code": row.item_code,
						"item_name": row.item_name,
						"stock_qty": _num(row.stock_qty),
						"stock_uom": row.stock_uom,
					}
				)

	def stock(self, code):
		meta = self.items.get(code) or {}
		if meta.get("missing"):
			return True
		return bool(meta.get("is_stock_item"))

	def bom_for(self, code, pinned=None):
		"""(bom, source, warning) for ``code``: the pinned BOM when valid, else the default."""
		warning = None
		if pinned:
			bom = self.boms.get(pinned)
			if bom and bom["usable"] and bom["item"] == code:
				return bom, "pinned_bom", None
			if bom and bom["item"] and bom["item"] != code:
				warning = {"code": "pinned_bom_other_item", "bom": pinned, "bom_item": bom["item"]}
			else:
				warning = {"code": "pinned_bom_unusable", "bom": pinned}
		default = (self.items.get(code) or {}).get("default_bom")
		bom = self.boms.get(default or "")
		if bom and bom["usable"] and bom["item"] == code:
			return bom, "default_bom", warning
		return None, None, warning


def leaf(catalog, code, qty, uom=None, name=None, make_from=True, depth=0):
	meta = catalog.items.get(code) or {}
	node = {
		"item_code": code,
		"item_name": name or meta.get("item_name") or code,
		"qty": qty,
		"uom": uom or meta.get("stock_uom"),
		"stock": catalog.stock(code),
		"children": [],
		"make_from": None,
	}
	if make_from and depth < MAX_DEPTH:
		bom, _source, _warning = catalog.bom_for(code)
		if bom and bom["rows"]:
			node["make_from"] = [
				leaf(
					catalog,
					row["item_code"],
					row["stock_qty"] / bom["quantity"],
					row["stock_uom"],
					row["item_name"],
					make_from=False,
				)
				for row in bom["rows"]
				if row["item_code"] != code
			]
			node["make_from_bom"] = bom["name"]
			node["whole"] = (meta.get("stock_uom") or "").lower() in COUNT_UOMS
	return node


COUNT_UOMS = {"ea", "nos", "unit", "units", "pcs", "piece", "pieces", "each", "set", "kit", "box", "pair"}


def node_for(catalog, code, qty, pinned=None, depth=0, seen=frozenset(), warnings=None):
	"""Demand tree for ``qty`` of ``code``."""
	meta = catalog.items.get(code) or {}
	seen = seen | {code}
	base = {
		"item_code": code,
		"item_name": meta.get("item_name") or code,
		"qty": qty,
		"uom": meta.get("stock_uom"),
		"stock": catalog.stock(code),
		"make_from": None,
	}
	if depth < MAX_DEPTH and catalog.bundles.get(code):
		children = [
			node_for(catalog, child, qty * child_qty, None, depth + 1, seen, warnings)
			for child, child_qty in catalog.bundles[code]
			if child not in seen
		]
		return {**base, "children": children, "source": "bundle", "source_ref": code}
	bom, source, warning = catalog.bom_for(code, pinned)
	if warning and warnings is not None:
		warnings.append(warning)
	if bom and depth < MAX_DEPTH:
		children = [
			leaf(
				catalog,
				row["item_code"],
				qty * row["stock_qty"] / bom["quantity"],
				row["stock_uom"],
				row["item_name"],
				depth=depth + 1,
			)
			for row in bom["rows"]
			if row["item_code"] not in seen
		]
		return {**base, "children": children, "source": source, "source_ref": bom["name"]}
	return {**leaf(catalog, code, qty, make_from=False), "source": "plain"}


def snapshot_components(row):
	"""Per-unit components from a configured line's saved configuration, or None."""
	try:
		if (
			row.get("ill_configured_group")
			or row.get("ill_configured_tape_neon")
			or row.get("ill_configured_led_sheet")
		):
			from illumenate_lighting.illumenate_lighting.portal.group_display import stock_components

			parts = stock_components(
				frappe._dict(
					configured_group=row.get("ill_configured_group"),
					configured_tape_neon=row.get("ill_configured_tape_neon"),
					configured_led_sheet=row.get("ill_configured_led_sheet"),
				)
			)
		elif row.get("ill_configured_fixture"):
			from illumenate_lighting.illumenate_lighting.api.pricing_utils import fixture_components

			parts = fixture_components(
				frappe.get_doc("ilL-Configured-Fixture", row.get("ill_configured_fixture"))
			)
		else:
			return None
	except (frappe.DoesNotExistError, ValueError):
		# Missing or unsealed configuration: no estimate rather than a wrong one.
		return None
	return [(item_code, _num(qty), uom) for _role, item_code, qty, uom in parts or []] or None


def row_qty(row, doctype):
	"""Open demand of a document row in stock UOM (Sales Orders net off delivered)."""
	cf = _num(row.get("conversion_factor")) or 1.0
	qty = _num(row.get("stock_qty")) or _num(row.get("qty")) * cf
	if doctype == "Sales Order":
		qty -= _num(row.get("delivered_qty")) * cf
	return max(0.0, qty)


def kind_of(row, tree, catalog):
	for field, kind in CONFIGURED_LINKS:
		if row.get(field):
			return kind
	if tree.get("source") == "bundle":
		return "bundle"
	if tree.get("children"):
		return "bom"
	return "stock" if tree.get("stock") else "other"


def explode(doc, catalog=None):
	"""Lines for ``doc`` (Quotation or Sales Order) with their demand trees.

	Returns ``(lines, catalog)``. Each line is shaped for ``engine.allocate_line``,
	plus ``rows`` (the document row names it stands for) and ``delivery_date``. Pass a
	``catalog`` to share loaded Items, bundles and BOMs across documents.
	"""
	doctype = doc.doctype
	rows = [r for r in (doc.get("items") or []) if r.get("item_code")]
	catalog = catalog if catalog is not None else Catalog()
	pinned = [r.get("ill_bom") or r.get("bom_no") for r in rows]
	catalog.load([r.get("item_code") for r in rows], [p for p in pinned if p])

	lines, kits, snapshots = [], {}, []
	for row in rows:
		qty = row_qty(row, doctype)
		if qty <= 0:
			continue
		warnings = []
		tree = node_for(
			catalog, row.get("item_code"), qty, row.get("ill_bom") or row.get("bom_no"), warnings=warnings
		)
		line = {
			"key": row.get("name"),
			"rows": [row.get("name")],
			"idx": row.get("idx"),
			"item_code": row.get("item_code"),
			"item_name": row.get("item_name") or tree.get("item_name"),
			"qty": qty,
			"uom": tree.get("uom"),
			"delivery_date": row.get("delivery_date"),
			"label": row.get("ill_section_label") or None,
			"tree": tree,
			"warnings": warnings,
		}
		line["kind"] = kind_of(row, tree, catalog)
		if tree.get("source") == "plain" and line["kind"] in ("group", "fixture", "tape", "sheet"):
			snapshots.append((line, row))
		kit_key = row.get("ill_kit_key")
		if kit_key:
			kits.setdefault(kit_key, []).append((line, row))
			continue
		lines.append(line)

	_apply_snapshots(snapshots, catalog)
	for key, members in kits.items():
		lines.append(_kit_line(key, members))
	lines.sort(key=lambda line: line.get("idx") or 0)
	return lines, catalog


def _apply_snapshots(snapshots, catalog):
	"""Configured lines with no bundle or BOM yet are exploded from their configuration."""
	found = []
	for line, row in snapshots:
		parts = snapshot_components(row)
		if parts:
			found.append((line, parts))
	if not found:
		return
	catalog.load([item for _line, parts in found for item, _q, _u in parts])
	for line, parts in found:
		tree = line["tree"]
		tree["children"] = [leaf(catalog, item, line["qty"] * qty, uom) for item, qty, uom in parts]
		tree["source"] = "snapshot"
		tree["source_ref"] = None
		line["warnings"].append({"code": "estimated_from_configuration"})


def _kit_line(key, members):
	first_line, first_row = members[0]
	kits = _num(first_row.get("ill_kit_qty")) or 1.0
	template = first_row.get("ill_kit_template")
	children = [line["tree"] for line, _row in members]
	return {
		"key": first_line["key"],
		"rows": [line["key"] for line, _row in members],
		"idx": min((line.get("idx") or 0) for line, _row in members),
		"item_code": template or key,
		"item_name": f"Kit: {template or key}",
		"qty": kits,
		"uom": "Kit",
		"delivery_date": first_line.get("delivery_date"),
		"label": first_line.get("label"),
		"kind": "kit",
		"tree": {
			"item_code": None,
			"item_name": f"Kit: {template or key}",
			"qty": kits,
			"stock": False,
			"children": children,
			"source": "kit",
			"source_ref": template,
		},
		"warnings": [w for line, _row in members for w in line["warnings"]],
	}
