"""Portal save of a Pre-Assembled fixture: its Stock Variant's purchased Item becomes a schedule line.

docs/PRE_ASSEMBLED_LINEAR_FIXTURES_PDR_2026_12.md, WP5. Like a configured power supply
(``driver_configuration``) a Pre-Assembled fixture has no build of its own. The line is an
ACCESSORY line on the variant's Item, so quotes, orders, stock and pricing treat it like any
other SKU. It is marked with Product Type "Pre-Assembled Linear" and keeps its
``fixture_template`` and the validated configuration in ``variant_selections``, so it reopens in
the configurator and its spec submittal is filled from the template's generated sheet.
"""

import uuid

import frappe
from frappe.rate_limiter import rate_limit

from illumenate_lighting.illumenate_lighting.api.build_artifacts import atomic_build
from illumenate_lighting.illumenate_lighting.api.configuration_contract import (
	canonical_json,
	fingerprint,
	finite_number,
)
from illumenate_lighting.illumenate_lighting.portal.configuration import (
	RECEIPT,
	object_value,
	resolve_line,
	schedule_context,
)
from illumenate_lighting.illumenate_lighting.portal.configurator_access import require_configurator
from illumenate_lighting.illumenate_lighting.portal.line_fields import LINE_PRODUCT_FIELDS
from illumenate_lighting.illumenate_lighting.portal.stock_fixture_lines import (  # re-exported
	FAMILY,
	is_stock_fixture_line,
	line_description,
	stock_fixture_configuration,
)


def write_line(line, result):
	"""Write a fresh server validation onto a schedule line, replacing whatever product it had."""
	for field in LINE_PRODUCT_FIELDS:
		line.set(field, None)
	variant = result["variant"]
	line.manufacturer_type = "ACCESSORY"
	line.product_type = FAMILY
	line.configuration_status = "Configured"
	line.fixture_template = result["template_code"]
	line.accessory_item = variant["item"]
	line.accessory_item_name = line_description(result.get("template_name"), result.get("part_number"))
	line.accessory_product_type = frappe.db.get_value("Item", variant["item"], "item_group")
	line.variant_selections = canonical_json(
		{
			"product_category": FAMILY,
			"template": result["template_code"],
			"template_name": result.get("template_name"),
			"selections": result.get("selections") or {},
			"part_number": result.get("part_number"),
			"variant_name": variant.get("variant_name"),
			"variant_code": variant.get("variant_code"),
			"length_code": variant.get("length_code"),
			"length_label": variant.get("length_label"),
			"item_code": variant["item"],
		}
	)
	return line


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=20, seconds=60)
@atomic_build
def save(
	schedule_name,
	template,
	selections,
	idempotency_key,
	expected_modified,
	line_key=None,
	line_idx=None,
	metadata=None,
):
	from illumenate_lighting.illumenate_lighting.api.stock_fixture_configurator import STEPS, validate
	from illumenate_lighting.illumenate_lighting.portal.product_finder import sessions
	from illumenate_lighting.illumenate_lighting.portal.rollout import require_family

	# Catalog users, or an editor of this schedule configuring for it (FLOW-6).
	require_configurator(schedule_name)
	require_family(FAMILY)
	if not isinstance(idempotency_key, str) or not 8 <= len(idempotency_key) <= 128:
		frappe.throw("A save retry key is required")
	submitted = object_value(selections, "selections")
	clean = {
		step["name"]: submitted[step["name"]]
		for step in STEPS
		if submitted.get(step["name"]) not in (None, "")
	}
	metadata = object_value(metadata, "metadata")
	schedule = schedule_context(schedule_name, write=True, lock=True)
	key = fingerprint(
		{
			"actor": frappe.session.user,
			"schedule": schedule_name,
			"kind": "stock_fixture",
			"key": idempotency_key,
		}
	)
	digest = fingerprint(
		{
			"template": template,
			"selections": clean,
			"line_key": line_key,
			"line_idx": line_idx,
			"metadata": metadata,
			"modified": str(expected_modified),
		}
	)
	old = frappe.db.get_value(RECEIPT, {"request_key": key}, ["request_hash", "response_json"], as_dict=True)
	if old:
		if old.request_hash != digest:
			frappe.throw("This save key was used for different content")
		return {**sessions.decoded(old.response_json), "already_existed": True}
	if (
		str(schedule.modified) != str(expected_modified)
		or schedule.is_locked
		or schedule.status not in ("DRAFT", "READY")
	):
		frappe.throw("The schedule changed. Reload before saving this fixture.")
	from illumenate_lighting.illumenate_lighting.portal_listing import require_template_visible

	# Internal Only and Draft templates are not offered to dealers.
	if isinstance(template, str) and template and frappe.db.exists("ilL-Fixture-Template", template):
		require_template_visible("ilL-Fixture-Template", template)
	result = validate(None, clean, template)
	if not result.get("success") or not (result.get("variant") or {}).get("item"):
		frappe.throw(result.get("error") or "This fixture has no orderable Item")
	from illumenate_lighting.illumenate_lighting.api.portal import orderable_item_problem

	problem = orderable_item_problem(result["variant"]["item"])
	if problem:
		frappe.throw(problem)
	line = resolve_line(schedule, line_key, line_idx)
	if line is None:
		line = schedule.append("lines", {"line_key": str(uuid.uuid4()), "qty": 1})
	write_line(line, result)
	for field in ("line_id", "location", "notes"):
		if field in metadata:
			value = str(metadata[field] or "").strip()
			if len(value) > (4000 if field == "notes" else 140):
				frappe.throw("Line metadata is too long")
			# A blank fixture type keeps the one the line already has.
			if value or field != "line_id":
				line.set(field, value)
	if not line.line_id:
		frappe.throw("Enter a fixture type")
	quantity = finite_number(metadata.get("qty", line.qty or 1), minimum=1, field="quantity")
	if not quantity.is_integer():
		frappe.throw("Enter a whole number of fixtures")
	line.qty = int(quantity)
	schedule.save(ignore_permissions=True)
	response = {
		"success": True,
		"schedule_name": schedule.name,
		"line_key": line.line_key,
		"modified": str(schedule.modified),
		"item_code": line.accessory_item,
	}
	receipt = frappe.get_doc(
		{
			"doctype": RECEIPT,
			"schedule": schedule.name,
			"actor": frappe.session.user,
			"request_key": key,
			"request_hash": digest,
			"response_json": canonical_json(response),
		}
	)
	receipt.flags.configuration_service_write = True
	receipt.insert(ignore_permissions=True)
	return response
