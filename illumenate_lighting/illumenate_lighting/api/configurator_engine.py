# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""
Configurator Engine API

This module provides the Rules Engine v1 API for validating, computing, and pricing
fixture configurations. It serves as the single source of truth for the API contract
used by both the portal and future Next.js applications.

API Endpoints:
- validate_and_quote: Validates a configuration, computes manufacturable outputs, and returns pricing

Request Schema:
    {
        "fixture_template_code": str,           # Required: Code of the fixture template
        "finish_code": str,                      # Required: Finish option code
        "lens_appearance_code": str,             # Required: Lens appearance option code
        "mounting_method_code": str,             # Required: Mounting method option code
        "endcap_style_start_code": str,          # Required: Endcap style option code for start end
        "endcap_style_end_code": str,            # Required: Endcap style option code for end end
        "endcap_color_code": str,                # Optional: Auto-resolved from finish via ilL-Rel-Finish Endcap Color
        "power_feed_type_code": str,             # Required: Power feed type option code
        "environment_rating_code": str,          # Required: Environment rating option code
        "tape_offering_id": str,                 # Required: Tape offering ID or code
        "requested_overall_length_mm": int,      # Required: Requested overall length in millimeters
        "dimming_protocol_code": str,            # Optional: User's desired dimming protocol (filters drivers by input_protocol)
        "qty": int                               # Optional: Quantity (default: 1)
    }

Response Schema:
    {
        "is_valid": bool,                        # Overall validation status
        "messages": [                             # Validation/info messages
            {
                "severity": str,                  # "error", "warning", "info"
                "text": str,                      # Message text
                "field": str                      # Optional: Related field name
            }
        ],
        "computed": {                             # Computed/calculated values
            # Task 3.1: Length Math
            "endcap_allowance_start_mm": float,
            "endcap_allowance_end_mm": float,
            "total_endcap_allowance_mm": float,
            "leader_allowance_mm_per_fixture": float,
            "internal_length_mm": int,
            "tape_cut_length_mm": int,
            "manufacturable_overall_length_mm": int,
            "difference_mm": int,                 # requested - manufacturable
            "requested_overall_length_mm": int,   # Original request
            # Task 3.2: Segmentation Plan
            "segments_count": int,
            "profile_stock_len_mm": int,
            "segments": [                         # Cut plan
                {
                    "segment_index": int,
                    "profile_cut_len_mm": int,
                    "lens_cut_len_mm": int,
                    "notes": str
                }
            ],
            # Task 3.3: Run Splitting
            "runs_count": int,
            "leader_qty": int,
            "total_watts": float,
            "max_run_ft_by_watts": float,         # 85W / watts_per_ft
            "max_run_ft_by_voltage_drop": float,  # From tape spec (optional)
            "max_run_ft_effective": float,        # min of above two
            "runs": [                             # Run plan
                {
                    "run_index": int,
                    "run_len_mm": int,
                    "run_watts": float,
                    "leader_item": str,           # Item code
                    "leader_len_mm": int
                }
            ],
            # Task 3.4: Assembly Mode
            "assembly_mode": str,                 # "ASSEMBLED" or "SHIP_PIECES"
            "assembled_max_len_mm": int
        },
        "resolved_items": {                       # Resolved item codes/IDs
            "profile_item": str,
            "lens_item": str,
            "endcap_item": str,
            "mounting_item": str,
            "leader_item": str,
            "driver_plan": dict                   # Placeholder v1: suggested drivers only
        },
        "pricing": {                              # Pricing information
            "msrp_unit": float,
            "tier_unit": float,
            "discount_amount": float,             # MSRP - tier
            "discount_percentage": float,         # Percentage discount applied
            "pricing_rule_name": str or None,     # ERPNext Pricing Rule that was applied
            "customer_group": str or None,        # Customer Group used for lookup
            "adder_breakdown": [                  # Itemized pricing adders
                {
                    "component": str,
                    "description": str,
                    "amount": float
                }
            ],
            "item_pricing": [                     # Per-item line pricing
                {
                    "item_type": str,             # "fixture" | "power_supply"
                    "item_code": str,
                    "description": str,
                    "msrp_unit": float,
                    "tier_unit": float,
                    "discount_amount": float
                }
            ]
        },
        "configured_fixture_id": str              # Created/updated ilL-Configured-Fixture name
    }
"""

import hashlib
import json
import math
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, now

from illumenate_lighting.illumenate_lighting.api import tape_strips
from illumenate_lighting.illumenate_lighting.api.cable_materials import jumper_item
from illumenate_lighting.illumenate_lighting.api.item_availability import (
	allowed_tape_offering_rows,
	enabled_rows,
)
from illumenate_lighting.illumenate_lighting.api.mounting_accessory import (
	needs_accessory,
)
from illumenate_lighting.illumenate_lighting.api.pricing_utils import (
	get_tier_price_for_customer,
)
from illumenate_lighting.illumenate_lighting.api.tape_selection import (
	closest_tape,
	transmission_fraction,
)
from illumenate_lighting.illumenate_lighting.api.unit_conversion import (
	add_inch_values_to_computed,
	inches_to_mm,
	mm_to_inches,
)
from illumenate_lighting.illumenate_lighting.portal.configurator_access import price_scoped
from illumenate_lighting.illumenate_lighting.portal_listing import template_scoped

# Engine version - used for tracking configuration computation version
ENGINE_VERSION = "1.0.0"


# Whitelisted user-segment keys (with cast types) used for config hashing.
# E15: hashing the raw client dicts let extra/unknown keys or string-vs-int
# values change the hash for the same physical configuration, producing
# duplicate records. Normalising through this whitelist keeps the hash stable.
_USER_SEGMENT_INT_FIELDS = {
	"segment_index": 0,
	"requested_length_mm": 0,
	"start_leader_cable_length_mm": 300,
	"end_jumper_cable_length_mm": 0,
}
_USER_SEGMENT_STR_FIELDS = {
	"start_feed_direction": "",
	"start_power_feed_type": "",
	"end_type": "Endcap",
	"end_feed_direction": "",
	"end_power_feed_type": "",
}


def _normalize_user_segments_for_hash(user_segments: list) -> list[dict]:
	"""Return user segments reduced to whitelisted keys with cast types.

	Used as the canonical hash input for multi-segment configurations so the
	same physical config always hashes identically regardless of extra client
	keys or string-vs-int value representations (E15).
	"""
	normalized: list[dict] = []
	for position, seg in enumerate(user_segments or [], start=1):
		row: dict[str, Any] = {}
		for field, default in _USER_SEGMENT_INT_FIELDS.items():
			value = seg.get(field, default)
			row[field] = cint(value) if value not in (None, "") else cint(default)
		for field, default in _USER_SEGMENT_STR_FIELDS.items():
			value = seg.get(field, default)
			row[field] = str(value) if value not in (None, "") else default
		# S5: segment_index is client-supplied and may be non-contiguous; force
		# it to the positional 1..N order so the hash is order-defined and matches
		# the server-side renumbering applied when the fixture is saved.
		row["segment_index"] = position
		normalized.append(row)
	return normalized


def _build_singlesegment_config_data(
	fixture_template_code: str,
	finish_code: str,
	lens_appearance_code: str,
	mounting_method_code: str,
	endcap_style_start_code: str,
	endcap_style_end_code: str,
	endcap_color_code: str,
	power_feed_type_code: str,
	environment_rating_code: str,
	tape_offering_id: str,
	requested_overall_length_mm: int,
	start_feed_direction_code: str | None = None,
	end_feed_direction_code: str = "C",
	start_leader_len_mm: int = 0,
	end_leader_len_mm: int = 0,
) -> dict:
	"""Return the canonical config-hash input dict for a single-segment fixture.

	This is the single source of truth for the hash recipe; both
	``_create_or_update_configured_fixture`` and the dry-run / variant paths
	must call this helper so the resulting hash is byte-identical.
	"""
	return {
		"fixture_template_code": fixture_template_code,
		"finish_code": finish_code,
		"lens_appearance_code": lens_appearance_code,
		"mounting_method_code": mounting_method_code,
		"endcap_style_start_code": endcap_style_start_code,
		"endcap_style_end_code": endcap_style_end_code,
		"endcap_color_code": endcap_color_code,
		"power_feed_type_code": power_feed_type_code,
		"environment_rating_code": environment_rating_code,
		"tape_offering_id": tape_offering_id,
		"requested_overall_length_mm": requested_overall_length_mm,
		"start_feed_direction_code": start_feed_direction_code or "",
		"end_feed_direction_code": end_feed_direction_code or "C",
		"start_leader_len_mm": int(start_leader_len_mm or 0),
		"end_leader_len_mm": int(end_leader_len_mm or 0),
	}


def _populate_temp_fixture_for_part_number(
	doc,
	fixture_template_code: str,
	finish_code: str,
	lens_appearance_code: str,
	mounting_method_code: str,
	endcap_style_start_code: str,
	endcap_style_end_code: str,
	endcap_color_code: str,
	power_feed_type_code: str,
	environment_rating_code: str,
	tape_offering_id: str,
	requested_overall_length_mm: int,
	start_leader_len_mm: int = 0,
) -> None:
	"""Populate the minimum fields required for ``_generate_part_number``."""
	doc.fixture_template = fixture_template_code
	doc.finish = finish_code
	doc.lens_appearance = lens_appearance_code
	doc.mounting_method = mounting_method_code
	doc.endcap_style_start = endcap_style_start_code
	doc.endcap_style_end = endcap_style_end_code
	doc.endcap_color = endcap_color_code
	doc.power_feed_type = power_feed_type_code
	doc.environment_rating = environment_rating_code
	doc.tape_offering = tape_offering_id
	doc.requested_overall_length_mm = requested_overall_length_mm
	doc.is_multi_segment = 0
	# `_generate_part_number` reads leader length from user_segments[0] OR
	# self.leader_cable_length_mm.  Set the latter as a runtime attribute so
	# the suffix reflects the requested leader length.
	if start_leader_len_mm:
		doc.leader_cable_length_mm = int(start_leader_len_mm)


def _compute_candidate_singlesegment(
	fixture_template_code: str,
	finish_code: str,
	lens_appearance_code: str,
	mounting_method_code: str,
	endcap_style_start_code: str,
	endcap_style_end_code: str,
	endcap_color_code: str,
	power_feed_type_code: str,
	environment_rating_code: str,
	tape_offering_id: str,
	requested_overall_length_mm: int,
	start_feed_direction_code: str | None = None,
	end_feed_direction_code: str = "C",
	start_leader_len_mm: int = 0,
	end_leader_len_mm: int = 0,
) -> tuple[str, str]:
	"""Compute (config_hash, part_number) for a single-segment configuration
	without persisting an ``ilL-Configured-Fixture`` record.
	"""
	config_data = _build_singlesegment_config_data(
		fixture_template_code,
		finish_code,
		lens_appearance_code,
		mounting_method_code,
		endcap_style_start_code,
		endcap_style_end_code,
		endcap_color_code,
		power_feed_type_code,
		environment_rating_code,
		tape_offering_id,
		requested_overall_length_mm,
		start_feed_direction_code=start_feed_direction_code,
		end_feed_direction_code=end_feed_direction_code,
		start_leader_len_mm=start_leader_len_mm,
		end_leader_len_mm=end_leader_len_mm,
	)
	config_hash = hashlib.sha256(
		json.dumps(config_data, sort_keys=True).encode()
	).hexdigest()[:32]

	doc = frappe.new_doc("ilL-Configured-Fixture")
	doc.config_hash = config_hash
	_populate_temp_fixture_for_part_number(
		doc,
		fixture_template_code,
		finish_code,
		lens_appearance_code,
		mounting_method_code,
		endcap_style_start_code,
		endcap_style_end_code,
		endcap_color_code,
		power_feed_type_code,
		environment_rating_code,
		tape_offering_id,
		requested_overall_length_mm,
		start_leader_len_mm=start_leader_len_mm,
	)
	# Resolve end feed direction display value the same way
	# `_create_or_update_configured_fixture` does so the part-number suffix
	# matches a saved record.
	eff_end_feed = end_feed_direction_code or "C"
	if eff_end_feed != "C":
		fd_end_name = frappe.db.get_value(
			"ilL-Attribute-Feed-Direction", {"code": eff_end_feed}, "name"
		)
		doc.feed_direction_end = fd_end_name or eff_end_feed
		doc.sku_feed_direction_end_code = eff_end_feed
	else:
		doc.feed_direction_end = "Endcap"
	part_number = doc._generate_part_number()
	return config_hash, part_number


def _compute_candidate_multisegment(
	fixture_template_code: str,
	finish_code: str,
	lens_appearance_code: str,
	mounting_method_code: str,
	endcap_color_code: str,
	environment_rating_code: str,
	tape_offering_id: str,
	user_segments: list,
	is_multi_segment: bool,
	total_requested_length_mm: int,
) -> tuple[str, str]:
	"""Compute (config_hash, part_number) for a multi-segment configuration
	without persisting an ``ilL-Configured-Fixture`` record.
	"""
	config_data = {
		"fixture_template_code": fixture_template_code,
		"finish_code": finish_code,
		"lens_appearance_code": lens_appearance_code,
		"mounting_method_code": mounting_method_code,
		"endcap_color_code": endcap_color_code,
		"environment_rating_code": environment_rating_code,
		"tape_offering_id": tape_offering_id,
		"user_segments": _normalize_user_segments_for_hash(user_segments),
		"is_multi_segment": is_multi_segment,
	}
	config_hash = hashlib.sha256(
		json.dumps(config_data, sort_keys=True).encode()
	).hexdigest()[:32]

	doc = frappe.new_doc("ilL-Configured-Fixture")
	doc.config_hash = config_hash
	doc.fixture_template = fixture_template_code
	doc.finish = finish_code
	doc.lens_appearance = lens_appearance_code
	doc.mounting_method = mounting_method_code
	doc.endcap_color = endcap_color_code
	doc.environment_rating = environment_rating_code
	doc.tape_offering = tape_offering_id
	doc.is_multi_segment = 1 if is_multi_segment else 0
	doc.requested_overall_length_mm = total_requested_length_mm
	first_segment = user_segments[0] if user_segments else {}
	doc.power_feed_type = first_segment.get("start_power_feed_type", "")
	for user_seg in user_segments:
		doc.append("user_segments", {
			"segment_index": user_seg.get("segment_index", 0),
			"requested_length_mm": user_seg.get("requested_length_mm", 0),
			"start_feed_direction": user_seg.get("start_feed_direction", ""),
			"start_power_feed_type": user_seg.get("start_power_feed_type", ""),
			"start_leader_cable_length_mm": user_seg.get("start_leader_cable_length_mm", 300),
			"end_type": user_seg.get("end_type", "Endcap"),
			"end_feed_direction": user_seg.get("end_feed_direction", ""),
			"end_power_feed_type": user_seg.get("end_power_feed_type", ""),
			"end_jumper_cable_length_mm": user_seg.get("end_jumper_cable_length_mm", 0),
		})
	part_number = doc._generate_part_number()
	return config_hash, part_number


def _resolve_root_configured_fixture(name: str | None) -> str | None:
	"""Walk the ``parent_configured_fixture`` chain to return the root ancestor.

	Bounded at 16 hops to defend against accidental cycles.  Returns ``None`` if
	``name`` is falsy or the record does not exist.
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
			"ilL-Configured-Fixture", current, "parent_configured_fixture"
		)
		if not parent:
			return current
		current = parent
	return current


def _compute_variant_suffix(config_data: dict) -> str:
	"""Return the 4-char hex suffix used inside ``-V(XXXX)`` for variant
	records.  Same algorithm shape as
	``ilLConfiguredFixture._compute_segment_config_hash`` so users see a
	familiar suffix style.
	"""
	config_str = json.dumps(config_data, sort_keys=True)
	return hashlib.sha256(config_str.encode()).hexdigest()[:4].upper()


def resolve_endcap_color_from_finish(finish_code: str) -> str:
	"""
	Resolve the endcap color from the finish using the ilL-Rel-Finish Endcap Color doctype.

	When a user selects a finish (e.g. "Anodized Silver"), this function looks up the
	corresponding endcap color (e.g. "Grey") from the relationship doctype.

	Args:
		finish_code: The finish name/code (primary key of ilL-Attribute-Finish)

	Returns:
		str: The endcap color code (primary key of ilL-Attribute-Endcap Color), or empty string
	"""
	if not finish_code:
		return ""

	# Look up the endcap color from the ilL-Rel-Finish Endcap Color doctype
	endcap_color = frappe.db.get_value(
		"ilL-Rel-Finish Endcap Color",
		{"finish": finish_code, "is_active": 1},
		"endcap_color",
		order_by="is_default DESC, modified DESC",
	)

	if endcap_color:
		return endcap_color

	# No active endcap-color mapping exists for this finish. Previously the code
	# silently fell back to the first active endcap color in the whole table,
	# which could attach an unrelated color to the fixture. Treat the missing
	# mapping as a hard error so the misconfiguration is fixed at the source.
	frappe.throw(
		_(
			"No active endcap color is mapped to finish {0}. Configure an "
			"ilL-Rel-Finish Endcap Color record (ideally one marked default) "
			"for this finish."
		).format(finish_code),
		title=_("Missing Endcap Color Mapping"),
	)


def _validate_tape_spec_inputs(tape_offering_doc, tape_spec_doc) -> list[dict[str, str]]:
	"""Return blocking message dicts for missing tape-spec electrical inputs.

	S2: the engine previously substituted silent defaults (5.0 W/ft, 50 mm cut
	increment) when a tape spec left ``watts_per_foot`` or ``cut_increment_mm``
	blank, producing wrong run splitting, wattage, driver sizing, and pricing
	with no warning. Instead, surface a blocking validation message so the spec
	is corrected at the source.
	"""
	messages: list[dict[str, str]] = []

	effective_cut = tape_offering_doc.cut_increment_mm_override or tape_spec_doc.cut_increment_mm
	effective_wpf = tape_offering_doc.watts_per_ft_override or tape_spec_doc.watts_per_foot

	if not effective_cut or float(effective_cut) <= 0:
		messages.append({
			"severity": "error",
			"text": (
				f"Tape spec '{tape_spec_doc.name}' is missing a cut increment "
				f"(cut_increment_mm). Set it on the tape spec or provide a "
				f"Cut Increment Override on the tape offering before quoting."
			),
			"field": "tape_offering_id",
		})

	if not effective_wpf or float(effective_wpf) <= 0:
		messages.append({
			"severity": "error",
			"text": (
				f"Tape spec '{tape_spec_doc.name}' is missing watts per foot "
				f"(watts_per_foot). Set it on the tape spec or provide a "
				f"Watts/ft Override on the tape offering before quoting."
			),
			"field": "tape_offering_id",
		})

	return messages


def _coerce_segment_int(value, default=0) -> tuple[bool, int]:
	"""Coerce a client-supplied segment numeric field to ``int``.

	Returns ``(ok, value)``. ``ok`` is ``False`` when the value is present but
	not a valid integer so callers can emit a field-level validation error
	instead of letting a bare ``int()`` raise an unhandled 500 (E16). Empty or
	missing values fall back to ``default``.
	"""
	if value is None or value == "":
		return True, int(default)
	try:
		return True, int(value)
	except (ValueError, TypeError):
		return False, int(default)


def _endcap_style_supports_feed(endcap_style_code: str) -> bool:
	"""Return whether an endcap style is feed-through via its ``supports_feed`` flag.

	``endcap_style_*_code`` is the document name of an ``ilL-Attribute-Endcap
	Style``. Resolving the flag avoids hard-coding the endcap type (E5) and keeps
	BOM endcap counting (manufacturing_generator R2) consistent with the actual
	configured style. Falls back to a name heuristic for legacy raw values.
	"""
	if not endcap_style_code:
		return False
	supports = frappe.db.get_value("ilL-Attribute-Endcap Style", endcap_style_code, "supports_feed")
	if supports is not None:
		return bool(supports)
	return "feed" in str(endcap_style_code).lower()


@frappe.whitelist()
@template_scoped("ilL-Fixture-Template", "fixture_template_code")
def debug_template_data(fixture_template_code: str) -> dict[str, Any]:
	"""
	Debug endpoint to inspect template data and linked tape offerings.
	
	Use this in browser console:
	frappe.call({method: 'illumenate_lighting.illumenate_lighting.api.configurator_engine.debug_template_data', 
	             args: {fixture_template_code: 'YOUR-TEMPLATE'}, callback: console.log});
	"""
	if not frappe.db.exists("ilL-Fixture-Template", fixture_template_code):
		return {"error": f"Template '{fixture_template_code}' not found"}
	
	template_doc = frappe.get_doc("ilL-Fixture-Template", fixture_template_code)
	
	# Get tape offerings from template
	allowed_tape_rows = allowed_tape_offering_rows(template_doc)
	tape_offering_names = [row.tape_offering for row in allowed_tape_rows if row.tape_offering]
	
	# Get tape offering details
	tape_offerings = []
	if tape_offering_names:
		tape_offerings = frappe.get_all(
			"ilL-Rel-Tape Offering",
			filters={"name": ["in", tape_offering_names]},
			fields=["name", "tape_spec", "cct", "cri", "sdcm", "led_package", "output_level", "is_active"],
		)
	
	# Get allowed options
	allowed_options = []
	for row in template_doc.get("allowed_options", []):
		allowed_options.append({
			"option_type": row.option_type,
			"finish": row.finish,
			"lens_appearance": row.lens_appearance,
			"mounting_method": row.mounting_method,
			"endcap_style": row.endcap_style,
			"power_feed_type": row.power_feed_type,
			"environment_rating": row.environment_rating,
			"is_active": row.is_active,
		})
	
	return {
		"template_code": fixture_template_code,
		"template_name": template_doc.template_name,
		"tape_offering_rows": [{"tape_offering": r.tape_offering} for r in allowed_tape_rows],
		"tape_offering_names": tape_offering_names,
		"tape_offerings": tape_offerings,
		"allowed_options": allowed_options,
	}


@frappe.whitelist()
@template_scoped("ilL-Fixture-Template", "fixture_template_code")
@price_scoped
def validate_and_quote(
	fixture_template_code: str,
	finish_code: str,
	lens_appearance_code: str,
	mounting_method_code: str,
	endcap_style_start_code: str,
	endcap_style_end_code: str,
	power_feed_type_code: str,
	environment_rating_code: str,
	tape_offering_id: str,
	requested_overall_length_mm: int,
	endcap_color_code: str = None,
	dimming_protocol_code: str = None,
	qty: int | str | None = 1,
	start_feed_direction_code: str = None,
	end_feed_direction_code: str = "C",
	start_leader_len_mm: int = 0,
	end_leader_len_mm: int = 0,
	include_power_supply: bool | str | None = True,
	power_allocation: str | None = None,
	_skip_record_creation: bool | str | None = False,
	parent_configured_fixture: str | None = None,
	variant_origin: str | None = None,
	relax_length_validation: bool = False,
	override_max_run_ft: float | str | None = None,
	equal_length_runs: bool | str | None = False,
) -> dict[str, Any]:
	"""
	Validate and quote a fixture configuration.

	When ``relax_length_validation`` is True, length-related edge cases
	(requested length too short for the selected endcaps/leaders, or tape
	cut length rounding to 0mm) are surfaced as warnings instead of
	blocking errors. This is used by the Webflow public spec-sheet flow,
	where the length is informational only — actual manufacturability is
	enforced later in the authenticated /portal pipeline.

	This is the main entry point for the Rules Engine v1. It:
	1. Validates all selections against the fixture template's allowed options
	2. Computes manufacturable dimensions, segments, and runs
	3. Resolves items (profile, lens, endcaps, mounting, leader)
	4. Calculates pricing (MSRP, tier pricing, and adders)
	5. Creates or updates an ilL-Configured-Fixture document

	Args:
		fixture_template_code: Code of the fixture template
		finish_code: Finish option code
		lens_appearance_code: Lens appearance option code
		mounting_method_code: Mounting method option code
		endcap_style_start_code: Endcap style option code for start end
		endcap_style_end_code: Endcap style option code for end end
		endcap_color_code: Endcap color option code (auto-resolved from finish if not provided)
		power_feed_type_code: Power feed type option code
		environment_rating_code: Environment rating option code
		tape_offering_id: Tape offering ID or code
		requested_overall_length_mm: Requested overall length in millimeters
		dimming_protocol_code: User's desired dimming protocol (filters drivers by input_protocol)
		qty: Quantity (default: 1)
		start_feed_direction_code: Feed direction code at the start (e.g. "E", "B"). None = use power_feed_type default.
		end_feed_direction_code: Feed direction code at the end. "C" = Endcap (default). Any other value = dual-feed.
		start_leader_len_mm: Start leader cable length in mm. 0 = use template default.
		end_leader_len_mm: End leader cable length in mm. 0 = no end leader (ignored when end_feed = "C").
		include_power_supply: Whether to include power supply/driver selection (default: True).
			When False, driver selection is skipped and no driver pricing is included.
		equal_length_runs: Split the tape into the fewest equal-length runs within the
			max run length (20 ft at 15 ft max = 2 x 10 ft) instead of full runs then a
			remainder (15 ft + 5 ft). Default False keeps the remainder method.

	Returns:
		dict: Response containing validation status, computed values, resolved items,
		      pricing, and configured fixture ID
	"""
	from illumenate_lighting.illumenate_lighting.portal.rollout import require_configuration
	require_configuration("Linear Fixture")
	from illumenate_lighting.illumenate_lighting.api.configuration_contract import finite_number, parse_bool
	include_power_supply = parse_bool(include_power_supply, default=True)
	power_allocation = _power_allocation(power_allocation)
	equal_length_runs = parse_bool(equal_length_runs, default=False)
	_skip_record_creation = parse_bool(_skip_record_creation)
	if override_max_run_ft not in (None, ""):
		override_max_run_ft = finite_number(override_max_run_ft, minimum=0, field="maximum run override")
		if override_max_run_ft <= 0:
			frappe.throw("Maximum run override must be positive when supplied")
	else:
		override_max_run_ft = None
	# Auto-resolve endcap color from finish if not explicitly provided
	if not endcap_color_code and finish_code:
		endcap_color_code = resolve_endcap_color_from_finish(finish_code)

	# Convert string inputs to proper types if needed (Frappe passes all as strings from HTTP)
	try:
		requested_overall_length_mm = int(requested_overall_length_mm)
		qty = int(qty) if qty else 1
	except (ValueError, TypeError):
		return {
			"is_valid": False,
			"messages": [
				{
					"severity": "error",
					"text": "Invalid numeric value for requested_overall_length_mm or qty",
					"field": "requested_overall_length_mm",
				}
			],
			"computed": None,
			"resolved_items": None,
			"pricing": None,
			"configured_fixture_id": None,
		}

	# Initialize response structure
	response = {
		"is_valid": True,
		"messages": [],
		"computed": {
			# Task 3.1: Length Math
			"endcap_allowance_start_mm": 0.0,
			"endcap_allowance_end_mm": 0.0,
			"total_endcap_allowance_mm": 0.0,
			"leader_allowance_mm_per_fixture": 0.0,
			"internal_length_mm": 0,
			"tape_cut_length_mm": 0,
			"manufacturable_overall_length_mm": 0,
			"difference_mm": 0,
			"requested_overall_length_mm": 0,
			# Task 3.2: Segmentation Plan
			"segments_count": 0,
			"profile_stock_len_mm": 0,
			"segments": [],
			# Task 3.3: Run Splitting
			"runs_count": 0,
			"leader_qty": 0,
			"total_watts": 0.0,
			"max_run_ft_by_watts": None,
			"max_run_ft_by_voltage_drop": None,
			"max_run_ft_effective": None,
			"runs": [],
			# Task 3.4: Assembly Mode
			"assembly_mode": "ASSEMBLED",
			"assembled_max_len_mm": 0,
		},
		"resolved_items": {
			"profile_item": None,
			"lens_item": None,
			"endcap_item_start": None,
			"endcap_item_end": None,
			"mounting_item": None,
			"leader_item": None,
			"driver_plan": {"status": "suggested", "drivers": []},
		},
		"pricing": {
			"msrp_unit": 0.0, "tier_unit": 0.0, "discount_amount": 0.0,
			"discount_percentage": 0.0, "pricing_rule_name": None,
			"customer_group": None, "adder_breakdown": [], "item_pricing": [],
		},
		"configured_fixture_id": None,
	}

	# Step 1: Validate inputs
	validation_result = _validate_configuration(
		fixture_template_code,
		finish_code,
		lens_appearance_code,
		mounting_method_code,
		endcap_style_start_code,
		endcap_style_end_code,
		endcap_color_code,
		power_feed_type_code,
		environment_rating_code,
		tape_offering_id,
		requested_overall_length_mm,
	)

	response["is_valid"] = validation_result["is_valid"]
	response["messages"].extend(validation_result["messages"])

	if not response["is_valid"]:
		return response

	# Step 2: Compute dimensions and manufacturing outputs
	from illumenate_lighting.illumenate_lighting.api.linear_power import run_watt_limit

	computed_result = _compute_manufacturable_outputs(
		fixture_template_code,
		tape_offering_id,
		requested_overall_length_mm,
		endcap_style_start_code,
		endcap_style_end_code,
		power_feed_type_code,
		lens_appearance_code,
		finish_code,
		template_doc=validation_result.get("template_doc"),
		tape_offering_doc=validation_result.get("tape_offering_doc"),
		end_feed_direction_code=end_feed_direction_code,
		end_leader_len_mm=end_leader_len_mm,
		start_leader_len_mm=start_leader_len_mm,
		override_max_run_ft=override_max_run_ft,
		max_watts_per_run=run_watt_limit(
			fixture_template_code, validation_result.get("tape_offering_doc"), dimming_protocol_code
		),
		equal_length_runs=equal_length_runs,
	)

	response["computed"].update(computed_result)

	# Surface a caution message when the max run length was overridden
	if computed_result.get("override_max_run_ft_active"):
		response["messages"].append({
			"severity": "warning",
			"text": (
				f"⚠ Max run length overridden to {override_max_run_ft:g} ft. "
				"Verify compliance with applicable electrical codes."
			),
			"field": "override_max_run_ft",
		})

	# Step 2.5: Validate computed outputs for edge cases (Epic 2 Task 2.2)
	edge_case_messages, edge_case_blocks = _validate_computed_edge_cases(
		computed_result,
		validation_result.get("template_doc"),
		validation_result.get("tape_offering_doc"),
		relax_length_validation=relax_length_validation,
	)
	response["messages"].extend(edge_case_messages)

	# If any edge case produced a block, return invalid
	if edge_case_blocks:
		response["is_valid"] = False
		return response

	# Step 3: Resolve items
	resolved_result, mapping_messages, mappings_valid = _resolve_items(
		fixture_template_code,
		finish_code,
		lens_appearance_code,
		mounting_method_code,
		endcap_style_start_code,
		endcap_style_end_code,
		endcap_color_code,
		environment_rating_code,
		power_feed_type_code,
		template_doc=validation_result.get("template_doc"),
		tape_offering_doc=validation_result.get("tape_offering_doc"),
		end_feed_direction_code=end_feed_direction_code,
	)

	response["messages"].extend(mapping_messages)
	if not mappings_valid:
		response["is_valid"] = False
		response["resolved_items"].update(resolved_result)
		return response

	response["resolved_items"].update(resolved_result)
	response["messages"].extend(_tape_strip_messages(computed_result, resolved_result.get("profile_item")))

	# If no mounting accessory resolved (e.g. screw-through-back method),
	# ensure total_mounting_accessories is 0 since there's nothing to ship.
	if not resolved_result.get("mounting_item"):
		response["computed"]["total_mounting_accessories"] = 0

	# Step 3.5: Select driver plan (Epic 5 Task 5.1)
	if include_power_supply:
		driver_plan_result, driver_messages = _select_driver_plan(
			fixture_template_code,
			runs_count=computed_result["runs_count"],
			total_watts=computed_result["total_watts"],
			tape_offering_doc=validation_result.get("tape_offering_doc"),
			dimming_protocol_code=dimming_protocol_code,
			runs=computed_result["runs"],
			allocation=power_allocation,
		)
		response["messages"].extend(driver_messages)
		if driver_plan_result.get("status") != "selected":
			response["is_valid"] = False
			return response
	else:
		from illumenate_lighting.illumenate_lighting.api.linear_power import excluded
		driver_plan_result = excluded(computed_result["runs"], dimming_protocol_code)
	response["resolved_items"]["driver_plan"] = driver_plan_result

	# Step 4: Calculate pricing
	pricing_result = _calculate_pricing(
		fixture_template_code,
		resolved_result,
		computed_result,
		finish_code,
		lens_appearance_code,
		mounting_method_code,
		endcap_style_start_code,
		endcap_style_end_code,
		power_feed_type_code,
		environment_rating_code,
		tape_offering_id,
		qty,
		template_doc=validation_result.get("template_doc"),
		driver_plan=driver_plan_result,
	)

	response["pricing"].update(pricing_result)

	# Preview and persistence share one complete immutable build calculation.
	fixture = _create_or_update_configured_fixture(
		fixture_template_code,
		finish_code,
		lens_appearance_code,
		mounting_method_code,
		endcap_style_start_code,
		endcap_style_end_code,
		endcap_color_code,
		power_feed_type_code,
		environment_rating_code,
		tape_offering_id,
		requested_overall_length_mm,
		response["computed"],
		response["resolved_items"],
		response["pricing"],
		start_feed_direction_code=start_feed_direction_code,
		end_feed_direction_code=end_feed_direction_code,
		start_leader_len_mm=start_leader_len_mm,
		end_leader_len_mm=end_leader_len_mm,
		include_power_supply=include_power_supply,
		parent_configured_fixture=parent_configured_fixture,
		variant_origin=variant_origin,
		override_max_run_ft=override_max_run_ft if computed_result.get("override_max_run_ft_active") else None,
		in_memory=_skip_record_creation,
	)
	if _skip_record_creation:
		response["configured_fixture_id"] = None
		response["candidate_config_hash"] = fixture.config_hash
		response["candidate_part_number"] = fixture.display_part_number
		response["component_manifest"] = json.loads(fixture.component_manifest_json)
		response["cable_manifest"] = json.loads(fixture.cable_manifest_json)
		response["build_snapshot"] = json.loads(fixture.build_snapshot_json)
		response["pricing_inputs"] = {key: fixture.get(key) for key in ("fixture_template", "finish", "lens_appearance", "mounting_method", "endcap_style_start", "endcap_style_end", "power_feed_type", "environment_rating", "tape_offering")}
	else:
		response["configured_fixture_id"] = fixture
		_set_fixture_part_number_in_pricing(response, fixture)

	# Add inch values to computed results for US market display
	response["computed"] = add_inch_values_to_computed(response["computed"])

	return response


@frappe.whitelist()
@template_scoped("ilL-Fixture-Template", "fixture_template_code")
def validate_and_quote_inches(
	fixture_template_code: str,
	finish_code: str,
	lens_appearance_code: str,
	mounting_method_code: str,
	endcap_style_start_code: str,
	endcap_style_end_code: str,
	power_feed_type_code: str,
	environment_rating_code: str,
	tape_offering_id: str,
	requested_overall_length_in: float,
	endcap_color_code: str = None,
	dimming_protocol_code: str = None,
	qty: int | str | None = 1,
	include_power_supply: bool | str | None = True,
	power_allocation: str | None = None,
	_skip_record_creation: bool | str | None = False,
	parent_configured_fixture: str | None = None,
	variant_origin: str | None = None,
) -> dict[str, Any]:
	"""
	Validate and quote a fixture configuration with length input in inches.

	This is a convenience wrapper around validate_and_quote that accepts
	the requested length in inches instead of millimeters, making it easier
	for US market users to work with familiar units.

	The length is converted to mm internally, and the response includes
	both mm and inch values for all computed dimensions.

	Args:
		fixture_template_code: Code of the fixture template
		finish_code: Finish option code
		lens_appearance_code: Lens appearance option code
		mounting_method_code: Mounting method option code
		endcap_style_start_code: Endcap style option code for start end
		endcap_style_end_code: Endcap style option code for end end
		endcap_color_code: Endcap color option code (auto-resolved from finish if not provided)
		power_feed_type_code: Power feed type option code
		environment_rating_code: Environment rating option code
		tape_offering_id: Tape offering ID or code
		requested_overall_length_in: Requested overall length in INCHES
		dimming_protocol_code: User's desired dimming protocol (filters drivers by input_protocol)
		qty: Quantity (default: 1)

	Returns:
		dict: Response with validation status, computed values (in both mm and inches),
		      resolved items, pricing, and configured fixture ID
	"""
	# Auto-resolve endcap color from finish if not explicitly provided
	if not endcap_color_code and finish_code:
		endcap_color_code = resolve_endcap_color_from_finish(finish_code)
	# Convert inches to mm
	try:
		requested_overall_length_in = float(requested_overall_length_in)
		requested_overall_length_mm = inches_to_mm(requested_overall_length_in, round_to_int=True)
		if not requested_overall_length_mm or requested_overall_length_mm <= 0:
			return {
				"is_valid": False,
				"messages": [
					{
						"severity": "error",
						"text": "Requested length must be greater than 0 inches",
						"field": "requested_overall_length_in",
					}
				],
				"computed": None,
				"resolved_items": None,
				"pricing": None,
				"configured_fixture_id": None,
			}
	except (ValueError, TypeError):
		return {
			"is_valid": False,
			"messages": [
				{
					"severity": "error",
					"text": "Invalid numeric value for requested_overall_length_in",
					"field": "requested_overall_length_in",
				}
			],
			"computed": None,
			"resolved_items": None,
			"pricing": None,
			"configured_fixture_id": None,
		}

	# Delegate to the main function with mm value
	return validate_and_quote(
		fixture_template_code=fixture_template_code,
		finish_code=finish_code,
		lens_appearance_code=lens_appearance_code,
		mounting_method_code=mounting_method_code,
		endcap_style_start_code=endcap_style_start_code,
		endcap_style_end_code=endcap_style_end_code,
		endcap_color_code=endcap_color_code,
		power_feed_type_code=power_feed_type_code,
		environment_rating_code=environment_rating_code,
		tape_offering_id=tape_offering_id,
		requested_overall_length_mm=requested_overall_length_mm,
		dimming_protocol_code=dimming_protocol_code,
		qty=qty,
		include_power_supply=include_power_supply,
		power_allocation=power_allocation,
		_skip_record_creation=_skip_record_creation,
		parent_configured_fixture=parent_configured_fixture,
		variant_origin=variant_origin,
	)


@frappe.whitelist()
@template_scoped("ilL-Fixture-Template", "fixture_template_code")
def validate_and_quote_with_output(
	fixture_template_code: str,
	finish_code: str,
	lens_appearance_code: str,
	mounting_method_code: str,
	endcap_style_start_code: str,
	endcap_style_end_code: str,
	power_feed_type_code: str,
	environment_rating_code: str,
	led_package_code: str,
	cct_code: str,
	delivered_output_value: int,
	requested_overall_length_mm: int,
	endcap_color_code: str = None,
	dimming_protocol_code: str = None,
	qty: int | str | None = 1,
	include_power_supply: bool | str | None = True,
	power_allocation: str | None = None,
	start_feed_direction_code: str = None,
	end_feed_direction_code: str = "C",
	start_leader_len_mm: int = 0,
	end_leader_len_mm: int = 0,
	_skip_record_creation: bool | str | None = False,
	parent_configured_fixture: str | None = None,
	variant_origin: str | None = None,
) -> dict[str, Any]:
	"""
	Validate and quote a fixture configuration using the new cascading configurator flow.

	This is an alternative entry point that uses the new flow where:
	- User selects LED Package, Environment Rating, CCT, Lens Appearance
	- User selects a delivered output value (computed lm/ft after lens transmission)
	- The tape offering is auto-selected based on these parameters

	The flow automatically determines the tape offering based on selections, then
	delegates to the standard validate_and_quote function.

	Args:
		fixture_template_code: Code of the fixture template
		finish_code: Finish option code
		lens_appearance_code: Lens appearance option code
		mounting_method_code: Mounting method option code
		endcap_style_start_code: Endcap style option code for start end
		endcap_style_end_code: Endcap style option code for end end
		endcap_color_code: Endcap color option code (auto-resolved from finish if not provided)
		power_feed_type_code: Power feed type option code
		environment_rating_code: Environment rating option code
		led_package_code: LED Package code (new cascading flow)
		cct_code: CCT code (new cascading flow)
		delivered_output_value: User's selected delivered output in lm/ft (rounded to 50)
		requested_overall_length_mm: Requested overall length in millimeters
		dimming_protocol_code: User's desired dimming protocol (optional)
		qty: Quantity (default: 1)

	Returns:
		dict: Response containing validation status, computed values, resolved items,
		      pricing, configured fixture ID, and auto-selected tape details
	"""
	# Auto-resolve endcap color from finish if not explicitly provided
	if not endcap_color_code and finish_code:
		endcap_color_code = resolve_endcap_color_from_finish(finish_code)
	# Convert string inputs to proper types
	try:
		requested_overall_length_mm = int(requested_overall_length_mm)
		delivered_output_value = int(delivered_output_value)
		qty = int(qty) if qty else 1
	except (ValueError, TypeError):
		return {
			"is_valid": False,
			"messages": [
				{
					"severity": "error",
					"text": "Invalid numeric value for length, output, or qty",
					"field": "requested_overall_length_mm",
				}
			],
			"computed": None,
			"resolved_items": None,
			"pricing": None,
			"configured_fixture_id": None,
			"auto_selected_tape": None,
		}

	# Auto-select the tape based on the configuration
	tape_result = auto_select_tape_for_configuration(
		fixture_template_code=fixture_template_code,
		led_package_code=led_package_code,
		environment_rating_code=environment_rating_code,
		cct_code=cct_code,
		lens_appearance_code=lens_appearance_code,
		delivered_output_value=delivered_output_value,
	)

	if not tape_result.get("success") or not tape_result.get("tape_offering_id"):
		return {
			"is_valid": False,
			"messages": [
				{
					"severity": "error",
					"text": tape_result.get("error") or "Could not determine tape for selected configuration",
					"field": "delivered_output_value",
				}
			],
			"computed": None,
			"resolved_items": None,
			"pricing": None,
			"configured_fixture_id": None,
			"auto_selected_tape": None,
		}

	tape_offering_id = tape_result["tape_offering_id"]

	# Call the standard validate_and_quote with the auto-selected tape
	result = validate_and_quote(
		fixture_template_code=fixture_template_code,
		finish_code=finish_code,
		lens_appearance_code=lens_appearance_code,
		mounting_method_code=mounting_method_code,
		endcap_style_start_code=endcap_style_start_code,
		endcap_style_end_code=endcap_style_end_code,
		endcap_color_code=endcap_color_code,
		power_feed_type_code=power_feed_type_code,
		environment_rating_code=environment_rating_code,
		tape_offering_id=tape_offering_id,
		requested_overall_length_mm=requested_overall_length_mm,
		dimming_protocol_code=dimming_protocol_code,
		qty=qty,
		include_power_supply=include_power_supply,
		power_allocation=power_allocation,
		start_feed_direction_code=start_feed_direction_code,
		end_feed_direction_code=end_feed_direction_code,
		start_leader_len_mm=start_leader_len_mm,
		end_leader_len_mm=end_leader_len_mm,
		_skip_record_creation=_skip_record_creation,
		parent_configured_fixture=parent_configured_fixture,
		variant_origin=variant_origin,
	)

	# Add the auto-selected tape info to the response
	result["auto_selected_tape"] = {
		"tape_offering_id": tape_offering_id,
		"tape_details": tape_result.get("tape_details"),
		"delivered_output_lm_ft": delivered_output_value,
		"led_package": led_package_code,
		"cct": cct_code,
	}

	# Add info message about auto-selection
	if result.get("messages") is None:
		result["messages"] = []
	result["messages"].append({
		"severity": "info",
		"text": f"Tape '{tape_offering_id}' was automatically selected based on your output choice of {delivered_output_value} lm/ft",
		"field": None,
	})

	if tape_result.get("warning"):
		result["messages"].append({
			"severity": "warning",
			"text": tape_result["warning"],
			"field": None,
		})

	return result


@frappe.whitelist()
@template_scoped("ilL-Fixture-Template", "fixture_template_code")
@price_scoped
def validate_and_quote_multisegment_with_output(
	fixture_template_code: str,
	finish_code: str,
	lens_appearance_code: str,
	mounting_method_code: str,
	environment_rating_code: str,
	led_package_code: str,
	endcap_color_code: str = None,
	cct_code: str = None,
	delivered_output_value: int | str | None = None,
	segments_json: str = None,
	dimming_protocol_code: str = None,
	qty: int | str | None = 1,
	include_power_supply: bool | str | None = True,
	power_allocation: str | None = None,
	_skip_record_creation: bool | str | None = False,
	parent_configured_fixture: str | None = None,
	variant_origin: str | None = None,
	override_max_run_ft: float | str | None = None,
	equal_length_runs: bool | str | None = False,
) -> dict[str, Any]:
	"""
	Validate and quote a multi-segment fixture using the output-based cascading flow.

	This combines:
	- Multi-segment fixture support (segments with jumpers/endcaps)
	- Output-based tape auto-selection (user picks output level, tape is auto-selected)

	Args:
		fixture_template_code: Code of the fixture template
		finish_code: Finish option code
		lens_appearance_code: Lens appearance option code
		mounting_method_code: Mounting method option code
		endcap_color_code: Endcap color option code (auto-resolved from finish if not provided)
		environment_rating_code: Environment rating option code
		led_package_code: LED Package code (new cascading flow)
		cct_code: CCT code (new cascading flow)
		delivered_output_value: User's selected delivered output in lm/ft (rounded to 50)
		segments_json: JSON string array of segment definitions
		dimming_protocol_code: User's desired dimming protocol
		qty: Quantity (default: 1)

	Returns:
		dict: Response containing validation status, computed values, resolved items,
		      pricing, configured fixture ID, and auto-selected tape info
	"""
	# Auto-resolve endcap color from finish if not explicitly provided
	if not endcap_color_code and finish_code:
		endcap_color_code = resolve_endcap_color_from_finish(finish_code)

	# Convert delivered_output_value to int
	try:
		delivered_output_value = int(delivered_output_value)
		qty = int(qty) if qty else 1
	except (ValueError, TypeError):
		return {
			"is_valid": False,
			"messages": [
				{
					"severity": "error",
					"text": "Invalid numeric value for delivered_output_value or qty",
					"field": "delivered_output_value",
				}
			],
			"computed": None,
			"resolved_items": None,
			"pricing": None,
			"configured_fixture_id": None,
			"auto_selected_tape": None,
		}

	# Auto-select the tape based on the configuration
	tape_result = auto_select_tape_for_configuration(
		fixture_template_code=fixture_template_code,
		led_package_code=led_package_code,
		environment_rating_code=environment_rating_code,
		cct_code=cct_code,
		lens_appearance_code=lens_appearance_code,
		delivered_output_value=delivered_output_value,
	)

	if not tape_result.get("success") or not tape_result.get("tape_offering_id"):
		return {
			"is_valid": False,
			"messages": [
				{
					"severity": "error",
					"text": tape_result.get("error") or "Could not determine tape for selected configuration",
					"field": "delivered_output_value",
				}
			],
			"computed": None,
			"resolved_items": None,
			"pricing": None,
			"configured_fixture_id": None,
			"auto_selected_tape": None,
		}

	tape_offering_id = tape_result["tape_offering_id"]

	# Delegate to the standard multi-segment function
	result = validate_and_quote_multisegment(
		fixture_template_code=fixture_template_code,
		finish_code=finish_code,
		lens_appearance_code=lens_appearance_code,
		mounting_method_code=mounting_method_code,
		endcap_color_code=endcap_color_code,
		environment_rating_code=environment_rating_code,
		tape_offering_id=tape_offering_id,
		segments_json=segments_json,
		dimming_protocol_code=dimming_protocol_code,
		qty=qty,
		include_power_supply=include_power_supply,
		power_allocation=power_allocation,
		_skip_record_creation=_skip_record_creation,
		parent_configured_fixture=parent_configured_fixture,
		variant_origin=variant_origin,
		override_max_run_ft=override_max_run_ft,
		equal_length_runs=equal_length_runs,
	)

	# Add auto-selected tape info
	result["auto_selected_tape"] = {
		"tape_offering_id": tape_offering_id,
		"led_package_code": led_package_code,
		"cct_code": cct_code,
		"delivered_output_value": delivered_output_value,
	}

	# Add info message about auto-selection
	if result.get("messages") is None:
		result["messages"] = []
	result["messages"].insert(0, {
		"severity": "info",
		"text": f"Tape '{tape_offering_id}' was automatically selected based on your output choice of {delivered_output_value} lm/ft",
		"field": None,
	})

	if tape_result.get("warning"):
		result["messages"].append({
			"severity": "warning",
			"text": tape_result["warning"],
			"field": None,
		})

	return result


@frappe.whitelist()
@template_scoped("ilL-Fixture-Template", "fixture_template_code")
@price_scoped
def validate_and_quote_multisegment(
	fixture_template_code: str,
	finish_code: str,
	lens_appearance_code: str,
	mounting_method_code: str,
	environment_rating_code: str,
	tape_offering_id: str,
	segments_json: str,
	endcap_color_code: str = None,
	dimming_protocol_code: str = None,
	qty: int | str | None = 1,
	include_power_supply: bool | str | None = True,
	power_allocation: str | None = None,
	_skip_record_creation: bool | str | None = False,
	parent_configured_fixture: str | None = None,
	variant_origin: str | None = None,
	override_max_run_ft: float | str | None = None,
	equal_length_runs: bool | str | None = False,
) -> dict[str, Any]:
	"""
	Validate and quote a multi-segment fixture configuration.

	This handles fixtures with multiple user-defined segments connected by jumper cables.
	Each segment can have a different length. The first segment starts with a leader cable,
	and subsequent segments inherit their start from the prior segment's end (jumper).
	The fixture must end with an Endcap on the final segment.

	Args:
		fixture_template_code: Code of the fixture template
		finish_code: Finish option code
		lens_appearance_code: Lens appearance option code
		mounting_method_code: Mounting method option code
		endcap_color_code: Endcap color option code (auto-resolved from finish if not provided)
		environment_rating_code: Environment rating option code
		tape_offering_id: Tape offering ID or code
		segments_json: JSON string array of segment definitions
		dimming_protocol_code: User's desired dimming protocol
		qty: Quantity (default: 1)
		override_max_run_ft: Optional user-supplied max run length (ft) that
			replaces the computed effective max run for the fixture as a
			whole. Applies across all segments/runs, not per-segment — if the
			fixture's total tape length exceeds it, a new run (with its own
			leader cable and power supply output) is still required.
		equal_length_runs: Split the fixture's total tape into the fewest
			equal-length runs within the max run length instead of full runs
			then a remainder. Default False keeps the remainder method.

	Returns:
		dict: Response containing validation status, computed values, resolved items,
		      pricing, and configured fixture ID
	"""
	# Auto-resolve endcap color from finish if not explicitly provided
	if not endcap_color_code and finish_code:
		endcap_color_code = resolve_endcap_color_from_finish(finish_code)

	from illumenate_lighting.illumenate_lighting.portal.rollout import require_configuration
	require_configuration("Linear Fixture")
	from illumenate_lighting.illumenate_lighting.api.configuration_contract import finite_number, parse_bool
	include_power_supply = parse_bool(include_power_supply, default=True)
	power_allocation = _power_allocation(power_allocation)
	equal_length_runs = parse_bool(equal_length_runs, default=False)
	_skip_record_creation = parse_bool(_skip_record_creation)
	if override_max_run_ft not in (None, ""):
		override_max_run_ft = finite_number(override_max_run_ft, minimum=0, field="maximum run override")
		if override_max_run_ft <= 0:
			frappe.throw("Maximum run override must be positive when supplied")
	else:
		override_max_run_ft = None

	# Parse segments
	try:
		segments = json.loads(segments_json) if isinstance(segments_json, str) else segments_json
		qty = int(qty) if qty else 1
	except (ValueError, TypeError, json.JSONDecodeError) as e:
		return {
			"is_valid": False,
			"messages": [
				{
					"severity": "error",
					"text": f"Invalid segments data: {str(e)}",
					"field": "segments_json",
				}
			],
			"computed": None,
			"resolved_items": None,
			"pricing": None,
			"configured_fixture_id": None,
		}

	if not segments or len(segments) == 0:
		return {
			"is_valid": False,
			"messages": [
				{
					"severity": "error",
					"text": "At least one segment is required",
					"field": "segments_json",
				}
			],
			"computed": None,
			"resolved_items": None,
			"pricing": None,
			"configured_fixture_id": None,
		}

	# Validate last segment ends with Endcap
	last_segment = segments[-1]
	if last_segment.get("end_type") != "Endcap":
		return {
			"is_valid": False,
			"messages": [
				{
					"severity": "error",
					"text": "The fixture must end with an Endcap on the last segment",
					"field": "segments_json",
				}
			],
			"computed": None,
			"resolved_items": None,
			"pricing": None,
			"configured_fixture_id": None,
		}

	# Initialize response structure
	response = {
		"is_valid": True,
		"messages": [],
		"computed": {
			"total_requested_length_mm": 0,
			"manufacturable_overall_length_mm": 0,
			"user_segment_count": len(segments),
			"segments_count": 0,
			"runs_count": 0,
			"total_watts": 0.0,
			"total_endcaps": 0,
			"total_mounting_accessories": 0,
			"assembly_mode": "ASSEMBLED",
			"build_description": "",
			"segments": [],
			"runs": [],
		},
		"resolved_items": {
			"profile_item": None,
			"lens_item": None,
			"endcap_item_start": None,
			"endcap_item_end": None,
			"mounting_item": None,
			"leader_item": None,
			"driver_plan": {"status": "suggested", "drivers": []},
		},
		"pricing": {
			"msrp_unit": 0.0, "tier_unit": 0.0, "discount_amount": 0.0,
			"discount_percentage": 0.0, "pricing_rule_name": None,
			"customer_group": None, "adder_breakdown": [], "item_pricing": [],
		},
		"configured_fixture_id": None,
	}

	# Step 1: Basic validation
	if not frappe.db.exists("ilL-Fixture-Template", fixture_template_code):
		response["is_valid"] = False
		response["messages"].append({
			"severity": "error",
			"text": f"Fixture template '{fixture_template_code}' not found",
			"field": "fixture_template_code",
		})
		return response

	template_doc = frappe.get_doc("ilL-Fixture-Template", fixture_template_code)
	if not template_doc.is_active:
		response["is_valid"] = False
		response["messages"].append({
			"severity": "error",
			"text": f"Fixture template '{fixture_template_code}' is inactive",
			"field": "fixture_template_code",
		})
		return response
	refusal = pre_assembled_refusal(template_doc)
	if refusal:
		response["is_valid"] = False
		response["messages"].append({"severity": "error", "text": refusal, "field": "fixture_template_code"})
		return response

	# Validate tape offering
	if not frappe.db.exists("ilL-Rel-Tape Offering", tape_offering_id):
		response["is_valid"] = False
		response["messages"].append({
			"severity": "error",
			"text": f"Tape offering '{tape_offering_id}' not found",
			"field": "tape_offering_id",
		})
		return response

	tape_offering_doc = frappe.get_doc("ilL-Rel-Tape Offering", tape_offering_id)

	# S2: block configurations whose tape spec lacks the electrical inputs the
	# engine needs (watts/ft, cut increment) instead of silently substituting
	# hard-coded defaults during computation.
	if frappe.db.exists("ilL-Spec-LED Tape", tape_offering_doc.tape_spec):
		tape_spec_doc = frappe.get_doc("ilL-Spec-LED Tape", tape_offering_doc.tape_spec)
		tape_spec_messages = _validate_tape_spec_inputs(tape_offering_doc, tape_spec_doc)
		if tape_spec_messages:
			response["is_valid"] = False
			response["messages"].extend(tape_spec_messages)
			return response

	# Step 2: Compute multi-segment outputs
	from illumenate_lighting.illumenate_lighting.api.linear_power import run_watt_limit

	computed_result = _compute_multisegment_outputs(
		fixture_template_code,
		tape_offering_id,
		segments,
		environment_rating_code,
		endcap_color_code,
		finish_code,
		lens_appearance_code,
		template_doc=template_doc,
		tape_offering_doc=tape_offering_doc,
		override_max_run_ft=override_max_run_ft,
		max_watts_per_run=run_watt_limit(fixture_template_code, tape_offering_doc, dimming_protocol_code),
		equal_length_runs=equal_length_runs,
	)

	response["computed"].update(computed_result)

	# Surface a caution message when the max run length was overridden
	if computed_result.get("override_max_run_ft_active"):
		response["messages"].append({
			"severity": "warning",
			"text": (
				f"⚠ Max run length overridden to {override_max_run_ft:g} ft. "
				"Verify compliance with applicable electrical codes."
			),
			"field": "override_max_run_ft",
		})

	if computed_result.get("has_errors"):
		response["is_valid"] = False
		response["messages"].extend(computed_result.get("error_messages", []))
		return response

	# Step 3: Resolve items for multi-segment
	resolved_result, mapping_messages, mappings_valid = _resolve_multisegment_items(
		fixture_template_code,
		finish_code,
		lens_appearance_code,
		mounting_method_code,
		endcap_color_code,
		environment_rating_code,
		segments,
		template_doc=template_doc,
		tape_offering_doc=tape_offering_doc,
	)

	response["messages"].extend(mapping_messages)
	if not mappings_valid:
		response["is_valid"] = False
		response["resolved_items"].update(resolved_result)
		return response

	response["resolved_items"].update(resolved_result)
	response["messages"].extend(_tape_strip_messages(computed_result, resolved_result.get("profile_item")))

	# If no mounting accessory resolved (e.g. screw-through-back method),
	# ensure total_mounting_accessories is 0 since there's nothing to ship.
	if not resolved_result.get("mounting_item"):
		response["computed"]["total_mounting_accessories"] = 0

	# Step 3.5: Select driver plan (Epic 5 Task 5.1)
	if include_power_supply:
		driver_plan_result, driver_messages = _select_driver_plan(
			fixture_template_code,
			runs_count=computed_result["runs_count"],
			total_watts=computed_result["total_watts"],
			tape_offering_doc=tape_offering_doc,
			dimming_protocol_code=dimming_protocol_code,
			runs=computed_result["runs"],
			allocation=power_allocation,
		)
		response["messages"].extend(driver_messages)
		if driver_plan_result.get("status") != "selected":
			response["is_valid"] = False
			return response
	else:
		from illumenate_lighting.illumenate_lighting.api.linear_power import excluded
		driver_plan_result = excluded(computed_result["runs"], dimming_protocol_code)
	response["resolved_items"]["driver_plan"] = driver_plan_result

	# Step 4: Calculate pricing
	# For multi-segment, use the first segment's start power feed type
	first_segment = segments[0]
	start_power_feed_type = first_segment.get("start_power_feed_type", "")

	pricing_result = _calculate_pricing(
		fixture_template_code,
		resolved_result,
		computed_result,
		finish_code,
		lens_appearance_code,
		mounting_method_code,
		# E11: use the real resolved endcap style codes for the multi-segment
		# fixture (start + end) so endcap adders are priced correctly. Fall
		# back to the prior placeholders only if resolution produced nothing.
		resolved_result.get("endcap_style_start") or "FEED_THROUGH",
		resolved_result.get("endcap_style_end") or "SOLID",
		start_power_feed_type,
		environment_rating_code,
		tape_offering_id,
		qty,
		template_doc=template_doc,
		driver_plan=driver_plan_result,
	)

	response["pricing"].update(pricing_result)

	# Preview and persistence share one complete immutable build calculation.
	fixture = _create_or_update_multisegment_fixture(
		fixture_template_code,
		finish_code,
		lens_appearance_code,
		mounting_method_code,
		endcap_color_code,
		environment_rating_code,
		tape_offering_id,
		segments,
		response["computed"],
		response["resolved_items"],
		response["pricing"],
		include_power_supply=include_power_supply,
		parent_configured_fixture=parent_configured_fixture,
		variant_origin=variant_origin,
		override_max_run_ft=override_max_run_ft if computed_result.get("override_max_run_ft_active") else None,
		in_memory=_skip_record_creation,
	)
	if _skip_record_creation:
		response["configured_fixture_id"] = None
		response["candidate_config_hash"] = fixture.config_hash
		response["candidate_part_number"] = fixture.display_part_number
		response["component_manifest"] = json.loads(fixture.component_manifest_json)
		response["cable_manifest"] = json.loads(fixture.cable_manifest_json)
		response["build_snapshot"] = json.loads(fixture.build_snapshot_json)
		response["pricing_inputs"] = {key: fixture.get(key) for key in ("fixture_template", "finish", "lens_appearance", "mounting_method", "endcap_style_start", "endcap_style_end", "power_feed_type", "environment_rating", "tape_offering")}
	else:
		response["configured_fixture_id"] = fixture
		_set_fixture_part_number_in_pricing(response, fixture)

	if response["is_valid"]:
		response["messages"].append({
			"severity": "info",
			"text": "Multi-segment configuration validated successfully",
			"field": None,
		})

	# Add inch values to computed results for US market display
	response["computed"] = add_inch_values_to_computed(response["computed"])

	return response


def _resolve_multisegment_endcap_allowances(
	fixture_template_code: str, endcap_color_code: str
) -> dict[str, float]:
	"""Resolve per-side endcap allowances (mm) from the Endcap Style attribute.

	Returns a mapping of endcap *type* ("Feed-Through" / "Solid") to the
	``allowance_mm_per_side`` configured on the matching
	``ilL-Attribute-Endcap Style`` record for this template/colour. This makes
	the multi-segment length math attribute-driven (E1) instead of relying on a
	hard-coded constant. Returns an empty dict when nothing can be resolved so
	callers can fall back to their default.
	"""
	result: dict[str, float] = {}
	try:
		candidates = frappe.get_all(
			"ilL-Rel-Endcap-Map",
			filters={
				"fixture_template": fixture_template_code,
				"endcap_color": endcap_color_code,
				"is_active": 1,
			},
			fields=["endcap_style"],
		)
		style_names = list({c.endcap_style for c in candidates if c.endcap_style})
		if not style_names:
			return result
		styles = frappe.get_all(
			"ilL-Attribute-Endcap Style",
			filters={"name": ["in", style_names]},
			fields=["name", "style", "supports_feed", "allowance_mm_per_side"],
		)
		for s in styles:
			allowance = float(s.get("allowance_mm_per_side") or 0)
			style_name = (s.get("style") or "").lower()
			is_feed = bool(s.get("supports_feed")) or "feed" in style_name
			if is_feed:
				result.setdefault("Feed-Through", allowance)
			if "solid" in style_name or not is_feed:
				result.setdefault("Solid", allowance)
	except Exception:
		return result
	return result


def _compute_multisegment_outputs(
	fixture_template_code: str,
	tape_offering_id: str,
	segments: list,
	environment_rating_code: str,
	endcap_color_code: str,
	finish_code: str,
	lens_appearance_code: str,
	template_doc=None,
	tape_offering_doc=None,
	override_max_run_ft: float | None = None,
	max_watts_per_run: float | None = None,
	equal_length_runs: bool = False,
) -> dict[str, Any]:
	"""
	Compute manufacturable outputs for a multi-segment fixture.

	This processes each user-defined segment, calculates tape runs, profile/lens
	segments, endcaps, and mounting accessories needed for the build.

	Args:
		fixture_template_code: Code of the fixture template
		tape_offering_id: Tape offering ID
		segments: List of user-defined segments
		environment_rating_code: Environment rating code
		endcap_color_code: Endcap color code
		finish_code: Finish code
		lens_appearance_code: Lens appearance code
		template_doc: Pre-fetched template document
		tape_offering_doc: Pre-fetched tape offering document
		override_max_run_ft: Optional user-supplied max run length (ft) that
			replaces the computed effective max run for the fixture as a
			whole (applies across all segments/runs, not per-segment).
		max_watts_per_run: Largest load one eligible supply output carries
			(see linear_power.run_watt_limit); defaults to 85 W.
		equal_length_runs: Split the total tape into the fewest equal runs
			instead of full runs then a remainder.

	Returns:
		dict: Computed values for the multi-segment fixture
	"""
	# Constants
	MAX_WATTS_PER_RUN = max_watts_per_run or 85.0
	MM_PER_FOOT = 304.8

	# Get template and tape docs if not passed
	if template_doc is None:
		template_doc = frappe.get_doc("ilL-Fixture-Template", fixture_template_code)
	if tape_offering_doc is None:
		tape_offering_doc = frappe.get_doc("ilL-Rel-Tape Offering", tape_offering_id)

	# Get tape spec for calculations.
	# S2: no silent 50 mm / 5 W/ft fallback — callers validate the tape-spec
	# electrical inputs via `_validate_tape_spec_inputs` before computing.
	tape_spec_doc = frappe.get_doc("ilL-Spec-LED Tape", tape_offering_doc.tape_spec)
	cut_increment_mm = float(
		tape_offering_doc.cut_increment_mm_override
		or tape_spec_doc.cut_increment_mm
	)
	watts_per_ft = float(
		tape_offering_doc.watts_per_ft_override
		or tape_spec_doc.watts_per_foot
	)
	max_run_length_ft_voltage_drop = tape_spec_doc.voltage_drop_max_run_length_ft

	# Get profile stock length
	profile_stock_len_mm = float(template_doc.default_profile_stock_len_mm or 2000)
	leader_allowance_mm = float(template_doc.leader_allowance_mm_per_fixture or 15)
	assembled_max_len_mm = float(template_doc.assembled_max_len_mm or 2590)

	# E1: Resolve attribute-driven per-side endcap allowances for this
	# template/colour. Falls back to a default when not configured.
	DEFAULT_ENDCAP_ALLOWANCE_PER_SIDE = 5.0  # mm
	endcap_allowance_by_type = _resolve_multisegment_endcap_allowances(
		fixture_template_code, endcap_color_code
	)

	# Parallel tape strips (template): the run rows below are circuits (one leader each).
	strip_count, strip_mode = tape_strips.strip_setup(template_doc)

	# Compute max run length. The watt cap is the load on one circuit: in Single
	# Feed one leader carries every strip.
	if strip_count > 1:
		max_run_ft_by_watts = tape_strips.watt_cap_run_ft(MAX_WATTS_PER_RUN, watts_per_ft, strip_count, strip_mode)
	elif watts_per_ft > 0:
		max_run_ft_by_watts = MAX_WATTS_PER_RUN / watts_per_ft
	else:
		max_run_ft_by_watts = float("inf")

	if max_run_length_ft_voltage_drop and max_run_length_ft_voltage_drop > 0:
		max_run_ft_effective = min(max_run_ft_by_watts, float(max_run_length_ft_voltage_drop))
	else:
		max_run_ft_effective = max_run_ft_by_watts

	# User override: replaces both the watts and voltage-drop limits entirely,
	# for the fixture as a whole (not per-segment). If a multi-segment fixture
	# exceeds this length, it needs a new run with its own leader cable/power
	# supply output, exactly as it would with the computed effective max.
	override_max_run_ft_active = False
	if override_max_run_ft is not None and override_max_run_ft > 0:
		max_run_ft_effective = float(override_max_run_ft)
		override_max_run_ft_active = True

	max_run_mm = max_run_ft_effective * MM_PER_FOOT if max_run_ft_effective != float("inf") else float("inf")

	# ==========================================================================
	# PHASE 1: Process each user segment to calculate segment data
	# ==========================================================================
	total_requested_length = 0
	total_manufacturable_length = 0
	total_tape_length = 0
	total_endcaps = 0
	all_segments = []
	build_description_parts = []  # mm version for internal/BOM use
	build_description_display_parts = []  # inches version for public display

	error_messages = []
	has_errors = False

	# Collect segment data first
	segment_data_list = []

	# Global running index across all physical profile/lens pieces produced
	# for this fixture. When a user segment is longer than the profile stock
	# length, it is split into multiple physical pieces (joined in the field)
	# and the fixture is shipped in pieces; the sequential `segment_index`
	# below numbers those physical pieces, not the user segments.
	global_seg_index = 0

	for idx, user_seg in enumerate(segments):
		seg_index = idx + 1
		# E16: coerce client-supplied numerics safely; a non-numeric value
		# yields a field-level error rather than an unhandled 500.
		ok_req, requested_len = _coerce_segment_int(user_seg.get("requested_length_mm", 0), 0)
		end_type = user_seg.get("end_type", "Endcap")
		start_feed_direction = user_seg.get("start_feed_direction", "")
		start_power_feed = user_seg.get("start_power_feed_type", "")
		ok_start, start_cable_len = _coerce_segment_int(user_seg.get("start_leader_cable_length_mm", 300), 300)
		end_feed_direction = user_seg.get("end_feed_direction", "") if end_type == "Jumper" else ""
		end_power_feed = user_seg.get("end_power_feed_type", "") if end_type == "Jumper" else ""
		if end_type == "Jumper":
			ok_end, end_cable_len = _coerce_segment_int(user_seg.get("end_jumper_cable_length_mm", 300), 300)
		else:
			ok_end, end_cable_len = True, 0

		if not (ok_req and ok_start and ok_end):
			error_messages.append({
				"severity": "error",
				"text": f"Segment {seg_index}: Numeric fields must be whole numbers",
				"field": "segments_json",
			})
			has_errors = True
			continue

		if requested_len <= 0:
			error_messages.append({
				"severity": "error",
				"text": f"Segment {seg_index}: Requested length must be greater than 0",
				"field": "segments_json",
			})
			has_errors = True
			continue

		total_requested_length += requested_len

		# Calculate endcap allowances for this segment
		# EVERY segment end needs an endcap:
		# - Start endcap: Feed-Through if power feed type is "END" or if this is NOT the first segment
		#   (subsequent segments receive jumper cables from previous segment, requiring feed-through)
		# - End endcap: Feed-Through if end_type is "Jumper" (cable exits), Solid if end_type is "Endcap"
		#
		# For multi-segment fixtures connected by jumper cables:
		#   - Seg 1 Start: Feed-Through (for leader cable)
		#   - Seg 1 End: Feed-Through (for jumper cable exiting)
		#   - Seg 2 Start: Feed-Through (for jumper cable entering)
		#   - Seg 2 End: Feed-Through (for jumper cable exiting)
		#   - ... and so on ...
		#   - Last Seg End: Solid (caps the fixture)
		
		# Start endcap type:
		# - First segment (idx=0): Feed-Through if any power feed type is specified
		#   (leader cable enters through the endcap), else Solid
		# - Subsequent segments: Always Feed-Through (receive jumper from previous segment)
		if idx == 0:
			start_endcap_type = "Feed-Through" if start_power_feed else "Solid"
		else:
			# Segments after the first receive a jumper cable - always need feed-through
			start_endcap_type = "Feed-Through"
		
		# End endcap type:
		# - Jumper: Feed-Through (cable exits to next segment)
		# - Endcap: Solid (caps the fixture)
		end_endcap_type = "Feed-Through" if end_type == "Jumper" else "Solid"

		# Standard endcap allowance (E1: attribute-driven per-side allowance,
		# resolved from the Endcap Style attribute, falling back to the default).
		start_allowance = endcap_allowance_by_type.get(
			start_endcap_type, DEFAULT_ENDCAP_ALLOWANCE_PER_SIDE
		)
		end_allowance = endcap_allowance_by_type.get(
			end_endcap_type, DEFAULT_ENDCAP_ALLOWANCE_PER_SIDE
		)

		# Calculate internal length for this segment
		# EVERY segment needs endcap allowance on BOTH ends:
		# - Start: always has an endcap (feed-through or solid)
		# - End: always has an endcap (feed-through for jumper, solid for cap)
		total_endcap_allowance = start_allowance + end_allowance  # Both ends

		# E2: the per-fixture leader allowance is consumed once, at the leader
		# entry point on the first segment only. Subsequent segments receive a
		# jumper cable (handled separately) and must not deduct it again.
		seg_leader_allowance = leader_allowance_mm if idx == 0 else 0

		internal_len = requested_len - total_endcap_allowance - seg_leader_allowance

		if internal_len <= 0:
			error_messages.append({
				"severity": "error",
				"text": f"Segment {seg_index}: Length too short after endcap and cable allowances",
				"field": "segments_json",
			})
			has_errors = True
			continue

		# Calculate tape cut length
		if cut_increment_mm > 0:
			tape_cut_len = math.floor(internal_len / cut_increment_mm) * cut_increment_mm
		else:
			tape_cut_len = internal_len

		if tape_cut_len <= 0:
			error_messages.append({
				"severity": "error",
				"text": f"Segment {seg_index}: Results in 0mm tape length",
				"field": "segments_json",
			})
			has_errors = True
			continue

		# Calculate manufacturable length for this segment
		mfg_len = tape_cut_len + total_endcap_allowance + seg_leader_allowance

		# E3: each user segment maps to one or more physical profile/lens
		# pieces. When the user segment's manufacturable length exceeds the
		# profile stock length, we split it into multiple physical pieces
		# (joined in the field) and ship the fixture in pieces. The first
		# physical piece carries the user segment's start endcap and leader
		# cable; the last physical piece carries the end endcap and jumper
		# cable; any internal pieces are plain joiners with no endcaps.
		if profile_stock_len_mm > 0 and mfg_len > profile_stock_len_mm:
			num_pieces = int(math.ceil(mfg_len / profile_stock_len_mm))
		else:
			num_pieces = 1

		total_manufacturable_length += mfg_len
		total_tape_length += tape_cut_len

		# Compute the cut lengths for each physical piece up front so we can
		# record the first physical piece's index for run assignment below.
		piece_lengths: list[float] = []
		remaining_piece_len = mfg_len
		for _piece_i in range(num_pieces):
			piece_len = min(profile_stock_len_mm, remaining_piece_len) if profile_stock_len_mm > 0 else remaining_piece_len
			piece_lengths.append(piece_len)
			remaining_piece_len -= piece_len

		first_physical_seg_index = global_seg_index + 1

		# Store segment data for later use in run calculation. Tape runs for
		# a multi-segment fixture flow continuously across the physical
		# joins within a single user segment, so run assignment is still
		# keyed by user segment (and reports the first physical piece's
		# index for display).
		segment_data_list.append({
			"seg_index": first_physical_seg_index,
			"user_seg_index": seg_index,
			"tape_cut_len": tape_cut_len,
			"mfg_len": mfg_len,
			"start_endcap_type": start_endcap_type,  # Every segment has a start endcap
			"end_endcap_type": end_endcap_type,  # Every segment has an end endcap
			"end_type": end_type,
			"start_power_feed": start_power_feed,
			"start_cable_len": start_cable_len,
			"end_power_feed": end_power_feed,
			"end_cable_len": end_cable_len,
			"total_endcap_allowance": total_endcap_allowance,
			"num_pieces": num_pieces,
			"piece_lengths": piece_lengths,
		})

		# Count endcaps for this user segment
		# EVERY user segment has 2 endcaps - one at start and one at end
		# (carried by the first and last physical piece respectively).
		segment_endcaps = 2  # Start endcap + End endcap
		total_endcaps += segment_endcaps

		# Create one segment record per physical profile/lens piece.
		for piece_i, piece_len in enumerate(piece_lengths):
			global_seg_index += 1
			is_first_piece = piece_i == 0
			is_last_piece = piece_i == num_pieces - 1

			piece_start_endcap_type = start_endcap_type if is_first_piece else ""
			piece_end_endcap_type = end_endcap_type if is_last_piece else ""
			piece_start_leader_len = start_cable_len if (idx == 0 and is_first_piece) else 0
			piece_end_jumper_len = end_cable_len if is_last_piece else 0
			# Tape for this user segment is a single continuous run across
			# its physical pieces; record it on the first piece only so
			# downstream totals based on per-segment tape lengths remain
			# accurate without double-counting.
			piece_tape_cut_len = int(tape_cut_len) if is_first_piece else 0

			if num_pieces == 1:
				piece_notes = f"Segment {seg_index}: {int(mfg_len)}mm"
			else:
				piece_notes = (
					f"Segment {seg_index} piece {piece_i + 1} of {num_pieces}: "
					f"{int(piece_len)}mm (shipped in pieces, joined in the field)"
				)

			all_segments.append({
				"segment_index": global_seg_index,
				"user_segment_index": seg_index,
				"profile_cut_len_mm": int(piece_len),
				"lens_cut_len_mm": int(piece_len),
				"tape_cut_len_mm": piece_tape_cut_len,
				"start_endcap_type": piece_start_endcap_type,
				"end_endcap_type": piece_end_endcap_type,
				"start_leader_len_mm": piece_start_leader_len,
				"end_jumper_len_mm": piece_end_jumper_len,
				"notes": piece_notes,
			})

		# Build description (mm for internal use / BOM)
		desc_parts = [f"Seg {seg_index}: {int(mfg_len)}mm"]
		if idx == 0:
			start_desc = f"Start: {start_feed_direction + ' ' if start_feed_direction else ''}{start_power_feed}, {start_cable_len}mm leader"
			desc_parts.append(start_desc)
		if end_type == "Jumper":
			end_desc = f"End: {end_feed_direction + ' ' if end_feed_direction else ''}{end_power_feed}, {end_cable_len}mm jumper"
			desc_parts.append(end_desc)
		else:
			desc_parts.append("End: Solid Endcap")
		build_description_parts.append(" | ".join(desc_parts))

		# Build description display (inches for public display)
		mfg_len_in = round(mfg_len / 25.4, 1)
		start_cable_len_in = round(start_cable_len / 25.4, 1)
		end_cable_len_in = round(end_cable_len / 25.4, 1)
		desc_parts_display = [f"Seg {seg_index}: {mfg_len_in}\""]
		if idx == 0:
			start_desc_display = f"Start: {start_feed_direction + ' ' if start_feed_direction else ''}{start_power_feed}, {start_cable_len_in}\" leader"
			desc_parts_display.append(start_desc_display)
		if end_type == "Jumper":
			end_desc_display = f"End: {end_feed_direction + ' ' if end_feed_direction else ''}{end_power_feed}, {end_cable_len_in}\" jumper"
			desc_parts_display.append(end_desc_display)
		else:
			desc_parts_display.append("End: Solid Endcap")
		build_description_display_parts.append(" | ".join(desc_parts_display))

	# ==========================================================================
	# PHASE 2: Calculate runs based on TOTAL tape length across all segments
	# ==========================================================================
	# Multi-segment fixtures connected by jumper cables form continuous tape runs.
	# The total tape length determines how many discrete runs are needed, not
	# the individual segment lengths.

	all_runs = []
	total_runs = 0
	total_watts = 0.0
	exact_run_lengths_mm = []

	if not has_errors and total_tape_length > 0:
		# Calculate total runs needed based on total tape length
		if max_run_mm != float("inf") and max_run_mm > 0:
			total_runs_needed = math.ceil(total_tape_length / max_run_mm)
		else:
			total_runs_needed = 1

		equal_lengths_mm = None
		if equal_length_runs and total_runs_needed > 1:
			from illumenate_lighting.illumenate_lighting.api.linear_power import equal_run_lengths

			equal_lengths_mm = equal_run_lengths(total_tape_length, max_run_mm, cut_increment_mm)
			total_runs_needed = len(equal_lengths_mm)

		# Distribute runs across the fixture using the "optimize" strategy:
		# Use maximum-length runs where possible, then fill remainder
		# (or the fewest equal runs when equal_length_runs is chosen)
		remaining_tape_to_process = total_tape_length
		current_run_index = 0

		for run_num in range(total_runs_needed):
			current_run_index += 1

			if equal_lengths_mm:
				run_len = equal_lengths_mm[run_num]
			# For all but the last run, use max run length
			elif run_num < total_runs_needed - 1:
				run_len = max_run_mm if max_run_mm != float("inf") else remaining_tape_to_process
			else:
				# Last run gets the remainder
				run_len = remaining_tape_to_process

			remaining_tape_to_process -= run_len
			exact_run_lengths_mm.append(run_len)
			run_watts = (run_len / MM_PER_FOOT) * watts_per_ft
			total_watts += run_watts

			# Determine which segment this run starts in
			# Calculate the start position of this run (how much tape has been processed before this run)
			tape_processed_before_run = total_tape_length - remaining_tape_to_process - run_len
			cumulative_segment_len = 0
			assigned_segment = 1
			for seg_data in segment_data_list:
				cumulative_segment_len += seg_data["tape_cut_len"]
				if cumulative_segment_len > tape_processed_before_run:
					assigned_segment = seg_data["seg_index"]
					break

			all_runs.append({
				"run_index": current_run_index,
				"segment_index": assigned_segment,
				"run_len_mm": int(run_len),
				"run_watts": round(run_watts, 2),
				"leader_item": None,
				"leader_len_mm": int(leader_allowance_mm),
			})

		total_runs = total_runs_needed

	# Multi-strip: each physical run becomes one circuit (Single Feed) or one circuit
	# per strip (Separate Feeds); every circuit of physical run 1 - and, for strip
	# builds, of every later run - is fed with segment 1's start leader length.
	physical_runs_count = total_runs
	if strip_count > 1 and all_runs:
		first_leader_mm = int(segment_data_list[0]["start_cable_len"]) if segment_data_list else int(leader_allowance_mm)
		all_runs = tape_strips.expand_runs(
			[
				{**run, "run_len_mm": exact, "leader_len_mm": first_leader_mm}
				for run, exact in zip(all_runs, exact_run_lengths_mm, strict=True)
			],
			strip_count,
			strip_mode,
			watts_per_ft,
		)
		total_runs = len(all_runs)
		total_watts = sum(run["run_watts"] for run in all_runs)

	# Calculate mounting accessories (based on total length, typically every 600mm)
	mounting_spacing_mm = 600  # Standard mounting clip spacing
	total_mounting_accessories = math.ceil(total_manufacturable_length / mounting_spacing_mm) if total_manufacturable_length > 0 else 0

	# Determine assembly mode
	from illumenate_lighting.illumenate_lighting.api.fixture_fulfillment import classify, split_enabled

	if split_enabled():
		# Assembled only when every user segment fits one stick (sealed again at save
		# with the resolved profile and lens stick lengths).
		assembly_mode = classify([seg["mfg_len"] for seg in segment_data_list], profile_stock_len_mm)
	elif total_manufacturable_length <= assembled_max_len_mm:
		assembly_mode = "ASSEMBLED"
	else:
		assembly_mode = "SHIP_PIECES"

	# ==========================================================================
	# PHASE 3: Per-segment profile/lens cut plan
	# ==========================================================================
	# Each user segment maps to one or more physical profile/lens pieces. When
	# a user segment's manufacturable length exceeds the profile stock length
	# we ship the fixture in pieces and the customer joins them in the field.
	# This list mirrors `all_segments` (one entry per physical cut) so that the
	# BOM profile/lens quantity reflects the number of physical sticks needed.
	profile_lens_segments = []
	for seg in all_segments:
		cut_len = int(seg["profile_cut_len_mm"])
		user_seg_idx = seg.get("user_segment_index", seg["segment_index"])
		if profile_stock_len_mm > 0:
			notes = (
				f"Segment {user_seg_idx} profile/lens piece "
				f"({cut_len}mm from {int(profile_stock_len_mm)}mm stock)"
			)
		else:
			notes = f"Segment {user_seg_idx} profile/lens ({cut_len}mm)"
		profile_lens_segments.append({
			"segment_index": seg["segment_index"],
			"profile_cut_len_mm": cut_len,
			"lens_cut_len_mm": cut_len,
			"notes": notes,
		})
	profile_lens_segments_count = len(profile_lens_segments)

	return {
		"total_requested_length_mm": total_requested_length,
		"manufacturable_overall_length_mm": int(total_manufacturable_length),
		"user_segment_count": len(segments),
		"segments_count": profile_lens_segments_count,
		"profile_lens_segments_count": profile_lens_segments_count,
		"runs_count": total_runs,
		# Each run requires one leader cable. Leader cables connect from driver outputs to tape runs.
		"leader_qty": total_runs,
		"total_tape_length_mm": int(total_tape_length),
		"total_watts": round(total_watts, 2),
		"total_endcaps": total_endcaps,
		"total_mounting_accessories": total_mounting_accessories,
		"assembly_mode": assembly_mode,
		"assembled_max_len_mm": int(assembled_max_len_mm),
		"profile_stock_len_mm": int(profile_stock_len_mm),
		# Run calculation metadata
		"max_run_ft_by_watts": round(max_run_ft_by_watts, 2) if max_run_ft_by_watts != float("inf") else None,
		"max_run_ft_by_voltage_drop": round(float(max_run_length_ft_voltage_drop), 2) if max_run_length_ft_voltage_drop else None,
		"max_run_ft_effective": round(max_run_ft_effective, 2) if max_run_ft_effective != float("inf") else None,
		"max_run_mm": round(max_run_mm, 2) if max_run_mm != float("inf") else None,
		"override_max_run_ft_active": override_max_run_ft_active,
		# Only present when chosen, so default builds keep their identity.
		**({"equal_length_runs": True} if equal_length_runs else {}),
		# Only present for a multi-strip template, so single-strip builds keep their identity.
		**tape_strips.computed_keys(strip_count, strip_mode, physical_runs_count, total_tape_length, watts_per_ft),
		"segments": profile_lens_segments,
		"user_segments": all_segments,
		"runs": all_runs,
		"build_description": "\n".join(build_description_parts),
		"build_description_display": "\n".join(build_description_display_parts),
		"has_errors": has_errors,
		"error_messages": error_messages,
	}


def _default_power_feed_type(template_doc):
	"""The template's default allowed Power Feed Type, else its first active one."""
	rows = [
		row
		for row in (template_doc.get("allowed_options") or [])
		if row.get("option_type") == "Power Feed Type" and row.get("is_active") and row.get("power_feed_type")
	]
	for row in rows:
		if row.get("is_default"):
			return row.power_feed_type
	return rows[0].power_feed_type if rows else None


def _pick_leader_item(leader_candidates, environment_rating_code, start_feed, template_doc):
	"""Leader cable Item for the first segment's start power feed type.

	A chosen feed never borrows another feed's cable (a DC jack order must not ship a
	bare soldered lead). With no feed chosen, the template's default feed type is used,
	then any environment-compatible row.
	"""
	env_ok = [
		row for row in leader_candidates
		if not row.get("environment_rating") or row.get("environment_rating") == environment_rating_code
	]
	feed = start_feed or _default_power_feed_type(template_doc)
	preferred = [row for row in env_ok if feed and row.get("power_feed_type") == feed]
	for row in preferred if start_feed else (preferred or env_ok):
		if row.get("leader_item"):
			return row.get("leader_item")
	return None


def _resolve_multisegment_items(
	fixture_template_code: str,
	finish_code: str,
	lens_appearance_code: str,
	mounting_method_code: str,
	endcap_color_code: str,
	environment_rating_code: str,
	segments: list,
	template_doc=None,
	tape_offering_doc=None,
) -> tuple[dict[str, Any], list[dict[str, str]], bool]:
	"""
	Resolve items for a multi-segment fixture.

	Returns:
		tuple: (resolved_items, messages, is_valid)
	"""
	messages: list[dict[str, str]] = []
	is_valid = True
	resolved: dict[str, Any] = {
		"profile_item": None,
		"lens_item": None,
		"endcap_item_start": None,
		"endcap_item_end": None,
		"mounting_item": None,
		"leader_item": None,
		"driver_plan": {"status": "suggested", "drivers": []},
	}

	if template_doc is None:
		template_doc = frappe.get_doc("ilL-Fixture-Template", fixture_template_code)

	# Resolve profile item
	profile_family = template_doc.default_profile_family or fixture_template_code
	finish_variant_code = frappe.db.get_value("ilL-Attribute-Finish", finish_code, "code") or finish_code

	profile_rows = frappe.get_all(
		"ilL-Spec-Profile",
		filters={"family": profile_family, "variant_code": finish_variant_code, "is_active": 1},
		fields=["name", "item", "lens_interface"],
	)
	profile_rows = enabled_rows(profile_rows, "item")

	if profile_rows:
		resolved["profile_item"] = profile_rows[0].item
		lens_interface = profile_rows[0].lens_interface
	else:
		messages.append({
			"severity": "error",
			"text": f"No profile found for family '{profile_family}' and finish '{finish_code}'",
			"field": "finish_code",
		})
		is_valid = False
		lens_interface = None

	# --- Lens resolution via ilL-Rel-Profile Lens (single source of truth) ---
	from illumenate_lighting.illumenate_lighting.utils import get_compatible_lenses_for_profile

	lens_item = None

	if profile_rows:
		compatible = get_compatible_lenses_for_profile(
			profile_spec_name=profile_rows[0].name,
			lens_appearance_code=lens_appearance_code,
			environment_rating_code=environment_rating_code,
			active_only=True,
		)

		if compatible:
			# Prefer the default lens, otherwise take the first match
			lens_item = compatible[0].get("lens_item")

	if not lens_item:
		# Only fall back to direct ilL-Spec-Lens query when no ilL-Rel-Profile Lens
		# record exists for this profile (graceful migration path).  If the rel doc
		# *does* exist but simply has no matching child row, the relationship data
		# is authoritative and we must not bypass it.
		has_rel_doc = profile_rows and frappe.db.exists(
			"ilL-Rel-Profile Lens",
			{"profile_spec": profile_rows[0].name, "is_active": 1},
		)

		if not has_rel_doc:
			lens_candidates = frappe.get_all(
				"ilL-Spec-Lens",
				filters={"lens_appearance": lens_appearance_code},
				fields=["name", "item"],
			)
			lens_candidates = enabled_rows(lens_candidates, "item")

			if lens_candidates and environment_rating_code:
				# Check for environment rating compatibility
				lens_names = [row.name for row in lens_candidates]
				lens_envs = frappe.get_all(
					"ilL-Child-Lens Environments",
					filters={"parent": ["in", lens_names], "parenttype": "ilL-Spec-Lens"},
					fields=["parent", "environment_rating"],
				)
				lens_env_map: dict[str, set] = {}
				for env in lens_envs:
					if env.parent not in lens_env_map:
						lens_env_map[env.parent] = set()
					lens_env_map[env.parent].add(env.environment_rating)

				for lens_row in lens_candidates:
					env_supported = lens_env_map.get(lens_row.name, set())
					if env_supported and environment_rating_code not in env_supported:
						continue
					lens_item = lens_row.item
					break
			elif lens_candidates:
				lens_item = lens_candidates[0].item

	if lens_item:
		resolved["lens_item"] = lens_item
	else:
		messages.append({
			"severity": "warning",
			"text": f"No lens found for appearance '{lens_appearance_code}'",
			"field": "lens_appearance_code",
		})

	# Resolve mounting item
	mount_candidates = frappe.get_all(
		"ilL-Rel-Mounting-Accessory-Map",
		filters={
			"fixture_template": fixture_template_code,
			"mounting_method": mounting_method_code,
			"is_active": 1,
		},
		fields=["accessory_item", "environment_rating"],
	)
	mount_candidates = enabled_rows(mount_candidates, "accessory_item")

	for mount_row in mount_candidates:
		if mount_row.get("environment_rating") and mount_row.environment_rating != environment_rating_code:
			continue
		resolved["mounting_item"] = mount_row.accessory_item
		break

	if not resolved["mounting_item"] and needs_accessory(mounting_method_code):
		# Some mounting methods (e.g. screw-through-back) don't use separate
		# mounting accessories.  Treat this as a gentle informational warning;
		# methods flagged No Accessory Required need no warning at all.
		messages.append({
			"severity": "warning",
			"text": (
				f"This mounting method ('{mounting_method_code}') does not include "
				f"separate mounting accessories. 0 mounting accessories will be "
				f"listed for this build."
			),
			"field": "mounting_method_code",
		})

	# Resolve endcap items
	# For multi-segment: start endcap needs feed-through if there's a leader cable feeding in
	# End endcap is solid for the last segment (no power passing through)
	first_segment = segments[0] if segments else {}
	start_power_feed = first_segment.get("start_power_feed_type", "")

	# Determine if start endcap needs to support feed-through
	# If there's a power feed type specified for start, we need a feed-through endcap
	start_needs_feed = bool(start_power_feed)

	# Get all endcap candidates for this template and color
	endcap_candidates = frappe.get_all(
		"ilL-Rel-Endcap-Map",
		filters={
			"fixture_template": fixture_template_code,
			"endcap_color": endcap_color_code,
			"is_active": 1,
		},
		fields=["endcap_item", "endcap_style", "power_feed_type"],
	)
	endcap_candidates = enabled_rows(endcap_candidates, "endcap_item")

	# Build lookup of endcap styles to check supports_feed property
	endcap_style_names = list({ec.endcap_style for ec in endcap_candidates if ec.endcap_style})
	endcap_style_info = {}
	if endcap_style_names:
		style_docs = frappe.get_all(
			"ilL-Attribute-Endcap Style",
			filters={"name": ["in", endcap_style_names]},
			fields=["name", "style", "supports_feed"],
		)
		endcap_style_info = {s.name: s for s in style_docs}

	# Find start endcap: if start needs feed, look for one with supports_feed=1 or style containing "Feed"
	# Otherwise, look for a solid endcap
	start_endcap_found = None
	start_endcap_fallback = None
	start_endcap_style = None
	start_endcap_style_fallback = None
	for ec_row in endcap_candidates:
		if not ec_row.endcap_style:
			continue
		style_info = endcap_style_info.get(ec_row.endcap_style, {})
		supports_feed = style_info.get("supports_feed", 0)
		style_name = style_info.get("style", "") or ""

		if start_needs_feed:
			# Looking for feed-through endcap
			if supports_feed or "feed" in style_name.lower():
				start_endcap_found = ec_row.endcap_item
				start_endcap_style = ec_row.endcap_style
				break
			if not start_endcap_fallback:
				start_endcap_fallback = ec_row.endcap_item
				start_endcap_style_fallback = ec_row.endcap_style
		else:
			# Looking for solid endcap
			if "solid" in style_name.lower() or (not supports_feed and "feed" not in style_name.lower()):
				start_endcap_found = ec_row.endcap_item
				start_endcap_style = ec_row.endcap_style
				break
			if not start_endcap_fallback:
				start_endcap_fallback = ec_row.endcap_item
				start_endcap_style_fallback = ec_row.endcap_style

	resolved["endcap_item_start"] = start_endcap_found or start_endcap_fallback
	resolved["endcap_style_start"] = start_endcap_style or start_endcap_style_fallback

	# Find end endcap: always solid (no power passing through the end)
	end_endcap_found = None
	end_endcap_fallback = None
	end_endcap_style = None
	end_endcap_style_fallback = None
	for ec_row in endcap_candidates:
		if not ec_row.endcap_style:
			continue
		style_info = endcap_style_info.get(ec_row.endcap_style, {})
		supports_feed = style_info.get("supports_feed", 0)
		style_name = style_info.get("style", "") or ""

		# Looking for solid endcap
		if "solid" in style_name.lower() or (not supports_feed and "feed" not in style_name.lower()):
			end_endcap_found = ec_row.endcap_item
			end_endcap_style = ec_row.endcap_style
			break
		if not end_endcap_fallback:
			end_endcap_fallback = ec_row.endcap_item
			end_endcap_style_fallback = ec_row.endcap_style

	resolved["endcap_item_end"] = end_endcap_found or end_endcap_fallback
	resolved["endcap_style_end"] = end_endcap_style or end_endcap_style_fallback

	# Resolve leader cable item
	if tape_offering_doc:
		leader_candidates = frappe.get_all(
			"ilL-Rel-Leader-Cable-Map",
			filters={
				"tape_spec": tape_offering_doc.tape_spec,
				"is_active": 1,
			},
			fields=["leader_item", "power_feed_type", "environment_rating"],
		)
		leader_candidates = enabled_rows(leader_candidates, "leader_item")

		start_feed = (segments[0].get("start_power_feed_type") if segments else None) or None
		resolved["leader_item"] = _pick_leader_item(
			leader_candidates, environment_rating_code, start_feed, template_doc
		)

	if not resolved.get("leader_item"):
		messages.append({
			"severity": "error",
			"text": (
				"No leader cable Item resolved: check ilL-Rel-Leader-Cable-Map for this tape spec, "
				f"environment '{environment_rating_code}' and power feed"
			),
			"field": "start_power_feed_type",
		})
		is_valid = False

	return resolved, messages, is_valid


def _set_tape_strips(doc, computed: dict) -> None:
	"""Seal the template's strip setup on a multi-strip build (read by cables, BOM, travelers)."""
	if computed.get("tape_strip_count"):
		doc.tape_strip_count = int(computed["tape_strip_count"])
		doc.tape_strip_feed_mode = computed.get("tape_strip_feed_mode")


def _strip_run_fields(run: dict) -> dict:
	"""Circuit columns of a multi-strip run row; {} for a single-strip build."""
	if not run.get("run_group"):
		return {}
	return {
		"run_group": run.get("run_group"),
		"strip_index": run.get("strip_index") or 0,
		"strip_count": run.get("strip_count") or 1,
	}


def _create_or_update_multisegment_fixture(
	fixture_template_code: str,
	finish_code: str,
	lens_appearance_code: str,
	mounting_method_code: str,
	endcap_color_code: str,
	environment_rating_code: str,
	tape_offering_id: str,
	user_segments: list,
	computed: dict,
	resolved_items: dict,
	pricing: dict,
	include_power_supply: bool = True,
	parent_configured_fixture: str | None = None,
	variant_origin: str | None = None,
	override_max_run_ft: float | None = None,
	in_memory: bool = False,
) -> str:
	"""
	Create or update a multi-segment configured fixture document.

	Returns:
		str: Name of the configured fixture document
	"""
	# Determine if this is truly a multi-segment fixture
	# A fixture is multi-segment only if it has jumper cables connecting segments
	# (i.e., any segment ends with "Jumper" type, or there are multiple segments)
	# A single segment ending with "Endcap" is NOT multi-segment
	has_jumper = any(seg.get("end_type") == "Jumper" for seg in user_segments)
	is_multi_segment = len(user_segments) > 1 or has_jumper

	# Generate config hash for deduplication - use 32 chars like single-segment fixtures
	config_data = {
		"fixture_template_code": fixture_template_code,
		"finish_code": finish_code,
		"lens_appearance_code": lens_appearance_code,
		"mounting_method_code": mounting_method_code,
		"endcap_color_code": endcap_color_code,
		"environment_rating_code": environment_rating_code,
		"tape_offering_id": tape_offering_id,
		"user_segments": _normalize_user_segments_for_hash(user_segments),
		"is_multi_segment": is_multi_segment,
	}
	config_json = json.dumps(config_data, sort_keys=True)
	config_hash = hashlib.sha256(config_json.encode()).hexdigest()[:32]

	doc = frappe.new_doc("ilL-Configured-Fixture")
	doc.config_hash = config_hash
	if parent_configured_fixture:
		doc.parent_configured_fixture = _resolve_root_configured_fixture(parent_configured_fixture)
		doc.variant_suffix = _compute_variant_suffix(config_data)
	if variant_origin:
		doc.variant_origin = variant_origin

	# Set values
	doc.engine_version = ENGINE_VERSION
	doc.is_multi_segment = 1 if is_multi_segment else 0
	doc.fixture_template = fixture_template_code
	doc.finish = finish_code
	doc.lens_appearance = lens_appearance_code
	doc.mounting_method = mounting_method_code
	doc.endcap_color = endcap_color_code
	doc.environment_rating = environment_rating_code
	doc.tape_offering = tape_offering_id
	doc.include_power_supply = 1 if include_power_supply else 0
	doc.endcap_style_start = resolved_items.get("endcap_style_start")
	doc.endcap_style_end = resolved_items.get("endcap_style_end")

	# Use first segment's start power feed type
	first_segment = user_segments[0] if user_segments else {}
	doc.power_feed_type = first_segment.get("start_power_feed_type", "")

	# Set length data
	doc.requested_overall_length_mm = computed.get("total_requested_length_mm", 0)
	doc.manufacturable_overall_length_mm = computed.get("manufacturable_overall_length_mm", 0)
	doc.tape_cut_length_mm = computed.get("total_tape_length_mm", 0)

	# Set computed outputs
	doc.runs_count = computed.get("runs_count", 0)
	doc.total_watts = computed.get("total_watts", 0.0)
	doc.user_segment_count = computed.get("user_segment_count", 0)
	doc.assembly_mode = computed.get("assembly_mode", "ASSEMBLED")
	doc.build_description = computed.get("build_description", "")
	doc.total_endcaps = computed.get("total_endcaps", 0)
	doc.total_mounting_accessories = computed.get("total_mounting_accessories", 0)

	# Set run metadata (effective max run for downstream calculations)
	doc.max_run_ft_by_watts = computed.get("max_run_ft_by_watts")
	doc.max_run_ft_by_voltage_drop = computed.get("max_run_ft_by_voltage_drop")
	doc.max_run_ft_effective = computed.get("max_run_ft_effective")

	# Persist max run length override when supplied (applies to the fixture
	# as a whole across all segments/runs, not per-segment)
	if override_max_run_ft is not None and override_max_run_ft > 0:
		doc.override_max_run_ft_enabled = 1
		doc.override_max_run_ft = float(override_max_run_ft)
	else:
		doc.override_max_run_ft_enabled = 0
		doc.override_max_run_ft = 0

	# Set resolved items
	doc.profile_item = resolved_items.get("profile_item")
	doc.lens_item = resolved_items.get("lens_item")
	doc.endcap_item_start = resolved_items.get("endcap_item_start")
	doc.endcap_item_end = resolved_items.get("endcap_item_end")
	doc.mounting_item = resolved_items.get("mounting_item")
	doc.leader_item = resolved_items.get("leader_item")

	# Clear and set user segments
	doc.user_segments = []
	for user_seg in user_segments:
		doc.append("user_segments", {
			"segment_index": user_seg.get("segment_index", 0),
			"requested_length_mm": user_seg.get("requested_length_mm", 0),
			"start_feed_direction": user_seg.get("start_feed_direction", ""),
			"start_power_feed_type": user_seg.get("start_power_feed_type", ""),
			"start_leader_cable_length_mm": user_seg.get("start_leader_cable_length_mm", 300),
			"end_type": user_seg.get("end_type", "Endcap"),
			"end_feed_direction": user_seg.get("end_feed_direction", ""),
			"end_power_feed_type": user_seg.get("end_power_feed_type", ""),
			"end_jumper_cable_length_mm": user_seg.get("end_jumper_cable_length_mm", 0),
		})

	# Clear and set computed segments (user-defined segments with details)
	# Endcap item selection per segment position:
	#   - "Feed-Through" type → use endcap_item_start (resolved as feed-through)
	#   - "Solid" type → use endcap_item_end (resolved as solid)
	# Jumper item is only set when the segment actually has a jumper cable (end_jumper_len_mm > 0)
	doc.segments = []
	for seg in computed.get("user_segments", []):
		seg_start_endcap_type = seg.get("start_endcap_type", "")
		seg_end_endcap_type = seg.get("end_endcap_type", "")
		seg_end_jumper_len = seg.get("end_jumper_len_mm", 0)
		seg_start_leader_len = seg.get("start_leader_len_mm", 0)

		# Select endcap item based on the computed endcap type for this segment position
		start_endcap_item = seg.get("start_endcap_item") or (
			resolved_items.get("endcap_item_start") if seg_start_endcap_type == "Feed-Through"
			else resolved_items.get("endcap_item_end")
		)
		end_endcap_item = seg.get("end_endcap_item") or (
			resolved_items.get("endcap_item_start") if seg_end_endcap_type == "Feed-Through"
			else resolved_items.get("endcap_item_end")
		)

		doc.append("segments", {
			"segment_index": seg.get("segment_index", 0),
			"profile_cut_len_mm": seg.get("profile_cut_len_mm", 0),
			"lens_cut_len_mm": seg.get("lens_cut_len_mm", 0),
			"tape_cut_len_mm": seg.get("tape_cut_len_mm", 0),
			"start_endcap_type": seg_start_endcap_type,
			"end_endcap_type": seg_end_endcap_type,
			"start_endcap_item": start_endcap_item,
			"end_endcap_item": end_endcap_item,
			"start_leader_item": (seg.get("start_leader_item") or resolved_items.get("leader_item")) if seg_start_leader_len else None,
			"start_leader_len_mm": seg_start_leader_len,
			"end_jumper_item": (seg.get("end_jumper_item") or jumper_item(resolved_items.get("leader_item"))) if seg_end_jumper_len else None,
			"end_jumper_len_mm": seg_end_jumper_len,
			"notes": seg.get("notes", ""),
		})

	# Clear and set runs
	_set_tape_strips(doc, computed)
	doc.runs = []
	for run in computed.get("runs", []):
		doc.append("runs", {
			"run_index": run.get("run_index", 0),
			"segment_index": run.get("segment_index", 1),  # Track which segment the run starts in
			"run_len_mm": run.get("run_len_mm", 0),
			"run_watts": run.get("run_watts", 0.0),
			"leader_item": run.get("leader_item") or resolved_items.get("leader_item"),
			"leader_len_mm": run.get("leader_len_mm", 0),
			**_strip_run_fields(run),
		})

	# Set driver allocations
	doc.drivers = []
	driver_plan = resolved_items.get("driver_plan", {})
	if driver_plan.get("status") == "selected" and driver_plan.get("drivers"):
		for driver_alloc in driver_plan["drivers"]:
			doc.append(
				"drivers",
				{
					"driver_item": driver_alloc.get("item_code"),
					"driver_qty": driver_alloc.get("qty", 1),
					"outputs_used": driver_alloc.get("outputs_used", 0),
					"mapping_notes": driver_alloc.get("mapping_notes", ""),
				},
			)

	# Append pricing snapshot
	doc.append("pricing_snapshot", {
		"msrp_unit": pricing.get("msrp_unit", 0.0),
		"tier_unit": pricing.get("tier_unit", 0.0),
		"discount_amount": pricing.get("discount_amount", 0),
		"discount_percentage": pricing.get("discount_percentage", 0),
		"pricing_rule": pricing.get("pricing_rule_name") or "",
		"customer_group": pricing.get("customer_group") or "",
		"adder_breakdown_json": json.dumps(pricing.get("adder_breakdown", [])),
		"timestamp": now(),
	})

	from illumenate_lighting.illumenate_lighting.api.linear_build import finish
	result = finish(doc, config_data, computed, resolved_items, include_power_supply, override_max_run_ft, in_memory=in_memory)
	if not in_memory:
		_register_fixture_handoff(result)
	return result



def pre_assembled_refusal(template_doc) -> str | None:
	"""Why this engine refuses ``template_doc``, or None.

	A Pre-Assembled fixture template (docs/PRE_ASSEMBLED_LINEAR_FIXTURES_PDR_2026_12.md) is a
	vendor-built fixture sold in set lengths: it is ordered by stock variant, never built to
	length from tape, profile and endcaps, so nothing here applies to it.
	"""
	from illumenate_lighting.illumenate_lighting.template_preassembled import is_pre_assembled

	if not is_pre_assembled(template_doc):
		return None
	return (
		f"Fixture template '{template_doc.name}' is Pre-Assembled: it comes in set lengths and is "
		"ordered by stock variant, not configured to length."
	)


def _validate_configuration(
	fixture_template_code: str,
	finish_code: str,
	lens_appearance_code: str,
	mounting_method_code: str,
	endcap_style_start_code: str,
	endcap_style_end_code: str,
	endcap_color_code: str,
	power_feed_type_code: str,
	environment_rating_code: str,
	tape_offering_id: str,
	requested_overall_length_mm: int,
) -> dict[str, Any]:
	"""
	Validate the configuration against fixture template constraints.

	Returns:
		dict: {"is_valid": bool, "messages": list}
	"""
	messages = []
	is_valid = True

	# Validate fixture template exists and is active
	if not frappe.db.exists("ilL-Fixture-Template", fixture_template_code):
		messages.append(
			{
				"severity": "error",
				"text": f"Fixture template '{fixture_template_code}' not found",
				"field": "fixture_template_code",
			}
		)
		is_valid = False
		return {"is_valid": is_valid, "messages": messages}

	template_doc = frappe.get_doc("ilL-Fixture-Template", fixture_template_code)

	if not template_doc.is_active:
		messages.append(
			{
				"severity": "error",
				"text": f"Fixture template '{fixture_template_code}' is inactive",
				"field": "fixture_template_code",
			}
		)
		is_valid = False
		return {"is_valid": is_valid, "messages": messages}

	refusal = pre_assembled_refusal(template_doc)
	if refusal:
		messages.append({"severity": "error", "text": refusal, "field": "fixture_template_code"})
		return {"is_valid": False, "messages": messages}

	# Validate required fields are provided
	required_fields = {
		"finish_code": finish_code,
		"lens_appearance_code": lens_appearance_code,
		"mounting_method_code": mounting_method_code,
		"endcap_style_start_code": endcap_style_start_code,
		"endcap_style_end_code": endcap_style_end_code,
		"power_feed_type_code": power_feed_type_code,
		"environment_rating_code": environment_rating_code,
		"tape_offering_id": tape_offering_id,
	}

	# endcap_color_code is auto-resolved from finish via ilL-Rel-Finish Endcap Color
	# but still validate it's present (should have been resolved by caller)
	if not endcap_color_code:
		messages.append({"severity": "error", "text": "Endcap color could not be auto-resolved from the selected finish. Please ensure a mapping exists in ilL-Rel-Finish Endcap Color for this finish.", "field": "endcap_color_code"})
		is_valid = False

	for field_name, field_value in required_fields.items():
		if not field_value:
			messages.append({"severity": "error", "text": f"{field_name} is required", "field": field_name})
			is_valid = False

	# Validate requested length
	if requested_overall_length_mm <= 0:
		messages.append(
			{
				"severity": "error",
				"text": "Requested overall length must be greater than 0",
				"field": "requested_overall_length_mm",
			}
		)
		is_valid = False

	allowed_option_map = {
		"Finish": ("finish", finish_code, "finish_code", "ilL-Attribute-Finish"),
		"Lens Appearance": ("lens_appearance", lens_appearance_code, "lens_appearance_code", "ilL-Attribute-Lens Appearance"),
		"Mounting Method": ("mounting_method", mounting_method_code, "mounting_method_code", "ilL-Attribute-Mounting Method"),
		"Power Feed Type": ("power_feed_type", power_feed_type_code, "power_feed_type_code", "ilL-Attribute-Power Feed Type"),
		"Environment Rating": ("environment_rating", environment_rating_code, "environment_rating_code", "ilL-Attribute-Environment Rating"),
	}

	for option_type, (child_field, value, field_name, doctype) in allowed_option_map.items():
		if not value:
			continue

		if not frappe.db.exists(doctype, value):
			messages.append(
				{
					"severity": "error",
					"text": f"Selected {option_type.lower()} '{value}' does not exist",
					"field": field_name,
				}
			)
			is_valid = False
			continue

		allowed_rows = [
			row
			for row in template_doc.get("allowed_options", [])
			if row.option_type == option_type and row.get(child_field) == value and row.is_active
		]

		if not allowed_rows:
			messages.append(
				{
					"severity": "error",
					"text": f"Selected {option_type.lower()} '{value}' is not allowed for template '{fixture_template_code}'",
					"field": field_name,
				}
			)
			is_valid = False

	# Endcap styles need special handling - both start and end use the same "Endcap Style" option_type in the template
	endcap_style_validations = [
		("Endcap Style", endcap_style_start_code, "endcap_style_start_code", "ilL-Attribute-Endcap Style", "start"),
		("Endcap Style", endcap_style_end_code, "endcap_style_end_code", "ilL-Attribute-Endcap Style", "end"),
	]

	for option_type, value, field_name, doctype, position in endcap_style_validations:
		if not value:
			continue

		if not frappe.db.exists(doctype, value):
			messages.append(
				{
					"severity": "error",
					"text": f"Selected endcap style ({position}) '{value}' does not exist",
					"field": field_name,
				}
			)
			is_valid = False
			continue

		allowed_rows = [
			row
			for row in template_doc.get("allowed_options", [])
			if row.option_type == option_type and row.get("endcap_style") == value and row.is_active
		]

		if not allowed_rows:
			messages.append(
				{
					"severity": "error",
					"text": f"Selected endcap style ({position}) '{value}' is not allowed for template '{fixture_template_code}'",
					"field": field_name,
				}
			)
			is_valid = False

	tape_offering_doc = None
	if tape_offering_id:
		if not frappe.db.exists("ilL-Rel-Tape Offering", tape_offering_id):
			messages.append(
				{
					"severity": "error",
					"text": f"Tape offering '{tape_offering_id}' does not exist",
					"field": "tape_offering_id",
				}
			)
			is_valid = False
		else:
			tape_offering_doc = frappe.get_doc("ilL-Rel-Tape Offering", tape_offering_id)
			allowed_tape_rows = [
				row
				for row in allowed_tape_offering_rows(template_doc)
				if row.tape_offering == tape_offering_id
				and (not row.environment_rating or row.environment_rating == environment_rating_code)
				and (not row.lens_appearance or row.lens_appearance == lens_appearance_code)
			]
			if not allowed_tape_rows:
				messages.append(
					{
						"severity": "error",
						"text": f"Tape offering '{tape_offering_id}' is not allowed for template '{fixture_template_code}'",
						"field": "tape_offering_id",
					}
				)
				is_valid = False

			# S2: block configurations whose tape spec lacks the electrical
			# inputs the engine needs (watts/ft, cut increment) instead of
			# silently substituting hard-coded defaults downstream.
			if frappe.db.exists("ilL-Spec-LED Tape", tape_offering_doc.tape_spec):
				tape_spec_doc = frappe.get_doc("ilL-Spec-LED Tape", tape_offering_doc.tape_spec)
				tape_spec_messages = _validate_tape_spec_inputs(tape_offering_doc, tape_spec_doc)
				if tape_spec_messages:
					messages.extend(tape_spec_messages)
					is_valid = False

	if is_valid:
		messages.append(
			{
				"severity": "info",
				"text": "Configuration validated successfully",
				"field": None,
			}
		)

	return {"is_valid": is_valid, "messages": messages, "template_doc": template_doc, "tape_offering_doc": tape_offering_doc}


def _compute_manufacturable_outputs(
	fixture_template_code: str,
	tape_offering_id: str,
	requested_overall_length_mm: int,
	endcap_style_start_code: str,
	endcap_style_end_code: str,
	power_feed_type_code: str,
	lens_appearance_code: str,
	finish_code: str,
	template_doc=None,
	tape_offering_doc=None,
	end_feed_direction_code: str = "C",
	end_leader_len_mm: int = 0,
	start_leader_len_mm: int = 0,
	override_max_run_ft: float | None = None,
	max_watts_per_run: float | None = None,
	equal_length_runs: bool = False,
) -> dict[str, Any]:
	"""
	Compute manufacturable dimensions, segments, and runs.

	Implements Epic 3 computation layer:
	- Task 3.1: Length math (locked rules)
	- Task 3.2: Segmentation plan (profile + lens)
	- Task 3.3: Run splitting (min of voltage-drop max length and the watt limit:
	  max_watts_per_run, the largest eligible supply output, capped at 85W).
	  ``equal_length_runs`` splits into the fewest equal runs instead of full
	  runs then a remainder (see linear_power.equal_run_lengths).
	- Task 3.4: Assembly mode rule

	Returns:
		dict: Computed values including dimensions, segments, runs, watts, etc.
	"""
	# Constants
	MAX_WATTS_PER_RUN = max_watts_per_run or 85.0
	MM_PER_FOOT = 304.8

	# Get template doc if not passed
	if template_doc is None:
		template_doc = frappe.get_doc("ilL-Fixture-Template", fixture_template_code)

	# -------------------------------------------------------------------
	# Task 3.1: Length Math (Locked Rules)
	# -------------------------------------------------------------------

	# Calculate endcap allowance from both start and end endcap styles
	# E_start = endcap_style_start.mm_per_side (from Endcap Style attribute)
	# E_end = endcap_style_end.mm_per_side (from Endcap Style attribute)
	endcap_allowance_start_mm = 0.0
	if endcap_style_start_code and frappe.db.exists("ilL-Attribute-Endcap Style", endcap_style_start_code):
		endcap_doc = frappe.get_doc("ilL-Attribute-Endcap Style", endcap_style_start_code)
		endcap_allowance_start_mm = float(endcap_doc.allowance_mm_per_side or 0)

	endcap_allowance_end_mm = 0.0
	if endcap_style_end_code and frappe.db.exists("ilL-Attribute-Endcap Style", endcap_style_end_code):
		endcap_doc = frappe.get_doc("ilL-Attribute-Endcap Style", endcap_style_end_code)
		endcap_allowance_end_mm = float(endcap_doc.allowance_mm_per_side or 0)

	# Total endcap allowance is the sum of both ends
	total_endcap_allowance_mm = endcap_allowance_start_mm + endcap_allowance_end_mm

	# A_leader = 15mm (from template or rule default; per fixture)
	leader_allowance_mm_per_fixture = float(template_doc.leader_allowance_mm_per_fixture or 15)

	# Override start leader allowance when caller specifies a length
	if start_leader_len_mm:
		leader_allowance_mm_per_fixture = float(start_leader_len_mm)

	# End leader allowance for dual-feed configurations
	_is_dual_feed = (end_feed_direction_code or "C") != "C"
	end_leader_allowance_mm = float(end_leader_len_mm) if (_is_dual_feed and end_leader_len_mm) else 0.0

	# Get cut_increment_mm from tape spec or offering override
	cut_increment_mm = 50.0  # Default cut increment
	tape_spec_doc = None
	watts_per_ft = 5.0  # Default watts per foot
	max_run_length_ft_voltage_drop = None

	if tape_offering_doc:
		tape_spec_doc = frappe.get_doc("ilL-Spec-LED Tape", tape_offering_doc.tape_spec)
		# Use offering override if set, otherwise use tape spec value.
		# S2: no silent 50 mm / 5 W/ft fallback — `_validate_configuration`
		# blocks the quote when these tape-spec inputs are missing.
		cut_increment_mm = float(
			tape_offering_doc.cut_increment_mm_override
			or tape_spec_doc.cut_increment_mm
		)
		watts_per_ft = float(
			tape_offering_doc.watts_per_ft_override
			or tape_spec_doc.watts_per_foot
		)
		max_run_length_ft_voltage_drop = tape_spec_doc.voltage_drop_max_run_length_ft

	# L_internal = L_req - total_endcap_allowance - A_leader - A_end_leader
	L_req = float(requested_overall_length_mm)
	A_leader = leader_allowance_mm_per_fixture
	L_internal = L_req - total_endcap_allowance_mm - A_leader - end_leader_allowance_mm

	# L_tape_cut = floor(L_internal / cut_increment) * cut_increment
	# Handle edge cases: if cut_increment invalid or L_internal <= 0, L_tape_cut = 0
	if cut_increment_mm > 0 and L_internal > 0:
		L_tape_cut = math.floor(L_internal / cut_increment_mm) * cut_increment_mm
	else:
		L_tape_cut = 0 if L_internal <= 0 or cut_increment_mm <= 0 else max(0, L_internal)

	# L_mfg = L_tape_cut + total_endcap_allowance + A_leader + A_end_leader
	L_mfg = L_tape_cut + total_endcap_allowance_mm + A_leader + end_leader_allowance_mm

	# difference = L_req - L_mfg
	difference_mm = int(L_req - L_mfg)

	# -------------------------------------------------------------------
	# Task 3.2: Segmentation Plan (Profile + Lens)
	# -------------------------------------------------------------------

	# profile_stock_len_mm (from Profile Spec or template default)
	profile_stock_len_mm = float(template_doc.default_profile_stock_len_mm or 2000)

	# Try to get from profile spec if available
	profile_family = template_doc.default_profile_family or fixture_template_code
	# E4: ``ilL-Spec-Profile.variant_code`` stores the finish *code*, not the
	# finish document name. Resolve the code first (mirroring
	# ``_resolve_multisegment_items``) so the lookup matches wherever the
	# finish name differs from its code.
	finish_variant_code = frappe.db.get_value("ilL-Attribute-Finish", finish_code, "code") or finish_code
	profile_rows = frappe.get_all(
		"ilL-Spec-Profile",
		filters={"family": profile_family, "variant_code": finish_variant_code, "is_active": 1},
		fields=["stock_length_mm"],
		limit=1,
	)
	if profile_rows and profile_rows[0].stock_length_mm:
		profile_stock_len_mm = float(profile_rows[0].stock_length_mm)

	# segments_count = ceil(L_mfg / stock_len)
	# Handle edge case: if L_mfg is 0 or negative, no segments are needed
	if profile_stock_len_mm > 0 and L_mfg > 0:
		segments_count = math.ceil(L_mfg / profile_stock_len_mm)
	elif L_mfg <= 0:
		segments_count = 0
	else:
		segments_count = 1

	# Create segments[] cut plan (N-1 full stock, last remainder)
	segments = []
	remaining_length = L_mfg
	for i in range(segments_count):
		segment_index = i + 1
		if segment_index < segments_count:
			# Full stock segment
			profile_cut_len = min(profile_stock_len_mm, remaining_length)
		else:
			# Last segment (remainder) - ensure it's at least 0
			profile_cut_len = max(0, remaining_length)

		remaining_length = max(0, remaining_length - profile_cut_len)

		# For MVP, lens segmentation mirrors profile segmentation
		# (lens stick type mirrors profile; continuous can be deferred)
		lens_cut_len = profile_cut_len

		notes = ""
		if segment_index < segments_count:
			notes = f"Full stock segment ({int(profile_stock_len_mm)}mm)"
		else:
			notes = f"Remainder segment ({int(profile_cut_len)}mm)"

		segments.append({
			"segment_index": segment_index,
			"profile_cut_len_mm": int(profile_cut_len),
			"lens_cut_len_mm": int(lens_cut_len),
			"notes": notes,
		})

	# -------------------------------------------------------------------
	# Task 3.3: Run Splitting (min of voltage-drop max length and 85W limit)
	# -------------------------------------------------------------------

	# Convert tape length to feet: total_ft = mm_to_ft(L_tape_cut_mm)
	total_ft = L_tape_cut / MM_PER_FOOT

	# Parallel tape strips (template): the run rows below are circuits (one leader each).
	strip_count, strip_mode = tape_strips.strip_setup(template_doc)

	# Compute watts-based max run length: max_run_ft_by_watts = MAX_WATTS_PER_RUN / watts_per_ft
	# Note: If watts_per_ft is 0 or negative (invalid), we use infinity which results in
	# a single run for the entire tape. Validation should catch invalid tape specs upstream.
	# The cap is the load on one circuit: in Single Feed one leader carries every strip.
	if strip_count > 1:
		max_run_ft_by_watts = tape_strips.watt_cap_run_ft(MAX_WATTS_PER_RUN, watts_per_ft, strip_count, strip_mode)
	elif watts_per_ft > 0:
		max_run_ft_by_watts = MAX_WATTS_PER_RUN / watts_per_ft
	else:
		max_run_ft_by_watts = float("inf")

	# Compute effective max run length
	max_run_ft_by_voltage_drop = None
	if max_run_length_ft_voltage_drop and max_run_length_ft_voltage_drop > 0:
		max_run_ft_by_voltage_drop = float(max_run_length_ft_voltage_drop)
		max_run_ft_effective = min(max_run_ft_by_watts, max_run_ft_by_voltage_drop)
	else:
		max_run_ft_effective = max_run_ft_by_watts

	# User override: replaces both the watts and voltage-drop limits entirely.
	override_max_run_ft_active = False
	if override_max_run_ft is not None and override_max_run_ft > 0:
		max_run_ft_effective = float(override_max_run_ft)
		override_max_run_ft_active = True

	# Compute run count: runs_count = ceil(total_ft / max_run_ft_effective)
	# Handle edge case: if L_tape_cut is 0 or negative, no runs are needed
	if L_tape_cut <= 0:
		runs_count = 0
	elif max_run_ft_effective > 0 and max_run_ft_effective != float("inf") and total_ft > 0:
		runs_count = math.ceil(total_ft / max_run_ft_effective)
	else:
		runs_count = 1

	# Produce runs[] using "full runs then remainder" strategy
	runs = []
	remaining_tape_mm = max(0, L_tape_cut)
	# Guard against infinite max_run_mm
	if max_run_ft_effective == float("inf") or max_run_ft_effective <= 0:
		max_run_mm = max(0, L_tape_cut)  # Single run for entire tape
	else:
		max_run_mm = max_run_ft_effective * MM_PER_FOOT

	equal_lengths_mm = None
	if equal_length_runs and runs_count > 1:
		from illumenate_lighting.illumenate_lighting.api.linear_power import equal_run_lengths

		equal_lengths_mm = equal_run_lengths(L_tape_cut, max_run_mm, cut_increment_mm)
		runs_count = len(equal_lengths_mm)

	exact_run_lengths_mm = []
	for i in range(runs_count):
		run_index = i + 1
		if equal_lengths_mm:
			run_len_mm = equal_lengths_mm[i]
		elif run_index < runs_count:
			# Full run
			run_len_mm = min(max_run_mm, remaining_tape_mm)
		else:
			# Last run (remainder) - ensure it's at least 0
			run_len_mm = max(0, remaining_tape_mm)

		remaining_tape_mm = max(0, remaining_tape_mm - run_len_mm)
		exact_run_lengths_mm.append(run_len_mm)

		# Calculate watts for this run
		run_ft = run_len_mm / MM_PER_FOOT
		run_watts = run_ft * watts_per_ft

		runs.append({
			"run_index": run_index,
			"run_len_mm": int(run_len_mm),
			"run_watts": round(run_watts, 2),
			"leader_item": None,  # Will be resolved in _resolve_items
			"leader_len_mm": int(leader_allowance_mm_per_fixture),
		})

	# Multi-strip: the rows above are physical runs; each becomes one circuit (Single
	# Feed) or one circuit per strip (Separate Feeds), watts counting every strip.
	physical_runs_count = runs_count
	if strip_count > 1:
		runs = tape_strips.expand_runs(
			[{**run, "run_len_mm": exact} for run, exact in zip(runs, exact_run_lengths_mm, strict=True)],
			strip_count,
			strip_mode,
			watts_per_ft,
		)
		runs_count = len(runs)

	# Leader cable rule (locked): leader_qty = runs_count (one leader per circuit)
	leader_qty = runs_count

	# Total watts
	total_watts = sum(run["run_watts"] for run in runs)

	# -------------------------------------------------------------------
	# Task 3.4: Assembly Mode Rule
	# -------------------------------------------------------------------

	# assembled if L_mfg <= assembled_max_len_mm, else ship in pieces
	assembled_max_len_mm = float(template_doc.assembled_max_len_mm or 2590)  # ~8.5ft default
	from illumenate_lighting.illumenate_lighting.api.fixture_fulfillment import classify, split_enabled

	if split_enabled():
		# Assembled only when the fixture fits one stick of profile and lens.
		assembly_mode = classify([L_mfg], profile_stock_len_mm)
	elif L_mfg <= assembled_max_len_mm:
		assembly_mode = "ASSEMBLED"
	else:
		assembly_mode = "SHIP_PIECES"

	return {
		# Task 3.1 outputs
		"endcap_allowance_start_mm": endcap_allowance_start_mm,
		"endcap_allowance_end_mm": endcap_allowance_end_mm,
		"total_endcap_allowance_mm": total_endcap_allowance_mm,
		"leader_allowance_mm_per_fixture": leader_allowance_mm_per_fixture,
		"internal_length_mm": int(L_internal),
		"tape_cut_length_mm": int(L_tape_cut),
		"manufacturable_overall_length_mm": int(L_mfg),
		"difference_mm": difference_mm,
		"requested_overall_length_mm": int(L_req),
		# Task 3.2 outputs
		"segments": segments,
		"segments_count": segments_count,
		"profile_stock_len_mm": int(profile_stock_len_mm),
		# Task 3.3 outputs
		"runs": runs,
		"runs_count": runs_count,
		"leader_qty": leader_qty,
		"total_watts": round(total_watts, 2),
		"max_run_ft_by_watts": round(max_run_ft_by_watts, 2) if max_run_ft_by_watts != float("inf") else None,
		"max_run_ft_by_voltage_drop": round(max_run_ft_by_voltage_drop, 2) if max_run_ft_by_voltage_drop else None,
		"max_run_ft_effective": round(max_run_ft_effective, 2) if max_run_ft_effective != float("inf") else None,
		"override_max_run_ft_active": override_max_run_ft_active,
		# Only present when chosen, so default builds keep their identity.
		**({"equal_length_runs": True} if equal_length_runs else {}),
		# Only present for a multi-strip template, so single-strip builds keep their identity.
		**tape_strips.computed_keys(strip_count, strip_mode, physical_runs_count, L_tape_cut, watts_per_ft),
		# Task 3.4 outputs
		"assembly_mode": assembly_mode,
		"assembled_max_len_mm": int(assembled_max_len_mm),
	}


def _tape_strip_messages(computed: dict[str, Any], profile_item: str | None) -> list[dict[str, str]]:
	"""Notes for a multi-strip build: how it is fed and the extrusion's heat rating.

	Two strips double the load on the extrusion. ``ilL-Spec-Profile.max_w_per_ft``
	is its rating; going over it is a warning (not a block) until production
	confirms the ratings are authored for every multi-strip profile.
	"""
	count = computed.get("tape_strip_count")
	if not count:
		return []
	mode = computed.get("tape_strip_feed_mode")
	messages = [{
		"severity": "info",
		"text": (
			f"{tape_strips.describe(count, mode).capitalize()}: {tape_strips.feed_summary(count, mode)} "
			f"{computed.get('runs_count', 0)} leader cable(s) over {computed.get('physical_runs_count', 0)} run(s)."
		),
		"field": None,
	}]
	total = computed.get("watts_per_ft_total") or 0
	rated = None
	if profile_item:
		rated = frappe.db.get_value("ilL-Spec-Profile", {"item": profile_item}, "max_w_per_ft")
	try:
		rated = float(rated or 0)
	except (TypeError, ValueError):
		rated = 0
	if rated > 0 and total > rated + 1e-9:
		messages.append({
			"severity": "warning",
			"text": (
				f"{count} strips x {computed.get('watts_per_ft_per_strip')} W/ft = {total:g} W/ft of fixture, "
				f"over the extrusion's rated {rated:g} W/ft (Max Tape Load). Engineering review is advised."
			),
			"field": "tape_offering_id",
		})
	return messages


def _validate_computed_edge_cases(
	computed: dict[str, Any],
	template_doc=None,
	tape_offering_doc=None,
	relax_length_validation: bool = False,
) -> tuple[list[dict[str, str]], bool]:
	"""
	Validate computed outputs for edge cases and return warnings/blocks.

	Implements Epic 2 Task 2.2: Engine edge case handling.

	Checks for:
	- Requested length too short (internal length ≤ 0)
	- Requested length less than (2E + leader allowance)
	- Tape cut increment missing or 0
	- Watts/ft missing
	- Profile stock length missing
	- Rounding produces 0 tape length
	- SH01 no-joiners block message includes max length
	- Runs_count becomes huge (warn/limit)

	Args:
		computed: Computed values from _compute_manufacturable_outputs
		template_doc: Pre-fetched template document
		tape_offering_doc: Pre-fetched tape offering document

	Returns:
		tuple: (messages list, has_blocking_errors bool)
	"""
	messages: list[dict[str, str]] = []
	has_blocks = False

	# Constants
	MAX_REASONABLE_RUNS = 50  # Warn if runs exceed this
	MAX_ABSOLUTE_RUNS = 100  # Block if runs exceed this

	internal_length = computed.get("internal_length_mm", 0)
	tape_cut_length = computed.get("tape_cut_length_mm", 0)
	runs_count = computed.get("runs_count", 0)
	total_endcap_allowance = computed.get("total_endcap_allowance_mm", 0)
	leader_allowance = computed.get("leader_allowance_mm_per_fixture", 0)
	requested_length = computed.get("requested_overall_length_mm", 0)
	profile_stock_len = computed.get("profile_stock_len_mm", 0)
	assembly_mode = computed.get("assembly_mode", "ASSEMBLED")
	assembled_max_len = computed.get("assembled_max_len_mm", 0)
	manufacturable_length = computed.get("manufacturable_overall_length_mm", 0)

	# Check 1: Internal length ≤ 0 (too short)
	# When ``relax_length_validation`` is set (e.g. public Webflow spec-sheet
	# flow) we still surface the issue as a warning so the part number can be
	# generated, but we do not block. Hard enforcement happens in /portal.
	if internal_length <= 0:
		# Include any end-leader allowance in the displayed minimum so the
		# message accurately reflects what the engine actually subtracted
		# from the requested length (previously this omitted dual-feed
		# end-leader length, producing confusing messages like
		# "Requested 4597mm too short. Minimum 4577mm" where 4597 > 4577).
		_end_leader = max(0, int(round(requested_length - internal_length - total_endcap_allowance - leader_allowance)))
		min_length = int(total_endcap_allowance + leader_allowance + _end_leader + 1)
		messages.append({
			"severity": "warning" if relax_length_validation else "error",
			"text": (
				f"Requested length ({requested_length}mm) is too short. "
				f"Minimum length with selected endcaps and leader allowance is {min_length}mm."
			),
			"field": "requested_overall_length_mm",
		})
		if not relax_length_validation:
			has_blocks = True

	# Check 2: Tape cut length is 0 after rounding (edge case)
	elif tape_cut_length <= 0:
		messages.append({
			"severity": "warning" if relax_length_validation else "error",
			"text": (
				f"Configuration results in 0mm tape length. "
				f"Internal length ({internal_length}mm) is less than one tape cut increment. "
				f"Please increase the requested length."
			),
			"field": "requested_overall_length_mm",
		})
		if not relax_length_validation:
			has_blocks = True

	# Check 3: Profile stock length missing or invalid
	if profile_stock_len <= 0:
		messages.append({
			"severity": "warning",
			"text": "Profile stock length not configured. Using default calculation.",
			"field": None,
		})

	# Run guards count circuits (leaders). A multi-strip build names its physical runs too.
	if computed.get("tape_strip_count"):
		runs_text = (
			f"{runs_count} circuits ({computed.get('physical_runs_count')} physical runs x "
			f"{computed.get('tape_strip_count')} tape strips)"
		)
	else:
		runs_text = f"{runs_count} runs"

	# Check 4: Runs count is excessively high (warning)
	if runs_count > MAX_REASONABLE_RUNS:
		messages.append({
			"severity": "warning",
			"text": (
				f"Configuration requires {runs_text}, which is unusually high. "
				f"Consider checking the tape wattage and length configuration."
			),
			"field": None,
		})

	# Check 5: Runs count exceeds absolute maximum (block)
	if runs_count > MAX_ABSOLUTE_RUNS:
		messages.append({
			"severity": "error",
			"text": (
				f"Configuration requires {runs_text}, which exceeds the maximum of {MAX_ABSOLUTE_RUNS}. "
				f"This fixture cannot be manufactured as specified."
			),
			"field": "requested_overall_length_mm",
		})
		has_blocks = True

	# Check 6: SH01 no-joiners message for SHIP_PIECES mode
	if assembly_mode == "SHIP_PIECES" and template_doc:
		# Check if template supports joiners
		supports_joiners = getattr(template_doc, "supports_joiners", False)
		from illumenate_lighting.illumenate_lighting.api.fixture_fulfillment import split_enabled

		if split_enabled():
			stick = computed.get("profile_stock_len_mm") or 0
			messages.append({
				"severity": "info",
				"text": (
					f"Ships in pieces: a segment is longer than one {stick}mm (~{stick / 304.8:.1f}ft) stick. "
					"The LED tape ships as a finished light engine per run with the extrusion, endcaps "
					"and mounting parts for field assembly."
				),
				"field": None,
			})
		elif not supports_joiners:
			messages.append({
				"severity": "warning",
				"text": (
					f"Fixture exceeds assembled shipping limit ({assembled_max_len}mm). "
					f"Maximum assembled length is {assembled_max_len}mm (~{assembled_max_len / 304.8:.1f}ft). "
					f"This fixture will ship in pieces requiring field assembly."
				),
				"field": None,
			})

	# Check 7: Significant length difference warning
	difference_mm = computed.get("difference_mm", 0)
	if difference_mm > 25:  # More than 1 inch difference
		messages.append({
			"severity": "info",
			"text": (
				f"Manufacturable length ({manufacturable_length}mm) differs from requested "
				f"({requested_length}mm) by {difference_mm}mm due to tape cut increment rounding."
			),
			"field": None,
		})

	return messages, has_blocks


def _resolve_items(
	fixture_template_code: str,
	finish_code: str,
	lens_appearance_code: str,
	mounting_method_code: str,
	endcap_style_start_code: str,
	endcap_style_end_code: str,
	endcap_color_code: str,
	environment_rating_code: str,
	power_feed_type_code: str,
	template_doc=None,
	tape_offering_doc=None,
	end_feed_direction_code: str = "C",
) -> tuple[dict[str, Any], list[dict[str, str]], bool]:
	"""
	Resolve actual Item codes for profile, lens, endcaps, mounting, and leader.

	Returns:
		tuple: (resolved_items, messages, is_valid)
	"""
	messages: list[dict[str, str]] = []
	is_valid = True
	resolved: dict[str, Any] = {
		"profile_item": None,
		"lens_item": None,
		"endcap_item_start": None,
		"endcap_item_end": None,
		"mounting_item": None,
		"leader_item": None,
		"driver_plan": {
			"status": "suggested",
			"drivers": [{"item_code": "DRIVER-PLACEHOLDER", "qty": 1, "watts_capacity": 100.0}],
		},
	}

	template_doc = template_doc or frappe.get_doc("ilL-Fixture-Template", fixture_template_code)
	profile_family = template_doc.default_profile_family or fixture_template_code

	# finish_code is actually the finish_name (primary key of ilL-Attribute-Finish)
	# We need to get the actual code for matching with profile variant_code
	finish_variant_code = frappe.db.get_value("ilL-Attribute-Finish", finish_code, "code")
	if not finish_variant_code:
		# Fall back to using the finish_code directly if no code field is set
		finish_variant_code = finish_code

	profile_rows = frappe.get_all(
		"ilL-Spec-Profile",
		filters={"family": profile_family, "variant_code": finish_variant_code, "is_active": 1},
		fields=["name", "item", "lens_interface"],
	)
	profile_rows = enabled_rows(profile_rows, "item")

	if not profile_rows:
		messages.append(
			{
				"severity": "error",
				"text": f"Missing map: ilL-Spec-Profile for family '{profile_family}' and variant code '{finish_variant_code}' (finish: '{finish_code}')",
				"field": "finish_code",
			}
		)
		return resolved, messages, False

	profile_row = profile_rows[0]
	resolved["profile_item"] = profile_row.item

	lens_interface = profile_row.get("lens_interface")
	if not lens_interface:
		messages.append(
			{
				"severity": "error",
				"text": f"Missing lens interface for profile '{profile_row.name}'",
				"field": "lens_appearance_code",
			}
		)
		return resolved, messages, False

	# --- Lens resolution via ilL-Rel-Profile Lens (single source of truth) ---
	from illumenate_lighting.illumenate_lighting.utils import get_compatible_lenses_for_profile

	compatible = get_compatible_lenses_for_profile(
		profile_spec_name=profile_row.name,
		lens_appearance_code=lens_appearance_code,
		environment_rating_code=environment_rating_code,
		active_only=True,
	)

	lens_item = None

	if compatible:
		# Prefer the default lens, otherwise take the first match
		lens_item = compatible[0].get("lens_item")
	else:
		# Only fall back to direct ilL-Spec-Lens query when no ilL-Rel-Profile Lens
		# record exists for this profile (graceful migration path).  If the rel doc
		# *does* exist but simply has no matching child row, the relationship data
		# is authoritative and we must not bypass it.
		has_rel_doc = frappe.db.exists(
			"ilL-Rel-Profile Lens",
			{"profile_spec": profile_row.name, "is_active": 1},
		)

		if not has_rel_doc:
			lens_candidates = frappe.get_all(
				"ilL-Spec-Lens", filters={"lens_appearance": lens_appearance_code}, fields=["name", "item"]
			)
			lens_candidates = enabled_rows(lens_candidates, "item")

			# Pre-fetch supported environment ratings for all lens candidates to avoid N+1 queries
			if lens_candidates and environment_rating_code:
				lens_names = [row.name for row in lens_candidates]
				lens_envs = frappe.get_all(
					"ilL-Child-Lens Environments",
					filters={"parent": ["in", lens_names], "parenttype": "ilL-Spec-Lens"},
					fields=["parent", "environment_rating"],
				)
				# Build lookup: {lens_name: set(environment_ratings)}
				lens_env_map: dict[str, set] = {}
				for env in lens_envs:
					if env.parent not in lens_env_map:
						lens_env_map[env.parent] = set()
					lens_env_map[env.parent].add(env.environment_rating)

				# Find a lens that supports the environment rating
				for lens_row in lens_candidates:
					env_supported = lens_env_map.get(lens_row.name, set())
					if env_supported and environment_rating_code not in env_supported:
						continue
					lens_item = lens_row.item
					break
			elif lens_candidates:
				# No environment rating specified, use first match
				lens_item = lens_candidates[0].item

	if not lens_item:
		messages.append(
			{
				"severity": "error",
				"text": (
					f"Missing map: ilL-Spec-Lens for appearance '{lens_appearance_code}' "
					f"and interface '{lens_interface}'"
				),
				"field": "lens_appearance_code",
			}
		)
		return resolved, messages, False

	resolved["lens_item"] = lens_item

	# Resolve start endcap
	endcap_start_candidates = frappe.get_all(
		"ilL-Rel-Endcap-Map",
		filters={
			"fixture_template": fixture_template_code,
			"endcap_style": endcap_style_start_code,
			"endcap_color": endcap_color_code,
			"is_active": 1,
		},
		fields=["name", "endcap_item", "power_feed_type", "environment_rating"],
	)
	endcap_start_candidates = enabled_rows(endcap_start_candidates, "endcap_item")

	endcap_item_start = None
	for endcap_row in endcap_start_candidates:
		if endcap_row.get("power_feed_type") and endcap_row.power_feed_type != power_feed_type_code:
			continue
		if endcap_row.get("environment_rating") and endcap_row.environment_rating != environment_rating_code:
			continue
		endcap_item_start = endcap_row.endcap_item
		break

	if not endcap_item_start:
		messages.append(
			{
				"severity": "error",
				"text": (
					f"Missing map: ilL-Rel-Endcap-Map for template '{fixture_template_code}', "
					f"style '{endcap_style_start_code}', color '{endcap_color_code}' (start endcap)"
				),
				"field": "endcap_style_start_code",
			}
		)
		return resolved, messages, False

	resolved["endcap_item_start"] = endcap_item_start

	# Resolve end endcap
	endcap_end_candidates = frappe.get_all(
		"ilL-Rel-Endcap-Map",
		filters={
			"fixture_template": fixture_template_code,
			"endcap_style": endcap_style_end_code,
			"endcap_color": endcap_color_code,
			"is_active": 1,
		},
		fields=["name", "endcap_item", "power_feed_type", "environment_rating"],
	)
	endcap_end_candidates = enabled_rows(endcap_end_candidates, "endcap_item")

	endcap_item_end = None
	for endcap_row in endcap_end_candidates:
		if endcap_row.get("power_feed_type") and endcap_row.power_feed_type != power_feed_type_code:
			continue
		if endcap_row.get("environment_rating") and endcap_row.environment_rating != environment_rating_code:
			continue
		endcap_item_end = endcap_row.endcap_item
		break

	if not endcap_item_end:
		messages.append(
			{
				"severity": "error",
				"text": (
					f"Missing map: ilL-Rel-Endcap-Map for template '{fixture_template_code}', "
					f"style '{endcap_style_end_code}', color '{endcap_color_code}' (end endcap)"
				),
				"field": "endcap_style_end_code",
			}
		)
		return resolved, messages, False

	resolved["endcap_item_end"] = endcap_item_end

	mount_candidates = frappe.get_all(
		"ilL-Rel-Mounting-Accessory-Map",
		filters={
			"fixture_template": fixture_template_code,
			"mounting_method": mounting_method_code,
			"is_active": 1,
		},
		fields=["name", "accessory_item", "environment_rating"],
	)
	mount_candidates = enabled_rows(mount_candidates, "accessory_item")

	mounting_item = None
	for mount_row in mount_candidates:
		if mount_row.get("environment_rating") and mount_row.environment_rating != environment_rating_code:
			continue
		mounting_item = mount_row.accessory_item
		break

	if not mounting_item and needs_accessory(mounting_method_code):
		# Some mounting methods (e.g. screw-through-back) don't use separate
		# mounting accessories.  Treat this as a non-blocking informational
		# warning rather than a hard error so the configurator can proceed;
		# methods flagged No Accessory Required need no warning at all.
		messages.append(
			{
				"severity": "warning",
				"text": (
					f"This mounting method ('{mounting_method_code}') does not include "
					f"separate mounting accessories. 0 mounting accessories will be "
					f"listed for this build."
				),
				"field": "mounting_method_code",
			}
		)

	resolved["mounting_item"] = mounting_item

	if not tape_offering_doc:
		messages.append(
			{
				"severity": "error",
				"text": "Missing tape offering details for leader cable resolution",
				"field": "tape_offering_id",
			}
		)
		return resolved, messages, False

	leader_candidates = frappe.get_all(
		"ilL-Rel-Leader-Cable-Map",
		filters={
			"tape_spec": tape_offering_doc.tape_spec,
			"power_feed_type": power_feed_type_code,
			"is_active": 1,
		},
		fields=["name", "leader_item", "environment_rating", "default_length_mm"],
	)
	leader_candidates = enabled_rows(leader_candidates, "leader_item")

	leader_item = None
	for leader_row in leader_candidates:
		if leader_row.get("environment_rating") and leader_row.environment_rating != environment_rating_code:
			continue
		leader_item = leader_row.leader_item
		break

	if not leader_item:
		messages.append(
			{
				"severity": "error",
				"text": (
					f"Missing map: ilL-Rel-Leader-Cable-Map for tape '{tape_offering_doc.tape_spec}' "
					f"and power feed '{power_feed_type_code}'"
				),
				"field": "power_feed_type_code",
			}
		)
		return resolved, messages, False

	resolved["leader_item"] = leader_item

	# Resolve end leader cable for dual-feed configurations
	_eff_end_feed = (end_feed_direction_code or "C")
	if _eff_end_feed != "C" and tape_offering_doc:
		# For dual-feed, resolve a second leader cable for the end.
		# Use the same lookup but the item is stored separately so
		# _create_or_update_configured_fixture can assign it to end_jumper_item.
		resolved["end_leader_item"] = leader_item  # Same cable type as start

	return resolved, messages, is_valid


def _power_allocation(value):
    """Canonical supply allocation mode ("per_run" default or "grouped") for an engine entry point."""
    from illumenate_lighting.illumenate_lighting.api.power_planner import allocation_mode
    try:
        return allocation_mode(value)
    except ValueError as exc:
        frappe.throw(str(exc))


def _select_driver_plan(
    fixture_template_code: str, runs_count: int, total_watts: float, tape_offering_doc=None,
    dimming_protocol_code: str = None, runs=None, allocation=None,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    from illumenate_lighting.illumenate_lighting.api.linear_power import select
    try:
        return select(
            fixture_template_code, runs_count, total_watts, tape_offering_doc, dimming_protocol_code, runs, allocation
        )
    except (ValueError, frappe.ValidationError) as exc:
        return {"status": "invalid", "drivers": []}, [{"severity": "error", "text": str(exc), "field": "include_power_supply"}]


def _calculate_pricing(
	fixture_template_code: str,
	resolved_items: dict,
	computed: dict,
	finish_code: str,
	lens_appearance_code: str,
	mounting_method_code: str,
	endcap_style_start_code: str,
	endcap_style_end_code: str,
	power_feed_type_code: str,
	environment_rating_code: str,
	tape_offering_id: str,
	qty: int,
	template_doc=None,
	customer: str | None = None,
	driver_plan: dict = None,
) -> dict[str, Any]:
	"""
	Calculate MSRP, tier pricing, and adders.

	Implements Epic 4 Task 4.1: Baseline pricing formula
	- base + $/ft × L_tape_cut (or L_mfg based on template setting)
	- option adders (finish, lens, mounting, power feed, environment) are per foot:
	  msrp_adder x the same priced length; Endcap Style adders are flat, once per endcap
	- customer tier/price list via Customer Group Pricing Rules

	Args:
		fixture_template_code: The fixture template code
		resolved_items: Dict of resolved item codes
		computed: Dict of computed values including lengths
		finish_code: Selected finish code
		lens_appearance_code: Selected lens appearance code
		mounting_method_code: Selected mounting method code
		endcap_style_start_code: Selected endcap style code for start end
		endcap_style_end_code: Selected endcap style code for end end
		power_feed_type_code: Selected power feed type code
		environment_rating_code: Selected environment rating code
		tape_offering_id: Selected tape offering ID
		qty: Quantity ordered
		template_doc: Optional pre-fetched template document
		customer: Optional customer name for tier pricing lookup. If None,
			auto-detects from the logged-in session user.
		driver_plan: Optional driver plan dict for per-item power supply pricing.

	Returns:
		dict: Pricing information with msrp_unit, tier_unit, discount fields,
			adder_breakdown, and item_pricing line items.
	"""
	MM_PER_FOOT = 304.8

	# Get template doc if not passed
	if template_doc is None:
		template_doc = frappe.get_doc("ilL-Fixture-Template", fixture_template_code)

	# --- Base Price ---
	# Base price from template (MSRP), defaults to 0 if not set
	base_price = float(template_doc.base_price_msrp or 0)

	# --- Length-based Price ($/ft × length) ---
	# Get pricing length basis from template: L_tape_cut or L_mfg
	pricing_length_basis = template_doc.pricing_length_basis or "L_tape_cut"
	if pricing_length_basis == "L_mfg":
		length_mm = float(computed.get("manufacturable_overall_length_mm", 0))
		length_basis_description = "L_mfg"
	else:
		length_mm = float(computed.get("tape_cut_length_mm", computed.get("total_tape_length_mm", 0)))
		length_basis_description = "L_tape_cut"

	# Convert mm to feet for $/ft calculation
	length_ft = length_mm / MM_PER_FOOT
	price_per_ft = float(template_doc.price_per_ft_msrp or 0)
	length_adder = length_ft * price_per_ft

	adder_breakdown = [
		{"component": "base", "description": "Base fixture price", "amount": round(base_price, 2)},
		{
			"component": "length",
			"description": f"Length adder ({length_basis_description}: {length_mm:.0f}mm = {length_ft:.2f}ft × ${price_per_ft:.2f}/ft)"
			# $/ft is authored per fixture foot, so it already prices every parallel strip.
			+ (
				f"; {computed['tape_strip_count']} tape strips ({computed.get('tape_strip_feed_mode')}) in the $/ft rate"
				if computed.get("tape_strip_count")
				else ""
			),
			"amount": round(length_adder, 2),
		},
	]

	# --- Option Adders ---
	# Build a map of option type to (field_name, selected_value)
	option_map = {
		"Finish": ("finish", finish_code),
		"Lens Appearance": ("lens_appearance", lens_appearance_code),
		"Mounting Method": ("mounting_method", mounting_method_code),
		"Power Feed Type": ("power_feed_type", power_feed_type_code),
		"Environment Rating": ("environment_rating", environment_rating_code),
	}

	# Handle endcap styles separately - both use "Endcap Style" option_type
	endcap_style_adders = [
		("Endcap Style (Start)", "endcap_style", endcap_style_start_code),
		("Endcap Style (End)", "endcap_style", endcap_style_end_code),
	]

	total_option_adders = 0.0

	# Process standard options
	for option_type, (field_name, selected_value) in option_map.items():
		if not selected_value:
			continue

		# Find the matching allowed option row in template
		matching_rows = [
			row
			for row in template_doc.get("allowed_options", [])
			if row.option_type == option_type
			and row.get(field_name) == selected_value
			and row.is_active
		]

		option_adder = 0.0
		per_ft_adder = float(matching_rows[0].msrp_adder or 0) if matching_rows else 0.0
		if per_ft_adder:
			# The option's MSRP adder is per foot: it raises the price per foot, so it is
			# multiplied by the same priced length as the template's $/ft.
			option_adder = per_ft_adder * length_ft

		total_option_adders += option_adder
		if option_adder != 0:
			adder_breakdown.append({
				"component": field_name,
				"description": f"{option_type} ({selected_value}): {length_ft:.2f}ft x ${per_ft_adder:.2f}/ft",
				"amount": round(option_adder, 2),
			})

	# Process endcap style adders (both start and end use "Endcap Style" option_type)
	for label, field_name, selected_value in endcap_style_adders:
		if not selected_value:
			continue

		# Find the matching allowed option row in template
		matching_rows = [
			row
			for row in template_doc.get("allowed_options", [])
			if row.option_type == "Endcap Style"
			and row.get(field_name) == selected_value
			and row.is_active
		]

		option_adder = 0.0
		if matching_rows:
			# Endcaps are counted per end, so an Endcap Style adder stays a flat amount per endcap.
			option_adder = float(matching_rows[0].msrp_adder or 0)

		total_option_adders += option_adder
		if option_adder != 0:
			adder_breakdown.append({
				"component": field_name,
				"description": f"{label} ({selected_value})",
				"amount": round(option_adder, 2),
			})

	# --- Tape Offering Adder (SDCM, Output Level via Pricing Class) ---
	# Check if tape offering has a pricing class override with adders
	# Optimized: Use single query with left join logic via get_value with multiple fields
	tape_adder = 0.0
	if tape_offering_id:
		pricing_class_code = frappe.db.get_value(
			"ilL-Rel-Tape Offering", tape_offering_id, "pricing_class_override"
		)
		if pricing_class_code:
			default_adder = frappe.db.get_value(
				"ilL-Attribute-Pricing Class", pricing_class_code, "default_adder"
			)
			if default_adder:
				tape_adder = float(default_adder)
				if tape_adder != 0:
					adder_breakdown.append({
						"component": "tape_offering",
						"description": f"Tape offering pricing class ({pricing_class_code})",
						"amount": round(tape_adder, 2),
					})

	# --- Calculate MSRP Unit Price ---
	msrp_unit = base_price + length_adder + total_option_adders + tape_adder

	# --- Customer Tier/Price List Logic ---
	# Resolve tier pricing via Customer Group Pricing Rules
	tier_result = get_tier_price_for_customer(msrp_unit, customer=customer)
	tier_unit = tier_result["tier_unit"]
	discount_amount = tier_result["discount_amount"]
	discount_percentage = tier_result["discount_percentage"]
	pricing_rule_name = tier_result["pricing_rule_name"]
	customer_group = tier_result["customer_group"]

	# --- Per-Item Pricing Breakdown ---
	# Build line-by-line breakdown for fixture and power supply
	fixture_msrp = round(msrp_unit, 2)
	fixture_tier = round(tier_unit, 2)

	item_pricing = [
		{
			"item_type": "fixture",
			"item_code": resolved_items.get("profile_item"),
			"description": "Fixture Assembly",
			"msrp_unit": fixture_msrp,
			"tier_unit": fixture_tier,
			"discount_amount": round(fixture_msrp - fixture_tier, 2),
		},
	]

	# Add power supply line item if driver plan has drivers
	if driver_plan and driver_plan.get("drivers"):
		for drv in driver_plan["drivers"]:
			driver_item_code = drv.get("item_code")
			if not driver_item_code:
				continue

			from illumenate_lighting.illumenate_lighting.api.tape_neon_pricing import selling_amount
			driver_msrp = selling_amount(driver_item_code, 1)

			# Apply same tier discount percentage to driver
			if discount_percentage and driver_msrp > 0:
				driver_tier = round(driver_msrp * (1 - discount_percentage / 100), 2)
			else:
				driver_tier = round(driver_msrp, 2)

			driver_qty = drv.get("qty", 1)
			msrp_unit += driver_msrp * driver_qty
			tier_unit += driver_tier * driver_qty
			item_pricing.append({
				"item_type": "power_supply",
				"qty": driver_qty,
				"item_code": driver_item_code,
				"description": f"Power Supply (×{driver_qty})",
				"msrp_unit": round(driver_msrp, 2),
				"tier_unit": driver_tier,
				"discount_amount": round(driver_msrp - driver_tier, 2),
			})

	discount_amount = msrp_unit - tier_unit

	return {
		"msrp_unit": round(msrp_unit, 2),
		"tier_unit": round(tier_unit, 2),
		"discount_amount": round(discount_amount, 2),
		"discount_percentage": round(discount_percentage, 2),
		"pricing_rule_name": pricing_rule_name,
		"customer_group": customer_group,
		"adder_breakdown": adder_breakdown,
		"item_pricing": item_pricing,
	}


def _set_fixture_part_number_in_pricing(response: dict, fixture_id: str) -> None:
	"""Update the fixture entry in item_pricing to use the configured fixture's
	part number instead of the channel/profile item code."""
	if fixture_id and response["pricing"].get("item_pricing"):
		for entry in response["pricing"]["item_pricing"]:
			if entry.get("item_type") == "fixture":
				entry["item_code"] = fixture_id
				break


def _create_or_update_configured_fixture(
	fixture_template_code: str,
	finish_code: str,
	lens_appearance_code: str,
	mounting_method_code: str,
	endcap_style_start_code: str,
	endcap_style_end_code: str,
	endcap_color_code: str,
	power_feed_type_code: str,
	environment_rating_code: str,
	tape_offering_id: str,
	requested_overall_length_mm: int,
	computed: dict,
	resolved_items: dict,
	pricing: dict,
	start_feed_direction_code: str = None,
	end_feed_direction_code: str = "C",
	start_leader_len_mm: int = 0,
	end_leader_len_mm: int = 0,
	include_power_supply: bool = True,
	parent_configured_fixture: str | None = None,
	variant_origin: str | None = None,
	in_memory: bool = False,
	override_max_run_ft: float | None = None,
):
	"""
	Create or update an ilL-Configured-Fixture document.

	The document is identified by a hash of the configuration to ensure
	identical configurations reuse the same document.

	If a fixture with the same part number already exists but with a different
	config_hash, we validate that all key attributes match and update the
	existing fixture (updating pricing, resolved items, etc.).

	When ``parent_configured_fixture`` is provided, this is a *variant* save:
	we skip the existing-by-hash lookup, compute a 4-char ``variant_suffix``
	from the configuration, set the parent link (compressed to the root
	ancestor), and insert a brand-new record whose name carries a
	``-V(XXXX)`` suffix.

	Returns:
		str: Name of the created/updated ilL-Configured-Fixture document
	"""
	# Create config data for hashing (all input parameters)
	config_data = _build_singlesegment_config_data(
		fixture_template_code,
		finish_code,
		lens_appearance_code,
		mounting_method_code,
		endcap_style_start_code,
		endcap_style_end_code,
		endcap_color_code,
		power_feed_type_code,
		environment_rating_code,
		tape_offering_id,
		requested_overall_length_mm,
		start_feed_direction_code=start_feed_direction_code,
		end_feed_direction_code=end_feed_direction_code,
		start_leader_len_mm=start_leader_len_mm,
		end_leader_len_mm=end_leader_len_mm,
	)

	# Generate hash: first 32 hex characters (128 bits of entropy) from SHA-256 for collision resistance
	config_hash = hashlib.sha256(json.dumps(config_data, sort_keys=True).encode()).hexdigest()[:32]

	doc = frappe.new_doc("ilL-Configured-Fixture")
	doc.config_hash = config_hash
	if parent_configured_fixture:
		doc.parent_configured_fixture = _resolve_root_configured_fixture(parent_configured_fixture)
		doc.variant_suffix = _compute_variant_suffix(config_data)
	if variant_origin:
		doc.variant_origin = variant_origin

	# Set identity fields
	doc.engine_version = ENGINE_VERSION
	doc.fixture_template = fixture_template_code

	# Set selected options
	doc.finish = finish_code
	doc.lens_appearance = lens_appearance_code
	doc.mounting_method = mounting_method_code
	doc.endcap_style_start = endcap_style_start_code
	doc.endcap_style_end = endcap_style_end_code
	doc.endcap_color = endcap_color_code
	doc.power_feed_type = power_feed_type_code
	doc.environment_rating = environment_rating_code
	doc.tape_offering = tape_offering_id
	doc.include_power_supply = 1 if include_power_supply else 0

	# Set feed directions
	if start_feed_direction_code:
		# Resolve feed direction name from code
		fd_start_name = frappe.db.get_value(
			"ilL-Attribute-Feed-Direction", {"code": start_feed_direction_code}, "name"
		)
		if fd_start_name:
			doc.feed_direction_start = fd_start_name
	eff_end_feed = end_feed_direction_code or "C"
	if eff_end_feed == "C":
		doc.feed_direction_end = "Endcap"
	else:
		# Resolve feed direction name from code for non-Endcap end feed
		fd_end_name = frappe.db.get_value(
			"ilL-Attribute-Feed-Direction", {"code": eff_end_feed}, "name"
		)
		doc.feed_direction_end = fd_end_name or eff_end_feed

	# Set length inputs/outputs
	doc.requested_overall_length_mm = requested_overall_length_mm
	doc.endcap_allowance_mm_per_side = computed.get("total_endcap_allowance_mm", 0)
	doc.leader_allowance_mm = computed["leader_allowance_mm_per_fixture"]
	doc.internal_length_mm = computed["internal_length_mm"]
	doc.tape_cut_length_mm = computed["tape_cut_length_mm"]
	doc.manufacturable_overall_length_mm = computed["manufacturable_overall_length_mm"]

	# Set computed outputs
	doc.runs_count = computed["runs_count"]
	doc.total_watts = computed["total_watts"]
	doc.assembly_mode = computed["assembly_mode"]

	# Set run metadata (effective max run for downstream calculations)
	doc.max_run_ft_by_watts = computed.get("max_run_ft_by_watts")
	doc.max_run_ft_by_voltage_drop = computed.get("max_run_ft_by_voltage_drop")
	doc.max_run_ft_effective = computed.get("max_run_ft_effective")

	# Persist max run length override when supplied
	if override_max_run_ft is not None and override_max_run_ft > 0:
		doc.override_max_run_ft_enabled = 1
		doc.override_max_run_ft = float(override_max_run_ft)
	else:
		doc.override_max_run_ft_enabled = 0
		doc.override_max_run_ft = 0

	# Set resolved item links (cached for downstream BOM/WO generation)
	doc.profile_item = resolved_items.get("profile_item")
	doc.lens_item = resolved_items.get("lens_item")
	doc.endcap_item_start = resolved_items.get("endcap_item_start")
	doc.endcap_item_end = resolved_items.get("endcap_item_end")
	doc.mounting_item = resolved_items.get("mounting_item")
	doc.leader_item = resolved_items.get("leader_item")

	# Set segments
	# For single-segment fixtures, populate endcap and cable data on each
	# profile/lens cut plan segment.  The first segment gets the start endcap
	# and leader cable; the last segment gets the end endcap.  No jumper
	# cables exist in a single-segment fixture.
	doc.segments = []
	num_segments = len(computed["segments"])
	for segment in computed["segments"]:
		seg_idx = segment["segment_index"]
		seg_data = {
			"segment_index": seg_idx,
			"profile_cut_len_mm": segment["profile_cut_len_mm"],
			"lens_cut_len_mm": segment["lens_cut_len_mm"],
			"notes": segment.get("notes", ""),
		}

		# First segment: start endcap + leader cable
		if seg_idx == 1:
			seg_data["start_endcap_item"] = resolved_items.get("endcap_item_start")
			# E5: derive the endcap type from the configured style's supports_feed
			# flag instead of hard-coding "Feed-Through" for every start endcap.
			if resolved_items.get("endcap_item_start"):
				seg_data["start_endcap_type"] = (
					"Feed-Through"
					if _endcap_style_supports_feed(endcap_style_start_code)
					else "Solid"
				)
			else:
				seg_data["start_endcap_type"] = ""
			seg_data["start_leader_item"] = resolved_items.get("leader_item")
			# Use caller-provided start leader length if > 0, else use computed default
			seg_data["start_leader_len_mm"] = (
				int(start_leader_len_mm)
				if start_leader_len_mm
				else int(computed.get("leader_allowance_mm_per_fixture", 0))
			)

		# Last segment: end endcap / end leader for dual-feed
		_is_dual_feed = (end_feed_direction_code or "C") != "C"
		if seg_idx == num_segments:
			seg_data["end_endcap_item"] = resolved_items.get("endcap_item_end")
			if _is_dual_feed:
				seg_data["end_endcap_type"] = "Feed-Through"
				# Reuse end_jumper fields for the end leader cable in dual-feed
				seg_data["end_jumper_item"] = resolved_items.get("end_leader_item") or resolved_items.get("leader_item")
				seg_data["end_jumper_len_mm"] = int(end_leader_len_mm or 0)
			else:
				seg_data["end_endcap_type"] = "Solid" if resolved_items.get("endcap_item_end") else ""

		doc.append("segments", seg_data)

	# Set runs
	_set_tape_strips(doc, computed)
	doc.runs = []
	for run in computed["runs"]:
		doc.append(
			"runs",
			{
				"run_index": run["run_index"],
				"segment_index": run.get("segment_index", 1),  # Single-segment fixtures default to segment 1
				"run_len_mm": run["run_len_mm"],
				"run_watts": run["run_watts"],
				"leader_item": run.get("leader_item") or resolved_items.get("leader_item"),
				"leader_len_mm": run["leader_len_mm"],
				**_strip_run_fields(run),
			},
		)

	# Set driver allocations (Epic 5 Task 5.2)
	doc.drivers = []
	driver_plan = resolved_items.get("driver_plan", {})
	if driver_plan.get("status") == "selected" and driver_plan.get("drivers"):
		for driver_alloc in driver_plan["drivers"]:
			doc.append(
				"drivers",
				{
					"driver_item": driver_alloc.get("item_code"),
					"driver_qty": driver_alloc.get("qty", 1),
					"outputs_used": driver_alloc.get("outputs_used", 0),
					"mapping_notes": driver_alloc.get("mapping_notes", ""),
				},
			)

	# Append pricing snapshot (preserves audit history)
	# Each quote creates a new pricing snapshot entry with timestamp
	doc.append(
		"pricing_snapshot",
		{
			"msrp_unit": pricing["msrp_unit"],
			"tier_unit": pricing["tier_unit"],
			"discount_amount": pricing.get("discount_amount", 0),
			"discount_percentage": pricing.get("discount_percentage", 0),
			"pricing_rule": pricing.get("pricing_rule_name") or "",
			"customer_group": pricing.get("customer_group") or "",
			"adder_breakdown_json": json.dumps(pricing["adder_breakdown"]),
			"timestamp": now(),
		},
	)

	from illumenate_lighting.illumenate_lighting.api.linear_build import finish
	result = finish(doc, config_data, computed, resolved_items, include_power_supply, override_max_run_ft, in_memory=in_memory)
	if not in_memory:
		_register_fixture_handoff(result)
	return result



def _register_fixture_handoff(configured_name):
	"""Configured fixtures are content-addressed and shared between users, so
	record that this session produced ``configured_name`` to allow the later
	save-to-schedule call to prove provenance."""
	from illumenate_lighting.illumenate_lighting.portal.access import (
		register_configured_record_handoff,
	)

	register_configured_record_handoff("ilL-Configured-Fixture", configured_name)


# =============================================================================
# CASCADING CONFIGURATOR API - Dynamic Option Filtering
# =============================================================================
# These functions support the new configurator flow where options are filtered
# dynamically based on previous selections, and tape is auto-selected based on
# the user's output choice.
#
# Flow:
# 1. User selects fixture template
# 2. get_led_packages_for_template -> LED Package options (from linked tapes)
# 3. User selects LED Package
# 4. get_environment_ratings_for_template -> Environment Rating options
# 5. User selects Environment Rating
# 6. get_ccts_for_template -> CCT options (filtered by LED Package + Environment)
# 7. User selects CCT
# 8. get_lens_appearances_for_template -> Lens Appearance options
# 9. User selects Lens Appearance
# 10. get_delivered_outputs_for_template -> Computed fixture output options
# 11. User selects Output -> auto_select_tape_for_configuration
# =============================================================================


@frappe.whitelist()
@template_scoped("ilL-Fixture-Template", "fixture_template_code")
@price_scoped
def get_led_packages_for_template(fixture_template_code: str) -> dict[str, Any]:
	"""
	Get available LED Package options based on tapes linked to the fixture template.

	This is Step 2 in the cascading configurator flow. Returns only LED Package
	codes that are present on at least one tape offering linked to the template.

	Args:
		fixture_template_code: Code of the fixture template

	Returns:
		dict: {
			"success": bool,
			"led_packages": [{"value": code, "label": label, "spectrum_type": type}],
			"error": str (if failed)
		}
	"""
	if not frappe.db.exists("ilL-Fixture-Template", fixture_template_code):
		return {"success": False, "led_packages": [], "error": f"Template '{fixture_template_code}' not found"}

	# Use get_cached_doc to bypass permission checks (portal users call this)
	template_doc = frappe.get_cached_doc("ilL-Fixture-Template", fixture_template_code)

	# Get all tape offerings linked to this template
	tape_offering_names = [
		row.tape_offering for row in allowed_tape_offering_rows(template_doc)
		if row.tape_offering
	]

	if not tape_offering_names:
		return {"success": True, "led_packages": [], "error": None}

	# Build tape offering filter - only add is_active filter if active records exist
	tape_filters = {"name": ["in", tape_offering_names]}
	active_count = frappe.db.count("ilL-Rel-Tape Offering", {"is_active": 1})
	if active_count > 0:
		tape_filters["is_active"] = 1

	# Get unique LED packages from those tape offerings
	led_packages_from_tapes = frappe.get_all(
		"ilL-Rel-Tape Offering",
		filters=tape_filters,
		fields=["led_package"],
		distinct=True,
		ignore_permissions=True,
	)

	led_package_codes = list({row.led_package for row in led_packages_from_tapes if row.led_package})

	if not led_package_codes:
		return {"success": True, "led_packages": [], "error": None}

	# Get LED package details
	led_packages = frappe.get_all(
		"ilL-Attribute-LED Package",
		filters={"name": ["in", led_package_codes]},
		fields=["name", "code", "spectrum_type"],
		ignore_permissions=True,
	)

	result = [
		{
			"value": pkg.name,
			"label": pkg.name,
			"code": pkg.code,
			"spectrum_type": pkg.spectrum_type,
		}
		for pkg in led_packages
	]

	return {"success": True, "led_packages": result, "error": None}


@frappe.whitelist()
@template_scoped("ilL-Fixture-Template", "fixture_template_code")
@price_scoped
def get_environment_ratings_for_template(fixture_template_code: str) -> dict[str, Any]:
	"""
	Get available Environment Rating options for a fixture template.

	This returns environment ratings from the template's allowed options.

	Args:
		fixture_template_code: Code of the fixture template

	Returns:
		dict: {
			"success": bool,
			"environment_ratings": [{"value": code, "label": label}],
			"error": str (if failed)
		}
	"""
	if not frappe.db.exists("ilL-Fixture-Template", fixture_template_code):
		return {"success": False, "environment_ratings": [], "error": f"Template '{fixture_template_code}' not found"}

	# Use get_cached_doc to bypass permission checks (portal users call this)
	template_doc = frappe.get_cached_doc("ilL-Fixture-Template", fixture_template_code)

	# Get environment ratings from allowed options
	env_ratings = []
	for row in template_doc.get("allowed_options", []):
		if row.option_type == "Environment Rating" and row.environment_rating and row.is_active:
			env_ratings.append(row.environment_rating)

	env_ratings = list(set(env_ratings))

	if not env_ratings:
		return {"success": True, "environment_ratings": [], "error": None}

	# Get environment rating details
	env_docs = frappe.get_all(
		"ilL-Attribute-Environment Rating",
		filters={"name": ["in", env_ratings]},
		fields=["name", "label", "code"],
		ignore_permissions=True,
	)

	result = [
		{
			"value": env.name,
			"label": env.label or env.name,
			"code": env.code,
		}
		for env in env_docs
	]

	return {"success": True, "environment_ratings": result, "error": None}


@frappe.whitelist()
@template_scoped("ilL-Fixture-Template", "fixture_template_code")
@price_scoped
def get_ccts_for_template(
	fixture_template_code: str,
	led_package_code: str = None,
	environment_rating_code: str = None,
) -> dict[str, Any]:
	"""
	Get available CCT options based on the LED Package's compatible CCTs child table
	and compatible tapes linked to the fixture template.

	Filtering strategy (in priority order):
	1. If an LED Package is selected AND it has a compatible_ccts child table populated,
	   use those CCTs as the primary source of truth.
	2. Intersect with CCTs available on tape offerings linked to the template
	   (filtered by LED package + environment rating) to ensure only orderable combos show.
	3. If the LED Package has no compatible_ccts rows, fall back to tape-offering-based
	   CCT discovery (original behaviour).

	Args:
		fixture_template_code: Code of the fixture template
		led_package_code: Selected LED Package (optional filter)
		environment_rating_code: Selected Environment Rating (optional filter)

	Returns:
		dict: {
			"success": bool,
			"ccts": [{"value": code, "label": label, "kelvin": int}],
			"error": str (if failed)
		}
	"""
	if not frappe.db.exists("ilL-Fixture-Template", fixture_template_code):
		return {"success": False, "ccts": [], "error": f"Template '{fixture_template_code}' not found"}

	# Use get_cached_doc to bypass permission checks (portal users call this)
	template_doc = frappe.get_cached_doc("ilL-Fixture-Template", fixture_template_code)

	# -------------------------------------------------------------------
	# Determine LED Package and whether it is multi-CCT (Tunable White, etc.)
	# -------------------------------------------------------------------
	# Multi-CCT spectrum types: the tape offering has one generic CCT but the
	# LED Package's compatible_ccts lists the individual CCTs users can choose.
	MULTI_CCT_SPECTRUM_TYPES = {"Tunable White", "Dim to Warm", "RGB+TW", "RGBTW", "RGB+W", "RGBW"}

	led_package_cct_codes = None  # None means "not specified / not populated"
	is_multi_cct_package = False
	resolved_led_package_code = led_package_code

	# If no LED package specified, try to infer from template's tape offerings
	if not resolved_led_package_code:
		led_pkgs_on_template = set()
		for row in allowed_tape_offering_rows(template_doc):
			if row.tape_offering:
				pkg = frappe.db.get_value("ilL-Rel-Tape Offering", row.tape_offering, "led_package")
				if pkg:
					led_pkgs_on_template.add(pkg)
		if len(led_pkgs_on_template) == 1:
			resolved_led_package_code = list(led_pkgs_on_template)[0]

	if resolved_led_package_code and frappe.db.exists("ilL-Attribute-LED Package", resolved_led_package_code):
		led_pkg_doc = frappe.get_cached_doc("ilL-Attribute-LED Package", resolved_led_package_code)
		spectrum_type = getattr(led_pkg_doc, "spectrum_type", "") or ""
		is_multi_cct_package = spectrum_type in MULTI_CCT_SPECTRUM_TYPES
		compatible_rows = led_pkg_doc.get("compatible_ccts", [])
		if compatible_rows:
			led_package_cct_codes = [row.cct for row in compatible_rows if row.cct]

	frappe.logger().info(
		f"get_ccts_for_template: resolved_led_package={resolved_led_package_code}, "
		f"is_multi_cct={is_multi_cct_package}, "
		f"compatible_cct_codes={led_package_cct_codes}"
	)

	# -------------------------------------------------------------------
	# For multi-CCT packages (Tunable White, etc.), trust the LED Package's
	# compatible_ccts list directly. The tape offerings carry a generic CCT
	# (e.g. "Tunable White") that won't intersect with individual CCTs.
	# -------------------------------------------------------------------
	if is_multi_cct_package and led_package_cct_codes:
		cct_codes = led_package_cct_codes
	else:
		# -------------------------------------------------------------------
		# Strategy 1: Use the LED Package's compatible_ccts child table
		# -------------------------------------------------------------------
		# (led_package_cct_codes already populated above)

		# -------------------------------------------------------------------
		# Strategy 2: Get CCTs from tape offerings on the template
		# -------------------------------------------------------------------
		# Get tape offerings linked to this template, filtering by environment rating if specified
		allowed_tape_rows = allowed_tape_offering_rows(template_doc)

		valid_tape_offering_names = []
		for row in allowed_tape_rows:
			if not row.tape_offering:
				continue
			if environment_rating_code and row.environment_rating and row.environment_rating != environment_rating_code:
				continue
			valid_tape_offering_names.append(row.tape_offering)

		tape_cct_codes = set()
		if valid_tape_offering_names:
			tape_filters = {"name": ["in", valid_tape_offering_names]}
			active_count = frappe.db.count("ilL-Rel-Tape Offering", {"is_active": 1})
			if active_count > 0:
				tape_filters["is_active"] = 1
			if led_package_code:
				tape_filters["led_package"] = led_package_code

			tape_offerings = frappe.get_all(
				"ilL-Rel-Tape Offering",
				filters=tape_filters,
				fields=["cct"],
				distinct=True,
				ignore_permissions=True,
			)
			tape_cct_codes = {row.cct for row in tape_offerings if row.cct}

		# -------------------------------------------------------------------
		# Combine: intersect LED-package CCTs with tape-offering CCTs
		# -------------------------------------------------------------------
		if led_package_cct_codes is not None:
			# LED Package has an explicit compatible_ccts list
			if tape_cct_codes:
				# Intersect: only show CCTs that are both on the LED Package AND on a tape offering
				cct_codes = [c for c in led_package_cct_codes if c in tape_cct_codes]
				if not cct_codes:
					# If intersection is empty, trust the LED Package list
					# (tape offerings may not be fully populated yet)
					cct_codes = led_package_cct_codes
			else:
				# No tape offering data – use LED Package list as-is
				cct_codes = led_package_cct_codes
		else:
			# LED Package has no compatible_ccts – use tape offerings only (original flow)
			cct_codes = list(tape_cct_codes)

	# -------------------------------------------------------------------
	# Fallback: if still empty, return all active CCTs
	# -------------------------------------------------------------------
	if not cct_codes:
		all_ccts = frappe.get_all(
			"ilL-Attribute-CCT",
			filters={"is_active": 1},
			fields=["name", "code", "label", "kelvin", "sort_order"],
			order_by="sort_order asc, kelvin asc",
			ignore_permissions=True,
		)
		if not all_ccts:
			all_ccts = frappe.get_all(
				"ilL-Attribute-CCT",
				fields=["name", "code", "label", "kelvin", "sort_order"],
				order_by="sort_order asc, kelvin asc",
				ignore_permissions=True,
			)
		fallback_result = [
			{
				"value": cct.name,
				"label": cct.label or cct.name,
				"code": cct.code,
				"kelvin": cct.kelvin,
			}
			for cct in all_ccts
		]
		return {"success": True, "ccts": fallback_result, "is_multi_cct": is_multi_cct_package, "error": None}

	# -------------------------------------------------------------------
	# Fetch CCT details
	# -------------------------------------------------------------------
	cct_filters = {"name": ["in", cct_codes]}
	# For multi-CCT packages, the LED Package's compatible_ccts is the
	# source of truth — skip the is_active filter so we don't accidentally
	# exclude CCTs that are valid for this package but haven't been marked
	# active (the active flag is mainly for static-white catalogue use).
	if not is_multi_cct_package:
		active_cct_count = frappe.db.count("ilL-Attribute-CCT", {"is_active": 1})
		if active_cct_count > 0:
			cct_filters["is_active"] = 1

	ccts = frappe.get_all(
		"ilL-Attribute-CCT",
		filters=cct_filters,
		fields=["name", "code", "label", "kelvin", "sort_order"],
		order_by="sort_order asc, kelvin asc",
		ignore_permissions=True,
	)

	frappe.logger().info(
		f"get_ccts_for_template: cct_codes={cct_codes}, "
		f"filters={cct_filters}, found={len(ccts)} CCTs"
	)

	result = [
		{
			"value": cct.name,
			"label": cct.label or cct.name,
			"code": cct.code,
			"kelvin": cct.kelvin,
		}
		for cct in ccts
	]

	return {"success": True, "ccts": result, "is_multi_cct": is_multi_cct_package, "error": None}


def _find_closest_fixture_output_level(delivered_lm_ft: float, fixture_output_levels: list) -> dict | None:
	"""
	Find the closest fixture-level output level from the ilL-Attribute-Output Level list.

	Args:
		delivered_lm_ft: The calculated delivered lumens per foot
		fixture_output_levels: List of dicts with 'name', 'value', 'sku_code', 'output_level_name'

	Returns:
		The closest matching output level dict, or None if list is empty
	"""
	if not fixture_output_levels:
		return None

	closest = None
	min_diff = float('inf')

	for level in fixture_output_levels:
		diff = abs(level["value"] - delivered_lm_ft)
		if diff < min_diff:
			min_diff = diff
			closest = level

	return closest


@frappe.whitelist()
@template_scoped("ilL-Fixture-Template", "fixture_template_code")
@price_scoped
def get_delivered_outputs_for_template(
	fixture_template_code: str,
	led_package_code: str,
	environment_rating_code: str,
	cct_code: str = None,
	lens_appearance_code: str = None,
) -> dict[str, Any]:
	"""
	Calculate and return available fixture output options (delivered lumens).

	This is the key function that computes the delivered output options based on:
	1. Compatible tapes (filtered by LED Package, Environment Rating, CCT)
	2. Lens transmission percentage
	3. Fixture-level output levels from ilL-Attribute-Output Level

	The delivered output = tape lumen output × lens transmission %, matched to closest
	fixture-level output from ilL-Attribute-Output Level (is_fixture_level=1).

	Args:
		fixture_template_code: Code of the fixture template
		led_package_code: Selected LED Package
		environment_rating_code: Selected Environment Rating
		cct_code: Selected CCT
		lens_appearance_code: Selected Lens Appearance

	Returns:
		dict: {
			"success": bool,
			"delivered_outputs": [
				{
					"value": int (delivered lm/ft matched to fixture output level),
					"label": str (e.g., "350 lm/ft"),
					"output_level": str (link to ilL-Attribute-Output Level),
					"output_level_name": str (display name),
					"sku_code": str,
					"tape_output_lm_ft": int,
					"transmission_pct": float,
					"matching_tape_count": int
				}
			],
			"compatible_tapes": [tape_offering_id, ...],
			"error": str (if failed)
		}
	"""
	try:
		if not frappe.db.exists("ilL-Fixture-Template", fixture_template_code):
			return {"success": False, "delivered_outputs": [], "compatible_tapes": [], "lens_transmission_pct": 100, "error": f"Template '{fixture_template_code}' not found"}

		template_doc = frappe.get_cached_doc("ilL-Fixture-Template", fixture_template_code)
		# Parallel tape strips multiply the light per foot of fixture.
		strip_count = tape_strips.strip_setup(template_doc)[0]

		# Fetch all fixture-level output levels upfront for matching
		fixture_output_levels = frappe.get_all(
			"ilL-Attribute-Output Level",
			filters={"is_fixture_level": 1},
			fields=["name", "value", "sku_code", "output_level_name"],
			order_by="value asc",
			ignore_permissions=True,
		)

		if not fixture_output_levels:
			return {"success": False, "delivered_outputs": [], "compatible_tapes": [], "lens_transmission_pct": 100, "error": "No fixture-level output levels defined in ilL-Attribute-Output Level"}

		# Get lens transmission as decimal (stored as 0.56 = 56%)
		lens_transmission_decimal = 1.0  # Default to 100% if not specified
		if lens_appearance_code and frappe.db.exists("ilL-Attribute-Lens Appearance", lens_appearance_code):
			lens_doc = frappe.get_cached_doc("ilL-Attribute-Lens Appearance", lens_appearance_code)
			if lens_doc.transmission:
				# Stored as a fraction (0.56); a percent (56) is accepted too
				lens_transmission_decimal = transmission_fraction(lens_doc.transmission)

		# Get tape offerings linked to this template, filtering by environment rating
		allowed_tape_rows = allowed_tape_offering_rows(template_doc)

		# Build list of valid tape offering names considering constraints
		valid_tape_offering_names = []
		for row in allowed_tape_rows:
			if not row.tape_offering:
				continue
			# If the row has an environment_rating constraint, it must match
			if environment_rating_code and row.environment_rating and row.environment_rating != environment_rating_code:
				continue
			# If the row has a lens_appearance constraint, it must match
			if lens_appearance_code and row.lens_appearance and row.lens_appearance != lens_appearance_code:
				continue
			valid_tape_offering_names.append(row.tape_offering)

		if not valid_tape_offering_names:
			return {"success": True, "delivered_outputs": [], "compatible_tapes": [], "lens_transmission_pct": lens_transmission_decimal * 100, "error": None}

		# -------------------------------------------------------------------
		# Check if this is a multi-CCT LED package (Tunable White, etc.)
		# For multi-CCT packages, the tape offering's CCT *may* store a generic
		# value (e.g. "Tunable White") that won't match the user-selected
		# individual CCT (e.g. "3000K"). However, some multi-CCT families
		# (e.g. Dim to Warm) still expose distinct tape offerings per individual
		# CCT (1830K, 2230K, ...). Always filter by the selected CCT first and
		# only fall back to skipping it when that yields no results.
		# -------------------------------------------------------------------
		MULTI_CCT_SPECTRUM_TYPES = {"Tunable White", "Dim to Warm", "RGB+TW", "RGBTW", "RGB+W", "RGBW"}
		is_multi_cct = False
		if led_package_code and frappe.db.exists("ilL-Attribute-LED Package", led_package_code):
			spectrum_type = frappe.db.get_value("ilL-Attribute-LED Package", led_package_code, "spectrum_type") or ""
			is_multi_cct = spectrum_type in MULTI_CCT_SPECTRUM_TYPES

		# Build tape offering filter for exact matches - only add is_active if active records exist
		tape_filters = {
			"name": ["in", valid_tape_offering_names],
			"led_package": led_package_code,
		}
		# Always filter by the user-selected CCT when provided so outputs reflect
		# the exact CCT choice (e.g. 1830K vs 2230K) even for multi-CCT packages.
		if cct_code:
			tape_filters["cct"] = cct_code
		active_count = frappe.db.count("ilL-Rel-Tape Offering", {"is_active": 1})
		if active_count > 0:
			tape_filters["is_active"] = 1

		# Get matching tape offerings with their output levels
		tape_offerings = frappe.get_all(
			"ilL-Rel-Tape Offering",
			filters=tape_filters,
			fields=["name", "output_level", "tape_spec"],
			ignore_permissions=True,
		)

		# Fallback: multi-CCT packages whose tape offerings carry a generic CCT
		# (e.g. "Tunable White") won't match an individual CCT code. Retry without
		# the CCT filter only when the CCT-filtered query returned nothing.
		if not tape_offerings and is_multi_cct and cct_code:
			tape_filters.pop("cct", None)
			tape_offerings = frappe.get_all(
				"ilL-Rel-Tape Offering",
				filters=tape_filters,
				fields=["name", "output_level", "tape_spec"],
				ignore_permissions=True,
			)

		if not tape_offerings:
			return {"success": True, "delivered_outputs": [], "compatible_tapes": [], "lens_transmission_pct": lens_transmission_decimal * 100, "error": None}

		# Get output level values (lm/ft) for each tape
		output_level_names = list({t.output_level for t in tape_offerings if t.output_level})

		output_level_values = {}
		if output_level_names:
			output_levels = frappe.get_all(
				"ilL-Attribute-Output Level",
				filters={"name": ["in", output_level_names]},
				fields=["name", "value", "sku_code"],
				ignore_permissions=True,
			)
			output_level_values = {ol.name: {"value": ol.value, "sku_code": ol.sku_code} for ol in output_levels}

		# Calculate delivered outputs
		# Map: output_level_name -> {output_level_link, value, sku_code, tape_output, transmission, matching_tapes}
		delivered_output_map: dict[str, dict] = {}
		compatible_tapes = []

		for tape in tape_offerings:
			if not tape.output_level or tape.output_level not in output_level_values:
				continue

			tape_output_lm_ft = output_level_values[tape.output_level]["value"]
			# Calculate delivered lumens: tape output x transmission (decimal) x strips
			delivered_lm_ft = tape_output_lm_ft * lens_transmission_decimal
			if strip_count > 1:
				delivered_lm_ft *= strip_count

			# Find closest fixture-level output level instead of rounding to 50
			closest_level = _find_closest_fixture_output_level(delivered_lm_ft, fixture_output_levels)
			if not closest_level:
				continue

			output_level_key = closest_level["name"]

			if output_level_key not in delivered_output_map:
				delivered_output_map[output_level_key] = {
					"output_level": closest_level["name"],
					"output_level_name": closest_level["output_level_name"],
					"value": closest_level["value"],
					"sku_code": closest_level["sku_code"],
					"tape_output_lm_ft": tape_output_lm_ft,
					"transmission_pct": lens_transmission_decimal * 100,  # Convert to percentage for display
					"matching_tapes": [],
				}
			delivered_output_map[output_level_key]["matching_tapes"].append(
				{"name": tape.name, "output_value_lm_ft": tape_output_lm_ft}
			)
			compatible_tapes.append(tape.name)

		# The tape that builds each level is the one whose delivered output is closest
		# to it (see tape_selection); report that tape's output.
		for data in delivered_output_map.values():
			chosen = closest_tape(data["matching_tapes"], data["value"], lens_transmission_decimal, strips=strip_count)
			data["tape_output_lm_ft"] = chosen["output_value_lm_ft"]

		# Build result sorted by output value
		delivered_outputs = []
		for output_level_key in sorted(delivered_output_map.keys(), key=lambda k: delivered_output_map[k]["value"]):
			data = delivered_output_map[output_level_key]
			delivered_outputs.append({
				"value": data["value"],
				"label": f"{data['value']} lm/ft",
				"output_level": data["output_level"],
				"output_level_name": data["output_level_name"],
				"sku_code": data["sku_code"],
				"tape_output_lm_ft": data["tape_output_lm_ft"],
				"transmission_pct": data["transmission_pct"],
				"matching_tape_count": len(data["matching_tapes"]),
			})

		# Fallback: If no delivered outputs from tape offerings, use all fixture-level output levels
		if not delivered_outputs:
			for ol in fixture_output_levels:
				delivered_outputs.append({
					"value": ol["value"],
					"label": f"{ol['value']} lm/ft",
					"output_level": ol["name"],
					"output_level_name": ol["output_level_name"],
					"sku_code": ol["sku_code"],
					"tape_output_lm_ft": ol["value"],
					"transmission_pct": lens_transmission_decimal * 100,  # Convert to percentage for display
					"matching_tape_count": 0,  # No specific tape match
				})

		return {
			"success": True,
			"delivered_outputs": delivered_outputs,
			"compatible_tapes": list(set(compatible_tapes)),
			"lens_transmission_pct": lens_transmission_decimal * 100,  # Convert to percentage for display
			"error": None,
		}
	except Exception as e:
		frappe.log_error(f"get_delivered_outputs_for_template error: {str(e)}", "Configurator Error")
		return {
			"success": False,
			"delivered_outputs": [],
			"compatible_tapes": [],
			"lens_transmission_pct": 100,
			"error": str(e),
		}


@frappe.whitelist()
@template_scoped("ilL-Fixture-Template", "fixture_template_code")
@price_scoped
def auto_select_tape_for_configuration(
	fixture_template_code: str,
	led_package_code: str,
	environment_rating_code: str,
	cct_code: str = None,
	lens_appearance_code: str = None,
	delivered_output_value: int | str | None = None,
) -> dict[str, Any]:
	"""
	Automatically select the tape offering based on the user's configuration choices.

	This is the final step that narrows down to a single tape based on:
	- LED Package, Environment Rating, CCT (exact match)
	- Lens appearance (for constraint checking)
	- Delivered output (matched to closest fixture-level output from ilL-Attribute-Output Level)

	Args:
		fixture_template_code: Code of the fixture template
		led_package_code: Selected LED Package
		environment_rating_code: Selected Environment Rating
		cct_code: Selected CCT
		lens_appearance_code: Selected Lens Appearance
		delivered_output_value: User's selected delivered output value (from fixture output level)

	Returns:
		dict: {
			"success": bool,
			"tape_offering_id": str or None,
			"tape_details": {
				"output_level": str,
				"output_value_lm_ft": int,
				"fixture_output_level": str (link to ilL-Attribute-Output Level),
				"tape_spec": str,
				"cri": str,
				"sdcm": str
			} or None,
			"error": str (if failed or ambiguous)
		}
	"""
	try:
		delivered_output_value = int(delivered_output_value)
	except (ValueError, TypeError):
		return {"success": False, "tape_offering_id": None, "tape_details": None, "error": "Invalid delivered output value"}

	if not frappe.db.exists("ilL-Fixture-Template", fixture_template_code):
		return {"success": False, "tape_offering_id": None, "tape_details": None, "error": f"Template '{fixture_template_code}' not found"}

	template_doc = frappe.get_cached_doc("ilL-Fixture-Template", fixture_template_code)
	refusal = pre_assembled_refusal(template_doc)
	if refusal:
		return {"success": False, "tape_offering_id": None, "tape_details": None, "error": refusal}
	# Parallel tape strips multiply the light per foot of fixture.
	strip_count = tape_strips.strip_setup(template_doc)[0]

	# Fetch all fixture-level output levels for matching
	fixture_output_levels = frappe.get_all(
		"ilL-Attribute-Output Level",
		filters={"is_fixture_level": 1},
		fields=["name", "value", "sku_code", "output_level_name"],
		order_by="value asc",
		ignore_permissions=True,
	)

	if not fixture_output_levels:
		return {"success": False, "tape_offering_id": None, "tape_details": None, "error": "No fixture-level output levels defined"}

	# Get lens transmission as decimal (stored as 0.56 = 56%)
	lens_transmission_decimal = 1.0  # Default to 100% if not specified
	if lens_appearance_code and frappe.db.exists("ilL-Attribute-Lens Appearance", lens_appearance_code):
		lens_doc = frappe.get_cached_doc("ilL-Attribute-Lens Appearance", lens_appearance_code)
		if lens_doc.transmission:
			# Stored as a fraction (0.56); a percent (56) is accepted too
			lens_transmission_decimal = transmission_fraction(lens_doc.transmission)

	# Get valid tape offering names from template (with constraint filtering)
	allowed_tape_rows = allowed_tape_offering_rows(template_doc)
	valid_tape_offering_names = []

	for row in allowed_tape_rows:
		if not row.tape_offering:
			continue
		if environment_rating_code and row.environment_rating and row.environment_rating != environment_rating_code:
			continue
		if lens_appearance_code and row.lens_appearance and row.lens_appearance != lens_appearance_code:
			continue
		valid_tape_offering_names.append(row.tape_offering)

	if not valid_tape_offering_names:
		return {"success": False, "tape_offering_id": None, "tape_details": None, "error": "No compatible tapes found"}

	# -------------------------------------------------------------------
	# Check if this is a multi-CCT LED package (Tunable White, etc.)
	# For multi-CCT packages, the tape offering's CCT field *may* store a generic
	# value (e.g. "Tunable White") that won't match the user-selected individual
	# CCT (e.g. "3000K"). However, some multi-CCT families (e.g. Dim to Warm)
	# still expose distinct tape offerings per individual CCT (1830K, 2230K, ...).
	# So we always try to filter by the selected CCT first, and only fall back to
	# skipping the CCT filter when that yields no results.
	# -------------------------------------------------------------------
	MULTI_CCT_SPECTRUM_TYPES = {"Tunable White", "Dim to Warm", "RGB+TW", "RGBTW", "RGB+W", "RGBW"}
	is_multi_cct = False
	if led_package_code and frappe.db.exists("ilL-Attribute-LED Package", led_package_code):
		spectrum_type = frappe.db.get_value("ilL-Attribute-LED Package", led_package_code, "spectrum_type") or ""
		is_multi_cct = spectrum_type in MULTI_CCT_SPECTRUM_TYPES

	# Get matching tape offerings - only add is_active if active records exist
	tape_filters = {
		"name": ["in", valid_tape_offering_names],
		"led_package": led_package_code,
	}
	# Always filter by the user-selected CCT when provided so we honour the exact
	# CCT choice (e.g. 1830K vs 2230K) even for multi-CCT packages.
	if cct_code:
		tape_filters["cct"] = cct_code
	active_count = frappe.db.count("ilL-Rel-Tape Offering", {"is_active": 1})
	if active_count > 0:
		tape_filters["is_active"] = 1

	tape_offerings = frappe.get_all(
		"ilL-Rel-Tape Offering",
		filters=tape_filters,
		fields=["name", "output_level", "tape_spec", "cri", "sdcm"],
		ignore_permissions=True,
	)

	# Fallback: multi-CCT packages whose tape offerings carry a generic CCT
	# (e.g. "Tunable White") won't match an individual CCT code. Retry without
	# the CCT filter only when the CCT-filtered query returned nothing.
	if not tape_offerings and is_multi_cct and cct_code:
		tape_filters.pop("cct", None)
		tape_offerings = frappe.get_all(
			"ilL-Rel-Tape Offering",
			filters=tape_filters,
			fields=["name", "output_level", "tape_spec", "cri", "sdcm"],
			ignore_permissions=True,
		)

	if not tape_offerings:
		return {"success": False, "tape_offering_id": None, "tape_details": None, "error": "No matching tapes found for selection"}

	# Get output level values
	output_level_names = list({t.output_level for t in tape_offerings if t.output_level})
	output_level_values = {}
	if output_level_names:
		output_levels = frappe.get_all(
			"ilL-Attribute-Output Level",
			filters={"name": ["in", output_level_names]},
			fields=["name", "value", "sku_code"],
			ignore_permissions=True,
		)
		output_level_values = {ol.name: {"value": ol.value, "sku_code": ol.sku_code} for ol in output_levels}

	# Find the tape(s) that match the delivered output
	matching_tapes = []

	for tape in tape_offerings:
		if not tape.output_level or tape.output_level not in output_level_values:
			continue

		tape_output_lm_ft = output_level_values[tape.output_level]["value"]
		# Calculate delivered lumens: tape output × transmission (decimal) × strips
		delivered_lm_ft = tape_output_lm_ft * lens_transmission_decimal
		if strip_count > 1:
			delivered_lm_ft *= strip_count

		# Find closest fixture-level output level instead of rounding to 50
		closest_level = _find_closest_fixture_output_level(delivered_lm_ft, fixture_output_levels)
		if not closest_level:
			continue

		# Match if the closest level's value equals the selected delivered output
		if closest_level["value"] == delivered_output_value:
			matching_tapes.append({
				"tape_offering_id": tape.name,
				"output_level": tape.output_level,
				"output_value_lm_ft": tape_output_lm_ft,
				"fixture_output_level": closest_level["name"],
				"fixture_output_level_name": closest_level["output_level_name"],
				"tape_spec": tape.tape_spec,
				"cri": tape.cri,
				"sdcm": tape.sdcm,
			})

	if not matching_tapes:
		return {"success": False, "tape_offering_id": None, "tape_details": None, "error": "No tape matches the selected output"}

	if len(matching_tapes) > 1:
		# Multiple tapes round to this level: use the one whose delivered output is
		# closest to it (owner decision 2026-09-29; matches the published spec sheets).
		selected = closest_tape(matching_tapes, delivered_output_value, lens_transmission_decimal, strips=strip_count)
		return {
			"success": True,
			"tape_offering_id": selected["tape_offering_id"],
			"tape_details": {
				"output_level": selected["output_level"],
				"output_value_lm_ft": selected["output_value_lm_ft"],
				"fixture_output_level": selected["fixture_output_level"],
				"fixture_output_level_name": selected["fixture_output_level_name"],
				"tape_spec": selected["tape_spec"],
				"cri": selected["cri"],
				"sdcm": selected["sdcm"],
			},
			"warning": f"Multiple tapes match ({len(matching_tapes)}). Selected the tape whose delivered output is closest ({selected['output_value_lm_ft']} lm/ft).",
			"error": None,
		}

	# Single match - perfect!
	selected = matching_tapes[0]
	return {
		"success": True,
		"tape_offering_id": selected["tape_offering_id"],
		"tape_details": {
			"output_level": selected["output_level"],
			"output_value_lm_ft": selected["output_value_lm_ft"],
			"fixture_output_level": selected["fixture_output_level"],
			"fixture_output_level_name": selected["fixture_output_level_name"],
			"tape_spec": selected["tape_spec"],
			"cri": selected["cri"],
			"sdcm": selected["sdcm"],
		},
		"error": None,
	}


@frappe.whitelist()
@template_scoped("ilL-Fixture-Template", "fixture_template_code")
@price_scoped
def get_cascading_options_for_template(
	fixture_template_code: str,
	led_package_code: str = None,
	environment_rating_code: str = None,
	cct_code: str = None,
	lens_appearance_code: str = None,
) -> dict[str, Any]:
	"""
	Get all available options for the cascading configurator in one call.

	This is a convenience function that returns all option lists filtered by
	the current selections. Use this for progressive disclosure UI patterns.

	Args:
		fixture_template_code: Code of the fixture template
		led_package_code: Selected LED Package (optional)
		environment_rating_code: Selected Environment Rating (optional)
		cct_code: Selected CCT (optional)
		lens_appearance_code: Selected Lens Appearance (optional)

	Returns:
		dict: {
			"success": bool,
			"options": {
				"led_packages": [...],
				"environment_ratings": [...],
				"ccts": [...],
				"lens_appearances": [...],
				"mountings": [...],
				"finishes": [...],
				"delivered_outputs": [...] (only if all required selections made)
			},
			"selected_tape": str or None (if output determines a single tape),
			"error": str (if failed)
		}
	"""
	if not frappe.db.exists("ilL-Fixture-Template", fixture_template_code):
		return {"success": False, "options": {}, "error": f"Template '{fixture_template_code}' not found"}

	# Use get_cached_doc to bypass permission checks (portal users call this)
	template_doc = frappe.get_cached_doc("ilL-Fixture-Template", fixture_template_code)
	refusal = pre_assembled_refusal(template_doc)
	if refusal:
		return {"success": False, "options": {}, "error": refusal}

	options = {
		"led_packages": [],
		"environment_ratings": [],
		"ccts": [],
		"lens_appearances": [],
		"mountings": [],
		"finishes": [],
		"endcap_colors": [],
		"finish_endcap_color_map": {},
		"power_feed_type": [],
		"delivered_outputs": [],
	}

	# Get LED packages
	led_pkg_result = get_led_packages_for_template(fixture_template_code)
	if led_pkg_result.get("success"):
		options["led_packages"] = led_pkg_result.get("led_packages", [])

	# Fallback: If no LED packages from tape offerings, get all active ones
	if not options["led_packages"]:
		all_led_pkgs = frappe.get_all(
			"ilL-Attribute-LED Package",
			filters={"is_active": 1} if frappe.db.has_column("ilL-Attribute-LED Package", "is_active") else {},
			fields=["name", "code", "spectrum_type"],
			ignore_permissions=True,
		)
		options["led_packages"] = [
			{
				"value": pkg.name,
				"label": pkg.name,
				"code": pkg.code,
				"spectrum_type": pkg.spectrum_type,
			}
			for pkg in all_led_pkgs
		]

	# Get environment ratings
	env_result = get_environment_ratings_for_template(fixture_template_code)
	if env_result.get("success"):
		options["environment_ratings"] = env_result.get("environment_ratings", [])

	# Fallback: If no environment ratings from allowed options, get all active ones
	if not options["environment_ratings"]:
		all_env_ratings = frappe.get_all(
			"ilL-Attribute-Environment Rating",
			filters={"is_active": 1} if frappe.db.has_column("ilL-Attribute-Environment Rating", "is_active") else {},
			fields=["name", "label", "code"],
			ignore_permissions=True,
		)
		options["environment_ratings"] = [
			{
				"value": env.name,
				"label": env.label or env.name,
				"code": env.code,
			}
			for env in all_env_ratings
		]

	# Get CCTs (filtered by LED package and environment rating if provided)
	# Determine which LED package to pass. If not explicitly provided,
	# infer from the template so the CCT call knows about multi-CCT packages.
	resolved_pkg_for_cct = led_package_code
	if not resolved_pkg_for_cct and options["led_packages"] and len(options["led_packages"]) == 1:
		resolved_pkg_for_cct = options["led_packages"][0]["value"]

	cct_result = get_ccts_for_template(
		fixture_template_code,
		led_package_code=resolved_pkg_for_cct,
		environment_rating_code=environment_rating_code,
	)
	is_multi_cct = cct_result.get("is_multi_cct", False)
	if cct_result.get("success"):
		options["ccts"] = cct_result.get("ccts", [])

	# Fallback: If no CCTs from get_ccts_for_template, try to get CCTs
	# from the LED Package's compatible_ccts directly (handles multi-CCT
	# packages whose CCTs may not be marked is_active).
	if not options["ccts"] and resolved_pkg_for_cct:
		try:
			pkg_doc = frappe.get_cached_doc("ilL-Attribute-LED Package", resolved_pkg_for_cct)
			compat_rows = pkg_doc.get("compatible_ccts", [])
			if compat_rows:
				compat_cct_names = [r.cct for r in compat_rows if r.cct]
				if compat_cct_names:
					# Fetch without is_active filter – these are explicitly listed on the package
					compat_ccts = frappe.get_all(
						"ilL-Attribute-CCT",
						filters={"name": ["in", compat_cct_names]},
						fields=["name", "code", "label", "kelvin", "sort_order"],
						order_by="sort_order asc, kelvin asc",
						ignore_permissions=True,
					)
					if compat_ccts:
						options["ccts"] = [
							{
								"value": cct.name,
								"label": cct.label or cct.name,
								"code": cct.code,
								"kelvin": cct.kelvin,
							}
							for cct in compat_ccts
						]
						is_multi_cct = True
		except Exception:
			pass

	# Final fallback: only for non-multi-CCT packages, get all active CCTs.
	# For multi-CCT packages we deliberately leave ccts empty rather than
	# showing static-white CCTs that don't apply.
	if not options["ccts"] and not is_multi_cct:
		# First try with is_active filter
		all_ccts = frappe.get_all(
			"ilL-Attribute-CCT",
			filters={"is_active": 1},
			fields=["name", "code", "label", "kelvin", "sort_order"],
			order_by="sort_order asc, kelvin asc",
			ignore_permissions=True,
		)
		# If no active CCTs, get all CCTs (is_active may not be set)
		if not all_ccts:
			all_ccts = frappe.get_all(
				"ilL-Attribute-CCT",
				fields=["name", "code", "label", "kelvin", "sort_order"],
				order_by="sort_order asc, kelvin asc",
				ignore_permissions=True,
			)
		options["ccts"] = [
			{
				"value": cct.name,
				"label": cct.label or cct.name,
				"code": cct.code,
				"kelvin": cct.kelvin,
			}
			for cct in all_ccts
		]

	# Get lens appearances from allowed options
	for row in template_doc.get("allowed_options", []):
		if row.option_type == "Lens Appearance" and row.lens_appearance and row.is_active:
			lens_doc = frappe.get_cached_doc("ilL-Attribute-Lens Appearance", row.lens_appearance)
			options["lens_appearances"].append({
				"value": row.lens_appearance,
				"label": row.lens_appearance,
				"code": lens_doc.code if lens_doc else "",
				"transmission": lens_doc.transmission if lens_doc else 100,
			})

	# Deduplicate lens appearances
	seen_lenses = set()
	unique_lenses = []
	for lens in options["lens_appearances"]:
		if lens["value"] not in seen_lenses:
			seen_lenses.add(lens["value"])
			unique_lenses.append(lens)
	options["lens_appearances"] = unique_lenses

	# Fallback: If no lens appearances from allowed options, get all active ones
	if not options["lens_appearances"]:
		all_lenses = frappe.get_all(
			"ilL-Attribute-Lens Appearance",
			filters={"is_active": 1} if frappe.db.has_column("ilL-Attribute-Lens Appearance", "is_active") else {},
			fields=["name", "code", "transmission"],
			ignore_permissions=True,
		)
		options["lens_appearances"] = [
			{
				"value": lens.name,
				"label": lens.name,
				"code": lens.code,
				"transmission": lens.transmission if lens.transmission else 100,
			}
			for lens in all_lenses
		]

	# Get mountings from allowed options
	for row in template_doc.get("allowed_options", []):
		if row.option_type == "Mounting Method" and row.mounting_method and row.is_active:
			options["mountings"].append({
				"value": row.mounting_method,
				"label": row.mounting_method,
			})

	# Deduplicate mountings
	seen_mountings = set()
	unique_mountings = []
	for m in options["mountings"]:
		if m["value"] not in seen_mountings:
			seen_mountings.add(m["value"])
			unique_mountings.append(m)
	options["mountings"] = unique_mountings

	# Fallback: If no mountings from allowed options, get all active ones
	if not options["mountings"]:
		all_mountings = frappe.get_all(
			"ilL-Attribute-Mounting Method",
			filters={"is_active": 1} if frappe.db.has_column("ilL-Attribute-Mounting Method", "is_active") else {},
			fields=["name", "code"],
			ignore_permissions=True,
		)
		options["mountings"] = [
			{
				"value": m.name,
				"label": m.name,
			}
			for m in all_mountings
		]

	# Get finishes from allowed options
	for row in template_doc.get("allowed_options", []):
		if row.option_type == "Finish" and row.finish and row.is_active:
			options["finishes"].append({
				"value": row.finish,
				"label": row.finish,
			})

	# Deduplicate finishes
	seen_finishes = set()
	unique_finishes = []
	for f in options["finishes"]:
		if f["value"] not in seen_finishes:
			seen_finishes.add(f["value"])
			unique_finishes.append(f)
	options["finishes"] = unique_finishes

	# Fallback: If no finishes from allowed options, get all active ones
	if not options["finishes"]:
		all_finishes = frappe.get_all(
			"ilL-Attribute-Finish",
			filters={"is_active": 1} if frappe.db.has_column("ilL-Attribute-Finish", "is_active") else {},
			fields=["name", "code", "finish_name"],
			ignore_permissions=True,
		)
		options["finishes"] = [
			{
				"value": f.name,
				"label": f.finish_name or f.name,
			}
			for f in all_finishes
		]

	# Get endcap colors - fetch all active ones (kept for backward compatibility)
	endcap_colors = frappe.get_all(
		"ilL-Attribute-Endcap Color",
		filters={"is_active": 1},
		fields=["code", "display_name", "sort_order"],
		order_by="sort_order asc, code asc",
		ignore_permissions=True,
	)
	for color in endcap_colors:
		options["endcap_colors"].append({
			"value": color.code,
			"label": color.display_name or color.code,
		})

	# Build finish → endcap color mapping from ilL-Rel-Finish Endcap Color
	finish_endcap_mappings = frappe.get_all(
		"ilL-Rel-Finish Endcap Color",
		filters={"is_active": 1},
		fields=["finish", "endcap_color", "is_default"],
		order_by="is_default DESC, modified DESC",
		ignore_permissions=True,
	)
	for mapping in finish_endcap_mappings:
		if mapping.finish not in options["finish_endcap_color_map"]:
			# Get the endcap color code
			ec_code = frappe.db.get_value("ilL-Attribute-Endcap Color", mapping.endcap_color, "code")
			ec_display = frappe.db.get_value("ilL-Attribute-Endcap Color", mapping.endcap_color, "display_name")
			options["finish_endcap_color_map"][mapping.finish] = {
				"endcap_color": mapping.endcap_color,
				"endcap_color_code": ec_code or mapping.endcap_color,
				"endcap_color_label": ec_display or ec_code or mapping.endcap_color,
			}

	# Get power feed types from allowed options
	for row in template_doc.get("allowed_options", []):
		if row.option_type == "Power Feed Type" and row.power_feed_type and row.is_active:
			options["power_feed_type"].append({
				"value": row.power_feed_type,
				"label": row.power_feed_type,
			})

	# Deduplicate power feed types
	seen_pft = set()
	unique_pft = []
	for p in options["power_feed_type"]:
		if p["value"] not in seen_pft:
			seen_pft.add(p["value"])
			unique_pft.append(p)
	options["power_feed_type"] = unique_pft

	# Fallback: If no power feed types from allowed options, get all active ones
	if not options["power_feed_type"]:
		all_pft = frappe.get_all(
			"ilL-Attribute-Power Feed Type",
			filters={"is_active": 1} if frappe.db.has_column("ilL-Attribute-Power Feed Type", "is_active") else {},
			fields=["name", "code"],
			ignore_permissions=True,
		)
		options["power_feed_type"] = [
			{
				"value": pft.name,
				"label": pft.name,
			}
			for pft in all_pft
		]

	# Get feed direction options
	if frappe.db.exists("DocType", "ilL-Attribute-Feed-Direction"):
		feed_dirs = frappe.get_all(
			"ilL-Attribute-Feed-Direction",
			filters={"is_active": 1},
			fields=["direction_name as name", "code"],
			order_by="direction_name",
			ignore_permissions=True,
		)
		options["feed_directions"] = [
			{"value": d.name, "label": d.name, "code": d.code}
			for d in feed_dirs
		]
	else:
		options["feed_directions"] = [
			{"value": "End", "label": "End", "code": "E"},
			{"value": "Back", "label": "Back", "code": "B"},
			{"value": "Left", "label": "Left", "code": "L"},
			{"value": "Right", "label": "Right", "code": "R"},
		]

	# Get delivered outputs (only if all required selections are made)
	if led_package_code and environment_rating_code and cct_code and lens_appearance_code:
		output_result = get_delivered_outputs_for_template(
			fixture_template_code,
			led_package_code,
			environment_rating_code,
			cct_code,
			lens_appearance_code,
		)
		if output_result.get("success"):
			options["delivered_outputs"] = output_result.get("delivered_outputs", [])

	return {"success": True, "options": options, "error": None}
