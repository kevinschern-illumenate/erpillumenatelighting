"""Durable commercial intake and a shared native Sales Order approval guard."""

import html
import json
import re

import frappe
from frappe.utils import now

from illumenate_lighting.illumenate_lighting.api.build_artifacts import atomic_build
from illumenate_lighting.illumenate_lighting.api.configuration_contract import canonical_json, fingerprint
from illumenate_lighting.illumenate_lighting.portal.access import get_actor
from illumenate_lighting.illumenate_lighting.portal.orders import load_accessible_sales_order
from illumenate_lighting.illumenate_lighting.stored_values import same

DOCTYPE = "ilL-Order-Intake"
APPROVER_ROLE = "ilL Order Approver"
REVIEW_ROLE = "ilL Sales Review"


def snapshot(order):
	fields = (
		"customer",
		"company",
		"currency",
		"selling_price_list",
		"po_no",
		"po_date",
		"terms",
		"grand_total",
		"customer_address",
		"shipping_address_name",
		"contact_person",
		"ill_quote_offer",
		"ill_requested_delivery_date",
		"ill_confirmed_delivery_date",
		"address_display",
		"shipping_address",
		"contact_display",
		"contact_email",
		"contact_mobile",
		"ill_receiving_instructions",
		"ill_shipping_instructions",
	)
	line_fields = (
		"name",
		"item_code",
		"qty",
		"uom",
		"conversion_factor",
		"rate",
		"amount",
		"description",
		"delivery_date",
		"ill_fixture_type",
		"ill_section_label",
		"additional_notes",
		"ill_schedule_line_id",
		"ill_configurator_request",
		"ill_configured_group",
		"ill_configured_fixture",
		"ill_configured_tape_neon",
		"ill_configured_led_sheet",
		"ill_bom",
		"ill_configuration_json",
	)
	# Convert Frappe dates/Decimals with its serializer before canonical hashing.
	return json.loads(
		frappe.as_json(
			{
				"schema_version": 1,
				**{key: order.get(key) for key in fields},
				"items": [{key: row.get(key) for key in line_fields} for row in order.items],
			}
		)
	)


# Rich-text fields that Desk's editor re-wraps (for example in a
# ``ql-editor`` div) without changing what the buyer reads.
HTML_FIELDS = frozenset(("terms", "address_display", "shipping_address", "contact_display", "description"))


def _html_text(value):
	value = re.sub(r"<br\s*/?>|</(?:p|div|li|tr)>", "\n", value, flags=re.IGNORECASE)
	return html.unescape(re.sub(r"<[^>]+>", " ", value))


def _normalize(value, key=None):
	"""Make a snapshot compare by meaning, not by how it reached Python.

	A Desk submit sends the client's copy of the order: whole numbers arrive as
	ints where the database gives floats, empty fields arrive as "", and the
	rich-text editor re-wraps HTML. None of that changes what the buyer
	acknowledged, so it must not change the revision they acknowledged.
	"""
	if isinstance(value, dict):
		return {k: _normalize(v, k) for k, v in value.items()}
	if isinstance(value, list):
		return [_normalize(v) for v in value]
	if isinstance(value, bool) or value is None:
		return value
	if isinstance(value, int | float):
		return round(float(value), 6) + 0.0
	if isinstance(value, str):
		if key in HTML_FIELDS:
			value = _html_text(value)
		value = " ".join(value.split())
		return value or None
	return value


def revision(order):
	"""The buyer-facing revision of an order, normalized for acknowledgment."""
	return _normalize(snapshot(order))


def revision_hashes(order):
	"""Every hash an acknowledgment of this order could hold, current and pre-normalization."""
	return (fingerprint(revision(order)), fingerprint(snapshot(order)))


def _acknowledged(request, order, stored=None):
	"""Whether the buyer's acknowledgment covers the order as it stands.

	Acknowledgments recorded before normalization hold the raw snapshot hash of
	the saved order. They still count when ``stored`` (the saved order, at
	submit) matches that hash and means the same as the order being submitted.
	"""
	if not request.get("acknowledged_hash"):
		return False
	current = revision(order)
	if request.acknowledged_hash == fingerprint(current):
		return True
	stored = stored or order
	return request.acknowledged_hash == fingerprint(snapshot(stored)) and revision(stored) == current


def _changed_since_acknowledgment(request, order):
	"""Name what moved since the buyer acknowledged, so staff know what to fix."""
	if not request.get("acknowledged_snapshot"):
		return []
	before, after = json.loads(request.acknowledged_snapshot), revision(order)
	changed = [
		key.replace("_", " ")
		for key in sorted(set(before) | set(after))
		if key != "items" and before.get(key) != after.get(key)
	]
	old_rows = {row.get("name"): row for row in before.get("items") or []}
	new_rows = {row.get("name"): row for row in after.get("items") or []}
	for position, (name, row) in enumerate(new_rows.items(), start=1):
		old = old_rows.get(name)
		if old is None:
			changed.append(f"row {position} added")
			continue
		fields = [
			key.replace("_", " ") for key in sorted(set(old) | set(row)) if old.get(key) != row.get(key)
		]
		if fields:
			changed.append(f"row {position} {', '.join(fields)}")
	if set(old_rows) - set(new_rows):
		changed.append("rows removed")
	return changed


def _record_acknowledgment(request, order, user, action, note=None):
	current = revision(order)
	request.acknowledged_hash = fingerprint(current)
	request.acknowledged_snapshot = canonical_json(current)
	request.acknowledged_by, request.acknowledged_on = user, now()
	row = {"action": action, "actor": user, "recorded_on": now(), "revision_hash": request.acknowledged_hash}
	if note:
		row["note"] = note
	request.append("decisions", row)


# Staff recorded the buyer's acceptance (given outside the portal) on the buyer's behalf.
STAFF_ACKNOWLEDGED = "STAFF_ACKNOWLEDGED"
ACKNOWLEDGMENT_ACTIONS = ("ACKNOWLEDGED", "PO_UPDATED", STAFF_ACKNOWLEDGED)


def _staff_acknowledgment(request):
	"""The decision row when the request's current acknowledgment was recorded by staff, else None.

	Decisions are append-only, so the latest acknowledgment row is the one that
	set ``acknowledged_by`` and ``acknowledged_hash``.
	"""
	latest = next(
		(
			row
			for row in reversed(request.get("decisions") or [])
			if row.get("action") in ACKNOWLEDGMENT_ACTIONS
		),
		None,
	)
	if (
		latest
		and latest.get("action") == STAFF_ACKNOWLEDGED
		and latest.get("actor") == request.get("acknowledged_by")
		and latest.get("revision_hash") == request.get("acknowledged_hash")
		and (latest.get("note") or "").strip()
	):
		return latest
	return None


def _is_staff(user, *, approve=False):
	if user == "Administrator":
		return True
	roles = set(frappe.get_roles(user))
	allowed = {"System Manager", APPROVER_ROLE} if approve else {"System Manager", APPROVER_ROLE, REVIEW_ROLE}
	return bool(
		roles.intersection(allowed)
		and frappe.db.get_value("User", user, "user_type") == "System User"
		and frappe.db.get_value("User", user, "enabled")
	)


def _staff(order, *, approve=False):
	if not _is_staff(frappe.session.user, approve=approve):
		frappe.throw("Staff review access required", frappe.PermissionError)
	if not frappe.has_permission("Sales Order", "submit" if approve else "write", doc=order):
		frappe.throw("ERP Sales Order permission required", frappe.PermissionError)


def capture(order, requested_by=None):
	"""Called inside the order creation transaction, with the schedule lock held."""
	existing = frappe.db.get_value(DOCTYPE, {"sales_order": order.name}, "name")
	if existing:
		return existing
	data = snapshot(order)
	intake_context = frappe.flags.get("ill_order_intake_context") or {}
	actor = get_actor(requested_by)
	buyer_submitted = actor.is_company_dealer_for(order.customer)
	request = frappe.get_doc(
		{
			"doctype": DOCTYPE,
			"sales_order": order.name,
			"schedule": order.get("ill_fixture_schedule"),
			"customer": order.customer,
			"requested_by": requested_by or frappe.session.user,
			"state": "SUBMITTED" if buyer_submitted else "UNDER_REVIEW",
			"intake_key": intake_context.get("key"),
			"intake_hash": intake_context.get("hash"),
			"intake_json": canonical_json(intake_context["data"]) if intake_context.get("data") else None,
			"request_snapshot": canonical_json(data),
			"request_hash": fingerprint(data),
			"acknowledged_hash": None,
			"acknowledged_snapshot": None,
			"acknowledged_by": None,
			"acknowledged_on": None,
		}
	).insert(ignore_permissions=True)
	if buyer_submitted:
		from illumenate_lighting.illumenate_lighting.portal import staff_notifications

		staff_notifications.submitted(request)
	return request.name


def lock_orders(*order_names):
	"""Use the conversion lock order: schedules, then orders, then intake/requests."""
	names = sorted({name for name in order_names if name})
	schedules = {name: frappe.db.get_value("Sales Order", name, "ill_fixture_schedule") for name in names}
	for schedule in sorted({value for value in schedules.values() if value}):
		frappe.db.sql("select name from `tabilL-Project-Fixture-Schedule` where name=%s for update", schedule)
	for name in names:
		frappe.db.sql("select name from `tabSales Order` where name=%s for update", name)
		if frappe.db.get_value("Sales Order", name, "ill_fixture_schedule") != schedules[name]:
			frappe.throw("The order's source schedule changed. Reload and retry.")


def _portal_governed(order):
	"""Whether the buyer-acknowledgment approval workflow applies to this Sales Order.

	Only portal-originated orders carry an intake. An amendment inherits the
	workflow from the order it amends. Other Sales Orders, including Quotation →
	Sales Order for a schedule-linked Quotation, keep native ERPNext behavior.
	"""
	if not order.get("ill_fixture_schedule"):
		return False
	names = [order.name] if order.get("name") else []
	previous = order.get("amended_from")
	for _ in range(20):
		if not previous or previous in names:
			break
		names.append(previous)
		previous = frappe.db.get_value("Sales Order", previous, "amended_from")
	return bool(names) and bool(frappe.db.exists(DOCTYPE, {"sales_order": ["in", names]}))


def _load(order_name):
	lock_orders(order_name)
	order = frappe.get_doc("Sales Order", order_name)
	name = frappe.db.get_value(DOCTYPE, {"sales_order": order_name}, "name")
	if not name:
		frappe.throw("This order has no portal intake. Staff must reconcile its request before approval.")
	frappe.db.sql("select name from `tabilL-Order-Intake` where name=%s for update", name)
	return order, frappe.get_doc(DOCTYPE, name)


def record_buyer_po_edit(order, previous_hashes, user):
	"""Carry the buyer's acknowledgment across their own PO number edit.

	``previous_hashes`` are the order's ``revision_hashes`` before the edit.
	"""
	actor = get_actor(user)
	if not actor.is_company_dealer_for(order.customer):
		return
	name = frappe.db.get_value(DOCTYPE, {"sales_order": order.name}, "name")
	if not name:
		return
	request = frappe.get_doc(DOCTYPE, name)
	if request.state in ("REJECTED", "WITHDRAWN", "APPROVED"):
		frappe.throw("This order request is no longer editable")
	if request.acknowledged_hash and request.acknowledged_hash in previous_hashes:
		_record_acknowledgment(request, order, actor.user, "PO_UPDATED")
		request.save(ignore_permissions=True)


def before_submit(order, method=None):
	if not _portal_governed(order):
		return
	_staff(order, approve=True)
	stored, request = _load(order.name)
	if not request.get("intake_json"):
		frappe.throw("Complete the buyer's PO, address and receiving intake before approval")
	if not order.get("ill_confirmed_delivery_date") or not order.get("ill_delivery_confirmed_by"):
		frappe.throw(
			"Authorized staff must confirm the delivery date before buyer acknowledgment and approval"
		)
	from illumenate_lighting.illumenate_lighting.portal.accounts import require_owned

	for field, doctype in (
		("customer_address", "Address"),
		("shipping_address_name", "Address"),
		("contact_person", "Contact"),
	):
		if not order.get(field):
			frappe.throw("Billing, shipping and purchasing-contact context is required")
		require_owned(frappe.get_doc(doctype, order.get(field)), order.customer)
	if request.state not in ("SUBMITTED", "UNDER_REVIEW", "CHANGES_PROPOSED"):
		frappe.throw("Resolve the order intake before approval")
	if not _acknowledged(request, order, stored):
		changed = _changed_since_acknowledgment(request, order)
		frappe.throw(
			"The buyer must acknowledge the current order revision before approval"
			+ (f". Changed since the buyer acknowledged: {'; '.join(changed)}" if changed else "")
			+ ". If the buyer accepted it outside the portal, use Portal request > "
			"Approve on buyer's behalf."
		)
	if _staff_acknowledgment(request):
		if not _is_staff(request.acknowledged_by, approve=True):
			frappe.throw(
				"The staff member who accepted this order on the buyer's behalf no longer has order "
				"approval access; record the buyer's acceptance again"
			)
	elif not request.acknowledged_by or not get_actor(request.acknowledged_by).is_company_dealer_for(
		order.customer
	):
		frappe.throw(
			"The acknowledging buyer no longer has purchasing access; obtain a current buyer "
			"acknowledgment, or use Portal request > Approve on buyer's behalf"
		)
	original_offer = json.loads(request.request_snapshot).get("ill_quote_offer")
	if original_offer and original_offer != order.get("ill_quote_offer"):
		frappe.throw("The accepted offer link cannot be removed from this order request")
	if order.get("ill_quote_offer"):
		offer = frappe.get_doc("ilL-Quote-Offer", order.ill_quote_offer)
		if offer.state != "ACCEPTED" or offer.sales_order != order.name or offer.customer != order.customer:
			frappe.throw("This order request no longer has a valid accepted offer")
		if frappe.db.get_value("Quotation", offer.quotation, "docstatus") != 1:
			frappe.throw("The accepted Quotation was cancelled; Sales must resolve the order request")
	for row in order.items:
		if (
			row.get("ill_configured_group")
			or row.get("ill_configured_fixture")
			or row.get("ill_configured_tape_neon")
			or row.get("ill_configured_led_sheet")
		):
			if row.get("ill_configured_group"):
				from illumenate_lighting.illumenate_lighting.api.fixture_group_order import bundle_members

				members = bundle_members(row.item_code)
				if members is not None:
					# A group bundle is never built itself; each of its runs needs its own BOM.
					if not members or any(
						not doc.bom
						or not frappe.db.exists(
							"BOM", {"name": doc.bom, "item": doc.configured_item, "docstatus": 1, "is_active": 1}
						)
						for _doctype, doc, _qty in members
					):
						frappe.throw(f"Row {row.idx}: every run in the group needs an active submitted BOM")
					continue
			if row.get("ill_configured_fixture"):
				from illumenate_lighting.illumenate_lighting.api import fixture_fulfillment

				fixture = frappe.get_doc("ilL-Configured-Fixture", row.ill_configured_fixture)
				if fixture_fulfillment.is_ship_pieces(fixture):
					# Ships in pieces: every light engine needs its BOM and the bundle must match.
					try:
						fixture_fulfillment.verify(fixture, row.item_code)
					except ValueError as exc:
						frappe.throw(f"Row {row.idx}: {exc}")
					continue
			bom = row.get("ill_bom") or row.get("bom_no")
			if not bom or not frappe.db.exists(
				"BOM", {"name": bom, "item": row.item_code, "docstatus": 1, "is_active": 1}
			):
				frappe.throw(f"Row {row.idx}: an active submitted BOM for the ordered Item is required")
	# Drawing approval is deliberately checked at production release, not here.


def on_submit(order, method=None):
	if not _portal_governed(order):
		return
	_, request = _load(order.name)
	request.state = "APPROVED"
	request.approved_by = frappe.session.user
	request.approved_on = now()
	request.approved_snapshot = canonical_json(snapshot(order))
	from illumenate_lighting.illumenate_lighting.portal.order_acknowledgment import create

	create(request)
	request.save(ignore_permissions=True)
	_post_decision(request, "Order approved. Your order acknowledgment is ready to download from this page.")
	from illumenate_lighting.illumenate_lighting.portal.notifications import notify_order_review

	notify_order_review(order, request)


@frappe.whitelist(methods=["POST"])
@atomic_build
def review(order_name, action, note=None, expected_modified=None):
	order = frappe.get_doc("Sales Order", order_name)
	_staff(order, approve=action == "APPROVE")
	if not order.get("ill_fixture_schedule"):
		frappe.throw("This order is not linked to a portal schedule")
	lock_orders(order_name)
	if not frappe.db.exists(DOCTYPE, {"sales_order": order_name}) and not order.docstatus:
		capture(order)
	order, request = _load(order_name)
	if action == "APPROVE" and order.docstatus == 1 and request.state == "APPROVED":
		return {"success": True, "state": "APPROVED", "sales_order": order.name, "already_existed": True}
	if order.docstatus or request.state in ("REJECTED", "WITHDRAWN", "APPROVED"):
		frappe.throw("This request is no longer editable")
	if not expected_modified or str(order.modified) != str(expected_modified):
		frappe.throw("The order changed. Reload and review the current revision before deciding.")
	if action == "APPROVE":
		order.submit()
		return {"success": True, "state": "APPROVED", "sales_order": order.name}
	states = {
		"REVIEW": "UNDER_REVIEW",
		"REQUEST_INFORMATION": "INFORMATION_NEEDED",
		"PROPOSE_CHANGES": "CHANGES_PROPOSED",
		"REJECT": "REJECTED",
	}
	if action not in states or (action != "REVIEW" and not (note or "").strip()):
		frappe.throw("Choose a review action and explain the requested change or outcome")
	request.state = states[action]
	request.customer_message = (note or "").strip()
	request.append(
		"decisions",
		{
			"action": action,
			"actor": frappe.session.user,
			"recorded_on": now(),
			"revision_hash": fingerprint(snapshot(order)),
			"note": request.customer_message,
		},
	)
	request.save(ignore_permissions=True)
	_post_decision(request, request.customer_message)
	if action == "REJECT":
		mark_issue(order, request.customer_message)
	from illumenate_lighting.illumenate_lighting.portal.notifications import notify_order_review

	notify_order_review(order, request)
	return {"success": True, "state": request.state, "sales_order": order.name}


REASON_MAX_LENGTH = 4000
STAFF_ACKNOWLEDGED_NOTE = "ilLumenate recorded your acceptance of this order revision on your behalf."


@frappe.whitelist(methods=["POST"])
@atomic_build
def approve_for_buyer(order_name, reason, expected_modified=None):
	"""Accept the current revision on the buyer's behalf and approve the order, in one step.

	For a buyer who accepted outside the portal (email, phone, a signed PO) or
	cannot acknowledge there. Only order approvers may do it. The reason is kept
	in the request's append-only decisions and on the Sales Order timeline; the
	buyer is told in their order conversation that staff accepted for them.
	Every other approval check in ``before_submit`` still applies, and a failed
	submit rolls the recorded acceptance back with it.
	"""
	order = frappe.get_doc("Sales Order", order_name)
	_staff(order, approve=True)
	reason = reason.strip() if isinstance(reason, str) else ""
	if not reason or len(reason) > REASON_MAX_LENGTH:
		frappe.throw("Enter why the buyer's acceptance is being recorded for them, up to 4,000 characters")
	if not order.get("ill_fixture_schedule") or not frappe.db.exists(DOCTYPE, {"sales_order": order_name}):
		frappe.throw("This order has no portal order request. Submit it normally.")
	order, request = _load(order_name)
	if order.docstatus == 1 and request.state == "APPROVED":
		return {"success": True, "state": "APPROVED", "sales_order": order.name, "already_existed": True}
	if order.docstatus or request.state in ("REJECTED", "WITHDRAWN", "APPROVED"):
		frappe.throw("This request is no longer editable")
	if request.state == "INFORMATION_NEEDED":
		frappe.throw(
			"This request is waiting on the buyer for information. Once you have it, use Review order "
			"request > Start review, then approve on the buyer's behalf."
		)
	if not expected_modified or str(order.modified) != str(expected_modified):
		frappe.throw("The order changed. Reload and review the current revision before deciding.")
	if not request.get("intake_json"):
		frappe.throw("Complete the buyer's PO, address and receiving intake before approval")
	if not order.get("ill_confirmed_delivery_date"):
		frappe.throw("Confirm a delivery date first (Portal request > Confirm delivery date)")
	if _acknowledged(request, order) and not _staff_acknowledgment(request):
		frappe.throw("The buyer already acknowledged this revision. Submit the order normally.")
	_record_acknowledgment(request, order, frappe.session.user, STAFF_ACKNOWLEDGED, note=reason)
	request.save(ignore_permissions=True)
	_post_decision(request, STAFF_ACKNOWLEDGED_NOTE)
	order.add_comment(
		"Info",
		f"Approved on the buyer's behalf without their portal acknowledgment ({request.name}). "
		f"Reason: {frappe.utils.escape_html(reason)}",
	)
	order.submit()
	return {"success": True, "state": "APPROVED", "sales_order": order.name}


def _post_decision(request, note):
	"""Put a decision note in the order's conversation, next to the replies.

	The caller sends the order-review email, so the post does not notify again.
	"""
	from illumenate_lighting.illumenate_lighting.portal.conversations import post

	post(request, note, key=f"{request.state}:{len(request.decisions or [])}", notify=False)


def mark_issue(order, note):
	"""Keep the rejected draft as evidence; a replacement uses a new schedule."""
	schedule = frappe.get_doc("ilL-Project-Fixture-Schedule", order.ill_fixture_schedule)
	schedule.set_lifecycle_status("ISSUE", sales_order=order.name, note=note)


@frappe.whitelist(methods=["POST"])
@atomic_build
def withdraw(order_name, revision_hash, note):
	from illumenate_lighting.illumenate_lighting.portal.order_intake import _buyer

	if not load_accessible_sales_order(order_name):
		frappe.throw("Order unavailable", frappe.PermissionError)
	order, request = _load(order_name)
	_buyer(order.customer)
	if request.state == "WITHDRAWN":
		return {"success": True, "state": request.state, "already_existed": True}
	if order.docstatus or request.state in ("APPROVED", "REJECTED"):
		frappe.throw("Only a pending order request can be withdrawn")
	if fingerprint(snapshot(order)) != revision_hash:
		frappe.throw("The order changed. Reload before withdrawing.")
	if not isinstance(note, str) or not note.strip() or len(note) > 4000:
		frappe.throw("Enter a withdrawal reason of up to 4,000 characters")
	request.state, request.customer_message = "WITHDRAWN", note.strip()
	request.append(
		"decisions",
		{
			"action": "WITHDRAWN",
			"actor": frappe.session.user,
			"recorded_on": now(),
			"revision_hash": revision_hash,
			"note": note.strip(),
		},
	)
	request.save(ignore_permissions=True)
	_post_decision(request, note)
	mark_issue(order, note.strip())
	# Staff work from the Sales Order in Desk, so the withdrawal belongs on its timeline too.
	order.add_comment(
		"Info",
		f"The buyer withdrew this order request from the portal ({request.name}). Reason: {note.strip()}",
	)
	from illumenate_lighting.illumenate_lighting.portal.notifications import notify_order_review

	notify_order_review(order, request)
	return {"success": True, "state": request.state}


@frappe.whitelist(methods=["POST"])
@atomic_build
def delete_request(order_name):
	"""Let the buyer remove a rejected or withdrawn draft order from the portal.

	The request keeps its history (see ``on_trash``) and the schedule is released,
	so the buyer can return it to Draft, edit it and request a new order.
	"""
	from illumenate_lighting.illumenate_lighting.portal.order_intake import _buyer

	if not load_accessible_sales_order(order_name):
		frappe.throw("Order unavailable", frappe.PermissionError)
	order, request = _load(order_name)
	_buyer(order.customer)
	if order.docstatus or request.state not in ("REJECTED", "WITHDRAWN"):
		frappe.throw("Only a rejected or withdrawn order request can be deleted")
	schedule = order.get("ill_fixture_schedule")
	# Dealers hold no ERP delete right; the checks above are the policy.
	frappe.delete_doc("Sales Order", order.name, ignore_permissions=True)
	return {"success": True, "schedule": schedule}


@frappe.whitelist(methods=["POST"])
def acknowledge(order_name, revision_hash):
	actor = get_actor()
	if not actor.is_dealer or not load_accessible_sales_order(order_name):
		frappe.throw("Order not found", frappe.PermissionError)
	order, request = _load(order_name)
	if not actor.is_company_dealer_for(order.customer):
		frappe.throw("Purchasing access for this customer is required", frappe.PermissionError)
	if (
		not order.docstatus
		and request.state == "UNDER_REVIEW"
		and fingerprint(snapshot(order)) == revision_hash
		and _acknowledged(request, order)
	):
		return {"success": True, "state": request.state, "already_existed": True}
	if (
		not load_accessible_sales_order(order_name)
		or order.docstatus
		or request.state not in ("CHANGES_PROPOSED", "SUBMITTED", "UNDER_REVIEW")
	):
		frappe.throw("This proposed revision cannot be acknowledged")
	if not request.get("intake_json") or not order.get("ill_confirmed_delivery_date"):
		frappe.throw("Complete intake and wait for staff's confirmed delivery date before acknowledgment")
	current = fingerprint(snapshot(order))
	if revision_hash != current:
		frappe.throw("The order changed. Reload and review the current revision.")
	_record_acknowledgment(request, order, actor.user, "ACKNOWLEDGED")
	request.state = "UNDER_REVIEW"
	request.save(ignore_permissions=True)
	return {"success": True, "state": request.state}


LINE_COMPARE_FIELDS = ("item_code", "qty", "uom", "rate", "amount", "description", "ill_fixture_type")


def line_changes(original, current):
	"""The current lines, each marked added, changed or unchanged against the
	original request, followed by the lines staff removed.

	Rows match by their Sales Order Item name, which survives staff edits.
	"""

	def public(row):
		return {
			key: row.get(key)
			for key in ("item_code", "qty", "uom", "rate", "amount", "ill_fixture_type", "ill_section_label")
		}

	before = {row.get("name"): row for row in original.get("items") or []}
	lines = []
	for row in current.get("items") or []:
		old = before.pop(row.get("name"), None)
		changed = (
			[
				key
				for key in LINE_COMPARE_FIELDS
				if _normalize(old.get(key), key) != _normalize(row.get(key), key)
			]
			if old
			else []
		)
		status = "added" if old is None else ("changed" if changed else "unchanged")
		lines.append(
			{**public(row), "status": status, "changed": changed, "was": public(old) if old else None}
		)
	lines.extend({**public(row), "status": "removed", "changed": [], "was": None} for row in before.values())
	return lines


def detail(order_name):
	order = load_accessible_sales_order(order_name)
	if not order:
		return None
	name = frappe.db.get_value(DOCTYPE, {"sales_order": order_name}, "name")
	if not name:
		return None
	request = frappe.get_doc(DOCTYPE, name)
	current = snapshot(order)
	original = json.loads(request.request_snapshot)
	lines = line_changes(original, current)
	acknowledged = _acknowledged(request, order)
	step = next_step(order, request, acknowledged)
	return {
		"name": name,
		"state": request.state,
		"next_step": step,
		"acknowledged": acknowledged,
		"acknowledged_on": request.acknowledged_on if acknowledged else None,
		"message": request.customer_message,
		"revision_hash": fingerprint(current),
		"original": original,
		"current": current,
		"lines": lines,
		"lines_changed": any(line["status"] != "unchanged" for line in lines),
		"approved_on": request.approved_on,
		"can_acknowledge": not order.docstatus
		and request.state in ("CHANGES_PROPOSED", "SUBMITTED", "UNDER_REVIEW")
		and bool(request.get("intake_json"))
		and bool(order.get("ill_confirmed_delivery_date"))
		and not acknowledged
		and get_actor().is_dealer,
		"needs_intake": not order.docstatus and not request.get("intake_json"),
		"acknowledgment_available": bool(request.get("acknowledgment_file")),
		"requested_date": order.get("ill_requested_delivery_date"),
		"confirmed_date": order.get("ill_confirmed_delivery_date"),
		"can_withdraw": not order.docstatus
		and request.state not in ("APPROVED", "REJECTED", "WITHDRAWN")
		and get_actor().is_dealer,
		"can_replace": request.state in ("REJECTED", "WITHDRAWN") and get_actor().is_dealer,
		"can_delete": not order.docstatus
		and request.state in ("REJECTED", "WITHDRAWN")
		and get_actor().is_company_dealer_for(order.customer),
	}


def next_step(order, request, acknowledged):
	"""Who acts next on an order request and what they do, in the buyer's words.

	``buyer`` is True when the dealer has something to do; the order list's
	"Needs your action" filter and the detail page banner both read it.
	"""
	if order.docstatus == 1 or request.state == "APPROVED":
		return {"buyer": False, "text": "Approved. ilLumenate has confirmed this order."}
	if order.docstatus == 2:
		return {"buyer": False, "text": "This order was cancelled."}
	if request.state == "WITHDRAWN":
		return {
			"buyer": False,
			"text": "You withdrew this request. Delete it to edit the fixture schedule and order again, "
			"or prepare a replacement draft.",
		}
	if request.state == "REJECTED":
		return {
			"buyer": True,
			"text": "ilLumenate could not approve this request. Read their message, then delete this "
			"request to edit the fixture schedule and order again, or prepare a replacement draft.",
		}
	if not request.get("intake_json"):
		return {
			"buyer": True,
			"text": "Complete the PO, addresses and contact so ilLumenate can review this request.",
		}
	if request.state == "INFORMATION_NEEDED":
		return {"buyer": True, "text": "ilLumenate needs more information. Reply in the conversation below."}
	if not order.get("ill_confirmed_delivery_date"):
		return {
			"buyer": False,
			"text": "ilLumenate is reviewing your request and will confirm a delivery date.",
		}
	if not acknowledged:
		return {
			"buyer": True,
			"text": "Review the current prices, addresses and confirmed delivery date, then acknowledge this revision.",
		}
	return {"buyer": False, "text": "You acknowledged this revision. ilLumenate will approve the order next."}


def buyer_actions(order_names):
	"""The draft orders among ``order_names`` that are waiting on the buyer."""
	waiting = set()
	if not order_names:
		return waiting
	for intake in frappe.get_all(
		DOCTYPE, filters={"sales_order": ["in", list(order_names)]}, fields=["name", "sales_order"]
	):
		order = frappe.get_doc("Sales Order", intake.sales_order)
		if order.docstatus:
			continue
		request = frappe.get_doc(DOCTYPE, intake.name)
		if next_step(order, request, _acknowledged(request, order))["buyer"]:
			waiting.add(order.name)
	return waiting


def validate_order(order, method=None):
	"""Record who made a delivery promise, including native Desk edits.

	Promise rules and staff-role checks apply only to portal-governed orders;
	other schedule-linked orders just record who set the date.
	"""
	if not order.get("ill_fixture_schedule"):
		return
	governed = _portal_governed(order)
	old = order.get_doc_before_save()
	if governed and not old and order.get("amended_from"):
		_staff(order)
		# A cancelled order's offer acceptance and delivery promise belong to
		# that order. The amendment gets a fresh intake and buyer acknowledgment.
		order.ill_quote_offer = None
		order.ill_confirmed_delivery_date = None
	changed = not same(
		order.get("ill_confirmed_delivery_date"), old.get("ill_confirmed_delivery_date") if old else None
	)
	if changed:
		if governed:
			_staff(order)
			if order.docstatus == 1:
				frappe.throw("Use an approved order-change workflow to change a submitted delivery promise")
			if order.get("ill_confirmed_delivery_date") and frappe.utils.getdate(
				order.ill_confirmed_delivery_date
			) < frappe.utils.getdate(frappe.utils.nowdate()):
				frappe.throw("A new delivery promise cannot be in the past")
		order.ill_delivery_confirmed_by = frappe.session.user if order.ill_confirmed_delivery_date else None
		order.ill_delivery_confirmed_on = now() if order.ill_confirmed_delivery_date else None
		if governed and order.ill_confirmed_delivery_date:
			order.delivery_date = order.ill_confirmed_delivery_date
			for row in order.get("items") or []:
				row.delivery_date = order.ill_confirmed_delivery_date
	elif old:
		order.ill_delivery_confirmed_by = old.get("ill_delivery_confirmed_by")
		order.ill_delivery_confirmed_on = old.get("ill_delivery_confirmed_on")
	else:
		order.ill_delivery_confirmed_by = None
		order.ill_delivery_confirmed_on = None


STATE_LABELS = {
	"SUBMITTED": "Submitted by the buyer",
	"UNDER_REVIEW": "Under review",
	"INFORMATION_NEEDED": "Waiting on the buyer for information",
	"CHANGES_PROPOSED": "Changes proposed to the buyer",
	"APPROVED": "Approved",
	"REJECTED": "Rejected",
	"WITHDRAWN": "Withdrawn by the buyer",
}


@frappe.whitelist()
def desk_status(order_name):
	"""What a staff member needs to know about an order's portal request, for the Desk form.

	Says whether the buyer acknowledged the order as it stands now, what moved
	since they did, and whether the buyer withdrew the request.
	"""
	order = frappe.get_doc("Sales Order", order_name)
	order.check_permission("read")
	name = frappe.db.get_value(DOCTYPE, {"sales_order": order_name}, "name")
	if not name:
		return None
	request = frappe.get_doc(DOCTYPE, name)
	acknowledged = _acknowledged(request, order)
	last = (request.decisions or [None])[-1]
	return {
		"name": request.name,
		"state": request.state,
		"state_label": STATE_LABELS.get(request.state, request.state),
		"open": not order.docstatus and request.state not in ("APPROVED", "REJECTED", "WITHDRAWN"),
		"has_intake": bool(request.get("intake_json")),
		"confirmed_date": order.get("ill_confirmed_delivery_date"),
		"acknowledged": acknowledged,
		"acknowledged_by": request.acknowledged_by,
		"acknowledged_on": request.acknowledged_on,
		"changed": [] if acknowledged else _changed_since_acknowledgment(request, order),
		"last_action": last.action if last else None,
		"last_actor": last.actor if last else None,
		"last_on": last.recorded_on if last else None,
		"last_note": last.note if last else None,
		"open_changes": frappe.get_all(
			"ilL-Order-Change",
			filters={"sales_order": order_name, "state": ["not in", ("COMPLETED", "REJECTED")]},
			fields=["name", "request_type", "state"],
			order_by="creation asc",
		),
	}


def on_trash(order, method=None):
	"""Let staff delete a draft order whose portal request is closed.

	A withdrawn or rejected request keeps its history and conversation; only
	its links to the deleted draft are cleared, so Frappe's link check passes.
	An open request must be decided first, so the buyer is never left waiting
	on an order that no longer exists.
	"""
	if order.docstatus != 0:
		return
	request = frappe.db.get_value(DOCTYPE, {"sales_order": order.name}, ["name", "state"], as_dict=True)
	if not request:
		return
	if request.state not in ("WITHDRAWN", "REJECTED"):
		frappe.throw(
			f"The buyer's order request {request.name} is still open. Reject it with "
			"Review order request (the buyer is told why), or ask the buyer to withdraw it, "
			"before deleting this order."
		)
	frappe.db.set_value(DOCTYPE, request.name, "sales_order", None, update_modified=False)
	# Offers, drawing requests and the buyer's replacement request keep their
	# schedule links; only the link to the deleted draft goes.
	for doctype, field in (
		("ilL-Quote-Offer", "sales_order"),
		("ilL-Document-Request", "sales_order"),
		("ilL-Order-Change", "sales_order"),
		("ilL-Order-Change", "result_sales_order"),
	):
		for name in frappe.get_all(doctype, filters={field: order.name}, pluck="name"):
			frappe.db.set_value(doctype, name, field, None, update_modified=False)
	frappe.get_doc(DOCTYPE, request.name).add_comment(
		"Info", f"Draft Sales Order {order.name} was deleted after this request was {request.state.lower()}."
	)
