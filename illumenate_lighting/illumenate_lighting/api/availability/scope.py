# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Which warehouses count when we promise stock.

The warehouses are listed on ilL-Production-Settings > Availability:

- Rows with role "Stock" are raw-material (and loose stock) warehouses that may be
  promised.
- Rows with role "Finished Goods" count only finished configured Items ("ship from
  stock").

With no Stock rows, the original portal rule applies: the warehouse whose
``warehouse_name`` is ``ilL-Stores`` in the portal stock company. If that is missing
too, ``StockScopeUnavailable`` is raised and callers show "unknown", never numbers.
Work in progress and transit are never in scope.
"""

import frappe
from frappe import _

SETTINGS = "ilL-Production-Settings"
CHILD = "ilL-Child-Availability-Warehouse"
TABLE_FIELD = "availability_warehouses"
ROLE_STOCK = "Stock"
ROLE_FINISHED = "Finished Goods"

# Original portal decision, kept as the fallback when nothing is configured.
LEGACY_WAREHOUSE_NAME = "ilL-Stores"
DEFAULT_COMPANY = "ilLumenate Lighting"

# Free = on hand minus every ERPNext reservation (sales orders and packed items,
# submitted Work Orders, production plans, subcontracting). Used by every caller so
# the desk tab, boards and portal agree.
FREE_QTY_SQL = (
	"actual_qty - IFNULL(reserved_qty, 0) - IFNULL(reserved_qty_for_production, 0)"
	" - IFNULL(reserved_qty_for_production_plan, 0) - IFNULL(reserved_qty_for_sub_contract, 0)"
)


class StockScopeUnavailable(frappe.ValidationError):
	"""The approved stock scope is not configured; optional views may continue."""


def company() -> str:
	"""Company for the legacy fallback scope (site config wins over the default)."""
	return frappe.conf.get("ill_portal_stock_company") or DEFAULT_COMPANY


def _configured(role: str) -> list[str]:
	"""Warehouses listed in settings for ``role``, in row order (empty before migrate)."""
	try:
		return frappe.get_all(
			CHILD,
			filters={"parent": SETTINGS, "parenttype": SETTINGS, "parentfield": TABLE_FIELD, "role": role},
			pluck="warehouse",
			order_by="idx asc",
		)
	except Exception as exc:
		# The child table only exists after migrate; anything else is a real failure.
		if frappe.db.is_table_missing(exc):
			return []
		raise


def _usable(names: list[str]) -> list[str]:
	if not names:
		return []
	return frappe.get_all(
		"Warehouse",
		filters={"name": ["in", list(names)], "is_group": 0, "disabled": 0},
		pluck="name",
	)


def stock_warehouses() -> list[str]:
	"""Warehouses whose free stock may be promised (cached per request)."""
	cached = getattr(frappe.local, "_ill_portal_warehouses", None)
	if cached is not None:
		return cached
	configured = _configured(ROLE_STOCK)
	if configured:
		names = _usable(configured)
	else:
		names = frappe.get_all(
			"Warehouse",
			filters={
				"warehouse_name": LEGACY_WAREHOUSE_NAME,
				"company": company(),
				"is_group": 0,
				"disabled": 0,
			},
			pluck="name",
		)
	if not names:
		raise StockScopeUnavailable(
			_(
				"Stock availability is unavailable: list the stock warehouses under Availability "
				"in ilL-Production-Settings (or configure ilL-Stores for the portal stock company)."
			)
		)
	frappe.local._ill_portal_warehouses = names
	return names


def finished_goods_warehouses() -> list[str]:
	"""Warehouses where finished configured Items count as "ship from stock"."""
	cached = getattr(frappe.local, "_ill_fg_warehouses", None)
	if cached is not None:
		return cached
	names = _usable(_configured(ROLE_FINISHED))
	frappe.local._ill_fg_warehouses = names
	return names


def describe() -> dict:
	"""Scope for honest labelling; raises ``StockScopeUnavailable`` when missing."""
	return {"warehouses": stock_warehouses(), "finished_goods_warehouses": finished_goods_warehouses()}
