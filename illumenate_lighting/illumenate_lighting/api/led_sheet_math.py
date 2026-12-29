# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Pure calculation helpers for LED Sheet configuration.

This module intentionally has **no** ``frappe`` (or other framework) imports so
the core sizing / grouping / cable math can be unit-tested locally without a
running Frappe/ERPNext site.  Callers in ``led_sheet_configurator.py`` translate
the ``ValueError``s raised here into user-facing ``frappe.throw`` messages.
"""

import itertools
import math
from typing import Any

from illumenate_lighting.illumenate_lighting.api.configuration_contract import finite_number

# Units accepted for coverage width / height inputs.
INCH_UNITS = {"in", "inch", "inches", '"', "in.", "inches."}
FOOT_UNITS = {"ft", "foot", "feet", "'", "ft."}


def normalize_dimension(value: float, unit: str) -> float:
    """Return a dimension in feet given a raw ``value`` and ``unit``.

    ``unit`` of ``"in"`` (or any alias in :data:`INCH_UNITS`) divides by 12.
    Feet (the default) are returned unchanged.
    """
    value = finite_number(0 if value in (None, "") else value, minimum=0, field="coverage dimension")
    unit_key = (unit or "ft").strip().lower()
    if unit_key in INCH_UNITS:
        return value / 12.0
    if unit_key in FOOT_UNITS:
        return value
    raise ValueError("Coverage dimensions must use feet or inches")


def coverage_code(width_ft: float, height_ft: float) -> str:
    """Coverage size for a configured Sheet part number, in inches: ``36X48``.

    Rounded to 0.01 in with trailing zeros dropped, so 3 ft x 4.5 ft is ``36X54``.
    """

    def inches(value):
        text = f"{finite_number(value, minimum=0, field='coverage dimension') * 12:.2f}"
        return text.rstrip("0").rstrip(".")

    return f"{inches(width_ft)}X{inches(height_ft)}"


def option_order(rows) -> list[str]:
    """Option types in the row order of a template's Allowed Options, active rows only.

    The part number and the Part Number Builder steps both read in this order.
    """
    order: list[str] = []
    for row in rows or []:
        if row.option_type and getattr(row, "is_active", 1) and row.option_type not in order:
            order.append(row.option_type)
    return order


def _spec_tokens(spec: dict[str, Any]) -> set[str]:
    code = str(spec.get("item") or spec.get("name") or "").upper()
    return {token for token in code.split("-") if token}


def match_sheet_specs(
    specs: list[dict[str, Any]],
    choices: dict[str, dict[str, Any]],
    offered_codes: dict[str, list[str]],
) -> list[dict[str, Any]]:
    """Return the template panel specs consistent with the buyer's option choices.

    The panel spec follows from the options, so buyers never pick it directly.
    ``specs`` are dicts with ``name``, ``item`` and ``cct``; ``choices`` maps an
    option type to ``{"value", "code"}``; ``offered_codes`` maps an option type
    to every code the template offers for it.

    A spec's own CCT, when set, must equal the chosen CCT. Beyond that an option
    narrows the specs only when the template's specs encode it: its code is a
    hyphen-separated token of the spec Item code (``LED-SNF-SW-O-10W-SHEET`` is
    environment ``O`` and output ``10W``). Options no spec encodes, such as
    finish or mounting, never narrow the choice.
    """
    remaining = list(specs)
    for option_type, choice in choices.items():
        value = choice.get("value")
        code = str(choice.get("code") or "").strip().upper()
        if option_type == "CCT":
            remaining = [s for s in remaining if not s.get("cct") or s.get("cct") == value]
        codes = {str(c or "").strip().upper() for c in offered_codes.get(option_type) or []} - {""}
        if code and any(_spec_tokens(spec) & codes for spec in specs):
            remaining = [s for s in remaining if code in _spec_tokens(s)]
    return remaining


def compute_panel_layout(
    width_ft: float, height_ft: float, sheet_width_ft: float, sheet_height_ft: float
) -> dict[str, Any]:
    """Compute how many panels tile a coverage area using *actual* sheet sizes.

    Uses per-axis ``ceil`` tiling (not area-only division), so a coverage area
    whose ``width``/``height`` do not evenly divide the sheet dimensions rounds
    up on each axis independently.
    """
    width_ft, height_ft, sheet_width_ft, sheet_height_ft = (
        finite_number(value, minimum=0, field="panel layout dimension")
        for value in (width_ft, height_ft, sheet_width_ft, sheet_height_ft)
    )
    if sheet_width_ft <= 0 or sheet_height_ft <= 0:
        raise ValueError("LED Sheet spec must have positive sheet width and height.")
    if width_ft <= 0 or height_ft <= 0:
        raise ValueError("Coverage width and height must be greater than zero.")
    panels_wide = int(math.ceil(width_ft / sheet_width_ft))
    panels_tall = int(math.ceil(height_ft / sheet_height_ft))
    panels_needed = panels_wide * panels_tall
    return {
        "panels_wide": panels_wide,
        "panels_tall": panels_tall,
        "panels_needed": panels_needed,
    }


def jumper_cable_qty(panels_needed: int) -> int:
    """Two jumper cables per panel."""
    return int(panels_needed or 0) * 2


def leader_cable_qty(total_groups: int) -> int:
    """One leader cable per electrical group."""
    return int(total_groups or 0)


def generated_accessory_marker(configured_name: str) -> str:
    """Notes marker used to tag the auto-generated LED Sheet accessory rows for a
    single configured sheet.  Present in the ``notes`` of every generated jumper,
    leader and power-supply schedule line so they can be found and cleaned up."""
    return f"for LED Sheet {configured_name}"


def is_generated_accessory_line(manufacturer_type: str, notes: str, markers) -> bool:
    """Return ``True`` when a schedule line is an auto-generated LED Sheet
    accessory row matching any marker in ``markers``."""
    if manufacturer_type != "ACCESSORY":
        return False
    text = notes or ""
    return any(marker and (text.endswith(marker) or marker + " |" in text) for marker in markers)


def build_accessory_lines(
    *,
    configured_name: str,
    bundle_qty: int,
    jumper_item: Any = None,
    jumper_qty_per_bundle: int = 0,
    leader_item: Any = None,
    leader_qty_per_bundle: int = 0,
    power_supplies: list[dict[str, Any]] | None = None,
    include_power_supply: bool = True,
) -> list[dict[str, Any]]:
    """Build the generated accessory line specs for one configured LED Sheet.

    Quantities are *per-configuration* values multiplied by ``bundle_qty`` - the
    user-entered fixture/bundle count on the schedule line - so the generated
    jumper / leader / power-supply rows reflect the accessories required for every
    identical bundle.  Returns a list of ``{"item_code", "qty", "notes"}`` dicts.
    """
    marker = generated_accessory_marker(configured_name)
    qty = max(int(bundle_qty or 0), 0)
    lines: list[dict[str, Any]] = []
    if jumper_item and jumper_qty_per_bundle:
        lines.append(
            {"item_code": jumper_item, "qty": int(jumper_qty_per_bundle) * qty, "notes": f"Jumpers {marker}"}
        )
    if leader_item and leader_qty_per_bundle:
        lines.append(
            {"item_code": leader_item, "qty": int(leader_qty_per_bundle) * qty, "notes": f"Leaders {marker}"}
        )
    if include_power_supply:
        for ps in power_supplies or []:
            if ps.get("driver_item") and ps.get("qty"):
                lines.append(
                    {"item_code": ps["driver_item"], "qty": int(ps["qty"]) * qty, "notes": f"Power supplies {marker}"}
                )
    return lines


def build_groups(
    panels_needed: int, watts_per_panel: float, drivers: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Split ``panels_needed`` panels into electrical groups by driver capacity.

    ``drivers`` is a list of dicts with ``driver_spec``, ``driver_item``,
    ``max_wattage`` and ``priority`` keys (see
    ``led_sheet_configurator._get_eligible_drivers``).  Groups are packed
    against the largest eligible driver capacity, then each finalized group is
    matched to the smallest compatible driver.  Raises ``ValueError`` when the
    inputs cannot yield a valid grouping.
    """
    if panels_needed <= 0:
        return []
    if watts_per_panel <= 0:
        raise ValueError("LED Sheet spec must have total sheet watts greater than zero.")
    if not drivers:
        raise ValueError("No compatible drivers are configured for this LED Sheet template.")
    compatible_drivers = [d for d in drivers if d["max_wattage"] >= watts_per_panel]
    if not compatible_drivers:
        largest = max(drivers, key=lambda d: d["max_wattage"])
        raise ValueError(
            f"One LED Sheet ({watts_per_panel}W) exceeds the largest compatible "
            f"driver ({largest['max_wattage']}W)."
        )

    group_capacity = max(d["max_wattage"] for d in compatible_drivers)
    groups: list[dict[str, Any]] = []
    current_count = 0
    current_watts = 0.0
    for _idx in range(int(panels_needed)):
        if current_count and current_watts + watts_per_panel > group_capacity:
            groups.append(_finish_group(len(groups) + 1, current_count, current_watts, drivers))
            current_count = 0
            current_watts = 0.0
        current_count += 1
        current_watts += watts_per_panel
    if current_count:
        groups.append(_finish_group(len(groups) + 1, current_count, current_watts, drivers))
    return groups


def _finish_group(
    group_number: int, panel_count: int, group_watts: float, drivers: list[dict[str, Any]]
) -> dict[str, Any]:
    driver = next((d for d in drivers if d["max_wattage"] >= group_watts), None)
    if not driver:
        raise ValueError(f"No compatible driver can support a {group_watts}W LED Sheet group.")
    return {
        "group_number": group_number,
        "sheet_count": panel_count,
        "group_watts": round(group_watts, 3),
        "compatible_driver": driver["driver_item"],
        "driver_spec": driver["driver_spec"],
        "driver_max_wattage": driver["max_wattage"],
        "leader_cable_qty": 1,
    }


def aggregate_power_supplies(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate driver/power-supply usage across groups by driver item.

    Returns one entry per unique driver item with the number of groups that use
    it and the driver's supported wattage.
    """
    aggregated: dict[str, dict[str, Any]] = {}
    for group in groups or []:
        item = group.get("compatible_driver")
        if not item:
            continue
        entry = aggregated.setdefault(
            item,
            {
                "driver_item": item,
                "driver_spec": group.get("driver_spec"),
                "qty": 0,
                "max_wattage": group.get("driver_max_wattage"),
            },
        )
        entry["qty"] += 1
    return list(aggregated.values())


# The buyer-facing option types, in the order the configurator asks for them.
OPTION_TYPES = ("CCT", "Output Level", "Environment Rating", "Mounting", "Finish")


def offer_coverage(options: list[dict[str, Any]], specs: list[dict[str, Any]], limit: int = 500) -> dict[str, Any]:
    """What a template's active options and panel specs let a buyer configure.

    ``options`` are the template's *active* option rows as dicts with ``option_type``,
    ``attribute_link``, ``option_code`` and ``is_default``; ``specs`` are its matchable panel
    specs (``name``, ``item``, ``cct``), as :func:`match_sheet_specs` takes them. Every
    combination of one value per offered type is matched exactly as a buyer's choices are; at
    most ``limit`` combinations are checked (``truncated`` says when there were more).
    """
    by_type: dict[str, list[dict[str, Any]]] = {}
    seen: dict[tuple[str, str], int] = {}
    duplicates, missing_codes = [], []
    for row in options:
        option_type, value = row.get("option_type"), row.get("attribute_link")
        if not option_type or not value:
            continue
        key = (option_type, value)
        seen[key] = seen.get(key, 0) + 1
        if seen[key] == 2:
            duplicates.append(key)
        if seen[key] > 1:
            continue
        if not str(row.get("option_code") or "").strip():
            missing_codes.append(key)
        by_type.setdefault(option_type, []).append(row)

    shared_codes, multiple_defaults = [], []
    for option_type, rows in by_type.items():
        values_by_code: dict[str, list[str]] = {}
        for row in rows:
            code = str(row.get("option_code") or "").strip().upper()
            if code:
                values_by_code.setdefault(code, []).append(row["attribute_link"])
        shared_codes.extend((option_type, code, values) for code, values in values_by_code.items() if len(values) > 1)
        defaults = [row["attribute_link"] for row in rows if row.get("is_default")]
        if len(defaults) > 1:
            multiple_defaults.append((option_type, defaults))

    types = [t for t in OPTION_TYPES if t in by_type] + sorted(t for t in by_type if t not in OPTION_TYPES)
    offered = {t: [row.get("option_code") for row in by_type[t]] for t in types}
    total = math.prod(len(by_type[t]) for t in types) if types else 0
    unmatched, ambiguous, matched = [], [], set()
    for index, combo in enumerate(itertools.product(*(by_type[t] for t in types))):
        if index >= limit:
            break
        choices = {t: {"value": row["attribute_link"], "code": row.get("option_code")} for t, row in zip(types, combo, strict=True)}
        names = [spec["name"] for spec in match_sheet_specs(specs, choices, offered)]
        label = {t: row["attribute_link"] for t, row in zip(types, combo, strict=True)}
        if not names:
            unmatched.append(label)
        elif len(names) > 1:
            ambiguous.append((label, names))
        else:
            matched.add(names[0])
    return {
        "duplicates": duplicates,
        "missing_codes": missing_codes,
        "shared_codes": shared_codes,
        "multiple_defaults": multiple_defaults,
        "combinations": total,
        "checked": min(total, limit),
        "truncated": total > limit,
        "unmatched": unmatched,
        "ambiguous": ambiguous,
        "matched_specs": sorted(matched),
        "unreachable_specs": sorted(spec["name"] for spec in specs if spec["name"] not in matched)
        if total <= limit
        else [],
    }
