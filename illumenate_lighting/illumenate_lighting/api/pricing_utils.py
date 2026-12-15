# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""
Pricing & Stock Utilities

Reusable helpers for resolving customer-specific tier pricing via ERPNext Pricing Rules
and BOM-level stock availability checks against ``tabBin``.
"""

import math
from typing import Any

import frappe
from frappe import _
from frappe.utils import flt, now_datetime


def sum_then_round(*amounts: float, places: int = 2) -> float:
	"""The one money rule for configured prices: add the unrounded parts, then round once.

	Fixture pricing (``configurator_engine._calculate_pricing``) already works this way.
	Tape/neon adopted it in hardening plan 6.3. Rounded per-adder amounts are display-only.
	"""
	return round(sum(float(amount or 0) for amount in amounts), places)


def get_customer_for_session_user() -> str | None:
    """
    Look up the Customer linked to the current session user.

    Checks the Portal User child table on Customer documents to find a match
    for ``frappe.session.user``.  Falls back to a direct ``Dynamic Link`` lookup
    on the Contact doctype.

    Returns:
        Customer name (str) or None if the user is Guest or no link exists.
    """
    user = frappe.session.user
    if not user or user == "Guest":
        return None

    # Primary: Portal User child table on Customer
    customer = frappe.db.get_value(
        "Portal User",
        {"user": user, "parenttype": "Customer"},
        "parent",
    )
    if customer:
        return customer

    # Fallback: Contact → Dynamic Link → Customer
    contact_name = frappe.db.get_value("Contact", {"user": user}, "name")
    if contact_name:
        customer = frappe.db.get_value(
            "Dynamic Link",
            {"parent": contact_name, "parenttype": "Contact", "link_doctype": "Customer"},
            "link_name",
        )
        if customer:
            return customer

    return None


def get_tier_price_for_customer(msrp_unit: float, customer: str | None = None) -> dict[str, Any]:
    """
    Look up the customer's Customer Group, find applicable Pricing Rules,
    and calculate the tier price.

    The function queries ERPNext ``Pricing Rule`` documents that:
    - Are enabled (``disable = 0``)
    - Apply to Selling (``selling = 1``)
    - Target a Customer Group matching the customer's group
    - Support discount types: Discount Percentage, Rate, Discount Amount

    When multiple rules match, the one with the highest ``priority`` wins
    (ERPNext convention: higher number = higher priority).

    Args:
        msrp_unit: The MSRP unit price to discount from.
        customer: Customer name (primary key).  If *None*, the current
            session user's linked Customer is resolved automatically.

    Returns:
        dict with keys:
            - tier_unit (float)
            - discount_amount (float)
            - discount_percentage (float)
            - pricing_rule_name (str | None)
            - customer_group (str | None)
    """
    fallback = {
        "tier_unit": round(msrp_unit, 2),
        "discount_amount": 0.0,
        "discount_percentage": 0.0,
        "pricing_rule_name": None,
        "customer_group": None,
    }

    if msrp_unit <= 0:
        return fallback

    # Resolve customer if not provided
    if not customer:
        customer = get_customer_for_session_user()

    if not customer:
        return fallback

    return apply_tier_rule(msrp_unit, *customer_tier_rule(customer))


def customer_tier_rule(customer: str | None) -> tuple[str | None, Any]:
    """``(customer_group, highest-priority selling Pricing Rule or None)`` for ``customer``.

    The lookup half of :func:`get_tier_price_for_customer`, for callers pricing many lines
    for one customer: look the rule up once, then :func:`apply_tier_rule` per line.
    """
    if not customer:
        return None, None

    # Resolve Customer Group
    customer_group = frappe.db.get_value("Customer", customer, "customer_group")
    if not customer_group:
        return None, None

    # Query active Pricing Rules for this Customer Group (selling side)
    pricing_rules = frappe.get_all(
        "Pricing Rule",
        filters={
            "disable": 0,
            "selling": 1,
            "applicable_for": "Customer Group",
            "customer_group": customer_group,
        },
        fields=[
            "name",
            "priority",
            "rate_or_discount",      # "Discount Percentage" | "Rate" | "Discount Amount"
            "discount_percentage",
            "rate",
            "discount_amount",
        ],
        order_by="priority desc, modified desc",
    )

    # Use the highest-priority rule
    return customer_group, (pricing_rules[0] if pricing_rules else None)


def apply_tier_rule(msrp_unit: float, customer_group: str | None, rule: Any) -> dict[str, Any]:
    """The tier price of ``msrp_unit`` under ``rule``, as :func:`get_tier_price_for_customer` returns it."""
    fallback = {
        "tier_unit": round(msrp_unit, 2),
        "discount_amount": 0.0,
        "discount_percentage": 0.0,
        "pricing_rule_name": None,
        "customer_group": None,
    }

    if msrp_unit <= 0 or not customer_group:
        return fallback

    if not rule:
        fallback["customer_group"] = customer_group
        return fallback

    tier_unit = msrp_unit
    pricing_rule_name = rule.name

    rule_type = (rule.rate_or_discount or "").strip()

    if rule_type == "Discount Percentage":
        pct = float(rule.discount_percentage or 0)
        tier_unit = msrp_unit * (1 - pct / 100)
    elif rule_type == "Rate":
        tier_unit = float(rule.rate or msrp_unit)
    elif rule_type == "Discount Amount":
        tier_unit = msrp_unit - float(rule.discount_amount or 0)

    # Ensure tier never goes below zero
    tier_unit = max(tier_unit, 0.0)

    discount_amount = msrp_unit - tier_unit
    discount_percentage = (discount_amount / msrp_unit * 100) if msrp_unit else 0.0

    return {
        "tier_unit": round(tier_unit, 2),
        "discount_amount": round(discount_amount, 2),
        "discount_percentage": round(discount_percentage, 2),
        "pricing_rule_name": pricing_rule_name,
        "customer_group": customer_group,
    }


# =============================================================================
# Stock Availability Helpers
# =============================================================================

def _is_privileged_user() -> bool:
    """Return True when the session user may see raw stock quantities."""
    user = frappe.session.user
    if not user or user == "Guest":
        return False
    from illumenate_lighting.illumenate_lighting.doctype.ill_project.ill_project import (
        _is_dealer_user,
        _is_internal_user,
    )
    return _is_dealer_user(user) or _is_internal_user(user)


# Stock scope lives in availability.scope (settings on ilL-Production-Settings, with
# the original "ilL-Stores" warehouse as the fallback). Re-exported here because
# portal callers and tests import these names from pricing_utils.
import illumenate_lighting.illumenate_lighting.api.availability.scope as _scope
from illumenate_lighting.illumenate_lighting.api.availability.scope import StockScopeUnavailable

PORTAL_STOCK_WAREHOUSE_NAME = _scope.LEGACY_WAREHOUSE_NAME
PORTAL_STOCK_COMPANY = _scope.DEFAULT_COMPANY


def portal_stock_company() -> str:
    """Use the approved company, independent of the ERP-wide default company."""
    return _scope.company()


def unavailable_stock() -> dict[str, Any]:
    """Unknown availability carries no quantities or implied shortages."""
    return {"all_in_stock": False, "items": [], "availability": "unknown", "scope": None}


def _eligible_warehouses() -> list[str]:
    """Warehouse names that count for portal availability (cached per request)."""
    return _scope.stock_warehouses()


def stock_scope_info() -> dict[str, Any]:
    """Describe how availability is calculated, for honest labelling in the UI."""
    warehouses = _eligible_warehouses()
    return {
        "basis": "available_now",
        "label": _("Available now (on hand minus reserved)"),
        "warehouse_scope": warehouses,
        "warehouse_scoped": True,
        "as_of": now_datetime(),
    }


def _available_qty_sql(item_placeholders: str) -> tuple[str, list[str]]:
    """SQL summing free qty (on hand minus ERPNext reservations) over eligible warehouses."""
    warehouses = _eligible_warehouses()
    if not warehouses:
        raise StockScopeUnavailable(_("Stock availability is unavailable: no eligible warehouse."))
    where = f"item_code IN ({item_placeholders})"
    where += " AND warehouse IN (" + ", ".join(["%s"] * len(warehouses)) + ")"
    sql = f"""SELECT item_code,
                    IFNULL(SUM({_scope.FREE_QTY_SQL}), 0) AS available_qty
               FROM `tabBin`
              WHERE {where}
              GROUP BY item_code"""
    return sql, warehouses


def _resolve_bundle_stock(item_codes: list[str]) -> dict[str, float]:
    """
    For any item codes that are Product Bundles, compute effective stock as
    ``min(floor(child_available / child_qty_per_bundle))`` across all children.

    Items that are *not* Product Bundles are omitted from the result.

    Returns:
        Mapping of bundle item_code → computed available qty.
    """
    if not item_codes:
        return {}

    placeholders = ", ".join(["%s"] * len(item_codes))
    bundle_children = frappe.db.sql(
        f"""SELECT pb.new_item_code AS bundle_item, pbi.item_code, pbi.qty
           FROM `tabProduct Bundle` pb
           JOIN `tabProduct Bundle Item` pbi ON pbi.parent = pb.name
           WHERE pb.new_item_code IN ({placeholders})
             AND pb.disabled = 0""",
        tuple(item_codes),
        as_dict=True,
    )

    if not bundle_children:
        return {}

    # Gather all child item codes for a single Bin query
    child_codes = list({r.item_code for r in bundle_children})
    child_placeholders = ", ".join(["%s"] * len(child_codes))
    child_sql, warehouses = _available_qty_sql(child_placeholders)
    child_rows = frappe.db.sql(
        child_sql,
        tuple(child_codes) + tuple(warehouses),
        as_dict=True,
    )
    child_stock = {r.item_code: flt(r.available_qty) for r in child_rows}

    # Compute effective stock per bundle
    bundle_stock: dict[str, float] = {}
    for row in bundle_children:
        child_avail = child_stock.get(row.item_code, 0.0)
        child_qty = flt(row.qty)
        if child_qty <= 0:
            kits = 0
        else:
            kits = math.floor(child_avail / child_qty)
        # Take min across all children of this bundle
        if row.bundle_item not in bundle_stock:
            bundle_stock[row.bundle_item] = kits
        else:
            bundle_stock[row.bundle_item] = min(bundle_stock[row.bundle_item], kits)

    return bundle_stock


def _bulk_stock_query(item_codes: list[str]) -> dict[str, float]:
    """
    Query ``tabBin`` for *available now* quantity (actual minus reserved) in the
    eligible portal warehouse(s).

    Product Bundle items (virtual items with no Bin entries) are automatically
    detected and their stock is computed from child component availability.

    Args:
        item_codes: List of distinct item codes.

    Returns:
        Mapping of item_code → available qty (float).
    """
    if not item_codes:
        return {}

    placeholders = ", ".join(["%s"] * len(item_codes))
    sql, warehouses = _available_qty_sql(placeholders)
    rows = frappe.db.sql(sql, tuple(item_codes) + tuple(warehouses), as_dict=True)

    stock_map: dict[str, float] = {r.item_code: flt(r.available_qty) for r in rows}
    # Ensure every requested item appears (even with 0)
    for ic in item_codes:
        stock_map.setdefault(ic, 0.0)

    # Resolve Product Bundle items → computed stock from children
    bundle_stock = _resolve_bundle_stock(item_codes)
    stock_map.update(bundle_stock)

    return stock_map


def _get_product_bundle_items(item_code: str) -> list[dict[str, Any]]:
    """
    Return the child items of a Product Bundle, or an empty list if the
    item is not a Product Bundle (or the bundle is disabled).

    Each returned dict has keys: ``item_code``, ``qty``, ``uom``.
    """
    if not item_code:
        return []

    bundle_name = frappe.db.get_value(
        "Product Bundle",
        {"new_item_code": item_code, "disabled": 0},
        "name",
    )
    if not bundle_name:
        return []

    rows = frappe.get_all(
        "Product Bundle Item",
        filters={"parent": bundle_name},
        fields=["item_code", "qty", "uom"],
        order_by="idx asc",
    )
    return [r for r in rows if r.get("item_code") and flt(r.get("qty")) > 0]


def _expand_product_bundles(
    components: list[tuple[str, str, float, str]],
) -> list[tuple[str, str, float, str]]:
    """
    Expand any Product Bundle items in *components* into their child items.

    For each component whose ``item_code`` is a Product Bundle, the single
    entry is replaced by one entry per bundle child.  The child quantity is
    multiplied by the parent required quantity so the stock check is correct.

    Non-bundle items pass through unchanged.

    Args:
        components: List of ``(component_type, item_code, qty_required, uom)`` tuples.

    Returns:
        New list of component tuples with bundles expanded.
    """
    expanded: list[tuple[str, str, float, str]] = []

    for comp_type, item_code, qty_req, uom in components:
        bundle_items = _get_product_bundle_items(item_code)
        if bundle_items:
            for bi in bundle_items:
                child_qty = flt(bi["qty"]) * flt(qty_req)
                child_uom = bi.get("uom") or uom
                child_label = f"{comp_type} [{bi['item_code']}]"
                expanded.append((child_label, bi["item_code"], child_qty, child_uom))
        else:
            expanded.append((comp_type, item_code, qty_req, uom))

    return expanded


def fixture_components(cf) -> list[tuple[str, str, float, str]]:
    """Component demand for ONE unit of a configured fixture.

    Single source for both the single-fixture and batch stock paths, so they
    cannot disagree (e.g. on ``include_power_supply``). Returns
    ``[(component_type, item_code, qty_per_unit, uom), ...]`` with Product
    Bundles already expanded.
    """
    if cf.get("build_schema_version") == 2:
        from illumenate_lighting.illumenate_lighting.api.linear_build import snapshot
        return _expand_product_bundles([
            ("Build component", row["item_code"], row["qty"], row["stock_uom"])
            for row in snapshot(cf)["components"]
        ])
    from illumenate_lighting.illumenate_lighting.api.manufacturing_generator import (
        _calculate_endcap_quantities,
        _calculate_lens_quantity,
        _calculate_mounting_quantity,
        _calculate_profile_quantity,
        _calculate_tape_material_length,
        _get_tape_item,
    )

    components: list[tuple[str, str, float, str]] = []

    if cf.profile_item:
        qty = _calculate_profile_quantity(cf)
        if qty > 0:
            components.append(("Profile", cf.profile_item, qty, "Nos"))

    if cf.lens_item:
        qty = _calculate_lens_quantity(cf)
        if qty > 0:
            components.append(("Lens", cf.lens_item, qty, "Nos"))

    endcap_counts = _calculate_endcap_quantities(cf)
    if endcap_counts.get("feed_through_qty", 0) > 0 and cf.endcap_item_start:
        components.append(("Endcap (Start)", cf.endcap_item_start, endcap_counts["feed_through_qty"], "Nos"))
    if endcap_counts.get("solid_qty", 0) > 0 and cf.endcap_item_end:
        components.append(("Endcap (End)", cf.endcap_item_end, endcap_counts["solid_qty"], "Nos"))

    if cf.mounting_item:
        qty = _calculate_mounting_quantity(cf)
        if qty > 0:
            components.append(("Mounting Accessory", cf.mounting_item, qty, "Nos"))

    tape_item = _get_tape_item(cf)
    if tape_item:
        # Every parallel strip in the extrusion draws on tape stock.
        total_tape_mm = _calculate_tape_material_length(cf)
        tape_length_ft = total_tape_mm / 304.8
        if tape_length_ft > 0:
            components.append(("LED Tape", tape_item, round(tape_length_ft, 2), "Foot"))

    # TODO: re-enable leader cables when ready to include in stock availability
    # if cf.leader_item:
    #     leader_qty = cf.runs_count or 1
    #     components.append(("Leader Cable", cf.leader_item, leader_qty, "Nos"))

    if cf.drivers and getattr(cf, "include_power_supply", 1):
        for driver in cf.drivers:
            if driver.driver_item and (driver.driver_qty or 0) > 0:
                components.append(("Driver", driver.driver_item, driver.driver_qty, "Nos"))

    return _expand_product_bundles(components) if components else []


def get_bom_stock_availability(configured_fixture_id: str) -> dict[str, Any]:
    """
    Check stock for every BOM component of a configured fixture.

    Mirrors the BOM roles from ``manufacturing_generator._create_or_get_bom()``:
    profile, lens, endcap-start, endcap-end, mounting, tape, drivers.

    Access control:
        - Guests see only ``is_sufficient`` booleans per item.
        - Dealers / internal users also see ``qty_required`` and ``qty_available``.

    Args:
        configured_fixture_id: Name of an ``ilL-Configured-Fixture`` document.

    Returns:
        dict: ``{all_in_stock: bool, items: [...]}``.
    """
    if not configured_fixture_id or not frappe.db.exists("ilL-Configured-Fixture", configured_fixture_id):
        return {"all_in_stock": False, "items": []}

    cf = frappe.get_doc("ilL-Configured-Fixture", configured_fixture_id)
    return _compute_stock_for_fixture(cf)


def _compute_stock_for_fixture(cf) -> dict[str, Any]:
    """
    Core logic shared by single-fixture and batch-fixture stock checks.

    Accepts an already-loaded ``ilL-Configured-Fixture`` document.
    """
    components = fixture_components(cf)
    if not components:
        return {"all_in_stock": False, "items": [], "availability": "unknown"}

    # Batch stock query
    distinct_items = list({c[1] for c in components})
    try:
        stock_map = _bulk_stock_query(distinct_items)
        scope = stock_scope_info()
    except StockScopeUnavailable:
        return unavailable_stock()

    # Build result items
    show_qty = _is_privileged_user()
    items: list[dict[str, Any]] = []
    all_ok = True

    for comp_type, item_code, qty_req, uom in components:
        qty_avail = stock_map.get(item_code, 0.0)
        sufficient = qty_avail >= qty_req
        if not sufficient:
            all_ok = False

        entry: dict[str, Any] = {
            "component_type": comp_type,
            "item_code": item_code,
            "is_sufficient": sufficient,
        }
        if show_qty:
            entry["qty_required"] = qty_req
            entry["qty_available"] = qty_avail

        items.append(entry)

    return {
        "all_in_stock": all_ok,
        "items": items,
        "availability": "available" if all_ok else "partial",
        "scope": scope,
    }


def get_bom_stock_for_items(items: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Check stock for an ad-hoc list of items (e.g. accessories).

    Each element in *items* must have ``item_code`` (str) and ``qty`` (number).

    If an item is a Product Bundle, the bundle is expanded into its child
    items and stock is checked for each child instead.

    Returns:
        dict: ``{all_in_stock: bool, items: [...]}``.
    """
    if not items:
        return {"all_in_stock": True, "items": []}

    # Expand Product Bundles into child items
    expanded_items: list[dict[str, Any]] = []
    for it in items:
        ic = it.get("item_code", "")
        qty_req = flt(it.get("qty", 0))
        bundle_children = _get_product_bundle_items(ic)
        if bundle_children:
            for bi in bundle_children:
                expanded_items.append({
                    "item_code": bi["item_code"],
                    "qty": flt(bi["qty"]) * qty_req,
                })
        else:
            expanded_items.append(it)

    distinct_codes = list({it["item_code"] for it in expanded_items if it.get("item_code")})
    try:
        stock_map = _bulk_stock_query(distinct_codes)
    except StockScopeUnavailable:
        return unavailable_stock()

    show_qty = _is_privileged_user()
    result_items: list[dict[str, Any]] = []
    all_ok = True

    for it in expanded_items:
        ic = it.get("item_code", "")
        qty_req = flt(it.get("qty", 0))
        qty_avail = stock_map.get(ic, 0.0)
        sufficient = qty_avail >= qty_req
        if not sufficient:
            all_ok = False

        entry: dict[str, Any] = {
            "item_code": ic,
            "is_sufficient": sufficient,
        }
        if show_qty:
            entry["qty_required"] = qty_req
            entry["qty_available"] = qty_avail

        result_items.append(entry)

    return {"all_in_stock": all_ok, "items": result_items}


MAX_STOCK_API_ITEMS = 50


@frappe.whitelist()
def get_bom_stock_for_items_api(items_json: str) -> dict[str, Any]:
    """
    Authenticated API endpoint wrapping :func:`get_bom_stock_for_items`.

    Input is capped so the endpoint cannot be used to probe the whole catalog.

    Args:
        items_json: JSON array of ``{item_code, qty}`` objects.

    Returns:
        dict: ``{all_in_stock, items}``.
    """
    import json

    if frappe.session.user == "Guest":
        frappe.throw(_("Please log in to check stock availability"), frappe.PermissionError)

    try:
        items = json.loads(items_json) if isinstance(items_json, str) else items_json
    except (json.JSONDecodeError, TypeError):
        return {"all_in_stock": False, "items": [], "error": _("Invalid JSON")}

    if not isinstance(items, list):
        return {"all_in_stock": False, "items": [], "error": _("Expected a list of items")}
    if len(items) > MAX_STOCK_API_ITEMS:
        return {
            "all_in_stock": False,
            "items": [],
            "error": _("At most {0} items can be checked at once").format(MAX_STOCK_API_ITEMS),
        }

    clean: list[dict[str, Any]] = []
    for it in items:
        if not isinstance(it, dict) or not isinstance(it.get("item_code"), str):
            return {"all_in_stock": False, "items": [], "error": _("Each item needs an item_code")}
        qty = flt(it.get("qty", 0))
        if qty <= 0:
            return {"all_in_stock": False, "items": [], "error": _("Quantities must be positive")}
        clean.append({"item_code": it["item_code"][:140], "qty": qty})

    return get_bom_stock_for_items(clean)


def batch_stock_for_schedule_lines(line_specs: list[dict[str, Any]]) -> dict[str, Any]:
    """Schedule-level availability: aggregate demand, then allocate in line order.

    Each spec: ``{"key": <stable line key>, "qty": <line qty>,
    "components": [(component_type, item_code, qty_per_unit, uom), ...]}``.
    Component demand is multiplied by the line quantity and shared components
    across lines compete for the same available stock, so ten fixtures that
    each need one profile are no longer "all in stock" because one exists.

    Returns ``{"lines": {key: availability_dict}, "shortages": [...], "scope": {...}}``.
    """
    item_codes: set[str] = set()
    for spec in line_specs:
        for _ctype, item_code, _qty, _uom in spec.get("components") or []:
            item_codes.add(item_code)

    try:
        stock_map = _bulk_stock_query(list(item_codes)) if item_codes else {}
        scope = stock_scope_info() if item_codes else None
    except StockScopeUnavailable:
        return {"lines": {spec["key"]: unavailable_stock() for spec in line_specs}, "shortages": [], "scope": None}
    remaining = dict(stock_map)
    demand: dict[str, float] = {}
    show_qty = _is_privileged_user()

    lines: dict[Any, dict[str, Any]] = {}
    for spec in line_specs:
        components = spec.get("components") or []
        line_qty = flt(spec.get("qty")) or 1
        if not components:
            lines[spec["key"]] = {"all_in_stock": False, "items": [], "availability": "unknown"}
            continue

        items: list[dict[str, Any]] = []
        all_ok = True
        for comp_type, item_code, qty_per_unit, _uom in components:
            qty_req = flt(qty_per_unit) * line_qty
            demand[item_code] = demand.get(item_code, 0.0) + qty_req
            available_for_line = remaining.get(item_code, 0.0)
            sufficient = available_for_line >= qty_req
            remaining[item_code] = available_for_line - qty_req
            if not sufficient:
                all_ok = False
            entry: dict[str, Any] = {
                "component_type": comp_type,
                "item_code": item_code,
                "is_sufficient": sufficient,
            }
            if show_qty:
                entry["qty_required"] = qty_req
                entry["qty_available"] = max(available_for_line, 0.0)
                entry["qty_available_total"] = stock_map.get(item_code, 0.0)
            items.append(entry)

        lines[spec["key"]] = {
            "all_in_stock": all_ok,
            "items": items,
            "availability": "available" if all_ok else "partial",
        }

    shortages = []
    for item_code, required in demand.items():
        available = stock_map.get(item_code, 0.0)
        if required > available:
            shortage: dict[str, Any] = {"item_code": item_code}
            if show_qty:
                shortage.update({"required": required, "available": available, "shortage": required - available})
            shortages.append(shortage)

    result = {"lines": lines, "shortages": shortages, "scope": scope}
    _annotate_for_portal(line_specs, stock_map, result)
    return result


def _annotate_for_portal(line_specs, stock_map, result) -> None:
    """Dealer status and week-rounded ETAs when the portal switch is on (adds keys only)."""
    import illumenate_lighting.illumenate_lighting.api.availability.portal as portal_availability

    try:
        if portal_availability.enabled():
            portal_availability.annotate_schedule(line_specs, stock_map, result)
    except Exception:
        # Optional detail: the schedule keeps its existing stock view.
        frappe.log_error(title="Portal availability ETA failed", message=frappe.get_traceback())


def batch_stock_for_fixtures(configured_fixture_ids: list[str]) -> dict[str, dict[str, Any]]:
    """
    Batch-check stock for multiple configured fixtures with a single Bin query.

    Per-fixture (single unit) view; use :func:`batch_stock_for_schedule_lines`
    when line quantities and shared demand matter.

    Args:
        configured_fixture_ids: List of ``ilL-Configured-Fixture`` names.

    Returns:
        Mapping of configured_fixture_id → stock availability dict.
    """
    if not configured_fixture_ids:
        return {}

    fixture_components_map: dict[str, list[tuple[str, str, float, str]]] = {}
    for cf_id in configured_fixture_ids:
        if cf_id in fixture_components_map or not frappe.db.exists("ilL-Configured-Fixture", cf_id):
            continue
        fixture_components_map[cf_id] = fixture_components(frappe.get_doc("ilL-Configured-Fixture", cf_id))

    if not fixture_components_map:
        return {}

    all_item_codes = {item_code for comps in fixture_components_map.values() for _, item_code, _, _ in comps}
    try:
        stock_map = _bulk_stock_query(list(all_item_codes))
    except StockScopeUnavailable:
        return {cf_id: unavailable_stock() for cf_id in fixture_components_map}

    show_qty = _is_privileged_user()
    results: dict[str, dict[str, Any]] = {}

    for cf_id, comps in fixture_components_map.items():
        if not comps:
            results[cf_id] = {"all_in_stock": False, "items": [], "availability": "unknown"}
            continue

        items_list: list[dict[str, Any]] = []
        all_ok = True
        for comp_type, item_code, qty_req, uom in comps:
            qty_avail = stock_map.get(item_code, 0.0)
            sufficient = qty_avail >= qty_req
            if not sufficient:
                all_ok = False
            entry: dict[str, Any] = {
                "component_type": comp_type,
                "item_code": item_code,
                "is_sufficient": sufficient,
            }
            if show_qty:
                entry["qty_required"] = qty_req
                entry["qty_available"] = qty_avail
            items_list.append(entry)

        results[cf_id] = {
            "all_in_stock": all_ok,
            "items": items_list,
            "availability": "available" if all_ok else "partial",
        }

    return results
