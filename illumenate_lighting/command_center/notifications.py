"""The Command Center bell: the person's ERPNext notifications (Notification Log).

Mentions, assignments, shares and alerts already land in Notification Log for the desk's own bell.
This reads the same rows so people see them without leaving the Command Center, and marks them read
the same way the desk does (the ``read`` flag on the person's own rows only).
"""

import re

import frappe
from frappe.utils import cint

LOG = "Notification Log"
LIMIT = 20


def _text(value):
	return " ".join(re.sub(r"<[^>]+>", " ", str(value or "")).split())


def shape(row):
	dt, name = row.get("document_type"), row.get("document_name")
	if dt == "Sales Order" and name:
		href = f"#so-{name}"
	elif dt and name:
		href = "/app/{}/{}".format(dt.lower().replace(" ", "-"), name)
	else:
		href = "/app/notification-log/" + str(row.get("name"))
	return {
		"name": row.get("name"),
		"subject": _text(row.get("subject"))[:240] or (f"{dt} {name}" if dt else "Notification"),
		"type": row.get("type") or "",
		"from_user": row.get("from_user") or "",
		"dt": dt or "",
		"doc": name or "",
		"href": href,
		"read": cint(row.get("read")),
		"at": str(row.get("creation") or ""),
	}


@frappe.whitelist()
def get():
	user = frappe.session.user
	if user == "Guest":
		frappe.throw("Log in first", frappe.PermissionError)
	rows = frappe.get_all(
		LOG,
		filters={"for_user": user},
		fields=["name", "subject", "type", "from_user", "document_type", "document_name", "read", "creation"],
		order_by="creation desc",
		limit_page_length=LIMIT,
	)
	unread = frappe.db.count(LOG, {"for_user": user, "read": 0})
	return {"unread": cint(unread), "items": [shape(r) for r in rows]}


@frappe.whitelist(methods=["POST"])
def mark_read(name=None):
	"""Mark one notification read, or all of the person's when no name is given."""
	user = frappe.session.user
	if user == "Guest":
		frappe.throw("Log in first", frappe.PermissionError)
	filters = {"for_user": user, "read": 0}
	if name:
		filters["name"] = name
	names = frappe.get_all(LOG, filters=filters, pluck="name")
	for n in names:
		frappe.db.set_value(LOG, n, "read", 1, update_modified=False)
	return {"marked": len(names)}
