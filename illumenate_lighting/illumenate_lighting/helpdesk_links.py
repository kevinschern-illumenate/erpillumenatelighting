"""Link Helpdesk tickets (HD Ticket) to the project, fixture schedule and sales documents they concern.

The links live on the ticket because Helpdesk renders its saved replies and
notification emails against the ticket: ``{{ ill_quotation }}`` in a saved reply,
``{{ doc.ill_quotation }}`` in an HD Settings email. The linked documents list
their tickets under Connections and get a button to link more.

Helpdesk is optional. Nothing here runs or registers until the HD Ticket DocType
exists, and the fields are created on the first migrate after Helpdesk is installed.
"""

import re
from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

TICKET = "HD Ticket"

PROJECT = "ilL-Project"
SCHEDULE = "ilL-Project-Fixture-Schedule"

# Sales DocType -> the HD Ticket field that links to it, in sales-flow order.
SALES_FIELDS = {
	"Quotation": "ill_quotation",
	"Sales Order": "ill_sales_order",
	"Sales Invoice": "ill_sales_invoice",
}

# Every linked DocType -> its HD Ticket field, in the order they show on the ticket.
LINK_FIELDS = {
	PROJECT: "ill_project",
	SCHEDULE: "ill_fixture_schedule",
	**SALES_FIELDS,
}

LABELS = {PROJECT: "Project", SCHEDULE: "Fixture Schedule"}

# DocTypes ``ill_print_pdf_url`` will make a share link for: the sales documents above plus
# the shipping, purchasing and payment documents customer and supplier emails link to.
# Kept separate from LINK_FIELDS, which is only the HD Ticket link map.
PDF_DOCTYPES = (
	*SALES_FIELDS,
	"Delivery Note",
	"Packing Slip",
	"Purchase Order",
	"Request for Quotation",
	"Supplier Quotation",
	"Payment Entry",
)

# Fields the agent sidebar was seeded with before the setting recorded which ones.
_SEEDED_BEFORE_TRACKING = set(SALES_FIELDS.values())

TEMPLATE = "Default"


def helpdesk_installed() -> bool:
	return bool(frappe.db.exists("DocType", TICKET))


def ensure_fields():
	"""Create the ticket's links and stage fields when Helpdesk is installed (after_migrate).

	The stage fields (helpdesk_stage.py) have their own check, so sites that already have
	the links still get them, and existing tickets get their stage the first time.
	"""
	if not helpdesk_installed():
		return
	from illumenate_lighting.illumenate_lighting import helpdesk_stage

	meta = frappe.get_meta(TICKET)
	if not all(meta.has_field(f) for f in LINK_FIELDS.values()):
		fields = [
			{
				"fieldname": "ill_sales_documents_section",
				"fieldtype": "Section Break",
				"label": "Project & Sales Documents",
				"insert_after": "via_customer_portal",
				"collapsible": 0,
			}
		]
		previous = "ill_sales_documents_section"
		for doctype, fieldname in LINK_FIELDS.items():
			fields.append(
				{
					"fieldname": fieldname,
					"fieldtype": "Link",
					"options": doctype,
					"label": LABELS.get(doctype, doctype),
					"insert_after": previous,
					"search_index": 1,
					"in_standard_filter": 1,
				}
			)
			previous = fieldname
		create_custom_fields({TICKET: fields}, update=True)
	stage_fields_are_new = helpdesk_stage.ensure_fields()
	_add_to_agent_sidebar()
	if stage_fields_are_new:
		helpdesk_stage.backfill()


def _add_to_agent_sidebar():
	"""Show each link and the stage fields in the Helpdesk agent ticket sidebar, once per field.

	The Default ticket template is staff-maintained data, so only missing rows are
	added; a field an agent removed from the template is not re-added on later migrates
	because the setting below records which fields were seeded. Older sites stored "1"
	there, meaning the three sales-document fields.
	"""
	if not frappe.db.exists("HD Ticket Template", TEMPLATE):
		return
	seeded = _seeded_fields()
	to_seed = [f for f in sidebar_fields() if f not in seeded]
	if not to_seed:
		return
	template = frappe.get_doc("HD Ticket Template", TEMPLATE)
	present = {row.fieldname for row in template.get("fields") or []}
	missing = [f for f in to_seed if f not in present]
	for fieldname in missing:
		template.append("fields", {"fieldname": fieldname, "required": 0, "visible_to": "Agents"})
	if missing:
		template.flags.ignore_permissions = True
		template.save()
	frappe.db.set_default("ill_helpdesk_sidebar_seeded", ",".join(sorted(seeded | set(to_seed))))


def sidebar_fields() -> list[str]:
	"""Ticket fields agents see in the sidebar: the links, then Stage, Waiting On, Stage Detail, Stage Override."""
	from illumenate_lighting.illumenate_lighting.helpdesk_stage import SIDEBAR_FIELDS

	return [*LINK_FIELDS.values(), *SIDEBAR_FIELDS]


def _seeded_fields() -> set[str]:
	value = frappe.db.get_default("ill_helpdesk_sidebar_seeded") or ""
	if value == "1":
		return set(_SEEDED_BEFORE_TRACKING)
	return {f for f in value.split(",") if f}


# Document numbers our customer emails put in their subjects ("Order confirmed: ilL-SAL-ORD-Acme-00012").
# Names carry the customer name, so the match runs to the first five-digit counter, plus an
# amendment suffix; every candidate is checked against the database before it is used.
SUBJECT_PATTERNS = {
	"Sales Invoice": re.compile(r"(?:ilL-)?ACC-SINV-.*?-\d{5}(?:-\d+)?"),
	"Sales Order": re.compile(r"(?:ilL-)?SAL-ORD-.*?-\d{5}(?:-\d+)?"),
	"Quotation": re.compile(r"(?:ilL-)?SAL-QTN-.*?-\d{5}(?:-\d+)?"),
}


def link_from_subject(doc):
	"""A new ticket with no sales links takes them from document numbers in its subject.

	Customers reply to our emails, and Helpdesk turns the reply into a ticket whose subject
	still names the quote, order or invoice; linking it gives saved replies their context.
	"""
	if any(doc.get(field) for field in SALES_FIELDS.values()):
		return
	subject = doc.get("subject") or ""
	for doctype, pattern in SUBJECT_PATTERNS.items():
		for match in pattern.finditer(subject):
			found = _existing_name(doctype, match.group(0))
			if found:
				doc.set(SALES_FIELDS[doctype], found)
				break


def _existing_name(doctype, candidate):
	candidate = candidate.strip()
	options = [candidate]
	base = re.sub(r"(-\d{5})-\d+$", r"\1", candidate)
	if base != candidate:
		options.append(base)
	for name in options:
		if frappe.db.exists(doctype, name):
			return name
	return None


def fill_upstream(doc, method=None):
	"""HD Ticket validate: fill empty links from the documents already linked.

	A ticket linked to an invoice usually concerns that invoice's order and quote too,
	and the order or quote's fixture schedule and project, so templates can quote them
	all. Fields already set are never changed. A new ticket with no links first takes
	them from document numbers in its subject (a customer replying to our email).
	"""
	if doc.is_new():
		link_from_subject(doc)
	if doc.get("ill_sales_invoice") and not doc.get("ill_sales_order"):
		doc.ill_sales_order = _first_value(
			"Sales Invoice Item",
			{"parent": doc.ill_sales_invoice, "sales_order": ["is", "set"]},
			"sales_order",
		)
	if doc.get("ill_sales_order") and not doc.get("ill_quotation"):
		doc.ill_quotation = _first_value(
			"Sales Order Item",
			{"parent": doc.ill_sales_order, "prevdoc_docname": ["is", "set"]},
			"prevdoc_docname",
		)
	if not doc.get("ill_fixture_schedule"):
		for doctype, fieldname in (("Sales Order", "ill_sales_order"), ("Quotation", "ill_quotation")):
			if doc.get(fieldname):
				schedule = frappe.db.get_value(doctype, doc.get(fieldname), "ill_fixture_schedule")
				if schedule:
					doc.ill_fixture_schedule = schedule
					break
	if doc.get("ill_fixture_schedule") and not doc.get("ill_project"):
		doc.ill_project = frappe.db.get_value(SCHEDULE, doc.ill_fixture_schedule, "ill_project")


def _first_value(doctype, filters, field):
	rows = frappe.get_all(doctype, filters=filters, pluck=field, order_by="idx asc", limit=1)
	return rows[0] if rows else None


def _dashboard(doctype):
	"""override_doctype_dashboards: list linked tickets under Connections when Helpdesk is installed."""

	def override(data):
		if not helpdesk_installed():
			return data
		data = data or {}
		data.setdefault("non_standard_fieldnames", {})[TICKET] = LINK_FIELDS[doctype]
		transactions = data.setdefault("transactions", [])
		group = next((t for t in transactions if t.get("label") == _("Support")), None)
		if group is None:
			group = {"label": _("Support"), "items": []}
			transactions.append(group)
		if TICKET not in group["items"]:
			group["items"].append(TICKET)
		return data

	return override


quotation_dashboard = _dashboard("Quotation")
sales_order_dashboard = _dashboard("Sales Order")
sales_invoice_dashboard = _dashboard("Sales Invoice")
project_dashboard = _dashboard(PROJECT)
fixture_schedule_dashboard = _dashboard(SCHEDULE)


@frappe.whitelist()
def link_tickets(doctype: str, name: str, tickets: list[str] | str):
	"""Point each ticket's link for ``doctype`` at ``name`` (the form's Link Helpdesk Tickets button)."""
	if doctype not in LINK_FIELDS:
		frappe.throw(
			_(
				"Tickets can only be linked to a Project, Fixture Schedule, Quotation, Sales Order or Sales Invoice."
			)
		)
	if not helpdesk_installed():
		frappe.throw(_("Helpdesk is not installed on this site."))
	frappe.get_doc(doctype, name).check_permission("read")
	if isinstance(tickets, str):
		tickets = frappe.parse_json(tickets)
	fieldname = LINK_FIELDS[doctype]
	linked = []
	for ticket_name in tickets or []:
		ticket = frappe.get_doc(TICKET, ticket_name)
		ticket.check_permission("write")
		if ticket.get(fieldname) != name:
			ticket.set(fieldname, name)
			ticket.save()
		linked.append(ticket.name)
	return linked


def ill_print_pdf_url(doctype, name, print_format=None, letterhead=None) -> str:
	"""Jinja: a link anyone with the email can open to download the document as a PDF.

	For Helpdesk saved replies and email templates, e.g.
	``<a href="{{ ill_print_pdf_url('Quotation', ill_quotation) }}">``. The link carries a
	Document Share Key, which expires after System Settings' "Document Share Key Expiry"
	(90 days by default; 30 on the live site). Returns "" when the field is empty, the
	DocType is not in PDF_DOCTYPES, the document is cancelled, or the person rendering the
	template cannot read it, so a blank link never leaks a record.
	"""
	if not name or doctype not in PDF_DOCTYPES:
		return ""
	if not frappe.db.exists(doctype, name) or not frappe.has_permission(doctype, "read", name):
		return ""
	doc = frappe.get_doc(doctype, name)
	if doc.docstatus == 2:
		return ""
	params = {"doctype": doctype, "name": name, "key": doc.get_document_share_key()}
	if print_format:
		params["format"] = print_format
	if letterhead:
		params["letterhead"] = letterhead
	return frappe.utils.get_url("/api/method/frappe.utils.print_format.download_pdf?" + urlencode(params))


def after_migrate():
	# A Helpdesk upgrade or a template problem must not fail the whole migrate.
	# No savepoint: adding a column is DDL, which commits on MariaDB.
	try:
		ensure_fields()
	except Exception:
		frappe.log_error(title="Helpdesk ticket links", message=frappe.get_traceback())
