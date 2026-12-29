# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Portal/desk APIs for configuring LED Sheet products."""

import json
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, flt

from illumenate_lighting.illumenate_lighting.api import led_sheet_bundle
from illumenate_lighting.illumenate_lighting.api.configuration_contract import (
    fingerprint,
    finite_number,
    is_count_uom,
    parse_bool,
)
from illumenate_lighting.illumenate_lighting.api.item_availability import enabled_rows
from illumenate_lighting.illumenate_lighting.api.led_sheet_math import (
    aggregate_power_supplies,
    build_accessory_lines,
    build_groups,
    compute_panel_layout,
    coverage_code,
    generated_accessory_marker,
    is_generated_accessory_line,
    jumper_cable_qty,
    leader_cable_qty,
    match_sheet_specs,
    normalize_dimension,
    offer_coverage,
    option_order,
)
from illumenate_lighting.illumenate_lighting.api.power_planner import GROUPED, allocation_mode
from illumenate_lighting.illumenate_lighting.portal.configurator_access import price_scoped
from illumenate_lighting.illumenate_lighting.portal_listing import template_scoped

OPTION_FIELD_BY_TYPE = {
    "CCT": "selected_cct",
    "Output Level": "selected_output_level",
    "Environment Rating": "selected_environment_rating",
    "Mounting": "selected_mounting",
    "Finish": "selected_finish",
}
SKU_FIELD_BY_TYPE = {
    "CCT": "sku_cct_code",
    "Output Level": "sku_output_code",
    "Environment Rating": "sku_environment_code",
    "Mounting": "sku_mounting_code",
    "Finish": "sku_finish_code",
}


def _coerce_options(options: str | dict | None) -> dict[str, Any]:
    if isinstance(options, str):
        options = json.loads(options)
    if options is not None and not isinstance(options, dict):
        frappe.throw(_("LED Sheet options must be an object"))
    return options or {}


def _coerce_bool(value: Any) -> bool:
    return parse_bool(value)


def _norm_option_key(key: str) -> str:
    lookup = {
        "cct": "CCT",
        "selected_cct": "CCT",
        "output": "Output Level",
        "output_level": "Output Level",
        "selected_output_level": "Output Level",
        "environment": "Environment Rating",
        "environment_rating": "Environment Rating",
        "selected_environment_rating": "Environment Rating",
        "mounting": "Mounting",
        "mounting_method": "Mounting",
        "selected_mounting": "Mounting",
        "finish": "Finish",
        "selected_finish": "Finish",
    }
    return lookup.get((key or "").strip(), key)


def _allowed_option_map(template_doc) -> dict[str, dict[str, Any]]:
    allowed = {}
    for row in template_doc.allowed_options or []:
        if not row.is_active:
            continue
        allowed.setdefault(row.option_type, {})[row.attribute_link] = row
    return allowed


def _resolve_options(template_doc, options: dict[str, Any]) -> dict[str, Any]:
    options = {_norm_option_key(k): v for k, v in (options or {}).items() if v not in (None, "")}
    allowed = _allowed_option_map(template_doc)
    resolved = {}
    for option_type in OPTION_FIELD_BY_TYPE:
        offered = allowed.get(option_type, {})
        selected = options.get(option_type)
        if not selected and not offered:
            # The template offers no choice for this option, e.g. Mounting on
            # Sheets that ship with a standard adhesive backing.
            continue
        if not selected:
            # Use the template default, or its only choice.
            defaults = [r for r in (template_doc.allowed_options or []) if r.is_active and r.option_type == option_type and r.is_default]
            selected = defaults[0].attribute_link if defaults else (next(iter(offered)) if len(offered) == 1 else None)
        if not selected:
            frappe.throw(_("Missing LED Sheet option: {0}").format(option_type))
        if selected not in allowed.get(option_type, {}):
            frappe.throw(_("Option {0} is not allowed for {1}").format(selected, option_type))
        row = allowed[option_type][selected]
        resolved[option_type] = {"value": selected, "code": row.option_code, "msrp_adder": flt(row.msrp_adder)}
    return resolved


def _matchable_specs(template_doc) -> list[dict[str, Any]]:
    """The template's active, sellable panel specs as ``{name, item, cct}`` rows."""
    specs = []
    for row in template_doc.allowed_specs or []:
        # A row left without a spec offers nothing.
        if not row.is_active or not row.spec:
            continue
        doc = frappe.get_doc("ilL-Spec-LED-Sheet", row.spec)
        if doc.is_active:
            specs.append({"name": row.spec, "item": doc.item, "cct": doc.cct})
    return enabled_rows(specs, "item")


def _offered_codes(template_doc) -> dict[str, list[str]]:
    offered: dict[str, list[str]] = {}
    for row in template_doc.allowed_options or []:
        if row.is_active:
            offered.setdefault(row.option_type, []).append(row.option_code)
    return offered


def _choice_text(choice: dict[str, Any]) -> str:
    return " / ".join(str(value) for value in choice.values())


def template_offer_problems(template_doc) -> dict[str, list[str]]:
    """What stops buyers configuring this template, as ``{"errors": [...], "warnings": [...]}``.

    Errors are option rows the configurator cannot tell apart; warnings are choices that match
    no panel (or several), panels no choice reaches, cables that cannot be quoted by the each,
    and panels with no wattage, size or power supply. Nothing here changes the template.
    """
    errors: list[str] = []
    warnings: list[str] = []
    options = [
        {
            "option_type": row.option_type,
            "attribute_link": row.attribute_link,
            "option_code": row.option_code,
            "is_default": cint(row.is_default),
        }
        for row in template_doc.allowed_options or []
        if row.is_active
    ]
    specs = _matchable_specs(template_doc)
    coverage = offer_coverage(options, specs)

    for option_type, value in coverage["duplicates"]:
        errors.append(_("{0} {1} is listed more than once among the active options.").format(option_type, value))
    for option_type, value in coverage["missing_codes"]:
        warnings.append(_("{0} {1} has no option code, so its panels cannot be matched.").format(option_type, value))
    for option_type, code, values in coverage["shared_codes"]:
        warnings.append(_("{0} options {1} share the code {2}.").format(option_type, ", ".join(values), code))
    for option_type, values in coverage["multiple_defaults"]:
        warnings.append(_("{0} has more than one default: {1}.").format(option_type, ", ".join(values)))
    if not specs:
        warnings.append(_("No active panel spec with an enabled Item is allowed, so nothing can be configured."))
    elif coverage["combinations"]:
        for choice in coverage["unmatched"][:10]:
            warnings.append(_("No panel matches {0}.").format(_choice_text(choice)))
        if len(coverage["unmatched"]) > 10:
            warnings.append(_("{0} more option combinations match no panel.").format(len(coverage["unmatched"]) - 10))
        for choice, names in coverage["ambiguous"][:10]:
            warnings.append(_("{0} matches several panels: {1}.").format(_choice_text(choice), ", ".join(names)))
        for name in coverage["unreachable_specs"]:
            warnings.append(_("Panel {0} matches no combination of the active options.").format(name))
        if coverage["truncated"]:
            warnings.append(
                _("Only the first {0} of {1} option combinations were checked.").format(
                    coverage["checked"], coverage["combinations"]
                )
            )

    for label, item_code in ((_("Jumper cable"), template_doc.jumper_cable_item), (_("Leader cable"), template_doc.leader_cable_item)):
        if not item_code:
            warnings.append(_("{0} Item is not set, so it is left off quotes and orders.").format(label))
            continue
        item = frappe.db.get_value("Item", item_code, ["disabled", "stock_uom"], as_dict=True)
        if not item:
            warnings.append(_("{0} Item {1} does not exist.").format(label, item_code))
        elif cint(item.disabled):
            warnings.append(_("{0} Item {1} is disabled.").format(label, item_code))
        elif not is_count_uom(item.stock_uom):
            warnings.append(_("{0} Item {1} is stocked in {2}, not by the each.").format(label, item_code, item.stock_uom))

    no_protocol: list[str] = []
    for spec in specs:
        spec_doc = frappe.get_doc("ilL-Spec-LED-Sheet", spec["name"])
        width, height = flt(spec_doc.sheet_width_ft), flt(spec_doc.sheet_height_ft)
        if width <= 0 or height <= 0:
            warnings.append(_("Panel {0} has no sheet width and height.").format(spec["name"]))
            continue
        watts = flt(spec_doc.total_sheet_watts) or flt(spec_doc.watts_per_sqft) * (flt(spec_doc.sheet_area_sqft) or width * height)
        if watts <= 0:
            warnings.append(_("Panel {0} has no wattage.").format(spec["name"]))
            continue
        if not spec_doc.input_protocol:
            no_protocol.append(spec["name"])
        try:
            led_sheet_bundle.supply_candidates(template_doc.name, spec_doc, watts)
        except ValueError as exc:
            warnings.append(_("Panel {0}: {1}").format(spec["name"], str(exc)))
    if no_protocol:
        warnings.append(
            _("No input protocol on {0}, so power supplies are matched on voltage alone.").format(", ".join(no_protocol))
        )
    return {"errors": errors, "warnings": warnings}


def resolve_sheet_spec(template_doc, resolved: dict[str, Any], spec: str | None = None) -> str:
    """The panel spec selected by the template and its resolved option choices.

    Buyers choose CCT, output level and environment rating; the matching panel
    spec follows from them. An explicit ``spec`` (older saved requests) is still
    accepted when it is allowed and consistent with those choices.
    """
    allowed = [row.spec for row in template_doc.allowed_specs or [] if row.is_active]
    if spec and spec not in allowed:
        frappe.throw(_("LED Sheet spec {0} is not allowed for template {1}").format(spec, template_doc.name))
    specs = _matchable_specs(template_doc)
    offered = _offered_codes(template_doc)
    matches = [row["name"] for row in match_sheet_specs(specs, resolved, offered)]
    if spec:
        if spec not in matches:
            frappe.throw(_("Panel spec {0} does not match the selected options").format(spec))
        return spec
    if len(matches) == 1:
        return matches[0]
    summary = ", ".join(
        f"{option_type}: {resolved[option_type]['value']}"
        for option_type in ("CCT", "Output Level", "Environment Rating")
        if option_type in resolved
    )
    if not matches:
        frappe.throw(_("No LED Sheet panel is available for {0}. Choose different options.").format(summary or template_doc.name))
    frappe.throw(
        _("More than one LED Sheet panel matches {0}; staff must make the template's panel specs distinguishable.").format(
            summary or template_doc.name
        )
    )


@frappe.whitelist()
@template_scoped("ilL-LED-Sheet-Template", "template")
def get_sheet_cascading_options(template, options=None) -> dict[str, Any]:
    """Which option values still lead to a panel, and the panel the choices identify.

    The browser matches options against the embedded template data for instant
    feedback; this is the server's answer from live specs (plan 6.4). ``options``
    maps an option type (or its field name) to the chosen value, as a dict or
    JSON. A chosen value the template does not offer is listed in ``invalid``
    and ignored. ``available`` maps each offered option type to the values that
    match at least one panel given the other choices. ``spec`` is set only when
    exactly one panel matches. No prices are returned.
    """
    from illumenate_lighting.illumenate_lighting.portal.rollout import require_configuration
    from illumenate_lighting.illumenate_lighting.portal.site_flags import sheet_server_options_enabled

    require_configuration("LED Sheet")
    if not sheet_server_options_enabled():
        return {"success": True, "enabled": False}

    template_doc = frappe.get_doc("ilL-LED-Sheet-Template", template)
    allowed = _allowed_option_map(template_doc)
    specs = _matchable_specs(template_doc)
    offered = _offered_codes(template_doc)

    chosen, invalid = {}, []
    for key, value in _coerce_options(options).items():
        option_type = _norm_option_key(key)
        if value in (None, "") or option_type not in OPTION_FIELD_BY_TYPE:
            continue
        row = allowed.get(option_type, {}).get(value)
        if row is None:
            invalid.append(option_type)
            continue
        chosen[option_type] = {"value": value, "code": row.option_code}

    available = {}
    for option_type, rows in allowed.items():
        others = {t: c for t, c in chosen.items() if t != option_type}
        available[option_type] = [
            value for value, row in rows.items()
            if match_sheet_specs(specs, {**others, option_type: {"value": value, "code": row.option_code}}, offered)
        ]

    matches = [row["name"] for row in match_sheet_specs(specs, chosen, offered)]
    return {
        "success": True,
        "enabled": True,
        "template": template_doc.name,
        "available": available,
        "invalid": invalid,
        "matches": matches,
        "match_count": len(matches),
        "spec": matches[0] if len(matches) == 1 else None,
    }


def _get_eligible_drivers(template_name: str) -> list[dict[str, Any]]:
    rows = frappe.get_all(
        "ilL-Rel-Driver-Eligibility",
        filters={"template_type": "ilL-LED-Sheet-Template", "fixture_template": template_name, "is_allowed": 1, "is_active": 1},
        fields=["driver_spec", "priority"],
        order_by="priority asc, modified asc",
    )
    drivers = []
    for row in rows:
        spec = frappe.get_doc("ilL-Spec-Driver", row.driver_spec)
        max_wattage = flt(spec.max_wattage)
        if max_wattage <= 0:
            continue
        drivers.append({"driver_spec": row.driver_spec, "driver_item": spec.item, "max_wattage": max_wattage, "priority": row.priority or 0})
    return sorted(drivers, key=lambda d: (d["max_wattage"], d["priority"]))


def _build_groups(panels_needed: int, watts_per_panel: float, drivers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Thin wrapper translating :class:`ValueError` into ``frappe.throw``."""
    try:
        return build_groups(panels_needed, watts_per_panel, drivers)
    except ValueError as exc:
        frappe.throw(_(str(exc)))


def _item_price(item_code: str | None) -> float:
    if not item_code:
        return 0.0
    from illumenate_lighting.illumenate_lighting.api.tape_neon_pricing import selling_amount
    return selling_amount(item_code, 1)



def _item_name(item_code: str | None) -> str | None:
    if not item_code:
        return None
    return frappe.db.get_value("Item", item_code, "item_name") or item_code


def _hash_payload(payload: dict[str, Any]) -> str:
    return fingerprint(payload)


def _config_hash_payload(template, spec, options: dict[str, Any], coverage_width_ft, coverage_height_ft, include_power_supply: bool) -> dict[str, Any]:
    """Return the canonical configured LED Sheet hash payload used by the DocType controller."""
    return {
        "sheet_template": template,
        "sheet_spec": spec,
        "selected_cct": options.get("CCT"),
        "selected_output_level": options.get("Output Level"),
        "selected_environment_rating": options.get("Environment Rating"),
        "selected_mounting": options.get("Mounting"),
        "selected_finish": options.get("Finish"),
        "coverage_width_ft": coverage_width_ft,
        "coverage_height_ft": coverage_height_ft,
        "include_power_supply": parse_bool(include_power_supply),
    }


def _resolve_dimensions(
    coverage_width_ft,
    coverage_height_ft,
    coverage_width_value,
    coverage_width_unit,
    coverage_height_value,
    coverage_height_unit,
) -> tuple[float, float]:
    """Return coverage (width_ft, height_ft) supporting both the new value/unit
    inputs and the legacy pre-normalized ``coverage_*_ft`` inputs."""
    has_value_inputs = (coverage_width_value not in (None, "")) or (coverage_height_value not in (None, ""))
    if has_value_inputs:
        width_ft = normalize_dimension(coverage_width_value, coverage_width_unit or "ft")
        height_ft = normalize_dimension(coverage_height_value, coverage_height_unit or "ft")
    else:
        width_ft = finite_number(coverage_width_ft, minimum=0, field="coverage width")
        height_ft = finite_number(coverage_height_ft, minimum=0, field="coverage height")
    return width_ft, height_ft


@frappe.whitelist()
@template_scoped("ilL-LED-Sheet-Template", "template")
@price_scoped
def validate_sheet_configuration(template, spec=None, options=None, coverage_width_ft=0,
    coverage_height_ft=0, schedule_name=None, line_idx=None, coverage_width_value=None,
    coverage_width_unit="ft", coverage_height_value=None, coverage_height_unit="ft",
    include_power_supply=1, dimming_protocol_code=None, power_supply_separate=0, power_allocation=None):
    from illumenate_lighting.illumenate_lighting.portal.rollout import require_configuration

    require_configuration("LED Sheet")
    return _calculate_sheet(template, spec, options, coverage_width_ft, coverage_height_ft,
        schedule_name, line_idx, coverage_width_value, coverage_width_unit,
        coverage_height_value, coverage_height_unit, include_power_supply, dimming_protocol_code,
        power_supply_separate=power_supply_separate, power_allocation=power_allocation)


def _calculate_sheet(
    template,
    spec=None,
    options=None,
    coverage_width_ft=0,
    coverage_height_ft=0,
    schedule_name=None,
    line_idx=None,
    coverage_width_value=None,
    coverage_width_unit="ft",
    coverage_height_value=None,
    coverage_height_unit="ft",
    include_power_supply=1,
    dimming_protocol_code=None,
    *, commercial=True, power_supply_separate=0, power_allocation=None,
):
    template_doc = frappe.get_doc("ilL-LED-Sheet-Template", template)
    if not template_doc.is_active:
        frappe.throw(_("Choose an active LED Sheet template"))
    resolved = _resolve_options(template_doc, _coerce_options(options))
    spec = resolve_sheet_spec(template_doc, resolved, spec)
    spec_doc = frappe.get_doc("ilL-Spec-LED-Sheet", spec)
    if not spec_doc.is_active:
        frappe.throw(_("Choose an active LED Sheet template and specification"))

    include_ps = _coerce_bool(include_power_supply)
    # Included supplies on their own schedule line: plan them exactly as when
    # bundled (feeds are sized by the drivers), but keep them out of the bundle.
    separate_ps = include_ps and parse_bool(power_supply_separate, default=False)
    try:
        grouped = allocation_mode(power_allocation) == GROUPED
    except ValueError as exc:
        frappe.throw(_(str(exc)))
    if spec_doc.cct and "CCT" in resolved and resolved["CCT"]["value"] != spec_doc.cct:
        frappe.throw(_("Selected CCT does not match the physical Sheet specification"))
    width, height = _resolve_dimensions(
        coverage_width_ft,
        coverage_height_ft,
        coverage_width_value,
        coverage_width_unit,
        coverage_height_value,
        coverage_height_unit,
    )
    if width <= 0 or height <= 0:
        frappe.throw(_("Coverage width and height must be greater than zero."))

    sheet_width_ft = flt(spec_doc.sheet_width_ft)
    sheet_height_ft = flt(spec_doc.sheet_height_ft)
    if sheet_width_ft <= 0 or sheet_height_ft <= 0:
        frappe.throw(_("LED Sheet spec must have positive sheet width and height."))
    sheet_area = flt(spec_doc.sheet_area_sqft) or (sheet_width_ft * sheet_height_ft)

    try:
        layout = compute_panel_layout(width, height, sheet_width_ft, sheet_height_ft)
    except ValueError as exc:
        frappe.throw(_(str(exc)))
    panels_wide = layout["panels_wide"]
    panels_tall = layout["panels_tall"]
    panels_needed = layout["panels_needed"]

    total_coverage_sqft = width * height
    watts_per_panel = flt(spec_doc.total_sheet_watts) or flt(spec_doc.watts_per_sqft) * sheet_area
    total_system_watts = panels_needed * watts_per_panel
    try:
        physical = led_sheet_bundle.resolve({
            "panels_needed": panels_needed, "watts_per_panel": watts_per_panel,
            "include_power_supply": include_ps, "dimming_protocol_code": dimming_protocol_code,
            **({"power_supply_separate": True} if separate_ps else {}),
            # Only the non-default mode joins the build, so per-feed identities are unchanged.
            **({"power_allocation": GROUPED} if grouped else {}),
        }, template_doc, spec_doc)
    except ValueError as exc:
        frappe.throw(_(str(exc)))
    groups = physical["groups"]

    leader_qty = leader_cable_qty(len(groups))
    jumper_qty = jumper_cable_qty(panels_needed)
    power_supplies = [dict(row) for row in physical["power_supplies"]]
    revisions = (physical.get("power_plan") or {}).get("dependency_revisions") or {}
    for ps in power_supplies:
        ps["item_name"] = _item_name(ps.get("driver_item"))
        # What each supply carries, for the results table; display only (not in the sealed build).
        revision = revisions.get(ps.get("driver_item")) or {}
        if revision.get("max_wattage") is not None:
            ps["max_wattage"] = revision["max_wattage"]
        if revision.get("outputs_count") is not None:
            ps["outputs_count"] = revision["outputs_count"]

    sku = {SKU_FIELD_BY_TYPE[k]: v["code"] for k, v in resolved.items()}
    sku["sku_series_code"] = template_doc.sku_series_code
    part_number = "-".join([
        part for part in [
            sku.get("sku_series_code") or "",
            # The options in the row order of the template's Allowed Options, as its spec sheet lists them.
            *(resolved[key]["code"] or "" for key in option_order(template_doc.allowed_options) if key in resolved),
            # The configured size, so each coverage area has its own part number.
            coverage_code(width, height),
        ] if part
    ])

    panels_base_msrp = option_msrp = panels_msrp = jumpers_msrp = leaders_msrp = power_supplies_msrp = total_msrp = 0
    if commercial:
        # One commercial bundle includes each physical component exactly once.
        panels_base_msrp = panels_needed * finite_number(template_doc.price_per_sheet_msrp, minimum=0, field="panel MSRP")
        option_msrp = panels_needed * sum(finite_number(v.get("msrp_adder"), minimum=0, field="option MSRP") for v in resolved.values())
        panels_msrp = panels_base_msrp + option_msrp
        jumper_item_price = _item_price(template_doc.jumper_cable_item)
        leader_item_price = _item_price(template_doc.leader_cable_item)
        jumpers_msrp = jumper_qty * jumper_item_price
        leaders_msrp = leader_qty * leader_item_price
        power_supplies_msrp = 0.0
        if include_ps:
            for ps in power_supplies:
                price = _item_price(ps.get("driver_item"))
                ps["unit_price"] = price
                ps["line_total"] = price * int(ps.get("qty") or 0)
                power_supplies_msrp += ps["line_total"]
        # Separate supplies are priced on their own line, not in the bundle.
        total_msrp = panels_msrp + jumpers_msrp + leaders_msrp + (0 if separate_ps else power_supplies_msrp)

    options_payload = {k: v["value"] for k, v in resolved.items()}
    result = {
        **physical,
        "success": True,
        "template": template,
        "spec": spec,
        "options": options_payload,
        **sku,
        "part_number": part_number,
        "include_power_supply": include_ps,
        "coverage_width_ft": width,
        "coverage_height_ft": height,
        "total_coverage_sqft": total_coverage_sqft,
        "sheet_width_ft": sheet_width_ft,
        "sheet_height_ft": sheet_height_ft,
        "panels_wide": panels_wide,
        "panels_tall": panels_tall,
        "panels_needed": panels_needed,
        # Backward-compatible alias - historically "sheets" == panels.
        "sheets_needed": panels_needed,
        "watts_per_panel": watts_per_panel,
        "total_sheet_watts": watts_per_panel,
        "total_system_watts": total_system_watts,
        "groups": groups,
        "total_groups": len(groups),
        "panels_per_group": [g["sheet_count"] for g in groups],
        "jumper_cable_item": template_doc.jumper_cable_item,
        "jumper_cable_qty": jumper_qty,
        # Legacy field name kept for existing callers.
        "jumper_cables_included": jumper_qty,
        "leader_cable_item": template_doc.leader_cable_item,
        "leader_cable_qty": leader_qty,
        "power_supplies": power_supplies,
        "pricing": {
            "panels_msrp": panels_msrp,
            "sheets_msrp": panels_base_msrp,
            "option_msrp": option_msrp,
            "jumpers_msrp": jumpers_msrp,
            "leaders_msrp": leaders_msrp,
            "power_supplies_msrp": power_supplies_msrp,
            "total_msrp": total_msrp,
            "msrp": total_msrp,
        },
        # Stored per complete bundle; the schedule quantity multiplies it.
        "msrp": total_msrp,
        "total_msrp": total_msrp,
    }
    if not commercial:
        for key in ("pricing", "msrp", "total_msrp"):
            result.pop(key, None)
    return led_sheet_bundle.seal(result, spec_doc)


def _generated_accessory_marker(configured_name: str) -> str:
    return generated_accessory_marker(configured_name)


def _append_accessory_line(schedule, item_code, qty, notes):
    line = schedule.append("lines", {})
    line.manufacturer_type = "ACCESSORY"
    line.accessory_item = item_code
    line.accessory_item_name = _item_name(item_code)
    line.qty = int(qty)
    line.configuration_status = "Configured"
    line.notes = notes
    return line


def _remove_generated_accessory_lines(schedule, markers, keep_line=None):
    """Drop auto-generated LED Sheet accessory rows matching any marker in
    ``markers`` while preserving ``keep_line`` (the panel line) by identity."""
    remaining = [
        line
        for line in schedule.lines
        if line is keep_line
        or not is_generated_accessory_line(line.manufacturer_type, line.notes, markers)
    ]
    schedule.set("lines", remaining)


def _configured_sheet_accessory_specs(doc, bundle_qty: int) -> list[dict[str, Any]]:
    """Recompute the generated accessory line specs for an already-configured LED
    Sheet ``doc`` scaled to ``bundle_qty``, using the panel/group data stored on
    the configured record."""
    if doc.get("bundle_mode") == "Bundle":
        return []
    template_doc = frappe.get_doc("ilL-LED-Sheet-Template", doc.sheet_template)
    panels_needed = cint(doc.sheets_needed)
    groups = [
        {"compatible_driver": g.compatible_driver, "driver_max_wattage": g.driver_max_wattage}
        for g in (doc.groups or [])
    ]
    power_supplies = aggregate_power_supplies(groups)
    for ps in power_supplies:
        ps["item_name"] = _item_name(ps.get("driver_item"))
    return build_accessory_lines(
        configured_name=doc.name,
        bundle_qty=bundle_qty,
        jumper_item=template_doc.jumper_cable_item,
        jumper_qty_per_bundle=jumper_cable_qty(panels_needed),
        leader_item=template_doc.leader_cable_item,
        leader_qty_per_bundle=leader_cable_qty(len(groups)),
        power_supplies=power_supplies,
        include_power_supply=bool(doc.include_power_supply),
    )


def resync_led_sheet_line_accessories(schedule, panel_line, bundle_qty: int):
    """Remove and re-create the generated accessory rows for a single configured
    LED Sheet panel line, scaled to ``bundle_qty``.  Only touches accessory rows
    tagged for this line's configured sheet; other lines are left untouched."""
    configured_name = getattr(panel_line, "configured_led_sheet", None)
    if not configured_name:
        return
    doc = frappe.get_doc("ilL-Configured-LED-Sheet", configured_name)
    if doc.get("bundle_mode") == "Bundle":
        return
    marker = _legacy_line_marker(schedule, panel_line)
    _remove_generated_accessory_lines(schedule, [marker], keep_line=panel_line)
    for spec in _configured_sheet_accessory_specs(doc, bundle_qty):
        _append_accessory_line(schedule, spec["item_code"], spec["qty"], spec["notes"].replace(generated_accessory_marker(configured_name), marker))


def _legacy_line_marker(schedule, line):
    owned = "for LED Sheet line " + line.name
    if any(owned in (row.notes or "") for row in schedule.lines):
        return owned
    configured = line.configured_led_sheet
    marker = generated_accessory_marker(configured)
    siblings = [row for row in schedule.lines if row.get("configured_led_sheet") == configured]
    if len(siblings) > 1 and any(is_generated_accessory_line(row.manufacturer_type, row.notes, [marker]) for row in schedule.lines):
        frappe.throw(_("Legacy Sheet accessories have ambiguous line ownership. Staff must reconcile them before editing this line."))
    for row in schedule.lines:
        if is_generated_accessory_line(row.manufacturer_type, row.notes, [marker]):
            row.notes = row.notes.replace(marker, owned)
    return owned


def remove_sheet_accessories_for_line(schedule, line):
    if line.get("configured_led_sheet"):
        marker = _legacy_line_marker(schedule, line)
        _remove_generated_accessory_lines(schedule, [marker], keep_line=line)


def _apply_multi_line_schedule(schedule, panel_line_idx: int, template, doc, result: dict[str, Any]):
    """Compatibility name: v2 writes a single bundle and preserves buyer notes."""
    if panel_line_idx < 0 or panel_line_idx >= len(schedule.lines):
        frappe.throw(_("Schedule line was not found"))
    line = schedule.lines[panel_line_idx]
    remove_sheet_accessories_for_line(schedule, line)
    line.manufacturer_type = "ILLUMENATE"
    line.product_type = "LED Sheet"
    line.led_sheet_template = template
    line.configured_led_sheet = doc.name
    line.configuration_status = "Configured"
    line.ill_item_code = doc.configured_item
    for field in ("configured_fixture", "configured_tape_neon", "fixture_template", "tape_neon_template", "variant_selections", "accessory_item", "manufacturer_name", "fixture_model_number"):
        line.set(field, None)
    schedule.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
@template_scoped("ilL-LED-Sheet-Template", "template")
def save_sheet_configuration(
    template,
    spec=None,
    options=None,
    coverage_width_ft=0,
    coverage_height_ft=0,
    schedule_name=None,
    line_idx=None,
    coverage_width_value=None,
    coverage_width_unit="ft",
    coverage_height_value=None,
    coverage_height_unit="ft",
    include_power_supply=1,
    dimming_protocol_code=None,
    power_supply_separate=0,
    power_allocation=None,
):
    from illumenate_lighting.illumenate_lighting.portal.access import can_edit_schedule
    if frappe.session.user == "Guest":
        frappe.throw(_("Please sign in to save a configuration"), frappe.PermissionError)
    schedule = None
    if schedule_name:
        schedule = frappe.get_doc("ilL-Project-Fixture-Schedule", schedule_name)
        if not can_edit_schedule(schedule):
            frappe.throw(_("No write permission on this schedule"), frappe.PermissionError)
        frappe.db.sql("select name from `tabilL-Project-Fixture-Schedule` where name=%s for update", schedule_name)
        schedule.reload()
        if not can_edit_schedule(schedule):
            frappe.throw(_("No write permission on this schedule"), frappe.PermissionError)
        if schedule.get("is_locked") or schedule.status not in ("DRAFT", "READY"):
            frappe.throw(_("Create an editable schedule version before changing this build"))
        if line_idx in (None, "") or str(line_idx).strip() != str(cint(line_idx)) or not 0 <= cint(line_idx) < len(schedule.lines):
            frappe.throw(_("Select an existing schedule line"))
    frappe.db.savepoint("sheet_save")
    try:
        # Same template lock order serializes hash-based creation across all entry points.
        frappe.db.sql("select name from `tabilL-LED-Sheet-Template` where name=%s for update", template)
        result = validate_sheet_configuration(
            template, spec, options, coverage_width_ft, coverage_height_ft, schedule_name, line_idx,
            coverage_width_value, coverage_width_unit, coverage_height_value, coverage_height_unit, include_power_supply, dimming_protocol_code,
            power_supply_separate, power_allocation,
        )
        existing = frappe.db.get_value("ilL-Configured-LED-Sheet", {"config_hash": result["config_hash"]}, "name")
        if existing:
            doc = frappe.get_doc("ilL-Configured-LED-Sheet", existing)
            led_sheet_bundle.snapshot(doc)
        else:
            opts = result["options"]
            fields = {field: result.get(field) for field in (
                "config_hash", "part_number", "include_power_supply", "coverage_width_ft", "coverage_height_ft",
                "total_coverage_sqft", "total_system_watts", "total_groups", "msrp", "groups", "engine_version",
                "bundle_mode", "build_snapshot_json", "jumper_cable_item", "leader_cable_item", "leader_cable_qty",
                "jumper_cables_included", *SKU_FIELD_BY_TYPE.values(), "sku_series_code",
            )}
            fields.update({field: opts.get(key) for key, field in OPTION_FIELD_BY_TYPE.items()})
            doc = frappe.get_doc({"doctype": "ilL-Configured-LED-Sheet", "sheet_template": template, "sheet_spec": result["spec"],
                                  "sheets_needed": result["panels_needed"], "status": "Configured", **fields})
            doc.flags.sheet_engine_write = True
            doc.insert(ignore_permissions=True)
        artifacts = led_sheet_bundle.ensure_artifacts(doc)
        if schedule:
            _apply_multi_line_schedule(schedule, cint(line_idx), template, doc, result)
        return {"success": True, "configured_led_sheet": doc.name, "name": doc.name,
                "config_hash": doc.config_hash, "reused": bool(existing), "total_msrp": result["total_msrp"],
                "item_code": artifacts["item_code"], "bom": artifacts["bom_name"]}
    except Exception:
        frappe.db.rollback(save_point="sheet_save")
        raise
