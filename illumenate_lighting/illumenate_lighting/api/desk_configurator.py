# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Desk "Configure & Add Fixture" backend.

Server builds, client inserts: every write that is independent of the
transaction (configured record, Item, BOM or Product Bundle, MSRP Item Price
and the fixture-schedule line) happens here, and a ``row_values`` dict is
returned for the desk form to insert with ``frm.add_child('items', values)``.
That keeps the tool usable on brand-new, unsaved documents.

Parents:

* Quotation / Sales Order: selling rows priced from MSRP, optionally linked
  to a project fixture schedule.
* Purchase Order / Request for Quotation / Material Request: document-only
  rows for configured builds that are not made yet. No fixture schedule; the
  rows carry ERPNext's own buying / stock defaults for the built Item.
* Work Order: one build. ``header_values`` set the production Item, its BOM
  and the quantity instead of adding rows.

Internal users only — dealers never use the desk tool (see
``_require_internal_user``).
"""

from __future__ import annotations

import json
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, nowdate

from illumenate_lighting.illumenate_lighting.api import led_sheet_configurator, tape_neon_configurator
from illumenate_lighting.illumenate_lighting.api.build_artifacts import atomic_build
from illumenate_lighting.illumenate_lighting.api.configuration_contract import (
	canonical_json,
	finite_number,
	segment_list,
)
from illumenate_lighting.illumenate_lighting.api.configured_product_builder import (
	_coerce_dict,
	_dispatch_save,
	_ensure_fixture_artifacts,
	_ensure_tape_neon_artifacts,
	_error_text_from_messages,
	_fixture_payload_from_portal_selections,
	_tape_neon_payload_from_portal_selections,
)
from illumenate_lighting.illumenate_lighting.api.manufacturing_generator import (
	_configured_doc_msrp,
	ensure_configured_item_price,
)
from illumenate_lighting.illumenate_lighting.api.quote_order_configurator import (
	PRODUCT_TYPE_COB_TAPE,
	PRODUCT_TYPE_FIXTURE,
	PRODUCT_TYPE_NEON,
	PRODUCT_TYPE_SHEET,
	PRODUCT_TYPE_TAPE,
	_apply_artifact_to_row,
	_ensure_configured_artifacts,
	_normalize_product_type,
	_serialize_json,
	_set_child_value,
)
from illumenate_lighting.illumenate_lighting.api.webflow_schedule import (
	_get_next_fixture_type_id,
)
from illumenate_lighting.illumenate_lighting.doctype.ill_project.ill_project import (
	has_permission as project_has_permission,
)
from illumenate_lighting.illumenate_lighting.doctype.ill_project_fixture_schedule.ill_project_fixture_schedule import (
	EDITABLE_STATUSES,
)
from illumenate_lighting.illumenate_lighting.doctype.ill_project_fixture_schedule.ill_project_fixture_schedule import (
	has_permission as schedule_has_permission,
)
from illumenate_lighting.illumenate_lighting.portal.desk_build_receipt import idempotent
from illumenate_lighting.illumenate_lighting.portal.site_flags import fixture_groups_enabled

SCHEDULE_PARENT_DOCTYPES = {"Quotation", "Sales Order"}
# Document-only parents: configured builds listed on a purchasing / stock document.
LINE_PARENT_DOCTYPES = {"Purchase Order", "Request for Quotation", "Material Request"}
WORK_ORDER = "Work Order"
PARENT_DOCTYPES = SCHEDULE_PARENT_DOCTYPES | LINE_PARENT_DOCTYPES | {WORK_ORDER}
VARIANT_ORIGINS = {
	"Quotation": "Quotation Tool",
	"Sales Order": "Sales Order Tool",
	"Purchase Order": "Purchasing Tool",
	"Request for Quotation": "Purchasing Tool",
	"Material Request": "Purchasing Tool",
	WORK_ORDER: "Work Order Tool",
}
SCHEDULE_DOCTYPE = "ilL-Project-Fixture-Schedule"
PROJECT_DOCTYPE = "ilL-Project"
EDITABLE_SCHEDULE_STATUSES = tuple(EDITABLE_STATUSES)
DESK_PRODUCT_TYPES = (
	PRODUCT_TYPE_FIXTURE,
	PRODUCT_TYPE_TAPE,
	PRODUCT_TYPE_COB_TAPE,
	PRODUCT_TYPE_NEON,
	PRODUCT_TYPE_SHEET,
)
# Catalog families: a validated choice resolves to existing Items, so there is
# no configured record, BOM or generated Item to build.
PRODUCT_TYPE_KIT = "Extrusion Kit"
PRODUCT_TYPE_DRIVER = "Driver"
PRODUCT_TYPE_CONTROLLER = "Controller"
# Vendor-built linear fixtures sold in set lengths (a Pre-Assembled ilL-Fixture-Template): one
# Stock Variant's purchased Item, scheduled like a power supply.
PRODUCT_TYPE_STOCK_FIXTURE = "Pre-Assembled Linear"
CATALOG_PRODUCT_TYPES = (PRODUCT_TYPE_KIT, PRODUCT_TYPE_DRIVER, PRODUCT_TYPE_CONTROLLER, PRODUCT_TYPE_STOCK_FIXTURE)
CATALOG_PRODUCT_TYPE_ALIASES = {
	"extrusion kit": PRODUCT_TYPE_KIT,
	"extrusion kits": PRODUCT_TYPE_KIT,
	"kit": PRODUCT_TYPE_KIT,
	"driver": PRODUCT_TYPE_DRIVER,
	"drivers": PRODUCT_TYPE_DRIVER,
	"power supply": PRODUCT_TYPE_DRIVER,
	"power supplies": PRODUCT_TYPE_DRIVER,
	"controller": PRODUCT_TYPE_CONTROLLER,
	"controllers": PRODUCT_TYPE_CONTROLLER,
	"pre-assembled linear": PRODUCT_TYPE_STOCK_FIXTURE,
	"pre-assembled": PRODUCT_TYPE_STOCK_FIXTURE,
}
DEFAULT_SCHEDULE_NAME = "Main Schedule"
SCHEDULE_LINE_SAVEPOINT = "ill_desk_cfg_line"

# Child-row keys that must never be handed back to ``frm.add_child``.
ROW_VALUE_EXCLUDED_KEYS = {
	"name",
	"idx",
	"parent",
	"parentfield",
	"parenttype",
	"doctype",
	"docstatus",
	"owner",
	"creation",
	"modified",
	"modified_by",
	"__islocal",
	"__unsaved",
	"__run_link_triggers",
}

# Header fields the client may pass so pricing runs with the document's context.
SAFE_HEADER_FIELDS = (
	"customer",
	"party_name",
	"quotation_to",
	"company",
	"currency",
	"price_list_currency",
	"selling_price_list",
	"conversion_rate",
	"plc_conversion_rate",
	"transaction_date",
	"delivery_date",
	"customer_group",
	"territory",
	"ignore_pricing_rule",
	# Purchasing / stock parents.
	"supplier",
	"buying_price_list",
	"schedule_date",
	"set_warehouse",
	"material_request_type",
)


# ═══════════════════════════════════════════════════════════════════════
# GUARDS
# ═══════════════════════════════════════════════════════════════════════


def _require_internal_user(parent_doctype: str | None = None) -> None:
	"""The desk tool is for ilLumenate staff only; dealers use the portal.

	Selling documents need a sales role. Purchasing and manufacturing
	documents are open to any enabled Desk (System User) account; the parent's
	own write permission (``_require_parent_doctype``) decides who may edit them.
	"""
	from illumenate_lighting.illumenate_lighting.portal.staff import allowed

	if allowed("sales"):
		return
	if parent_doctype and parent_doctype not in SCHEDULE_PARENT_DOCTYPES and parent_doctype in PARENT_DOCTYPES:
		user = frappe.session.user
		account = frappe.db.get_value("User", user, ["enabled", "user_type"], as_dict=True) if user != "Guest" else None
		if account and cint(account.enabled) and account.user_type == "System User":
			return
	frappe.throw(_("The desk configurator is available to internal users only."), frappe.PermissionError)


def _require_parent_doctype(parent_doctype: str) -> None:
	if parent_doctype not in PARENT_DOCTYPES:
		frappe.throw(
			_("Configured products can be added to Quotations, Sales Orders, Purchase Orders, "
			"Requests for Quotation, Material Requests and Work Orders only.")
		)
	if not frappe.has_permission(parent_doctype, "write"):
		frappe.throw(_("You do not have write permission on {0}.").format(parent_doctype), frappe.PermissionError)


def uses_schedule(parent_doctype: str) -> bool:
	"""Only selling documents link configured lines to a project fixture schedule."""
	return parent_doctype in SCHEDULE_PARENT_DOCTYPES


def _product_types_for(parent_doctype: str) -> tuple[str, ...]:
	"""Families the dialog offers: a Work Order makes one configured build, never a catalog part."""
	if parent_doctype == WORK_ORDER:
		return DESK_PRODUCT_TYPES
	return (*DESK_PRODUCT_TYPES, *CATALOG_PRODUCT_TYPES)


def _error(message: str, **extra) -> dict[str, Any]:
	result = {"success": False, "error": message}
	result.update(extra)
	return result


def _schedule_summary(schedule) -> dict[str, Any]:
	project_name = None
	if schedule.ill_project:
		project_name = frappe.db.get_value(PROJECT_DOCTYPE, schedule.ill_project, "project_name")
	return {
		"name": schedule.name,
		"schedule_name": schedule.schedule_name,
		"status": schedule.status,
		"is_locked": cint(schedule.get("is_locked")),
		"is_editable": _schedule_is_editable(schedule),
		"ill_project": schedule.ill_project,
		"project_name": project_name or schedule.ill_project,
		"customer": schedule.customer,
		"version": schedule.get("version") or 1,
		"modified": str(schedule.modified),
	}


def _schedule_is_editable(schedule) -> bool:
	return not cint(schedule.get("is_locked")) and schedule.status in EDITABLE_SCHEDULE_STATUSES


def _schedule_not_editable_reason(schedule) -> str:
	if cint(schedule.get("is_locked")):
		return _("Fixture Schedule {0} is locked. Create a new version to keep configuring.").format(schedule.name)
	return _(
		"Fixture Schedule {0} is {1}; only DRAFT or READY schedules accept new lines. "
		"Create a new version to keep configuring."
	).format(schedule.name, schedule.status)


def _load_schedule(schedule_name: str | None, ptype: str = "write"):
	"""Return ``(schedule_doc, error_dict)``; exactly one is set."""
	if not schedule_name:
		return None, _error(_("Please select a Fixture Schedule."))
	if not frappe.db.exists(SCHEDULE_DOCTYPE, schedule_name):
		return None, _error(_("Fixture Schedule {0} was not found.").format(schedule_name))
	schedule = frappe.get_doc(SCHEDULE_DOCTYPE, schedule_name)
	if not schedule_has_permission(schedule, ptype, frappe.session.user):
		return None, _error(_("You do not have {0} permission on Fixture Schedule {1}.").format(ptype, schedule_name))
	return schedule, None


def _coerce_list(value) -> list:
	if value is None or value == "":
		return []
	if isinstance(value, str):
		try:
			value = json.loads(value)
		except json.JSONDecodeError:
			return []
	return list(value) if isinstance(value, (list, tuple, set)) else []


def _next_fixture_type(schedule, used_ids) -> str:
	"""Next free ``L1``-style id across the schedule lines and the form rows."""
	existing = {str(v).strip() for v in used_ids or [] if v}
	for line in (getattr(schedule, "lines", None) or []) if schedule else []:
		if line.line_id:
			existing.add(line.line_id.strip())

	probe = frappe._dict(lines=[frappe._dict(line_id=v) for v in existing])
	return _get_next_fixture_type_id(probe)


# ═══════════════════════════════════════════════════════════════════════
# BOOTSTRAP / PICKERS
# ═══════════════════════════════════════════════════════════════════════


@frappe.whitelist()
def get_desk_context(
	parent_doctype: str,
	customer: str | None = None,
	linked_schedule: str | None = None,
) -> dict[str, Any]:
	"""Bootstrap payload for the dialog's project/schedule step."""
	_require_internal_user(parent_doctype)
	_require_parent_doctype(parent_doctype)
	if not uses_schedule(parent_doctype):
		# Document-only parents skip the project step and build no schedule line.
		return {
			"success": True,
			"customer": customer,
			"linked_schedule": None,
			"linked_missing": None,
			"projects": [],
			"product_types": [{"value": pt, "label": _(pt)} for pt in _product_types_for(parent_doctype)],
			"groups_enabled": fixture_groups_enabled() and parent_doctype != WORK_ORDER,
			"can_create_project": False,
			"can_create_schedule": False,
		}

	linked = None
	linked_missing = None
	if linked_schedule and not frappe.db.exists(SCHEDULE_DOCTYPE, linked_schedule):
		# The document names a schedule that was deleted: let staff pick another.
		linked_missing, linked_schedule = linked_schedule, None
	if linked_schedule:
		schedule, err = _load_schedule(linked_schedule, "read")
		if err:
			return err
		linked = _schedule_summary(schedule)
		linked["can_write"] = schedule_has_permission(schedule, "write", frappe.session.user)
		linked["not_editable_reason"] = None if linked["is_editable"] else _schedule_not_editable_reason(schedule)
		customer = customer or schedule.customer

	filters: dict[str, Any] = {"is_active": 1}
	if customer:
		filters["customer"] = customer
	projects = frappe.get_all(
		PROJECT_DOCTYPE,
		filters=filters,
		fields=["name", "project_name", "customer"],
		order_by="project_name asc",
		limit=500,
	)

	return {
		"success": True,
		"customer": customer,
		"linked_schedule": linked,
		"linked_missing": linked_missing,
		"projects": [
			{"value": p.name, "label": p.project_name or p.name, "customer": p.customer} for p in projects
		],
		"product_types": [{"value": pt, "label": _(pt)} for pt in (*DESK_PRODUCT_TYPES, *CATALOG_PRODUCT_TYPES)],
		"groups_enabled": fixture_groups_enabled(),
		"can_create_project": bool(frappe.has_permission(PROJECT_DOCTYPE, "create")),
		"can_create_schedule": bool(frappe.has_permission(SCHEDULE_DOCTYPE, "create")),
	}


def _initial_request(line) -> dict[str, Any] | None:
	"""A line's saved configurator request, or ``None`` when it cannot be rebuilt.

	One line whose configured record was deleted or whose stored request is
	unreadable must not stop the whole schedule from loading; that line just
	opens the configurator empty.
	"""
	from illumenate_lighting.illumenate_lighting.portal.configuration_reopen import for_line

	try:
		return for_line(line)
	except Exception:
		frappe.log_error(
			title=f"Desk configurator: could not reopen schedule line {line.get('name')}",
			message=frappe.get_traceback(),
		)
		return None


@frappe.whitelist()
def get_schedule_picker_data(
	schedule: str, used_json: str | list | None = None, row_lines_json: str | list | None = None
) -> dict[str, Any]:
	"""Lines, distinct locations and the next free fixture type for a schedule.

	``row_lines_json`` lists the form's ``ill_schedule_line_id`` values;
	``line_aliases`` maps the ones left over from an earlier version of this
	schedule to the line that replaced them, so the form can relink its rows.
	"""
	_require_internal_user()
	doc, err = _load_schedule(schedule, "read")
	if err:
		return err

	from illumenate_lighting.illumenate_lighting.api.schedule_sync import stale_line_map

	lines = []
	locations: list[str] = []
	for idx, line in enumerate(doc.lines or []):
		if line.location and line.location not in locations:
			locations.append(line.location)
		lines.append({
			"idx": idx,
			"name": line.name,
			"line_key": line.get("line_key") or line.name,
			"line_id": line.line_id or f"Line {idx + 1}",
			"location": line.location or "",
			"qty": line.qty or 1,
			"notes": line.notes or "",
			"manufacturer_type": line.manufacturer_type or "ILLUMENATE",
			"product_type": line.product_type or None,
			"configuration_status": line.configuration_status or "Pending",
			"configured_fixture": line.configured_fixture or None,
			"configured_tape_neon": line.configured_tape_neon or None,
			"configured_group": line.get("configured_group"),
			"configured_led_sheet": line.get("configured_led_sheet"),
			"initial_request": _initial_request(line),
			"ill_item_code": line.ill_item_code or None,
			"is_pending": _line_is_pending(line),
			"summary": _line_summary(line),
		})

	summary = _schedule_summary(doc)
	summary.update({
		"success": True,
		"can_write": schedule_has_permission(doc, "write", frappe.session.user),
		"not_editable_reason": None if summary["is_editable"] else _schedule_not_editable_reason(doc),
		"lines": lines,
		"locations": locations,
		"next_fixture_type": _next_fixture_type(doc, _coerce_list(used_json)),
		"line_aliases": stale_line_map(doc, [str(v) for v in _coerce_list(row_lines_json) if v]),
	})
	return summary


def _line_is_pending(line) -> bool:
	"""A line the desk tool may configure in place without destroying data."""
	if line.manufacturer_type == "OTHER":
		return True
	if line.manufacturer_type == "ACCESSORY":
		return False
	return (line.configuration_status or "Pending") != "Configured" and not (
		line.get("configured_group") or line.configured_fixture or line.configured_tape_neon or line.get("configured_led_sheet")
	)


def _line_summary(line) -> str:
	if line.manufacturer_type == "OTHER":
		bits = [b for b in (line.manufacturer_name, line.fixture_model_number) if b]
		return " ".join(bits) or _("Other manufacturer")
	if line.manufacturer_type == "ACCESSORY":
		return line.accessory_item_name or line.accessory_item or _("Accessory")
	if any(line.get(k) for k in ("configured_group", "configured_fixture", "configured_tape_neon", "configured_led_sheet")):
		return line.ill_item_code or line.get("configured_group") or line.configured_fixture or line.configured_tape_neon or line.get("configured_led_sheet")
	return _("{0} (Pending)").format(line.product_type or _("ilLumenate"))


@frappe.whitelist()
def get_next_fixture_type(
	schedule: str | None = None, used_json: str | list | None = None, parent_doctype: str | None = None
) -> str:
	"""Next free fixture type across the schedule and ids already used on the form."""
	_require_internal_user(parent_doctype)
	doc = None
	if schedule:
		doc, err = _load_schedule(schedule, "read")
		if err:
			frappe.throw(err["error"])
	return _next_fixture_type(doc, _coerce_list(used_json))


# ═══════════════════════════════════════════════════════════════════════
# PROJECT / SCHEDULE CREATE-OR-GET
# ═══════════════════════════════════════════════════════════════════════


@frappe.whitelist()
def ensure_project_and_schedule(
	customer: str,
	project: str | None = None,
	project_name: str | None = None,
	schedule: str | None = None,
	schedule_name: str | None = None,
) -> dict[str, Any]:
	"""Create-or-get the ilL-Project + ilL-Project-Fixture-Schedule pair.

	``project`` / ``schedule`` name existing records; when absent a new one is
	created from ``project_name`` / ``schedule_name``. The project's customer
	must match ``customer`` (the transaction's customer).
	"""
	_require_internal_user()

	customer = (customer or "").strip()
	if not customer:
		return _error(_("Set the Customer on the document first."))
	if not frappe.db.exists("Customer", customer):
		return _error(_("Customer {0} was not found.").format(customer))

	created_project = False
	created_schedule = False

	# ── Project ──────────────────────────────────────────────────────
	if project:
		if not frappe.db.exists(PROJECT_DOCTYPE, project):
			return _error(_("Project {0} was not found.").format(project))
		project_doc = frappe.get_doc(PROJECT_DOCTYPE, project)
		if project_doc.customer != customer:
			return _error(
				_("Project {0} belongs to customer {1}, not {2}.").format(
					project_doc.project_name or project_doc.name, project_doc.customer, customer
				)
			)
		if not project_has_permission(project_doc, "write", frappe.session.user):
			return _error(_("You do not have write permission on Project {0}.").format(project))
	else:
		project_name = (project_name or "").strip()
		if not project_name:
			return _error(_("Enter a name for the new project."))
		if not frappe.has_permission(PROJECT_DOCTYPE, "create"):
			return _error(_("You do not have permission to create projects."))
		project_doc = frappe.new_doc(PROJECT_DOCTYPE)
		project_doc.project_name = project_name
		project_doc.customer = customer
		project_doc.status = "ACTIVE"
		project_doc.is_active = 1
		project_doc.insert()
		created_project = True

	# ── Schedule ─────────────────────────────────────────────────────
	if schedule:
		schedule_doc, err = _load_schedule(schedule, "write")
		if err:
			return err
		if schedule_doc.ill_project != project_doc.name:
			return _error(
				_("Fixture Schedule {0} belongs to a different project.").format(schedule_doc.name)
			)
	else:
		if not frappe.has_permission(SCHEDULE_DOCTYPE, "create"):
			return _error(_("You do not have permission to create fixture schedules."))
		schedule_doc = frappe.new_doc(SCHEDULE_DOCTYPE)
		schedule_doc.schedule_name = (schedule_name or "").strip() or DEFAULT_SCHEDULE_NAME
		schedule_doc.ill_project = project_doc.name
		schedule_doc.customer = project_doc.customer
		schedule_doc.status = "DRAFT"
		schedule_doc.inherits_project_privacy = 1
		schedule_doc.insert()
		created_schedule = True

	return {
		"success": True,
		"customer": customer,
		"project": project_doc.name,
		"project_name": project_doc.project_name,
		"schedule": schedule_doc.name,
		"schedule_name": schedule_doc.schedule_name,
		"status": schedule_doc.status,
		"is_locked": cint(schedule_doc.get("is_locked")),
		"is_editable": _schedule_is_editable(schedule_doc),
		"not_editable_reason": None if _schedule_is_editable(schedule_doc) else _schedule_not_editable_reason(schedule_doc),
		"created_project": created_project,
		"created_schedule": created_schedule,
	}


@frappe.whitelist(methods=["POST"])
def create_schedule_version(schedule: str) -> dict[str, Any]:
	"""Thin wrapper over ``create_new_version`` for locked / QUOTED schedules."""
	_require_internal_user()
	doc, err = _load_schedule(schedule, "write")
	if err:
		return err
	if not cint(doc.get("is_locked")) and reopen_in_place(doc):
		# Same schedule, same line names: the document's rows stay linked.
		summary = _schedule_summary(doc)
		summary.update({"success": True, "reused_existing_version": True, "reopened": True})
		return summary
	if cint(doc.get("is_locked")):
		# A locked schedule is already superseded; find the newest open version.
		root = doc.version_parent or doc.name
		latest = frappe.get_all(
			SCHEDULE_DOCTYPE,
			filters={"version_parent": root, "is_locked": 0},
			fields=["name"],
			order_by="version desc",
			limit=1,
		)
		if latest:
			new_doc = frappe.get_doc(SCHEDULE_DOCTYPE, latest[0].name)
			summary = _schedule_summary(new_doc)
			summary.update({"success": True, "reused_existing_version": True})
			return summary
		return _error(_("Schedule {0} is locked and has no open version to continue on.").format(doc.name))

	new_name = doc.create_new_version(version_notes=_("Created from the desk configurator"))
	new_doc = frappe.get_doc(SCHEDULE_DOCTYPE, new_name)
	summary = _schedule_summary(new_doc)
	summary.update({"success": True, "reused_existing_version": False, "previous_schedule": doc.name})
	return summary


# ═══════════════════════════════════════════════════════════════════════
# BUILD A CONFIGURED LINE
# ═══════════════════════════════════════════════════════════════════════


@frappe.whitelist(methods=["POST"])
@atomic_build
@idempotent
def build_configured_line(
	parent_doctype: str,
	product_type: str,
	selections_json: str | dict[str, Any],
	header_json: str | dict[str, Any] | None = None,
	qty: float = 1,
	fixture_type: str | None = None,
	location: str | None = None,
	notes: str | None = None,
	schedule: str | None = None,
	line_idx: int | None = None,
	product_slug: str | None = None,
	segments_json: str | list | None = None,
	tape_neon_template: str | None = None,
	parent_name: str | None = None,
	variant_origin: str | None = None,
	idempotency_key: str | None = None,
	line_key: str | None = None,
	expected_modified: str | None = None,
	template: str | None = None,
	used_json: str | list | None = None,
) -> dict[str, Any]:
	"""Persist the configured product (+ schedule line) and return row values.

	See the module docstring: nothing is written to the Quotation / Sales
	Order here; the client inserts ``row_values`` and sets
	``header_values.ill_fixture_schedule``. A Work Order gets ``header_values``
	for its production Item instead of rows.
	"""
	_require_internal_user(parent_doctype)
	_require_parent_doctype(parent_doctype)
	if parent_name and not frappe.has_permission(parent_doctype, "write", parent_name):
		frappe.throw(_("You do not have write permission on {0} {1}.").format(parent_doctype, parent_name), frappe.PermissionError)
	if schedule and not uses_schedule(parent_doctype):
		return _error(_("{0} lines are not linked to a fixture schedule.").format(_(parent_doctype)))

	catalog_type = CATALOG_PRODUCT_TYPE_ALIASES.get((product_type or "").strip().lower())
	if catalog_type and parent_doctype == WORK_ORDER:
		return _error(
			_("{0} is a catalog product with no configured build, so it cannot be made by a Work Order.").format(
				_(catalog_type)
			)
		)
	if catalog_type:
		return _build_catalog_line(
			parent_doctype,
			parent_name,
			catalog_type,
			_coerce_dict(selections_json) or {},
			_safe_header(_coerce_dict(header_json) or {}),
			qty=qty,
			fixture_type=fixture_type,
			location=location,
			notes=notes,
			schedule=schedule,
			line_idx=line_idx,
			product_slug=product_slug,
			template=template,
			used_json=used_json,
		)

	product_type = _normalize_product_type(product_type)
	if product_type not in DESK_PRODUCT_TYPES:
		return _error(_("{0} is not supported by the desk configurator yet.").format(product_type))
	from illumenate_lighting.illumenate_lighting.portal.configuration import family_for_template

	product_type = family_for_template(product_type, tape_neon_template)

	qty = finite_number(qty, minimum=1, field="quantity")
	if not qty.is_integer():
		frappe.throw("Quantity must be a positive whole number of complete builds")
	fixture_type = (fixture_type or "").strip() or None
	location = (location or "").strip() or None
	notes = (notes or "").strip() or None
	selections = _coerce_dict(selections_json) or {}
	header = _safe_header(_coerce_dict(header_json) or {})
	try:
		segments = segment_list(segments_json)
	except ValueError as exc:
		return _error(str(exc))
	variant_origin = VARIANT_ORIGINS[parent_doctype]

	# ── 1. Schedule preflight (before any engine write) ─────────────
	schedule_doc = None
	line_idx_int: int | None = None
	if schedule:
		schedule_doc, err = _load_schedule(schedule, "write")
		if err:
			return err
		if not _schedule_is_editable(schedule_doc):
			return _error(_schedule_not_editable_reason(schedule_doc), schedule_not_editable=True, schedule=schedule_doc.name)
		if line_idx not in (None, ""):
			line_idx_int = cint(line_idx)
			if not (0 <= line_idx_int < len(schedule_doc.lines or [])):
				return _error(_("Schedule line {0} does not exist on {1}.").format(line_idx, schedule_doc.name))
		# A schedule line is listed by its Fixture Type, so it always gets one.
		if not fixture_type:
			fixture_type = _next_fixture_type(schedule_doc, _coerce_list(used_json))
	# Rows on no schedule may go without a Fixture Type (kit components, loose parts).

	# ── 2. Engine: persist the configured record ────────────────────
	# Included supplies become their own lines; the fixture is built without them.
	from illumenate_lighting.illumenate_lighting.api.power_supply_lines import split_power

	group_artifact = None
	drivers = []
	try:
		if selections.get("group_request"):
			from illumenate_lighting.illumenate_lighting.portal.configuration import (
				normalized_payload,
				persist_artifact,
			)
			payload, drivers = split_power(product_type, normalized_payload(product_type, selections))
			group_artifact = persist_artifact(product_type, payload)
			validation = {"is_valid": True, "messages": []}
		elif product_type == PRODUCT_TYPE_SHEET:
			sheet_selections, drivers = split_power(product_type, selections)
			validation = _save_led_sheet(sheet_selections)
		else:
			if product_type == PRODUCT_TYPE_FIXTURE:
				payload = _fixture_payload_from_portal_selections(product_slug, selections, qty)
			else:
				payload = _tape_neon_payload_from_portal_selections(product_type, selections, segments)
				payload["tape_neon_template"] = tape_neon_template
			payload, drivers = split_power(product_type, payload)
			validation = _dispatch_save(
				product_type,
				payload,
				parent_configured_fixture=None,
				parent_configured_tape_neon=None,
				tape_neon_template=tape_neon_template if product_type != PRODUCT_TYPE_FIXTURE else None,
				variant_origin=variant_origin,
			)
	except (frappe.ValidationError, ValueError) as exc:
		return _error(str(exc))

	if not validation.get("is_valid"):
		return _error(
			validation.get("error")
			or _error_text_from_messages(validation.get("messages"))
			or _("Configuration validation failed."),
			messages=validation.get("messages") or [],
		)

	# ── 3. Item / BOM / Item Price ──────────────────────────────────
	if group_artifact:
		from illumenate_lighting.illumenate_lighting.api.fixture_group_bom import description, snapshot
		from illumenate_lighting.illumenate_lighting.portal.group_display import run_labels

		configured_doc = frappe.get_doc("ilL-Configured-Group", group_artifact["configured_group"])
		# The document row names the dealer's runs; the shared Item keeps its neutral description.
		labels = run_labels({"ill_configurator_request": canonical_json({"selections": selections})})
		if uses_schedule(parent_doctype):
			# Quotes and orders sell the group's readable part number: a Product Bundle of
			# its individually built runs, exactly as converting a schedule line does.
			try:
				artifact = _group_order_bundle(configured_doc.name, labels, header, schedule_doc, line_idx_int)
			except (frappe.ValidationError, ValueError) as exc:
				return _error(str(exc))
		else:
			artifact = group_artifact
			artifact["description"] = description(snapshot(configured_doc), labels)
	elif product_type == PRODUCT_TYPE_FIXTURE:
		configured_name = validation.get("configured_fixture_id")
		if not configured_name:
			return _error(_("The engine did not return a configured fixture id."))
		artifact = _ensure_fixture_artifacts(configured_name)
		configured_doc = frappe.get_doc("ilL-Configured-Fixture", configured_name)
	elif product_type == PRODUCT_TYPE_SHEET:
		configured_name = validation.get("configured_led_sheet")
		if not configured_name:
			return _error(_("The engine did not return a configured LED sheet id."))
		# Shared with the schedule → quote conversion: Item, BOM and MSRP Item Price.
		artifact = _ensure_configured_artifacts(PRODUCT_TYPE_SHEET, None, None, configured_name)
		configured_doc = frappe.get_doc("ilL-Configured-LED-Sheet", configured_name)
	else:
		configured_name = validation.get("configured_tape_neon")
		if not configured_name:
			return _error(_("The engine did not return a configured tape/neon id."))
		artifact = _ensure_tape_neon_artifacts(configured_name, product_type)
		configured_doc = frappe.get_doc("ilL-Configured-Tape-Neon", configured_name)

	# LED Sheet v2 MSRP covers the entire bundle, including cables and included power.
	msrp_unit = artifact.get("msrp_unit") if group_artifact or product_type == PRODUCT_TYPE_SHEET else _resolve_msrp_unit(configured_doc, validation)
	if artifact.get("group_part_number"):
		# The bundle is priced and branded (selling company) by ensure_order_bundle;
		# only mirror its MSRP onto this document's price list.
		from illumenate_lighting.illumenate_lighting.api.manufacturing_generator import mirror_selling_price

		mirror_selling_price(artifact["item_code"], header.get("selling_price_list"), flt(msrp_unit), overwrite=True)
	else:
		ensure_configured_item_price(
			artifact["item_code"], configured_doc, msrp=msrp_unit, price_list=header.get("selling_price_list")
		)
	if msrp_unit is not None:
		artifact["msrp_unit"] = msrp_unit

	# ── 4. Schedule line ────────────────────────────────────────────
	engineering_request = canonical_json({
		"schema_version": 2, "family": product_type, "product_slug": product_slug,
		"template": tape_neon_template or selections.get("fixture_template_code") or selections.get("template") or (selections.get("group_request") or {}).get("template"),
		"selections": selections, "segments": segments,
	})
	if parent_doctype == WORK_ORDER:
		return _work_order_result(artifact, product_type, qty, engineering_request, drivers, validation)

	line_name = None
	line_position = None
	power_lines: list = []
	sheet_lines: list = []
	replaced_lines: list = []
	if schedule_doc is not None:
		frappe.db.savepoint(SCHEDULE_LINE_SAVEPOINT)
		try:
			owned_before = _owned_line_names(schedule_doc, schedule_doc.lines[line_idx_int]) if line_idx_int is not None else []
			line = _write_schedule_line(
				schedule_doc,
				line_idx_int,
				product_type,
				artifact,
				validation,
				fixture_type=fixture_type,
				location=location,
				qty=qty,
				notes=notes,
				tape_neon_template=tape_neon_template,
				msrp_unit=msrp_unit,
			)
			line.ill_configurator_request = engineering_request
			from illumenate_lighting.illumenate_lighting.api.power_supply_lines import set_power_lines

			set_power_lines(schedule_doc, line, drivers)
			_mark_sync_source(schedule_doc, parent_doctype, parent_name)
			schedule_doc.save()
			line_name = line.name
			line_position = line.idx
			power_lines = [l for l in schedule_doc.lines if l.get("power_supply_for_line") == line.line_key]
			sheet_lines = _sheet_accessory_lines(schedule_doc, line)
			replaced_lines = _gone_lines(schedule_doc, owned_before)
		except Exception as exc:  # The outer atomic build rolls back artifacts and the line together.
			frappe.db.rollback(save_point=SCHEDULE_LINE_SAVEPOINT)
			frappe.log_error(
				title=f"Desk configurator: schedule line write failed for {schedule_doc.name}",
				message=frappe.get_traceback(),
			)
			return _error(
				_("Configuration {0} could not be saved to its schedule: {1}").format(
					artifact["item_code"], str(exc)
				),
				configured_fixture=artifact.get("configured_fixture"),
				configured_tape_neon=artifact.get("configured_tape_neon"),
				item_code=artifact["item_code"],
			)

	# ── 5. Row values ───────────────────────────────────────────────
	row_values = _build_row_values(
		parent_doctype,
		parent_name,
		header,
		artifact,
		qty,
		section_label=location,
		fixture_type=fixture_type,
		schedule_line_id=line_name,
		additional_notes=notes,
	)

	row_values["ill_configurator_request"] = engineering_request

	used_ids = [fixture_type]
	accessory_rows = []
	if not group_artifact and product_type == PRODUCT_TYPE_SHEET and configured_doc.get("bundle_mode") != "Bundle":
		accessory_rows = _led_sheet_accessory_rows(
			parent_doctype, parent_name, header, configured_doc, qty,
			section_label=location, fixture_type=fixture_type, schedule_line_id=line_name,
			accessory_lines=sheet_lines,
		)
	accessory_rows.extend(
		_power_supply_rows(
			parent_doctype,
			parent_name,
			header,
			artifact,
			drivers,
			qty,
			section_label=location,
			fixture_type=fixture_type,
			power_lines=power_lines,
		)
	)
	return {
		"success": True,
		"row_values": row_values,
		"accessory_rows": accessory_rows,
		"header_values": {"ill_fixture_schedule": schedule_doc.name if schedule_doc is not None else None},
		"schedule": schedule_doc.name if schedule_doc is not None else None,
		"schedule_line_name": line_name,
		"schedule_line_idx": (line_position - 1) if line_position else None,
		"replaced_line_names": replaced_lines,
		"fixture_type": fixture_type,
		"location": location,
		"product_type": product_type,
		"configured_group": artifact.get("configured_group"),
		"configured_fixture": artifact.get("configured_fixture"),
		"configured_tape_neon": artifact.get("configured_tape_neon"),
		"configured_led_sheet": artifact.get("configured_led_sheet"),
		"item_code": artifact["item_code"],
		"bom": artifact.get("bom"),
		"built": _built_summary(artifact),
		"next_fixture_type": _next_fixture_type(schedule_doc, used_ids),
		"messages": (validation.get("messages") or []) + (artifact.get("messages") or []),
	}


# ═══════════════════════════════════════════════════════════════════════
# CATALOG FAMILIES (Extrusion Kit / Power Supply / Controller)
# ═══════════════════════════════════════════════════════════════════════


def _build_catalog_line(
	parent_doctype: str,
	parent_name: str | None,
	product_type: str,
	selections: dict[str, Any],
	header: dict[str, Any],
	*,
	qty,
	fixture_type: str | None,
	location: str | None,
	notes: str | None,
	schedule: str | None,
	line_idx,
	product_slug: str | None,
	template: str | None,
	used_json: str | list | None = None,
) -> dict[str, Any]:
	"""Validate a kit / power supply / controller choice, write its schedule line
	with the portal's own writers and return the rows the schedule → quote
	converter would add for that line (kit components, or the one variant Item).
	"""
	qty = finite_number(qty, minimum=1, field="quantity")
	if not qty.is_integer():
		frappe.throw(_("Quantity must be a positive whole number"))
	fixture_type = (fixture_type or "").strip() or None
	location = (location or "").strip() or None
	notes = (notes or "").strip() or None

	schedule_doc = None
	line_idx_int: int | None = None
	if schedule:
		schedule_doc, err = _load_schedule(schedule, "write")
		if err:
			return err
		if not _schedule_is_editable(schedule_doc):
			return _error(_schedule_not_editable_reason(schedule_doc), schedule_not_editable=True, schedule=schedule_doc.name)
		if line_idx not in (None, ""):
			line_idx_int = cint(line_idx)
			if not (0 <= line_idx_int < len(schedule_doc.lines or [])):
				return _error(_("Schedule line {0} does not exist on {1}.").format(line_idx, schedule_doc.name))
	if schedule_doc is not None and not fixture_type:
		# A schedule line is listed by its Fixture Type; rows on no schedule may go without one.
		fixture_type = _next_fixture_type(schedule_doc, _coerce_list(used_json))

	try:
		if product_type == PRODUCT_TYPE_KIT:
			result, rows, write_line = _kit_choice(selections)
		elif product_type == PRODUCT_TYPE_STOCK_FIXTURE:
			result, rows, write_line = _stock_fixture_choice(selections, template)
		else:
			result, rows, write_line = _variant_choice(product_type, selections, product_slug, template)
	except (frappe.ValidationError, ValueError) as exc:
		return _error(str(exc))
	if not result:
		return _error(rows)

	request = canonical_json({
		"schema_version": 2,
		"family": product_type,
		"product_slug": result.get("product_slug") or product_slug,
		"template": result.get("template"),
		"selections": result.get("selections") or {},
	})

	line_name = None
	replaced_lines: list = []
	if schedule_doc is not None:
		from illumenate_lighting.illumenate_lighting.api.power_supply_lines import clear_power_lines

		frappe.db.savepoint(SCHEDULE_LINE_SAVEPOINT)
		try:
			line = schedule_doc.lines[line_idx_int] if line_idx_int is not None else schedule_doc.append("lines", {})
			owned_before = _owned_line_names(schedule_doc, line) if line_idx_int is not None else []
			# An overwritten line drops the sheet accessories and supplies of its old product.
			led_sheet_configurator.remove_sheet_accessories_for_line(schedule_doc, line)
			clear_power_lines(schedule_doc, line)
			write_line(schedule_doc, line)
			line.line_id = fixture_type
			line.location = location
			line.qty = int(qty)
			if notes is not None or product_type != PRODUCT_TYPE_KIT:
				# The kit writer leaves its build description as the default note.
				line.notes = notes or ""
			_mark_sync_source(schedule_doc, parent_doctype, parent_name)
			schedule_doc.save()
			line_name = line.name
			replaced_lines = _gone_lines(schedule_doc, owned_before)
		except Exception as exc:  # The outer atomic build rolls the line back.
			frappe.db.rollback(save_point=SCHEDULE_LINE_SAVEPOINT)
			frappe.log_error(
				title=f"Desk configurator: schedule line write failed for {schedule_doc.name}",
				message=frappe.get_traceback(),
			)
			return _error(
				_("{0} could not be saved to its schedule: {1}").format(result["part_number"], str(exc))
			)

	built = []
	kit_stamp = {}
	if product_type == PRODUCT_TYPE_KIT:
		from illumenate_lighting.illumenate_lighting.api.availability.structure import kit_stamp as _kit_stamp

		kit_stamp = _kit_stamp(line_name, (result.get("kit_template") or {}).get("name"), qty)
	for spec in rows:
		artifact = {
			"product_type": None,  # Catalog Items are not configured product types on the row.
			"item_code": spec["item_code"],
			"description": spec.get("description"),
			"msrp": spec.get("msrp"),
			"template_code": result.get("template"),
			"configuration_snapshot": {"product_category": product_type, "part_number": result["part_number"]},
		}
		values = _build_row_values(
			parent_doctype,
			parent_name,
			header,
			artifact,
			flt(spec["qty_per_build"]) * qty,
			section_label=location,
			fixture_type=fixture_type,
			schedule_line_id=line_name,
			additional_notes=notes,
		)
		values["ill_configurator_request"] = request
		values.update(kit_stamp)
		built.append(values)
	if not built:
		return _error(_("{0} has no orderable Items.").format(result["part_number"]))

	return {
		"success": True,
		"row_values": built[0],
		"accessory_rows": built[1:],
		"header_values": {"ill_fixture_schedule": schedule_doc.name if schedule_doc is not None else None},
		"schedule": schedule_doc.name if schedule_doc is not None else None,
		"schedule_line_name": line_name,
		"replaced_line_names": replaced_lines,
		"fixture_type": fixture_type,
		"location": location,
		"product_type": product_type,
		"item_code": result["part_number"],
		"next_fixture_type": _next_fixture_type(schedule_doc, [fixture_type]),
		"messages": result.get("messages") or [],
	}


class _RowCollector:
	"""Stands in for a transaction so ``create_kit_so_lines`` can list a kit's rows."""

	def __init__(self):
		self.items = []

	def append(self, fieldname, values):
		row = frappe._dict(values)
		self.items.append(row)
		return row


def _kit_choice(selections: dict[str, Any]):
	"""``(result, rows, write_line)`` for an Extrusion Kit, or ``(None, error, None)``.

	Rows are the kit's components in the order ``create_kit_so_lines`` adds
	them when the schedule line is converted, with per-kit quantities.
	"""
	from illumenate_lighting.illumenate_lighting.api.extrusion_kit_configurator import (
		KIT_SELECTION_KEYS,
		_write_kit_line,
		create_kit_so_lines,
		validate_kit_configuration,
	)

	clean = {k: str(selections[k]) for k in KIT_SELECTION_KEYS if selections.get(k) not in (None, "")}
	# Whitelisted and typed ``selections: str``: Frappe rejects a dict during live requests.
	result = validate_kit_configuration(canonical_json(clean))
	if not result.get("is_valid"):
		return None, result.get("error") or _("The kit could not be validated."), None

	holder = _RowCollector()
	create_kit_so_lines(holder, None, result, qty_multiplier=1)
	rows = [{"item_code": row.item_code, "qty_per_build": row.qty, "description": row.description} for row in holder.items]
	result = {**result, "template": (result.get("kit_template") or {}).get("name")}
	return result, rows, lambda schedule_doc, line: _write_kit_line(schedule_doc, line, result)


def _variant_choice(product_type: str, selections: dict[str, Any], product_slug: str | None, template: str | None):
	"""``(result, rows, write_line)`` for a power supply or controller, or ``(None, error, None)``.

	Both resolve to one variant Item and are scheduled as ACCESSORY lines, the
	same lines the portal's power supply and controller configurators write.
	"""
	from illumenate_lighting.illumenate_lighting.api.driver_controller_configurator import (
		_KINDS,
		_validate_configuration,
	)
	from illumenate_lighting.illumenate_lighting.api.portal import orderable_item_problem
	from illumenate_lighting.illumenate_lighting.portal.driver_configuration import line_description
	from illumenate_lighting.illumenate_lighting.portal.driver_configuration import (
		write_line as write_driver_line,
	)

	template = template or selections.get("template") or None
	if product_type == PRODUCT_TYPE_DRIVER and not template:
		return None, _("Choose a power supply."), None
	if product_type == PRODUCT_TYPE_CONTROLLER and not product_slug:
		return None, _("Choose a controller."), None
	clean = {
		step["name"]: selections[step["name"]]
		for step in _KINDS[product_type]["steps"]
		if selections.get(step["name"]) not in (None, "")
	}
	if product_type == PRODUCT_TYPE_DRIVER:
		result = _validate_configuration(product_type, None, canonical_json(clean), template)
	else:
		result = _validate_configuration(product_type, product_slug, canonical_json(clean))
	item = (result.get("variant") or {}).get("item")
	if not result.get("success") or not item:
		return None, result.get("error") or _("This configuration has no orderable Item."), None
	problem = orderable_item_problem(item, is_sales_staff=True)
	if problem:
		return None, problem, None

	variant = result["variant"]
	description = line_description(
		result.get("template_name"), result.get("part_number"), variant.get("item_name")
	)
	result = {**result, "template": result.get("template_code")}
	rows = [{
		"item_code": item,
		"qty_per_build": 1,
		"description": description,
		"msrp": (result.get("pricing") or {}).get("total_msrp"),
	}]

	def write_line(schedule_doc, line):
		if product_type == PRODUCT_TYPE_DRIVER:
			write_driver_line(line, result)
			return
		from illumenate_lighting.illumenate_lighting.portal.line_fields import LINE_PRODUCT_FIELDS

		for field in LINE_PRODUCT_FIELDS:
			line.set(field, None)
		line.manufacturer_type = "ACCESSORY"
		line.configuration_status = "Configured"
		line.accessory_item = item
		line.accessory_item_name = description
		# Same stored configuration as portal.standard_products.add_configured.
		line.variant_selections = canonical_json({
			"product_slug": result.get("product_slug") or product_slug,
			"template": result.get("template_code"),
			"selections": result.get("selections") or clean,
			"variant_code": variant.get("variant_code"),
			"item_code": item,
		})

	return result, rows, write_line


def _stock_fixture_choice(selections: dict[str, Any], template: str | None):
	"""``(result, rows, write_line)`` for a Pre-Assembled fixture, or ``(None, error, None)``.

	It resolves to one Stock Variant's Item and is scheduled as the ACCESSORY line the portal's
	stock fixture configurator writes (``portal.stock_fixture_configuration``).
	"""
	from illumenate_lighting.illumenate_lighting.api.portal import orderable_item_problem
	from illumenate_lighting.illumenate_lighting.api.stock_fixture_configurator import STEPS, validate
	from illumenate_lighting.illumenate_lighting.portal.stock_fixture_configuration import (
		line_description,
	)
	from illumenate_lighting.illumenate_lighting.portal.stock_fixture_configuration import (
		write_line as write_stock_fixture_line,
	)

	template = template or selections.get("template") or None
	if not template:
		return None, _("Choose a fixture."), None
	clean = {
		step["name"]: selections[step["name"]] for step in STEPS if selections.get(step["name"]) not in (None, "")
	}
	result = validate(None, clean, template)
	item = (result.get("variant") or {}).get("item")
	if not result.get("success") or not item:
		return None, result.get("error") or _("This configuration has no orderable Item."), None
	problem = orderable_item_problem(item, is_sales_staff=True)
	if problem:
		return None, problem, None
	result = {**result, "template": result.get("template_code")}
	rows = [
		{
			"item_code": item,
			"qty_per_build": 1,
			"description": line_description(result.get("template_name"), result.get("part_number")),
			"msrp": (result.get("pricing") or {}).get("total_msrp"),
		}
	]

	def write_line(schedule_doc, line):
		write_stock_fixture_line(line, result)

	return result, rows, write_line


def _save_led_sheet(selections: dict[str, Any]) -> dict[str, Any]:
	"""Persist an ilL-Configured-LED-Sheet from the wizard payload (no schedule write here).

	Returns an engine-shaped dict (``is_valid`` / ``configured_led_sheet`` / the
	validation result) so ``build_configured_line`` treats it like the other types.
	"""
	# The panel spec follows from the option choices when the wizard omits it.
	required = ("template",)
	missing = [k for k in required if not selections.get(k)]
	if missing:
		return {"is_valid": False, "error": _("Missing LED Sheet selection: {0}").format(", ".join(missing))}
	kwargs = {
		"template": selections["template"],
		"spec": selections.get("spec") or None,
		"options": selections.get("options") or {},
		"coverage_width_ft": selections.get("coverage_width_ft") or 0,
		"coverage_height_ft": selections.get("coverage_height_ft") or 0,
		"coverage_width_value": selections.get("coverage_width_value"),
		"coverage_width_unit": selections.get("coverage_width_unit") or "ft",
		"coverage_height_value": selections.get("coverage_height_value"),
		"coverage_height_unit": selections.get("coverage_height_unit") or "ft",
		"include_power_supply": selections.get("include_power_supply", 1),
		"dimming_protocol_code": selections.get("dimming_protocol_code"),
		"power_supply_separate": selections.get("power_supply_separate") or 0,
		"power_allocation": selections.get("power_allocation"),
	}
	result = led_sheet_configurator.validate_sheet_configuration(**kwargs)
	saved = led_sheet_configurator.save_sheet_configuration(**kwargs)
	result.update({"is_valid": True, "configured_led_sheet": saved["configured_led_sheet"], "messages": []})
	return result


def _led_sheet_accessory_rows(
	parent_doctype: str,
	parent_name: str | None,
	header: dict[str, Any],
	sheet_doc,
	qty: float,
	*,
	section_label: str | None,
	fixture_type: str | None,
	schedule_line_id: str | None,
	accessory_lines: list | None = None,
) -> list[dict[str, Any]]:
	"""Jumper / leader / power-supply rows for a configured LED Sheet bundle.

	Same quantities the portal writes as ACCESSORY schedule lines
	(``build_accessory_lines`` scaled by the bundle qty), returned as ready-to-
	insert child rows so the quote carries the full system, not just the panels.
	Each row names its own ACCESSORY line from ``accessory_lines`` so schedule
	sync can match them one to one; the panel line is the fallback.
	"""
	rows = []
	unclaimed = list(accessory_lines or [])
	for spec in led_sheet_configurator._configured_sheet_accessory_specs(sheet_doc, cint(qty) or 1):
		is_power_supply = str(spec.get("notes", "")).startswith("Power supplies")
		artifact = {
			"product_type": PRODUCT_TYPE_SHEET,
			"item_code": spec["item_code"],
			"configured_led_sheet": sheet_doc.name,
			"source_doctype": "ilL-Configured-LED-Sheet",
			"source_name": sheet_doc.name,
			"template_code": sheet_doc.sheet_template,
			"configuration_snapshot": {
				"product_type": PRODUCT_TYPE_SHEET,
				"configured_led_sheet": sheet_doc.name,
				"accessory_for": sheet_doc.name,
				"notes": spec.get("notes"),
			},
			"power_supply": {
				"is_power_supply_line": is_power_supply,
				"power_supply_for": sheet_doc.name if is_power_supply else None,
			},
		}
		rows.append(
			_build_row_values(
				parent_doctype,
				parent_name,
				header,
				artifact,
				spec["qty"],
				section_label=section_label,
				fixture_type=fixture_type,
				schedule_line_id=_claim_line(unclaimed, spec["item_code"]) or schedule_line_id,
				additional_notes=spec.get("notes"),
			)
		)
	return rows


def _power_supply_rows(
	parent_doctype: str,
	parent_name: str | None,
	header: dict[str, Any],
	artifact: dict[str, Any],
	drivers: list[dict[str, Any]],
	qty: float,
	*,
	section_label: str | None,
	fixture_type: str | None,
	power_lines: list | None = None,
) -> list[dict[str, Any]]:
	"""Rows for the included power supplies, inserted under the fixture row.

	Each row names the schedule's power-supply line for the same Item (from
	``power_lines``) so schedule sync can match them one to one.
	"""
	from illumenate_lighting.illumenate_lighting.api.power_supply_lines import accessory_row_specs

	unclaimed = list(power_lines or [])
	owner = (
		artifact.get("source_name")
		or artifact.get("configured_group")
		or artifact.get("configured_fixture")
		or artifact.get("configured_tape_neon")
	)
	builds = cint(qty) or 1
	rows = []
	for spec in accessory_row_specs(drivers, builds):
		supply = {
			"product_type": artifact.get("product_type"),
			"item_code": spec["item_code"],
			"configuration_snapshot": {"power_supply_for": owner, "qty_per_build": spec["qty"] // builds},
			"power_supply": {
				"is_power_supply_line": True,
				"power_supply_for": owner,
				"parent_configured_fixture": artifact.get("configured_fixture"),
			},
		}
		rows.append(
			_build_row_values(
				parent_doctype,
				parent_name,
				header,
				supply,
				spec["qty"],
				section_label=section_label,
				fixture_type=fixture_type,
				schedule_line_id=_claim_line(unclaimed, spec["item_code"]),
				additional_notes=_("Power supply for {0}").format(fixture_type or owner),
			)
		)
	return rows


def _claim_line(lines: list, item_code: str) -> str | None:
	"""Pop the first schedule line in ``lines`` carrying ``item_code``; return its name."""
	for index, line in enumerate(lines):
		if line.get("accessory_item") == item_code:
			return lines.pop(index).name
	return None


def _sheet_accessory_lines(schedule_doc, line) -> list:
	"""The generated jumper / leader / supply ACCESSORY lines of an LED Sheet line."""
	configured = line.get("configured_led_sheet")
	if not configured:
		return []
	from illumenate_lighting.illumenate_lighting.api.led_sheet_math import (
		generated_accessory_marker,
		is_generated_accessory_line,
	)

	markers = [generated_accessory_marker(configured), "for LED Sheet line " + line.name]
	return [
		other
		for other in schedule_doc.lines
		if other is not line and is_generated_accessory_line(other.manufacturer_type, other.notes, markers)
	]


def _owned_line_names(schedule_doc, line) -> list[str]:
	"""Names of the power-supply and LED Sheet accessory lines generated for ``line``."""
	key = line.get("line_key")
	owned = [other.name for other in schedule_doc.lines if key and other.get("power_supply_for_line") == key]
	owned += [other.name for other in _sheet_accessory_lines(schedule_doc, line)]
	return [name for name in owned if name]


def _gone_lines(schedule_doc, names: list[str]) -> list[str]:
	"""The lines in ``names`` a rewrite removed, so the open form can drop their rows.

	Rewriting a line recreates its supplies and sheet accessories under new
	names; rows still pointing at the old ones would never match the schedule.
	"""
	remaining = {line.name for line in schedule_doc.lines}
	return [name for name in names if name not in remaining]


def _mark_sync_source(schedule_doc, parent_doctype: str, parent_name: str | None) -> None:
	"""The open form inserts this line's rows itself; schedule sync updates only the other drafts."""
	from illumenate_lighting.illumenate_lighting.api.schedule_sync import SOURCE_FLAG

	schedule_doc.flags[SOURCE_FLAG] = (parent_doctype, parent_name)


def _resolve_msrp_unit(configured_doc, validation: dict[str, Any]) -> float | None:
	"""The unit MSRP the portal schedule shows for this build, or ``None``.

	v2 builds are priced by their current estimate (``compute_line_msrp`` in the
	schedule page does the same). The stored pricing snapshot is only a fallback
	for legacy records: a deduplicated build keeps the snapshot of whoever made it
	first, and an unpriced engine result stores 0.0 there. Zero is never an MSRP.
	"""
	current = _configured_doc_msrp(configured_doc)
	if current is not None and flt(current) > 0:
		return flt(current)
	pricing = validation.get("pricing") or {}
	for key in ("msrp_unit", "total_msrp", "total_price_msrp"):
		if flt(pricing.get(key)) > 0:
			return flt(pricing[key])
	computed = validation.get("computed") or {}
	if flt(computed.get("total_price_msrp")) > 0:
		return flt(computed["total_price_msrp"])
	return None


def _write_schedule_line(
	schedule_doc,
	line_idx: int | None,
	product_type: str,
	artifact: dict[str, Any],
	validation: dict[str, Any],
	*,
	fixture_type: str,
	location: str | None,
	qty: float,
	notes: str | None,
	tape_neon_template: str | None,
	msrp_unit: float | None,
):
	"""Append or overwrite the schedule line for the configured product (no save)."""
	if artifact.get("configured_group"):
		from illumenate_lighting.illumenate_lighting.portal.configuration import apply_artifact
		line = schedule_doc.lines[line_idx] if line_idx is not None else None
		line = apply_artifact(schedule_doc, line, product_type, artifact,
			{"line_id": fixture_type, "location": location, "qty": qty, "notes": notes})
		if artifact.get("group_part_number"):
			# The line, the document row and the bundle Item share one part number;
			# the line keeps the group's pinned engineering BOM, as a portal save does.
			line.group_part_number = artifact["group_part_number"]
			line.ill_bom = frappe.db.get_value("ilL-Configured-Group", artifact["configured_group"], "bom")
		return line
	from illumenate_lighting.illumenate_lighting.portal.configuration import LINE_PRODUCT_FIELDS

	line = schedule_doc.lines[line_idx] if line_idx is not None else schedule_doc.append("lines", {})
	# An overwritten line may hold another family or an OTHER-manufacturer
	# product: drop its generated sheet accessories and every stale link and
	# note first, as the portal's apply_artifact does.
	led_sheet_configurator.remove_sheet_accessories_for_line(schedule_doc, line)
	for field in LINE_PRODUCT_FIELDS:
		line.set(field, None)
	line.ill_bom = artifact.get("bom")
	line.notes = notes or ""

	if product_type == PRODUCT_TYPE_FIXTURE:
		line.manufacturer_type = "ILLUMENATE"
		line.product_type = PRODUCT_TYPE_FIXTURE
		line.fixture_template = artifact.get("template_code")
		line.configured_fixture = artifact["configured_fixture"]
		line.configuration_status = "Configured"
		line.ill_item_code = artifact["item_code"]
		line.manufacturable_length_mm = artifact.get("mfg_length_mm")
	elif product_type == PRODUCT_TYPE_SHEET:
		line.manufacturer_type = "ILLUMENATE"
		line.product_type = PRODUCT_TYPE_SHEET
		line.led_sheet_template = artifact.get("template_code")
		line.configured_led_sheet = artifact["configured_led_sheet"]
		line.configuration_status = "Configured"
		line.ill_item_code = artifact["item_code"]
		line.manufacturable_length_mm = None
		line.notes = notes or (
			f"Configured LED Sheet {artifact['configured_led_sheet']} | {validation.get('part_number', '')} | "
			f"{validation.get('panels_wide')}x{validation.get('panels_tall')} panels, "
			f"{validation.get('total_groups')} group(s)"
		)
	else:
		result = dict(validation)
		computed = dict(result.get("computed") or {})
		if msrp_unit is not None and not computed.get("total_price_msrp"):
			computed["total_price_msrp"] = msrp_unit
		result["computed"] = computed
		result["configured_tape_neon"] = artifact["configured_tape_neon"]
		template_name = tape_neon_template or artifact.get("template_code")
		tape_neon_configurator._write_tape_neon_line(
			line,
			result,
			template_name=template_name,
			variant_extra={
				"template_code": template_name,
				"pricing": {"total_price_msrp": computed.get("total_price_msrp", 0)},
			},
		)
		line.ill_item_code = artifact["item_code"]

	line.line_id = fixture_type
	line.location = location
	line.qty = cint(qty) or 1
	if product_type == PRODUCT_TYPE_SHEET:
		# Jumper / leader / power-supply ACCESSORY rows scaled by the bundle qty,
		# exactly as the portal LED Sheet configurator writes them.
		led_sheet_configurator.resync_led_sheet_line_accessories(schedule_doc, line, cint(qty) or 1)
	return line


def _safe_header(header: dict[str, Any]) -> dict[str, Any]:
	return {k: header.get(k) for k in SAFE_HEADER_FIELDS if header.get(k) not in (None, "")}


def _build_row_values(
	parent_doctype: str,
	parent_name: str | None,
	header: dict[str, Any],
	artifact: dict[str, Any],
	qty: float,
	*,
	section_label: str | None,
	fixture_type: str | None,
	schedule_line_id: str | None,
	additional_notes: str | None,
) -> dict[str, Any]:
	"""Run the shared row writer against an in-memory parent and return child values."""
	if not uses_schedule(parent_doctype):
		return _build_document_row_values(
			parent_doctype,
			parent_name,
			header,
			artifact,
			qty,
			section_label=section_label,
			fixture_type=fixture_type,
			additional_notes=additional_notes,
		)
	tmp = frappe.new_doc(parent_doctype)
	tmp.update(header)
	if parent_name:
		tmp.name = parent_name
	row = tmp.append("items", {})
	_apply_artifact_to_row(
		tmp,
		row,
		artifact,
		qty,
		_serialize_json(artifact.get("configuration_snapshot")),
		section_label=section_label,
		fixture_type=fixture_type,
		schedule_line_id=schedule_line_id,
		additional_notes=additional_notes,
	)
	_set_child_value(row, "stock_uom", frappe.db.get_value("Item", artifact["item_code"], "stock_uom") or row.get("uom"))
	_set_child_value(row, "stock_qty", flt(qty) * flt(row.get("conversion_factor") or 1))
	_set_child_value(row, "amount", flt(row.get("rate")) * flt(qty))

	return _child_values(parent_doctype, row)


def _child_values(parent_doctype: str, row) -> dict[str, Any]:
	"""The row's values that ``frm.add_child`` may take: real child fields only."""
	child_meta = frappe.get_meta(f"{parent_doctype} Item")
	values = {}
	for key, value in row.as_dict().items():
		if key in ROW_VALUE_EXCLUDED_KEYS or value is None or key.startswith("__"):
			continue
		if not child_meta.has_field(key):
			continue
		values[key] = value
	return values


# ═══════════════════════════════════════════════════════════════════════
# DOCUMENT-ONLY PARENTS (Purchase Order / RFQ / Material Request / Work Order)
# ═══════════════════════════════════════════════════════════════════════

# ERPNext item details the row keeps (the rest stay ERPNext's to set on save).
DOCUMENT_ITEM_DETAIL_FIELDS = (
	"item_group",
	"brand",
	"warehouse",
	"schedule_date",
	"expense_account",
	"cost_center",
	"project",
	"price_list_rate",
	"base_price_list_rate",
	"discount_percentage",
	"discount_amount",
	"pricing_rules",
	"rate",
	"base_rate",
	"last_purchase_rate",
	"valuation_rate",
	"weight_per_unit",
	"weight_uom",
)


def _build_document_row_values(
	parent_doctype: str,
	parent_name: str | None,
	header: dict[str, Any],
	artifact: dict[str, Any],
	qty: float,
	*,
	section_label: str | None,
	fixture_type: str | None,
	additional_notes: str | None,
) -> dict[str, Any]:
	"""Child values for a Purchase Order / RFQ / Material Request row.

	The built Item gets ERPNext's own buying / stock defaults (warehouse,
	accounts, buying price). A configured build has no supplier price yet, so
	a Purchase Order row falls back to the BOM's unit cost.
	"""
	item_code = artifact["item_code"]
	item = frappe.db.get_value("Item", item_code, ["item_name", "stock_uom", "description"], as_dict=True) or {}
	uom = item.get("stock_uom") or "Nos"
	description = artifact.get("description") or item.get("description") or item.get("item_name") or item_code
	notes = (additional_notes or "").strip()
	if notes and notes not in description:
		# Purchasing rows have no notes column; the supplier reads the description.
		description = f"{description}<br>{frappe.utils.escape_html(notes)}"
	schedule_date = header.get("schedule_date")
	if not schedule_date or getdate(schedule_date) < getdate(nowdate()):
		schedule_date = nowdate()

	tmp = frappe.new_doc(parent_doctype)
	tmp.update({k: v for k, v in header.items() if tmp.meta.has_field(k)})
	if parent_name:
		tmp.name = parent_name
	row = tmp.append("items", {})
	row.update({
		"item_code": item_code,
		"item_name": item.get("item_name") or item_code,
		"description": description,
		"qty": qty,
		"uom": uom,
		"stock_uom": uom,
		"conversion_factor": 1,
		"stock_qty": qty,
	})
	details = _document_item_details(parent_doctype, parent_name, header, item_code, qty, uom)
	for key in DOCUMENT_ITEM_DETAIL_FIELDS:
		if details.get(key) not in (None, ""):
			_set_child_value(row, key, details[key])
	_set_child_value(row, "schedule_date", schedule_date)
	if header.get("set_warehouse"):
		_set_child_value(row, "warehouse", header["set_warehouse"])
	if parent_doctype == "Purchase Order":
		rate = flt(row.get("rate")) or flt(details.get("price_list_rate")) or _bom_unit_cost(artifact.get("bom"))
		_set_child_value(row, "rate", rate)
		_set_child_value(row, "amount", rate * flt(qty))
		if artifact.get("bom"):
			_set_child_value(row, "bom", artifact.get("bom"))
	from illumenate_lighting.illumenate_lighting.api.quote_order_configurator import tag_row_with_artifact

	tag_row_with_artifact(
		row,
		artifact,
		_serialize_json(artifact.get("configuration_snapshot")),
		section_label=section_label,
		fixture_type=fixture_type,
	)
	return _child_values(parent_doctype, row)


def _document_item_details(
	parent_doctype: str, parent_name: str | None, header: dict[str, Any], item_code: str, qty: float, uom: str
) -> dict[str, Any]:
	"""ERPNext's item defaults for a buying / stock row, or ``{}`` when they cannot be read."""
	if parent_doctype == "Request for Quotation":
		# An RFQ row has no price or accounts; its Item fields are fetched by the form.
		return {}
	company = header.get("company") or frappe.defaults.get_user_default("Company")
	if not company:
		return {}
	try:
		from erpnext.stock.get_item_details import get_item_details

		args = frappe._dict({
			"item_code": item_code,
			"doctype": parent_doctype,
			"name": parent_name,
			"company": company,
			"supplier": header.get("supplier"),
			"buying_price_list": header.get("buying_price_list"),
			"price_list": header.get("buying_price_list"),
			"currency": header.get("currency") or frappe.get_cached_value("Company", company, "default_currency"),
			"price_list_currency": header.get("price_list_currency") or header.get("currency"),
			"conversion_rate": header.get("conversion_rate") or 1,
			"plc_conversion_rate": header.get("plc_conversion_rate") or 1,
			"transaction_date": header.get("transaction_date") or nowdate(),
			"schedule_date": header.get("schedule_date"),
			"material_request_type": header.get("material_request_type"),
			"set_warehouse": header.get("set_warehouse"),
			"qty": qty or 1,
			"stock_qty": qty or 1,
			"uom": uom,
			"conversion_factor": 1,
			"is_subcontracted": 0,
		})
		return dict(get_item_details(args) or {})
	except Exception:  # Defaults are a convenience; ERPNext fills them on save.
		frappe.log_error(
			title=f"Desk configurator: item details failed for {item_code} on {parent_doctype}",
			message=frappe.get_traceback(),
		)
		return {}


def _bom_unit_cost(bom: str | None) -> float:
	"""The BOM's cost for one unit of its Item (0 when there is no BOM or no costing)."""
	if not bom:
		return 0.0
	cost = frappe.db.get_value("BOM", bom, ["total_cost", "quantity"], as_dict=True)
	if not cost or not flt(cost.quantity):
		return 0.0
	return flt(cost.total_cost) / flt(cost.quantity)


def _group_order_bundle(group_name, labels, header, schedule_doc, line_idx):
	"""The quote/order artifact for a group: its readable part number as a bundle of built runs.

	A reconfigured schedule line that already holds this group keeps the part
	number it was quoted under.
	"""
	from illumenate_lighting.illumenate_lighting.api.fixture_group_order import ensure_order_bundle

	line = None
	if schedule_doc is not None and line_idx is not None:
		existing = schedule_doc.lines[line_idx]
		if existing.get("configured_group") == group_name:
			line = existing
	artifact = ensure_order_bundle(group_name, labels, frappe._dict(header), line=line)
	artifact["group_part_number"] = artifact["item_code"]
	return artifact


def _built_summary(artifact: dict[str, Any]) -> dict[str, Any]:
	"""What the build left in ERPNext, for the dialog's done screen."""
	item_code = artifact.get("item_code")
	bundle = item_code if item_code and frappe.db.exists("Product Bundle", item_code) else None
	return {
		"item_code": item_code,
		"bom": artifact.get("bom"),
		"product_bundle": bundle,
		"light_engines": artifact.get("light_engines") or [],
	}


def _work_order_result(
	artifact: dict[str, Any],
	product_type: str,
	qty: float,
	engineering_request: str,
	drivers: list,
	validation: dict[str, Any],
) -> dict[str, Any]:
	"""``header_values`` that make the Work Order build this configured Item."""
	item_code = artifact["item_code"]
	bom = artifact.get("bom")
	if not bom:
		# Nothing is kept: atomic_build rolls the build back on a failed result.
		engines = artifact.get("light_engines") or []
		if engines:
			parts = ", ".join(
				_("{0} ({1} per build)").format(e.get("item_code"), e.get("qty")) for e in engines
			)
			return _error(
				_("This build ships in pieces as a Product Bundle, so it has no BOM of its own and one "
				"Work Order cannot make it. Add it to a Material Request (Manufacture) or Sales Order "
				"instead; that builds its light engines ({0}) with their BOMs, and each light engine "
				"gets its own Work Order.").format(parts)
			)
		return _error(
			_("This build has no BOM, so a Work Order cannot make it. Add it to a Material Request or "
			"Sales Order instead.")
		)
	item = frappe.db.get_value("Item", item_code, ["item_name", "description", "stock_uom"], as_dict=True) or {}
	values = {
		"production_item": item_code,
		"bom_no": bom,
		"qty": qty,
		"item_name": item.get("item_name") or item_code,
		"description": artifact.get("description") or item.get("description"),
		"stock_uom": item.get("stock_uom"),
	}
	meta = frappe.get_meta(WORK_ORDER)
	links = {
		"ill_configurator_request": engineering_request,
		"ill_product_type": artifact.get("product_type") or product_type,
		"ill_configured_fixture": artifact.get("configured_fixture"),
		"ill_configured_tape_neon": artifact.get("configured_tape_neon"),
		"ill_configured_led_sheet": artifact.get("configured_led_sheet"),
		"ill_configured_product_doctype": artifact.get("source_doctype"),
		"ill_configured_product": artifact.get("source_name"),
	}
	values.update({k: v for k, v in links.items() if meta.has_field(k)})
	messages = list((validation.get("messages") or []) + (artifact.get("messages") or []))
	notes = []
	if drivers:
		notes.append(_("Included power supplies are not part of this Work Order's BOM; order them separately."))
	return {
		"success": True,
		"work_order": True,
		"header_values": values,
		"row_values": None,
		"accessory_rows": [],
		"product_type": product_type,
		"item_code": item_code,
		"bom": bom,
		"built": _built_summary(artifact),
		"configured_fixture": artifact.get("configured_fixture"),
		"configured_tape_neon": artifact.get("configured_tape_neon"),
		"configured_led_sheet": artifact.get("configured_led_sheet"),
		"messages": messages,
		"notes": notes,
	}


# ═══════════════════════════════════════════════════════════════════════
# QUOTATION LIFECYCLE HOOKS
# ═══════════════════════════════════════════════════════════════════════


def on_quotation_submit(doc, method=None):
	"""A submitted Quotation marks its DRAFT / READY schedule as QUOTED."""
	name = doc.get("ill_fixture_schedule")
	if not name or not frappe.db.exists(SCHEDULE_DOCTYPE, name):
		return
	schedule = frappe.get_doc(SCHEDULE_DOCTYPE, name)
	if cint(schedule.get("is_locked")) or schedule.status not in EDITABLE_SCHEDULE_STATUSES:
		return

	from illumenate_lighting.illumenate_lighting.doctype.ill_project_fixture_schedule.ill_project_fixture_schedule import (
		transition_schedule_status,
	)

	try:
		if schedule.status == "DRAFT":
			# The state machine only allows READY -> QUOTED; stepping through READY
			# keeps the "all lines configured" validation in force.
			transition_schedule_status(schedule, "READY")
			schedule.reload()
		transition_schedule_status(schedule, "QUOTED")
		schedule.add_comment("Info", _("Marked QUOTED by Quotation {0}").format(doc.name))
	except Exception:  # never block the Quotation submit on schedule bookkeeping
		frappe.log_error(
			title=f"Schedule QUOTED transition failed for Quotation {doc.name}",
			message=frappe.get_traceback(),
		)
		frappe.msgprint(
			_("Quotation submitted, but Fixture Schedule {0} could not be marked QUOTED. See Error Log.").format(name),
			indicator="orange",
			alert=True,
		)


def _still_quoted(schedule_name: str, ignore_quotation: str | None = None) -> bool:
	"""Whether a submitted Quotation or an open portal offer still stands on this schedule."""
	filters: dict[str, Any] = {"ill_fixture_schedule": schedule_name, "docstatus": 1}
	if ignore_quotation:
		filters["name"] = ["!=", ignore_quotation]
	if frappe.db.exists("Quotation", filters):
		return True
	return bool(frappe.db.exists("ilL-Quote-Offer", {"schedule": schedule_name, "state": ["in", ("ISSUED", "ACCEPTED")]}))


def reopen_in_place(schedule, ignore_quotation: str | None = None) -> bool:
	"""Put a QUOTED or ISSUE schedule back to an editable status without versioning it.

	A QUOTED schedule whose Quotations were all cancelled (no open offer) quotes
	nothing any more, so an amended or new Quotation keeps editing it under the
	same line names instead of a new version its rows do not point at. ISSUE
	(a cancelled or withdrawn order) reopens the same way. Returns whether the
	schedule was reopened.
	"""
	if cint(schedule.get("is_locked")):
		return False
	if schedule.status == "QUOTED" and not _still_quoted(schedule.name, ignore_quotation):
		new_status = "READY"
	elif schedule.status == "ISSUE" and not frappe.db.exists(
		"Sales Order", {"ill_fixture_schedule": schedule.name, "docstatus": 1}
	):
		new_status = "DRAFT"
	else:
		return False
	previous = schedule.status
	schedule.set_lifecycle_status(new_status, note=None)
	schedule.add_comment(
		"Info",
		_("Reopened from {0} to {1} so its draft Quotation / Sales Order can keep changing it.").format(
			previous, new_status
		),
	)
	return True


def on_quotation_cancel(doc, method=None):
	"""A cancelled Quotation that was the only one quoting its schedule reopens it (READY)."""
	name = doc.get("ill_fixture_schedule")
	if not name or not frappe.db.exists(SCHEDULE_DOCTYPE, name):
		return
	schedule = frappe.get_doc(SCHEDULE_DOCTYPE, name)
	try:
		if schedule.status == "QUOTED" and reopen_in_place(schedule, ignore_quotation=doc.name):
			return
	except Exception:  # never block the cancel on schedule bookkeeping
		frappe.log_error(
			title=f"Schedule reopen failed for cancelled Quotation {doc.name}",
			message=frappe.get_traceback(),
		)
	schedule.add_comment(
		"Info", _("Quotation {0} was cancelled; schedule status left unchanged.").format(doc.name)
	)


@frappe.whitelist(methods=["POST"])
def reopen_row(parent_doctype, parent_name, row_name):
	"""Read engineering input through the native ERP parent permission boundary."""
	_require_internal_user(parent_doctype)
	_require_parent_doctype(parent_doctype)
	parent = frappe.get_doc(parent_doctype, parent_name)
	parent.check_permission("write")
	if parent.docstatus != 0:
		frappe.throw("Only draft transaction rows can be configured")
	if parent_doctype == WORK_ORDER:
		# A Work Order holds one build on its header; row_name is the Work Order itself.
		row = parent
	else:
		row = next((row for row in parent.get("items") or [] if row.name == row_name), None)
	if not row:
		frappe.throw("Row does not belong to this document", frappe.PermissionError)
	line =frappe._dict({"name": row.name, "product_type": row.get("ill_product_type"), "ill_configurator_request": row.get("ill_configurator_request")})
	for field in ("configured_group", "configured_fixture", "configured_tape_neon", "configured_led_sheet"):
		line[field] = row.get("ill_" + field)
	return {"success": True, "request": _initial_request(line)}
