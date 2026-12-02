"""Materials for one physical cable cut (leader, extra feed, jumper or end leader).

Most cables are bulk wire stocked by length. A cable Item stocked in pieces is a
fixed-length assembly (``ill_cable_assembly_length_mm``), such as a 24" DC jack
pigtail. When a cut is not that length, the assembly Item may name how a custom
length is built instead: its wire cut to the requested length
(``ill_cable_custom_wire_item``) plus one connector per cut
(``ill_cable_custom_connector_item``).
"""

import frappe

from illumenate_lighting.illumenate_lighting.api.configuration_contract import (
	cable_stock_quantity,
	fits_assembly,
	is_count_uom,
)

CABLE_ITEM_FIELDS = [
	"stock_uom",
	"disabled",
	"ill_cable_assembly_length_mm",
	"ill_cable_custom_wire_item",
	"ill_cable_custom_connector_item",
]


def _row(item_code, qty, uom):
	return {"item_code": item_code, "qty": qty, "uom": uom, "stock_uom": uom}


def cable_item(item_code):
	item = frappe.db.get_value("Item", item_code, CABLE_ITEM_FIELDS, as_dict=True) if item_code else None
	if not item or item.get("disabled"):
		raise ValueError("A physical cable Item is missing or disabled")
	return item


def _custom_build(item, length_mm):
	"""``(wire, connector)`` when this cut is built to length instead of the stocked assembly."""
	wire = item.get("ill_cable_custom_wire_item")
	if not wire or not is_count_uom(item.get("stock_uom")):
		return None
	if fits_assembly(length_mm, item.get("ill_cable_assembly_length_mm")):
		return None
	return wire, item.get("ill_cable_custom_connector_item")


def cable_rows(item_code, length_mm):
	"""Component rows for one cut of ``item_code`` at ``length_mm``."""
	item = cable_item(item_code)
	custom = _custom_build(item, length_mm)
	if not custom:
		qty = cable_stock_quantity(
			length_mm, "mm", item.stock_uom, assembly_length_mm=item.get("ill_cable_assembly_length_mm") or None
		)
		return [_row(item_code, qty, item.stock_uom)]
	wire_code, connector_code = custom
	wire = cable_item(wire_code)
	rows = [
		_row(
			wire_code,
			cable_stock_quantity(
				length_mm, "mm", wire.stock_uom, assembly_length_mm=wire.get("ill_cable_assembly_length_mm") or None
			),
			wire.stock_uom,
		)
	]
	if connector_code:
		connector = cable_item(connector_code)
		if not is_count_uom(connector.stock_uom):
			raise ValueError(f"Cable connector {connector_code} must be counted in pieces")
		rows.append(_row(connector_code, 1, connector.stock_uom))
	return rows


def cut_rows(cut):
	"""Component rows of a cable-manifest cut (one row unless built to a custom length)."""
	if cut.get("components"):
		return cut["components"]
	return [_row(cut["item_code"], cut["qty"], cut["stock_uom"])]


def leader_for_feed(tape_spec, feed_type, spec_leader_item, environment_rating=None):
	"""Leader cable Item for a tape/neon spec and the chosen power feed type.

	The ilL-Rel-Leader-Cable-Map row for ``(tape_spec, feed_type)`` wins. A spec
	with no map rows keeps its own ``leader_cable_item``. A spec mapped for other
	feeds but not this one is refused, so a DC jack order never ships a bare
	soldered lead.
	"""
	if not feed_type or not tape_spec:
		return spec_leader_item
	rows = frappe.get_all(
		"ilL-Rel-Leader-Cable-Map",
		filters={"tape_spec": tape_spec, "is_active": 1},
		fields=["leader_item", "power_feed_type", "environment_rating"],
	)
	rows = [
		row
		for row in rows
		if row.get("leader_item")
		and (not row.get("environment_rating") or not environment_rating or row.get("environment_rating") == environment_rating)
	]
	for row in rows:
		if row.get("power_feed_type") == feed_type:
			return row.get("leader_item")
	if rows:
		raise ValueError(f"No leader cable is mapped for power feed '{feed_type}' on '{tape_spec}'")
	return spec_leader_item


def jumper_item(leader_item):
	"""A jumper joins two segments with plain wire, never a connectorised leader assembly."""
	if not leader_item:
		return leader_item
	item = frappe.db.get_value("Item", leader_item, CABLE_ITEM_FIELDS, as_dict=True)
	if item and is_count_uom(item.get("stock_uom")) and item.get("ill_cable_custom_wire_item"):
		return item.ill_cable_custom_wire_item
	return leader_item
