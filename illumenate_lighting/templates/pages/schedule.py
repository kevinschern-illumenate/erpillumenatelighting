# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

import functools
import hashlib
from pathlib import Path

import frappe

from illumenate_lighting.illumenate_lighting.api.configuration_contract import TAPE_NEON_CATEGORIES
from illumenate_lighting.illumenate_lighting.api.unit_conversion import convert_build_description_to_inches
from illumenate_lighting.illumenate_lighting.portal.errors import log_unexpected
from illumenate_lighting.illumenate_lighting.portal.schedule_lookup import (
	STANDARD_SELLING,
	Lookup,
	prefetch_schedule,
)
from illumenate_lighting.illumenate_lighting.portal.status import (
	schedule_status_description,
	schedule_status_label,
)
from illumenate_lighting.illumenate_lighting.portal.web_guard import require_login
from illumenate_lighting.illumenate_lighting.system_design.dealer_data import dimming_choices

no_cache = 1

# Page scripts are served as plain /assets files (plan 2.1); this hash busts browser caches on deploy.
SCHEDULE_JS = Path(__file__).resolve().parents[2] / "public" / "js" / "portal" / "schedule"


@functools.lru_cache(maxsize=1)
def _schedule_js_hash() -> str:
	digest = hashlib.sha1(usedforsecurity=False)
	for path in sorted(SCHEDULE_JS.glob("*.js")):
		digest.update(path.name.encode())
		digest.update(path.read_bytes())
	return digest.hexdigest()[:12]


def schedule_js_version() -> str:
	if frappe.conf.get("developer_mode"):
		_schedule_js_hash.cache_clear()
	return _schedule_js_hash()



def _is_stock_fixture_line(line):
	from illumenate_lighting.illumenate_lighting.portal.stock_fixture_lines import is_stock_fixture_line

	return is_stock_fixture_line(line)

def get_context(context):
	"""Get context for the schedule detail portal page."""
	require_login()
	context.schedule_js_version = schedule_js_version()

	# Check if this is a new schedule creation (routed from /portal/projects/<project>/schedules/new)
	project_name = frappe.form_dict.get("project")
	if project_name:
		# This is the new schedule creation flow
		return _get_new_schedule_context(context, project_name)

	# Get schedule name from path
	schedule_name = frappe.form_dict.get("schedule")
	if not schedule_name:
		frappe.throw("Schedule not specified", frappe.DoesNotExistError)

	# Get schedule with permission check
	if not frappe.db.exists("ilL-Project-Fixture-Schedule", schedule_name):
		frappe.throw("Schedule not found", frappe.DoesNotExistError)

	schedule = frappe.get_doc("ilL-Project-Fixture-Schedule", schedule_name)

	# Check permission via schedule permission hook
	from illumenate_lighting.illumenate_lighting.doctype.ill_project_fixture_schedule.ill_project_fixture_schedule import (
		has_permission,
	)

	if not has_permission(schedule, "read", frappe.session.user):
		frappe.throw("You don't have permission to view this schedule", frappe.PermissionError)

	# Check if user can edit
	can_edit = has_permission(schedule, "write", frappe.session.user)

	# Check if user can view pricing
	from illumenate_lighting.illumenate_lighting.api.exports import _check_pricing_permission
	can_view_pricing = _check_pricing_permission(frappe.session.user)

	# Check if user is a dealer (can create sales orders directly without quote)
	from illumenate_lighting.illumenate_lighting.doctype.ill_project.ill_project import (
		_is_dealer_user,
		_is_internal_user,
	)
	is_dealer = _is_dealer_user(frappe.session.user)
	is_internal = _is_internal_user(frappe.session.user)

	# Same policy the endpoint enforces, so the button and the API never diverge.
	from illumenate_lighting.illumenate_lighting.doctype.ill_project_fixture_schedule.ill_project_fixture_schedule import (
		can_convert_schedule_to_order,
	)
	can_create_order, order_denial = can_convert_schedule_to_order(schedule, frappe.session.user)
	# The button opens portal order intake, which also requires a Dealer of the
	# ordering company; explain instead of offering a button that will be refused.
	order_block_reason = None
	if not can_create_order and (is_dealer or is_internal):
		# D4: say when only the system design review stands in the way (never set with the gate off).
		from illumenate_lighting.illumenate_lighting.system_design.gate import order_block

		if order_block(schedule) == order_denial:
			order_block_reason = order_denial
	if can_create_order:
		from illumenate_lighting.illumenate_lighting.portal.offers import commercial_customer
		from illumenate_lighting.illumenate_lighting.portal.order_intake import buyer_denial

		order_block_reason = buyer_denial(commercial_customer(schedule))
		can_create_order = not order_block_reason

	# Dealers can toggle their customer-group tier pricing in-page. Resolve
	# their linked customer group up-front so the UI can label it without an
	# extra round-trip. This is distinct from can_view_pricing.
	can_show_dealer_pricing = is_dealer
	dealer_customer_group = None
	if is_dealer:
		from illumenate_lighting.illumenate_lighting.api.pricing_utils import (
			get_customer_for_session_user,
		)
		dealer_customer = get_customer_for_session_user()
		if dealer_customer:
			dealer_customer_group = frappe.db.get_value(
				"Customer", dealer_customer, "customer_group"
			)

	# Get project
	project = None
	if schedule.ill_project:
		project = frappe.get_doc("ilL-Project", schedule.ill_project)

	# Get lines
	lines = schedule.lines or []
	# Plan 2.6: one query per related DocType instead of one per line.
	lookup = Lookup()
	prefetch_schedule(lookup, lines)

	# Calculate summary stats
	total_qty = sum(line.qty or 0 for line in lines)
	illumenate_count = sum(1 for line in lines if line.manufacturer_type == "ILLUMENATE")
	other_count = sum(1 for line in lines if line.manufacturer_type == "OTHER")

	# If user can view pricing, pre-fetch pricing data for configured fixtures
	pricing_map = {}  # configured_fixture_id -> unit_price
	ctn_pricing_map = {}  # configured_tape_neon_id -> unit_price
	schedule_total = 0.0
	if can_view_pricing:
		# Collect all configured fixture IDs for batch pricing lookup
		cf_ids = [
			line.configured_fixture for line in lines
			if line.manufacturer_type == "ILLUMENATE" and line.configured_fixture
		]
		if cf_ids:
			# Batch fetch all pricing snapshots in a single query
			all_snapshots = frappe.get_all(
				"ilL-Child-Pricing-Snapshot",
				filters={"parent": ["in", cf_ids], "parenttype": "ilL-Configured-Fixture"},
				fields=["parent", "msrp_unit", "timestamp"],
				order_by="timestamp desc",
			)
			# Pick the latest snapshot per parent
			for snap in all_snapshots:
				if snap.parent not in pricing_map and snap.msrp_unit:
					pricing_map[snap.parent] = float(snap.msrp_unit)

		# Collect all configured tape/neon IDs for batch pricing lookup
		ctn_ids = [
			line.configured_tape_neon for line in lines
			if line.manufacturer_type == "ILLUMENATE" and line.configured_tape_neon
		]
		if ctn_ids:
			ctn_snapshots = frappe.get_all(
				"ilL-Child-Pricing-Snapshot",
				filters={"parent": ["in", ctn_ids], "parenttype": "ilL-Configured-Tape-Neon"},
				fields=["parent", "msrp_unit", "timestamp"],
				order_by="timestamp desc",
			)
			for snap in ctn_snapshots:
				if snap.parent not in ctn_pricing_map and snap.msrp_unit:
					ctn_pricing_map[snap.parent] = float(snap.msrp_unit)

	# Stock availability from the FULL schedule demand: component needs are
	# scaled by line qty and shared components compete for the same stock.
	from illumenate_lighting.illumenate_lighting.api.pricing_utils import (
		_get_product_bundle_items,
		batch_stock_for_schedule_lines,
		fixture_components,
	)

	fixture_component_cache = {}
	line_stock_specs = []
	for line in lines:
		if line.manufacturer_type == "ILLUMENATE" and any(line.get(k) for k in ("configured_group", "configured_tape_neon", "configured_led_sheet")):
			from illumenate_lighting.illumenate_lighting.portal.group_display import stock_components
			line_stock_specs.append({"key": line.idx, "qty": line.qty or 1, "components": stock_components(line)})
		elif line.manufacturer_type == "ILLUMENATE" and line.configured_fixture:
			if line.configured_fixture not in fixture_component_cache:
				if lookup.exists("ilL-Configured-Fixture", line.configured_fixture):
					fixture_component_cache[line.configured_fixture] = fixture_components(
						lookup.doc("ilL-Configured-Fixture", line.configured_fixture)
					)
				else:
					fixture_component_cache[line.configured_fixture] = []
			line_stock_specs.append({
				"key": line.idx,
				"qty": line.qty or 1,
				"components": fixture_component_cache[line.configured_fixture],
			})
		elif line.manufacturer_type == "ACCESSORY" and line.accessory_item:
			bundle_children = _get_product_bundle_items(line.accessory_item)
			if bundle_children:
				components = [
					("Accessory", child["item_code"], float(child["qty"]), child.get("uom") or "Nos")
					for child in bundle_children
				]
			else:
				components = [("Accessory", line.accessory_item, 1.0, "Nos")]
			line_stock_specs.append({"key": line.idx, "qty": line.qty or 1, "components": components})

	schedule_stock = (
		batch_stock_for_schedule_lines(line_stock_specs) if line_stock_specs else {"lines": {}, "shortages": [], "scope": None}
	)
	line_stock_map = schedule_stock["lines"]

	# Create enriched line data for template display
	# We'll add cf_details directly to each line for easy access in the template
	lines_with_details = []
	lines_json = []
	power_owner_keys = {
		line.get("power_supply_for_line") for line in lines if line.get("power_supply_for_line")
	}
	for line in lines:
		# Create a dict representation with all needed fields
		line_dict = {
			"idx": line.idx,
			# Edit/Configure links and line documents address the line by its stable key.
			"name": line.name,
			"line_key": line.get("line_key") or line.name,
			"line_id": line.line_id,
			"qty": line.qty,
			"location": line.location,
			"manufacturer_type": line.manufacturer_type,
			"notes": line.notes,
			"configured_group": line.get("configured_group"),
			"group_part_number": line.get("group_part_number"),
			"configured_fixture": line.configured_fixture,
			"ill_item_code": line.ill_item_code,
			"manufacturable_length_mm": line.manufacturable_length_mm,
			# ilLumenate fixture fields
			"product_type": line.product_type,
			"configuration_status": getattr(line, "configuration_status", None),
			"verification_status": line.get("verification_status"),
			"verification_reasons": line.get("verification_reasons"),
			"verification_request": line.get("verification_request"),
			"finder_session": line.get("finder_session"),
			"kit_template": getattr(line, "kit_template", None),
			"driver_template": line.get("driver_template"),
			"fixture_template": line.fixture_template,
			"fixture_template_name": None,  # Will be populated below
			# Tape/Neon fields
			"tape_neon_template": line.tape_neon_template,
			"tape_neon_template_name": None,  # Will be populated below
			"tape_neon_template_code": None,  # Will be populated below
			"tape_neon_template_description": "",  # Will be populated below
			"configured_tape_neon": line.configured_tape_neon,
			"ctn_details": {},  # Configured tape/neon details
			# LED Sheet fields
			"led_sheet_template": getattr(line, "led_sheet_template", None),
			"led_sheet_template_name": None,  # Will be populated below
			"configured_led_sheet": getattr(line, "configured_led_sheet", None),
			# Plan 3.2: lines whose configuration can pre-fill "Configure similar".
			"can_configure_similar": bool(
				(
					line.manufacturer_type == "ILLUMENATE"
					and any(
						line.get(field)
						for field in (
							"ill_configurator_request",
							"configured_fixture",
							"configured_tape_neon",
							"configured_led_sheet",
							"configured_group",
							"kit_template",
						)
					)
				)
				or (line.get("driver_template") and line.get("accessory_item"))
				or (_is_stock_fixture_line(line) and line.get("accessory_item"))
			),
			"cls_details": {},  # Configured LED Sheet display details
			# Accessory/Component fields
			"accessory_product_type": line.accessory_product_type,
			"accessory_item": line.accessory_item,
			"accessory_item_name": line.accessory_item_name,
			# Other manufacturer fields
			"manufacturer_name": line.manufacturer_name,
			"fixture_model_number": line.fixture_model_number,
			"trim_info": line.trim_info,
			"housing_model_number": line.housing_model_number,
			"driver_model_number": line.driver_model_number,
			"lamp_info": line.lamp_info,
			"dimming_protocol": line.dimming_protocol,
			"input_voltage": line.input_voltage,
			"other_finish": line.other_finish,
			"spec_sheet": line.spec_sheet,
			# Dealer-entered design data (System Designer D8)
			"watts_each": line.get("watts_each"),
			"input_voltage_v": line.get("input_voltage_v"),
			"voltage_class": line.get("voltage_class"),
			"third_party_drive": line.get("third_party_drive"),
			"third_party_ma": line.get("third_party_ma"),
			"third_party_dimming": line.get("third_party_dimming"),
			"design_line_role": line.get("design_line_role"),
			# Drawing import: a line drawn from a CAD fixture type ("OTHER.<code>") with its counted
			# instances, and the library type it came from (shown as "Drawn" on the page).
			"cad_run_id": line.get("cad_run_id"),
			"cad_type_code": line.get("cad_type_code"),
			"cad_count_detail": line.get("cad_count_detail"),
			"fixture_type_ref": line.get("fixture_type_ref"),
			"fixture_type_version": line.get("fixture_type_version"),
			"cf_details": {},
			# Included power supplies are their own lines under the fixture line.
			"power_supply_for_line": line.get("power_supply_for_line"),
			"has_power_supply_lines": bool(line.get("line_key") and line.line_key in power_owner_keys),
		}

		if line.get("configured_group"):
			from illumenate_lighting.illumenate_lighting.portal.group_display import details, run_labels
			line_dict["group_details"] = details(line.configured_group, run_labels(line))

		# For ilLumenate fixtures, fetch enriched details from configured fixture
		if line.manufacturer_type == "ILLUMENATE" and line.configured_fixture:
			cf_details = _get_configured_fixture_display_details(line.configured_fixture, lookup=lookup)
			line_dict["cf_details"] = cf_details

		# For ilLumenate fixtures with a fixture template, fetch the template name
		if line.manufacturer_type == "ILLUMENATE" and line.fixture_template:
			template_name = lookup.value("ilL-Fixture-Template", line.fixture_template, "template_name")
			if template_name:
				line_dict["fixture_template_name"] = template_name

		# For ilLumenate tape/neon lines, fetch template name/code/description and configured details
		if line.manufacturer_type == "ILLUMENATE" and line.tape_neon_template:
			tn_fields = lookup.value(
				"ilL-Tape-Neon-Template",
				line.tape_neon_template,
				["template_name", "template_code", "description"],
			)
			if tn_fields:
				line_dict["tape_neon_template_name"] = tn_fields.template_name
				line_dict["tape_neon_template_code"] = tn_fields.template_code
				line_dict["tape_neon_template_description"] = tn_fields.description or ""

		# For configured tape/neon, fetch display details
		if line.manufacturer_type == "ILLUMENATE" and line.configured_tape_neon:
			ctn_details = _get_configured_tape_neon_display_details(line.configured_tape_neon, lookup=lookup)
			line_dict["ctn_details"] = ctn_details

		# For ilLumenate LED Sheet lines, fetch template name and configured details
		if line.manufacturer_type == "ILLUMENATE" and getattr(line, "led_sheet_template", None):
			ls_template_name = lookup.value("ilL-LED-Sheet-Template", line.led_sheet_template, "template_name")
			if ls_template_name:
				line_dict["led_sheet_template_name"] = ls_template_name
		if line.manufacturer_type == "ILLUMENATE" and getattr(line, "configured_led_sheet", None):
			line_dict["cls_details"] = _get_configured_led_sheet_display_details(line.configured_led_sheet, lookup=lookup)

		# For accessory/component items, fetch item description
		if line.manufacturer_type == "ACCESSORY" and line.accessory_item:
			item_desc = lookup.value("Item", line.accessory_item, ["description", "item_name"])
			if item_desc:
				line_dict["accessory_item_description"] = item_desc.description or ""
				# Update item name if not set
				if not line_dict.get("accessory_item_name"):
					line_dict["accessory_item_name"] = item_desc.item_name

			# Parse variant_selections JSON if present
			variant_selections_raw = getattr(line, "variant_selections", None)
			if variant_selections_raw:
				import json as _json
				try:
					line_dict["variant_selections"] = _json.loads(variant_selections_raw)
				except (ValueError, TypeError):
					line_dict["variant_selections"] = {}
				if not isinstance(line_dict["variant_selections"], dict):
					line_dict["variant_selections"] = {}
				# Configured catalog products store {selections, ...}; show only the choices.
				if isinstance(line_dict["variant_selections"].get("selections"), dict):
					line_dict["variant_selections"] = line_dict["variant_selections"]["selections"]

		# Power supply lines name their template and, once configured, its part number and options.
		if line.manufacturer_type == "ACCESSORY" and line.get("driver_template"):
			from illumenate_lighting.illumenate_lighting.portal.driver_configuration import (
				driver_configuration,
				selection_labels,
			)

			driver = driver_configuration(line) or {}
			line_dict["driver_template_name"] = (
				lookup.value("ilL-Driver-Template", line.driver_template, "template_name")
				or line.driver_template
			)
			line_dict["driver_part_number"] = driver.get("part_number")
			line_dict["variant_selections"] = selection_labels(driver.get("selections") or {})

		# Pre-Assembled (vendor-built) fixtures name their template and, once configured, our part
		# number and their choices.
		if _is_stock_fixture_line(line):
			from illumenate_lighting.illumenate_lighting.portal.stock_fixture_lines import (
				selection_labels as stock_fixture_labels,
			)
			from illumenate_lighting.illumenate_lighting.portal.stock_fixture_lines import (
				stock_fixture_configuration,
			)

			stored = stock_fixture_configuration(line) or {}
			line_dict["is_stock_fixture"] = True
			line_dict["stock_fixture_template_name"] = (
				lookup.value("ilL-Fixture-Template", line.fixture_template, "template_name")
				or line.fixture_template
			)
			line_dict["stock_fixture_part_number"] = stored.get("part_number")
			line_dict["variant_selections"] = stock_fixture_labels(stored)

		# Parse variant_selections for Extrusion Kit lines to extract display selections
		if getattr(line, "product_type", None) == "Extrusion Kit":
			import json as _json

			if line_dict["kit_template"]:
				line_dict["kit_template_name"] = (
					lookup.value("ilL-Extrusion-Kit-Template", line_dict["kit_template"], "template_name")
					or line_dict["kit_template"]
				)
			vs_raw = getattr(line, "variant_selections", None)
			if vs_raw:
				try:
					vs_data = _json.loads(vs_raw) if isinstance(vs_raw, str) else vs_raw
					line_dict["kit_selections"] = vs_data.get("selections", {})
					line_dict["kit_part_number"] = vs_data.get("part_number", "")
					line_dict["kit_build_description"] = vs_data.get("build_description", "")
				except (ValueError, TypeError):
					pass

		# Populate pricing if user can view pricing
		if can_view_pricing:
			fixture_snapshot_price = (
				pricing_map.get(line.configured_fixture)
				if line.manufacturer_type == "ILLUMENATE" and line.configured_fixture
				else None
			)
			ctn_snapshot_price = (
				ctn_pricing_map.get(line.configured_tape_neon)
				if line.manufacturer_type == "ILLUMENATE" and line.configured_tape_neon
				else None
			)
			msrp = compute_line_msrp(
				line,
				cf_details=line_dict.get("cf_details"),
				cls_details=line_dict.get("cls_details"),
				fixture_snapshot_price=fixture_snapshot_price,
				ctn_snapshot_price=ctn_snapshot_price,
				lookup=lookup,
			)

			if msrp["unit"]:
				line_dict["unit_price"] = msrp["unit"]
				line_dict["line_total"] = msrp["unit"] * (line.qty or 1)
				schedule_total += line_dict["line_total"]

			# Add driver MSRP as separate sub-line pricing for ilLumenate fixtures
			if msrp["driver_unit"]:
				line_dict["driver_unit_price"] = msrp["driver_unit"]
				line_dict["driver_line_total"] = msrp["driver_unit"] * (line.qty or 1)
				schedule_total += line_dict["driver_line_total"]

		# Attach stock availability (schedule-level allocation, keyed by line idx)
		if line.manufacturer_type == "ILLUMENATE" and line.idx in line_stock_map:
			line_dict["stock_availability"] = line_stock_map.get(line.idx, {})
		elif getattr(line, "product_type", None) == "Extrusion Kit":
			kit_stock = _compute_kit_stock_for_line(line, is_dealer or is_internal)
			if kit_stock:
				line_dict["stock_availability"] = kit_stock
		elif line.manufacturer_type == "ACCESSORY" and line.accessory_item:
			acc_stock = line_stock_map.get(line.idx)
			if acc_stock:
				line_dict["stock_availability"] = acc_stock

		lines_with_details.append(line_dict)
		lines_json.append(line_dict)

	# Schedule-level stock summary
	stock_lines_total = sum(
		1 for ld in lines_with_details
		if ld.get("stock_availability")
	)
	stock_lines_in_stock = sum(
		1 for ld in lines_with_details
		if ld.get("stock_availability", {}).get("all_in_stock")
	)

	context.schedule = schedule
	context.schedule_total = schedule_total
	context.project = project
	context.lines = lines_with_details  # Use enriched lines instead of raw child table
	context.lines_json = lines_json
	context.can_edit = can_edit
	from illumenate_lighting.illumenate_lighting.portal.site_flags import (
		activity_timeline_enabled,
		bulk_edit_enabled,
		keyboard_shortcuts_enabled,
		line_copy_enabled,
		part_number_decode_enabled,
		presets_enabled,
		recent_products_enabled,
		schedule_import_enabled,
		stale_badge_enabled,
		undo_enabled,
	)

	context.line_copy_enabled = line_copy_enabled()
	context.bulk_edit_enabled = bool(
		can_edit and not schedule.get("is_locked") and schedule.status in ("DRAFT", "READY") and bulk_edit_enabled()
	)
	context.part_number_decode_enabled = bool(can_edit and part_number_decode_enabled())
	context.presets_enabled = bool(can_edit and presets_enabled())
	context.recent_products_enabled = bool(can_edit and recent_products_enabled())
	# Plan 3.9: viewers see the badge too; only editors get the review link.
	context.stale_badge_enabled = stale_badge_enabled()
	# Plan 3.10/3.11/3.13: Undo is for editors; the timeline and shortcuts are read-only aids.
	context.undo_enabled = bool(can_edit and undo_enabled())
	context.activity_timeline_enabled = activity_timeline_enabled()
	context.keyboard_shortcuts_enabled = keyboard_shortcuts_enabled()
	context.schedule_import_enabled = bool(
		can_edit and not schedule.get("is_locked") and schedule.status in ("DRAFT", "READY") and schedule_import_enabled()
	)
	if context.schedule_import_enabled:
		from illumenate_lighting.illumenate_lighting.portal.schedule_import import (
			TEMPLATE_COLUMNS,
			TEMPLATE_ROWS,
		)

		context.import_columns = list(TEMPLATE_COLUMNS)
		context.import_template_rows = [list(row) for row in TEMPLATE_ROWS]
	# Draw-to-quote (CAD toolkit plan 2.7): staff and pilot dealers who can edit import a drawing
	# package. A locked or quoted schedule imports into a new version, so the button stays.
	from illumenate_lighting.illumenate_lighting.system_design.cad_access import (
		enabled_for as cad_enabled_for,
	)

	context.drawing_import_enabled = bool(can_edit and cad_enabled_for())
	context.design_dimming_protocols = dimming_choices() if can_edit else []
	from illumenate_lighting.illumenate_lighting.portal.staff import allowed

	context.can_issue_packet = can_edit or allowed("engineering")
	context.can_view_pricing = can_view_pricing
	from illumenate_lighting.illumenate_lighting.portal.site_flags import configuration_compare_enabled

	context.compare_enabled = configuration_compare_enabled()
	context.is_dealer = is_dealer
	context.is_internal = is_internal
	context.can_create_order = can_create_order
	context.order_block_reason = order_block_reason
	# System Designer entry, current design and D4 review state (WP-4.5); None hides them.
	from illumenate_lighting.illumenate_lighting.system_design.portal_pages import schedule_card

	context.system_design = schedule_card(schedule)
	context.can_show_dealer_pricing = can_show_dealer_pricing
	# Plan 3.14: the dealer pricing toggle starts where the user last left it.
	context.dealer_pricing_on = False
	if can_show_dealer_pricing and can_view_pricing:
		from illumenate_lighting.illumenate_lighting.portal.user_preferences import show_dealer_pricing

		context.dealer_pricing_on = show_dealer_pricing(frappe.session.user)
	context.dealer_customer_group = dealer_customer_group
	context.total_qty = total_qty
	context.illumenate_count = illumenate_count
	context.other_count = other_count
	context.stock_lines_total = stock_lines_total
	context.stock_lines_in_stock = stock_lines_in_stock
	context.stock_lines_unknown = sum(
		1 for line in lines_with_details
		if line.get("stock_availability", {}).get("availability") == "unknown"
	)
	context.stock_shortages = schedule_stock.get("shortages") or []
	# Week-rounded "parts expected" date; only present when the portal Availability switch is on.
	context.stock_parts_eta_label = schedule_stock.get("parts_eta_label")
	context.stock_scope = schedule_stock.get("scope")
	context.schedule_status_class = schedule_status_class
	context.schedule_status_label = schedule_status_label
	context.schedule_status_description = schedule_status_description
	from illumenate_lighting.illumenate_lighting.portal.status import SALES_EMAIL

	context.sales_email = SALES_EMAIL
	# One status vocabulary for page scripts (UI-4).
	from illumenate_lighting.illumenate_lighting.portal.status import export_status_map, schedule_status_map

	status_map = schedule_status_map()
	context.status_labels = {status: meta["label"] for status, meta in status_map.items()}
	context.status_classes = {status: meta["css"] for status, meta in status_map.items()}
	context.export_statuses = export_status_map()
	context.open_offer = _open_offer(schedule.name)
	# FLOW-2: progress stepper, commercial thread and the one primary next step.
	from illumenate_lighting.illumenate_lighting.portal import schedule_commercial

	commercial = schedule_commercial.thread(schedule)
	unconfigured = schedule_commercial.unconfigured_lines(lines)
	# ISSUE is left only from here, once its order request is gone (or by staff).
	issue_transitions = []
	if schedule.status == "ISSUE" and can_edit and not schedule.get("is_locked"):
		from illumenate_lighting.illumenate_lighting.doctype.ill_project_fixture_schedule.ill_project_fixture_schedule import (
			allowed_portal_transitions,
		)

		issue_transitions = allowed_portal_transitions(schedule.status, frappe.session.user, schedule)
	context.issue_transitions = issue_transitions
	context.commercial = commercial
	context.progress_steps = schedule_commercial.progress(schedule.status, commercial)
	context.unconfigured_lines = unconfigured
	context.next_step = schedule_commercial.next_step(
		schedule,
		commercial,
		can_edit=can_edit,
		can_create_order=can_create_order and is_dealer,
		unconfigured=[label for label, _key in unconfigured],
		can_reopen="DRAFT" in issue_transitions,
	)
	context.title = schedule.schedule_name
	context.no_cache = 1

	return context


def _get_new_schedule_context(context, project_name):
	"""Get context for creating a new schedule."""
	# Validate project exists
	if not frappe.db.exists("ilL-Project", project_name):
		frappe.throw("Project not found", frappe.DoesNotExistError)

	project = frappe.get_doc("ilL-Project", project_name)

	# Check permission on project (user must be able to write to project to create schedules)
	from illumenate_lighting.illumenate_lighting.doctype.ill_project.ill_project import (
		has_permission as project_has_permission,
	)

	if not project_has_permission(project, "write", frappe.session.user):
		frappe.throw("You don't have permission to create schedules in this project", frappe.PermissionError)

	context.is_new = True
	context.project = project
	context.title = "Create Schedule"
	# "New schedule from drawing" (draw-to-quote WP 1.6): create, then open Import Drawing.
	from illumenate_lighting.illumenate_lighting.system_design.cad_access import (
		enabled_for as cad_enabled_for,
	)

	context.drawing_start_enabled = bool(cad_enabled_for())
	context.drawing_start = bool(context.drawing_start_enabled and frappe.form_dict.get("from_drawing"))
	context.no_cache = 1

	return context


def schedule_status_class(status):
	"""Return CSS class for schedule status badge (shared vocabulary)."""
	from illumenate_lighting.illumenate_lighting.portal.status import (
		schedule_status_class as _status_class,
	)

	return _status_class(status)


def _get_configured_fixture_display_details(configured_fixture_id, lookup=None):
	"""
	Get display-ready details for a configured fixture.

	Returns dict with computed values for portal display. ``lookup`` (plan 2.6)
	answers related-record reads from the schedule page's batched prefetch.
	"""
	lookup = lookup or Lookup()
	if not lookup.exists("ilL-Configured-Fixture", configured_fixture_id):
		frappe.log_error(
			message=f"Fixture ID: {configured_fixture_id}",
			title="Missing Configured Fixture"
		)
		return {}

	try:
		cf = lookup.doc("ilL-Configured-Fixture", configured_fixture_id)

		# Calculate length in inches
		length_mm = cf.manufacturable_overall_length_mm or 0
		length_inches = length_mm / 25.4 if length_mm else 0
		
		# Get fixture template code and name for SPEC display
		fixture_template_code = cf.fixture_template or None
		fixture_template_name = None
		if fixture_template_code:
			fixture_template_name = lookup.value("ilL-Fixture-Template", fixture_template_code, "template_name")

		details = {
			"part_number": cf.get("display_part_number") or cf.configured_item or cf.config_hash,
			"fixture_template_code": fixture_template_code,
			"fixture_template_name": fixture_template_name,
			"environment_rating": cf.environment_rating if hasattr(cf, "environment_rating") else None,
			"mounting_method": cf.mounting_method if hasattr(cf, "mounting_method") else None,
			"power_feed_type": cf.power_feed_type if hasattr(cf, "power_feed_type") else None,
			"finish": None,
			"lens_appearance": None,
			"cct": None,
			"cri": None,
			"led_package": None,
			"output_level": None,
			"estimated_delivered_output": cf.estimated_delivered_output if hasattr(cf, "estimated_delivered_output") else None,
			"include_power_supply": getattr(cf, "include_power_supply", 1),
			"power_supply": None,
			"power_supply_qty": None,
			"driver_input_voltage": None,
			"fixture_input_voltage": None,
			"manufacturable_length_mm": length_mm,
			"manufacturable_length_inches": round(length_inches, 1) if length_inches else None,
			"total_watts": cf.total_watts,
			# Multi-segment fields
			"is_multi_segment": cf.is_multi_segment if hasattr(cf, "is_multi_segment") else 0,
			"user_segment_count": cf.user_segment_count if hasattr(cf, "user_segment_count") else 0,
			"build_description": cf.build_description if hasattr(cf, "build_description") else "",
			"build_description_display": convert_build_description_to_inches(cf.build_description if hasattr(cf, "build_description") else ""),
			"total_endcaps": cf.total_endcaps if hasattr(cf, "total_endcaps") else 0,
			"total_mounting_accessories": cf.total_mounting_accessories if hasattr(cf, "total_mounting_accessories") else 0,
		}

		# Get finish display name
		if cf.finish:
			finish_doc = lookup.value("ilL-Attribute-Finish", cf.finish, ["code", "finish_name"])
			if finish_doc:
				details["finish"] = finish_doc.finish_name or finish_doc.code or cf.finish
			else:
				# Fallback to raw value
				details["finish"] = cf.finish

		# Get lens appearance and transmission
		lens_transmission = 1.0  # Default 100% if not found (as decimal)
		if cf.lens_appearance:
			lens_doc = lookup.value("ilL-Attribute-Lens Appearance", cf.lens_appearance, ["label", "transmission"])
			if lens_doc:
				details["lens_appearance"] = lens_doc.label or cf.lens_appearance
				if lens_doc.transmission:
					lens_transmission = lens_doc.transmission
			else:
				# Fallback to raw value
				details["lens_appearance"] = cf.lens_appearance

		# Get tape offering details (CCT, LED Package, Output Level, CRI)
		if cf.tape_offering:
			tape_offering = lookup.value(
				"ilL-Rel-Tape Offering",
				cf.tape_offering,
				["cct", "led_package", "output_level", "tape_spec", "cri"],
			)
			if tape_offering:
				details["cct"] = tape_offering.cct
				details["led_package"] = tape_offering.led_package
				
				# Get CRI display value
				if tape_offering.cri:
					cri_doc = lookup.value("ilL-Attribute-CRI", tape_offering.cri, ["cri_name", "code"])
					if cri_doc:
						details["cri"] = cri_doc.cri_name or cri_doc.code or tape_offering.cri
					else:
						details["cri"] = tape_offering.cri
				
				# Get fixture input voltage from tape spec
				if tape_offering.tape_spec:
					tape_spec_data = lookup.value("ilL-Spec-LED Tape", tape_offering.tape_spec, ["input_voltage"])
					if tape_spec_data and tape_spec_data.input_voltage:
						details["fixture_input_voltage"] = tape_spec_data.input_voltage

				# Get output level display name
				if tape_offering.output_level:
					output_level_doc = lookup.value(
						"ilL-Attribute-Output Level", tape_offering.output_level, ["output_level_name", "value"]
					)
					if output_level_doc:
						details["output_level"] = output_level_doc.output_level_name
						# Fallback: calculate estimated delivered output if not stored on fixture
						# (for older fixtures that don't have the field populated)
						if not details["estimated_delivered_output"] and output_level_doc.value:
							delivered = output_level_doc.value * lens_transmission
							details["estimated_delivered_output"] = round(delivered, 1)
						else:
							# Fallback to raw value
							details["output_level"] = tape_offering.output_level
			else:
				# Tape offering doc not found - try to parse CCT from tape_offering name
				# Format is typically: LED-HD-SW-I-30K-750-3M-WH
				# Try to extract CCT (e.g., "30K")
				import re
				cct_match = re.search(r'(\d{2}K)', cf.tape_offering)
				if cct_match:
					details["cct"] = cct_match.group(1)

		# Get driver/power supply info from drivers child table
		if cf.drivers:
			driver_items = []
			driver_input_voltages = []
			total_driver_qty = 0
			driver_msrp_total = 0.0
			for driver_alloc in cf.drivers:
				if driver_alloc.driver_item:
					# driver_alloc.driver_item is the Item code (ID)
					# Find the ilL-Spec-Driver linked to this Item
					driver_spec = lookup.first_where(
						"ilL-Spec-Driver", "item", driver_alloc.driver_item, ["input_voltage", "max_wattage"]
					)

					# Build driver display string with ID and quantity in parentheses
					driver_qty = driver_alloc.driver_qty or 1
					total_driver_qty += driver_qty
					# Use the item code (driver_alloc.driver_item) as the display ID
					if driver_qty > 1:
						driver_items.append(f"{driver_alloc.driver_item} ({driver_qty})")
					else:
						driver_items.append(driver_alloc.driver_item)

					# Get input voltage from driver spec
					if driver_spec and driver_spec.input_voltage:
						driver_input_voltages.append(driver_spec.input_voltage)

					# Look up driver MSRP from Item Price
					driver_price = lookup.first_where(
						"Item Price", "item_code", driver_alloc.driver_item, "price_list_rate", STANDARD_SELLING
					)
					if driver_price:
						driver_msrp_total += float(driver_price) * driver_qty

			if driver_items:
				details["power_supply"] = ", ".join(driver_items)
				details["power_supply_qty"] = total_driver_qty
			if driver_input_voltages:
				# Remove duplicates and join
				unique_voltages = list(dict.fromkeys(driver_input_voltages))
				details["driver_input_voltage"] = ", ".join(unique_voltages)
			if driver_msrp_total > 0 and cf.get("build_schema_version") != 2:
				details["driver_msrp_unit"] = round(driver_msrp_total, 2)

		return details
	except Exception as e:
		# One broken record must not break the whole schedule page; log it with traceback.
		log_unexpected(e, "Schedule Display Error", {"Fixture": configured_fixture_id})
		return {}


def _get_msrp_from_variant_selections(line):
	"""Extract total_price_msrp from a schedule line's variant_selections JSON.

	Checks ``pricing.total_price_msrp`` first, then falls back to
	``computed.total_price_msrp``.  Returns ``None`` when unavailable.
	"""
	vs_raw = getattr(line, "variant_selections", None)
	if not vs_raw:
		return None
	import json as _json_vs
	try:
		vs_data = _json_vs.loads(vs_raw) if isinstance(vs_raw, str) else vs_raw
		msrp = (vs_data.get("pricing") or {}).get("total_price_msrp")
		if not msrp:
			msrp = (vs_data.get("computed") or {}).get("total_price_msrp")
		return float(msrp) if msrp else None
	except (ValueError, TypeError):
		return None


def compute_line_msrp(
	line,
	cf_details=None,
	cls_details=None,
	fixture_snapshot_price=None,
	ctn_snapshot_price=None,
	lookup=None,
):
	"""Compute the MSRP unit price (and driver MSRP unit) for a schedule line.

	Centralises the per-line MSRP resolution logic so it can be shared between
	the schedule page context (``get_context``) and the dealer pricing API
	endpoint, keeping both in sync.

	Args:
		line: A schedule line document/child row.
		cf_details: Pre-computed configured-fixture display details (used for
			the driver MSRP sub-line).  When ``None`` and needed, it is fetched.
		cls_details: Pre-computed configured LED sheet display details (used for
			panel line MSRP).  When ``None`` and needed, it is fetched.
		fixture_snapshot_price: Latest pricing-snapshot ``msrp_unit`` for the
			line's configured fixture, when already resolved by the caller.
		ctn_snapshot_price: Latest pricing-snapshot ``msrp_unit`` for the line's
			configured tape/neon, when already resolved by the caller.
		lookup: Optional request-scoped ``schedule_lookup.Lookup`` (plan 2.6).

	Returns:
		dict with keys ``unit`` (float | None) and ``driver_unit`` (float | None).
	"""
	unit_price = None
	mt = line.manufacturer_type
	lookup = lookup or Lookup()

	if mt == "ILLUMENATE" and line.get("configured_group"):
		from illumenate_lighting.illumenate_lighting.api.fixture_group_bom import current_estimate
		unit_price = current_estimate(frappe.get_doc("ilL-Configured-Group", line.configured_group))
	elif mt == "ILLUMENATE" and line.configured_fixture:
		fixture = lookup.doc("ilL-Configured-Fixture", line.configured_fixture)
		if fixture.get("build_schema_version") == 2:
			from illumenate_lighting.illumenate_lighting.api.linear_build import current_estimate
			unit_price = current_estimate(fixture)
		else:
			unit_price = fixture_snapshot_price
	elif mt == "ILLUMENATE" and line.configured_tape_neon:
		configured = lookup.doc("ilL-Configured-Tape-Neon", line.configured_tape_neon)
		if configured.get("build_schema_version") == 2:
			from illumenate_lighting.illumenate_lighting.api.tape_neon_build import current_estimate
			unit_price = current_estimate(configured)
		else:
			unit_price = ctn_snapshot_price
		# Fallback: read from variant_selections when snapshot pricing is missing
		if not unit_price:
			unit_price = _get_msrp_from_variant_selections(line)
	elif mt == "ILLUMENATE" and getattr(line, "configured_led_sheet", None):
		if cls_details is None:
			cls_details = _get_configured_led_sheet_display_details(line.configured_led_sheet, lookup=lookup)
		unit_price = (cls_details or {}).get("msrp")
	elif getattr(line, "product_type", None) in TAPE_NEON_CATEGORIES and getattr(line, "tape_neon_template", None):
		unit_price = _get_msrp_from_variant_selections(line)
	elif getattr(line, "product_type", None) == "Extrusion Kit":
		vs_raw = getattr(line, "variant_selections", None)
		if vs_raw:
			import json as _json_kit
			try:
				vs_data = _json_kit.loads(vs_raw) if isinstance(vs_raw, str) else vs_raw
				kit_msrp = (vs_data.get("pricing") or {}).get("total_price_msrp")
				if kit_msrp:
					unit_price = float(kit_msrp)
			except (ValueError, TypeError):
				pass
	elif mt == "ACCESSORY" and line.accessory_item:
		item_price = lookup.first_where("Item Price", "item_code", line.accessory_item, "price_list_rate", STANDARD_SELLING)
		if item_price:
			unit_price = float(item_price)

	driver_unit = None
	if mt == "ILLUMENATE" and line.configured_fixture:
		if cf_details is None:
			cf_details = _get_configured_fixture_display_details(line.configured_fixture, lookup=lookup)
		driver_msrp = (cf_details or {}).get("driver_msrp_unit")
		if driver_msrp:
			driver_unit = float(driver_msrp)

	return {
		"unit": float(unit_price) if unit_price else None,
		"driver_unit": driver_unit,
	}


def _get_configured_tape_neon_display_details(configured_tape_neon_id, lookup=None):
	"""
	Get display-ready details for a configured tape/neon product.

	Returns dict with computed values for portal display.
	"""
	lookup = lookup or Lookup()
	if not lookup.exists("ilL-Configured-Tape-Neon", configured_tape_neon_id):
		frappe.log_error(
			message=f"Tape/Neon ID: {configured_tape_neon_id}",
			title="Missing Configured Tape/Neon"
		)
		return {}

	try:
		ctn = lookup.doc("ilL-Configured-Tape-Neon", configured_tape_neon_id)

		# Calculate length in inches
		length_mm = ctn.manufacturable_length_mm or 0
		length_inches = length_mm / 25.4 if length_mm else 0

		details = {
			"part_number": ctn.part_number or ctn.config_hash,
			"product_category": ctn.product_category,
			"tape_neon_template": ctn.tape_neon_template,
			"cct": ctn.cct,
			"output_level": ctn.output_level,
			"environment_rating": ctn.environment_rating,
			"mounting_method": ctn.mounting_method,
			"finish": ctn.finish,
			"pcb_mounting": ctn.pcb_mounting,
			"pcb_finish": ctn.pcb_finish,
			"feed_type": ctn.feed_type,
			"total_watts": ctn.total_watts,
			"watts_per_foot": ctn.watts_per_foot,
			"total_segments": ctn.total_segments,
			"assembly_mode": ctn.assembly_mode,
			"build_description": ctn.build_description,
			"manufacturable_length_mm": length_mm,
			"manufacturable_length_inches": round(length_inches, 1) if length_inches else None,
		}

		return details
	except Exception as e:
		# One broken record must not break the whole schedule page; log it with traceback.
		log_unexpected(e, "Schedule Display Error", {"Tape/Neon": configured_tape_neon_id})
		return {}


def _get_configured_led_sheet_display_details(configured_led_sheet_id, lookup=None):
	"""Get display-ready details for a configured LED Sheet product.

	Returns a dict of enriched values (part number, template, spec, selected
	options, requested dimensions, total panels, groups, total watts, whether
	power supplies are included, and MSRP) for portal display.
	"""
	lookup = lookup or Lookup()
	if not configured_led_sheet_id or not lookup.exists("ilL-Configured-LED-Sheet", configured_led_sheet_id):
		return {}

	try:
		cls = lookup.doc("ilL-Configured-LED-Sheet", configured_led_sheet_id)
		return {
			"name": cls.name,
			"part_number": cls.part_number or cls.config_hash,
			"sheet_template": cls.sheet_template,
			"sheet_spec": cls.sheet_spec,
			"cct": cls.selected_cct,
			"output_level": cls.selected_output_level,
			"environment_rating": cls.selected_environment_rating,
			"mounting": cls.selected_mounting,
			"finish": cls.selected_finish,
			"coverage_width_ft": cls.coverage_width_ft,
			"coverage_height_ft": cls.coverage_height_ft,
			"total_coverage_sqft": cls.total_coverage_sqft,
			"sheets_needed": cls.sheets_needed,
			"total_panels": cls.sheets_needed,
			"total_groups": cls.total_groups,
			"total_system_watts": cls.total_system_watts,
			"include_power_supply": bool(cls.include_power_supply),
			"msrp": float(cls.msrp or 0),
		}
	except Exception as e:
		# One broken record must not break the whole schedule page; log it with traceback.
		log_unexpected(e, "Schedule Display Error", {"LED Sheet": configured_led_sheet_id})
		return {}


def _compute_kit_stock_for_line(line, show_qty: bool) -> dict | None:
	"""
	Compute stock availability for an Extrusion Kit schedule line.

	Extracts attribute selections from the line's ``variant_selections`` JSON,
	resolves kit components via ``get_kit_component_stock``, and transforms
	the result into the standard ``stock_availability`` format used by the
	schedule template.

	``get_kit_component_stock`` reports *per-kit* quantities, so the required
	quantities are scaled by ``line.qty`` to match what the Sales Order will
	actually consume for a multi-kit line.

	Args:
		line: Child table row from ilL-Project-Fixture-Schedule.
		show_qty: Whether to include numeric quantities (for dealers/internal).

	Returns:
		dict matching the ``stock_availability`` shape, or None if resolution fails.
	"""
	import json as _json

	vs_raw = getattr(line, "variant_selections", None)
	if not vs_raw:
		return None

	try:
		vs = _json.loads(vs_raw) if isinstance(vs_raw, str) else vs_raw
	except (ValueError, TypeError):
		return None

	selections = vs.get("selections", {})
	kt = (
		selections.get("kit_template")
		or getattr(line, "kit_template", None)
	)
	if not kt:
		return None

	from illumenate_lighting.illumenate_lighting.api.extrusion_kit_configurator import (
		get_kit_component_stock,
	)

	stock_result = get_kit_component_stock(
		kit_template=kt,
		finish=selections.get("finish", ""),
		lens_appearance=selections.get("lens_appearance", ""),
		mounting_method=selections.get("mounting_method", ""),
	)

	if stock_result.get("availability") == "unknown":
		from illumenate_lighting.illumenate_lighting.api.pricing_utils import unavailable_stock
		return unavailable_stock()
	if not stock_result.get("success"):
		return None

	kit_qty = frappe.utils.flt(getattr(line, "qty", None)) or 1
	components = stock_result.get("components", [])

	items = []
	all_in_stock = True
	for c in components:
		qty_required = frappe.utils.flt(c.get("qty_per_kit") or 0) * kit_qty
		is_sufficient = bool(c.get("item_code")) and (
			frappe.utils.flt(c.get("stock_qty") or 0) >= qty_required
		)
		all_in_stock = all_in_stock and is_sufficient

		entry = {
			"item_code": c.get("item_code") or "",
			"item_name": c.get("item_name") or "",
			"component_type": c.get("component", ""),
			"is_sufficient": is_sufficient,
			"lead_time_class": c.get("lead_time_class", ""),
		}
		if show_qty:
			entry["qty_required"] = qty_required
			entry["qty_available"] = c.get("stock_qty", 0)
		items.append(entry)

	return {"all_in_stock": all_in_stock, "items": items}


def _open_offer(schedule_name):
	"""The issued quote a status change away from QUOTED would supersede, if any."""
	offer = frappe.get_all(
		"ilL-Quote-Offer",
		filters={"schedule": schedule_name, "state": "ISSUED"},
		fields=["name", "valid_until"],
		order_by="creation desc",
		limit=1,
	)
	if not offer:
		return None
	valid_until = offer[0].valid_until
	return {
		"name": offer[0].name,
		"valid_until": frappe.utils.format_date(valid_until) if valid_until else None,
	}
