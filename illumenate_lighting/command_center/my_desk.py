"""My Desk: every staff member's home page in the Command Center (#desk).

One list of what is on the person's plate, built from records they can read (``frappe.get_list`` is
permission-aware), in lanes chosen by their roles:

    To-dos        open ToDos allocated to them
    Tickets       help desk tickets assigned to them (Helpdesk installed only)
    Sales         their open quotations older than 3 days; open orders past delivery (sales roles)
    Design        drawing requests and quote requests assigned to them
    Purchasing    POs not sent to the vendor, POs past ETA, draft purchase MRs (purchase roles)
    Manufacturing draft work orders, work orders ready to pick, orders past estimated ship (mfg/stock roles)
    Accounts      overdue sales invoices and bills (accounts roles)

Plus the person's marks (ilL-Desk-Item-State): Done hides a record until it changes, Snooze hides it
until a date, Waiting moves it to "Waiting on others" until its follow-up date. Done on a ToDo closes it.

Kevin's private desk (/kd/<slug>, Gmail, schedule and hats) is separate and unchanged.

Every item has one shape: {id, dt, name, title, party, date, amount, status, flag, area, url, modified}.
"""

import html
import json
import re

import frappe
from frappe.utils import cint, flt, getdate, nowdate

from illumenate_lighting.command_center.my_desk_rules import AREAS, apply_states, flag, parse_quick_add, rank


def add_days(date, days):
	return frappe.utils.add_days(date, days)

STATE = "ilL-Desk-Item-State"
CACHE_TTL = 120
LIMIT = 25
OPEN_SO = ["To Deliver and Bill", "To Deliver"]
OPEN_PO = ["To Receive and Bill", "To Receive"]
DR_OPEN = ["Draft", "Submitted", "In Progress", "Waiting on Customer"]
QR_OPEN = ["REQUESTED", "UNDER_REVIEW", "INFORMATION_NEEDED"]
SALES = ("Sales User", "Sales Manager", "Command Center Editor")
PURCHASE = ("Purchase User", "Purchase Manager")
MFG = ("Manufacturing User", "Manufacturing Manager", "Stock User", "Stock Manager")
ACCOUNTS = ("Accounts User", "Accounts Manager")
FINANCE = ("Command Center Finance", "Accounts Manager", "Accounts User")
FIRST_P = re.compile(r"<p[^>]*>(.*?)</p>", re.S | re.I)
TAGS = re.compile(r"<[^>]+>")
TAG_LINE = re.compile(r"\[(ad-hoc|email|review|cleanup|meeting|desk)\] Owners:.*$", re.S)


def _key(user):
	return f"ill_cc_my_desk:{user}"


def _roles(user):
	roles = set(frappe.get_roles(user))
	return roles, "System Manager" in roles


def _has(roles, admin, group):
	return admin or bool(roles.intersection(group))


def _exists(dt):
	try:
		return bool(frappe.db.exists("DocType", dt))
	except Exception:
		return False


def _fields(dt, wanted):
	"""Only the fields this site has (live-only custom fields may be missing)."""
	meta = frappe.get_meta(dt)
	return [f for f in wanted if f in ("name", "modified", "owner", "docstatus") or meta.has_field(f)]


def _rows(dt, fields, filters, order_by="modified desc", limit=LIMIT):
	if not _exists(dt):
		return []
	have = _fields(dt, fields)
	for f in filters:
		if f not in ("name", "docstatus", "owner", "modified", "_assign") and f not in have:
			if not frappe.get_meta(dt).has_field(f):
				return []  # a filter on a field this site lacks: skip the lane, never widen it
	try:
		return frappe.get_list(dt, fields=have, filters=filters, order_by=order_by, limit_page_length=limit)
	except Exception:
		return []  # no read permission or a site difference: the lane is simply empty


def _url(dt, name):
	from urllib.parse import quote

	if dt == "HD Ticket":
		return "/helpdesk/tickets/" + quote(str(name), safe="")
	return f"/app/{dt.lower().replace(' ', '-')}/{quote(str(name), safe='')}"


def _item(area, dt, row, title, *, party=None, date=None, amount=None, today=None, why=None):
	return {
		"id": f"{dt}:{row['name']}",
		"dt": dt,
		"name": row["name"],
		"title": title,
		"party": party,
		"date": str(date)[:10] if date else None,
		"amount": flt(amount) if amount not in (None, "") else None,
		"status": row.get("status"),
		"flag": flag(date, today) if today else None,
		"area": area,
		"why": why,
		"url": _url(dt, row["name"]),
		"modified": str(row.get("modified") or ""),
	}


def todo_title(description):
	raw = description or ""
	m = FIRST_P.search(raw)
	text = TAGS.sub(" ", m.group(1) if m else TAG_LINE.sub("", raw))
	return " ".join(html.unescape(text).split())[:200] or "(no description)"


def collect(user, roles, admin, today):
	"""Every lane's items for this person (before their Done/Snooze/Waiting marks)."""
	items = []
	t = today.isoformat()
	for r in _rows(
		"ToDo",
		["name", "description", "date", "priority", "reference_type", "reference_name", "modified"],
		{"allocated_to": user, "status": "Open"},
		order_by="date asc",
		limit=60,
	):
		it = _item("To-dos", "ToDo", r, todo_title(r.get("description")), date=r.get("date"), today=today)
		it["priority"] = r.get("priority")
		if r.get("reference_type") and r.get("reference_name"):
			it["ref"] = {"dt": r["reference_type"], "name": r["reference_name"], "url": _url(r["reference_type"], r["reference_name"])}
		items.append(it)
	for r in _rows(
		"HD Ticket",
		["name", "subject", "status", "opening_date", "customer", "modified"],
		{"_assign": ["like", f"%{user}%"], "status": ["in", ["Open", "Replied", "Paused"]]},
	):
		why = "Customer wrote last" if r.get("status") == "Open" else None
		items.append(_item("Tickets", "HD Ticket", r, r.get("subject") or r["name"], party=r.get("customer"), date=r.get("opening_date"), why=why))
	for r in _rows(
		"ilL-Document-Request",
		["name", "request_type", "status", "requester_customer", "sla_deadline", "modified"],
		{"assigned_to": user, "status": ["in", DR_OPEN]},
	):
		items.append(_item("Design", "ilL-Document-Request", r, r.get("request_type") or "Drawing request", party=r.get("requester_customer"), date=r.get("sla_deadline"), today=today))
	for r in _rows(
		"ilL-Quote-Request",
		["name", "schedule", "customer", "state", "due_date", "creation", "modified"],
		{"assigned_to": user, "state": ["in", QR_OPEN]},
	):
		items.append(_item("Design", "ilL-Quote-Request", r, "Quote request " + (r.get("schedule") or r["name"]), party=r.get("customer"), date=r.get("due_date"), today=today))
	if _has(roles, admin, SALES):
		for r in _rows(
			"Quotation",
			["name", "party_name", "status", "transaction_date", "grand_total", "modified"],
			{"owner": user, "docstatus": 1, "status": "Open", "transaction_date": ["<", add_days(t, -3)]},
		):
			items.append(_item("Sales", "Quotation", r, f"Follow up quote {r['name']}", party=r.get("party_name"), date=r.get("transaction_date"), amount=r.get("grand_total"), why="Open more than 3 days"))
		for r in _rows(
			"Sales Order",
			["name", "customer", "status", "delivery_date", "grand_total", "modified"],
			{"docstatus": 1, "status": ["in", OPEN_SO], "delivery_date": ["<", t]},
			order_by="delivery_date asc",
			limit=15,
		):
			items.append(_item("Sales", "Sales Order", r, f"Past delivery date: {r['name']}", party=r.get("customer"), date=r.get("delivery_date"), amount=r.get("grand_total"), today=today))
	if _has(roles, admin, PURCHASE):
		for r in _rows(
			"Purchase Order",
			["name", "supplier", "status", "transaction_date", "grand_total", "ill_vendor_status", "modified"],
			{"docstatus": 1, "ill_vendor_status": "Not sent", "status": ["in", OPEN_PO]},
		):
			items.append(_item("Purchasing", "Purchase Order", r, f"Send {r['name']} to the vendor", party=r.get("supplier"), date=r.get("transaction_date"), amount=r.get("grand_total"), why="Not sent"))
		for r in _rows(
			"Purchase Order",
			["name", "supplier", "status", "ill_eta", "grand_total", "modified"],
			{"docstatus": 1, "status": ["in", OPEN_PO], "ill_eta": ["<", t]},
			order_by="ill_eta asc",
		):
			items.append(_item("Purchasing", "Purchase Order", r, f"{r['name']} is past its ETA", party=r.get("supplier"), date=r.get("ill_eta"), amount=r.get("grand_total"), today=today))
		for r in _rows(
			"Material Request",
			["name", "status", "schedule_date", "modified"],
			{"docstatus": 0, "material_request_type": "Purchase"},
		):
			items.append(_item("Purchasing", "Material Request", r, f"Draft request {r['name']}", date=r.get("schedule_date"), today=today))
	if _has(roles, admin, MFG):
		for r in _rows(
			"Work Order",
			["name", "production_item", "item_name", "sales_order", "planned_start_date", "modified"],
			{"docstatus": 0},
		):
			items.append(_item("Manufacturing", "Work Order", r, f"Submit draft {r['name']}", party=r.get("item_name") or r.get("production_item"), date=r.get("planned_start_date"), why="Draft work orders reserve nothing"))
		for r in _rows(
			"Work Order",
			["name", "production_item", "item_name", "sales_order", "planned_start_date", "status", "modified"],
			{"docstatus": 1, "status": "Not Started"},
			order_by="planned_start_date asc",
		):
			items.append(_item("Manufacturing", "Work Order", r, f"Pick materials for {r['name']}", party=r.get("item_name") or r.get("production_item"), date=r.get("planned_start_date"), today=today))
		for r in _rows(
			"Sales Order",
			["name", "customer", "status", "ill_estimated_ship_date", "grand_total", "modified"],
			{"docstatus": 1, "status": ["in", OPEN_SO], "ill_estimated_ship_date": ["<", t]},
			order_by="ill_estimated_ship_date asc",
			limit=15,
		):
			items.append(_item("Manufacturing", "Sales Order", r, f"Past ship date: {r['name']}", party=r.get("customer"), date=r.get("ill_estimated_ship_date"), today=today))
	if _has(roles, admin, ACCOUNTS):
		for dt, party in (("Sales Invoice", "customer"), ("Purchase Invoice", "supplier")):
			for r in _rows(
				dt,
				["name", party, "status", "due_date", "outstanding_amount", "modified"],
				{"docstatus": 1, "status": "Overdue"},
				order_by="due_date asc",
				limit=15,
			):
				label = "Collect" if dt == "Sales Invoice" else "Pay"
				items.append(_item("Accounts", dt, r, f"{label} {r['name']}", party=r.get(party), date=r.get("due_date"), amount=r.get("outstanding_amount"), today=today))
	# one row per record: the first lane that found it wins (a past-ship order in Sales and Manufacturing)
	seen, out = set(), []
	for it in items:
		if it["id"] in seen:
			continue
		seen.add(it["id"])
		out.append(it)
	return out


def _states(user):
	try:
		rows = frappe.get_all(
			STATE,
			filters={"user": user},
			fields=["name", "item_id", "state", "until", "seen_modified", "waiting_on", "note"],
			limit_page_length=1000,
		)
	except Exception:
		return {}
	return {r["item_id"]: r for r in rows}


def brief(user, roles, admin, visible, today):
	"""The pinned daily brief: counts from the person's own list, plus yesterday's shipments for finance roles."""
	out = {
		"late": sum(1 for i in visible if i.get("flag") == "late"),
		"today": sum(1 for i in visible if i.get("flag") == "today"),
		"follow_up": sum(1 for i in visible if i.get("flag") == "follow up"),
		"open": len(visible),
		"tickets": sum(1 for i in visible if i["area"] == "Tickets"),
		"shipped": None,
	}
	if _has(roles, admin, FINANCE):
		day = add_days(today.isoformat(), -3 if today.weekday() == 0 else -1)
		try:
			rows = frappe.get_list(
				"Delivery Note",
				fields=["name", "base_grand_total"],
				filters={"docstatus": 1, "posting_date": day, "is_return": 0},
				limit_page_length=500,
			)
			out["shipped"] = {"date": str(day), "count": len(rows), "amount": sum(flt(r.get("base_grand_total")) for r in rows)}
		except Exception:
			pass
	return out


@frappe.whitelist()
def get(refresh=0):
	user = frappe.session.user
	if user == "Guest":
		raise frappe.PermissionError
	if not cint(refresh):
		hit = frappe.cache().get_value(_key(user))
		if hit:
			return dict(hit, cached=True)
	roles, admin = _roles(user)
	today = getdate(nowdate())
	visible, waiting = apply_states(collect(user, roles, admin, today), _states(user), today)
	visible = rank(visible)
	first = (frappe.db.get_value("User", user, "first_name") or "").strip()
	out = {
		"user": user,
		"first_name": first,
		"today": today.isoformat(),
		"areas": [a for a in AREAS if any(i["area"] == a for i in visible)],
		"items": visible,
		"waiting": sorted(waiting, key=lambda w: w.get("follow_up") or "9999"),
		"brief": brief(user, roles, admin, visible, today),
		"built_at": frappe.utils.now(),
	}
	frappe.cache().set_value(_key(user), out, expires_in_sec=CACHE_TTL)
	return out


def _clear(user):
	frappe.cache().delete_value(_key(user))


@frappe.whitelist(methods=["POST"])
def set_state(item_id, state, until=None, waiting_on=None, note=None, modified=None):
	"""state: done | snooze | wait | clear. Done on a ToDo closes the ToDo (it must be theirs)."""
	user = frappe.session.user
	if user == "Guest":
		raise frappe.PermissionError
	state = str(state or "").lower()
	if state not in ("done", "snooze", "wait", "clear"):
		frappe.throw("Unknown state")
	dt, _, name = str(item_id or "").partition(":")
	if not (dt and name):
		frappe.throw("Unknown item")
	if state == "done" and dt == "ToDo":
		todo = frappe.get_doc("ToDo", name)
		if todo.allocated_to != user:
			todo.check_permission("write")
		todo.status = "Closed"
		todo.save()
		_clear(user)
		return {"closed": name}
	if not frappe.has_permission(dt, "read", name):
		raise frappe.PermissionError
	existing = frappe.db.get_value(STATE, {"user": user, "item_id": item_id}, "name")
	if state == "clear":
		if existing:
			frappe.delete_doc(STATE, existing, ignore_permissions=True)
		_clear(user)
		return {"cleared": item_id}
	if state in ("snooze", "wait") and not until:
		until = add_days(nowdate(), 1 if state == "snooze" else 3)
	values = {
		"user": user,
		"item_id": item_id,
		"state": {"done": "Done", "snooze": "Snoozed", "wait": "Waiting"}[state],
		"until": None if state == "done" else str(getdate(until)),
		"reference_doctype": dt,
		"reference_name": name,
		"seen_modified": str(modified or frappe.db.get_value(dt, name, "modified") or "") if state == "done" else None,
		"waiting_on": (waiting_on or "")[:140] if state == "wait" else None,
		"note": (note or "")[:1000] if state == "wait" else None,
	}
	if existing:
		doc = frappe.get_doc(STATE, existing)
		doc.update(values)
		doc.save(ignore_permissions=True)
	else:
		frappe.get_doc(dict(values, doctype=STATE)).insert(ignore_permissions=True)
	_clear(user)
	return {"item_id": item_id, "state": values["state"], "until": values["until"]}


def _find_record(dt, fragment):
	if not _exists(dt):
		return None
	try:
		rows = frappe.get_list(dt, filters={"name": ["like", f"%{fragment}"]}, fields=["name"], limit_page_length=2, order_by="modified desc")
	except Exception:
		return None
	return rows[0]["name"] if len(rows) == 1 else None


@frappe.whitelist(methods=["POST"])
def quick_add(text):
	"""One line -> a ToDo for the person: date words, a record number and a #tag are understood."""
	user = frappe.session.user
	if user == "Guest":
		raise frappe.PermissionError
	parsed = parse_quick_add(text, getdate(nowdate()))
	if not parsed["title"]:
		frappe.throw("Type what needs to happen")
	ref_dt = ref_name = None
	if parsed["ref"]:
		ref_name = _find_record(*parsed["ref"])
		ref_dt = parsed["ref"][0] if ref_name else None
	desc = f"<p>{html.escape(parsed['title'])}</p><p>[desk] Owners: {html.escape(user)}</p>"
	todo = frappe.get_doc(
		{
			"doctype": "ToDo",
			"status": "Open",
			"allocated_to": user,
			"assigned_by": user,
			"description": desc,
			"date": parsed["date"],
			"priority": "Medium",
			"reference_type": ref_dt,
			"reference_name": ref_name,
		}
	)
	todo.insert()
	if parsed["tag"]:
		try:
			from frappe.desk.doctype.tag.tag import add_tag

			add_tag(parsed["tag"], "ToDo", todo.name)
		except Exception:
			pass
	_clear(user)
	return {"name": todo.name, "date": parsed["date"], "ref": [ref_dt, ref_name] if ref_dt else None, "tag": parsed["tag"]}


BULK_MAX = 50


@frappe.whitelist(methods=["POST"])
def bulk(item_ids, state, until=None, waiting_on=None, note=None):
	"""The same mark on several rows at once (My Desk bulk bar). Each row is checked on its own;
	one that fails is reported and the rest still go through."""
	if isinstance(item_ids, str):
		item_ids = json.loads(item_ids)
	item_ids = [str(i) for i in (item_ids or [])][:BULK_MAX]
	done, failed = [], []
	for item_id in item_ids:
		try:
			set_state(item_id, state, until=until, waiting_on=waiting_on, note=note)
			done.append(item_id)
		except Exception as e:
			failed.append({"id": item_id, "error": str(e)[:200] or e.__class__.__name__})
	return {"done": done, "failed": failed}


def _titles(rows):
	"""A readable title per waiting row: the ToDo's first paragraph, else the record's title field."""
	todo_names = [r["reference_name"] for r in rows if r.get("reference_doctype") == "ToDo"]
	titles = {}
	if todo_names:
		for t in frappe.get_all("ToDo", filters={"name": ["in", todo_names]}, fields=["name", "description"]):
			titles[("ToDo", t["name"])] = todo_title(t.get("description"))
	return titles


@frappe.whitelist()
def waiting(team=0):
	"""Waiting-on tracker: the person's Waiting marks, or everyone's for System Managers (team=1).
	Read straight from ilL-Desk-Item-State, so a record that left every lane is still tracked."""
	user = frappe.session.user
	if user == "Guest":
		raise frappe.PermissionError
	_roles_set, admin = _roles(user)
	everyone = bool(cint(team)) and admin
	filters = {"state": "Waiting"}
	if not everyone:
		filters["user"] = user
	rows = frappe.get_all(
		STATE,
		filters=filters,
		fields=["name", "user", "item_id", "until", "reference_doctype", "reference_name", "waiting_on", "note", "modified"],
		order_by="until asc",
		limit_page_length=500,
	)
	today = str(getdate(nowdate()))
	titles = _titles(rows)
	out = []
	for r in rows:
		dt, name = r.get("reference_doctype"), r.get("reference_name")
		follow = str(r.get("until") or "")[:10]
		out.append(
			{
				"id": r.get("item_id"),
				"user": r.get("user"),
				"dt": dt,
				"name": name,
				"title": titles.get((dt, name)) or f"{dt} {name}",
				"waiting_on": r.get("waiting_on") or "",
				"note": r.get("note") or "",
				"follow_up": follow,
				"overdue": bool(follow) and follow <= today,
				"since": str(r.get("modified") or "")[:10],
				"url": _url(dt, name) if dt and name else "",
			}
		)
	return {"today": today, "team": everyone, "can_team": admin, "items": out}
