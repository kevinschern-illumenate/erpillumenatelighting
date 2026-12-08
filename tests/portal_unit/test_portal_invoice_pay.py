"""Pay Online in the portal: which invoices get a QuickBooks payment link.

The QuickBooks link (``custom_qbo_payment_link``) is written back by n8n. The
portal must show it only for a submitted, unpaid invoice that is not a credit
note, only when it is a safe https link on intuit.com, and only to the dealer
whose order it is.
"""

import types
import unittest
from unittest.mock import MagicMock, patch

from test_services import ROOT, Record, load_service

LINK_A = "https://connect.intuit.com/portal/app/CommerceNetwork/view/scs-v1-A"
LINK_A2 = "https://connect.intuit.com/portal/app/CommerceNetwork/view/scs-v1-A2"
LINK_B = "https://connect.intuit.com/portal/app/CommerceNetwork/view/scs-v1-B"


def _matches(row, filters):
	for field, condition in (filters or {}).items():
		value = row.get(field)
		if isinstance(condition, list):
			op, operand = condition
			if op == "in" and value not in operand:
				return False
			if op != "in":
				raise AssertionError(f"fake query does not support {op!r}")
		elif value != condition:
			return False
	return True


class FakeDB:
	"""An in-memory stand-in for the few tables the order read model queries."""

	def __init__(self, tables, missing_columns=()):
		self.tables = tables
		self.missing_columns = set(missing_columns)
		self.queries = []

	def get_all(self, doctype, filters=None, fields=None, pluck=None, distinct=False, order_by=None, **kwargs):
		self.queries.append((doctype, filters, fields))
		rows = [row for row in self.tables.get(doctype, []) if _matches(row, filters)]
		if order_by and doctype == "Sales Invoice":
			rows.sort(key=lambda row: (row.get("posting_date") or "", row["name"]))
		if pluck:
			values = [row.get(pluck) for row in rows]
			return list(dict.fromkeys(values)) if distinct else values
		if fields:
			unknown = self.missing_columns.intersection(fields)
			if unknown:
				raise AssertionError(f"unknown column {unknown}")  # what an unmigrated site's SQL does
			rows = [Record({field: row.get(field) for field in fields}) for row in rows]
			if distinct:
				rows = [Record(r) for r in dict.fromkeys(tuple(sorted(r.items())) for r in rows)]
		return rows

	def get_list(self, doctype, filters=None, fields=None, **kwargs):
		return self.get_all(doctype, filters=filters, fields=fields)


def invoice(name, customer, outstanding, link=None, *, is_return=0, docstatus=1, posting_date="2026-12-01"):
	return Record(
		name=name,
		customer=customer,
		outstanding_amount=outstanding,
		grand_total=100,
		is_return=is_return,
		return_against=None,
		docstatus=docstatus,
		posting_date=posting_date,
		due_date=None,
		status="Unpaid" if outstanding else "Paid",
		currency="USD",
		custom_qbo_payment_link=link,
	)


def order(name, customer, docstatus=1):
	return Record(name=name, customer=customer, docstatus=docstatus, status="To Deliver and Bill")


def billed(invoice_name, order_name, docstatus=1):
	return Record(parent=invoice_name, sales_order=order_name, docstatus=docstatus)


def dependencies(customer="CUST-A"):
	access = types.ModuleType(ROOT + ".portal.access")
	access.get_actor = MagicMock(
		return_value=Record(is_guest=False, is_internal=False, is_dealer=True, customer=customer, user="dealer@example.com")
	)
	staff = types.ModuleType(ROOT + ".portal.staff")
	staff.allowed = MagicMock(return_value=False)
	order_review = types.ModuleType(ROOT + ".portal.order_review")
	order_review.buyer_actions = MagicMock(return_value=set())
	return {mod.__name__: mod for mod in (access, staff, order_review)}


def tables():
	"""Customer A owns SO-PAY1..SO-PAY5 and a draft; customer B owns SO-B1."""
	return {
		"Sales Order": [
			order("SO-PAY1", "CUST-A"),  # one unpaid invoice with a link
			order("SO-PAID", "CUST-A"),  # paid invoice + credit note
			order("SO-NONE", "CUST-A"),  # approved, not invoiced yet
			order("SO-TWO", "CUST-A"),  # two unpaid invoices
			order("SO-NOLINK", "CUST-A"),  # unpaid, n8n has not written the link back
			order("SO-DRAFT", "CUST-A", docstatus=0),
			order("SO-B1", "CUST-B"),
		],
		"Sales Invoice Item": [
			billed("SINV-1", "SO-PAY1"),
			billed("SINV-1", "SO-PAY1"),  # several lines of one invoice
			billed("SINV-CANCELLED", "SO-PAY1", docstatus=2),
			billed("SINV-PAID", "SO-PAID"),
			billed("SINV-RET", "SO-PAID"),
			billed("SINV-T1", "SO-TWO"),
			billed("SINV-T2", "SO-TWO"),
			billed("SINV-NL", "SO-NOLINK"),
			billed("SINV-B", "SO-B1"),
		],
		"Sales Invoice": [
			invoice("SINV-1", "CUST-A", 50, LINK_A),
			invoice("SINV-CANCELLED", "CUST-A", 100, LINK_A2, docstatus=2),
			invoice("SINV-PAID", "CUST-A", 0, LINK_A2),
			invoice("SINV-RET", "CUST-A", -20, LINK_A2, is_return=1),
			invoice("SINV-T1", "CUST-A", 10, LINK_A, posting_date="2026-12-02"),
			invoice("SINV-T2", "CUST-A", 20, LINK_A2, posting_date="2026-12-01"),
			invoice("SINV-NL", "CUST-A", 30, None),
			invoice("SINV-B", "CUST-B", 40, LINK_B),
		],
	}


class loaded:
	"""Load portal.orders with a fake frappe backed by ``FakeDB``."""

	def __init__(self, customer="CUST-A", data=None, migrated=True):
		self.customer = customer
		self.migrated = migrated
		self.db = FakeDB(data if data is not None else tables(), () if migrated else ("custom_qbo_payment_link",))

	def __enter__(self):
		self._ctx = load_service(ROOT + ".portal.orders", dependencies(self.customer))
		module, frappe = self._ctx.__enter__()
		frappe.get_all = self.db.get_all
		frappe.get_list = self.db.get_list
		meta = MagicMock()
		meta.has_field.side_effect = lambda field: self.migrated and field == "custom_qbo_payment_link"
		frappe.get_meta = MagicMock(return_value=meta)
		self._decorate = patch.object(module, "_decorate", side_effect=lambda row, *a: row)
		self._decorate.start()
		return module

	def __exit__(self, *exc):
		self._decorate.stop()
		return self._ctx.__exit__(*exc)


class SafePayLink(unittest.TestCase):
	def check(self, value):
		with load_service(ROOT + ".portal.orders", dependencies()) as (module, _frappe):
			return module._safe_pay_link(value)

	def test_accepts_https_on_intuit_and_subdomains(self):
		for link in (LINK_A, "https://intuit.com/pay", "HTTPS://Connect.INTUIT.com/pay?x=1"):
			self.assertEqual(self.check(link), link)
		self.assertEqual(self.check("  " + LINK_A + " "), LINK_A)

	def test_rejects_everything_else(self):
		for link in (
			None,
			"",
			"   ",
			"http://connect.intuit.com/pay",
			"https://example.com/pay",
			"https://intuit.com.evil.com/pay",
			"https://evilintuit.com/pay",
			"https://evil.com/?r=https://connect.intuit.com/",
			"javascript:alert(1)//intuit.com",
			"JavaScript://connect.intuit.com/%0aalert(1)",
			"//connect.intuit.com/pay",
			"connect.intuit.com/pay",
			# Browsers read a backslash as a slash: this opens evil.com.
			"https://evil.com\\@connect.intuit.com/pay",
			"https://evil.com\\.connect.intuit.com/pay",
			"https://user@connect.intuit.com/pay",
			"https://evil.com@connect.intuit.com/pay",
			"https://connect.intuit.com:8443/pay",
			"https://connect.intuit.com/pay\nnext",
			"https://connect.intuit.com/pay\x00",
			"https://[broken",
		):
			self.assertEqual(self.check(link), "", link)


class OrderDetailInvoices(unittest.TestCase):
	def test_only_unpaid_submitted_non_return_invoices_get_a_pay_url(self):
		with loaded() as module:
			paid = {row.name: row for row in module._invoices_for("SO-PAID")}
			pay1 = {row.name: row for row in module._invoices_for("SO-PAY1")}
			nolink = module._invoices_for("SO-NOLINK")
		self.assertEqual(list(pay1), ["SINV-1"])  # cancelled invoice never shows
		self.assertEqual(pay1["SINV-1"].pay_url, LINK_A)
		self.assertEqual(paid["SINV-PAID"].pay_url, "")
		self.assertEqual(paid["SINV-RET"].pay_url, "")
		self.assertEqual(nolink[0].pay_url, "")

	def test_a_return_never_gets_a_link_whatever_its_balance(self):
		with loaded() as module:
			self.assertEqual(module._pay_url(invoice("RET", "CUST-A", 25, LINK_A, is_return=1)), "")
			self.assertEqual(module._pay_url(invoice("DRAFT", "CUST-A", 25, LINK_A, docstatus=0)), "")
			self.assertEqual(module._pay_url(invoice("OK", "CUST-A", 25, LINK_A)), LINK_A)

	def test_raw_link_never_reaches_the_template(self):
		with loaded() as module:
			rows = module._invoices_for("SO-PAY1") + module._invoices_for("SO-TWO")
		for row in rows:
			self.assertNotIn("custom_qbo_payment_link", row)

	def test_unsafe_stored_link_is_dropped(self):
		data = tables()
		data["Sales Invoice"][0]["custom_qbo_payment_link"] = "https://evil.com\\@connect.intuit.com/pay"
		with loaded(data=data) as module:
			rows = module._invoices_for("SO-PAY1")
		self.assertEqual(rows[0].pay_url, "")

	def test_site_without_the_field_still_lists_invoices(self):
		with loaded(migrated=False) as module:
			rows = module._invoices_for("SO-PAY1")
		self.assertEqual([(row.name, row.pay_url) for row in rows], [("SINV-1", "")])


class OrderListPayState(unittest.TestCase):
	def pay_states(self, customer="CUST-A", **kwargs):
		context = loaded(customer, **kwargs)
		with context as module:
			orders = module.list_orders("dealer@example.com")
		self.invoice_queries = [q for q in context.db.queries if q[0] in ("Sales Invoice", "Sales Invoice Item")]
		return {row.name: row.invoice_pay for row in orders}

	def test_one_unpaid_invoice_links_straight_to_quickbooks(self):
		states = self.pay_states()
		self.assertEqual(
			states["SO-PAY1"], {"state": "unpaid", "pay_url": LINK_A, "invoice": "SINV-1", "unpaid_count": 1}
		)

	def test_paid_order_shows_paid_and_no_link(self):
		self.assertEqual(
			self.pay_states()["SO-PAID"], {"state": "paid", "pay_url": "", "invoice": None, "unpaid_count": 0}
		)

	def test_order_without_invoices_is_none(self):
		self.assertEqual(self.pay_states()["SO-NONE"]["state"], "none")

	def test_draft_request_has_no_pay_state(self):
		self.assertIsNone(self.pay_states()["SO-DRAFT"])

	def test_two_unpaid_invoices_send_the_dealer_to_the_order(self):
		self.assertEqual(
			self.pay_states()["SO-TWO"], {"state": "unpaid", "pay_url": "", "invoice": None, "unpaid_count": 2}
		)

	def test_unpaid_without_link_yet(self):
		self.assertEqual(
			self.pay_states()["SO-NOLINK"],
			{"state": "unpaid", "pay_url": "", "invoice": "SINV-NL", "unpaid_count": 1},
		)

	def test_invoices_are_read_in_two_batched_queries(self):
		self.pay_states()
		self.assertEqual([q[0] for q in self.invoice_queries], ["Sales Invoice Item", "Sales Invoice"])
		self.assertEqual(self.invoice_queries[1][1]["is_return"], 0)
		self.assertEqual(self.invoice_queries[1][1]["docstatus"], 1)

	def test_no_invoice_queries_when_nothing_is_submitted(self):
		data = tables()
		data["Sales Order"] = [order("SO-DRAFT", "CUST-A", docstatus=0)]
		self.pay_states(data=data)
		self.assertEqual(self.invoice_queries, [])

	def test_dealer_never_sees_another_customers_link(self):
		as_b = self.pay_states("CUST-B")
		self.assertEqual(set(as_b), {"SO-B1"})
		self.assertEqual(as_b["SO-B1"]["pay_url"], LINK_B)
		as_a = self.pay_states("CUST-A")
		self.assertNotIn("SO-B1", as_a)
		self.assertNotIn(LINK_B, [state["pay_url"] for state in as_a.values() if state])

	def test_invoice_of_another_customer_is_ignored_even_if_linked(self):
		data = tables()
		data["Sales Invoice Item"].append(billed("SINV-B", "SO-NONE"))
		self.assertEqual(self.pay_states(data=data)["SO-NONE"]["state"], "none")

	def test_site_without_the_field_still_shows_state(self):
		states = self.pay_states(migrated=False)
		self.assertEqual(states["SO-PAY1"]["state"], "unpaid")
		self.assertEqual(states["SO-PAY1"]["pay_url"], "")


if __name__ == "__main__":
	unittest.main()
