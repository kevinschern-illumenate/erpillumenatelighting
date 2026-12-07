"""Create demand-scoped draft Work Orders from verified, pinned order builds."""

import html

import frappe

from illumenate_lighting.illumenate_lighting.api.build_artifacts import assert_bom, atomic_build
from illumenate_lighting.illumenate_lighting.api.configuration_contract import finite_number

SOURCES = (
	("ill_configured_group", "ilL-Configured-Group", "fixture_group_bom"),
	("ill_configured_fixture", "ilL-Configured-Fixture", "linear_build"),
	("ill_configured_tape_neon", "ilL-Configured-Tape-Neon", "tape_neon_build"),
	("ill_configured_led_sheet", "ilL-Configured-LED-Sheet", "led_sheet_bundle"),
)


def pinned_build(row):
	from importlib import import_module

	for field, doctype, module in SOURCES:
		if not row.get(field):
			continue
		doc = frappe.get_doc(doctype, row.get(field))
		if (
			doctype != "ilL-Configured-Group"
			and doc.get("build_schema_version") != 2
			and doc.get("engine_version") != "led-sheet-2"
		):
			return None  # Historical single fixtures retain their existing adapter.
		build = import_module("illumenate_lighting.illumenate_lighting.api." + module).snapshot(doc)
		bom = row.get("ill_bom") or row.get("bom_no")
		if doctype == "ilL-Configured-Fixture" and build.get("fulfillment"):
			from illumenate_lighting.illumenate_lighting.api.fixture_fulfillment import verify

			# Ships in pieces: the row orders the bundle; each light engine has the BOM.
			if row.item_code != doc.configured_item or bom:
				raise ValueError(
					f"Row {row.idx}: Item {row.item_code} must be the ship-in-pieces bundle {doc.configured_item} "
					f"of its pinned build {doc.name}, with no BOM on the row. Reconfigure the row or pick the build's own Item."
				)
			verify(doc, row.item_code)
			return doc, build
		if row.item_code != doc.configured_item or bom != doc.bom:
			raise ValueError(
				f"Row {row.idx}: Item {row.item_code} / BOM {bom} must match its pinned configured build "
				f"{doc.name} (Item {doc.configured_item} / BOM {doc.bom}). Reconfigure the row or pick "
				"the build's own Item."
			)
		assert_bom(row.item_code, build["components"], frappe.get_doc("BOM", doc.bom))
		return doc, build
	return None


def traveler(build):
	"""All dimensions and physical cable pieces remain visible after BOM aggregation."""
	parts = [
		"Pinned manufacturing instructions. Quantities below are for one complete build; multiply by Work Order quantity."
	]
	members = build.get("members") or [{"member_key": "Fixture", "build": build}]
	for member in members:
		value = member["build"]
		parts.append(member["member_key"])
		computed = value.get("computed") or value
		for segment in computed.get("segments") or computed.get("user_segments") or []:
			length = segment.get("manufacturable_length_mm") or segment.get(
				"manufacturable_overall_length_mm"
			)
			parts.append(
				f"Segment {segment.get('segment_index', '')}: manufactured length {length} mm; end {segment.get('end_type', '')}"
			)
		if value.get("panels_needed"):
			parts.append(
				f"Area {value.get('coverage_width_ft')} x {value.get('coverage_height_ft')} ft; {value['panels_needed']} panels"
			)
		for cable in value.get("cables", []):
			built = cable.get("components")
			detail = (
				f"build {cable.get('length_mm')} mm from " + " + ".join(
					f"{row['item_code']} x {round(row['qty'], 3)} {row['stock_uom']}" for row in built
				)
				if built
				else f"cut {cable.get('length_mm')} mm"
			)
			parts.append(
				f"{cable.get('role', 'Cable')} / segment {cable.get('segment', '')}: {cable.get('item_code', '')}; {detail}"
			)
		for group in value.get("groups", []):
			parts.append(
				f"Feed {group.get('group_number')}: {group.get('sheet_count')} panels; {group.get('group_watts')} W; one leader"
			)
	plan = build.get("power_plan") or (build.get("resolved_items") or {}).get("driver_plan") or {}
	parts.append(
		"External power required" if plan.get("status") == "excluded" else "Included power allocation"
	)
	for row in plan.get("allocations", []):
		parts.append(
			f"Circuit {row['run_key']}: {row['watts']} W -> supply {row['supply']} ({row['item_code']}), output {row['output']}"
		)
	return "<br>".join(html.escape(str(p)) for p in parts)


def _create_for_bundle(order, row, members):
	"""One Work Order per run of a group bundle line, each from that run's own pinned build."""
	from illumenate_lighting.illumenate_lighting.api.fixture_group_order import (
		MEMBER_SOURCES,
		member_snapshot,
	)

	qty = finite_number(row.qty, minimum=1, field="complete build quantity")
	if not qty.is_integer() or float(row.get("conversion_factor") or 1) != 1:
		raise ValueError("Configured builds require whole quantities in their stock UOM")
	if not members:
		raise ValueError("This group bundle has no configured runs to build; engineering review is required")
	existing = frappe.get_all(
		"Work Order",
		filters={"sales_order": order.name, "sales_order_item": row.name, "docstatus": ["<", 2]},
		fields=["name", "production_item", "bom_no", "qty", "status"],
	)
	expected_boms = {doc.configured_item: doc.bom for _doctype, doc, _per in members}
	if any(
		w.production_item not in expected_boms
		or w.bom_no != expected_boms[w.production_item]
		or w.status == "Stopped"
		for w in existing
	):
		raise ValueError(
			"Existing production differs or is stopped; Manufacturing must reconcile this order line"
		)
	meta = frappe.get_meta("Work Order")
	created, names = False, [w.name for w in existing]
	for doctype, doc, per_group in members:
		build = member_snapshot(doctype, doc)
		assert_bom(doc.configured_item, build["components"], frappe.get_doc("BOM", doc.bom))
		planned = sum(float(w.qty) for w in existing if w.production_item == doc.configured_item)
		remaining = qty * per_group - planned
		if remaining < 0:
			raise ValueError("Planned production exceeds this order line; Manufacturing must reconcile demand")
		if remaining == 0:
			continue
		data = {
			"doctype": "Work Order",
			"company": order.company,
			"production_item": doc.configured_item,
			"bom_no": doc.bom,
			"qty": remaining,
			"use_multi_level_bom": 0,
			"sales_order": order.name,
			"sales_order_item": row.name,
			"remarks": traveler(build),
		}
		# Optional links: ERPNext's bundle field and this app's build references.
		member_field = (
			"ill_configured_fixture"
			if doctype == "Light Engine"  # fixture_group_order.LIGHT_ENGINE
			else next(field for name, _m, field in MEMBER_SOURCES if name == doctype)
		)
		optional = {
			"product_bundle_item": row.item_code,
			"ill_configured_group": row.get("ill_configured_group"),
			member_field: doc.name,
		}
		data.update({field: value for field, value in optional.items() if meta.has_field(field)})
		work = frappe.get_doc(data)
		work.insert(ignore_permissions=True)
		names.append(work.name)
		created = True
	return {"success": True, "created": {"work_order": created}, "work_orders": names, "messages": []}


def _create_for_light_engines(order, row, doc, build):
	"""One Work Order per light engine of a ship-in-pieces line; the kit is picked from stock."""
	from illumenate_lighting.illumenate_lighting.api.fixture_fulfillment import light_engines, traveler_lines

	qty = finite_number(row.qty, minimum=1, field="complete build quantity")
	if not qty.is_integer() or float(row.get("conversion_factor") or 1) != 1:
		raise ValueError("Configured builds require whole quantities in their stock UOM")
	engines = light_engines(doc)
	existing = frappe.get_all(
		"Work Order",
		filters={"sales_order": order.name, "sales_order_item": row.name, "docstatus": ["<", 2]},
		fields=["name", "production_item", "bom_no", "qty", "status"],
	)
	expected = {code: bom for _engine, code, bom in engines}
	if any(
		w.production_item not in expected or w.bom_no != expected[w.production_item] or w.status == "Stopped"
		for w in existing
	):
		raise ValueError(
			"Existing production differs or is stopped; Manufacturing must reconcile this order line"
		)
	meta = frappe.get_meta("Work Order")
	created, names = False, [w.name for w in existing]
	kit_notes = traveler_lines(doc)
	for engine, code, bom in engines:
		planned = sum(float(w.qty) for w in existing if w.production_item == code)
		remaining = qty * engine["qty"] - planned
		if remaining < 0:
			raise ValueError("Planned production exceeds this order line; Manufacturing must reconcile demand")
		if remaining == 0:
			continue
		notes = [*traveler_lines(doc, engine), "Packed with this order line (from stock):", *kit_notes]
		data = {
			"doctype": "Work Order",
			"company": order.company,
			"production_item": code,
			"bom_no": bom,
			"qty": remaining,
			"use_multi_level_bom": 0,
			"sales_order": order.name,
			"sales_order_item": row.name,
			"remarks": traveler(build) + "<br>" + "<br>".join(html.escape(line) for line in notes),
		}
		optional = {"product_bundle_item": row.item_code, "ill_configured_fixture": doc.name}
		data.update({field: value for field, value in optional.items() if meta.has_field(field)})
		work = frappe.get_doc(data)
		work.insert(ignore_permissions=True)
		names.append(work.name)
		created = True
	return {"success": True, "created": {"work_order": created}, "work_orders": names, "messages": []}


@atomic_build
def create_for_line(order, row):
	"""Caller holds the Sales Order lock. Existing draft demand also counts as covered."""
	if row.get("ill_configured_group"):
		from illumenate_lighting.illumenate_lighting.api.fixture_group_order import bundle_members

		members = bundle_members(row.item_code)
		if members is not None:
			return _create_for_bundle(order, row, members)
	pinned = pinned_build(row)
	if pinned is None:
		return None
	doc, build = pinned
	if doc.doctype == "ilL-Configured-Fixture" and build.get("fulfillment"):
		return _create_for_light_engines(order, row, doc, build)
	qty = finite_number(row.qty, minimum=1, field="complete build quantity")
	if not qty.is_integer() or float(row.get("conversion_factor") or 1) != 1:
		raise ValueError("Configured builds require whole quantities in their stock UOM")
	existing = frappe.get_all(
		"Work Order",
		filters={"sales_order": order.name, "sales_order_item": row.name, "docstatus": ["<", 2]},
		fields=["name", "production_item", "bom_no", "qty", "status"],
	)
	if any(
		w.production_item != row.item_code or w.bom_no != doc.bom or w.status == "Stopped" for w in existing
	):
		raise ValueError(
			"Existing production differs or is stopped; Manufacturing must reconcile this order line"
		)
	remaining = qty - sum(float(w.qty) for w in existing)
	if remaining < 0:
		raise ValueError("Planned production exceeds this order line; Manufacturing must reconcile demand")
	if remaining == 0:
		return {
			"success": True,
			"created": {"work_order": False},
			"work_orders": [w.name for w in existing],
			"messages": [],
		}
	field = next(field for field, doctype, _ in SOURCES if doctype == doc.doctype)
	data = {
		"doctype": "Work Order",
		"company": order.company,
		"production_item": row.item_code,
		"bom_no": doc.bom,
		"qty": remaining,
		"use_multi_level_bom": 0,
		"sales_order": order.name,
		"sales_order_item": row.name,
		"remarks": traveler(build),
	}
	if frappe.get_meta("Work Order").has_field(field):
		data[field] = doc.name
	work = frappe.get_doc(data)
	work.insert(ignore_permissions=True)
	return {"success": True, "created": {"work_order": True}, "work_orders": [work.name], "messages": []}
