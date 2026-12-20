"""Pure family previews composed into one independent-member engineering build."""

import json

import frappe

from illumenate_lighting.illumenate_lighting.api.configuration_contract import (
	TAPE_NEON_CATEGORIES,
	canonical_json,
	fingerprint,
	finite_number,
)
from illumenate_lighting.illumenate_lighting.api.group_contract import (
	ENGINE_VERSION,
	TEMPLATE_TYPES,
	merge_components,
	normalize,
)
from illumenate_lighting.illumenate_lighting.api.power_planner import MAX_CIRCUITS, plan_batched, plan_power
from illumenate_lighting.illumenate_lighting.portal.configurator_access import price_scoped


def engineering(value):
	"""Remove commercial calculation fields recursively from manufacturing identity."""
	if isinstance(value, dict):
		return {
			k: engineering(v)
			for k, v in value.items()
			if not any(part in k.lower() for part in ("price", "pricing", "msrp", "cost"))
		}
	if isinstance(value, list):
		return [engineering(v) for v in value]
	return value


def member_payload(request, geometry, *, standalone=False):
	"""Engine payload for one run of a normalized group request.

	``standalone`` prepares the run to be saved as its own configured build: a
	Sheet keeps feeds sized by the group's supplies but leaves the supplies out of
	its materials, because the group supplies them once.
	"""
	from illumenate_lighting.illumenate_lighting.portal.configuration import normalized_payload

	family, template = request["family"], request["template"]
	selection = {**request["shared"], **geometry, **request["power"], "include_power_supply": False}
	if family == "Linear Fixture":
		selection["fixture_template_code"] = template
	elif family == "LED Sheet":
		selection["template"] = template
		# Derive Sheet feed size from the filtered eligible drivers when group power is included.
		selection["include_power_supply"] = request["power"]["include_power_supply"]
		if standalone and selection["include_power_supply"]:
			selection["power_supply_separate"] = True
	return normalized_payload(
		family, selection, product_slug=template, template=template, segments=geometry.get("segments")
	)


def _preview_member(request, geometry):
	from illumenate_lighting.illumenate_lighting.api.configured_product_builder import _dispatch_calculate

	family, template = request["family"], request["template"]
	payload = member_payload(request, geometry)
	result = _dispatch_calculate(
		family,
		payload,
		parent_configured_fixture=None,
		parent_configured_tape_neon=None,
		tape_neon_template=template,
	)
	if not result.get("is_valid"):
		messages = "; ".join(
			m.get("text", "") for m in result.get("messages", []) if m.get("severity") == "error"
		)
		raise ValueError(result.get("error") or messages or "A group member could not be calculated")
	if family == "Linear Fixture":
		build = result["build_snapshot"]
		pricing_inputs = result["pricing_inputs"]
		unit_msrp = result["pricing"]["msrp_unit"]
		offering = frappe.get_doc("ilL-Rel-Tape Offering", payload["tape_offering_id"])
		spec = frappe.get_doc("ilL-Spec-LED Tape", offering.tape_spec)
	elif family == "LED Sheet":
		build = json.loads(result["build_snapshot_json"])
		pricing_inputs = {"sheet_template": template}
		unit_msrp = result["total_msrp"] - result["pricing"].get("power_supplies_msrp", 0)
		# Keep physical Sheet feeds/leaders, then allocate supplies once at the parent.
		build["include_power_supply"] = False
		build["components"] = [r for r in build["components"] if r.get("role") != "power"]
		build["power_plan"] = {
			"status": "excluded",
			"drivers": [],
			"allocations": [],
			"requirements": build["power_plan"]["requirements"],
		}
		for feed in build["groups"]:
			for key in (
				"compatible_driver",
				"driver_spec",
				"driver_max_wattage",
				"supply_number",
				"output_number",
			):
				feed.pop(key, None)
		spec = frappe.get_doc("ilL-Spec-LED-Sheet", result["spec"])
	else:
		build = result["build_snapshot"]
		pricing_inputs = {"tape_neon_template": template, "product_category": family}
		unit_msrp = result["computed"]["total_price_msrp"]
		spec = frappe.get_doc("ilL-Spec-LED Tape", result["resolved_items"]["tape_spec"])
	from illumenate_lighting.illumenate_lighting.api.supply_protocol import supply_output_protocol

	voltage, protocol = spec.get("input_voltage"), spec.get("input_protocol")
	if not voltage:
		raise ValueError("Member light engines require an approved voltage and output protocol")
	if not protocol and family != "LED Sheet":
		# A Sheet panel with no declared protocol is matched to supplies on voltage alone, exactly
		# as a single coverage area is (led_sheet_bundle._drivers); other families must declare it.
		raise ValueError("Member light engines require an approved voltage and output protocol")
	build = engineering(build)
	if family == "LED Sheet":
		circuits = [{"run_key": str(g["group_number"]), "watts": g["group_watts"]} for g in build["groups"]]
	else:
		circuits = [
			{"run_key": str(i + 1), "watts": run["run_watts"]}
			for i, run in enumerate(build["computed"]["runs"])
		]
	member = {
		"build": build,
		"pricing_inputs": pricing_inputs,
		"circuits": circuits,
		"voltage": voltage,
		"output_protocol": protocol,
		"supply_protocol": supply_output_protocol(spec),
		"unit_msrp": finite_number(unit_msrp, minimum=0, field="member MSRP"),
	}
	if family == "LED Sheet":
		# The group's shared supplies are chosen the way this area's feeds were sized.
		member["sheet_supply"] = {"spec": spec, "watts_per_panel": result["watts_per_panel"]}
	return member


def _length(value):
	return round(finite_number(value or 0, minimum=0), 3)


def run_summary(member_key, label, geometry, build, circuits):
	"""Dealer-facing figures for one run; presentation only, never part of the build identity."""
	summary = {
		"member_key": member_key,
		"label": label,
		"circuits": len(circuits),
		"watts": round(sum(c["watts"] for c in circuits), 2),
	}
	if "segments" not in geometry:
		summary.update(
			coverage_width_ft=geometry.get("coverage_width_ft"),
			coverage_height_ft=geometry.get("coverage_height_ft"),
			panels=build.get("panels_needed"),
		)
		return summary
	segments = geometry["segments"]
	first = segments[0]
	leader = first.get("start_leader_cable_length_mm")
	if leader is None:
		leader = finite_number(first.get("start_lead_length_inches") or 0, minimum=0) * 25.4
	computed = build.get("computed") or {}
	made = computed.get("manufacturable_overall_length_mm") or computed.get("total_manufacturable_length_mm")
	if not made:
		made = sum(row.get("manufacturable_length_mm") or 0 for row in computed.get("segments") or [])
	summary.update(
		segments=len(segments),
		jumpers=sum(1 for row in segments if row.get("end_type") == "Jumper"),
		requested_length_mm=_length(sum(row["requested_length_mm"] for row in segments)),
		leader_length_mm=_length(leader),
		manufactured_length_mm=_length(made) if made else None,
	)
	return summary


def calculate(request):
	from illumenate_lighting.illumenate_lighting.api.driver_catalog import candidates
	from illumenate_lighting.illumenate_lighting.api.tape_neon_build import item_row
	from illumenate_lighting.illumenate_lighting.api.tape_neon_pricing import selling_amount

	raw = json.loads(request) if isinstance(request, str) else request
	request = normalize(raw)
	from illumenate_lighting.illumenate_lighting.api.group_contract import member_presentation

	presentation = member_presentation(raw, request)
	family, template = request["family"], request["template"]
	template_doc = frappe.get_doc(TEMPLATE_TYPES[family], template)
	if not template_doc.get("is_active"):
		raise ValueError("This group template is unavailable")
	if family in TAPE_NEON_CATEGORIES and template_doc.product_category != family:
		raise ValueError("Group template does not match its family")
	labels = {row["member_key"]: row["label"] for row in presentation}
	order = {row["member_key"]: position for position, row in enumerate(presentation)}
	include = request["power"]["include_power_supply"]
	sheet = family == "LED Sheet"
	members, circuits, components, breakdown, runs = [], [], [], [], []
	compatibility = None
	sheet_supply = None
	for index, geometry in enumerate(request["members"], 1):
		key = f"M{index}"
		try:
			member = _preview_member(request, geometry)
		except (ValueError, frappe.ValidationError) as exc:
			# Name the run the dealer has to fix rather than an internal member key.
			raise ValueError(f"{labels.get(key, key)}: {exc}") from exc
		electrical = (member["voltage"], member["output_protocol"])
		if compatibility is not None and electrical != compatibility:
			raise ValueError("All runs in a group need the same input voltage and control protocol")
		compatibility = electrical
		supply_protocol = member.get("supply_protocol", member["output_protocol"])
		if sheet:
			spec_name = member["sheet_supply"]["spec"].name
			if sheet_supply is not None and sheet_supply["spec"].name != spec_name:
				raise ValueError("All areas in a group must use the same LED Sheet panel")
			sheet_supply = sheet_supply or member["sheet_supply"]
		member_circuits = [
			{**c, "run_key": key + ":" + c["run_key"], "member": key} for c in member["circuits"]
		]
		circuits.extend(member_circuits)
		# The supply search is bounded; externally powered groups only report their circuits.
		# Sheet feeds are planned in bounded batches, as one large coverage area already is.
		if include and not sheet and len(circuits) > MAX_CIRCUITS:
			raise ValueError(
				f"Included power supplies can be planned for up to {MAX_CIRCUITS} circuits; this group needs "
				"more. Split it into two lines, exclude power, or ask engineering to review it."
			)
		member_components = member["build"]["components"]
		if any(row.get("role") == "power" for row in member_components):
			raise ValueError("Member previews must exclude individual power supplies")
		components.extend(member_components)
		members.append(
			{
				"member_key": key,
				"geometry": geometry,
				"build": member["build"],
				"pricing_inputs": member["pricing_inputs"],
				"circuits": member_circuits,
			}
		)
		breakdown.append(
			{
				"member": key,
				"label": labels.get(key, key),
				"qty": 1,
				"unit_msrp": member["unit_msrp"],
				"extended_msrp": member["unit_msrp"],
			}
		)
		runs.append(run_summary(key, labels.get(key, key), geometry, member["build"], member_circuits))
	if not include:
		drivers, revisions = [], {}
	elif sheet:
		from illumenate_lighting.illumenate_lighting.api.led_sheet_bundle import supply_candidates

		# Approved supplies, else the catalog, that carry a panel: the set each area's feeds were sized by.
		drivers, revisions = supply_candidates(
			template,
			sheet_supply["spec"],
			sheet_supply["watts_per_panel"],
			request["power"]["dimming_protocol_code"],
		)
	else:
		drivers, revisions = candidates(
			TEMPLATE_TYPES[family],
			template,
			compatibility[0],
			supply_protocol,
			request["power"]["dimming_protocol_code"],
		)
	planner = plan_batched if sheet else plan_power
	plan = planner(
		circuits, drivers, include_power=include, allocation=request["power"].get("power_allocation")
	)
	plan["dependency_revisions"] = {
		row["driver_item"]: revisions[row["driver_item"]] for row in plan["drivers"]
	}
	# Supplies on their own schedule line stay in the plan but not in the group's BOM or price.
	for row in [] if request["power"].get("separate_supply_line") else plan["drivers"]:
		components.append(item_row(row["driver_item"], row["qty"], "power"))
		rate = selling_amount(row["driver_item"], 1)
		breakdown.append(
			{
				"item_code": row["driver_item"],
				"role": "power",
				"qty": row["qty"],
				"unit_msrp": rate,
				"extended_msrp": rate * row["qty"],
			}
		)
	build = {
		"engine_version": ENGINE_VERSION,
		"request": request,
		"members": members,
		"components": merge_components(components),
		"power_plan": plan,
		"voltage": compatibility[0],
		"output_protocol": compatibility[1],
		"total_watts": sum(c["watts"] for c in circuits),
	}
	return {
		"success": True,
		"is_valid": True,
		"build": build,
		"presentation": presentation,
		# Runs in the order the dealer entered them.
		"runs": sorted(runs, key=lambda row: order[row["member_key"]]),
		"input_hash": fingerprint(request),
		"config_hash": fingerprint(build),
		"build_snapshot_json": canonical_json(build),
		"pricing": {
			"breakdown": breakdown,
			"msrp_unit": round(sum(r["extended_msrp"] for r in breakdown), 2),
		},
		"messages": [],
	}


@frappe.whitelist(methods=["POST"])
@price_scoped
def preview(request):
	from illumenate_lighting.illumenate_lighting.api.pricing_utils import get_tier_price_for_customer
	from illumenate_lighting.illumenate_lighting.portal.configurator_access import require_configurator
	from illumenate_lighting.illumenate_lighting.portal.site_flags import fixture_groups_enabled

	require_configurator()
	if not fixture_groups_enabled():
		frappe.throw("Independent fixture groups are not enabled for this site", frappe.PermissionError)
	try:
		result = calculate(request)
	except ValueError as exc:
		# A dealer input problem: report it next to the runs instead of as a server error.
		return {"success": False, "is_valid": False, "error": str(exc)}
	result["pricing"].update(get_tier_price_for_customer(result["pricing"]["msrp_unit"]))
	return result
