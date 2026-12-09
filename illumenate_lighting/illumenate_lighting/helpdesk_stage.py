# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Stage on Helpdesk tickets (HD Ticket): the stage of the Sales Order or Quotation it concerns.

The ticket uses the same stages, Waiting On values and colours as Quotations and Sales
Orders (api/order_stage.py). First match wins:

1. Stage Override on the ticket: any stage, kept until it is cleared. Stage Detail says
   what it hides ("Override · Sales Order is In-Prod").
2. The ticket's Sales Order. A ticket with only a Quotation follows the newest Sales Order
   made from that quote that is not cancelled, without the link being written to the ticket.
3. The ticket's Quotation.
4. Nothing linked: no stage.

The ticket copies the stage the order or quote already stores, so it never works anything
out on its own. It is set when the ticket is saved, when the linked order or quote changes
stage (``propagate``), and by the order-stage sweep every 15 minutes (``refresh_tickets``),
which catches stage changes the sweep wrote without running document hooks.

Helpdesk is optional: nothing here runs until the HD Ticket DocType and these fields exist.
"""

import frappe

from illumenate_lighting.illumenate_lighting.api import order_stage

TICKET = "HD Ticket"

STAGE = order_stage.STAGE
WAITING = order_stage.WAITING
NOTE = order_stage.NOTE
OVERRIDE = order_stage.OVERRIDE
SOURCE = "ill_stage_source"
WRITTEN = (STAGE, WAITING, NOTE, SOURCE)

QUOTATION_FIELD = "ill_quotation"
SALES_ORDER_FIELD = "ill_sales_order"
# Linked DocType -> the ticket field that links to it, in the order they win.
FOLLOWS = (("Sales Order", SALES_ORDER_FIELD), ("Quotation", QUOTATION_FIELD))
LINK_FIELD = dict(FOLLOWS)

# The fields an agent sees in the Helpdesk ticket sidebar (helpdesk_links seeds them once).
SIDEBAR_FIELDS = (STAGE, WAITING, NOTE, OVERRIDE)

JOB_PREFIX = "ill-ticket-stage-"


def _ticket_stages():
	"""Quotation stages, then Sales Order stages; a stage both have (Cancelled) keeps the order's place."""
	order = order_stage.STAGES["Sales Order"]
	in_order = {s for s, _w, _c in order}
	return tuple(row for row in order_stage.STAGES["Quotation"] if row[0] not in in_order) + tuple(order)


# (stage, waiting on, list indicator colour) for tickets.
TICKET_STAGES = _ticket_stages()
STAGE_NAMES = tuple(s for s, _w, _c in TICKET_STAGES)
WAITING_ON = {s: w for s, w, _c in TICKET_STAGES}


# ---------------------------------------------------------------------------
# Pure rules (no database)
# ---------------------------------------------------------------------------


def _values(stage="", waiting="", note="", source=""):
	return {STAGE: stage or "", WAITING: waiting or "", NOTE: note or "", SOURCE: source or ""}


def ticket_stage(ticket, order=None, quote=None):
	"""Stage fields for one ticket.

	``order`` and ``quote`` are the Sales Order and Quotation it follows, as rows with
	``name`` and the stage fields, or None. A document with no stored stage yet is skipped.
	"""
	followed = None
	for doctype, row in (("Sales Order", order), ("Quotation", quote)):
		if row and row.get(STAGE):
			followed = (doctype, row)
			break

	override = ticket.get(OVERRIDE) or ""
	if override:
		hidden = f"{followed[0]} is {followed[1].get(STAGE)}" if followed else ""
		return _values(
			override,
			WAITING_ON.get(override, ""),
			" · ".join(n for n in ("Override", hidden) if n),
			"Override",
		)
	if followed:
		doctype, row = followed
		return _values(row.get(STAGE), row.get(WAITING), row.get(NOTE), f"{doctype} {row.get('name')}")
	return _values()


def changed(row, values):
	return any((row.get(f) or "") != (values.get(f) or "") for f in WRITTEN)


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------


def helpdesk_installed() -> bool:
	return bool(frappe.db.exists("DocType", TICKET))


def _helpdesk_app() -> bool:
	"""Cheap check for the save path of every Quotation and Sales Order (installed apps are cached)."""
	try:
		return "helpdesk" in frappe.get_installed_apps()
	except Exception:
		return False


def ready() -> bool:
	"""Helpdesk is installed and the ticket has the stage fields."""
	try:
		return helpdesk_installed() and frappe.get_meta(TICKET).has_field(STAGE)
	except Exception:
		return False


def _stage_rows(doctype, names):
	names = sorted(n for n in names if n)
	if not names or not order_stage._ready(doctype):
		return {}
	return {
		r.name: r
		for r in frappe.get_all(
			doctype,
			filters={"name": ["in", names]},
			fields=["name", STAGE, WAITING, NOTE],
			limit_page_length=0,
		)
	}


def orders_from_quotes(quotes):
	"""{quotation: the newest Sales Order made from it that is not cancelled}."""
	quotes = sorted(q for q in quotes if q)
	if not quotes:
		return {}
	found = {}
	for row in frappe.get_all(
		"Sales Order Item",
		filters={"prevdoc_docname": ["in", quotes], "docstatus": ["<", 2]},
		fields=["parent", "prevdoc_docname"],
		order_by="creation desc",
		limit_page_length=0,
	):
		found.setdefault(row.prevdoc_docname, row.parent)
	return found


def resolve(tickets):
	"""Stage fields for each ticket row, in order, with a fixed number of queries."""
	tickets = list(tickets)
	unordered = {
		t.get(QUOTATION_FIELD) for t in tickets if t.get(QUOTATION_FIELD) and not t.get(SALES_ORDER_FIELD)
	}
	derived = orders_from_quotes(unordered)
	orders = _stage_rows("Sales Order", {t.get(SALES_ORDER_FIELD) for t in tickets} | set(derived.values()))
	quotes = _stage_rows("Quotation", {t.get(QUOTATION_FIELD) for t in tickets})
	results = []
	for t in tickets:
		quote = t.get(QUOTATION_FIELD)
		order = t.get(SALES_ORDER_FIELD) or derived.get(quote)
		results.append(ticket_stage(t, orders.get(order), quotes.get(quote)))
	return results


def _allowed(values):
	"""False when a stage is not yet among the field's options (code deployed ahead of migrate).

	Frappe refuses to save a Select value outside its options, and a ticket must always save.
	"""
	field = frappe.get_meta(TICKET).get_field(STAGE)
	options = set((field.options or "").split("\n")) if field else set()
	return (values.get(STAGE) or "") in options | {""}


TICKET_FIELDS = ["name", QUOTATION_FIELD, SALES_ORDER_FIELD, OVERRIDE, *WRITTEN]


def refresh_tickets(names=None):
	"""Set Stage on tickets whose stage changed: those in ``names``, else every ticket that has one.

	Writes skip ``modified`` and document hooks, so Helpdesk's ordering, last-activity times
	and SLA are untouched and the timeline gets no entry for a stage the ticket only follows.
	"""
	if not ready():
		return 0
	rows = {}
	if names is not None:
		names = sorted(set(names))
		if not names:
			return 0
		filter_sets = ({"name": ["in", names]},)
	else:
		filter_sets = (
			{QUOTATION_FIELD: ["is", "set"]},
			{SALES_ORDER_FIELD: ["is", "set"]},
			{OVERRIDE: ["is", "set"]},
			# A ticket that lost its links: clear the stage it no longer follows.
			{STAGE: ["is", "set"]},
		)
	for filters in filter_sets:
		for row in frappe.get_all(TICKET, filters=filters, fields=TICKET_FIELDS, limit_page_length=0):
			rows[row.name] = row
	rows = list(rows.values())
	updated = 0
	for row, values in zip(rows, resolve(rows), strict=True):
		if changed(row, values):
			frappe.db.set_value(TICKET, row.name, values, update_modified=False)
			updated += 1
	return updated


# ---------------------------------------------------------------------------
# Document events
# ---------------------------------------------------------------------------


def on_validate(doc, method=None):
	"""HD Ticket validate, after helpdesk_links.fill_upstream: follow the linked order or quote."""
	if not frappe.get_meta(TICKET).has_field(STAGE):
		return
	values = resolve([doc])[0]
	if not _allowed(values):
		return
	for field, value in values.items():
		doc.set(field, value)


def affected_tickets(doc):
	"""Tickets whose stage follows this Quotation or Sales Order."""
	field = LINK_FIELD.get(doc.doctype)
	if not field or not doc.get("name"):
		return []
	names = set(frappe.get_all(TICKET, filters={field: doc.name}, pluck="name", limit_page_length=0))
	if doc.doctype == "Sales Order":
		# A new order from a quote takes over the quote's tickets that have no order linked.
		quotes = sorted(
			{row.get("prevdoc_docname") for row in doc.get("items") or [] if row.get("prevdoc_docname")}
		)
		if quotes:
			names.update(
				frappe.get_all(
					TICKET,
					filters={QUOTATION_FIELD: ["in", quotes], SALES_ORDER_FIELD: ["is", "not set"]},
					pluck="name",
					limit_page_length=0,
				)
			)
	return sorted(names)


def propagate(doc, method=None):
	"""Quotation / Sales Order on_change: tickets follow a stage change once this save commits.

	Runs last on every save, submit and cancel. Saves that leave the stage alone queue nothing.
	"""
	if not _helpdesk_app():
		return
	if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_import:
		return
	before = doc.get_doc_before_save()
	if before is not None and not any(
		(before.get(f) or "") != (doc.get(f) or "") for f in (STAGE, WAITING, NOTE)
	):
		# A new order is always checked: it can take over its quote's tickets.
		return
	if not ready():
		return
	names = affected_tickets(doc)
	if not names:
		return
	frappe.enqueue(
		f"{__name__}.refresh_tickets",
		queue="short",
		job_id=f"{JOB_PREFIX}{doc.doctype}-{doc.name}",
		deduplicate=True,
		enqueue_after_commit=True,
		names=names,
	)


# ---------------------------------------------------------------------------
# Fields (created by helpdesk_links.ensure_fields after every migrate)
# ---------------------------------------------------------------------------


def field_definitions():
	stages = "\n" + "\n".join(STAGE_NAMES)
	return [
		{
			"fieldname": "ill_stage_section",
			"fieldtype": "Section Break",
			"label": "Stage",
			"insert_after": "ill_sales_invoice",
			"collapsible": 0,
		},
		{
			"fieldname": STAGE,
			"fieldtype": "Select",
			"label": "Stage",
			"options": stages,
			"insert_after": "ill_stage_section",
			"read_only": 1,
			"no_copy": 1,
			"in_list_view": 1,
			"in_standard_filter": 1,
			"search_index": 1,
			"description": "Follows the linked Sales Order, else the linked Quotation. Set Stage Override to change it.",
		},
		{
			"fieldname": WAITING,
			"fieldtype": "Select",
			"label": "Waiting On",
			"options": "\n".join(order_stage.WAITING_OPTIONS),
			"insert_after": STAGE,
			"read_only": 1,
			"no_copy": 1,
			"in_standard_filter": 1,
		},
		{
			"fieldname": NOTE,
			"fieldtype": "Data",
			"label": "Stage Detail",
			"insert_after": WAITING,
			"read_only": 1,
			"no_copy": 1,
		},
		{
			"fieldname": "ill_stage_column",
			"fieldtype": "Column Break",
			"insert_after": NOTE,
		},
		{
			"fieldname": OVERRIDE,
			"fieldtype": "Select",
			"label": "Stage Override",
			"options": stages,
			"insert_after": "ill_stage_column",
			"no_copy": 1,
			"description": "Leave blank to follow the Sales Order or Quotation. Wins until cleared.",
		},
		{
			"fieldname": SOURCE,
			"fieldtype": "Data",
			"label": "Stage Follows",
			"insert_after": OVERRIDE,
			"read_only": 1,
			"no_copy": 1,
		},
	]


def ensure_fields():
	"""Create the ticket's stage fields, or bring their options up to date. True when any were new.

	Runs after every migrate, so a stage added in api/order_stage.py reaches tickets without
	a patch. Nothing is written when the fields already match.
	"""
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	meta = frappe.get_meta(TICKET)
	wanted = field_definitions()
	missing = [f["fieldname"] for f in wanted if not meta.has_field(f["fieldname"])]
	stale = [
		f["fieldname"]
		for f in wanted
		if f["fieldtype"] == "Select"
		and meta.has_field(f["fieldname"])
		and (meta.get_field(f["fieldname"]).options or "") != f["options"]
	]
	if missing or stale:
		create_custom_fields({TICKET: wanted}, update=True)
	return bool(missing)


def backfill():
	"""Stage on every existing ticket, once its fields are new (never fails a migrate)."""
	try:
		return refresh_tickets()
	except Exception:
		frappe.log_error(title="Helpdesk ticket stage backfill failed", message=frappe.get_traceback())
		return None
