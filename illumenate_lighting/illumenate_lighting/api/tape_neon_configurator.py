# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""
LED Tape, COB Tape & LED Neon Configurator Engine API

Provides the configuration, validation, and part-number-building flow for:
  - LED Tape / COB Tape (standalone tape reels; COB Tape configures exactly like LED Tape)
  - LED Neon (silicone neon extrusion products with endcaps and segments)

Both product types follow a similar step-by-step selection process to build a
configured part number and calculate a manufacturable length based on the
tape's cut increment (or free cutting flag).

LED Tape flow:
  Environment → CCT → Output → Feed Type → Lead Length (in)
  → Tape Length (in / ft / ft+in) → Calculate ▸ Part Number + Mfg Length
  → Optional Mounting Accessory selection (post-config)

LED Neon flow (multi-segment):
  CCT → Output → Finish
  Per-segment: IP type → Start Feed Direction → Start Lead Length
               → Fixture Length → End Feed Direction → End Feed (jumper) Length
  → Optional Mounting Accessory selection (post-config)

When added to a schedule and converted to a Sales Order, LED Tape produces
two SO lines: leader cable (qty = lead length) and tape item (qty = mfg length).
LED Neon produces similar lines per segment.  If a mounting accessory is
selected, an additional SO line is added for the accessory.
"""

import json
import math
import traceback
from typing import Any, Optional

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import flt, now

from illumenate_lighting.illumenate_lighting.api.build_artifacts import atomic_build
from illumenate_lighting.illumenate_lighting.api.configuration_contract import (
    LED_NEON,
    LED_TAPE,
    TAPE_NEON_CATEGORIES,
    canonical_json,
    dealer_length_mm,
    display_length,
    fingerprint,
    is_tape_category,
    optional_positive,
    parse_bool,
    spec_categories_for,
    whole_increments,
)
from illumenate_lighting.illumenate_lighting.api.item_availability import enabled_rows, enabled_tape_specs
from illumenate_lighting.illumenate_lighting.api.unit_conversion import (
    inches_to_mm,
    mm_to_inches,
)
from illumenate_lighting.illumenate_lighting.portal.configurator_access import price_scoped
from illumenate_lighting.illumenate_lighting.portal.errors import failure
from illumenate_lighting.illumenate_lighting.portal_listing import template_scoped

# ═══════════════════════════════════════════════════════════════════════
# CONSTANTS
# ═══════════════════════════════════════════════════════════════════════
MM_PER_INCH = 25.4
MM_PER_FOOT = 304.8
INCHES_PER_FOOT = 12
MAX_WATTS_PER_RUN = 85.0  # Power supply max watts per single tape run
MM_PER_METER = 1000.0

CONFIGURED_TAPE_NEON_DOCTYPE = "ilL-Configured-Tape-Neon"


# ═══════════════════════════════════════════════════════════════════════
# CONFIGURED RECORD PROVENANCE
# ═══════════════════════════════════════════════════════════════════════

def _register_tape_neon_handoff(configured_name):
    """Tie a configured record produced by validation to the current session
    so the later save-to-schedule call can prove provenance."""
    if not configured_name:
        return
    from illumenate_lighting.illumenate_lighting.portal.access import (
        register_configured_record_handoff,
    )
    register_configured_record_handoff(CONFIGURED_TAPE_NEON_DOCTYPE, configured_name)


def _configured_tape_neon_attach_error(configured_name):
    """Return an error dict when the client-supplied configured record may not
    be attached by this user, or ``None`` when it may."""
    if not configured_name:
        return None
    from illumenate_lighting.illumenate_lighting.portal.access import (
        can_attach_configured_record,
    )
    if not frappe.db.exists(CONFIGURED_TAPE_NEON_DOCTYPE, configured_name):
        return {"success": False, "error": "Configured record not found"}
    if not can_attach_configured_record(CONFIGURED_TAPE_NEON_DOCTYPE, configured_name):
        return {"success": False, "error": "Configured record not found"}
    return None


# ═══════════════════════════════════════════════════════════════════════
# PRICING HELPERS
# ═══════════════════════════════════════════════════════════════════════

def _compute_tape_neon_pricing(tape_item, leader_cable_item, length_mm, lead_length_inches=0):
	"""
	Compute MSRP pricing for a tape/neon product using Standard Selling Item Prices.

	Looks up the tape item's Item Price, determines its stock_uom to convert
	*length_mm* to the correct pricing unit, and multiplies by the rate.
	Optionally adds leader cable pricing.

	Args:
		tape_item: Item code for the tape/neon product
		leader_cable_item: Item code for the leader cable (may be None)
		length_mm: Total manufacturable length in mm
		lead_length_inches: Total leader cable length in inches to price.
			The caller is responsible for including all leader cable length
			(e.g., if there are multiple runs, pass the combined lead length).

	Returns:
		dict with ``total_price_msrp`` (float). Components with no Item Price
		in the Standard Selling price list are silently treated as zero-cost.
	"""
	from illumenate_lighting.illumenate_lighting.api.tape_neon_pricing import selling_amount, stock_quantity

	total = selling_amount(tape_item, stock_quantity(tape_item, length_mm, "mm")) if length_mm else 0
	if lead_length_inches:
		total += selling_amount(leader_cable_item, stock_quantity(leader_cable_item, lead_length_inches))
	return {"total_price_msrp": round(total, 2)}


def _compute_template_tape_neon_pricing(
	template_name, selections, length_mm, lead_length_inches=0, is_neon=False
):
	"""
	Compute MSRP pricing for a tape/neon product using template-based pricing.

	Formula: total = base_price_msrp + (price_per_ft_msrp × length_ft) + option_adders + leader_cable_pricing

	Args:
		template_name: Name of the ilL-Tape-Neon-Template record
		selections: dict of configuration selections (cct, output_level, etc.)
		length_mm: Total manufacturable length in mm
		lead_length_inches: Total leader cable length in inches to price
		is_neon: True if LED Neon, False if LED Tape

	Returns:
		dict with ``total_price_msrp`` (float) and ``adder_breakdown`` (list of dicts)
	"""
	if not template_name:
		return {"total_price_msrp": 0, "adder_breakdown": []}

	# --- Fetch template pricing fields ---
	template_pricing = frappe.db.get_value(
		"ilL-Tape-Neon-Template",
		template_name,
		["base_price_msrp", "price_per_ft_msrp"],
		as_dict=True,
	)
	if not template_pricing:
		raise ValueError("Template selling prices are required")

	from illumenate_lighting.illumenate_lighting.api.configuration_contract import finite_number

	base_price = finite_number(template_pricing.get("base_price_msrp"), minimum=0, field="base price")
	price_per_ft = finite_number(template_pricing.get("price_per_ft_msrp"), minimum=0, field="price per foot")

	# --- Length-based pricing ---
	length_ft = float(length_mm) / MM_PER_FOOT if length_mm else 0.0
	length_adder = length_ft * price_per_ft

	adder_breakdown = [
		{"component": "base", "description": "Base price", "amount": round(base_price, 2)},
		{
			"component": "length",
			"description": f"Length adder ({length_mm:.0f}mm = {length_ft:.2f}ft × ${price_per_ft:.2f}/ft)",
			"amount": round(length_adder, 2),
		},
	]

	# --- Option Adders ---
	if is_neon:
		option_map = {
			"CCT": ("cct", selections.get("cct")),
			"Output Level": ("output_level", selections.get("output_level")),
			"Finish": ("finish", selections.get("finish")),
			"Power Feed Type": ("power_feed_type", selections.get("feed_type")),
		}
	else:
		option_map = {
			"Environment Rating": ("environment_rating", selections.get("environment_rating")),
			"CCT": ("cct", selections.get("cct")),
			"Output Level": ("output_level", selections.get("output_level")),
			"Power Feed Type": ("power_feed_type", selections.get("feed_type")),
		}

	total_option_adders = 0.0

	for option_type, (field_name, selected_value) in option_map.items():
		if not selected_value:
			continue

		rows = frappe.get_all(
			"ilL-Child-Tape-Neon-Allowed-Option",
			filters={
				"parent": template_name,
				"parenttype": "ilL-Tape-Neon-Template",
				"option_type": option_type,
				field_name: selected_value,
				"is_active": 1,
			},
			fields=["msrp_adder"],
			limit=1,
			ignore_permissions=True,
		)

		option_adder = finite_number(rows[0].msrp_adder or 0, field="option adder") if rows else 0.0
		total_option_adders += option_adder
		if option_adder != 0:
			adder_breakdown.append({
				"component": field_name,
				"description": f"{option_type} ({selected_value})",
				"amount": round(option_adder, 2),
			})

	# --- Leader cable pricing (same Item Price lookup as existing) ---
	leader_cable_msrp = 0.0
	if lead_length_inches:
		# Look up leader cable item from resolved items or template
		leader_cable_item = selections.get("_leader_cable_item")
		if leader_cable_item:
			from illumenate_lighting.illumenate_lighting.api.tape_neon_pricing import (
			    selling_amount,
			    stock_quantity,
			)

			leader_cable_msrp = selling_amount(leader_cable_item, stock_quantity(leader_cable_item, lead_length_inches))
			adder_breakdown.append({"component": "leader_cable", "description": "Leader cable",
				"amount": round(leader_cable_msrp, 2)})
		else:
			raise ValueError("A leader cable item is required for the selected cable length")

	from illumenate_lighting.illumenate_lighting.api.pricing_utils import sum_then_round

	total_msrp = base_price + length_adder + total_option_adders + leader_cable_msrp

	return {
		"total_price_msrp": sum_then_round(total_msrp),
		# Unrounded, so callers that add more parts still round only once (6.3).
		"total_price_msrp_exact": total_msrp,
		"adder_breakdown": adder_breakdown,
	}


# ═══════════════════════════════════════════════════════════════════════
# LED TAPE CONFIGURATOR
# ═══════════════════════════════════════════════════════════════════════

@frappe.whitelist()
@price_scoped
def get_tape_configurator_init(tape_spec_name: str = None) -> dict:
    """
    Initialise the LED Tape configurator.

    If *tape_spec_name* is given, pre-select that tape spec and narrow options.
    Otherwise return all active LED Tape specs and the union of their options .

    Returns everything the front-end needs to render the step UI:
      - Available tape specs (for a product selector)
      - Environment ratings, CCTs, output levels available across those tapes
      - PCB Mounting / PCB Finish options available across those tapes
      - Feed direction (always "End Feed" for tape)
      - Feed types (power feed type options)
    """
    filters = {"product_category": "LED Tape"}
    if tape_spec_name:
        filters["name"] = tape_spec_name

    tape_specs = frappe.get_all(
        "ilL-Spec-LED Tape",
        filters=filters,
        fields=[
            "name", "item", "led_package", "input_voltage",
            "watts_per_foot", "cut_increment_mm", "is_free_cutting",
            "pcb_mounting", "pcb_finish", "lumens_per_foot",
            "leader_cable_item", "voltage_drop_max_run_length_ft",
        ],
        order_by="name asc",
    )
    tape_specs = enabled_rows(tape_specs, "item")

    if not tape_specs:
        return {"success": False, "error": "No LED Tape specs found"}

    # Collect tape offering data linked to these specs
    spec_names = [s.name for s in tape_specs]
    tape_offerings = frappe.get_all(
        "ilL-Rel-Tape Offering",
        filters={"tape_spec": ["in", spec_names], "is_active": 1},
        fields=["name", "tape_spec", "cct", "cri", "sdcm", "led_package", "output_level"],
    )

    # Build option sets
    environment_ratings = _get_environment_ratings_for_tape_offerings(tape_offerings, spec_names)
    ccts = _collect_attribute_options(tape_offerings, "cct", "ilL-Attribute-CCT",
                                     ["name", "code", "kelvin", "description"])
    output_levels = _collect_attribute_options(tape_offerings, "output_level", "ilL-Attribute-Output Level",
                                              ["name", "value", "sku_code"])
    # Format output levels with lm/ft labels
    for ol in output_levels:
        if ol.get("numeric_value"):
            ol["label"] = f"{ol['numeric_value']} lm/ft"

    # Feed types
    feed_types = _get_feed_types()

    return {
        "success": True,
        "product_category": "LED Tape",
        "tape_specs": [
            {
                "name": s.name,
                "item": s.item,
                "led_package": s.led_package,
                "watts_per_foot": s.watts_per_foot,
                "cut_increment_mm": s.cut_increment_mm,
                "is_free_cutting": s.is_free_cutting,
                "pcb_mounting": s.pcb_mounting,
                "pcb_finish": s.pcb_finish,
                "leader_cable_item": s.leader_cable_item,
            }
            for s in tape_specs
        ],
        "options": {
            "environment_ratings": environment_ratings,
            "ccts": ccts,
            "output_levels": output_levels,
            "feed_types": feed_types,
        },
    }


@frappe.whitelist()
@price_scoped
def get_tape_cascading_options(
    environment_rating: str = None,
    cct: str = None,
    pcb_mounting: str = None,
    pcb_finish: str = None,
) -> dict:
    """
    Return filtered options for the LED Tape configurator based on prior selections.

    Cascading logic:
      - Environment → filters available CCTs & outputs from matching tape offerings
      - CCT → filters available outputs

    pcb_mounting and pcb_finish are accepted for backward compatibility but are
    no longer used by the configurator UI (mounting moved to post-config accessory step).
    """
    base_filters = {"product_category": "LED Tape"}
    spec_filters = dict(base_filters)
    if pcb_mounting:
        spec_filters["pcb_mounting"] = pcb_mounting
    if pcb_finish:
        spec_filters["pcb_finish"] = pcb_finish

    matching_specs = frappe.get_all(
        "ilL-Spec-LED Tape",
        filters=spec_filters,
        fields=["name", "item"],
    )
    matching_specs = enabled_rows(matching_specs, "item")
    spec_names = [s.name for s in matching_specs]
    if not spec_names:
        return {"success": True, "ccts": [], "output_levels": []}

    offering_filters = {"tape_spec": ["in", spec_names], "is_active": 1}
    tape_offerings = frappe.get_all(
        "ilL-Rel-Tape Offering",
        filters=offering_filters,
        fields=["name", "tape_spec", "cct", "output_level"],
    )

    # Filter offerings by environment if selected
    if environment_rating:
        # Environment rating filtering happens at the template/offering level
        # For standalone tape, we pass through all offerings for now
        # but filter ccts/outputs from matching ones
        pass

    # Filter by cct if selected
    filtered_offerings = tape_offerings
    if cct:
        filtered_offerings = [o for o in tape_offerings if o.cct == cct]

    ccts = _collect_attribute_options(tape_offerings, "cct", "ilL-Attribute-CCT",
                                     ["name", "code", "kelvin", "description"])
    output_levels = _collect_attribute_options(filtered_offerings, "output_level",
                                              "ilL-Attribute-Output Level",
                                              ["name", "value", "sku_code"])
    for ol in output_levels:
        if ol.get("numeric_value"):
            ol["label"] = f"{ol['numeric_value']} lm/ft"

    return {
        "success": True,
        "ccts": ccts,
        "output_levels": output_levels,
    }


@frappe.whitelist(methods=["POST"])
@price_scoped
@atomic_build
def validate_tape_configuration(
    selections: str,
    segments_json: str | None = None,
    _skip_record_creation: bool | str | None = False,
    parent_configured_tape_neon: str | None = None,
    include_power_supply: bool | str | None = True,
    dimming_protocol_code: str | None = None,
    variant_origin: str | None = None,
    tape_neon_template: str | None = None,
    override_max_run_ft: float | str | None = None,
    power_allocation: str | None = None,
    include_estimate: bool | str | None = None,
) -> dict:
    """
    Validate a complete LED Tape or COB Tape configuration and compute manufacturable length.

    The product category comes from *tape_neon_template* (LED Tape when no
    tape template is given); COB Tape configures exactly like LED Tape.

    Selections dict keys:
      - environment_rating     (str)
      - cct                    (str)
      - output_level           (str)
      - feed_direction         (str) – always "End Feed" for tape
      - feed_type              (str) – power feed type code
      - lead_length_inches     (float)
      - tape_length_value      (float) – the numeric value
      - tape_length_unit       (str) – "in", "ft", or "ft_in"
      - tape_length_feet       (float) – only when unit is ft_in
      - tape_length_inches     (float) – only when unit is ft_in

    Optional post-config mounting accessory keys:
      - mounting_accessory_item       (str) – accessory item code
      - mounting_accessory_qty        (int)
      - mounting_accessory_unit_msrp  (float)
      - mounting_accessory_total_msrp (float)

    Optional segments list (jumper-chained tape runs).  When supplied the flat
    `tape_length_*` keys on `selections` are ignored and each segment carries
    its own length + end configuration:
      - tape_length_value / tape_length_unit / tape_length_feet / tape_length_inches
      - start_feed_direction     (str) – first segment only; later segments
                                        inherit the prior segment's jumper
      - start_lead_length_inches (float)
      - end_type                 (str) – "Endcap" or "Jumper"
      - end_feed_direction       (str) – when end_type is "Jumper"
      - end_feed_length_inches   (float) – jumper cable length

    Returns:
      - is_valid
      - part_number
      - build_description
      - requested_length_mm
      - manufacturable_length_mm
      - resolved tape spec + tape offering + leader cable item
    """
    from illumenate_lighting.illumenate_lighting.portal.rollout import require_configuration
    product_category = _template_tape_category(tape_neon_template)
    require_configuration(product_category)
    logger = frappe.logger("tape_neon_configurator", allow_site=True)
    try:
        sel = json.loads(selections) if isinstance(selections, str) else selections
    except json.JSONDecodeError:
        return {"success": False, "is_valid": False, "error": "Invalid selections JSON"}

    try:
        segments = json.loads(segments_json) if isinstance(segments_json, str) else segments_json
    except json.JSONDecodeError:
        return {"success": False, "is_valid": False, "error": "Invalid segments JSON"}
    try:
        power_allocation = _power_allocation(sel, power_allocation)
    except ValueError as exc:
        return {"success": False, "is_valid": False, "error": str(exc)}

    # Normalise stringy booleans (Frappe sends HTTP query params as strings)
    include_power_supply = parse_bool(include_power_supply, default=True)
    _skip_record_creation = parse_bool(_skip_record_creation)

    ordering_mode = sel.get("ordering_mode") or "ASSEMBLED"
    if ordering_mode not in ("ASSEMBLED", "BULK_REEL"):
        frappe.throw("Choose assembled tape or a bulk reel")
    if ordering_mode == "BULK_REEL":
        from illumenate_lighting.illumenate_lighting.api.tape_reels import validate_request
        validate_request(sel, segments, tape_neon_template)

    # Normalise the optional max run length override (Frappe sends strings).
    # Fall back to a value embedded in the selections payload when present.
    if override_max_run_ft in (None, ""):
        override_max_run_ft = sel.get("override_max_run_ft")
    override_max_run_ft = optional_positive(override_max_run_ft, field="maximum run length")

    logger.info(f"validate_tape_configuration called with selections: {sel}")

    messages = []

    # ── Required fields ───────────────────────────────────────────────
    # Only CCT and Output Level are required to build a part number.
    # Length, feed_type, and lead_length_inches are now optional — the
    # part number gracefully falls back to an "xx" length placeholder and
    # omits the feed segment entirely when the user has not provided them.
    required_str = ["cct", "output_level"]
    missing = [f for f in required_str if not sel.get(f)]
    if missing:
        logger.warning(f"validate_tape: Missing required fields: {missing}")
        return {
            "success": False,
            "is_valid": False,
            "error": f"Missing required fields: {', '.join(missing)}",
            "missing_fields": missing,
        }

    # ── Normalise segments ────────────────────────────────────────────
    # Legacy callers send a single flat length payload on `selections`;
    # the configurator sends a `segments` array when runs are chained with
    # jumper cables.  Both shapes normalise to the same list.
    tape_segments = _normalize_tape_segments(sel, segments)
    is_multi_segment = len(tape_segments) > 1
    logger.info(f"validate_tape: processing {len(tape_segments)} tape segment(s)")

    # Lead length is optional; default to 0 (no leader cable).
    try:
        lead_length_inches = float(tape_segments[0].get("start_lead_length_inches") or 0)
    except (TypeError, ValueError):
        lead_length_inches = 0.0
    if lead_length_inches < 0:
        lead_length_inches = 0.0

    # ── Find matching tape offering ───────────────────────────────────
    # Search priority:
    #   1. Template's allowed specs for the selected environment rating,
    #      narrowed by any PCB mounting/finish selection
    #   2. Same specs, PCB filters dropped
    #   3. All specs of the tape category (only when the template constrains nothing)
    # The environment filter is never dropped: the rating is the tape's IP
    # rating, so a spec tagged for another environment is a different product.
    # Scoping to the template is what stops e.g. a Tunable White request from
    # resolving to a Dim-to-Warm spec that happens to publish an offering for
    # the same CCT / output level.
    tape_offering = None
    all_matching_specs = []
    template_free_cutting = False
    template_scoped = False

    if tape_neon_template:
        _tpl_ctx = _get_template_spec_context(
            tape_neon_template, environment_rating=sel.get("environment_rating")
        )
        template_free_cutting = _tpl_ctx["free_cutting"]
        _tpl_all_names = _tpl_ctx["spec_names"]
        _tpl_env_names = _tpl_ctx["env_spec_names"]
        if _tpl_all_names:
            template_scoped = True
            _tpl_specs = frappe.get_all(
                "ilL-Spec-LED Tape",
                filters={"name": ["in", _tpl_all_names]},
                fields=_TAPE_SPEC_FIELDS,
                ignore_permissions=True,
            )
            _tpl_specs = enabled_rows(_tpl_specs, "item")
            _spec_by_name = {s.name: s for s in _tpl_specs}
            _env_specs = [_spec_by_name[n] for n in _tpl_env_names if n in _spec_by_name]
            _all_specs = [_spec_by_name[n] for n in _tpl_all_names if n in _spec_by_name]
            logger.info(
                f"validate_tape: template '{tape_neon_template}' allows "
                f"{[s.name for s in _all_specs]} (environment-scoped: "
                f"{[s.name for s in _env_specs]})"
            )

            # Step 1: environment-scoped specs + PCB mounting/finish filters
            _pcb_mounting = sel.get("pcb_mounting")
            _pcb_finish = sel.get("pcb_finish")
            _pcb_filtered = [
                s for s in _env_specs
                if (not _pcb_mounting or s.pcb_mounting == _pcb_mounting)
                and (not _pcb_finish or s.pcb_finish == _pcb_finish)
            ]
            _cct = sel.get("cct")
            _plan = [
                (_pcb_filtered, _cct, "environment + PCB filters"),
                (_env_specs, _cct, "environment scope"),
            ]
            # Multi-CCT families publish a generic offering CCT that never
            # matches an individually selected one, so retry without it.
            if _cct and _has_multi_cct_package(_all_specs):
                _plan += [
                    (_pcb_filtered, None, "multi-CCT + environment + PCB filters"),
                    (_env_specs, None, "multi-CCT + environment scope"),
                ]
            tape_offering, all_matching_specs = _search_offering_plan(
                _plan, sel.get("output_level"), logger, "validate_tape"
            )

    # Global fallback — only when the template did not constrain the search.
    if not tape_offering and not template_scoped:
        logger.info(f"validate_tape: looking for tape specs with category={product_category} (no mounting filter)")
        all_matching_specs = _find_all_matching_tape_specs(
            product_category=spec_categories_for(product_category),
        )
        spec_names = [s.name for s in all_matching_specs]
        logger.info(f"validate_tape: found {len(all_matching_specs)} matching tape specs: {spec_names}")
        if spec_names:
            tape_offering = _find_matching_tape_offering(
                tape_spec_name=spec_names,
                cct=sel.get("cct"),
                output_level=sel.get("output_level"),
            )

    if not tape_offering:
        logger.warning(f"validate_tape: No offering found for cct={sel.get('cct')}, output_level={sel.get('output_level')}")
        environment = sel.get("environment_rating")
        if template_scoped and environment and not _env_specs:
            error = (
                f"Template '{tape_neon_template}' has no tape spec for environment "
                f"'{environment}'. Add an Allowed Tape Spec tagged '{environment}' "
                "(or with no environment) to the template."
            )
        else:
            scope_hint = (
                f" on the tape specs allowed by template '{tape_neon_template}'"
                if template_scoped else ""
            )
            if template_scoped and environment:
                scope_hint += f" for environment '{environment}'"
            error = (
                f"No tape offering found for CCT='{sel.get('cct')}' and "
                f"Output Level='{sel.get('output_level')}'{scope_hint}. "
                "Check that a matching ilL-Rel-Tape Offering record exists and is active."
            )
        return {"success": False, "is_valid": False, "error": error}
    logger.info(f"validate_tape: found offering = {tape_offering.name}")

    # Resolve the correct tape spec from the offering
    tape_spec = next(s for s in all_matching_specs if s.name == tape_offering.tape_spec)
    logger.info(f"validate_tape: resolved tape spec = {tape_spec.name} from offering")

    # ── Compute manufacturable length (per segment) ───────────────────
    # A template flagged free-cutting overrides the spec's cut increment, and
    # an offering-level override beats the spec default (same precedence the
    # spec sheet export uses).
    is_free_cutting = bool(tape_spec.is_free_cutting) or template_free_cutting
    if is_free_cutting:
        cut_increment_mm = 0
    else:
        cut_increment_mm = float(
            getattr(tape_offering, "cut_increment_mm_override", None)
            or tape_spec.cut_increment_mm
            or 0
        )
    watts_per_ft = float(tape_spec.watts_per_foot or 0)
    voltage_drop_max_run_ft = float(tape_spec.voltage_drop_max_run_length_ft or 0)

    computed_segments = []
    requested_length_mm = 0.0
    manufacturable_length_mm = 0.0

    for idx, seg in enumerate(tape_segments):
        seg_num = idx + 1

        seg_requested_mm = _parse_tape_length(seg)
        if seg_requested_mm is None or seg_requested_mm <= 0:
            # Length is optional; treat missing/zero as "not specified".
            seg_requested_mm = 0

        if seg_requested_mm <= 0:
            # Length not specified — skip cut-increment math and emit zero.
            seg_mfg_mm = 0
        elif is_free_cutting or cut_increment_mm <= 0:
            seg_mfg_mm = seg_requested_mm
        else:
            # Snap to nearest cut increment
            increments = whole_increments(seg_requested_mm, cut_increment_mm)
            if increments < 1:
                increments = 1
            seg_mfg_mm = increments * cut_increment_mm

        seg_diff_mm = seg_requested_mm - seg_mfg_mm

        # Warn if there's a length difference
        if abs(seg_diff_mm) > 0.5:
            diff_in = seg_diff_mm / MM_PER_INCH
            if is_multi_segment:
                text = (
                    f"Segment {seg_num}: Length adjusted by {abs(diff_in):.2f}\" "
                    f"({abs(seg_diff_mm):.1f} mm) to fit the nearest cut increment "
                    f"of {cut_increment_mm:.1f} mm."
                )
            else:
                text = (
                    f"Requested length adjusted by {abs(diff_in):.2f}\" "
                    f"({abs(seg_diff_mm):.1f} mm) to fit the nearest cut increment "
                    f"of {cut_increment_mm:.1f} mm."
                )
            messages.append({
                "severity": "warning",
                "text": text,
                "field": "tape_length" if not is_multi_segment else f"segment_{seg_num}_length",
            })

        # ── Run splitting (per segment) ───────────────────────────────
        seg_run_split = _compute_run_split(
            tape_length_mm=seg_mfg_mm,
            watts_per_ft=watts_per_ft,
            voltage_drop_max_run_ft=voltage_drop_max_run_ft,
            cut_increment_mm=cut_increment_mm if not is_free_cutting else 0,
            is_free_cutting=bool(is_free_cutting),
            override_max_run_ft=override_max_run_ft,
        )

        if seg_run_split["runs_count"] > 1:
            if is_multi_segment:
                text = (
                    f"Segment {seg_num}: Length exceeds the maximum run of "
                    f"{seg_run_split['max_run_ft_effective']:.1f} ft. "
                    f"Splitting into {seg_run_split['runs_count']} equal runs."
                )
            else:
                text = (
                    f"Requested length exceeds the maximum run of "
                    f"{seg_run_split['max_run_ft_effective']:.1f} ft. "
                    f"Splitting into {seg_run_split['runs_count']} equal segments."
                )
            messages.append({
                "severity": "info",
                "text": text,
                "field": "tape_length" if not is_multi_segment else f"segment_{seg_num}_length",
            })

        requested_length_mm += seg_requested_mm
        manufacturable_length_mm += seg_mfg_mm

        computed_segments.append({
            "segment_index": seg_num,
            "requested_length_mm": round(seg_requested_mm, 1),
            "requested_length_in": round(seg_requested_mm / MM_PER_INCH, 2),
            "manufacturable_length_mm": round(seg_mfg_mm, 1),
            "manufacturable_length_in": round(seg_mfg_mm / MM_PER_INCH, 2),
            "difference_mm": round(seg_diff_mm, 1),
            "start_feed_direction": seg.get("start_feed_direction"),
            "start_lead_length_inches": float(seg.get("start_lead_length_inches") or 0),
            "end_type": seg.get("end_type") or "Endcap",
            "end_feed_direction": seg.get("end_feed_direction") or "",
            "end_feed_length_inches": float(seg.get("end_feed_length_inches") or 0),
            "runs_count": seg_run_split["runs_count"],
            "runs": seg_run_split["runs"],
            "leader_qty": seg_run_split["runs_count"],
        })

    difference_mm = requested_length_mm - manufacturable_length_mm

    # ── Aggregate run-split data across all segments ──────────────────
    total_runs_count = sum(s["runs_count"] for s in computed_segments)
    all_runs = []
    run_offset = 0
    for cseg in computed_segments:
        for run in cseg["runs"]:
            run_offset += 1
            all_runs.append({
                "run_index": run_offset,
                "segment_index": cseg["segment_index"],
                "run_len_mm": run["run_len_mm"],
                "run_len_in": run["run_len_in"],
                "run_len_ft": run["run_len_ft"],
                "run_watts": run["run_watts"],
            })

    # Overall run-split metadata (max-run limits are spec-level, not per segment)
    run_split = _compute_run_split(
        tape_length_mm=manufacturable_length_mm,
        watts_per_ft=watts_per_ft,
        voltage_drop_max_run_ft=voltage_drop_max_run_ft,
        cut_increment_mm=cut_increment_mm if not is_free_cutting else 0,
        is_free_cutting=bool(is_free_cutting),
        override_max_run_ft=override_max_run_ft,
    )

    if run_split.get("override_max_run_ft_active"):
        messages.append({
            "severity": "warning",
            "text": (
                f"⚠ Max run length overridden to {override_max_run_ft:g} ft. "
                "Verify compliance with applicable electrical codes."
            ),
            "field": "override_max_run_ft",
        })

    # ── Leader cable for the chosen power feed type ──────────────────
    try:
        leader_cable_item, feed_code = _resolve_feed_leader(tape_neon_template, sel, tape_spec)
    except ValueError as exc:
        return {"success": False, "is_valid": False, "error": str(exc), "field": "feed_type"}

    # ── Build part number ─────────────────────────────────────────────
    part_number = _build_tape_part_number(
        sel, tape_spec, tape_offering, manufacturable_length_mm, computed_segments,
        feed_code=feed_code,
    )

    # ── Build description ─────────────────────────────────────────────
    mfg_length_in = manufacturable_length_mm / MM_PER_INCH
    mfg_length_ft = manufacturable_length_mm / MM_PER_FOOT
    build_description = _build_tape_description(sel, tape_spec, tape_offering,
                                                manufacturable_length_mm,
                                                lead_length_inches,
                                                computed_segments,
                                                is_free_cutting=is_free_cutting,
                                                cut_increment_mm=cut_increment_mm,
                                                product_category=product_category)

    # ── Resolved items ────────────────────────────────────────────────
    # The tape item is from the tape spec; the leader follows the power feed type.
    tape_item = tape_spec.item

    return_result = {
        "success": True,
        "is_valid": True,
        "messages": messages,
        "product_category": product_category,
        "part_number": part_number,
        "build_description": build_description,
        "computed": {
            "requested_length_mm": requested_length_mm,
            "requested_length_in": round(requested_length_mm / MM_PER_INCH, 2),
            "manufacturable_length_mm": round(manufacturable_length_mm, 1),
            "manufacturable_length_in": round(mfg_length_in, 2),
            "manufacturable_length_ft": round(mfg_length_ft, 2),
            "difference_mm": round(difference_mm, 1),
            "is_free_cutting": bool(is_free_cutting),
            "cut_increment_mm": cut_increment_mm,
            "lead_length_inches": lead_length_inches,
            "watts_per_foot": watts_per_ft,
            "total_watts": round((mfg_length_ft) * watts_per_ft, 2),
            # Multi-segment (jumper-chained) outputs
            "segment_count": len(computed_segments),
            "segments": computed_segments,
            # Run splitting outputs (aggregate across all segments)
            "runs_count": total_runs_count,
            "runs": all_runs,
            "leader_qty": total_runs_count,
            "max_run_ft_by_watts": run_split["max_run_ft_by_watts"],
            "max_run_ft_by_voltage_drop": run_split["max_run_ft_by_voltage_drop"],
            "max_run_ft_effective": run_split["max_run_ft_effective"],
            "override_max_run_ft_active": run_split.get("override_max_run_ft_active", False),
            "override_max_run_ft": override_max_run_ft if run_split.get("override_max_run_ft_active") else None,
        },
        "resolved_items": {
            "tape_spec": tape_spec.name,
            "tape_offering": tape_offering.name,
            "tape_item": tape_item,
            "leader_cable_item": leader_cable_item,
        },
        "selections": sel,
    }

    if ordering_mode == "BULK_REEL":
        from illumenate_lighting.illumenate_lighting.api.tape_reels import describe
        describe(return_result)

    from illumenate_lighting.illumenate_lighting.api.tape_neon_power import resolve_before_save
    resolve_before_save(
        return_result, tape_neon_template, tape_offering, include_power_supply, dimming_protocol_code, power_allocation
    )
    if not return_result.get("is_valid"):
        return return_result
    from illumenate_lighting.illumenate_lighting.api.tape_neon_build import prepare
    try:
        prepare(return_result, tape_neon_template)
        _stamp_build_preview(return_result, tape_neon_template, False)
    except (ValueError, frappe.ValidationError) as exc:
        return_result.update(success=False, is_valid=False, error=str(exc))
        return return_result

    # ── Create or reuse ilL-Configured-Tape-Neon record ───────────────
    if not _skip_record_creation:
        try:
            template_for_record = None
            if tape_neon_template:
                template_for_record = frappe.get_doc(
                    "ilL-Tape-Neon-Template", tape_neon_template
                )
            configured_name = _create_or_reuse_configured_tape_neon(
                template_for_record, return_result, is_neon=False,
                parent_configured_tape_neon=parent_configured_tape_neon,
                variant_origin=variant_origin,
            )
            return_result["configured_tape_neon"] = configured_name
            _register_tape_neon_handoff(configured_name)
        except Exception as e:
            failed = failure(
                e,
                "configured_record_failed",
                title="Tape configured record failed",
                context={"tape_neon_template": tape_neon_template, "part_number": return_result.get("part_number")},
            )
            return_result.update({"success": False, "is_valid": False, "error": failed["error"], "error_code": failed["error_code"]})
            return_result["configured_tape_neon"] = None
            return_result.setdefault("messages", []).append({
                "severity": "error",
                "text": f"Could not create configured record: {failed['error']}",
            })

    if include_estimate:
        from illumenate_lighting.illumenate_lighting.portal.estimate import attach_tape_neon_estimate

        attach_tape_neon_estimate(return_result, tape_neon_template, include_estimate)
    return return_result


# ═══════════════════════════════════════════════════════════════════════
# LED NEON CONFIGURATOR
# ═══════════════════════════════════════════════════════════════════════

@frappe.whitelist()
@price_scoped
def get_neon_configurator_init(tape_spec_name: str = None) -> dict:
    """
    Initialise the LED Neon configurator.

    LED Neon is similar to LED Tape but:
      - No environment selection (endcap IP rating chosen per-segment instead)
      - Additional mounting + finish selections
      - Multi-segment with jumper cables between segments
    """
    filters = {"product_category": "LED Neon"}
    if tape_spec_name:
        filters["name"] = tape_spec_name

    tape_specs = frappe.get_all(
        "ilL-Spec-LED Tape",
        filters=filters,
        fields=[
            "name", "item", "led_package", "input_voltage",
            "watts_per_foot", "cut_increment_mm", "is_free_cutting",
            "pcb_mounting", "pcb_finish", "lumens_per_foot",
            "leader_cable_item", "voltage_drop_max_run_length_ft",
        ],
        order_by="name asc",
    )
    tape_specs = enabled_rows(tape_specs, "item")

    if not tape_specs:
        return {"success": False, "error": "No LED Neon specs found"}

    spec_names = [s.name for s in tape_specs]
    tape_offerings = frappe.get_all(
        "ilL-Rel-Tape Offering",
        filters={"tape_spec": ["in", spec_names], "is_active": 1},
        fields=["name", "tape_spec", "cct", "cri", "sdcm", "led_package", "output_level"],
    )

    ccts = _collect_attribute_options(tape_offerings, "cct", "ilL-Attribute-CCT",
                                     ["name", "code", "kelvin", "description"])
    output_levels = _collect_attribute_options(tape_offerings, "output_level",
                                              "ilL-Attribute-Output Level",
                                              ["name", "value", "sku_code"])
    for ol in output_levels:
        if ol.get("numeric_value"):
            ol["label"] = f"{ol['numeric_value']} lm/ft"

    # Neon-specific: PCB finish options
    pcb_finishes = sorted({s.pcb_finish for s in tape_specs if s.pcb_finish})

    # IP ratings for endcap selection (IP67 standard, IP68 waterproof)
    ip_ratings = _get_ip_ratings()

    # Feed directions
    feed_directions = _get_feed_directions()

    return {
        "success": True,
        "product_category": "LED Neon",
        "tape_specs": [
            {
                "name": s.name,
                "item": s.item,
                "led_package": s.led_package,
                "watts_per_foot": s.watts_per_foot,
                "cut_increment_mm": s.cut_increment_mm,
                "is_free_cutting": s.is_free_cutting,
                "pcb_mounting": s.pcb_mounting,
                "pcb_finish": s.pcb_finish,
                "leader_cable_item": s.leader_cable_item,
            }
            for s in tape_specs
        ],
        "options": {
            "ccts": ccts,
            "output_levels": output_levels,
            "finishes": [{"value": f, "label": f} for f in pcb_finishes],
            "ip_ratings": ip_ratings,
            "feed_directions": feed_directions,
            "start_feed_directions": feed_directions,
            "end_feed_directions": feed_directions,
        },
    }


@frappe.whitelist(methods=["POST"])
@price_scoped
@atomic_build
def validate_neon_configuration(
    selections: str,
    segments_json: str,
    _skip_record_creation: bool | str | None = False,
    parent_configured_tape_neon: str | None = None,
    include_power_supply: bool | str | None = True,
    dimming_protocol_code: str | None = None,
    variant_origin: str | None = None,
    tape_neon_template: str | None = None,
    override_max_run_ft: float | str | None = None,
    power_allocation: str | None = None,
    include_estimate: bool | str | None = None,
) -> dict:
    """
    Validate a complete LED Neon configuration with multi-segment support.

    Selections dict keys:
      - cct                 (str)
      - output_level        (str)
      - mounting            (str)
      - finish              (str)

    Segments list (per segment):
      - ip_rating           (str) – IP67 or IP68
      - start_feed_direction (str)
      - start_lead_length_inches (float)
      - fixture_length_value (float)
      - fixture_length_unit  (str) – "in", "ft", or "ft_in"
      - fixture_length_feet  (float) – when unit=ft_in
      - fixture_length_inches (float) – when unit=ft_in
      - end_feed_direction   (str)
      - end_feed_length_inches (float) – jumper/exit cable length
    """
    from illumenate_lighting.illumenate_lighting.portal.rollout import require_configuration
    require_configuration("LED Neon")
    logger = frappe.logger("tape_neon_configurator", allow_site=True)
    try:
        sel = json.loads(selections) if isinstance(selections, str) else selections
        segments = json.loads(segments_json) if isinstance(segments_json, str) else segments_json
    except json.JSONDecodeError:
        return {"success": False, "is_valid": False, "error": "Invalid JSON input"}
    try:
        power_allocation = _power_allocation(sel, power_allocation)
    except ValueError as exc:
        return {"success": False, "is_valid": False, "error": str(exc)}

    # Normalise stringy booleans
    include_power_supply = parse_bool(include_power_supply, default=True)
    _skip_record_creation = parse_bool(_skip_record_creation)

    # Normalise the optional max run length override (Frappe sends strings).
    # Fall back to a value embedded in the selections payload when present.
    if override_max_run_ft in (None, ""):
        override_max_run_ft = sel.get("override_max_run_ft")
    override_max_run_ft = optional_positive(override_max_run_ft, field="maximum run length")

    logger.info(f"validate_neon_configuration called with selections: {sel}, segments: {segments}")

    messages = []

    # ── Required top-level fields ─────────────────────────────────────
    required = ["cct", "output_level"]
    missing = [f for f in required if not sel.get(f)]
    if missing:
        logger.warning(f"validate_neon: Missing required fields: {missing}")
        return {
            "success": False,
            "is_valid": False,
            "error": f"Missing required fields: {', '.join(missing)}",
            "missing_fields": missing,
        }

    if not segments or len(segments) == 0:
        return {
            "success": False,
            "is_valid": False,
            "error": "At least one segment is required.",
        }

    # ── Find matching tape offering ───────────────────────────────────
    # Search priority:
    #   1. Template's allowed tape specs + finish filter  (when template provided)
    #   2. Template's allowed tape specs, no finish filter (when template provided)
    #   3. All LED Neon specs + finish filter (global fallback)
    #   4. All LED Neon specs, no finish filter (global fallback, no finish)
    # Using the template's allowed specs first ensures we find offerings even
    # when the linked tape spec's product_category differs from "LED Neon".
    # Steps 3 & 4 only run when the template did not constrain the search —
    # a global search would otherwise resolve an unrelated neon product.

    tape_offering = None
    all_matching_specs = []
    template_free_cutting = False
    template_scoped = False

    # ── Step 1 & 2: Template-scoped search ───────────────────────────
    if tape_neon_template:
        logger.info(f"validate_neon: fetching allowed tape specs from template '{tape_neon_template}'")
        _tpl_ctx = _get_template_spec_context(tape_neon_template)
        template_free_cutting = _tpl_ctx["free_cutting"]
        _tpl_spec_names = _tpl_ctx["spec_names"]
        if _tpl_spec_names:
            template_scoped = True
            _tpl_specs = frappe.get_all(
                "ilL-Spec-LED Tape",
                filters={"name": ["in", _tpl_spec_names]},
                fields=_TAPE_SPEC_FIELDS,
                ignore_permissions=True,
            )
            _tpl_specs = enabled_rows(_tpl_specs, "item")
            _spec_by_name = {s.name: s for s in _tpl_specs}
            _tpl_specs = [_spec_by_name[n] for n in _tpl_spec_names if n in _spec_by_name]
            _tpl_fetched_names = [s.name for s in _tpl_specs]
            logger.info(
                f"validate_neon: template has {len(_tpl_specs)} allowed tape specs: {_tpl_fetched_names}"
            )

            # Step 1: template specs + finish filter
            _finish = sel.get("finish")
            _finish_filtered = (
                [s for s in _tpl_specs if s.pcb_finish == _finish]
                if _finish else _tpl_specs
            )
            _cct = sel.get("cct")
            _plan = [
                (_finish_filtered, _cct, f"template specs (finish={_finish})"),
                (_tpl_specs, _cct, "template specs (no finish filter)"),
            ]
            # Multi-CCT families publish a generic offering CCT that never
            # matches an individually selected one, so retry without it.
            if _cct and _has_multi_cct_package(_tpl_specs):
                _plan += [
                    (_finish_filtered, None, f"multi-CCT template specs (finish={_finish})"),
                    (_tpl_specs, None, "multi-CCT template specs (no finish filter)"),
                ]
            tape_offering, all_matching_specs = _search_offering_plan(
                _plan, sel.get("output_level"), logger, "validate_neon"
            )

    # ── Step 3: Global LED Neon specs + finish filter ─────────────────
    if not tape_offering and not template_scoped:
        logger.info(
            f"validate_neon: looking for tape specs with category=LED Neon, pcb_finish={sel.get('finish')}"
        )
        all_matching_specs = _find_all_matching_tape_specs(
            product_category="LED Neon",
            pcb_finish=sel.get("finish"),
        )
        spec_names = [s.name for s in all_matching_specs]
        logger.info(
            f"validate_neon: found {len(all_matching_specs)} matching tape specs with finish filter: {spec_names}"
        )
        if spec_names:
            tape_offering = _find_matching_tape_offering(
                tape_spec_name=spec_names,
                cct=sel.get("cct"),
                output_level=sel.get("output_level"),
            )

    # ── Step 4: All LED Neon specs, no finish filter ──────────────────
    if not tape_offering and not template_scoped:
        logger.info("validate_neon: no offering found with finish filter – falling back to all LED Neon specs")
        all_neon_specs = _find_all_matching_tape_specs(product_category="LED Neon")
        all_spec_names = [s.name for s in all_neon_specs]
        tape_offering = _find_matching_tape_offering(
            tape_spec_name=all_spec_names,
            cct=sel.get("cct"),
            output_level=sel.get("output_level"),
        )
        if tape_offering:
            all_matching_specs = all_neon_specs
            logger.info(f"validate_neon: found offering via all LED Neon specs fallback: {tape_offering.name}")

    if not tape_offering:
        logger.warning(f"validate_neon: No offering found for cct={sel.get('cct')}, output_level={sel.get('output_level')}")
        scope_hint = (
            f" on the tape specs allowed by template '{tape_neon_template}'"
            if template_scoped else ""
        )
        return {
            "success": False,
            "is_valid": False,
            "error": (
                f"No neon offering found for CCT='{sel.get('cct')}' and "
                f"Output Level='{sel.get('output_level')}'{scope_hint}. "
                "Check that a matching ilL-Rel-Tape Offering record exists and is active."
            ),
        }
    logger.info(f"validate_neon: found offering = {tape_offering.name}")

    # Resolve the correct tape spec from the offering
    tape_spec = next(s for s in all_matching_specs if s.name == tape_offering.tape_spec)
    logger.info(f"validate_neon: resolved tape spec = {tape_spec.name} from offering")

    # ── Process each segment ──────────────────────────────────────────
    # A template flagged free-cutting overrides the spec's cut increment, and
    # an offering-level override beats the spec default (same precedence the
    # spec sheet export uses).
    is_free_cutting = bool(tape_spec.is_free_cutting) or template_free_cutting
    if is_free_cutting:
        cut_increment_mm = 0
    else:
        cut_increment_mm = float(
            getattr(tape_offering, "cut_increment_mm_override", None)
            or tape_spec.cut_increment_mm
            or 0
        )
    watts_per_ft = float(tape_spec.watts_per_foot or 0)
    voltage_drop_max_run_ft = float(tape_spec.voltage_drop_max_run_length_ft or 0)

    computed_segments = []
    total_requested_mm = 0
    total_mfg_mm = 0

    for idx, seg in enumerate(segments):
        seg_num = idx + 1

        # Validate required segment fields.
        # Only ip_rating is required per segment.  Feed start/end direction,
        # lead lengths, and fixture length are all optional — the part number
        # falls back to "xx" for length and omits the feed segment when those
        # fields are not supplied.
        seg_required = ["ip_rating"]
        seg_missing = [f for f in seg_required if not seg.get(f) and seg.get(f) != 0]
        if seg_missing:
            return {
                "success": False,
                "is_valid": False,
                "error": f"Segment {seg_num}: Missing fields: {', '.join(seg_missing)}",
            }

        # Parse fixture length (optional)
        fixture_length_mm = _parse_neon_fixture_length(seg)
        if fixture_length_mm is None or fixture_length_mm <= 0:
            fixture_length_mm = 0

        # Compute manufacturable length
        if fixture_length_mm <= 0:
            mfg_length_mm = 0
        elif is_free_cutting or cut_increment_mm <= 0:
            mfg_length_mm = fixture_length_mm
        else:
            increments = whole_increments(fixture_length_mm, cut_increment_mm)
            if increments < 1:
                increments = 1
            mfg_length_mm = increments * cut_increment_mm

        diff_mm = fixture_length_mm - mfg_length_mm
        if abs(diff_mm) > 0.5:
            diff_in = diff_mm / MM_PER_INCH
            messages.append({
                "severity": "warning",
                "text": (
                    f"Segment {seg_num}: Length adjusted by {abs(diff_in):.2f}\" "
                    f"({abs(diff_mm):.1f} mm) to nearest cut increment."
                ),
                "field": f"segment_{seg_num}_length",
            })

        # Run-split this segment if it exceeds max run length
        seg_run_split = _compute_run_split(
            tape_length_mm=mfg_length_mm,
            watts_per_ft=watts_per_ft,
            voltage_drop_max_run_ft=voltage_drop_max_run_ft,
            cut_increment_mm=cut_increment_mm if not is_free_cutting else 0,
            is_free_cutting=bool(is_free_cutting),
            override_max_run_ft=override_max_run_ft,
        )

        if seg_run_split["runs_count"] > 1:
            messages.append({
                "severity": "info",
                "text": (
                    f"Segment {seg_num}: Length exceeds the maximum run of "
                    f"{seg_run_split['max_run_ft_effective']:.1f} ft. "
                    f"Splitting into {seg_run_split['runs_count']} equal segments."
                ),
                "field": f"segment_{seg_num}_length",
            })

        total_requested_mm += fixture_length_mm
        total_mfg_mm += mfg_length_mm

        computed_segments.append({
            "segment_index": seg_num,
            "ip_rating": seg.get("ip_rating"),
            "start_feed_direction": seg.get("start_feed_direction"),
            "start_lead_length_inches": float(seg.get("start_lead_length_inches", 0)),
            "requested_length_mm": round(fixture_length_mm, 1),
            "requested_length_in": round(fixture_length_mm / MM_PER_INCH, 2),
            "manufacturable_length_mm": round(mfg_length_mm, 1),
            "manufacturable_length_in": round(mfg_length_mm / MM_PER_INCH, 2),
            "difference_mm": round(diff_mm, 1),
            "end_type": seg.get("end_type", "Endcap"),
            "end_feed_direction": seg.get("end_feed_direction"),
            "end_feed_length_inches": float(seg.get("end_feed_length_inches", 0)),
            # Run splitting for this segment
            "runs_count": seg_run_split["runs_count"],
            "runs": seg_run_split["runs"],
            "leader_qty": seg_run_split["runs_count"],
        })

    # ── Aggregate run-split data across all segments ──────────────────
    total_runs_count = sum(s["runs_count"] for s in computed_segments)
    all_runs = []
    run_offset = 0
    for seg in computed_segments:
        for run in seg["runs"]:
            run_offset += 1
            all_runs.append({
                "run_index": run_offset,
                "segment_index": seg["segment_index"],
                "run_len_mm": run["run_len_mm"],
                "run_len_in": run["run_len_in"],
                "run_len_ft": run["run_len_ft"],
                "run_watts": run["run_watts"],
            })

    # Compute overall run-split metadata (for top-level display)
    overall_run_split = _compute_run_split(
        tape_length_mm=total_mfg_mm,
        watts_per_ft=watts_per_ft,
        voltage_drop_max_run_ft=voltage_drop_max_run_ft,
        cut_increment_mm=cut_increment_mm if not is_free_cutting else 0,
        is_free_cutting=bool(is_free_cutting),
        override_max_run_ft=override_max_run_ft,
    )

    if overall_run_split.get("override_max_run_ft_active"):
        messages.append({
            "severity": "warning",
            "text": (
                f"⚠ Max run length overridden to {override_max_run_ft:g} ft. "
                "Verify compliance with applicable electrical codes."
            ),
            "field": "override_max_run_ft",
        })

    # ── Leader cable for the chosen power feed type ──────────────────
    try:
        leader_cable_item, feed_code = _resolve_feed_leader(tape_neon_template, sel, tape_spec)
    except ValueError as exc:
        return {"success": False, "is_valid": False, "error": str(exc), "field": "feed_type"}

    # ── Build part number & description ───────────────────────────────
    part_number = _build_neon_part_number(
        sel, tape_spec, tape_offering, computed_segments, feed_code=feed_code
    )
    build_description = _build_neon_description(
        sel, tape_spec, tape_offering, computed_segments,
        is_free_cutting=is_free_cutting,
        cut_increment_mm=cut_increment_mm,
    )

    # ── Resolved items ────────────────────────────────────────────────
    tape_item = tape_spec.item

    mfg_length_ft = total_mfg_mm / MM_PER_FOOT

    return_result = {
        "success": True,
        "is_valid": True,
        "messages": messages,
        "product_category": "LED Neon",
        "part_number": part_number,
        "build_description": build_description,
        "computed": {
            "total_requested_length_mm": round(total_requested_mm, 1),
            "total_requested_length_in": round(total_requested_mm / MM_PER_INCH, 2),
            "total_manufacturable_length_mm": round(total_mfg_mm, 1),
            "total_manufacturable_length_in": round(total_mfg_mm / MM_PER_INCH, 2),
            "total_manufacturable_length_ft": round(mfg_length_ft, 2),
            "segment_count": len(computed_segments),
            "segments": computed_segments,
            "is_free_cutting": bool(is_free_cutting),
            "cut_increment_mm": cut_increment_mm,
            "watts_per_foot": watts_per_ft,
            "total_watts": round(mfg_length_ft * watts_per_ft, 2),
            # Run splitting outputs (aggregate across all segments)
            "runs_count": total_runs_count,
            "runs": all_runs,
            "leader_qty": total_runs_count,
            "max_run_ft_by_watts": overall_run_split["max_run_ft_by_watts"],
            "max_run_ft_by_voltage_drop": overall_run_split["max_run_ft_by_voltage_drop"],
            "max_run_ft_effective": overall_run_split["max_run_ft_effective"],
            "override_max_run_ft_active": overall_run_split.get("override_max_run_ft_active", False),
            "override_max_run_ft": override_max_run_ft if overall_run_split.get("override_max_run_ft_active") else None,
        },
        "resolved_items": {
            "tape_spec": tape_spec.name,
            "tape_offering": tape_offering.name,
            "tape_item": tape_item,
            "leader_cable_item": leader_cable_item,
        },
        "selections": sel,
    }

    from illumenate_lighting.illumenate_lighting.api.tape_neon_power import resolve_before_save
    resolve_before_save(
        return_result, tape_neon_template, tape_offering, include_power_supply, dimming_protocol_code, power_allocation
    )
    if not return_result.get("is_valid"):
        return return_result
    from illumenate_lighting.illumenate_lighting.api.tape_neon_build import prepare
    try:
        prepare(return_result, tape_neon_template)
        _stamp_build_preview(return_result, tape_neon_template, True)
    except (ValueError, frappe.ValidationError) as exc:
        return_result.update(success=False, is_valid=False, error=str(exc))
        return return_result

    # ── Create or reuse ilL-Configured-Tape-Neon record ───────────────
    if not _skip_record_creation:
        try:
            # Resolve the tape_neon_template name to a doc when provided so
            # _create_or_reuse_configured_tape_neon can populate the
            # required tape_neon_template link field on the configured record.
            template_for_record = None
            if tape_neon_template:
                template_for_record = frappe.get_doc(
                    "ilL-Tape-Neon-Template", tape_neon_template
                )
            configured_name = _create_or_reuse_configured_tape_neon(
                template_for_record, return_result, is_neon=True,
                parent_configured_tape_neon=parent_configured_tape_neon,
                variant_origin=variant_origin,
            )
            return_result["configured_tape_neon"] = configured_name
            _register_tape_neon_handoff(configured_name)
        except Exception as e:
            failed = failure(
                e,
                "configured_record_failed",
                title="Neon configured record failed",
                context={"tape_neon_template": tape_neon_template, "part_number": return_result.get("part_number")},
            )
            return_result.update({"success": False, "is_valid": False, "error": failed["error"], "error_code": failed["error_code"]})
            return_result["configured_tape_neon"] = None
            return_result.setdefault("messages", []).append({
                "severity": "error",
                "text": f"Could not create configured record: {failed['error']}",
            })

    if include_estimate:
        from illumenate_lighting.illumenate_lighting.portal.estimate import attach_tape_neon_estimate

        attach_tape_neon_estimate(return_result, tape_neon_template, include_estimate)
    return return_result


# ═══════════════════════════════════════════════════════════════════════
# SAVE TO SCHEDULE  /  SALES ORDER HELPERS
# ═══════════════════════════════════════════════════════════════════════

def _tape_neon_mfg_length_mm(result: dict) -> float:
    """Manufacturable length for a validated tape/neon result (neon sums segments)."""
    computed = result.get("computed") or {}
    if result.get("product_category") == "LED Neon":
        return computed.get("total_manufacturable_length_mm", 0) or 0
    return computed.get("manufacturable_length_mm", 0) or 0


def _trusted_tape_neon_result(configured_name):
    error = _configured_tape_neon_attach_error(configured_name)
    if error:
        frappe.throw(error["error"], frappe.PermissionError)
    configured = frappe.get_doc(CONFIGURED_TAPE_NEON_DOCTYPE, configured_name)
    from illumenate_lighting.illumenate_lighting.api.tape_neon_build import snapshot as verified_snapshot
    snapshot = verified_snapshot(configured)
    result = {
        "success": True, "is_valid": True, "configured_tape_neon": configured.name,
        "product_category": configured.product_category, "part_number": configured.part_number,
        "build_description": configured.build_description, "tape_neon_template": configured.tape_neon_template,
        "selections": snapshot.get("selections", {}), "computed": snapshot["computed"],
        "components": snapshot["components"], "cables": snapshot["cables"],
        "resolved_items": snapshot["resolved_items"], "include_power_supply": bool(configured.include_power_supply),
    }
    from illumenate_lighting.illumenate_lighting.api.tape_neon_pricing import price_result
    return price_result(result, configured.tape_neon_template)


def _write_tape_neon_line(line, result: dict, template_name: str = None, variant_extra: dict = None) -> None:
    """Write a validated LED Tape / COB Tape / LED Neon result onto a schedule line.

    Shared by ``save_tape_to_schedule``, ``save_tape_neon_template_to_schedule``
    and the desk configurator. Sets the product/configured links, part number,
    manufacturable length, build description and the ``variant_selections``
    JSON that ``_validate_configuration_status`` requires before a schedule
    may move to READY. ``variant_extra`` is merged into that JSON. Does not
    save the parent schedule.
    """
    result = _trusted_tape_neon_result(result.get("configured_tape_neon"))
    template_name = result["tape_neon_template"]
    product_category = result.get("product_category", "LED Tape")
    part_number = result.get("part_number", "")
    build_desc = result.get("build_description", "")
    computed = result.get("computed") or {}
    resolved = result.get("resolved_items") or {}
    configured_name = result.get("configured_tape_neon")

    line.manufacturer_type = "ILLUMENATE"
    line.product_type = product_category
    line.configuration_status = "Configured"
    line.ill_item_code = part_number
    line.manufacturable_length_mm = round(_tape_neon_mfg_length_mm(result))
    if not line.notes:
        line.notes = build_desc

    if configured_name:
        line.configured_tape_neon = configured_name

    if template_name:
        line.tape_neon_template = template_name
    elif not getattr(line, "tape_neon_template", None):
        tn_template = result.get("tape_neon_template") or (result.get("selections") or {}).get("tape_neon_template")
        if tn_template:
            line.tape_neon_template = tn_template

    variant = {
        "product_category": product_category,
        "part_number": part_number,
        "build_description": build_desc,
        "computed": computed,
        "resolved_items": resolved,
        "selections": result.get("selections", {}),
    }
    if variant_extra:
        variant.update({k: v for k, v in variant_extra.items() if k == "template_code"})
    variant["pricing"] = {"total_price_msrp": computed["total_price_msrp"]}
    line.variant_selections = json.dumps(variant)


@frappe.whitelist(methods=["POST"])
@atomic_build
def save_tape_to_schedule(
    schedule_name: str,
    line_idx: int | str | None = None,
    configuration_result: str = None,
) -> dict:
    """
    Save a validated LED Tape or LED Neon configuration to a fixture schedule line.

    Stores:
      - product_type = "LED Tape", "COB Tape" or "LED Neon"
      - part number as the configured fixture reference
      - build description in notes
      - manufacturable length

    Args:
        schedule_name: ilL-Project-Fixture-Schedule name
        line_idx: existing line index to overwrite, or None for new line
        configuration_result: JSON string of the validate_tape/neon_configuration result
    """
    from illumenate_lighting.illumenate_lighting.api.configuration_contract import optional_integer
    try:
        line_idx = optional_integer(line_idx, minimum=0, field="line index")
    except ValueError as exc:
        return {"success": False, "error": str(exc)}

    if not frappe.db.exists("ilL-Project-Fixture-Schedule", schedule_name):
        return {"success": False, "error": "Schedule not found"}

    schedule = frappe.get_doc("ilL-Project-Fixture-Schedule", schedule_name)

    from illumenate_lighting.illumenate_lighting.doctype.ill_project_fixture_schedule.ill_project_fixture_schedule import (
        has_permission,
    )
    if not has_permission(schedule, "write", frappe.session.user):
        return {"success": False, "error": "No write permission on this schedule"}

    if schedule.status not in ["DRAFT", "READY"]:
        return {"success": False, "error": "Schedule is not in an editable status"}

    try:
        result = json.loads(configuration_result) if isinstance(configuration_result, str) else configuration_result
    except json.JSONDecodeError:
        return {"success": False, "error": "Invalid configuration result JSON"}

    if not result.get("is_valid"):
        return {"success": False, "error": "Configuration is not valid"}

    attach_error = _configured_tape_neon_attach_error(result.get("configured_tape_neon"))
    if attach_error:
        return attach_error

    product_category = result.get("product_category", "LED Tape")


    try:
        if line_idx is not None:
            line_idx = int(line_idx)
            if 0 <= line_idx < len(schedule.lines):
                line = schedule.lines[line_idx]
            else:
                return {"success": False, "error": "Invalid line index"}
        else:
            line = schedule.append("lines", {})

        _write_tape_neon_line(line, result)

        schedule.save()

        return {
            "success": True,
            "message": f"{product_category} configuration saved to schedule",
            "line_idx": line.idx - 1 if hasattr(line, "idx") else len(schedule.lines) - 1,
        }
    except Exception as e:
        return failure(
            e,
            "schedule_save_failed",
            title="Tape/neon save to schedule failed",
            context={"schedule": schedule_name, "line_idx": line_idx},
            rollback=True,
        )


def create_tape_neon_so_lines(so, line, config_data: dict, qty_multiplier: float = 1) -> dict:
    """
    Called during Sales Order creation to add LED Tape / LED Neon item lines.

    For LED Tape:
      Line 1: Leader cable item, QTY = lead length (inches)
      Line 2: Tape item, QTY = manufacturable length (inches or feet depending on UoM)

    For LED Neon:
      Per-segment pairs of leader cable + neon tape items

    Args:
        so: The Sales Order document being built
        line: The schedule line
        config_data: Parsed JSON from line.variant_selections
        qty_multiplier: How many copies of the configured run the schedule
            line asks for. Every component quantity (leader / tape / jumper
            lengths and mounting accessories) is multiplied by this value.

    Returns:
        dict with items_added count and messages
    """
    product_category = config_data.get("product_category", "LED Tape")
    computed = config_data.get("computed", {})
    resolved = config_data.get("resolved_items", {})
    selections = config_data.get("selections", {})

    tape_item = resolved.get("tape_item")
    leader_cable_item = resolved.get("leader_cable_item")
    part_number = config_data.get("part_number", "")
    build_desc = config_data.get("build_description", "")

    from illumenate_lighting.illumenate_lighting.api.tape_neon_pricing import stock_quantity

    qty_multiplier = flt(qty_multiplier) or 1

    items_added = 0
    messages = []

    from illumenate_lighting.illumenate_lighting.api.cable_materials import cable_rows, jumper_item

    def add_cable(item, inches, description):
        """One SO line per material: the stocked pigtail, or wire cut to length plus a jack."""
        nonlocal items_added
        for row in cable_rows(item, flt(inches) * MM_PER_INCH):
            so_item = so.append("items", {})
            so_item.item_code = row["item_code"]
            so_item.qty = row["qty"] * qty_multiplier
            so_item.description = description
            items_added += 1

    if is_tape_category(product_category):
        lead_length_in = computed.get("lead_length_inches", 0)
        mfg_length_in = computed.get("manufacturable_length_in", 0)

        # Line 1: Leader cable
        if leader_cable_item and lead_length_in > 0:
            add_cable(leader_cable_item, lead_length_in, f"Leader Cable for {part_number} – {lead_length_in}\" lead")
        elif not leader_cable_item:
            messages.append("Warning: No leader cable item defined on tape spec")

        # Line 2: Tape
        if tape_item and mfg_length_in > 0:
            so_item = so.append("items", {})
            so_item.item_code = tape_item
            so_item.qty = stock_quantity(tape_item, mfg_length_in) * qty_multiplier
            so_item.description = (
                f"{part_number}\n{build_desc}"
            )
            items_added += 1
        elif not tape_item:
            messages.append("Warning: No tape item defined on tape spec")

    elif product_category == "LED Neon":
        segments = computed.get("segments", [])

        for seg in segments:
            seg_idx = seg.get("segment_index", 0)
            lead_in = seg.get("start_lead_length_inches", 0)
            mfg_in = seg.get("manufacturable_length_in", 0)

            # Leader cable for this segment
            if leader_cable_item and lead_in > 0:
                add_cable(
                    leader_cable_item, lead_in,
                    f"Leader Cable for {part_number} Seg {seg_idx} – {lead_in}\" lead",
                )

            # Neon tape for this segment
            if tape_item and mfg_in > 0:
                so_item = so.append("items", {})
                so_item.item_code = tape_item
                so_item.qty = stock_quantity(tape_item, mfg_in) * qty_multiplier
                so_item.description = (
                    f"{part_number} Seg {seg_idx} – "
                    f"{mfg_in}\" manufacturable length"
                )
                items_added += 1

            # Jumper cable (end feed) – the leader's plain wire, never a jack pigtail
            end_feed_in = seg.get("end_feed_length_inches", 0)
            if leader_cable_item and end_feed_in > 0:
                add_cable(
                    jumper_item(leader_cable_item), end_feed_in,
                    f"Jumper Cable for {part_number} Seg {seg_idx} → Seg {seg_idx + 1} – {end_feed_in}\" jumper",
                )

    # ── Mounting accessory SO line (Phase 7b) ─────────────────────────
    mounting_item = config_data.get("selections", {}).get("mounting_accessory_item")
    mounting_qty = int(config_data.get("selections", {}).get("mounting_accessory_qty", 0))
    mounting_unit_msrp = float(config_data.get("selections", {}).get("mounting_accessory_unit_msrp", 0))
    if mounting_item and mounting_qty > 0:
        so_item = so.append("items", {})
        so_item.item_code = mounting_item
        so_item.qty = flt(mounting_qty) * qty_multiplier
        if mounting_unit_msrp > 0:
            so_item.rate = mounting_unit_msrp
        so_item.description = (
            f"Mounting Accessory for {part_number} – "
            f"{mounting_qty} pcs"
        )
        items_added += 1

    return {"items_added": items_added, "messages": messages}


# ═══════════════════════════════════════════════════════════════════════
# SPEC-DERIVED TAPE / NEON CONFIGURATOR (no template required)
# ═══════════════════════════════════════════════════════════════════════

@frappe.whitelist()
@price_scoped
def get_tape_neon_spec_init(product_category: str = "LED Tape") -> dict:
    """
    Initialise the LED Tape or LED Neon configurator by deriving options
    directly from ``ilL-Spec-LED Tape`` and ``ilL-Rel-Tape Offering``
    records.  No ``ilL-Tape-Neon-Template`` record is required.

    This is the fallback used on the unified ``/configure`` page when no
    templates are available for the selected product category.

    For LED Tape returns:
      environment_ratings, ccts, output_levels, feed_types

    For LED Neon returns:
      ccts, output_levels, ip_ratings, feed_directions, finishes,
      endcap_styles
    """
    if product_category not in TAPE_NEON_CATEGORIES:
        return {"success": False, "error": f"Invalid product category: {product_category}"}

    is_neon = product_category == LED_NEON

    tape_specs = frappe.get_all(
        "ilL-Spec-LED Tape",
        filters={"product_category": ["in", list(spec_categories_for(product_category))]},
        fields=[
            "name", "item", "led_package", "input_voltage",
            "watts_per_foot", "cut_increment_mm", "is_free_cutting",
            "pcb_mounting", "pcb_finish", "lumens_per_foot",
            "leader_cable_item", "voltage_drop_max_run_length_ft",
        ],
        order_by="name asc",
        ignore_permissions=True,
    )
    tape_specs = enabled_rows(tape_specs, "item")

    if not tape_specs:
        return {"success": False, "error": f"No {product_category} specs found"}

    spec_names = [s.name for s in tape_specs]
    tape_offerings = frappe.get_all(
        "ilL-Rel-Tape Offering",
        filters={"tape_spec": ["in", spec_names], "is_active": 1},
        fields=["name", "tape_spec", "cct", "cri", "sdcm", "led_package", "output_level"],
        ignore_permissions=True,
    )

    # ── Build options ─────────────────────────────────────────────────
    ccts = _collect_attribute_options(
        tape_offerings, "cct", "ilL-Attribute-CCT",
        ["name", "code", "kelvin", "description"],
    )
    output_levels = _collect_attribute_options(
        tape_offerings, "output_level", "ilL-Attribute-Output Level",
        ["name", "value", "sku_code"],
    )
    for ol in output_levels:
        if ol.get("numeric_value"):
            ol["label"] = f"{ol['numeric_value']} lm/ft"

    options: dict[str, Any] = {
        "ccts": ccts,
        "output_levels": output_levels,
    }

    if not is_neon:
        # LED Tape specific
        options["environment_ratings"] = _get_environment_ratings_for_tape_offerings(
            tape_offerings, spec_names,
        )
        options["feed_types"] = _get_feed_types()
        options["feed_directions"] = _get_feed_directions()
        pcb_fin_set = sorted({s.pcb_finish for s in tape_specs if s.pcb_finish})
        options["pcb_finishes"] = [{"value": f, "label": f} for f in pcb_fin_set]
    else:
        # LED Neon specific
        options["ip_ratings"] = _get_ip_ratings()
        all_dirs = _get_feed_directions()
        options["feed_directions"] = all_dirs
        options["start_feed_directions"] = all_dirs
        options["end_feed_directions"] = all_dirs
        finishes = sorted({s.pcb_finish for s in tape_specs if s.pcb_finish})
        options["finishes"] = [{"value": f, "label": f} for f in finishes]

    # Use the first spec for shared metadata
    default_spec = tape_specs[0]

    return {
        "success": True,
        "product_category": product_category,
        "is_neon": is_neon,
        "tape_specs": [
            {
                "name": s.name,
                "item": s.item,
                "led_package": s.led_package,
                "watts_per_foot": s.watts_per_foot,
                "cut_increment_mm": s.cut_increment_mm,
                "is_free_cutting": s.is_free_cutting,
                "pcb_mounting": s.pcb_mounting,
                "pcb_finish": s.pcb_finish,
                "leader_cable_item": s.leader_cable_item,
            }
            for s in tape_specs
        ],
        "options": options,
        "meta": {
            "cut_increment_mm": default_spec.cut_increment_mm or 0,
            "is_free_cutting": bool(default_spec.is_free_cutting),
            "watts_per_foot": default_spec.watts_per_foot or 0,
            "max_run_length_ft": default_spec.voltage_drop_max_run_length_ft or 0,
            "input_voltage": default_spec.input_voltage,
        },
    }


@frappe.whitelist()
@price_scoped
def get_tape_neon_spec_cascading(
    product_category: str = "LED Tape",
    environment_rating: str = None,
    cct: str = None,
    pcb_mounting: str = None,
    pcb_finish: str = None,
) -> dict:
    """
    Return filtered options for the spec-based tape/neon configurator.

    Cascading logic (no template needed):
      - environment_rating → narrows available CCTs & outputs
      - cct → narrows available output_levels

    pcb_mounting / pcb_finish are accepted for API compatibility but are NOT used
    to narrow the spec/offering lookup here.  Restricting by those attributes
    would incorrectly exclude tape types (e.g. Tunable White) whose specs carry
    different or no pcb_mounting / pcb_finish values.  The physical spec is
    resolved at validation time from the offering itself.
    """
    if product_category not in TAPE_NEON_CATEGORIES:
        return {"success": False, "error": f"Invalid product category: {product_category}"}

    matching_specs = frappe.get_all(
        "ilL-Spec-LED Tape",
        filters={"product_category": ["in", list(spec_categories_for(product_category))]},
        fields=["name", "item"],
        ignore_permissions=True,
    )
    matching_specs = enabled_rows(matching_specs, "item")
    spec_names = [s.name for s in matching_specs]
    if not spec_names:
        return {"success": True, "ccts": [], "output_levels": []}

    offering_filters: dict[str, Any] = {"tape_spec": ["in", spec_names], "is_active": 1}
    tape_offerings = frappe.get_all(
        "ilL-Rel-Tape Offering",
        filters=offering_filters,
        fields=["name", "tape_spec", "cct", "output_level"],
        ignore_permissions=True,
    )

    # Filter by cct if already selected
    filtered_offerings = tape_offerings
    if cct:
        filtered_offerings = [o for o in tape_offerings if o.cct == cct]

    ccts = _collect_attribute_options(
        tape_offerings, "cct", "ilL-Attribute-CCT",
        ["name", "code", "kelvin", "description"],
    )
    output_levels = _collect_attribute_options(
        filtered_offerings, "output_level", "ilL-Attribute-Output Level",
        ["name", "value", "sku_code"],
    )
    for ol in output_levels:
        if ol.get("numeric_value"):
            ol["label"] = f"{ol['numeric_value']} lm/ft"

    return {
        "success": True,
        "ccts": ccts,
        "output_levels": output_levels,
    }


# ═══════════════════════════════════════════════════════════════════════
# TEMPLATE-AWARE TAPE / NEON CONFIGURATOR (unified /configure page)
# ═══════════════════════════════════════════════════════════════════════

@frappe.whitelist()
@template_scoped("ilL-Tape-Neon-Template", "template_code")
@price_scoped
def get_tape_neon_template_init(template_code: str) -> dict:
    """
    Initialise the configurator for a specific ilL-Tape-Neon-Template.

    Returns everything the unified /configure page needs to render the
    tape or neon configuration steps:
      - Template metadata (name, category, description, image)
      - Allowed options grouped by option_type (from the template's allowed_options)
      - Resolved tape specs (from the template's allowed_tape_specs)
      - Tape offerings linked to those specs
      - Computed metadata (cut increment, free cutting, watts/ft)

    For LED Tape:
      Environment Rating → CCT → Output Level → PCB Mounting → PCB Finish
      → Feed Type → Lead Length → Tape Length

    For LED Neon:
      CCT → Output Level → Mounting Method → Finish
      Per-segment: IP Rating → Start Feed Direction → Start Lead Length
                   → Fixture Length → End Type → End Params

    The projection is cached per catalog revision (plan 6.5, ``option_cache``).
    """
    if not template_code:
        return {"success": False, "error": "template_code is required"}
    from illumenate_lighting.illumenate_lighting.api.option_cache import cached_projection

    return cached_projection("tape_neon_init", template_code, lambda: _tape_neon_template_init(template_code))


def _tape_neon_template_init(template_code: str) -> dict:
    template = frappe.get_all(
        "ilL-Tape-Neon-Template",
        filters={"template_code": template_code, "is_active": 1},
        fields=[
            "name", "template_code", "template_name", "product_category",
            "series", "description", "image", "notes",
            "default_tape_spec", "leader_allowance_mm_per_fixture",
            "base_price_msrp", "price_per_ft_msrp",
            "is_free_cutting",
            "webflow_product",
        ],
        limit=1,
        ignore_permissions=True,
    )
    if not template:
        return {"success": False, "error": f"Template '{template_code}' not found or inactive"}
    template = template[0]

    product_category = template.product_category  # "LED Tape", "COB Tape" or "LED Neon"
    is_neon = product_category == "LED Neon"

    # ── Allowed tape specs ────────────────────────────────────────────
    allowed_spec_rows = frappe.get_all(
        "ilL-Child-Tape-Neon-Allowed-Spec",
        filters={"parent": template.name, "parenttype": "ilL-Tape-Neon-Template"},
        fields=["tape_spec", "is_default", "environment_rating", "notes"],
        order_by="idx asc",
        ignore_permissions=True,
    )
    spec_names = [r.tape_spec for r in allowed_spec_rows if r.tape_spec]
    if not spec_names:
        # Fallback: if no specs are explicitly allowed, use the default_tape_spec
        if template.default_tape_spec:
            spec_names = [template.default_tape_spec]
        else:
            return {"success": False, "error": "No tape specs configured for this template"}

    tape_specs = frappe.get_all(
        "ilL-Spec-LED Tape",
        filters={"name": ["in", spec_names]},
        fields=[
            "name", "item", "led_package", "input_voltage",
            "watts_per_foot", "cut_increment_mm", "is_free_cutting",
            "pcb_mounting", "pcb_finish", "lumens_per_foot",
            "leader_cable_item", "voltage_drop_max_run_length_ft",
        ],
        order_by="name asc",
        ignore_permissions=True,
    )
    tape_specs = enabled_rows(tape_specs, "item")
    if not tape_specs:
        return {"success": False, "error": "No matching tape specs found"}

    # ── Tape offerings for allowed specs ──────────────────────────────
    tape_offerings = frappe.get_all(
        "ilL-Rel-Tape Offering",
        filters={"tape_spec": ["in", spec_names], "is_active": 1},
        fields=["name", "tape_spec", "cct", "cri", "sdcm", "led_package", "output_level"],
        ignore_permissions=True,
    )

    # ── Allowed options from template (grouped by option_type) ────────
    allowed_option_rows = frappe.get_all(
        "ilL-Child-Tape-Neon-Allowed-Option",
        filters={
            "parent": template.name,
            "parenttype": "ilL-Tape-Neon-Template",
            "is_active": 1,
        },
        fields=[
            "option_type", "cct", "output_level", "environment_rating",
            "ip_rating", "feed_direction", "feed_position", "power_feed_type",
            "pcb_mounting", "pcb_finish", "mounting_method", "finish",
            "endcap_style", "is_default", "msrp_adder",
        ],
        order_by="idx asc",
        ignore_permissions=True,
    )

    # Build grouped options dict
    options = _build_template_options(
        allowed_option_rows, tape_offerings, tape_specs, product_category
    )

    # ── Compute shared metadata ───────────────────────────────────────
    # Use the default spec (or first spec) for meta
    default_spec_name = template.default_tape_spec or spec_names[0]
    default_spec = next((s for s in tape_specs if s.name == default_spec_name), tape_specs[0])
    meta_free_cutting = bool(template.is_free_cutting) or bool(default_spec.is_free_cutting)

    return {
        "success": True,
        "product_category": product_category,
        "is_neon": is_neon,
        "template": {
            "template_code": template.template_code,
            "template_name": template.template_name,
            "product_category": product_category,
            "series": template.series,
            "description": template.description,
            "image": template.image,
            "webflow_product": template.webflow_product,
            "leader_allowance_mm_per_fixture": template.leader_allowance_mm_per_fixture or 0,
        },
        "tape_specs": [
            {
                "name": s.name,
                "item": s.item,
                "led_package": s.led_package,
                "watts_per_foot": s.watts_per_foot,
                "cut_increment_mm": s.cut_increment_mm,
                "is_free_cutting": s.is_free_cutting,
                "pcb_mounting": s.pcb_mounting,
                "pcb_finish": s.pcb_finish,
                "leader_cable_item": s.leader_cable_item,
            }
            for s in tape_specs
        ],
        "options": options,
        "meta": {
            "cut_increment_mm": 0 if meta_free_cutting else (default_spec.cut_increment_mm or 0),
            "is_free_cutting": meta_free_cutting,
            "watts_per_foot": default_spec.watts_per_foot or 0,
            "max_run_length_ft": default_spec.voltage_drop_max_run_length_ft or 0,
            "input_voltage": default_spec.input_voltage,
        },
        "pricing": {
            "base_price_msrp": template.base_price_msrp or 0,
            "price_per_ft_msrp": template.price_per_ft_msrp or 0,
        },
    }


@frappe.whitelist()
@template_scoped("ilL-Tape-Neon-Template", "template_code")
@price_scoped
def get_tape_neon_template_cascading(
    template_code: str,
    environment_rating: str = None,
    cct: str = None,
    output_level: str = None,
    pcb_mounting: str = None,
    pcb_finish: str = None,
    mounting_method: str = None,
    finish: str = None,
) -> dict:
    """
    Return filtered options for the tape/neon template configurator based
    on prior selections.

    Cascading logic narrows options through two lenses:
      1. Template-level: only options in the template's allowed_options table
      2. Offering-level: only CCT/output combos that exist in tape offerings

    For LED Tape:
      environment_rating → narrows tape specs by environment_rating in
                           allowed_tape_specs → narrows CCT & output
      cct → narrows output_levels
      pcb_mounting + pcb_finish → narrows tape specs → narrows offerings

    For LED Neon:
      cct → narrows output_levels
      (mounting_method + finish are independent selections from template)
    """
    if not template_code:
        return {"success": False, "error": "template_code is required"}

    template = frappe.get_all(
        "ilL-Tape-Neon-Template",
        filters={"template_code": template_code, "is_active": 1},
        fields=["name", "product_category", "default_tape_spec"],
        limit=1,
        ignore_permissions=True,
    )
    if not template:
        return {"success": False, "error": f"Template '{template_code}' not found"}
    template = template[0]

    product_category = template.product_category

    # ── Get allowed specs, optionally filtered by environment ─────────
    spec_filters = {
        "parent": template.name,
        "parenttype": "ilL-Tape-Neon-Template",
    }
    if environment_rating:
        spec_filters["environment_rating"] = environment_rating

    allowed_spec_rows = frappe.get_all(
        "ilL-Child-Tape-Neon-Allowed-Spec",
        filters=spec_filters,
        fields=["tape_spec"],
        ignore_permissions=True,
    )
    spec_names = [r.tape_spec for r in allowed_spec_rows if r.tape_spec]
    if not spec_names:
        # If environment filter returned nothing, fall back to unfiltered
        allowed_spec_rows = frappe.get_all(
            "ilL-Child-Tape-Neon-Allowed-Spec",
            filters={"parent": template.name, "parenttype": "ilL-Tape-Neon-Template"},
            fields=["tape_spec"],
            ignore_permissions=True,
        )
        spec_names = [r.tape_spec for r in allowed_spec_rows if r.tape_spec]
        if not spec_names and template.default_tape_spec:
            spec_names = [template.default_tape_spec]

    spec_names = enabled_tape_specs(spec_names)
    if not spec_names:
        return {"success": True, "ccts": [], "output_levels": []}

    # ── Further filter specs by PCB mounting/finish ───────────────────
    spec_db_filters = {"name": ["in", spec_names]}
    if pcb_mounting:
        spec_db_filters["pcb_mounting"] = pcb_mounting
    if pcb_finish:
        spec_db_filters["pcb_finish"] = pcb_finish
    # For neon: mounting_method and finish map to pcb_mounting and pcb_finish
    if mounting_method and not pcb_mounting:
        spec_db_filters["pcb_mounting"] = mounting_method
    if finish and not pcb_finish:
        spec_db_filters["pcb_finish"] = finish

    matching_specs = frappe.get_all(
        "ilL-Spec-LED Tape",
        filters=spec_db_filters,
        fields=["name"],
    )
    filtered_spec_names = [s.name for s in matching_specs] or spec_names

    # ── Get tape offerings for the filtered specs ─────────────────────
    offering_filters = {"tape_spec": ["in", filtered_spec_names], "is_active": 1}
    tape_offerings = frappe.get_all(
        "ilL-Rel-Tape Offering",
        filters=offering_filters,
        fields=["name", "tape_spec", "cct", "output_level"],
    )

    # ── Get template-allowed options for CCT and Output Level ─────────
    allowed_ccts = _get_template_allowed_values(template.name, "CCT", "cct")
    allowed_outputs = _get_template_allowed_values(template.name, "Output Level", "output_level")

    # Intersect with tape offerings
    offering_ccts = {o.cct for o in tape_offerings if o.cct}
    offering_outputs = {o.output_level for o in tape_offerings if o.output_level}

    # If template has explicit allowed options, intersect; otherwise use offerings only
    if allowed_ccts:
        available_ccts = offering_ccts & allowed_ccts
    else:
        available_ccts = offering_ccts

    if allowed_outputs:
        available_outputs = offering_outputs & allowed_outputs
    else:
        available_outputs = offering_outputs

    # If cct is already selected, further narrow output levels
    if cct:
        cct_filtered = [o for o in tape_offerings if o.cct == cct]
        cct_output_set = {o.output_level for o in cct_filtered if o.output_level}
        available_outputs = available_outputs & cct_output_set if available_outputs else cct_output_set

    # Resolve attribute details
    ccts = _resolve_attribute_list("ilL-Attribute-CCT", available_ccts,
                                   ["name", "code", "kelvin", "description"])
    output_levels = _resolve_attribute_list("ilL-Attribute-Output Level", available_outputs,
                                            ["name", "value", "sku_code"])
    for ol in output_levels:
        if ol.get("numeric_value"):
            ol["label"] = f"{ol['numeric_value']} lm/ft"

    return {
        "success": True,
        "ccts": ccts,
        "output_levels": output_levels,
    }


@frappe.whitelist(methods=["POST"])
@price_scoped
@atomic_build
def validate_tape_neon_template_config(
    template_code: str,
    selections: str,
    segments_json: str = None,
    _skip_record_creation: bool | str | None = False,
    include_estimate: bool | str | None = None,
) -> dict:
    """
    Validate a complete tape/neon template configuration and return computed results.

    This is the template-aware version of validate_tape_configuration /
    validate_neon_configuration.  It ensures all selections are within the
    template's allowed options before delegating to the standard validation
    logic.

    After successful validation, creates (or reuses) an ilL-Configured-Tape-Neon
    record and returns its name.

    Args:
        template_code: The ilL-Tape-Neon-Template template_code
        selections: JSON string of configuration selections
        segments_json: JSON string of segments — required for LED Neon,
            optional for LED Tape (omitted by Bulk Reels and legacy callers,
            which stay on the single flat length payload)
    """
    if not template_code:
        return {"success": False, "is_valid": False, "error": "template_code is required"}

    logger = frappe.logger("tape_neon_configurator", allow_site=True)
    logger.info(f"validate_tape_neon_template_config called: template_code={template_code}, selections={selections}, segments_json={'(present)' if segments_json else '(none)'}")

    template_list = frappe.get_all(
        "ilL-Tape-Neon-Template",
        filters={"template_code": template_code, "is_active": 1},
        fields=["name", "template_code", "template_name", "product_category",
                "default_tape_spec", "leader_allowance_mm_per_fixture"],
        limit=1,
        ignore_permissions=True,
    )
    if not template_list:
        logger.warning(f"validate_tape_neon_template_config: Template '{template_code}' not found or inactive")
        return {"success": False, "is_valid": False,
                "error": f"Template '{template_code}' not found or inactive"}
    template = template_list[0]
    logger.info(f"validate_tape_neon_template_config: Found template '{template.name}', category={template.product_category}")

    product_category = template.product_category
    is_neon = product_category == "LED Neon"

    # Delegate to the standard validation (which already computes everything)
    if is_neon:
        if not segments_json:
            return {"success": False, "is_valid": False,
                    "error": "segments_json is required for LED Neon"}
        logger.info("validate_tape_neon_template_config: Delegating to validate_neon_configuration")
        # The template must be forwarded: it scopes tape spec resolution to the
        # template's allowed specs and carries the free-cutting flag.
        _neon_sel = json.loads(selections) if isinstance(selections, str) else dict(selections or {})
        _neon_include_ps = _neon_sel.pop("include_power_supply", True)
        _neon_include_ps = parse_bool(_neon_include_ps, default=True)
        result = validate_neon_configuration(
            json.dumps(_neon_sel),
            segments_json,
            _skip_record_creation=True,
            tape_neon_template=template.name,
            include_power_supply=bool(_neon_include_ps),
            dimming_protocol_code=_neon_sel.get("dimming_protocol_code"),
            override_max_run_ft=_neon_sel.get("override_max_run_ft") or None,
            include_estimate=include_estimate,
        )
    else:
        logger.info("validate_tape_neon_template_config: Delegating to validate_tape_configuration")
        # Extract include_power_supply from the selections dict so it can be
        # forwarded as a proper parameter (validate_tape_configuration treats
        # it as a keyword argument, not a selections key).
        sel_dict = json.loads(selections) if isinstance(selections, str) else dict(selections or {})
        _include_ps = sel_dict.pop("include_power_supply", True)
        _include_ps = parse_bool(_include_ps, default=True)
        # validate_tape_configuration is whitelisted with a `selections: str`
        # annotation enforced by Frappe's typing validation, so re-serialize
        # the dict back to JSON rather than passing the dict directly.
        # segments_json is optional for tape: Bulk Reels and legacy callers
        # send a single flat length payload instead.
        result = validate_tape_configuration(
            json.dumps(sel_dict),
            segments_json=segments_json,
            _skip_record_creation=True,
            tape_neon_template=template.name,
            include_power_supply=bool(_include_ps),
            dimming_protocol_code=sel_dict.get("dimming_protocol_code"),
            override_max_run_ft=sel_dict.get("override_max_run_ft") or None,
            include_estimate=include_estimate,
        )

    if not result.get("is_valid"):
        logger.warning(f"validate_tape_neon_template_config: Validation failed: {result.get('error')}")
        return result

    # ── Augment result with template info ─────────────────────────────
    result["template_code"] = template.template_code
    result["template_name"] = template.template_name

    if parse_bool(_skip_record_creation):
        return result

    # ── Create or reuse ilL-Configured-Tape-Neon record ───────────────
    # Capture message_log length so we can roll back any messages added
    # by frappe.throw() inside doc.insert() if an exception occurs.
    _msg_log_len = len(getattr(frappe.local, "message_log", []))
    try:
        # Mute messages so that frappe.throw() inside doc.insert() does not
        # pollute the response message_log with an error popup on the client.
        frappe.flags.mute_messages = True
        try:
            configured_name = _create_or_reuse_configured_tape_neon(
                template, result, is_neon
            )
        finally:
            frappe.flags.mute_messages = False
        result["configured_tape_neon"] = configured_name
        _register_tape_neon_handoff(configured_name)
    except Exception as e:
        failed = failure(
            e,
            "configured_record_failed",
            title="Tape/neon template configured record failed",
            context={"template": template.name, "part_number": result.get("part_number")},
        )
        result.update({"success": False, "is_valid": False, "error": failed["error"], "error_code": failed["error_code"]})
        result["configured_tape_neon"] = None
        # Truncate message_log back to pre-call length to remove any
        # entries added by frappe.throw() before the mute flag took effect.
        if hasattr(frappe.local, "message_log"):
            frappe.local.message_log = frappe.local.message_log[:_msg_log_len]
        logger.warning(
            f"Could not create configured record for template "
            f"'{template.name}' ({template.template_code}): {e}\n"
            f"Template dict: {dict(template)}\n"
            f"Traceback:\n{traceback.format_exc()}"
        )
        result.setdefault("messages", []).append({
            "severity": "error",
            "text": f"Could not create configured record: {failed['error']}",
        })

    return result


@frappe.whitelist(methods=["POST"])
@template_scoped("ilL-Tape-Neon-Template", "template_code")
@atomic_build
def save_tape_neon_template_to_schedule(
    schedule_name: str,
    line_idx: int | str | None = None,
    template_code: str = None,
    configuration_result: str = None,
) -> dict:
    """
    Save a template-based tape/neon configuration to a fixture schedule line.

    This is the template-aware version of save_tape_to_schedule.  In addition
    to storing the standard configuration data, it sets:
      - tape_neon_template  → link to ilL-Tape-Neon-Template
      - configured_tape_neon → link to ilL-Configured-Tape-Neon

    Args:
        schedule_name: ilL-Project-Fixture-Schedule name
        line_idx: existing line index to overwrite, or None for new line
        template_code: ilL-Tape-Neon-Template template_code
        configuration_result: JSON string of validation result
    """
    from illumenate_lighting.illumenate_lighting.api.configuration_contract import optional_integer
    try:
        line_idx = optional_integer(line_idx, minimum=0, field="line index")
    except ValueError as exc:
        return {"success": False, "error": str(exc)}

    if not frappe.db.exists("ilL-Project-Fixture-Schedule", schedule_name):
        return {"success": False, "error": "Schedule not found"}

    schedule = frappe.get_doc("ilL-Project-Fixture-Schedule", schedule_name)

    from illumenate_lighting.illumenate_lighting.doctype.ill_project_fixture_schedule.ill_project_fixture_schedule import (
        has_permission,
    )
    if not has_permission(schedule, "write", frappe.session.user):
        return {"success": False, "error": "No write permission on this schedule"}

    if schedule.status not in ["DRAFT", "READY"]:
        return {"success": False, "error": "Schedule is not in an editable status"}

    try:
        result = json.loads(configuration_result) if isinstance(configuration_result, str) else configuration_result
    except json.JSONDecodeError:
        return {"success": False, "error": "Invalid configuration result JSON"}

    if not result.get("is_valid"):
        return {"success": False, "error": "Configuration is not valid"}

    product_category = result.get("product_category", "LED Tape")
    computed = result.get("computed", {})
    configured_name = result.get("configured_tape_neon")

    attach_error = _configured_tape_neon_attach_error(configured_name)
    if attach_error:
        return attach_error

    # Resolve template name from template_code
    template_name = None
    if template_code:
        template_name = frappe.db.get_value(
            "ilL-Tape-Neon-Template",
            {"template_code": template_code},
            "name",
        )


    try:
        if line_idx is not None:
            line_idx = int(line_idx)
            if 0 <= line_idx < len(schedule.lines):
                line = schedule.lines[line_idx]
            else:
                return {"success": False, "error": "Invalid line index"}
        else:
            line = schedule.append("lines", {})

        _write_tape_neon_line(
            line,
            result,
            template_name=template_name,
            variant_extra={
                "template_code": template_code,
                "pricing": {"total_price_msrp": computed.get("total_price_msrp", 0)},
            },
        )

        schedule.save()

        return {
            "success": True,
            "message": f"{product_category} configuration saved to schedule",
            "line_idx": line.idx - 1 if hasattr(line, "idx") else len(schedule.lines) - 1,
            "tape_neon_template": template_name,
            "configured_tape_neon": configured_name,
        }
    except Exception as e:
        return failure(
            e,
            "schedule_save_failed",
            title="Tape/neon save to schedule failed",
            context={"schedule": schedule_name, "line_idx": line_idx},
            rollback=True,
        )


# ═══════════════════════════════════════════════════════════════════════
# PRIVATE HELPERS – TEMPLATE-AWARE
# ═══════════════════════════════════════════════════════════════════════

def _build_template_options(
    allowed_option_rows: list,
    tape_offerings: list,
    tape_specs: list,
    product_category: str,
) -> dict:
    """
    Group the template's allowed option rows into a front-end-friendly dict.

    Returns:
        {
          "environment_ratings": [...],        # LED Tape only
          "ccts": [...],
          "output_levels": [...],
          "pcb_mountings": [...],              # LED Tape only
          "pcb_finishes": [...],               # LED Tape only
          "feed_types": [...],                 # LED Tape only
          "ip_ratings": [...],                 # LED Neon only
          "feed_directions": [...],            # LED Neon only (all directions)
          "start_feed_directions": [...],      # LED Neon only (start-position subset)
          "end_feed_directions": [...],        # LED Neon only (end-position subset)
          "mounting_methods": [...],           # LED Neon only
          "finishes": [...],                   # LED Neon only
          "endcap_styles": [...],              # LED Neon only
        }
    """
    is_neon = product_category == "LED Neon"

    # Group rows by option_type
    grouped = {}
    for row in allowed_option_rows:
        otype = row.option_type
        if otype:
            grouped.setdefault(otype, []).append(row)

    options = {}

    # ── CCT ───────────────────────────────────────────────────────────
    cct_rows = grouped.get("CCT", [])
    if cct_rows:
        cct_names = [r.cct for r in cct_rows if r.cct]
        options["ccts"] = _resolve_attribute_list(
            "ilL-Attribute-CCT", set(cct_names),
            ["name", "code", "kelvin", "description"],
        )
        # Mark defaults and attach msrp_adder from allowed option rows
        default_ccts = {r.cct for r in cct_rows if r.is_default}
        cct_adder_map = {r.cct: (r.msrp_adder or 0) for r in cct_rows if r.cct}
        for o in options["ccts"]:
            o["is_default"] = o["value"] in default_ccts
            o["msrp_adder"] = cct_adder_map.get(o["value"], 0)
    else:
        # Derive from tape offerings
        options["ccts"] = _collect_attribute_options(
            tape_offerings, "cct", "ilL-Attribute-CCT",
            ["name", "code", "kelvin", "description"],
        )

    # ── Output Level ──────────────────────────────────────────────────
    ol_rows = grouped.get("Output Level", [])
    if ol_rows:
        ol_names = [r.output_level for r in ol_rows if r.output_level]
        options["output_levels"] = _resolve_attribute_list(
            "ilL-Attribute-Output Level", set(ol_names),
            ["name", "value", "sku_code"],
        )
        default_ols = {r.output_level for r in ol_rows if r.is_default}
        ol_adder_map = {r.output_level: (r.msrp_adder or 0) for r in ol_rows if r.output_level}
        for o in options["output_levels"]:
            o["is_default"] = o["value"] in default_ols
            o["msrp_adder"] = ol_adder_map.get(o["value"], 0)
            if o.get("numeric_value"):
                o["label"] = f"{o['numeric_value']} lm/ft"
    else:
        options["output_levels"] = _collect_attribute_options(
            tape_offerings, "output_level", "ilL-Attribute-Output Level",
            ["name", "value", "sku_code"],
        )
        for ol in options["output_levels"]:
            if ol.get("numeric_value"):
                ol["label"] = f"{ol['numeric_value']} lm/ft"

    # ── LED Tape specific options ─────────────────────────────────────
    if not is_neon:
        # Environment Rating
        env_rows = grouped.get("Environment Rating", [])
        if env_rows:
            env_names = [r.environment_rating for r in env_rows if r.environment_rating]
            options["environment_ratings"] = _resolve_attribute_list(
                "ilL-Attribute-Environment Rating", set(env_names),
                ["name", "code", "notes"],
            )
            default_envs = {r.environment_rating for r in env_rows if r.is_default}
            env_adder_map = {r.environment_rating: (r.msrp_adder or 0) for r in env_rows if r.environment_rating}
            for o in options["environment_ratings"]:
                o["is_default"] = o["value"] in default_envs
                o["msrp_adder"] = env_adder_map.get(o["value"], 0)
        else:
            options["environment_ratings"] = _get_environment_ratings_for_tape_offerings(
                tape_offerings, [s.name for s in tape_specs]
            )

        # Feed Type
        feed_type_rows = grouped.get("Power Feed Type", [])
        # The portal shows a feed picker only for feeds the template offers.
        options["feed_types_offered"] = bool(feed_type_rows)
        if feed_type_rows:
            options["feed_types"] = [
                {
                    "value": r.power_feed_type,
                    "label": r.power_feed_type,
                    "is_default": bool(r.is_default),
                }
                for r in feed_type_rows if r.power_feed_type
            ]
        else:
            options["feed_types"] = _get_feed_types()

        # PCB Finish
        pcb_fin_rows = grouped.get("PCB Finish", [])
        if pcb_fin_rows:
            options["pcb_finishes"] = [
                {
                    "value": r.pcb_finish,
                    "label": r.pcb_finish,
                    "is_default": bool(r.is_default),
                    "msrp_adder": r.msrp_adder or 0,
                }
                for r in pcb_fin_rows if r.pcb_finish
            ]
        else:
            pcb_fin_set = sorted({s.pcb_finish for s in tape_specs if s.pcb_finish})
            options["pcb_finishes"] = [{"value": f, "label": f} for f in pcb_fin_set]

    # ── LED Neon specific options ─────────────────────────────────────
    if is_neon:
        # IP Rating
        ip_rows = grouped.get("IP Rating", [])
        if ip_rows:
            options["ip_ratings"] = [
                {
                    "value": r.ip_rating,
                    "label": r.ip_rating,
                    "is_default": bool(r.is_default),
                }
                for r in ip_rows if r.ip_rating
            ]
        else:
            options["ip_ratings"] = _get_ip_ratings()

        # Power Feed Type — only the feeds the template offers (e.g. Soldered-End, DC-Jack)
        neon_feed_rows = grouped.get("Power Feed Type", [])
        options["feed_types_offered"] = bool(neon_feed_rows)
        options["feed_types"] = [
            {
                "value": r.power_feed_type,
                "label": r.power_feed_type,
                "is_default": bool(r.is_default),
                "msrp_adder": r.msrp_adder or 0,
            }
            for r in neon_feed_rows if r.power_feed_type
        ]

        # Feed Direction — split into start and end lists
        fd_rows = grouped.get("Feed Direction", [])
        if fd_rows:
            start_dirs = []
            end_dirs = []
            for r in fd_rows:
                if not r.feed_direction:
                    continue
                entry = {
                    "value": r.feed_direction,
                    "label": r.feed_direction,
                    "is_default": bool(r.is_default),
                }
                position = getattr(r, "feed_position", None) or "Both"
                if position in ("Both", "Start"):
                    start_dirs.append(entry)
                if position in ("Both", "End"):
                    end_dirs.append(entry)
            options["start_feed_directions"] = start_dirs
            options["end_feed_directions"] = end_dirs
            # Keep combined list for backward compatibility
            options["feed_directions"] = [
                {
                    "value": r.feed_direction,
                    "label": r.feed_direction,
                    "is_default": bool(r.is_default),
                }
                for r in fd_rows if r.feed_direction
            ]
        else:
            all_dirs = _get_feed_directions()
            options["feed_directions"] = all_dirs
            options["start_feed_directions"] = all_dirs
            options["end_feed_directions"] = all_dirs

        # Finish
        fin_rows = grouped.get("Finish", [])
        if fin_rows:
            options["finishes"] = [
                {
                    "value": r.finish,
                    "label": r.finish,
                    "is_default": bool(r.is_default),
                    "msrp_adder": r.msrp_adder or 0,
                }
                for r in fin_rows if r.finish
            ]
        else:
            finishes = sorted({s.pcb_finish for s in tape_specs if s.pcb_finish})
            options["finishes"] = [{"value": f, "label": f} for f in finishes]

        # Endcap Style
        ec_rows = grouped.get("Endcap Style", [])
        if ec_rows:
            options["endcap_styles"] = [
                {
                    "value": r.endcap_style,
                    "label": r.endcap_style,
                    "is_default": bool(r.is_default),
                    "msrp_adder": r.msrp_adder or 0,
                }
                for r in ec_rows if r.endcap_style
            ]

    return options


def _get_template_allowed_values(template_name: str, option_type: str, field_name: str) -> set:
    """Get the set of allowed values for an option_type from a template's allowed_options."""
    rows = frappe.get_all(
        "ilL-Child-Tape-Neon-Allowed-Option",
        filters={
            "parent": template_name,
            "parenttype": "ilL-Tape-Neon-Template",
            "option_type": option_type,
            "is_active": 1,
        },
        fields=[field_name],
        ignore_permissions=True,
    )
    return {getattr(r, field_name, None) or r.get(field_name) for r in rows} - {None, ""}


def _attribute_rows(doctype: str, names, fields: list) -> list:
    """The existing ``doctype`` rows named in ``names``, read in one query (plan 6.5).

    Callers sort the result, so order is not significant. Unknown names are skipped,
    as the per-name ``get_value`` lookups this replaces did.
    """
    names = [n for n in set(names or ()) if n]
    if not names:
        return []
    query_fields = list(fields) if "name" in fields else ["name", *fields]
    return frappe.get_all(
        doctype, filters={"name": ["in", names]}, fields=query_fields, ignore_permissions=True,
    )


def _resolve_attribute_list(doctype: str, names: set, fields: list) -> list:
    """Resolve a set of attribute names into detailed option dicts."""
    if not names:
        return []

    result = []
    for data in _attribute_rows(doctype, names, fields):
        if data:
            entry = {"value": data.name, "label": data.name}
            for f in fields:
                if f == "name":
                    continue
                key = "numeric_value" if f == "value" else f
                entry[key] = data.get(f)
            result.append(entry)

    # Sort by kelvin (CCT), numeric_value (Output), or name
    if "kelvin" in fields:
        return sorted(result, key=lambda x: x.get("kelvin") or 0)
    if "value" in fields:
        return sorted(result, key=lambda x: x.get("numeric_value") or 0)
    return sorted(result, key=lambda x: x.get("label", ""))


def _resolve_root_configured_tape_neon(name: str | None) -> str | None:
    """Walk the ``parent_configured_tape_neon`` chain (max 16 hops) to return
    the root ancestor.  Defends against accidental cycles.
    """
    if not name:
        return None
    current = name
    visited: set[str] = set()
    for _ in range(16):
        if current in visited:
            break
        visited.add(current)
        parent = frappe.db.get_value(
            "ilL-Configured-Tape-Neon", current, "parent_configured_tape_neon"
        )
        if not parent:
            return current
        current = parent
    return current


@frappe.whitelist()
@template_scoped("ilL-Tape-Neon-Template", "tape_neon_template")
def select_driver_plan_for_tape_neon(tape_neon_template: str, runs_count: int, total_watts: float,
    tape_offering_doc=None, dimming_protocol_code: str | None = None, run_loads=None) -> tuple:
    from illumenate_lighting.illumenate_lighting.api.tape_neon_power import select_plan
    return select_plan(tape_neon_template, runs_count, total_watts, tape_offering_doc, dimming_protocol_code, run_loads)


def _power_allocation(sel, power_allocation):
    """Canonical supply allocation mode, taken off the selections so it never enters their identity.

    The grouped mode is recorded on the driver plan instead, which the build snapshot pins.
    """
    from illumenate_lighting.illumenate_lighting.api.power_planner import allocation_mode

    embedded = sel.pop("power_allocation", None) if isinstance(sel, dict) else None
    return allocation_mode(power_allocation if power_allocation not in (None, "") else embedded)


def _tape_neon_snapshot(template, validation_result, is_neon):
    """One snapshot for previews and saves; no writes or client-supplied build data."""
    sel = validation_result.get("selections", {})
    computed = validation_result.get("computed", {})
    resolved = validation_result.get("resolved_items", {})

    product_category = validation_result.get("product_category", "LED Neon" if is_neon else "LED Tape")
    template_code = template.template_code if template else "__direct__"

    # Build a deterministic hash of the configuration
    hash_parts = [
        template_code,
        product_category,
        resolved.get("tape_spec", ""),
        resolved.get("tape_offering", ""),
        sel.get("cct", ""),
        sel.get("output_level", ""),
    ]

    # Include any active max run length override so configurations that differ
    # only by the override resolve to distinct records.
    if computed.get("override_max_run_ft_active") and computed.get("override_max_run_ft") is not None:
        hash_parts.append(f"override:{float(computed.get('override_max_run_ft'))}")

    if is_neon:
        hash_parts.extend([
            sel.get("finish", ""),
        ])
        if sel.get("feed_type"):
            # Recorded only when chosen, so existing neon builds keep their identity.
            hash_parts.append(f"feed:{sel.get('feed_type')}")
        # Include segment details in hash
        segments = computed.get("segments", [])
        for seg in segments:
            hash_parts.extend([
                str(seg.get("segment_index", "")),
                seg.get("ip_rating", ""),
                seg.get("start_feed_direction", ""),
                str(seg.get("start_lead_length_inches", "")),
                str(seg.get("manufacturable_length_mm", "")),
                seg.get("end_feed_direction", ""),
                str(seg.get("end_feed_length_inches", "")),
            ])
    else:
        hash_parts.extend([
            sel.get("environment_rating", ""),
            sel.get("feed_type", ""),
            str(sel.get("lead_length_inches", "")),
            str(computed.get("manufacturable_length_mm", "")),
        ])
        # Include jumper-chained segment details so two configurations with the
        # same total length but different segment layouts stay distinct.
        tape_segments = computed.get("segments", [])
        if len(tape_segments) > 1:
            for seg in tape_segments:
                hash_parts.extend([
                    str(seg.get("segment_index", "")),
                    str(seg.get("manufacturable_length_mm", "")),
                    seg.get("end_type", ""),
                    seg.get("end_feed_direction", "") or "",
                    str(seg.get("end_feed_length_inches", "")),
                ])

    build_snapshot = {
        "schema_version": 2, "engine_version": "tape-neon-2", "engineering_inputs": hash_parts,
        # The customer-facing part number is part of the identity, so a changed
        # numbering scheme yields a new build instead of reusing an old-format record.
        "part_number": validation_result.get("part_number"),
        "selections": {k: v for k, v in sel.items() if not any(t in k for t in ("price", "msrp", "cost"))},
        "computed": {k: v for k, v in computed.items() if not any(t in k for t in ("price", "msrp", "cost"))},
        "include_power_supply": parse_bool(validation_result.get("include_power_supply"), default=True),
        "dimming_protocol_code": validation_result.get("dimming_protocol_code"),
        "segments": computed.get("segments") or [], "runs": computed.get("runs") or [],
        "resolved_items": resolved,
        "components": validation_result["components"], "cables": validation_result["cables"],
        "engineering_sources": validation_result["engineering_sources"],
        "dependencies": {
            "template": template.name if template else None,
            "tape_engineering": frappe.db.get_value("ilL-Spec-LED Tape", resolved.get("tape_spec"),
                ["input_voltage", "input_protocol", "watts_per_foot", "cut_increment_mm",
                 "voltage_drop_max_run_length_ft", "is_free_cutting"], as_dict=True),
        },
    }
    return build_snapshot


def _stamp_build_preview(result, template_name, is_neon):
    template = frappe.get_doc("ilL-Tape-Neon-Template", template_name) if template_name else None
    build = _tape_neon_snapshot(template, result, is_neon)
    result.update(build_snapshot=build, candidate_config_hash=fingerprint(build), candidate_part_number=result.get("part_number"))


def _create_or_reuse_configured_tape_neon(
    template,
    validation_result,
    is_neon: bool,
    parent_configured_tape_neon: str | None = None,
    variant_origin: str | None = None,
) -> str:
    """
    Create an ilL-Configured-Tape-Neon record (or reuse an existing one
    with the same config_hash).

    Args:
        template: Template dict (from frappe.get_all), or None for non-template path
        validation_result: The validated configuration result dict
        is_neon: True if LED Neon, False if LED Tape

    Returns:
        The name of the ilL-Configured-Tape-Neon record
    """
    import hashlib

    sel = validation_result.get("selections", {})
    computed = validation_result.get("computed", {})
    resolved = validation_result.get("resolved_items", {})
    product_category = validation_result.get("product_category", "LED Neon" if is_neon else "LED Tape")
    build_snapshot = _tape_neon_snapshot(template, validation_result, is_neon)
    hash_parts = build_snapshot["engineering_inputs"]
    config_hash = fingerprint(build_snapshot)
    if template:
        frappe.db.sql("select name from `tabilL-Tape-Neon-Template` where name=%s for update", template.name)
    else:
        frappe.db.sql("select name from `tabilL-Spec-LED Tape` where name=%s for update", resolved["tape_spec"])
    existing = frappe.db.get_value("ilL-Configured-Tape-Neon", {"config_hash": config_hash}, "name")
    if existing:
        from illumenate_lighting.illumenate_lighting.api.tape_neon_build import snapshot
        snapshot(frappe.get_doc("ilL-Configured-Tape-Neon", existing))
        return existing

    # Variant branch: caller is creating a modified-of-existing record.  Skip
    # the existing-by-hash reuse so historical orders pinned to the parent
    # stay untouched, append a -V(XXXX) suffix to the part number, and link
    # to the root ancestor.
    is_variant = bool(parent_configured_tape_neon)
    variant_suffix = ""
    root_parent = None
    if is_variant:
        variant_suffix = hashlib.sha256("|".join(hash_parts).encode()).hexdigest()[:4].upper()
        root_parent = _resolve_root_configured_tape_neon(parent_configured_tape_neon)
    else:
        # Check for existing record with same hash
        existing = frappe.db.get_value(
            "ilL-Configured-Tape-Neon",
            {"config_hash": config_hash},
            "name",
        )
        if existing:
            return existing

    # Create new configured record
    base_part_number = validation_result.get("part_number", "")
    final_part_number = (
        f"{base_part_number}-V({variant_suffix})" if is_variant and variant_suffix else base_part_number
    )
    doc_data = {
        "doctype": "ilL-Configured-Tape-Neon",
        "config_hash": config_hash,
        "part_number": final_part_number,
        "product_category": product_category,
        "tape_neon_template": template.name if template else None,
        "engine_version": "tape-neon-2",
        "build_schema_version": 2,
        "build_snapshot_json": canonical_json(build_snapshot),
        "include_power_supply": int(build_snapshot["include_power_supply"]),
        "power_plan_json": canonical_json(resolved.get("driver_plan") or {}),
        "tape_spec": resolved.get("tape_spec"),
        "tape_offering": resolved.get("tape_offering"),
        "cct": sel.get("cct"),
        "output_level": sel.get("output_level"),
        "build_description": validation_result.get("build_description", ""),
    }
    if is_variant:
        doc_data["parent_configured_tape_neon"] = root_parent
        doc_data["variant_suffix"] = variant_suffix
        if variant_origin:
            doc_data["variant_origin"] = variant_origin
    elif variant_origin:
        doc_data["variant_origin"] = variant_origin

    if is_neon:
        doc_data["finish"] = sel.get("finish")
        doc_data["feed_type"] = sel.get("feed_type")
        doc_data["total_segments"] = computed.get("segment_count", 0)
        doc_data["assembly_mode"] = "ASSEMBLED"
        doc_data["requested_length_mm"] = computed.get("total_requested_length_mm", 0)
        doc_data["manufacturable_length_mm"] = computed.get("total_manufacturable_length_mm", 0)
        doc_data["total_watts"] = computed.get("total_watts", 0)

        # Add segments
        segments = computed.get("segments", [])
        doc_data["segments"] = []
        for seg in segments:
            doc_data["segments"].append({
                "segment_index": seg.get("segment_index"),
                "ip_rating": seg.get("ip_rating"),
                "requested_length_mm": seg.get("requested_length_mm", 0),
                "manufacturable_length_mm": seg.get("manufacturable_length_mm", 0),
                "difference_mm": seg.get("difference_mm", 0),
                "start_feed_direction": seg.get("start_feed_direction"),
                "start_lead_length_inches": seg.get("start_lead_length_inches", 0),
                "end_feed_direction": seg.get("end_feed_direction"),
                "end_cable_length_inches": seg.get("end_feed_length_inches", 0),
                "end_type": seg.get("end_type", "Endcap"),
            })
    else:
        doc_data["environment_rating"] = sel.get("environment_rating")
        doc_data["feed_type"] = sel.get("feed_type")
        doc_data["lead_length_inches"] = sel.get("lead_length_inches")
        doc_data["requested_length_mm"] = computed.get("requested_length_mm", 0)
        doc_data["manufacturable_length_mm"] = computed.get("manufacturable_length_mm", 0)
        doc_data["difference_mm"] = computed.get("difference_mm", 0)
        doc_data["total_watts"] = computed.get("total_watts", 0)
        doc_data["assembly_mode"] = sel.get("ordering_mode") or "ASSEMBLED"

        # Persist jumper-chained tape segments.  Single-segment tape keeps the
        # historical shape (no child rows) so existing records are unaffected.
        tape_segments = computed.get("segments", [])
        doc_data["total_segments"] = len(tape_segments) or 1
        if len(tape_segments) > 1:
            doc_data["segments"] = [
                {
                    "segment_index": seg.get("segment_index"),
                    "requested_length_mm": seg.get("requested_length_mm", 0),
                    "manufacturable_length_mm": seg.get("manufacturable_length_mm", 0),
                    "difference_mm": seg.get("difference_mm", 0),
                    "start_feed_direction": _valid_feed_direction(seg.get("start_feed_direction")),
                    "start_lead_length_inches": seg.get("start_lead_length_inches", 0),
                    "end_feed_direction": _valid_feed_direction(seg.get("end_feed_direction")),
                    "end_cable_length_inches": seg.get("end_feed_length_inches", 0),
                    "end_type": seg.get("end_type", "Endcap"),
                }
                for seg in tape_segments
            ]

    doc_data["cut_increment_mm"] = computed.get("cut_increment_mm", 0)
    doc_data["is_free_cutting"] = computed.get("is_free_cutting", False)
    doc_data["watts_per_foot"] = computed.get("watts_per_foot", 0)

    # Persist max run length override when supplied
    if computed.get("override_max_run_ft_active") and computed.get("override_max_run_ft") is not None:
        doc_data["override_max_run_ft_enabled"] = 1
        doc_data["override_max_run_ft"] = float(computed.get("override_max_run_ft"))
    else:
        doc_data["override_max_run_ft_enabled"] = 0
        doc_data["override_max_run_ft"] = 0

    # Resolved items
    doc_data["tape_item"] = resolved.get("tape_item")
    doc_data["leader_cable_item"] = resolved.get("leader_cable_item")

    from illumenate_lighting.illumenate_lighting.api.tape_neon_pricing import price_result
    if not frappe.flags.get("ill_product_download"):
        price_result(validation_result, template.name if template else None)
    pricing = {"adder_breakdown": []}

    # Store pricing snapshot as child table rows
    import datetime
    doc_data["pricing_snapshot"] = [{
        "msrp_unit": computed.get("total_price_msrp", 0),
        "tier_unit": computed.get("total_price_tier", 0),
        "adder_breakdown_json": json.dumps(pricing.get("adder_breakdown", [])),
        "timestamp": datetime.datetime.now().isoformat(),
    }]

    # ── Mounting accessory fields (Phase 5c) ──────────────────────────
    if sel.get("mounting_accessory_item"):
        doc_data["include_mounting_accessory"] = 1
        doc_data["mounting_accessory_item"] = sel["mounting_accessory_item"]
        doc_data["mounting_accessory_qty"] = int(sel.get("mounting_accessory_qty", 0))
        doc_data["mounting_accessory_unit_msrp"] = float(sel.get("mounting_accessory_unit_msrp", 0))
        doc_data["mounting_accessory_total_msrp"] = float(sel.get("mounting_accessory_total_msrp", 0))

    logger = frappe.logger("tape_neon_configurator", allow_site=True)
    logger.info(
        f"_create_or_reuse_configured_tape_neon: About to insert doc. "
        f"tape_neon_template={doc_data.get('tape_neon_template')!r}, "
        f"template.name={template.name if template else None!r}, "
        f"config_hash={config_hash}"
    )

    doc = frappe.get_doc(doc_data)
    doc.flags.tape_engine_write = True
    doc.insert(ignore_permissions=True)

    return doc.name


# ═══════════════════════════════════════════════════════════════════════
# PRIVATE HELPERS
# ═══════════════════════════════════════════════════════════════════════


def _compute_run_split(
    tape_length_mm: float,
    watts_per_ft: float,
    voltage_drop_max_run_ft: float,
    cut_increment_mm: float,
    is_free_cutting: bool = False,
    override_max_run_ft: float | None = None,
) -> dict:
    """
    Compute run-splitting plan for a tape length that may exceed the max run.

    Mirrors the linear fixture engine's Task 3.3 logic but distributes length
    as equally as possible across runs (instead of full-runs-then-remainder).

    Max run is the lesser of:
      - Power supply limit: MAX_WATTS_PER_RUN / watts_per_ft  (converted to mm)
      - Voltage drop limit: voltage_drop_max_run_length_ft     (converted to mm)

    When the tape length exceeds max run, the tape is split into
    ceil(tape_length / max_run) equal-length segments.  Each segment is
    snapped to the tape's cut increment so the total still equals the
    manufacturable tape length.

    Returns dict with:
        runs_count, runs[], max_run_ft_by_watts, max_run_ft_by_voltage_drop,
        max_run_ft_effective
    """
    # -- Compute max run limits (same formulas as configurator_engine) --
    if watts_per_ft > 0:
        max_run_ft_by_watts = MAX_WATTS_PER_RUN / watts_per_ft
    else:
        max_run_ft_by_watts = float("inf")

    max_run_ft_by_voltage_drop_val = None
    if voltage_drop_max_run_ft and voltage_drop_max_run_ft > 0:
        max_run_ft_by_voltage_drop_val = voltage_drop_max_run_ft
        max_run_ft_effective = min(max_run_ft_by_watts, voltage_drop_max_run_ft)
    else:
        max_run_ft_effective = max_run_ft_by_watts

    # User override: replaces both the watts and voltage-drop limits entirely.
    override_max_run_ft_active = False
    if override_max_run_ft is not None and override_max_run_ft > 0:
        max_run_ft_effective = float(override_max_run_ft)
        override_max_run_ft_active = True

    max_run_mm = (
        max_run_ft_effective * MM_PER_FOOT
        if max_run_ft_effective != float("inf")
        else float("inf")
    )

    # -- Determine how many runs are needed --
    if tape_length_mm <= 0:
        return {
            "runs_count": 0,
            "runs": [],
            "max_run_ft_by_watts": (
                round(max_run_ft_by_watts, 2)
                if max_run_ft_by_watts != float("inf") else None
            ),
            "max_run_ft_by_voltage_drop": (
                round(max_run_ft_by_voltage_drop_val, 2)
                if max_run_ft_by_voltage_drop_val else None
            ),
            "max_run_ft_effective": (
                round(max_run_ft_effective, 2)
                if max_run_ft_effective != float("inf") else None
            ),
            "override_max_run_ft_active": override_max_run_ft_active,
        }

    if max_run_mm != float("inf") and max_run_mm > 0 and tape_length_mm > max_run_mm:
        runs_count = math.ceil(tape_length_mm / max_run_mm)
    else:
        runs_count = 1

    # -- Distribute tape equally across runs, snapping to cut increment --
    runs = []
    if runs_count == 1:
        run_watts = (tape_length_mm / MM_PER_FOOT) * watts_per_ft
        runs.append({
            "run_index": 1,
            "run_len_mm": round(tape_length_mm, 1),
            "run_len_in": round(tape_length_mm / MM_PER_INCH, 2),
            "run_len_ft": round(tape_length_mm / MM_PER_FOOT, 2),
            "run_watts": round(run_watts, 2),
        })
    else:
        effective_increment = cut_increment_mm if (not is_free_cutting and cut_increment_mm > 0) else 0

        if effective_increment > 0:
            # Snap each run to cut increment, distribute remainder evenly
            total_increments = round(tape_length_mm / effective_increment)
            base_increments_per_run = total_increments // runs_count
            extra_increment_runs = total_increments % runs_count
            # First `extra_increment_runs` runs get one extra increment
            for i in range(runs_count):
                if i < extra_increment_runs:
                    run_len = (base_increments_per_run + 1) * effective_increment
                else:
                    run_len = base_increments_per_run * effective_increment
                run_watts = (run_len / MM_PER_FOOT) * watts_per_ft
                runs.append({
                    "run_index": i + 1,
                    "run_len_mm": round(run_len, 1),
                    "run_len_in": round(run_len / MM_PER_INCH, 2),
                    "run_len_ft": round(run_len / MM_PER_FOOT, 2),
                    "run_watts": round(run_watts, 2),
                })
        else:
            # Free-cutting: simple equal division (no snap needed)
            run_len = tape_length_mm / runs_count
            for i in range(runs_count):
                run_watts = (run_len / MM_PER_FOOT) * watts_per_ft
                runs.append({
                    "run_index": i + 1,
                    "run_len_mm": round(run_len, 1),
                    "run_len_in": round(run_len / MM_PER_INCH, 2),
                    "run_len_ft": round(run_len / MM_PER_FOOT, 2),
                    "run_watts": round(run_watts, 2),
                })

    return {
        "runs_count": runs_count,
        "runs": runs,
        "max_run_ft_by_watts": (
            round(max_run_ft_by_watts, 2)
            if max_run_ft_by_watts != float("inf") else None
        ),
        "max_run_ft_by_voltage_drop": (
            round(max_run_ft_by_voltage_drop_val, 2)
            if max_run_ft_by_voltage_drop_val else None
        ),
        "max_run_ft_effective": (
            round(max_run_ft_effective, 2)
            if max_run_ft_effective != float("inf") else None
        ),
        "override_max_run_ft_active": override_max_run_ft_active,
    }


def _template_tape_category(tape_neon_template: str | None) -> str:
    """The tape category (LED Tape or COB Tape) a tape configuration builds.

    Taken from the template so a COB Tape template's builds, Items and schedule
    lines are COB Tape; LED Tape without a template or for any other value.
    """
    if not tape_neon_template:
        return LED_TAPE
    category = frappe.db.get_value("ilL-Tape-Neon-Template", tape_neon_template, "product_category")
    return category if is_tape_category(category) else LED_TAPE


def _parse_tape_length(sel: dict) -> Optional[float]:
    """Parse the tape length from user selections into millimeters."""
    unit = sel.get("tape_length_unit", "in")
    return dealer_length_mm(
        unit if unit in ("ft", "ft_in") else "in",
        sel.get("tape_length_value"),
        sel.get("tape_length_feet"),
        sel.get("tape_length_inches"),
    )


def _normalize_tape_segments(sel: dict, segments: list | None) -> list:
    """
    Normalise a LED Tape configuration into a list of segments.

    LED Tape used to be modelled as a single continuous run whose length lived
    directly on `selections`.  The configurator can now chain runs together
    with jumper cables and sends a `segments` array instead.  Both shapes are
    reduced to the same list so the single-segment path behaves exactly as
    before (Bulk Reels and other legacy callers never send segments).
    """
    if segments:
        normalized = []
        for idx, raw in enumerate(segments):
            seg = dict(raw or {})
            if idx == 0:
                # The first segment's feed comes from the top-level selections
                # when the caller did not repeat it on the segment itself.
                if not seg.get("start_feed_direction"):
                    seg["start_feed_direction"] = sel.get("feed_direction") or ""
                if seg.get("start_lead_length_inches") in (None, ""):
                    seg["start_lead_length_inches"] = sel.get("lead_length_inches") or 0
            normalized.append(seg)
        return normalized

    return [{
        "tape_length_value": sel.get("tape_length_value"),
        "tape_length_unit": sel.get("tape_length_unit", "in"),
        "tape_length_feet": sel.get("tape_length_feet"),
        "tape_length_inches": sel.get("tape_length_inches"),
        "start_feed_direction": sel.get("feed_direction") or "",
        "start_lead_length_inches": sel.get("lead_length_inches") or 0,
        "end_type": sel.get("end_type") or "Endcap",
        "end_feed_direction": sel.get("end_feed_direction") or "",
        "end_feed_length_inches": sel.get("end_feed_length_inches") or 0,
    }]


def _parse_neon_fixture_length(seg: dict) -> Optional[float]:
    """Parse a neon segment's fixture length into millimeters."""
    unit = seg.get("fixture_length_unit", "in")
    return dealer_length_mm(
        unit if unit in ("ft", "ft_in") else "in",
        seg.get("fixture_length_value"),
        seg.get("fixture_length_feet"),
        seg.get("fixture_length_inches"),
    )


def _find_matching_tape_spec(
    product_category: str,
    pcb_mounting: str = None,
    pcb_finish: str = None,
) -> Optional[Any]:
    """Find an ilL-Spec-LED Tape matching the given filters (returns first match)."""
    specs = _find_all_matching_tape_specs(product_category, pcb_mounting, pcb_finish)
    return specs[0] if specs else None


# Fields every tape spec lookup in this module needs.
_TAPE_SPEC_FIELDS = [
    "name", "item", "led_package", "input_voltage",
    "watts_per_foot", "cut_increment_mm", "is_free_cutting",
    "pcb_mounting", "pcb_finish", "lumens_per_foot",
    "leader_cable_item", "voltage_drop_max_run_length_ft",
]


def _get_template_spec_context(
    template_name: str,
    environment_rating: str = None,
) -> dict:
    """Resolve an ilL-Tape-Neon-Template's allowed tape specs in preference order.

    Returns ``{"spec_names", "env_spec_names", "free_cutting"}``:
      - ``spec_names``     – every allowed spec, ordered
      - ``env_spec_names`` – narrowed to *environment_rating* (rows with no
        rating always qualify); empty when no allowed spec serves that
        environment.  Identical to ``spec_names`` when no rating is given.
      - ``free_cutting``   – the template-level override flag

    A spec tagged for another environment is never substituted: the rating is
    the tape's IP rating (Dry 20 / Damp 54 / Wet 67), so falling back would
    build e.g. an IP20 tape for a Damp request under a Damp part number.

    Ordering puts ``is_default`` rows first, then the template's
    ``default_tape_spec``, then child-table order.  Callers pass the list to
    ``_find_matching_tape_offering``, which treats it as a preference order.
    """
    meta = frappe.db.get_value(
        "ilL-Tape-Neon-Template",
        template_name,
        ["is_free_cutting", "default_tape_spec"],
        as_dict=True,
    ) or {}
    rows = frappe.get_all(
        "ilL-Child-Tape-Neon-Allowed-Spec",
        filters={"parent": template_name, "parenttype": "ilL-Tape-Neon-Template"},
        fields=["tape_spec", "environment_rating", "is_default"],
        order_by="idx asc",
        ignore_permissions=True,
    )
    rows = [r for r in rows if r.tape_spec]
    default_spec = meta.get("default_tape_spec")

    def _order(spec_rows):
        ordered = []
        for row in spec_rows:
            if row.tape_spec not in ordered:
                ordered.append(row.tape_spec)
        lead = [r.tape_spec for r in spec_rows if r.is_default]
        if default_spec:
            lead.append(default_spec)
        for name in reversed(lead):
            if name in ordered:
                ordered.remove(name)
                ordered.insert(0, name)
        return ordered

    spec_names = _order(rows)
    if not spec_names and default_spec:
        # Mirrors get_tape_neon_template_init: an empty allowed-spec table
        # still resolves through the template's default spec.
        spec_names = [default_spec]
    spec_names = enabled_tape_specs(spec_names)

    env_spec_names = spec_names
    if environment_rating and rows:
        env_spec_names = enabled_tape_specs(_order([
            r for r in rows
            if not r.environment_rating or r.environment_rating == environment_rating
        ]))

    return {
        "spec_names": spec_names,
        "env_spec_names": env_spec_names,
        "free_cutting": bool(meta.get("is_free_cutting")),
    }


# Families whose tape offerings carry one generic CCT (e.g. "Tunable White")
# instead of the individual CCTs the user picks from.  Mirrors
# configurator_engine.MULTI_CCT_SPECTRUM_TYPES.
_MULTI_CCT_SPECTRUM_TYPES = {
    "Tunable White", "Dim to Warm", "RGB+TW", "RGBTW", "RGB+W", "RGBW",
}


def _has_multi_cct_package(specs: list) -> bool:
    """True when any of *specs* belongs to a multi-CCT LED package."""
    for pkg in {s.led_package for s in specs if s.led_package}:
        spectrum = frappe.db.get_value(
            "ilL-Attribute-LED Package", pkg, "spectrum_type"
        ) or ""
        if spectrum in _MULTI_CCT_SPECTRUM_TYPES:
            return True
    return False


def _search_offering_plan(plan: list, output_level: str, logger, log_prefix: str):
    """Run an ordered ``(candidate_specs, cct, label)`` search plan.

    Returns the first ``(offering, candidate_specs)`` hit, or ``(None, [])``.
    """
    for candidates, cct, label in plan:
        if not candidates:
            continue
        offering = _find_matching_tape_offering(
            tape_spec_name=[s.name for s in candidates],
            cct=cct,
            output_level=output_level,
        )
        if offering:
            logger.info(f"{log_prefix}: found offering via {label}: {offering.name}")
            return offering, candidates
    return None, []


def _find_all_matching_tape_specs(
    product_category: str | tuple,
    pcb_mounting: str = None,
    pcb_finish: str = None,
) -> list:
    """Find all ilL-Spec-LED Tape records matching the given filters.

    *product_category* is one spec category or a tuple of them (see
    ``spec_categories_for``).
    """
    logger = frappe.logger("tape_neon_configurator", allow_site=True)
    category_filter = ["in", list(product_category)] if isinstance(product_category, tuple | list) else product_category
    filters: dict[str, Any] = {"product_category": category_filter}
    if pcb_mounting:
        filters["pcb_mounting"] = pcb_mounting
    if pcb_finish:
        filters["pcb_finish"] = pcb_finish

    logger.info(f"_find_all_matching_tape_specs: filters={filters}")

    specs = frappe.get_all(
        "ilL-Spec-LED Tape",
        filters=filters,
        fields=[
            "name", "item", "led_package", "input_voltage",
            "watts_per_foot", "cut_increment_mm", "is_free_cutting",
            "pcb_mounting", "pcb_finish", "lumens_per_foot",
            "leader_cable_item", "voltage_drop_max_run_length_ft",
        ],
        order_by="name asc",
    )
    specs = enabled_rows(specs, "item")
    if not specs:
        # Log all available specs for debugging
        all_specs = frappe.get_all(
            "ilL-Spec-LED Tape",
            filters={"product_category": category_filter},
            fields=["name", "pcb_mounting", "pcb_finish"],
        )
        logger.warning(
            f"_find_all_matching_tape_specs: No match for {filters}. "
            f"Available specs for {product_category}: {all_specs}"
        )
    return specs


def _find_matching_tape_offering(
    tape_spec_name,
    cct: str = None,
    output_level: str = None,
) -> Optional[Any]:
    """Find an ilL-Rel-Tape Offering matching the tape spec(s), CCT and output.

    Args:
        tape_spec_name: A single spec name (str) or list of spec names.  When a
            list is given its order is the preference order — the offering whose
            tape spec appears earliest wins.
        cct: CCT attribute name to filter on.
        output_level: Output level attribute name to filter on.
    """
    logger = frappe.logger("tape_neon_configurator", allow_site=True)
    # Accept either a single name or a list of names
    spec_rank = None
    if isinstance(tape_spec_name, list):
        spec_filter = ["in", tape_spec_name]
        spec_rank = {name: idx for idx, name in enumerate(tape_spec_name)}
    else:
        spec_filter = tape_spec_name
    filters: dict[str, Any] = {"tape_spec": spec_filter, "is_active": 1}
    if cct:
        filters["cct"] = cct
    if output_level:
        filters["output_level"] = output_level

    logger.info(f"_find_matching_tape_offering: filters={filters}")

    offerings = frappe.get_all(
        "ilL-Rel-Tape Offering",
        filters=filters,
        fields=[
            "name", "tape_spec", "cct", "cri", "sdcm", "led_package",
            "output_level", "cut_increment_mm_override",
        ],
        # A ranked list needs every candidate so the preferred spec can win.
        **({} if spec_rank else {"limit": 1}),
    )
    if not offerings:
        # Log all available offerings for debugging
        all_offerings = frappe.get_all(
            "ilL-Rel-Tape Offering",
            filters={"tape_spec": spec_filter, "is_active": 1},
            fields=["name", "cct", "output_level", "tape_spec"],
        )
        logger.warning(
            f"_find_matching_tape_offering: No match for {filters}. "
            f"Available offerings for {tape_spec_name}: {all_offerings}"
        )
        return None
    if spec_rank and len(offerings) > 1:
        offerings.sort(
            key=lambda o: (spec_rank.get(o.tape_spec, len(spec_rank)), o.name)
        )
    return offerings[0]


def _get_environment_ratings_for_tape_offerings(tape_offerings, spec_names) -> list:
    """Get environment ratings from template-level tape offering rows (if any exist)."""
    # For standalone tape products, environment may come from the template's
    # allowed_tape_offerings child rows.  If none, return a default set.
    env_names = set()

    # Check if any fixture templates reference these tape specs
    template_rows = frappe.get_all(
        "ilL-Child-Template-Allowed-TapeOffering",
        filters={"tape_offering": ["in", [o.name for o in tape_offerings]]},
        fields=["environment_rating"],
        ignore_permissions=True,
    )
    for row in template_rows:
        if row.environment_rating:
            env_names.add(row.environment_rating)

    if not env_names:
        # Fallback: get all active environment ratings
        all_envs = frappe.get_all(
            "ilL-Attribute-Environment Rating",
            filters={"is_active": 1} if frappe.db.has_column("ilL-Attribute-Environment Rating", "is_active") else {},
            fields=["name", "code", "notes"],
            order_by="name asc",
            ignore_permissions=True,
        )
        return [{"value": e.name, "label": e.name, "code": e.get("code")} for e in all_envs]

    result = []
    for env in _attribute_rows("ilL-Attribute-Environment Rating", env_names, ["name", "code", "notes"]):
        if env:
            result.append({"value": env.name, "label": env.name, "code": env.get("code")})
    return sorted(result, key=lambda x: x["label"])


def _collect_attribute_options(offerings, field_name, doctype, fields) -> list:
    """Collect unique attribute options from tape offerings."""
    values = {getattr(o, field_name, None) or o.get(field_name) for o in offerings}
    values.discard(None)
    values.discard("")

    result = []
    for data in _attribute_rows(doctype, values, fields):
        if data:
            entry = {"value": data.name, "label": data.name}
            for f in fields:
                if f == "name":
                    continue
                # Avoid overwriting 'value' (the option ID) with the
                # doctype's own 'value' field (e.g. Output Level numeric).
                key = "numeric_value" if f == "value" else f
                entry[key] = data.get(f)
            result.append(entry)

    # Sort by kelvin (CCT), numeric_value (Output), or name
    if "kelvin" in fields:
        return sorted(result, key=lambda x: x.get("kelvin") or 0)
    if "value" in fields:
        return sorted(result, key=lambda x: x.get("numeric_value") or 0)
    return sorted(result, key=lambda x: x.get("label", ""))


def _template_feed_types(tape_neon_template) -> list:
    """Active Power Feed Type names a tape/neon template offers, default first."""
    if not tape_neon_template:
        return []
    rows = frappe.get_all(
        "ilL-Child-Tape-Neon-Allowed-Option",
        filters={
            "parent": tape_neon_template,
            "parenttype": "ilL-Tape-Neon-Template",
            "option_type": "Power Feed Type",
            "is_active": 1,
        },
        fields=["power_feed_type", "is_default", "idx"],
        order_by="idx asc",
        ignore_permissions=True,
    )
    names = [r.power_feed_type for r in rows if r.power_feed_type]
    defaults = [r.power_feed_type for r in rows if r.power_feed_type and r.is_default]
    return list(dict.fromkeys(defaults[:1] + names))


def _resolve_feed_leader(tape_neon_template, sel, tape_spec):
    """``(leader_cable_item, feed_code)`` for the chosen power feed type.

    The feed must be one the template offers. ``feed_code`` is the feed's code when
    it is not the template's default feed (it marks the part number, so a DC jack
    build never shares a number with the soldered one); otherwise "".
    """
    from illumenate_lighting.illumenate_lighting.api.cable_materials import leader_for_feed

    feed = sel.get("feed_type") or None
    offered = _template_feed_types(tape_neon_template)
    if feed and offered and feed not in offered:
        raise ValueError(f"Power feed type '{feed}' is not offered on this template")
    leader = leader_for_feed(
        tape_spec.name, feed, tape_spec.leader_cable_item, sel.get("environment_rating")
    )
    feed_code = ""
    if feed and (not offered or feed != offered[0]):
        feed_code = _get_code("ilL-Attribute-Power Feed Type", feed) or ""
    return leader, feed_code


def _get_feed_types() -> list:
    """Get power feed type options."""
    if frappe.db.exists("DocType", "ilL-Attribute-Power Feed Type"):
        types = frappe.get_all(
            "ilL-Attribute-Power Feed Type",
            filters={"is_active": 1} if frappe.db.has_column("ilL-Attribute-Power Feed Type", "is_active") else {},
            fields=["name", "code", "label"],
            order_by="name",
            ignore_permissions=True,
        )
        return [{"value": t.name, "label": t.get("label") or t.name, "code": t.get("code")} for t in types]
    return [{"value": "Standard", "label": "Standard", "code": "S"}]


def _get_ip_ratings() -> list:
    """Get IP rating options for LED Neon endcaps."""
    if frappe.db.exists("DocType", "ilL-Attribute-IP Rating"):
        ratings = frappe.get_all(
            "ilL-Attribute-IP Rating",
            fields=["name", "code", "notes"],
            order_by="name",
            ignore_permissions=True,
        )
        return [{"value": r.name, "label": r.name, "code": r.get("code")} for r in ratings]
    # Fallback
    return [
        {"value": "IP67", "label": "IP67 – Standard", "code": "67"},
        {"value": "IP68", "label": "IP68 – Waterproof", "code": "68"},
    ]


def _get_feed_directions() -> list:
    """Get feed direction options for LED Neon."""
    if frappe.db.exists("DocType", "ilL-Attribute-Feed-Direction"):
        dirs = frappe.get_all(
            "ilL-Attribute-Feed-Direction",
            filters={"is_active": 1} if frappe.db.has_column("ilL-Attribute-Feed-Direction", "is_active") else {},
            fields=["direction_name as name", "code", "description"],
            order_by="direction_name",
            ignore_permissions=True,
        )
        return [{"value": d.name, "label": d.name, "code": d.get("code")} for d in dirs]
    return [
        {"value": "End", "label": "End", "code": "E"},
        {"value": "Back", "label": "Back", "code": "B"},
    ]


# ── Part Number Builders ──────────────────────────────────────────────

def _get_code(doctype: str, name: str, code_field: str = "code") -> str:
    """Look up an attribute code, returning 'xx' on miss."""
    if not name:
        return "xx"
    code = frappe.db.get_value(doctype, name, code_field)
    return code or "xx"


def _spec_item_code(tape_spec) -> str:
    """The Item the spec currently ships, which the part number starts with.

    Specs are autonamed from their Item, but re-pointing a spec at a new Item
    variant (e.g. an IP-rated replacement for an I/O variant) leaves the old
    name behind.  The BOM uses ``tape_spec.item``, so the part number must too.
    """
    return getattr(tape_spec, "item", None) or tape_spec.name


def _spec_is_shared(tape_spec) -> bool:
    """True when more than one CCT/output offering ships this spec's Item.

    Catalog specs are one Item per offering, and that Item code already
    carries the CCT and output (``COB-SD-SW-20-30K-300-3M-WH-8MM``).  Only a
    spec shared by several offerings needs them added to stay unique.
    """
    try:
        return int(frappe.db.count("ilL-Rel-Tape Offering", {"tape_spec": tape_spec.name}) or 0) > 1
    except (TypeError, ValueError):
        return False


def _offering_codes(sel: dict, tape_spec, tape_offering) -> list[str]:
    """CCT and output level codes the part number adds after the spec's Item.

    Empty when the Item code already identifies the offering, so the part
    number never repeats them (``...-30K-300-3M-WH-8MM-30K-300-88.6-1-C``).
    """
    if not _spec_is_shared(tape_spec):
        return []
    cct = (tape_offering or {}).get("cct") or sel.get("cct")
    output_level = (tape_offering or {}).get("output_level") or sel.get("output_level")
    return [
        _get_code("ilL-Attribute-CCT", cct),
        _get_code("ilL-Attribute-Output Level", output_level, "sku_code"),
    ]


def _valid_feed_direction(direction: str | None) -> str | None:
    """Return the feed direction only when it is a real ilL-Attribute-Feed-Direction."""
    if not direction:
        return None
    if not frappe.db.exists("ilL-Attribute-Feed-Direction", direction):
        return None
    return direction


def _get_feed_direction_code(direction: str) -> str:
    """Get the short code for a feed direction value."""
    if not direction:
        return "X"
    if frappe.db.exists("DocType", "ilL-Attribute-Feed-Direction"):
        code = frappe.db.get_value(
            "ilL-Attribute-Feed-Direction",
            direction,
            "code",
        )
        if code:
            return code
    # Fallback mapping
    direction_codes = {"End": "E", "Back": "B", "Left": "L", "Right": "R", "Endcap": "CAP"}
    return direction_codes.get(direction, "X")


def _build_tape_part_number(
    sel: dict,
    tape_spec,
    tape_offering,
    manufacturable_length_mm: float = 0,
    segments: list | None = None,
    feed_code: str = "",
) -> str:
    """
    Build LED Tape part number.

    Single-segment (endcapped):
        {tape_spec_item}[-{cct}-{output}]-{length_inches_or_xx}[-{feed_type_code}{leader_cable_ft}]-C

    Multi-segment (jumper-chained):
        {tape_spec_item}[-{cct}-{output}]-{total_length_inches}[-{feed_code}]-J({hash})

    ``feed_code`` is set only for a feed type other than the template default
    (e.g. a DC jack), so default-feed jumpered numbers are unchanged.

    Uses the tape spec's Item code as the base, which already carries the CCT and
    output (CCT and output level codes follow it only when several offerings share
    the spec, see ``_offering_codes``), then the total manufacturable
    length in inches (or "xx" when the length is not yet specified), followed
    by an optional feed segment (feed-type code + leader cable length in feet)
    and "C" for endcapped.  Jumper-chained configurations replace the feed
    segment and "C" with "-J({hash})", where the hash differentiates different
    segment layouts that share the same total length.

    The feed segment is omitted entirely when neither a feed_type nor a
    non-zero lead_length_inches is supplied.
    """
    import hashlib

    parts = [_spec_item_code(tape_spec), *_offering_codes(sel, tape_spec, tape_offering)]

    # Total length in inches (manufacturable) — "xx" when not specified.
    if manufacturable_length_mm:
        length_in = manufacturable_length_mm / MM_PER_INCH
    else:
        tape_len_mm = _parse_tape_length(sel)
        length_in = (tape_len_mm / MM_PER_INCH) if tape_len_mm else 0
    if length_in and length_in > 0:
        # Format: remove .0 if whole number, otherwise 1 decimal
        if length_in == int(length_in):
            length_str = str(int(length_in))
        else:
            length_str = f"{length_in:.1f}"
    else:
        length_str = "xx"
    parts.append(length_str)

    if segments and len(segments) > 1:
        # Multi-segment → jumpered: J({hash})
        seg_data = []
        for seg in segments:
            seg_data.append({
                "segment_index": seg.get("segment_index"),
                "manufacturable_length_in": seg.get("manufacturable_length_in"),
                "start_feed_direction": seg.get("start_feed_direction", ""),
                "start_lead_length_inches": seg.get("start_lead_length_inches", 0),
                "end_type": seg.get("end_type", "Endcap"),
                "end_feed_direction": seg.get("end_feed_direction", ""),
                "end_feed_length_inches": seg.get("end_feed_length_inches", 0),
            })
        config_str = json.dumps(seg_data, sort_keys=True)
        seg_hash = hashlib.sha256(config_str.encode()).hexdigest()[:4].upper()
        if feed_code:
            parts.append(feed_code)
        parts.append(f"J({seg_hash})")
        return "-".join(parts)

    # Feed direction code + leader cable length in feet (optional segment).
    feed_type = sel.get("feed_type", "")
    try:
        lead_length_in = float(sel.get("lead_length_inches") or 0)
    except (TypeError, ValueError):
        lead_length_in = 0.0
    if not lead_length_in and segments:
        try:
            lead_length_in = float(segments[0].get("start_lead_length_inches") or 0)
        except (TypeError, ValueError):
            lead_length_in = 0.0

    if feed_type or lead_length_in > 0:
        feed_type_code = ""
        if feed_type:
            feed_type_code = _get_code("ilL-Attribute-Power Feed Type", feed_type)

        cable_length_ft = lead_length_in / INCHES_PER_FOOT
        if cable_length_ft == int(cable_length_ft):
            cable_length_str = str(int(cable_length_ft))
        else:
            cable_length_str = f"{cable_length_ft:.1f}"

        parts.append(f"{feed_type_code}{cable_length_str}")

    # Endcapped
    parts.append("C")

    return "-".join(parts)


def _build_tape_description(
    sel, tape_spec, tape_offering, mfg_length_mm, lead_length_in, segments=None,
    is_free_cutting=None, cut_increment_mm=None, product_category=LED_TAPE,
) -> str:
    """Build a human-readable description for an LED Tape / COB Tape configuration.

    *is_free_cutting* / *cut_increment_mm* carry the effective values resolved
    by the caller (template flag and offering override applied); they fall back
    to the raw spec values when omitted.
    """
    if is_free_cutting is None:
        is_free_cutting = bool(tape_spec.is_free_cutting)
    if cut_increment_mm is None:
        cut_increment_mm = tape_spec.cut_increment_mm
    lines = []
    lines.append(f"{product_category}: {_spec_item_code(tape_spec)}")
    if sel.get("environment_rating"):
        lines.append(f"Environment: {sel['environment_rating']}")
    lines.append(f"CCT: {sel.get('cct', '-')}")
    lines.append(f"Output: {sel.get('output_level', '-')}")
    lines.append(f"Feed Direction: End Feed")
    lines.append(f"Feed Type: {sel.get('feed_type', '-')}")
    lines.append(f"Lead Length: {lead_length_in}\"")

    mfg_in = mfg_length_mm / MM_PER_INCH
    mfg_ft = mfg_length_mm / MM_PER_FOOT
    lines.append(f"Manufacturable Length: {mfg_in:.2f}\" ({mfg_ft:.2f} ft)")

    if segments and len(segments) > 1:
        lines.append(f"Segments: {len(segments)}")
        for seg in segments:
            seg_idx = seg.get("segment_index")
            seg_in = seg.get("manufacturable_length_in", 0)
            end_type = seg.get("end_type", "Endcap")
            if end_type == "Jumper":
                end_desc = (
                    f"Jumper {seg.get('end_feed_direction') or '-'} "
                    f"{seg.get('end_feed_length_inches', 0)}\""
                )
            else:
                end_desc = "Endcap"
            lines.append(f"Seg {seg_idx}: {seg_in}\" | End: {end_desc}")

    if is_free_cutting:
        lines.append("Cutting: Free cutting (no cut increment)")
    else:
        lines.append(f"Cut Increment: {cut_increment_mm} mm")

    return " | ".join(lines)


def _build_neon_part_number(sel, tape_spec, tape_offering, segments, feed_code="") -> str:
    """
    Build LED Neon part number.

    Single-segment (endcapped):
        {tape_spec_item}[-{cct}-{output}]-{total_length_inches}-[{feed_code}]{feed_dir_code}{leader_cable_ft}-C

    Multi-segment (jumpered):
        {tape_spec_item}[-{cct}-{output}]-{total_length_inches}[-{feed_code}]-J({hash})

    ``feed_code`` is set only for a power feed type other than the template default
    (e.g. "D" for a DC jack), so default-feed numbers are unchanged.

    Uses the tape spec's Item code as the base, which already carries the CCT and
    output (CCT and output level codes follow it only when several offerings share
    the spec, see ``_offering_codes``), then the total manufacturable
    length in inches.  For single-segment configs the feed direction code and
    leader cable length in feet are added followed by "C" for endcapped.  For
    multi-segment (jumpered) configs, "-J({hash})" is appended where the hash
    differentiates different segment layouts with the same total length.
    """
    import hashlib

    parts = [_spec_item_code(tape_spec), *_offering_codes(sel, tape_spec, tape_offering)]

    # Total manufacturable length in inches (sum of all segments).
    # When no length has been provided yet, fall back to "xx".
    total_mfg_in = sum(s.get("manufacturable_length_in", 0) for s in segments)
    if total_mfg_in and total_mfg_in > 0:
        if total_mfg_in == int(total_mfg_in):
            length_str = str(int(total_mfg_in))
        else:
            length_str = f"{total_mfg_in:.1f}"
    else:
        length_str = "xx"
    parts.append(length_str)

    if len(segments) == 1:
        # Single segment → endcapped.  Feed segment is optional: omit it
        # entirely when neither feed direction nor a non-zero leader length
        # has been supplied.
        seg = segments[0]
        feed_dir = seg.get("start_feed_direction", "")
        try:
            lead_in = float(seg.get("start_lead_length_inches") or 0)
        except (TypeError, ValueError):
            lead_in = 0.0

        if feed_dir or lead_in > 0:
            feed_dir_code = ""
            if feed_dir:
                feed_dir_code = _get_feed_direction_code(feed_dir)

            cable_ft = lead_in / INCHES_PER_FOOT
            if cable_ft == int(cable_ft):
                cable_str = str(int(cable_ft))
            else:
                cable_str = f"{cable_ft:.1f}"

            parts.append(f"{feed_code}{feed_dir_code}{cable_str}")
        elif feed_code:
            parts.append(feed_code)

        parts.append("C")
    else:
        # Multi-segment → jumpered: J({hash})
        seg_data = []
        for seg in segments:
            seg_data.append({
                "segment_index": seg.get("segment_index"),
                "manufacturable_length_in": seg.get("manufacturable_length_in"),
                "ip_rating": seg.get("ip_rating", ""),
                "start_feed_direction": seg.get("start_feed_direction", ""),
                "start_lead_length_inches": seg.get("start_lead_length_inches", 0),
                "end_feed_direction": seg.get("end_feed_direction", ""),
                "end_feed_length_inches": seg.get("end_feed_length_inches", 0),
            })
        config_str = json.dumps(seg_data, sort_keys=True)
        seg_hash = hashlib.sha256(config_str.encode()).hexdigest()[:4].upper()
        if feed_code:
            parts.append(feed_code)
        parts.append(f"J({seg_hash})")

    return "-".join(parts)


def _build_neon_description(
    sel, tape_spec, tape_offering, segments,
    is_free_cutting=None, cut_increment_mm=None,
) -> str:
    """Build a human-readable description for LED Neon configuration.

    *is_free_cutting* / *cut_increment_mm* carry the effective values resolved
    by the caller (template flag and offering override applied); they fall back
    to the raw spec values when omitted.
    """
    if is_free_cutting is None:
        is_free_cutting = bool(tape_spec.is_free_cutting)
    if cut_increment_mm is None:
        cut_increment_mm = tape_spec.cut_increment_mm
    lines = []
    lines.append(f"LED Neon: {_spec_item_code(tape_spec)}")
    lines.append(f"CCT: {sel.get('cct', '-')}")
    lines.append(f"Output: {sel.get('output_level', '-')}")
    lines.append(f"Finish: {sel.get('finish', '-')}")
    if sel.get("feed_type"):
        lines.append(f"Feed Type: {sel.get('feed_type')}")
    lines.append(f"Segments: {len(segments)}")

    for seg in segments:
        seg_idx = seg["segment_index"]
        mfg_in = seg["manufacturable_length_in"]
        ip = seg.get("ip_rating", "-")
        start_dir = seg.get("start_feed_direction", "-")
        start_lead = seg.get("start_lead_length_inches", 0)
        end_dir = seg.get("end_feed_direction", "-")
        end_lead = seg.get("end_feed_length_inches", 0)
        lines.append(
            f"Seg {seg_idx}: {mfg_in}\" | IP: {ip} | "
            f"Start: {start_dir} {start_lead}\" | "
            f"End: {end_dir} {end_lead}\""
        )

    if is_free_cutting:
        lines.append("Cutting: Free cutting")
    else:
        lines.append(f"Cut Increment: {cut_increment_mm} mm")

    return " | ".join(lines)


# ═══════════════════════════════════════════════════════════════════════
# MOUNTING ACCESSORY API
# ═══════════════════════════════════════════════════════════════════════

@frappe.whitelist(allow_guest=True)
@rate_limit(limit=600, seconds=60)
@price_scoped
def get_mounting_accessories(
    template_code: str,
    product_category: str = None,
    length_mm: float | str | None = 0,
    environment_rating: str = None,
    segments: int | str | None = 1,
    ip_ratings: str | list | None = None,
    runs_count: int | str | None = None,
) -> dict:
    """
    Return eligible mounting accessories for a tape/neon template.

    Queries ``ilL-Rel-Mounting-Accessory-Map`` where
    ``fixture_template = template_code`` and
    ``template_type = 'ilL-Tape-Neon-Template'``.

    For each row, calculates the recommended quantity based on the length
    and the accessory's qty rule, then looks up the unit MSRP from
    ``Item Price`` (Standard Selling).

    Args:
        template_code: The ilL-Tape-Neon-Template template_code (or name)
        product_category: Optional filter — "LED Tape", "COB Tape" or "LED Neon"
        length_mm: Total tape/neon length in mm (for qty calculation)
        environment_rating: Optional environment rating filter (LED Tape)
        segments: Number of neon segments (for PER_SEGMENT rule)
        ip_ratings: Optional IP Rating of each neon segment (JSON list or comma-separated)
        runs_count: Total power runs from the calculation's run split
            (``computed.runs_count``) for the PER_RUN rule. Omitted means 1 run.

    With an environment or IP ratings, only accessories the build will approve
    are returned (see ``environment_codes.accessory_serves``).

    Returns:
        dict with ``accessories`` list, each containing:
        ``accessory_item``, ``item_name``, ``mounting_method``,
        ``qty_recommended``, ``unit_msrp``, ``total_msrp``,
        ``qty_rule_description``
    """
    if not template_code:
        return {"success": False, "error": "template_code is required"}

    length_mm = float(length_mm or 0)
    segments = int(segments or 1)
    runs_count = _positive_runs(runs_count)

    # Resolve template name from template_code
    template_name = frappe.db.get_value(
        "ilL-Tape-Neon-Template",
        {"template_code": template_code, "is_active": 1},
        "name",
    )
    if not template_name:
        # Try using template_code as a name directly
        if frappe.db.exists("ilL-Tape-Neon-Template", template_code):
            template_name = template_code
        else:
            return {"success": False, "error": f"Template '{template_code}' not found"}

    # Query mounting accessory map
    map_filters = {
        "fixture_template": template_name,
        "template_type": "ilL-Tape-Neon-Template",
        "is_active": 1,
    }

    accessory_rows = frappe.get_all(
        "ilL-Rel-Mounting-Accessory-Map",
        filters=map_filters,
        fields=[
            "name", "mounting_method", "accessory_item",
            "qty_rule_type", "qty_rule_value", "min_qty", "rounding",
            "environment_rating",
        ],
        order_by="mounting_method asc",
        ignore_permissions=True,
    )
    accessory_rows = enabled_rows(accessory_rows, "accessory_item")

    # Offer only what the build approves: untagged rows, rows for this environment,
    # and Wet rows for IP68 / Wet+ (tape_neon_build.mounting_component).
    from illumenate_lighting.illumenate_lighting.api.environment_codes import (
        accessory_serves,
        configuration_environments,
    )

    environments = configuration_environments(environment_rating, ip_ratings)
    if environments:
        accessory_rows = [
            row for row in accessory_rows if accessory_serves(row.environment_rating, environments)
        ]

    accessories = []
    for row in accessory_rows:
        item_code = row.accessory_item
        if not item_code:
            continue

        # Look up item name
        item_name = frappe.db.get_value("Item", item_code, "item_name") or item_code

        # Look up unit MSRP from Item Price (Standard Selling)
        unit_msrp = _get_item_msrp(item_code)

        # Calculate recommended qty
        qty_recommended = _calculate_accessory_qty(
            qty_rule_type=row.qty_rule_type or "PER_X_MM",
            qty_rule_value=float(row.qty_rule_value or 304.8),
            min_qty=int(row.min_qty or 0),
            rounding=row.rounding or "CEIL",
            length_mm=length_mm,
            segments=segments,
            runs=runs_count,
        )

        total_msrp = round(unit_msrp * qty_recommended, 2)

        # Build human-readable qty rule description
        qty_rule_desc = _describe_qty_rule(
            row.qty_rule_type or "PER_X_MM",
            float(row.qty_rule_value or 304.8),
        )

        accessories.append({
            "accessory_item": item_code,
            "item_name": item_name,
            "mounting_method": row.mounting_method,
            "qty_recommended": qty_recommended,
            "unit_msrp": unit_msrp,
            "total_msrp": total_msrp,
            "qty_rule_description": qty_rule_desc,
            "environment_rating": row.environment_rating or "",
        })

    return {
        "success": True,
        "accessories": accessories,
        "can_skip": True,
    }


def _positive_runs(value) -> int:
    """A run count from a form string or number; anything unusable means one run."""
    try:
        runs = int(float(value))
    except (TypeError, ValueError):
        return 1
    return min(max(runs, 1), 1000)


def _get_item_msrp(item_code: str) -> float:
    """Look up the Standard Selling price for an item."""
    price = frappe.db.get_value(
        "Item Price",
        {
            "item_code": item_code,
            "price_list": "Standard Selling",
            "selling": 1,
        },
        "price_list_rate",
    )
    return float(price or 0)


def _calculate_accessory_qty(
    qty_rule_type: str,
    qty_rule_value: float,
    min_qty: int,
    rounding: str,
    length_mm: float,
    segments: int = 1,
    runs: int = 1,
) -> int:
    """Calculate the recommended quantity for a mounting accessory.

    ``runs`` is the total from ``_compute_run_split`` (summed over segments), the
    same count that sizes leader cables and drivers.
    """
    if qty_rule_type == "PER_FIXTURE":
        qty = 1
    elif qty_rule_type == "PER_SEGMENT":
        qty = segments
    elif qty_rule_type == "PER_RUN":
        qty = runs
    elif qty_rule_type == "PER_X_MM":
        if qty_rule_value > 0 and length_mm > 0:
            qty = length_mm / qty_rule_value
        else:
            qty = 0
    else:
        qty = 1

    # Apply rounding
    if rounding == "CEIL":
        qty = math.ceil(qty)
    elif rounding == "FLOOR":
        qty = math.floor(qty)
    else:
        qty = round(qty)

    # Apply minimum
    if min_qty and qty < min_qty:
        qty = min_qty

    return max(qty, 0)


def _describe_qty_rule(qty_rule_type: str, qty_rule_value: float) -> str:
    """Return a human-readable description of the qty rule."""
    if qty_rule_type == "PER_FIXTURE":
        return "1 per fixture"
    elif qty_rule_type == "PER_SEGMENT":
        return "1 per segment"
    elif qty_rule_type == "PER_RUN":
        return "1 per run"
    elif qty_rule_type == "PER_X_MM":
        if qty_rule_value > 0:
            per_ft = MM_PER_FOOT / qty_rule_value
            if abs(per_ft - round(per_ft)) < 0.01:
                return f"{int(round(per_ft))} per foot"
            return f"1 per {qty_rule_value:.0f} mm"
        return "Per length"
    return qty_rule_type
