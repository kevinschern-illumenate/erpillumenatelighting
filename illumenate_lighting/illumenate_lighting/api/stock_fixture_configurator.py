# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Pre-Assembled fixture configurator (docs/PRE_ASSEMBLED_LINEAR_FIXTURES_PDR_2026_12.md, WP5).

A Pre-Assembled ilL-Fixture-Template is a vendor-built fixture sold in set lengths. Like a power
supply (``driver_controller_configurator``) there is no length or manufacturing math: the
dealer's choices must match exactly one active Stock Variant row, and that row's purchased Item
is what goes on the schedule, the quote and the order. The linear configurator engine refuses
these templates (``configurator_engine.pre_assembled_refusal``).

Steps are the template's own (``template_preassembled.STEPS``): Environment, CCT, Lens, Output,
Mounting, Finish and Length, each offered only when the active variants differ in it. The
selections are keyed by the variant field (``cct``, ``output_level``, ``length_code`` ...).

Endpoints (guest-accessible for the public product page, like the power supply ones):
- get_stock_fixture_configurator_init
- get_stock_fixture_cascading_options
- validate_stock_fixture_configuration

Each takes the ilL-Fixture-Template as ``template``, or the Webflow ``product_slug``.
"""

from typing import Any

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit

from illumenate_lighting.illumenate_lighting import template_preassembled as preassembled
from illumenate_lighting.illumenate_lighting.portal.configurator_access import price_scoped
from illumenate_lighting.illumenate_lighting.portal_listing import product_template, template_scoped

TEMPLATE = "ilL-Fixture-Template"
PRODUCT = "ilL-Webflow-Product"
FAMILY = "Pre-Assembled Linear"

#: The configurator steps: the template's STEPS, keyed by the variant field they set.
STEPS = [
	{"step": step, "name": field, "option_type": option_type, "label": label, "depends_on": []}
	for step, option_type, label, field, _doctype in preassembled.STEPS
]
#: The variant field a selection key names (the keys are the fields themselves).
AXES = {step["name"]: step["name"] for step in STEPS}


def _template_argument(arguments):
	return arguments.get("template") or product_template("fixture_template")(arguments)


# =============================================================================
# PUBLIC API ENDPOINTS
# =============================================================================


@frappe.whitelist(allow_guest=True)
@rate_limit(limit=600, seconds=60)
@template_scoped(TEMPLATE, resolve=_template_argument)
@price_scoped
def get_stock_fixture_configurator_init(product_slug: str | None = None, template: str | None = None) -> dict:
	"""The steps and options of a Pre-Assembled fixture."""
	template_doc, product = resolve_template(product_slug, template)
	if not template_doc:
		return {"success": False, "error": _("Product not found or not configurable")}
	variants = orderable_variants(template_doc)
	default = preassembled.default_variant(variants)
	steps, options = [], {}
	for step, values in offered_steps(template_doc, variants, default):
		steps.append(
			{
				"step": step["step"],
				"name": step["name"],
				"option_type": step["option_type"],
				"label": step["label"],
				"required": True,
				"depends_on": step["depends_on"],
			}
		)
		options[step["name"]] = values
	from illumenate_lighting.illumenate_lighting.api.driver_controller_configurator import template_image

	return {
		"success": True,
		"product": {
			"slug": product.product_slug if product else "",
			"name": product.product_name if product else template_doc.template_name or template_doc.name,
			"product_type": FAMILY,
			"template_code": template_doc.name,
		},
		"template": {
			"code": template_doc.name,
			"name": template_doc.template_name,
			"series_code": template_doc.get("sku_series_code") or "",
			"image": template_image(template_doc),
			"spec_sheet": template_doc.get("spec_sheet") or "",
			"warranty": (
				_("{0} years").format(template_doc.warranty_years)
				if template_doc.get("warranty_years")
				else ""
			),
			"power_mode": template_doc.get("power_mode") or "",
		},
		"steps": steps,
		"options": options,
		"variant_count": len(variants),
		"part_number_prefix": part_number_prefix(template_doc),
	}


@frappe.whitelist(allow_guest=True)
@rate_limit(limit=600, seconds=60)
@template_scoped(TEMPLATE, resolve=_template_argument)
@price_scoped
def get_stock_fixture_cascading_options(
	product_slug: str | None = None,
	step_name: str | None = None,
	selections: str | None = None,
	template: str | None = None,
) -> dict:
	"""Narrow the remaining options to those some orderable variant still has."""
	try:
		chosen = coerce_selections(selections)
	except ValueError:
		return {"success": False, "error": _("Invalid selections JSON")}
	template_doc, _product = resolve_template(product_slug, template)
	if not template_doc:
		return {"success": False, "error": _("Product not found or not configurable")}
	variants = orderable_variants(template_doc)
	active = [step for step, _values in offered_steps(template_doc, variants)]
	candidates = matching_variants(variants, active, chosen, partial=True)
	updated, clear = {}, []
	for step, values in offered_steps(template_doc, variants):
		if step["name"] == step_name:
			continue
		reachable = {_normal(row.get(step["name"])) for row in candidates}
		updated[step["name"]] = [value for value in values if _normal(value["value"]) in reachable]
		current = chosen.get(step["name"])
		if current not in (None, "") and _normal(current) not in reachable:
			clear.append(step["name"])
	return {
		"success": True,
		"step_completed": step_name,
		"selections": chosen,
		"updated_options": updated,
		"clear_selections": clear,
		"matching_variant_count": len(candidates),
	}


@frappe.whitelist(allow_guest=True)
@rate_limit(limit=600, seconds=60)
@template_scoped(TEMPLATE, resolve=_template_argument)
@price_scoped
def validate_stock_fixture_configuration(
	product_slug: str | None = None, selections: str | None = None, template: str | None = None
) -> dict:
	"""Resolve a selection set to exactly one Stock Variant."""
	return validate(product_slug, selections, template)


# =============================================================================
# IMPLEMENTATION
# =============================================================================


def validate(product_slug: str | None, selections: Any, template: str | None = None) -> dict:
	"""The configuration's one variant, its part number, Item, figures, price and stock."""
	try:
		chosen = coerce_selections(selections)
	except ValueError:
		return {"success": False, "error": _("Invalid selections JSON")}
	template_doc, product = resolve_template(product_slug, template)
	if not template_doc:
		return {"success": False, "error": _("Product not found or not configurable")}
	variants = orderable_variants(template_doc)
	active = [step for step, _values in offered_steps(template_doc, variants)]
	missing = [step["label"] for step in active if chosen.get(step["name"]) in (None, "")]
	if missing:
		return {
			"success": False,
			"error": _("Please complete every step before continuing"),
			"missing_steps": missing,
		}
	# Only the offered steps count: a stale key from another template is ignored.
	clean = {step["name"]: chosen[step["name"]] for step in active}
	matches = matching_variants(variants, active, clean, partial=False)
	if not matches:
		return {
			"success": False,
			"error": _("No fixture matches that combination of options"),
			"selections": clean,
		}
	if len(matches) > 1:
		# The template refuses duplicate active variants on save; surfaced so bad data shows.
		return {
			"success": False,
			"error": _(
				"That combination of options matches more than one fixture. Please contact us so we "
				"can correct the product data."
			),
			"selections": clean,
		}
	variant = matches[0]
	item = variant.get("item")
	from illumenate_lighting.illumenate_lighting.api.driver_controller_configurator import _pricing, _stock

	return {
		"success": True,
		"product_slug": product.product_slug if product else "",
		"template_code": template_doc.name,
		"template_name": template_doc.template_name or template_doc.name,
		"selections": clean,
		"part_number": part_number(template_doc, variant),
		"variant": {
			"variant_name": variant.get("name"),
			"variant_code": variant.get("variant_code") or "",
			"item": item,
			"item_name": frappe.db.get_value("Item", item, "item_name") if item else "",
			"length_code": variant.get("length_code"),
			"length_label": (
				preassembled.length_label(preassembled._number(variant.get("nominal_length_in")))
				if preassembled._number(variant.get("nominal_length_in"))
				else variant.get("length_code")
			),
		},
		"specs": variant_specs(template_doc, variant),
		"pricing": _pricing(variant.get("msrp") or 0, 0.0),
		"stock": _stock(item),
	}


def configuration_for_item(item_code: str | None):
	"""The validated configuration of the active Stock Variant sold as ``item_code``, or None.

	A dealer who adds a Pre-Assembled fixture's Item from the Item Group picker gets the same line
	as one configured in the stock fixture configurator.
	"""
	if not item_code:
		return None
	row = frappe.db.get_value(
		"ilL-Child-Fixture-Stock-Variant",
		{"item": item_code, "parenttype": TEMPLATE, "is_active": 1},
		["parent", *AXES],
		as_dict=True,
	)
	if not isinstance(row, dict) or not row.get("parent"):
		return None
	result = validate(None, {key: row.get(key) for key in AXES if row.get(key)}, row["parent"])
	if not result.get("success") or (result.get("variant") or {}).get("item") != item_code:
		return None
	return result


def resolve_template(product_slug: str | None = None, template: str | None = None):
	"""The Pre-Assembled template a request configures and its Webflow product (None when
	addressed by template). (None, None) for anything that is not an active Pre-Assembled one."""
	product = None
	if not template:
		if not product_slug or not frappe.db.exists(PRODUCT, {"product_slug": product_slug}):
			return None, None
		product = frappe.get_doc(PRODUCT, {"product_slug": product_slug})
		if product.product_type != "Fixture Template" or not product.get("fixture_template"):
			return None, None
		template = product.fixture_template
	if not frappe.db.get_value(TEMPLATE, template, "is_active"):
		return None, None
	template_doc = frappe.get_doc(TEMPLATE, template)
	if not preassembled.is_pre_assembled(template_doc):
		return None, None
	return template_doc, product


def orderable_variants(template_doc):
	"""Active variants whose Item is set and enabled: what a dealer can order."""
	from illumenate_lighting.illumenate_lighting.api.item_availability import enabled_rows

	return [
		row for row in enabled_rows(preassembled.active_variants(template_doc), "item") if row.get("item")
	]


def code_of(doctype, name):
	from illumenate_lighting.illumenate_lighting.template_calculations import _attribute_code

	return _attribute_code(doctype, name)


def offered_steps(template_doc, variants, default=None):
	"""[(step, values)]: the steps whose value differs between orderable variants, with the
	values they offer. A step with one value (or none) is not asked: every variant has it."""
	levels = preassembled._levels(row.get("output_level") for row in variants)
	offered = []
	for entry, step in zip(preassembled.STEPS, STEPS, strict=True):
		if not any(row.get(step["name"]) for row in variants):
			continue
		values = preassembled.step_values(template_doc, variants, entry, code_of, levels, default)
		if len(values) > 1:
			offered.append((step, values))
	return offered


def _normal(value) -> str:
	"""A selection value as a comparable string ("" when unset; 48 and "48.0" are equal)."""
	if value in (None, ""):
		return ""
	text = str(value).strip()
	try:
		return f"{float(text):g}"
	except ValueError:
		return text


def matching_variants(variants, steps, selections, partial):
	"""The variants consistent with ``selections``: with ``partial`` an unselected step is
	ignored (cascading); without it every step must match (the one variant)."""
	matches = []
	for row in variants:
		for step in steps:
			selected = selections.get(step["name"])
			if selected in (None, "") and partial:
				continue
			if _normal(row.get(step["name"])) != _normal(selected):
				break
		else:
			matches.append(row)
	return matches


def coerce_selections(selections: Any) -> dict:
	from illumenate_lighting.illumenate_lighting.api.driver_controller_configurator import _coerce_selections

	return _coerce_selections(selections)


def part_number_prefix(template_doc) -> str:
	"""The SKU Series Code, which is the whole prefix: LIN- and the series (LIN-LNC-SW). LIN- marks
	a fixture a vendor pre-assembles in set lengths; ILL- is only for fixtures we assemble."""
	return template_doc.get("sku_series_code") or template_doc.name


def part_number(template_doc, variant) -> str:
	"""Our part number (D6): <SKU Series Code>-<Variant Code>, LIN-LNC-SW-20-30K-200-120V-SV-48. The vendor's stays on the Item."""
	return f"{part_number_prefix(template_doc)}-{variant.get('variant_code')}"


def variant_specs(template_doc, variant) -> list[dict]:
	"""The variant's headline figures as [{label, value}] for the summary card."""
	rows = []
	inches = preassembled._number(variant.get("nominal_length_in"))
	if inches:
		rows.append({"label": _("Length"), "value": preassembled.length_label(inches)})
	watts = preassembled._number(variant.get("fixture_watts"))
	if watts:
		rows.append({"label": _("Wattage"), "value": f"{watts:g} W"})
	lumens = preassembled._number(variant.get("delivered_lumens"))
	if lumens:
		rows.append({"label": _("Delivered lumens"), "value": f"{round(lumens):d} lm"})
	quantity = preassembled._number(variant.get("max_run_qty"))
	if quantity:
		rows.append({"label": _("Max run"), "value": _("{0} fixtures per feed").format(int(quantity))})
	elif preassembled._number(variant.get("max_run_ft")):
		rows.append(
			{"label": _("Max run"), "value": f"{preassembled._number(variant.get('max_run_ft')):g} ft"}
		)
	if template_doc.get("power_mode"):
		rows.append({"label": _("Power"), "value": template_doc.power_mode})
	return rows


def variant_by_name(template_doc, name):
	"""The template's Stock Variant row called ``name``, or None."""
	return next(
		(row for row in template_doc.get(preassembled.VARIANTS) or [] if row.get("name") == name), None
	)
