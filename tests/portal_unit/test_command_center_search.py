"""Command Center phase 5: the Ctrl/Cmd+K search, the bell and Order 360 endpoints."""

import unittest
from contextlib import contextmanager
from unittest.mock import MagicMock

from test_services import load_service


class FakeMeta:
	def __init__(self, missing=()):
		self.missing = set(missing)

	def has_field(self, f):
		return f not in self.missing


@contextmanager
def service(module, rows=None, installed=None, readable=None, missing=None, children=None):
	rows, missing, children = rows or {}, missing or {}, children or {}
	with load_service(module) as (mod, frappe):
		frappe.session.user = "jay@example.com"
		frappe.db.exists.side_effect = lambda dt, name=None: (
			(installed is None or name in installed) if dt == "DocType" else True
		)
		frappe.has_permission = MagicMock(
			side_effect=lambda dt, ptype="read", doc=None, throw=False: readable is None or dt in readable
		)
		frappe.get_meta.side_effect = lambda dt: FakeMeta(missing.get(dt, ()))
		calls = []

		def get_list(dt, **kw):
			calls.append((dt, kw))
			r = rows.get(dt, [])
			return [dict(x) for x in (r(kw) if callable(r) else r)]

		def get_all(dt, filters=None, **kw):
			calls.append((dt, {"filters": filters, **kw}))
			if dt in children:
				return children[dt](filters)
			r = rows.get(dt, [])
			return [dict(x) for x in (r({"filters": filters, **kw}) if callable(r) else r)]

		frappe.get_list = MagicMock(side_effect=get_list)
		frappe.get_all = MagicMock(side_effect=get_all)
		yield mod, frappe, calls


SEARCH = "illumenate_lighting.command_center.search"
NOTES = "illumenate_lighting.command_center.notifications"


class Search(unittest.TestCase):
	def test_short_queries_return_nothing(self):
		with service(SEARCH) as (mod, _frappe, calls):
			self.assertEqual(mod.search(" a ")["hits"], [])
			self.assertEqual(calls, [])

	def test_hits_link_inside_or_to_the_desk(self):
		rows = {
			"Sales Order": [{"name": "ilL-SAL-ORD-1", "customer": "Acme", "status": "Completed"}],
			"Customer": [{"name": "Acme Co/West", "customer_name": "Acme"}],
		}
		with service(SEARCH, rows=rows) as (mod, _frappe, _calls):
			hits = mod.search("acme")["hits"]
		so = next(h for h in hits if h["dt"] == "Sales Order")
		cust = next(h for h in hits if h["dt"] == "Customer")
		self.assertEqual(
			(so["href"], so["inside"], so["title"], so["sub"]),
			("#so-ilL-SAL-ORD-1", True, "Acme", "Completed"),
		)
		self.assertEqual((cust["href"], cust["inside"]), ("/app/customer/Acme%20Co%2FWest", False))

	def test_skips_unreadable_and_missing_doctypes_and_fields(self):
		with service(
			SEARCH,
			installed={"Sales Order", "Item"},
			readable={"Sales Order"},
			missing={"Sales Order": {"po_no"}},
		) as (mod, _frappe, calls):
			mod.search("68552")
		self.assertEqual([c[0] for c in calls], ["Sales Order"])
		kw = calls[0][1]
		self.assertEqual(
			kw["or_filters"],
			[["Sales Order", "name", "like", "%68552%"], ["Sales Order", "customer", "like", "%68552%"]],
		)
		self.assertEqual(kw["limit_page_length"], mod.PER_KIND)

	def test_wildcards_are_not_passed_through(self):
		with service(SEARCH, installed={"Item"}) as (mod, _frappe, calls):
			self.assertEqual(mod.search("%_x%")["q"], "\\_x")
		self.assertEqual(calls[0][1]["or_filters"][0][3], "%\\_x%")


class Order360(unittest.TestCase):
	def test_gathers_documents_and_money(self):
		children = {
			"Delivery Note Item": lambda f: [{"parent": "DN-1"}],
			"Sales Invoice Item": lambda f: [{"parent": "SI-1"}, {"parent": "SI-2"}],
			"Payment Entry Reference": lambda f: (
				[{"parent": "PE-1"}] if f["reference_name"] == "SI-1" else []
			),
			"Purchase Order Item": lambda f: [],
		}
		rows = {
			"Delivery Note": [{"name": "DN-1", "docstatus": 1}],
			"Sales Invoice": [
				{"name": "SI-1", "docstatus": 1, "grand_total": 600, "outstanding_amount": 100},
				{"name": "SI-2", "docstatus": 0, "grand_total": 400, "outstanding_amount": 400},
			],
			"Payment Entry": [{"name": "PE-1", "docstatus": 1, "paid_amount": 500}],
			"Work Order": [{"name": "WO-1", "docstatus": 1}],
			"Comment": [
				{"name": "C1", "content": "<p>Ship <b>Friday</b></p>", "owner": "a", "creation": "x"}
			],
		}
		with service(SEARCH, rows=rows, children=children) as (mod, frappe, _calls):
			frappe.db.get_value.return_value = {"name": "SO-1", "status": "To Bill"}
			out = mod.order_360("SO-1")
		self.assertEqual(
			out["money"], {"billed": 600, "owed": 100, "paid": 500}
		)  # the draft invoice does not count
		self.assertEqual(out["comments"][0]["content"], "Ship Friday")
		self.assertEqual([d["name"] for d in out["delivery_notes"]], ["DN-1"])
		self.assertEqual(out["purchase_orders"], [])
		self.assertEqual([w["name"] for w in out["work_orders"]], ["WO-1"])

	def test_needs_read_permission_on_the_order(self):
		with service(SEARCH) as (mod, frappe, _calls):

			def deny(dt, ptype="read", doc=None, throw=False):
				raise PermissionError("no")

			frappe.has_permission = MagicMock(side_effect=deny)
			with self.assertRaises(PermissionError):
				mod.order_360("SO-1")


class Bell(unittest.TestCase):
	def test_lists_own_notifications_with_links(self):
		rows = {
			"Notification Log": [
				{
					"name": "N1",
					"subject": "<b>Jay</b> mentioned you",
					"document_type": "Sales Order",
					"document_name": "SO-1",
					"read": 0,
				},
				{
					"name": "N2",
					"subject": "",
					"document_type": "Purchase Order",
					"document_name": "PO-1",
					"read": 1,
				},
				{"name": "N3", "subject": "Alert", "read": 0},
			]
		}
		with service(NOTES, rows=rows) as (mod, frappe, calls):
			frappe.db.count.return_value = 2
			out = mod.get()
		self.assertEqual(out["unread"], 2)
		self.assertEqual(
			[i["href"] for i in out["items"]],
			["#so-SO-1", "/app/purchase-order/PO-1", "/app/notification-log/N3"],
		)
		self.assertEqual(out["items"][0]["subject"], "Jay mentioned you")
		self.assertEqual(out["items"][1]["subject"], "Purchase Order PO-1")
		self.assertEqual(calls[0][1]["filters"], {"for_user": "jay@example.com"})

	def test_mark_read_touches_only_the_persons_rows(self):
		with service(NOTES, rows={"Notification Log": lambda kw: [{"name": "N1"}]}) as (mod, frappe, _calls):
			frappe.get_all = MagicMock(return_value=["N1"])
			self.assertEqual(mod.mark_read("N1"), {"marked": 1})
			frappe.get_all.assert_called_with(
				"Notification Log",
				filters={"for_user": "jay@example.com", "read": 0, "name": "N1"},
				pluck="name",
			)
			frappe.db.set_value.assert_called_once_with(
				"Notification Log", "N1", "read", 1, update_modified=False
			)

	def test_guests_are_refused(self):
		with service(NOTES) as (mod, frappe, _calls):
			frappe.session.user = "Guest"
			with self.assertRaises(PermissionError):
				mod.get()


if __name__ == "__main__":
	unittest.main()
