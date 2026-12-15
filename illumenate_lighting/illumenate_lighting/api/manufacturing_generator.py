# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""
Manufacturing Artifacts Generator

This module provides APIs to generate manufacturing artifacts (Item, BOM, Work Order)
from a Configured Fixture. It implements:

- Epic 2: Configured Item generation (ILL-... code + reuse rules)
- Epic 3: BOM generation with BOM roles
- Epic 5: Work Order creation with operations + traveler notes
- Epic 6: Workflow trigger points (idempotency)
- Epic 7: Serial/Batch MVP wiring setup

API Endpoints:
- generate_manufacturing_artifacts: Main entry point to create Item/BOM/WO from configured fixture
- generate_from_sales_order: Generate artifacts for all configured fixtures on a Sales Order
"""

import json
import math
from typing import Any, Optional

import frappe
from frappe import _
from frappe.utils import flt

from illumenate_lighting.illumenate_lighting.api import tape_strips
from illumenate_lighting.illumenate_lighting.api.configuration_contract import (
	DEFAULT_UOM,
	is_count_uom,
)

# Engine version for tracking
ENGINE_VERSION = "1.0.0"

# Item group for configured fixtures
CONFIGURED_ITEM_GROUP = "Configured Fixtures"

# Item groups for configured tape/neon
CONFIGURED_TAPE_ITEM_GROUP = "Configured LED Tape"
CONFIGURED_COB_TAPE_ITEM_GROUP = "Configured COB Tape"
CONFIGURED_NEON_ITEM_GROUP = "Configured LED Neon"
CONFIGURED_TAPE_NEON_ITEM_GROUPS = {
	"LED Tape": CONFIGURED_TAPE_ITEM_GROUP,
	"COB Tape": CONFIGURED_COB_TAPE_ITEM_GROUP,
	"LED Neon": CONFIGURED_NEON_ITEM_GROUP,
}


def configured_tape_neon_item_group(product_category):
	"""Item Group for a configured tape/neon Item of *product_category* (LED Tape by default)."""
	return CONFIGURED_TAPE_NEON_ITEM_GROUPS.get(product_category, CONFIGURED_TAPE_ITEM_GROUP)

# Brand applied to all configured items so the Pricing Rule can match
ILLUMENATE_BRAND = "ilLumenate Lighting"

# Price list used for MSRP Item Prices
DEFAULT_SELLING_PRICE_LIST = "Standard Selling"

# Operations template for work orders (MVP)
OPERATIONS_TEMPLATE = [
	{"operation": "Cut Profile", "workstation": "Cutting Station", "time_in_mins": 15},
	{"operation": "Cut Lens", "workstation": "Cutting Station", "time_in_mins": 10},
	{"operation": "Cut Tape", "workstation": "Cutting Station", "time_in_mins": 10},
	{"operation": "Solder/Terminate", "workstation": "Assembly Station", "time_in_mins": 20},
	{"operation": "Assemble", "workstation": "Assembly Station", "time_in_mins": 30},
	{"operation": "Test", "workstation": "Test Station", "time_in_mins": 15},
	{"operation": "Label", "workstation": "Packaging Station", "time_in_mins": 5},
	{"operation": "Pack", "workstation": "Packaging Station", "time_in_mins": 10},
	{"operation": "Ship", "workstation": "Shipping Station", "time_in_mins": 5},
]


@frappe.whitelist(methods=["POST"])
def generate_manufacturing_artifacts(
	configured_fixture_id: str,
	qty: int = 1,
	skip_if_exists: bool = True,
	bom_name: Optional[str] = None,
	sales_order: Optional[str] = None,
	sales_order_item: Optional[str] = None,
) -> dict[str, Any]:
	"""
	Generate manufacturing artifacts (Item, BOM, Work Order) for a Configured Fixture.

	This is the main entry point for manufacturing artifact generation. It implements:
	- Epic 2: Configured Item generation with ILL-... naming
	- Epic 3: BOM generation with all component roles
	- Epic 5: Work Order with operations and traveler notes
	- Epic 6: Idempotency (skip/warn if artifacts exist)

	Args:
		configured_fixture_id: Name of the ilL-Configured-Fixture document
		qty: Quantity to manufacture (default: 1)
		skip_if_exists: If True, skip creation if artifacts already exist (default: True)
		bom_name: Optional BOM to use for the Work Order instead of the fixture default
		sales_order: Optional Sales Order the Work Order is being produced for. When
			provided, Work Order idempotency is scoped to this Sales Order so that
			repeat orders for the same configured product each get their own Work
			Order instead of silently reusing another order's Work Order.

	Returns:
		dict: Response with created/existing artifact references and status messages
	"""
	try:
		qty = int(qty)
	except (ValueError, TypeError):
		qty = 1

	response = {
		"success": True,
		"messages": [],
		"item_code": None,
		"bom_name": None,
		"work_order_name": None,
		"created": {"item": False, "bom": False, "work_order": False},
		"skipped": {"item": False, "bom": False, "work_order": False},
	}

	# Validate configured fixture exists
	if not frappe.db.exists("ilL-Configured-Fixture", configured_fixture_id):
		response["success"] = False
		response["messages"].append({
			"severity": "error",
			"text": f"Configured Fixture '{configured_fixture_id}' not found",
		})
		return response

	fixture = frappe.get_doc("ilL-Configured-Fixture", configured_fixture_id)

	# Step 1: Create or get configured Item (Epic 2)
	item_result = _create_or_get_configured_item(fixture, skip_if_exists)
	response["item_code"] = item_result["item_code"]
	response["messages"].extend(item_result["messages"])
	response["created"]["item"] = item_result["created"]
	response["skipped"]["item"] = item_result["skipped"]

	if not item_result["success"]:
		response["success"] = False
		return response

	# Step 2: Create or get BOM (Epic 3), or honor a line-specific BOM.
	using_requested_bom = bool(bom_name)
	if bom_name:
		bom_result = _get_requested_bom_result(bom_name, item_result["item_code"])
	else:
		bom_result = _create_or_get_bom(fixture, item_result["item_code"], skip_if_exists)
	response["bom_name"] = bom_result["bom_name"]
	response["messages"].extend(bom_result["messages"])
	response["created"]["bom"] = bom_result["created"]
	response["skipped"]["bom"] = bom_result["skipped"]

	if not bom_result["success"]:
		response["success"] = False
		return response

	# Step 3: Create or get Work Order (Epic 5)
	wo_result = _create_or_get_work_order(
		fixture, item_result["item_code"], bom_result["bom_name"], qty, skip_if_exists,
		sales_order=sales_order,
		sales_order_item=sales_order_item,
	)
	response["work_order_name"] = wo_result["work_order_name"]
	response["messages"].extend(wo_result["messages"])
	response["created"]["work_order"] = wo_result["created"]
	response["skipped"]["work_order"] = wo_result["skipped"]

	if not wo_result["success"]:
		response["success"] = False
		return response

	# Update configured fixture with links (Epic 6). A requested BOM can be line-specific,
	# so don't overwrite the configured product's default BOM with it.
	if using_requested_bom:
		_update_fixture_item_work_order_links(fixture, item_result["item_code"], wo_result["work_order_name"])
	else:
		_update_fixture_links(fixture, item_result["item_code"], bom_result["bom_name"], wo_result["work_order_name"])

	response["messages"].append({
		"severity": "info",
		"text": f"Manufacturing artifacts generated successfully for {configured_fixture_id}",
	})

	return response


@frappe.whitelist(methods=["POST"])
def generate_from_sales_order(sales_order: str, automatic=False) -> dict[str, Any]:
	"""
	Generate manufacturing artifacts for all configured fixtures on a Sales Order.

	Implements Epic 6 Task 6.1: Button on Sales Order to generate Item/BOM/WO.

	Args:
		sales_order: Name of the Sales Order document

	Returns:
		dict: Response with results for each line item
	"""
	response = {
		"success": True,
		"messages": [],
		"results": [],
	}

	if not frappe.db.exists("Sales Order", sales_order):
		response["success"] = False
		response["messages"].append({
			"severity": "error",
			"text": f"Sales Order '{sales_order}' not found",
		})
		return response

	so_doc = frappe.get_doc("Sales Order", sales_order)
	so_doc.check_permission("write")
	frappe.db.sql("select name from `tabSales Order` where name=%s for update", sales_order)
	so_doc.reload()
	so_doc.check_permission("write")
	if so_doc.docstatus != 1:
		frappe.throw("Approve the Sales Order before preparing production")
	from illumenate_lighting.illumenate_lighting.api.manufacturing_order import create_for_line

	# Process each line item with a configured fixture
	processed_count = 0
	for item in so_doc.items:
		if automatic and not item.get("ill_configured_fixture"):
			group = item.get("ill_configured_group")
			if not group or frappe.db.get_value("ilL-Configured-Group", group, "family") != "Linear Fixture":
				continue  # Other families retain staff-led ERP planning from their pinned BOM.
		pinned_result = create_for_line(so_doc, item)
		if pinned_result is not None:
			response["results"].append({"idx": item.idx, "item_code": item.item_code, "result": pinned_result})
			processed_count += 1
			continue
		# Check if this line has a configured fixture
		configured_fixture_id = item.get("ill_configured_fixture")
		if not configured_fixture_id:
			continue

		# Generate artifacts for this fixture
		result = generate_manufacturing_artifacts(
			configured_fixture_id=configured_fixture_id,
			qty=item.qty or 1,
			skip_if_exists=True,
			bom_name=item.get("ill_bom"),
			sales_order=sales_order,
			sales_order_item=item.name,
		)

		response["results"].append({
			"idx": item.idx,
			"item_code": item.item_code,
			"configured_fixture_id": configured_fixture_id,
			"result": result,
		})

		if not result["success"]:
			response["success"] = False

		processed_count += 1

	if processed_count == 0:
		response["messages"].append({
			"severity": "warning",
			"text": "No configured fixtures found on this Sales Order",
		})
	else:
		response["messages"].append({
			"severity": "info",
			"text": f"Processed {processed_count} configured fixtures",
		})

	return response


def on_sales_order_submit(doc, method):
	"""
	Hook called when a Sales Order is submitted.
	Automatically generates manufacturing artifacts (Item, BOM, Work Order)
	for all configured fixtures on the Sales Order.

	Args:
		doc: The Sales Order document being submitted
		method: The hook method name (on_submit)
	"""
	# Check if any line items have configured fixtures
	has_configured_fixtures = False
	for item in doc.items:
		if any(item.get(field) for field in ("ill_configured_group", "ill_configured_fixture", "ill_configured_tape_neon", "ill_configured_led_sheet")):
			has_configured_fixtures = True
			break

	if not has_configured_fixtures:
		return

	# Generate manufacturing artifacts
	result = generate_from_sales_order(doc.name, automatic=True)

	if not result["success"]:
		# Log errors but don't block submission
		error_messages = [
			msg["text"] for msg in result.get("messages", [])
			if msg.get("severity") == "error"
		]
		if error_messages:
			frappe.log_error(
				title=f"Manufacturing Generation Errors for {doc.name}",
				message="\n".join(error_messages)
			)
			frappe.msgprint(
				_("Some manufacturing artifacts could not be generated. Check Error Log for details."),
				indicator="orange",
				alert=True
			)
	else:
		# Success message
		created_count = sum(
			1 for r in result.get("results", [])
			if r.get("result", {}).get("created", {}).get("work_order")
		)
		if created_count > 0:
			frappe.msgprint(
				_(f"Created {created_count} Work Order(s) for configured fixtures."),
				indicator="green",
				alert=True
			)


def _selling_price_list_currency(price_list: str) -> str | None:
	"""Currency of an enabled selling Price List, or ``None`` when it cannot hold selling prices."""
	details = frappe.db.get_value(
		"Price List", price_list, ["enabled", "selling", "currency"], as_dict=True
	)
	if not details or not details.get("enabled") or not details.get("selling"):
		return None
	return details.get("currency") or ""


def _write_selling_price(item_code: str, rate: float, price_list: str, existing) -> None:
	"""Upsert one selling Item Price that applies on every transaction date.

	ERPNext defaults ``valid_from`` to today, so a brand-new configured Item's
	price would be invisible to a Quotation or Sales Order dated earlier (an
	existing quote the line is being added to), and every re-price of that
	document would land on 0. Prices written here are open-ended instead.
	"""
	if existing:
		frappe.db.set_value(
			"Item Price", existing.name, {"price_list_rate": rate, "valid_from": None}
		)
		return
	item_price = frappe.new_doc("Item Price")
	item_price.item_code = item_code
	item_price.price_list = price_list
	item_price.selling = 1
	item_price.price_list_rate = rate
	item_price.insert(ignore_permissions=True)
	if item_price.get("valid_from"):
		frappe.db.set_value("Item Price", item_price.name, "valid_from", None)


def _existing_selling_price(item_code: str, price_list: str):
	"""The general (no customer / batch) selling Item Price ERPNext would pick first."""
	existing = frappe.get_all(
		"Item Price",
		filters={
			"item_code": item_code,
			"price_list": price_list,
			"selling": 1,
			"customer": ["is", "not set"],
			"batch_no": ["is", "not set"],
		},
		fields=["name", "price_list_rate", "valid_from"],
		order_by="valid_from desc, modified desc",
		limit=1,
	)
	return existing[0] if existing else None


def _create_item_price_at_msrp(
	item_code: str, msrp: Optional[float], messages_list: list, price_list: str | None = None
) -> None:
	"""Upsert an Item Price at MSRP in the standard selling price list (or ``price_list``).

	Best-effort: logs an error if the price list doesn't exist but does not
	raise, so item creation is never blocked. When an Item Price already
	exists for ``item_code`` on the price list, its rate is updated in place
	only when the MSRP has changed (so a reconfigured fixture with a new MSRP
	refreshes the listed price); otherwise it is left untouched.

	A missing or non-positive MSRP is never written: a 0.00 Item Price is what
	makes the configured line come up at 0.00 on the Quotation / Sales Order.

	Args:
		item_code: The Item code to price.
		msrp: The MSRP value (numeric).
		messages_list: Append info/error dicts here for caller visibility.
		price_list: Selling Price List to write; the standard one when omitted.
	"""
	price_list = price_list or DEFAULT_SELLING_PRICE_LIST
	if msrp is None or flt(msrp) <= 0:
		messages_list.append({
			"severity": "warning",
			"text": f"No MSRP available for {item_code}; Item Price not created.",
		})
		return

	try:
		if _selling_price_list_currency(price_list) is None:
			messages_list.append({
				"severity": "error",
				"text": (
					f"Price list '{price_list}' does not exist or is not an enabled selling list. "
					f"Item Price not created for {item_code}."
				),
			})
			frappe.log_error(
				title=f"Item Price Not Created for {item_code}",
				message=f"Price list '{price_list}' does not exist or is not an enabled selling list.",
			)
			return

		existing = _existing_selling_price(item_code, price_list)
		if existing:
			current_rate = flt(existing.price_list_rate)
			if current_rate != flt(msrp) or existing.get("valid_from"):
				_write_selling_price(item_code, flt(msrp), price_list, existing)
				messages_list.append({
					"severity": "info",
					"text": (
						f"Updated Item Price for {item_code} from {current_rate} "
						f"to MSRP {msrp}"
					),
				})
			else:
				messages_list.append({
					"severity": "info",
					"text": f"Item Price for {item_code} already at MSRP {msrp}; unchanged.",
				})
			return

		_write_selling_price(item_code, flt(msrp), price_list, None)

		messages_list.append({
			"severity": "info",
			"text": f"Created Item Price for {item_code} at MSRP {msrp}",
		})
	except Exception as e:
		messages_list.append({
			"severity": "error",
			"text": f"Failed to create Item Price for {item_code}: {e!s}",
		})
		frappe.log_error(
			title=f"Item Price Creation Failed for {item_code}",
			message=str(e),
		)


def standard_selling_rate(item_code: str) -> float | None:
	"""The positive Standard Selling rate the portal shows for ``item_code``, or ``None``."""
	existing = _existing_selling_price(item_code, DEFAULT_SELLING_PRICE_LIST)
	rate = flt(existing.price_list_rate) if existing else 0
	return rate if rate > 0 else None


def mirror_selling_price(item_code: str, price_list: str | None, rate: float | None = None, *, overwrite: bool = False) -> bool:
	"""Make ``item_code`` priced on a transaction's own selling ``price_list``.

	MSRP lives on Standard Selling, which is what the portal and the fixture
	schedule read. A Quotation / Sales Order on another selling list looks the
	Item up there whenever ERPNext prices or re-prices a row, and finds nothing:
	the line drops to 0.00. This copies ``rate`` (default: the Standard Selling
	rate) onto that list when the two lists share a currency. Configured Items
	(``overwrite``) follow their current MSRP; catalog Items such as power
	supplies only get a price where the list has none, so a deliberate price on
	that list is never replaced.

	Returns:
		bool: True when an Item Price was created or changed.
	"""
	if not item_code or not price_list or price_list == DEFAULT_SELLING_PRICE_LIST:
		return False
	try:
		currency = _selling_price_list_currency(price_list)
		if currency is None or currency != _selling_price_list_currency(DEFAULT_SELLING_PRICE_LIST):
			return False
		rate = flt(rate) if rate and flt(rate) > 0 else standard_selling_rate(item_code)
		if not rate:
			return False
		existing = _existing_selling_price(item_code, price_list)
		if existing and flt(existing.price_list_rate) > 0:
			if not overwrite or (flt(existing.price_list_rate) == rate and not existing.get("valid_from")):
				return False
		_write_selling_price(item_code, rate, price_list, existing)
		return True
	except Exception as e:  # Pricing must never block the row write.
		frappe.log_error(title=f"Item Price mirror failed for {item_code} on {price_list}", message=str(e))
		return False


def _configured_doc_msrp(configured_doc) -> float | None:
	"""Current estimates for v2 builds; historical snapshot for legacy records."""
	if configured_doc.doctype == "ilL-Configured-Fixture" and configured_doc.get("build_schema_version") == 2:
		from illumenate_lighting.illumenate_lighting.api.linear_build import current_estimate
		return current_estimate(configured_doc)
	if configured_doc.doctype == "ilL-Configured-Tape-Neon" and configured_doc.get("build_schema_version") == 2:
		from illumenate_lighting.illumenate_lighting.api.tape_neon_build import current_estimate
		return current_estimate(configured_doc)
	snapshot = getattr(configured_doc, "pricing_snapshot", None) or []
	if not snapshot:
		return None
	msrp = getattr(snapshot[-1], "msrp_unit", None)
	return flt(msrp) if msrp is not None else None


def ensure_configured_item_price(
	item_code: str, configured_doc, msrp: float | None = None, price_list: str | None = None
) -> bool:
	"""Make sure a configured Item carries the ilLumenate brand and an MSRP Item Price.

	Shared by the schedule → Quotation/Sales Order conversion and the desk
	configurator so ``erpnext.stock.get_item_details`` always finds a
	``price_list_rate`` for configured rows. ``configured_doc`` is an
	ilL-Configured-Fixture / ilL-Configured-Tape-Neon; ``msrp`` overrides the
	value read from it (the current estimate the portal shows for v2 builds).
	``price_list`` is the transaction's selling price list: when it is not the
	standard one the MSRP is written there too, so ERPNext finds it on that
	document.

	Returns:
		bool: True when the Item brand or Item Price was created/changed.
	"""
	if not item_code:
		return False

	updated = False
	_ensure_brand_exists(ILLUMENATE_BRAND)
	if frappe.db.get_value("Item", item_code, "brand") != ILLUMENATE_BRAND:
		frappe.db.set_value("Item", item_code, "brand", ILLUMENATE_BRAND)
		updated = True

	if msrp is None or flt(msrp) <= 0:
		msrp = _configured_doc_msrp(configured_doc)
	if msrp is None or flt(msrp) <= 0:
		return updated

	messages: list = []
	_create_item_price_at_msrp(item_code, flt(msrp), messages)
	if configured_doc.get("build_schema_version") == 2 and any(m.get("severity") == "error" for m in messages):
		frappe.throw("A current configured Item selling price could not be saved")
	changed = any(m.get("text", "").startswith(("Created", "Updated")) for m in messages)
	if mirror_selling_price(item_code, price_list, flt(msrp), overwrite=True):
		changed = True
	return updated or changed


def _ensure_brand_exists(brand_name: str) -> None:
	"""Create the Brand master if it does not exist.

	Configured Items set ``Item.brand`` so customer-group Pricing Rules can be
	keyed on ``Brand``. The Brand link target must exist before the Item is
	inserted, otherwise validation fails on fresh sites.
	"""
	if not brand_name:
		return
	if frappe.db.exists("Brand", brand_name):
		return
	try:
		frappe.get_doc({"doctype": "Brand", "brand": brand_name}).insert(
			ignore_permissions=True
		)
	except frappe.DuplicateEntryError:
		pass
	except Exception as e:
		frappe.log_error(
			title=f"Brand Creation Failed for {brand_name}",
			message=str(e),
		)


def _ensure_default_uom_exists() -> None:
	"""Ensure the count UOM exists before creating a configured Item."""
	if not frappe.db.exists("UOM", DEFAULT_UOM):
		frappe.get_doc({"doctype": "UOM", "uom_name": DEFAULT_UOM, "must_be_whole_number": 1}).insert(
			ignore_permissions=True, ignore_if_duplicate=True
		)


def _build_id_or_none(configured) -> str | None:
	"""Build ID recorded on a configured Item; legacy (v1) records have none."""
	if configured.get("build_schema_version") != 2:
		return None
	from illumenate_lighting.illumenate_lighting.api.build_artifacts import build_id
	return build_id(configured)


def _create_or_get_configured_item(
	fixture,
	skip_if_exists: bool = True,
) -> dict[str, Any]:
	"""
	Create or retrieve configured Item for a fixture (Epic 2).

	Item naming convention: ILL-{config_hash_short}
	Where config_hash_short is the first 8 characters of the config_hash.

	Args:
		fixture: ilL-Configured-Fixture document
		skip_if_exists: If True, return existing item without modification

	Returns:
		dict: {"success": bool, "item_code": str, "created": bool, "skipped": bool, "messages": list}
	"""
	result = {
		"success": True,
		"item_code": None,
		"created": False,
		"skipped": False,
		"messages": [],
	}

	is_build = fixture.get("build_schema_version") == 2
	if is_build:
		from illumenate_lighting.illumenate_lighting.api.build_artifacts import item_belongs_to_build
		from illumenate_lighting.illumenate_lighting.api.linear_build import snapshot
		snapshot(fixture)
		if fixture.configured_item and not item_belongs_to_build(fixture.configured_item, fixture):
			frappe.throw("Configured Item does not match this immutable linear build")
	# Check if fixture already has a configured item
	if fixture.configured_item and skip_if_exists:
		if frappe.db.exists("Item", fixture.configured_item):
			result["item_code"] = fixture.configured_item
			result["skipped"] = True
			result["messages"].append({
				"severity": "info",
				"text": f"Using existing configured Item: {fixture.configured_item}",
			})
			return result

	# Legacy fixtures are named by their part number:
	# ILL-{Profile}-{LED}-{CCT}-{Output}-{Lens}-{Mount}-{Finish}-{Length}.
	# Immutable builds are named by hash, so their Item takes the display part number.
	if is_build:
		from illumenate_lighting.illumenate_lighting.api.build_artifacts import build_item_code
		item_code = build_item_code(fixture, fixture.get("display_part_number"))
	else:
		item_code = fixture.name

	# Check if item already exists
	if frappe.db.exists("Item", item_code):
		if skip_if_exists:
			result["item_code"] = item_code
			result["skipped"] = True
			result["messages"].append({
				"severity": "info",
				"text": f"Using existing Item: {item_code}",
			})
			return result
		else:
			# Update existing item
			result["item_code"] = item_code
			result["messages"].append({
				"severity": "info",
				"text": f"Item {item_code} already exists, updating",
			})
			return result

	# Generate friendly item name with length in inches and multi-segment info
	template_name = frappe.db.get_value(
		"ilL-Fixture-Template", fixture.fixture_template, "template_name"
	) or fixture.fixture_template

	length_mm = fixture.manufacturable_overall_length_mm or fixture.requested_overall_length_mm or 0
	length_inches = length_mm / 25.4
	
	# Format length in inches (use decimal if not whole, otherwise integer)
	if length_inches == int(length_inches):
		length_str = f'{int(length_inches)}"'
	else:
		length_str = f'{length_inches:.1f}"'
	
	# Build item name with multi-segment and jumper info
	is_multi_segment = getattr(fixture, 'is_multi_segment', 0) or 0
	user_segment_count = getattr(fixture, 'user_segment_count', 1) or 1
	
	name_parts = [
		template_name,
		fixture.finish or 'STD',
		fixture.lens_appearance or 'STD',
		length_str,
	]
	
	# Add multi-segment indicator if applicable
	if is_multi_segment:
		# Count jumper connections from user_segments
		jumper_count = 0
		if hasattr(fixture, 'user_segments') and fixture.user_segments:
			jumper_count = sum(
				1 for seg in fixture.user_segments 
				if getattr(seg, 'end_type', '') == 'Jumper'
			)
		
		if jumper_count > 0:
			name_parts.append(f"{user_segment_count}seg+{jumper_count}J")
		else:
			name_parts.append(f"{user_segment_count}seg")
	
	item_name = " - ".join(name_parts)

	# Ensure item group exists
	_ensure_item_group_exists(CONFIGURED_ITEM_GROUP)
	# Ensure the Brand master exists so Item.brand can be set
	_ensure_brand_exists(ILLUMENATE_BRAND)

	from illumenate_lighting.illumenate_lighting.api.fixture_fulfillment import is_ship_pieces

	# A ship-in-pieces fixture is ordered as a Product Bundle parent, which never holds stock.
	ships_in_pieces = is_build and is_ship_pieces(fixture)

	# Create the Item
	try:
		_ensure_default_uom_exists()
		item_doc = frappe.get_doc({
			"doctype": "Item",
			"item_code": item_code,
			"item_name": item_name,
			"item_group": CONFIGURED_ITEM_GROUP,
			"stock_uom": DEFAULT_UOM,
			"is_stock_item": 0 if ships_in_pieces else 1,
			"include_item_in_manufacturing": 0 if ships_in_pieces else 1,
			"has_serial_no": 0 if ships_in_pieces else 1,  # Epic 7: serial tracking for finished goods
			"description": _generate_item_description(fixture),
			"custom_ill_configured_fixture": fixture.name,  # Link back to fixture
			"ill_build_id": _build_id_or_none(fixture),
			"brand": ILLUMENATE_BRAND,
		})
		item_doc.insert(ignore_permissions=True)

		result["item_code"] = item_code
		result["created"] = True
		result["messages"].append({
			"severity": "info",
			"text": f"Created configured Item: {item_code}",
		})

		# Create Item Price at MSRP from pricing snapshot
		msrp = _configured_doc_msrp(fixture)
		_create_item_price_at_msrp(item_code, msrp, result["messages"])
		if fixture.get("build_schema_version") == 2 and any(m.get("severity") == "error" for m in result["messages"]):
			frappe.throw("A current configured Item selling price could not be saved")

	except Exception as e:
		result["success"] = False
		result["messages"].append({
			"severity": "error",
			"text": f"Failed to create Item: {e!s}",
		})

	return result


def _create_or_get_configured_tape_neon_item(
	configured_tape_neon,
	skip_if_exists: bool = True,
) -> dict[str, Any]:
	"""
	Create or retrieve configured Item for a tape/neon product.

	Mirrors _create_or_get_configured_item() but for ilL-Configured-Tape-Neon
	records.  Uses the part_number as the item_code and assigns an item group
	based on product_category.

	Args:
		configured_tape_neon: ilL-Configured-Tape-Neon document
		skip_if_exists: If True, return existing item without modification

	Returns:
		dict with keys: success, item_code, created, skipped, messages
	"""
	result = {
		"success": True,
		"item_code": None,
		"created": False,
		"skipped": False,
		"messages": [],
	}

	# Version 2 engineering identity includes the supply allocation and dependencies.
	# A readable part number alone is not a safe Item/BOM reuse key, so the
	# Item code is the part number made unique per build (see build_item_code).
	is_build = configured_tape_neon.get("build_schema_version") == 2
	if is_build:
		from illumenate_lighting.illumenate_lighting.api.build_artifacts import item_belongs_to_build
		from illumenate_lighting.illumenate_lighting.api.tape_neon_build import snapshot
		snapshot(configured_tape_neon)
		if configured_tape_neon.configured_item and not item_belongs_to_build(
			configured_tape_neon.configured_item, configured_tape_neon
		):
			frappe.throw(_("The configured Item does not match this immutable build"))

	# Check if record already has a configured item
	if configured_tape_neon.configured_item and skip_if_exists:
		if frappe.db.exists("Item", configured_tape_neon.configured_item):
			result["item_code"] = configured_tape_neon.configured_item
			result["skipped"] = True
			result["messages"].append({
				"severity": "info",
				"text": f"Using existing configured Item: {configured_tape_neon.configured_item}",
			})
			return result

	# Use the part_number as the item code
	if is_build:
		from illumenate_lighting.illumenate_lighting.api.build_artifacts import build_item_code
		item_code = build_item_code(configured_tape_neon, configured_tape_neon.part_number)
	else:
		item_code = configured_tape_neon.part_number
	if not item_code:
		result["success"] = False
		result["messages"].append({
			"severity": "error",
			"text": "Configured tape/neon record has no part_number",
		})
		return result

	# Check if item already exists
	if frappe.db.exists("Item", item_code):
		if skip_if_exists:
			result["item_code"] = item_code
			result["skipped"] = True
			result["messages"].append({
				"severity": "info",
				"text": f"Using existing Item: {item_code}",
			})
			return result

	# Determine item group by product category
	item_group = configured_tape_neon_item_group(configured_tape_neon.product_category)

	# Generate item name and description
	item_name = _generate_tape_neon_item_name(configured_tape_neon)
	description = _generate_tape_neon_item_description(configured_tape_neon)

	# Ensure item group exists
	_ensure_item_group_exists(item_group)
	# Ensure the Brand master exists so Item.brand can be set
	_ensure_brand_exists(ILLUMENATE_BRAND)

	try:
		_ensure_default_uom_exists()
		item_doc = frappe.get_doc({
			"doctype": "Item",
			"item_code": item_code,
			"item_name": item_name,
			"item_group": item_group,
			"stock_uom": DEFAULT_UOM,
			"is_stock_item": 1,
			"description": description,
			"custom_ill_configured_tape_neon": configured_tape_neon.name,
			"ill_build_id": _build_id_or_none(configured_tape_neon),
			"brand": ILLUMENATE_BRAND,
		})
		item_doc.insert(ignore_permissions=True)

		result["item_code"] = item_code
		result["created"] = True
		result["messages"].append({
			"severity": "info",
			"text": f"Created configured Item: {item_code}",
		})

		# Create Item Price at MSRP from pricing snapshot
		msrp = _configured_doc_msrp(configured_tape_neon)
		_create_item_price_at_msrp(item_code, msrp, result["messages"])
		if configured_tape_neon.get("build_schema_version") == 2 and any(m.get("severity") == "error" for m in result["messages"]):
			frappe.throw("A current configured Item selling price could not be saved")
	except Exception as e:
		result["success"] = False
		result["messages"].append({
			"severity": "error",
			"text": f"Failed to create Item: {e!s}",
		})

	return result


def tape_neon_template_name(template) -> str | None:
	"""Display name of an ilL-Tape-Neon-Template (its template_name, else its code)."""
	if not template:
		return None
	return frappe.db.get_value("ilL-Tape-Neon-Template", template, "template_name") or template


def _generate_tape_neon_item_name(configured_tape_neon) -> str:
	"""Generate a friendly item name for a configured tape/neon product.

	Leads with the tape/neon template's name so different products and runs
	are easy to tell apart; falls back to the product category.
	"""
	parts = [
		tape_neon_template_name(configured_tape_neon.tape_neon_template)
		or configured_tape_neon.product_category
		or "LED Tape"
	]

	if configured_tape_neon.cct:
		parts.append(configured_tape_neon.cct)
	if configured_tape_neon.output_level:
		parts.append(configured_tape_neon.output_level)

	mfg_mm = configured_tape_neon.manufacturable_length_mm or 0
	if mfg_mm:
		length_in = mfg_mm / 25.4
		if length_in == int(length_in):
			parts.append(f'{int(length_in)}"')
		else:
			parts.append(f'{length_in:.1f}"')

	return " - ".join(parts)


def _generate_tape_neon_item_description(configured_tape_neon) -> str:
	"""Generate a detailed description for a configured tape/neon Item."""
	mfg_mm = configured_tape_neon.manufacturable_length_mm or 0
	mfg_in = mfg_mm / 25.4
	req_mm = configured_tape_neon.requested_length_mm or 0
	req_in = req_mm / 25.4

	lines = [
		f"Configured {configured_tape_neon.product_category}: {configured_tape_neon.name}",
		f"Part Number: {configured_tape_neon.part_number or 'N/A'}",
		f"CCT: {configured_tape_neon.cct or 'N/A'}",
		f"Output Level: {configured_tape_neon.output_level or 'N/A'}",
		f'Length: {mfg_in:.1f}" / {mfg_mm}mm (requested: {req_in:.1f}" / {req_mm}mm)',
		f"Total Watts: {configured_tape_neon.total_watts or 0}W",
	]

	if configured_tape_neon.product_category == "LED Neon":
		lines.append(f"Mounting: {configured_tape_neon.mounting_method or 'N/A'}")
		lines.append(f"Finish: {configured_tape_neon.finish or 'N/A'}")
		lines.append(f"Segments: {configured_tape_neon.total_segments or 1}")
	else:
		lines.append(f"Environment: {configured_tape_neon.environment_rating or 'N/A'}")
		lines.append(f"PCB Mounting: {configured_tape_neon.pcb_mounting or 'N/A'}")
		lines.append(f"PCB Finish: {configured_tape_neon.pcb_finish or 'N/A'}")
		lines.append(f"Feed Type: {configured_tape_neon.feed_type or 'N/A'}")

	if configured_tape_neon.build_description:
		lines.append(f"\nBuild Description:\n{configured_tape_neon.build_description}")

	return "\n".join(lines)


def _count_bom_row(item_code, qty, *, strict=False):
	"""Count physical pieces in the component Item's own stock UOM."""
	uom = frappe.db.get_value("Item", item_code, "stock_uom")
	if strict and not is_count_uom(uom):
		frappe.throw(
			f"Linear component {item_code} has incompatible stock UOM {uom!r}; "
			"use Ea or another supported count UOM for components counted as pieces"
		)
	uom = uom if is_count_uom(uom) else DEFAULT_UOM
	return {"item_code": item_code, "qty": qty, "uom": uom, "stock_uom": uom}


def build_fixture_bom_items(fixture) -> list[dict[str, Any]]:
	"""Build default BOM rows for a configured fixture without creating a BOM."""
	if fixture.get("build_schema_version") == 2 and fixture.get("component_manifest_json"):
		from illumenate_lighting.illumenate_lighting.api.linear_build import snapshot
		return snapshot(fixture)["components"]
	bom_items = []
	strict = fixture.get("build_schema_version") == 2

	# Determine if this is a multi-segment fixture
	is_multi_segment = fixture.is_multi_segment if hasattr(fixture, 'is_multi_segment') else 0

	# --- Role 1: Profile ---
	if fixture.profile_item:
		# Calculate profile quantity based on segments
		profile_qty = _calculate_profile_quantity(fixture)
		if profile_qty > 0:
			bom_items.append(_count_bom_row(fixture.profile_item, profile_qty, strict=strict))

	# --- Role 2: Lens ---
	if fixture.lens_item:
		# Lens quantity mirrors profile for stick-type lenses
		lens_qty = _calculate_lens_quantity(fixture)
		if lens_qty > 0:
			bom_items.append(_count_bom_row(fixture.lens_item, lens_qty, strict=strict))

	# --- Role 3: Endcaps (properly counted for multi-segment fixtures) ---
	# For multi-segment fixtures, calculate endcaps based on segment configuration
	endcap_counts = _calculate_endcap_quantities(fixture)

	# Add feed-through endcaps (start endcap)
	if endcap_counts.get("feed_through_qty", 0) > 0 and fixture.endcap_item_start:
		bom_items.append(_count_bom_row(fixture.endcap_item_start, endcap_counts["feed_through_qty"], strict=strict))

	# Add solid endcaps (end endcap)
	if endcap_counts.get("solid_qty", 0) > 0 and fixture.endcap_item_end:
		# Check if already added same item as feed-through
		existing_endcap_idx = None
		for idx, item in enumerate(bom_items):
			if item["item_code"] == fixture.endcap_item_end:
				existing_endcap_idx = idx
				break

		if existing_endcap_idx is not None and fixture.endcap_item_end == fixture.endcap_item_start:
			# Same item for both - add to existing quantity
			bom_items[existing_endcap_idx]["qty"] += endcap_counts["solid_qty"]
		else:
			# Different item - add new line
			bom_items.append(_count_bom_row(fixture.endcap_item_end, endcap_counts["solid_qty"], strict=strict))

	# --- Role 4: Mounting Accessories ---
	if fixture.mounting_item:
		mounting_qty = _calculate_mounting_quantity(fixture)
		if mounting_qty > 0:
			bom_items.append(_count_bom_row(fixture.mounting_item, mounting_qty, strict=strict))

	# --- Role 5: LED Tape (calculate from ALL segments for multi-segment) ---
	tape_item = _get_tape_item(fixture)
	if tape_item:
		# For multi-segment fixtures, sum tape from all segments; every parallel
		# strip in the extrusion is bought and cut (tape material = per strip x strips).
		total_tape_mm = _calculate_tape_material_length(fixture)
		tape_length_ft = total_tape_mm / 304.8
		if tape_length_ft > 0:
			tape_uom = "Foot"
			tape_qty = round(tape_length_ft, 2)
			if strict:
				from illumenate_lighting.illumenate_lighting.api.configuration_contract import (
					cable_stock_quantity,
				)
				tape_uom = frappe.db.get_value("Item", tape_item, "stock_uom")
				tape_qty = cable_stock_quantity(total_tape_mm, "mm", tape_uom)
			bom_items.append({
				"item_code": tape_item,
				"qty": tape_qty,
				"uom": tape_uom,
				"stock_uom": tape_uom,
			})

	# New builds use the physical cable manifest, shared with stock and cut instructions.
	if fixture.get("build_schema_version") == 2:
		from illumenate_lighting.illumenate_lighting.api.linear_build import cable_bom_rows
		bom_items.extend(cable_bom_rows(json.loads(fixture.cable_manifest_json)))
	else:
		# --- Role 7: Jumper Cables (for multi-segment fixtures) ---
		if is_multi_segment and fixture.segments:
			jumper_items = _calculate_jumper_cable_items(fixture)
			for jumper_item in jumper_items:
				if jumper_item.get("item_code") and jumper_item.get("qty", 0) > 0:
					bom_items.append(_count_bom_row(jumper_item["item_code"], jumper_item["qty"]))


	# --- Role 8: Drivers ---
	# With the assembled / ship-in-pieces split on, power supplies are always their
	# own order lines and never part of a fixture's materials.
	from illumenate_lighting.illumenate_lighting.api.fixture_fulfillment import split_enabled

	if fixture.drivers and not split_enabled():
		for driver in fixture.drivers:
			if driver.driver_item and driver.driver_qty > 0:
				bom_items.append(_count_bom_row(driver.driver_item, driver.driver_qty, strict=strict))

	return bom_items


def _get_requested_bom_result(bom_name: str, item_code: str) -> dict[str, Any]:
	"""Validate and wrap a requested BOM in the standard artifact result shape."""
	result = {
		"success": True,
		"bom_name": None,
		"created": False,
		"skipped": False,
		"messages": [],
	}

	if not frappe.db.exists("BOM", bom_name):
		result["success"] = False
		result["messages"].append({
			"severity": "error",
			"text": f"Requested BOM '{bom_name}' not found",
		})
		return result

	bom_item = frappe.db.get_value("BOM", bom_name, "item")
	if bom_item != item_code:
		result["success"] = False
		result["messages"].append({
			"severity": "error",
			"text": f"Requested BOM '{bom_name}' belongs to item '{bom_item}', not '{item_code}'",
		})
		return result

	result["bom_name"] = bom_name
	result["skipped"] = True
	result["messages"].append({
		"severity": "info",
		"text": f"Using requested BOM: {bom_name}",
	})
	return result


def _create_or_get_bom(
	fixture,
	item_code: str,
	skip_if_exists: bool = True,
) -> dict[str, Any]:
	"""
	Create or retrieve BOM for a configured fixture (Epic 3).

	BOM roles implemented:
	- Profile (stock sticks + cut instructions)
	- Lens (sticks)
	- Endcaps (2 + extra pair rule = 4 total)
	- Mounting accessories (qty rule)
	- LED tape (total length in UOM)
	- Drivers (from driver plan)

	Args:
		fixture: ilL-Configured-Fixture document
		item_code: The configured item code
		skip_if_exists: If True, return existing BOM without modification

	Returns:
		dict: {"success": bool, "bom_name": str, "created": bool, "skipped": bool, "messages": list}
	"""
	if fixture.get("build_schema_version") == 2:
		from illumenate_lighting.illumenate_lighting.api.build_artifacts import (
			ensure_bom,
			item_belongs_to_build,
		)
		from illumenate_lighting.illumenate_lighting.api.linear_build import snapshot
		if not item_belongs_to_build(item_code, fixture):
			frappe.throw("BOM Item does not match this immutable fixture build")
		from illumenate_lighting.illumenate_lighting.api import fixture_fulfillment

		if fixture_fulfillment.is_ship_pieces(fixture):
			# No BOM on the order Item: light engine BOMs + a Product Bundle instead.
			return fixture_fulfillment.ensure_artifacts(fixture, item_code)
		return ensure_bom(fixture, item_code, snapshot(fixture)["components"])
	result = {
		"success": True,
		"bom_name": None,
		"created": False,
		"skipped": False,
		"messages": [],
	}

	# Check if fixture already has a BOM
	if fixture.bom and skip_if_exists:
		if frappe.db.exists("BOM", fixture.bom):
			result["bom_name"] = fixture.bom
			result["skipped"] = True
			result["messages"].append({
				"severity": "info",
				"text": f"Using existing BOM: {fixture.bom}",
			})
			return result

	# Check if a default BOM already exists for this item
	existing_bom = frappe.db.get_value(
		"BOM",
		{"item": item_code, "is_active": 1, "is_default": 1},
		"name",
	)

	if existing_bom and skip_if_exists:
		result["bom_name"] = existing_bom
		result["skipped"] = True
		result["messages"].append({
			"severity": "info",
			"text": f"Using existing default BOM: {existing_bom}",
		})
		return result

	bom_items = build_fixture_bom_items(fixture)

	# Validate we have at least one BOM item
	if not bom_items:
		result["success"] = False
		result["messages"].append({
			"severity": "error",
			"text": "No BOM items could be generated - check component mappings",
		})
		return result

	# Create the BOM
	try:
		bom_doc = frappe.get_doc({
			"doctype": "BOM",
			"item": item_code,
			"quantity": 1,
			"is_active": 1,
			"is_default": 1,
			"with_operations": 0,  # Operations are in Work Order
			"items": bom_items,
			"remarks": _generate_bom_remarks(fixture),
		})
		bom_doc.insert(ignore_permissions=True)
		bom_doc.submit()

		result["bom_name"] = bom_doc.name
		result["created"] = True
		result["messages"].append({
			"severity": "info",
			"text": f"Created BOM: {bom_doc.name} with {len(bom_items)} items",
		})

	except Exception as e:
		result["success"] = False
		result["messages"].append({
			"severity": "error",
			"text": f"Failed to create BOM: {e!s}",
		})

	return result


def _create_or_get_work_order(
	fixture,
	item_code: str,
	bom_name: str,
	qty: int = 1,
	skip_if_exists: bool = True,
	sales_order: Optional[str] = None,
	sales_order_item: Optional[str] = None,
) -> dict[str, Any]:
	"""
	Create or retrieve Work Order for a configured fixture (Epic 5).

	Includes:
	- Operations template (Cut profile, Cut lens, Cut tape, Solder, Assemble, Test, Label, Pack, Ship)
	- Traveler notes with manufacturing instructions

	Args:
		fixture: ilL-Configured-Fixture document
		item_code: The configured item code
		bom_name: The BOM name
		qty: Quantity to manufacture
		skip_if_exists: If True, return existing WO without modification
		sales_order: Sales Order this Work Order is for. When provided, idempotency
			is scoped to this Sales Order so repeat orders do not under-produce by
			reusing a Work Order created for a different Sales Order.

	Returns:
		dict: {"success": bool, "work_order_name": str, "created": bool, "skipped": bool, "messages": list}
	"""
	result = {
		"success": True,
		"work_order_name": None,
		"created": False,
		"skipped": False,
		"messages": [],
	}

	# Check if fixture already has a Work Order.
	# When a Sales Order is in scope, only reuse the linked Work Order if it
	# belongs to the same Sales Order; otherwise a second order for the same
	# configured fixture would silently reuse the first order's Work Order.
	if fixture.work_order and skip_if_exists:
		if frappe.db.exists("Work Order", fixture.work_order):
			existing_wo = frappe.get_doc("Work Order", fixture.work_order)
			same_sales_order = (
				sales_order is None
				or (existing_wo.get("sales_order") or None) == sales_order
			)
			# Validate qty matches
			if same_sales_order and existing_wo.qty == qty:
				result["work_order_name"] = fixture.work_order
				result["skipped"] = True
				result["messages"].append({
					"severity": "info",
					"text": f"Using existing Work Order: {fixture.work_order}",
				})
				return result
			elif same_sales_order:
				result["messages"].append({
					"severity": "warning",
					"text": f"Existing Work Order qty ({existing_wo.qty}) differs from requested ({qty})",
				})

	# Check for existing draft Work Orders for this item. Scope the lookup to
	# the Sales Order (when provided) so each Sales Order gets its own Work
	# Order instead of deduplicating across unrelated orders.
	wo_filters = {
		"production_item": item_code,
		"bom_no": bom_name,
		"qty": qty,
		"docstatus": ["<", 2],  # Not cancelled
	}
	if sales_order is not None:
		wo_filters["sales_order"] = sales_order

	existing_wo = frappe.db.get_value(
		"Work Order",
		wo_filters,
		"name",
	)

	if existing_wo and skip_if_exists:
		result["work_order_name"] = existing_wo
		result["skipped"] = True
		result["messages"].append({
			"severity": "info",
			"text": f"Using existing Work Order: {existing_wo}",
		})
		return result

	# Generate traveler notes (Task 5.2)
	traveler_notes = _generate_traveler_notes(fixture)

	# Create the Work Order
	try:
		wo_fields = {
			"doctype": "Work Order",
			"production_item": item_code,
			"bom_no": bom_name,
			"qty": qty,
			"use_multi_level_bom": 0,
			"skip_transfer": 0,
			"remarks": traveler_notes,
			# Epic 7: Custom field to link back to configured fixture
			"ill_configured_fixture": fixture.name,
		}
		if sales_order is not None:
			wo_fields["sales_order"] = sales_order
		if sales_order_item:
			# Ties the Work Order to its order line (status, build points per line).
			wo_fields["sales_order_item"] = sales_order_item
		wo_doc = frappe.get_doc(wo_fields)

		wo_doc.insert(ignore_permissions=True)

		result["work_order_name"] = wo_doc.name
		result["created"] = True
		result["messages"].append({
			"severity": "info",
			"text": f"Created Work Order: {wo_doc.name}",
		})

	except Exception as e:
		result["success"] = False
		result["messages"].append({
			"severity": "error",
			"text": f"Failed to create Work Order: {e!s}",
		})

	return result


def _update_fixture_links(fixture, item_code: str, bom_name: str, work_order_name: str):
	"""Update the configured fixture with links to generated artifacts."""
	try:
		fixture.configured_item = item_code
		fixture.bom = bom_name
		fixture.work_order = work_order_name
		fixture.save(ignore_permissions=True)
	except Exception:
		pass  # Non-critical, links are convenience


def _update_fixture_item_work_order_links(fixture, item_code: str, work_order_name: str):
	"""Update non-BOM links when a line-specific BOM was requested."""
	try:
		fixture.configured_item = item_code
		fixture.work_order = work_order_name
		fixture.save(ignore_permissions=True)
	except Exception:
		pass  # Non-critical, links are convenience


def _ensure_item_group_exists(group_name: str):
	"""Ensure the item group exists, creating it if necessary."""
	if not frappe.db.exists("Item Group", group_name):
		try:
			frappe.get_doc({
				"doctype": "Item Group",
				"item_group_name": group_name,
				"parent_item_group": "All Item Groups",
			}).insert(ignore_permissions=True)
		except Exception:
			pass  # May already exist from race condition


def _generate_item_description(fixture) -> str:
	"""Generate a detailed description for the configured Item."""
	length_mm = fixture.manufacturable_overall_length_mm or fixture.requested_overall_length_mm or 0
	requested_mm = fixture.requested_overall_length_mm or 0
	length_inches = length_mm / 25.4
	requested_inches = requested_mm / 25.4
	
	# Check for multi-segment
	is_multi_segment = getattr(fixture, 'is_multi_segment', 0) or 0
	user_segment_count = getattr(fixture, 'user_segment_count', 1) or 1
	
	lines = [
		f"Configured Fixture: {fixture.name}",
		f"Template: {fixture.fixture_template or 'N/A'}",
		f"Length: {length_inches:.1f}\" / {length_mm}mm (requested: {requested_inches:.1f}\" / {requested_mm}mm)",
		f"Finish: {fixture.finish or 'N/A'}",
		f"Lens: {fixture.lens_appearance or 'N/A'}",
		f"Mounting: {fixture.mounting_method or 'N/A'}",
		f"Endcaps: {fixture.endcap_style_start or 'N/A'} / {fixture.endcap_style_end or 'N/A'} ({fixture.endcap_color or 'N/A'})",
		f"Environment: {fixture.environment_rating or 'N/A'}",
		f"Runs: {fixture.runs_count or 0}",
		f"Total Watts: {fixture.total_watts or 0}W",
		f"Assembly Mode: {fixture.assembly_mode or 'N/A'}",
	]
	lines.extend(_strip_lines(fixture))
	
	# Add multi-segment info if applicable
	if is_multi_segment:
		lines.append(f"Multi-Segment: Yes ({user_segment_count} segments)")
		
		# Count jumpers from user_segments
		jumper_count = 0
		if hasattr(fixture, 'user_segments') and fixture.user_segments:
			jumper_count = sum(
				1 for seg in fixture.user_segments 
				if getattr(seg, 'end_type', '') == 'Jumper'
			)
		if jumper_count > 0:
			lines.append(f"Jumper Connections: {jumper_count}")
		
		# Add build description if available
		build_desc = getattr(fixture, 'build_description', None)
		if build_desc:
			lines.append(f"\nBuild Description:\n{build_desc}")
	
	return "\n".join(lines)


def _generate_bom_remarks(fixture) -> str:
	"""Generate BOM remarks with run plan details (Task 3.2 Option A)."""
	tape_cut_length = fixture.tape_cut_length_mm or 0
	runs_count = fixture.runs_count or 0
	is_multi_segment = getattr(fixture, 'is_multi_segment', 0) or 0
	user_segment_count = getattr(fixture, 'user_segment_count', 1) or 1

	# Convert to inches for readability
	tape_cut_inches = tape_cut_length / 25.4

	lines = [
		"=== RUN PLAN / CUT INSTRUCTIONS ===",
		f"Total Tape Length: {tape_cut_inches:.1f}\" / {tape_cut_length}mm ({tape_cut_length / 304.8:.2f}ft)",
		f"Number of Runs: {runs_count}",
	]
	lines.extend(_strip_lines(fixture))
	
	# Add multi-segment summary
	if is_multi_segment:
		lines.append(f"Multi-Segment Fixture: {user_segment_count} segments")
		
		# Count jumper connections
		jumper_count = 0
		if hasattr(fixture, 'user_segments') and fixture.user_segments:
			jumper_count = sum(
				1 for seg in fixture.user_segments 
				if getattr(seg, 'end_type', '') == 'Jumper'
			)
		if jumper_count > 0:
			lines.append(f"Jumper Connections: {jumper_count}")
	
	lines.extend(["", "Run Breakdown:"])

	if fixture.runs:
		for run in fixture.runs:
			run_len = run.run_len_mm or 0
			run_len_inches = run_len / 25.4
			run_watts = run.run_watts or 0
			segment_idx = getattr(run, 'segment_index', None)
			segment_info = f" (Segment {segment_idx})" if segment_idx else ""
			lines.append(
				f"  Run {run.run_index}: {run_len_inches:.1f}\" / {run_len}mm ({run_len / 304.8:.2f}ft) - {run_watts}W{segment_info}"
				+ _circuit_label(run)
			)
	else:
		lines.append("  No run data available")

	lines.extend([
		"",
		"=== SEGMENT PLAN ===",
	])

	if fixture.segments:
		for segment in fixture.segments:
			profile_len = segment.profile_cut_len_mm or 0
			lens_len = segment.lens_cut_len_mm or 0
			tape_len = getattr(segment, 'tape_cut_len_mm', 0) or 0
			profile_inches = profile_len / 25.4
			lens_inches = lens_len / 25.4
			tape_inches = tape_len / 25.4
			
			lines.append(
				f"  Segment {segment.segment_index}: Profile {profile_inches:.1f}\", Lens {lens_inches:.1f}\", Tape {tape_inches:.1f}\""
			)
			
			# Show endcap info
			start_type = getattr(segment, 'start_endcap_type', '') or ''
			end_type = getattr(segment, 'end_endcap_type', '') or ''
			if start_type or end_type:
				lines.append(f"    Endcaps: Start={start_type or 'None'}, End={end_type or 'Jumper'}")
			
			# Show jumper info
			end_jumper_len = getattr(segment, 'end_jumper_len_mm', 0) or 0
			if end_jumper_len > 0:
				jumper_inches = end_jumper_len / 25.4
				lines.append(f"    End Jumper: {jumper_inches:.1f}\" / {end_jumper_len}mm")
			
			if segment.notes:
				lines.append(f"    Note: {segment.notes}")
	else:
		lines.append("  No segment data available")
	
	# Add endcap summary
	lines.extend([
		"",
		"=== ENDCAP SUMMARY ===",
	])
	
	endcap_counts = _calculate_endcap_quantities(fixture)
	lines.append(f"  Feed-Through Endcaps: {endcap_counts.get('feed_through_qty', 0)} (includes spares)")
	lines.append(f"  Solid Endcaps: {endcap_counts.get('solid_qty', 0)} (includes spares)")

	return "\n".join(lines)


def _generate_traveler_notes(fixture) -> str:
	"""Generate comprehensive traveler notes for the Work Order (Task 5.2)."""
	requested_length = fixture.requested_overall_length_mm or 0
	mfg_length = fixture.manufacturable_overall_length_mm or 0
	tape_cut_length = fixture.tape_cut_length_mm or 0
	runs_count = fixture.runs_count or 0
	
	# Convert to inches
	requested_inches = requested_length / 25.4
	mfg_inches = mfg_length / 25.4
	tape_inches = tape_cut_length / 25.4
	
	# Check for multi-segment
	is_multi_segment = getattr(fixture, 'is_multi_segment', 0) or 0
	user_segment_count = getattr(fixture, 'user_segment_count', 1) or 1

	lines = [
		"=" * 60,
		"MANUFACTURING TRAVELER",
		"=" * 60,
		"",
		"--- FIXTURE IDENTITY ---",
		f"Config ID: {fixture.name}",
		f"Template: {fixture.fixture_template or 'N/A'}",
		f"Engine Version: {fixture.engine_version or ENGINE_VERSION}",
	]
	
	# Add multi-segment indicator
	if is_multi_segment:
		lines.append(f"Multi-Segment Fixture: {user_segment_count} segments")
		
		# Count jumpers
		jumper_count = 0
		if hasattr(fixture, 'user_segments') and fixture.user_segments:
			jumper_count = sum(
				1 for seg in fixture.user_segments 
				if getattr(seg, 'end_type', '') == 'Jumper'
			)
		if jumper_count > 0:
			lines.append(f"Jumper Connections: {jumper_count}")
	
	lines.extend([
		"",
		"--- LENGTH SPECIFICATIONS ---",
		f"Requested Length: {requested_inches:.1f}\" / {requested_length}mm",
		f"Manufacturable Length: {mfg_inches:.1f}\" / {mfg_length}mm",
		f"Tape Cut Length: {tape_inches:.1f}\" / {tape_cut_length}mm ({tape_cut_length / 304.8:.2f}ft)"
		+ (" per strip" if tape_strips.is_multi_strip(fixture) else ""),
		f"Difference: {(requested_length - mfg_length) / 25.4:.2f}\" / {requested_length - mfg_length}mm",
		"",
		"--- SEGMENT CUT LIST ---",
	])

	if fixture.segments:
		for segment in fixture.segments:
			profile_mm = segment.profile_cut_len_mm or 0
			lens_mm = segment.lens_cut_len_mm or 0
			tape_mm = getattr(segment, 'tape_cut_len_mm', 0) or 0
			lines.append(f"Segment {segment.segment_index}:")
			lines.append(f"  Profile: {profile_mm / 25.4:.1f}\" / {profile_mm}mm")
			lines.append(f"  Lens: {lens_mm / 25.4:.1f}\" / {lens_mm}mm")
			if tape_mm > 0:
				lines.append(f"  Tape: {tape_mm / 25.4:.1f}\" / {tape_mm}mm")
			
			# Show endcap info for this segment
			start_type = getattr(segment, 'start_endcap_type', '') or ''
			end_type = getattr(segment, 'end_endcap_type', '') or ''
			if start_type:
				lines.append(f"  Start Endcap: {start_type}")
			if end_type:
				lines.append(f"  End Endcap: {end_type}")
			elif is_multi_segment and segment.segment_index < user_segment_count:
				# This segment connects to next via jumper
				end_jumper_len = getattr(segment, 'end_jumper_len_mm', 0) or 0
				if end_jumper_len > 0:
					lines.append(f"  End: Jumper Cable ({end_jumper_len / 25.4:.1f}\" / {end_jumper_len}mm)")
			
			if segment.notes:
				lines.append(f"  Notes: {segment.notes}")
	else:
		lines.append("  No segment data available")

	lines.extend([
		"",
		"--- TAPE CUT & RUN BREAKDOWN ---",
		f"Total Tape Length: {tape_inches:.1f}\" / {tape_cut_length}mm ({tape_cut_length / 304.8:.2f}ft)",
		f"Number of Runs: {runs_count}",
	])
	lines.extend(_strip_lines(fixture))

	if fixture.runs:
		for run in fixture.runs:
			run_mm = run.run_len_mm or 0
			run_inches = run_mm / 25.4
			segment_idx = getattr(run, 'segment_index', None)
			segment_info = f" (Segment {segment_idx})" if segment_idx else ""
			lines.append(
				f"  Run {run.run_index}: {run_inches:.1f}\" / {run_mm}mm - {run.run_watts or 0}W{segment_info}"
				+ _circuit_label(run)
			)
	else:
		lines.append("  No run data available")

	if fixture.get("build_schema_version") == 2:
		from illumenate_lighting.illumenate_lighting.api.linear_build import snapshot
		lines.extend(["", "--- PHYSICAL CABLE CUTS ---"])
		for cut in snapshot(fixture)["cables"]:
			quantity = f"{cut['qty']:g} {cut['stock_uom']}" if "qty" in cut else "built to length"
			lines.append(
				f"{cut['key']}: {cut['role']}{_cut_strip_label(cut)} | {cut['item_code']} | {cut['length_mm']} mm | {quantity}"
			)

	# Driver information
	lines.extend([
		"",
		"--- DRIVER SELECTION ---",
	])
	if fixture.drivers:
		for driver in fixture.drivers:
			lines.append(f"Driver: {driver.driver_item or 'N/A'}")
			lines.append(f"  Qty: {driver.driver_qty or 0}")
			lines.append(f"  Outputs Used: {driver.outputs_used or 'N/A'}")
			if driver.mapping_notes:
				lines.append(f"  Mapping: {driver.mapping_notes}")
	else:
		lines.append("No drivers configured")

	# Endcap information
	endcap_counts = _calculate_endcap_quantities(fixture)
	lines.extend([
		"",
		"--- ENDCAPS ---",
		f"Start Style: {fixture.endcap_style_start or 'N/A'}",
		f"End Style: {fixture.endcap_style_end or 'N/A'}",
		f"Color: {fixture.endcap_color or 'N/A'}",
		f"Start/Feed-Through Item: {fixture.endcap_item_start or 'N/A'}",
		f"End/Solid Item: {fixture.endcap_item_end or 'N/A'}",
		f"Feed-Through Qty: {endcap_counts.get('feed_through_qty', 0)} (includes spares)",
		f"Solid Qty: {endcap_counts.get('solid_qty', 0)} (includes spares)",
	])
	
	# Jumper cable information (for multi-segment)
	if is_multi_segment:
		jumper_items = _calculate_jumper_cable_items(fixture)
		if jumper_items:
			lines.extend([
				"",
				"--- JUMPER CABLES ---",
			])
			for jumper in jumper_items:
				lines.append(f"  Item: {jumper.get('item_code', 'N/A')}, Qty: {jumper.get('qty', 0)}")

	# QC Section (Epic 7)
	lines.extend([
		"",
		"=" * 60,
		"QC / TESTING SECTION",
		"=" * 60,
		"",
		"[ ] Functional Test: PASS / FAIL",
		"    Date: _______________",
		"    Technician: _______________",
		"",
		"Serial Number: _______________",
		"",
		"Notes: _______________________________________________",
	])

	return "\n".join(lines)


def _calculate_profile_quantity(fixture) -> int:
	"""Calculate profile quantity based on segments."""
	# Number of profile sticks = number of segments
	return len(fixture.segments) if fixture.segments else 1


def _calculate_lens_quantity(fixture) -> int:
	"""Calculate lens quantity (mirrors profile for stick lenses)."""
	return len(fixture.segments) if fixture.segments else 1


def _calculate_mounting_quantity(fixture) -> int:
	"""Calculate mounting accessory quantity based on qty rule from mapping."""
	# Try to get the mounting accessory rule
	mount_rule = frappe.db.get_value(
		"ilL-Rel-Mounting-Accessory-Map",
		{
			"fixture_template": fixture.fixture_template,
			"mounting_method": fixture.mounting_method,
			"is_active": 1,
		},
		["qty_rule_type", "qty_rule_value", "min_qty", "rounding"],
		as_dict=True,
	)

	if not mount_rule:
		return 1  # Default to 1 if no rule found

	qty = 0
	rule_type = mount_rule.get("qty_rule_type", "PER_FIXTURE")
	rule_value = float(mount_rule.get("qty_rule_value", 1) or 1)
	min_qty = int(mount_rule.get("min_qty", 0) or 0)
	rounding = mount_rule.get("rounding", "CEIL")

	if rule_type == "PER_FIXTURE":
		qty = rule_value
	elif rule_type == "PER_SEGMENT":
		qty = rule_value * len(fixture.segments)
	elif rule_type == "PER_RUN":
		qty = rule_value * fixture.runs_count
	elif rule_type == "PER_X_MM":
		# rule_value is the mm per unit
		if rule_value > 0:
			qty = (fixture.manufacturable_overall_length_mm or 0) / rule_value

	# Apply rounding
	if rounding == "CEIL":
		qty = math.ceil(qty)
	elif rounding == "FLOOR":
		qty = math.floor(qty)
	else:
		qty = round(qty)

	# Apply minimum
	return max(qty, min_qty)


def _get_tape_item(fixture) -> Optional[str]:
	"""Get the tape item from the tape offering."""
	if not fixture.tape_offering:
		return None

	tape_offering = frappe.db.get_value(
		"ilL-Rel-Tape Offering", fixture.tape_offering, "tape_spec"
	)
	if not tape_offering:
		return None

	return frappe.db.get_value("ilL-Spec-LED Tape", tape_offering, "item")


def _endcap_style_supports_feed(style_name) -> bool:
	"""Return whether an endcap style is feed-through.

	R2: ``endcap_style_start``/``endcap_style_end`` store the *document name* of
	an ``ilL-Attribute-Endcap Style`` (e.g. ``Feed-Through``), so the old
	``style.upper() == "FEED_THROUGH"`` string match never fired on a hyphenated
	name and feed-through endcaps were silently counted as solid. Resolve the
	attribute's ``supports_feed`` flag instead (mirroring
	``configurator_engine._resolve_multisegment_items``). Falls back to a name
	heuristic for any legacy raw value that is not an attribute document.
	"""
	if not style_name:
		return False
	supports = frappe.db.get_value("ilL-Attribute-Endcap Style", style_name, "supports_feed")
	if supports is not None:
		return bool(supports)
	return "feed" in str(style_name).lower()


def _calculate_endcap_quantities(fixture) -> dict:
	"""
	Calculate accurate endcap quantities based on actual fixture configuration.
	
	The fixture has endcap_style_start and endcap_style_end fields that indicate
	whether each position needs a FEED_THROUGH or SOLID endcap.
	
	For single-segment fixtures:
	- Start endcap: Based on endcap_style_start (FEED_THROUGH if END feed, else SOLID)
	- End endcap: Based on endcap_style_end (usually SOLID)
	- Extra pair rule: +1 of each type used as spares
	
	For multi-segment fixtures:
	- EVERY segment has endcaps on BOTH ends (start and end)
	- First segment start: Based on power feed type (FEED_THROUGH if flying lead)
	- Segments 2+: Start is always FEED_THROUGH (receives jumper from previous segment)
	- Segment ends with Jumper: FEED_THROUGH (cable exits to next segment)
	- Last segment end: SOLID (caps the fixture)
	- Extra pair rule: +1 of each type used as spares
	
	Example: 4-segment fixture with jumpers:
	  Seg 1: Start=Feed-Through, End=Feed-Through (jumper out)
	  Seg 2: Start=Feed-Through (jumper in), End=Feed-Through (jumper out)
	  Seg 3: Start=Feed-Through (jumper in), End=Feed-Through (jumper out)
	  Seg 4: Start=Feed-Through (jumper in), End=Solid (cap)
	  Total: 7 Feed-Through + 1 Solid = 8 endcaps (before spares)
	
	Returns:
		dict: {"feed_through_qty": int, "solid_qty": int}
	"""
	is_multi_segment = fixture.is_multi_segment if hasattr(fixture, 'is_multi_segment') else 0
	
	feed_through_count = 0
	solid_count = 0
	
	if not is_multi_segment:
		# Single-segment fixture: check configured endcap styles
		start_style = getattr(fixture, 'endcap_style_start', '') or ''
		end_style = getattr(fixture, 'endcap_style_end', '') or ''

		# Count start endcap type (R2: resolve supports_feed, not name match)
		if _endcap_style_supports_feed(start_style):
			feed_through_count += 1
		else:
			# Default to solid if not specified or SOLID
			solid_count += 1

		# Count end endcap type
		if _endcap_style_supports_feed(end_style):
			feed_through_count += 1
		else:
			# Default to solid if not specified or SOLID
			solid_count += 1
	elif _explicit_endcap_types(fixture):
		# Each user segment's ends carry an explicit type; a stick joint inside a
		# segment (shipped in pieces, joined in the field) carries none and gets no endcap.
		for segment in fixture.segments:
			for field in ("start_endcap_type", "end_endcap_type"):
				value = getattr(segment, field, "") or ""
				if value == "Feed-Through":
					feed_through_count += 1
				elif value == "Solid":
					solid_count += 1
	else:
		# Multi-segment fixture: count endcaps on BOTH ends of EVERY segment
		if fixture.segments:
			for idx, segment in enumerate(fixture.segments):
				# Start endcap for this segment
				# - First segment: based on start_endcap_type (Feed-Through if flying lead)
				# - Subsequent segments: always Feed-Through (receives jumper cable)
				start_type = getattr(segment, 'start_endcap_type', '') or ''
				if idx == 0:
					# First segment - use stored type or default
					if start_type == "Feed-Through":
						feed_through_count += 1
					elif start_type == "Solid":
						solid_count += 1
					else:
						# Default based on power feed type
						start_pf = getattr(segment, 'start_power_feed_type', '') or ''
						if start_pf and str(start_pf).upper() == "END":
							feed_through_count += 1
						else:
							solid_count += 1
				else:
					# Subsequent segments receive jumper cable - always Feed-Through
					feed_through_count += 1
				
				# End endcap for this segment
				# - Jumper: Feed-Through (cable exits to next segment)
				# - Endcap: Solid (caps the fixture)
				end_type = getattr(segment, 'end_endcap_type', '') or ''
				seg_end_type = getattr(segment, 'end_type', '') or ''
				
				if end_type == "Solid":
					solid_count += 1
				elif end_type == "Feed-Through":
					feed_through_count += 1
				else:
					# Infer from end_type field if end_endcap_type not set
					if seg_end_type == "Jumper":
						feed_through_count += 1  # Jumper cable exits - needs feed-through
					else:
						solid_count += 1  # End cap (default)
		else:
			# No segments defined - use fixture-level styles or defaults
			start_style = getattr(fixture, 'endcap_style_start', '') or ''
			end_style = getattr(fixture, 'endcap_style_end', '') or ''

			if _endcap_style_supports_feed(start_style):
				feed_through_count += 1
			else:
				solid_count += 1

			if _endcap_style_supports_feed(end_style):
				feed_through_count += 1
			else:
				solid_count += 1
	
	# Apply extra pair rule: add +1 spare for each type used
	# This gives an extra pair (1 of each type) as spares
	if feed_through_count > 0:
		feed_through_count += 1  # +1 spare
	if solid_count > 0:
		solid_count += 1  # +1 spare
	
	return {
		"feed_through_qty": feed_through_count,
		"solid_qty": solid_count,
	}


def _explicit_endcap_types(fixture) -> bool:
	"""Count endcaps from the engine's explicit per-stick types (split on, typed plan)."""
	from illumenate_lighting.illumenate_lighting.api.fixture_fulfillment import split_enabled

	if not fixture.segments or not split_enabled():
		return False
	return any(
		(getattr(s, "start_endcap_type", "") or getattr(s, "end_endcap_type", "")) for s in fixture.segments
	)


def _strip_lines(fixture) -> list[str]:
	"""Tape strip lines for a multi-strip build's description, remarks and traveler."""
	count, mode = tape_strips.strip_setup(fixture)
	if count <= 1:
		return []
	physical = len(tape_strips.physical_runs(fixture.runs or [])) or (fixture.runs_count or 0)
	return [
		f"Tape Strips: {count} ({mode}). {tape_strips.feed_summary(count, mode)}",
		tape_strips.tape_text(_calculate_total_tape_length(fixture), count),
		f"Physical Runs: {physical}; Leader Cables / Circuits: {fixture.runs_count or 0}",
	]


def _circuit_label(run) -> str:
	"""' - Run 1, strip A' for a multi-strip circuit row; '' otherwise."""
	group = run.get("run_group") if hasattr(run, "get") else getattr(run, "run_group", None)
	if not group:
		return ""
	strip = run.get("strip_index") if hasattr(run, "get") else getattr(run, "strip_index", None)
	strips = run.get("strip_count") if hasattr(run, "get") else getattr(run, "strip_count", None)
	if strip:
		return f" - Run {group}, strip {tape_strips.strip_letter(strip)}"
	return f" - Run {group}, all {strips} strips" if strips and strips > 1 else f" - Run {group}"


def _cut_strip_label(cut) -> str:
	"""' (run 1, strip A)' for a multi-strip cable cut; '' otherwise."""
	parts = []
	if cut.get("run_group"):
		parts.append(f"run {cut['run_group']}")
	if cut.get("strip"):
		parts.append(f"strip {tape_strips.strip_letter(cut['strip'])}")
	return f" ({', '.join(parts)})" if parts else ""


def _calculate_tape_material_length(fixture) -> float:
	"""Tape bought and cut (mm): the per-strip length times the template's parallel strips.

	``_calculate_total_tape_length`` stays the per-strip length, which pricing,
	descriptions and the preview use.
	"""
	count, _mode = tape_strips.strip_setup(fixture)
	per_strip = _calculate_total_tape_length(fixture)
	return tape_strips.tape_material_mm(per_strip, count) if count > 1 else per_strip


def _calculate_total_tape_length(fixture) -> float:
	"""
	Calculate total tape length from all segments for multi-segment fixtures.
	
	Returns:
		float: Total tape length in mm
	"""
	is_multi_segment = fixture.is_multi_segment if hasattr(fixture, 'is_multi_segment') else 0
	
	if not is_multi_segment or not fixture.segments:
		# Single-segment: use tape_cut_length_mm
		return fixture.tape_cut_length_mm or 0
	
	# Multi-segment: sum tape from all segments
	total_tape_mm = 0
	for segment in fixture.segments:
		tape_len = getattr(segment, 'tape_cut_len_mm', 0) or 0
		total_tape_mm += tape_len
	
	# If segments don't have tape lengths, fall back to fixture total
	if total_tape_mm == 0:
		total_tape_mm = fixture.tape_cut_length_mm or 0
	
	return total_tape_mm


def _calculate_jumper_cable_items(fixture) -> list:
	"""
	Calculate jumper cable items needed for multi-segment fixtures.
	
	Jumper cables connect segments in a multi-segment fixture.
	Each segment that ends with "Jumper" type needs a jumper cable.
	
	Returns:
		list: List of {"item_code": str, "qty": int} for jumper cables
	"""
	jumper_items = []
	
	if not fixture.segments:
		return jumper_items
	
	# Group jumper cables by item and length
	jumper_by_item = {}
	
	for segment in fixture.segments:
		# Check if this segment ends with a jumper (connects to next segment)
		end_jumper_item = getattr(segment, 'end_jumper_item', None)
		end_jumper_len = getattr(segment, 'end_jumper_len_mm', 0) or 0
		
		if end_jumper_item and end_jumper_len > 0:
			if end_jumper_item not in jumper_by_item:
				jumper_by_item[end_jumper_item] = 0
			# Separate Feeds: one jumper per strip at each joint (tape_strips).
			jumper_by_item[end_jumper_item] += tape_strips.cables_per_joint(*tape_strips.strip_setup(fixture))
	
	# If no jumper items found on segments, try to determine from user_segments
	if not jumper_by_item and hasattr(fixture, 'user_segments') and fixture.user_segments:
		# Count segments that end with Jumper
		jumper_count = sum(
			1 for seg in fixture.user_segments 
			if getattr(seg, 'end_type', '') == 'Jumper'
		)
		
		if jumper_count > 0:
			# Try to get default jumper cable item from leader cable mappings
			# Jumpers typically use same family as leaders but different length
			default_jumper_item = _get_default_jumper_item(fixture)
			if default_jumper_item:
				jumper_by_item[default_jumper_item] = jumper_count
	
	# Convert to list format
	for item_code, qty in jumper_by_item.items():
		jumper_items.append({
			"item_code": item_code,
			"qty": qty,
		})
	
	return jumper_items


def _get_default_jumper_item(fixture) -> Optional[str]:
	"""
	Get default jumper cable item for a fixture.
	
	Looks up the leader cable mapping and returns a jumper cable item
	(jumpers are similar to leaders but for inter-segment connections).
	
	Returns:
		str or None: Item code for jumper cable
	"""
	from illumenate_lighting.illumenate_lighting.api.cable_materials import jumper_item

	# Jumpers use the leader's plain wire (a DC jack leader's jumper is its bare wire).
	if fixture.leader_item:
		return jumper_item(fixture.leader_item)
	
	# Otherwise use the leader cable mapped to this fixture's tape, feed type and
	# environment. The map has no jumper column; jumpers use the leader cable.
	tape_spec = (
		frappe.db.get_value("ilL-Rel-Tape Offering", fixture.tape_offering, "tape_spec")
		if fixture.get("tape_offering")
		else None
	)
	if not tape_spec:
		return None
	filters = {"tape_spec": tape_spec, "is_active": 1}
	for field in ("power_feed_type", "environment_rating"):
		if fixture.get(field):
			filters[field] = fixture.get(field)
	return jumper_item(frappe.db.get_value("ilL-Rel-Leader-Cable-Map", filters, "leader_item"))

