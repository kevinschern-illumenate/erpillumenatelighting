# Copyright (c) 2026, ilLumenate Lighting and Contributors
# See license.txt

"""
Tests for moving Sales Order payment-schedule due dates that fall before the order date.

Run inside a bench:
    bench --site <site> run-tests --app illumenate_lighting \
        --module illumenate_lighting.illumenate_lighting.api.test_payment_schedule_dates

Payment Term lookups are mocked, so no Payment Terms need to exist.
"""

import datetime
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from illumenate_lighting.illumenate_lighting.api import payment_schedule_dates

MOD = "illumenate_lighting.illumenate_lighting.api.payment_schedule_dates"
D = datetime.date
ORDER_DATE = D(2026, 12, 2)


def _order(rows, transaction_date=ORDER_DATE, docstatus=0, action=None):
	doc = frappe._dict(
		doctype="Sales Order",
		docstatus=docstatus,
		transaction_date=transaction_date,
		payment_schedule=[frappe._dict(r) for r in rows],
	)
	if action:
		doc._action = action
	return doc


@patch(f"{MOD}.nowdate", return_value="2026-12-02")
class TestFixPastDueDates(FrappeTestCase):
	def test_row_without_term_moves_to_today(self, _now):
		doc = _order([{"due_date": D(2026, 11, 1)}])
		payment_schedule_dates.fix_past_due_dates(doc)
		self.assertEqual(doc.payment_schedule[0].due_date, D(2026, 12, 2))

	def test_row_with_term_is_counted_from_order_date(self, _now):
		doc = _order(
			[{"due_date": D(2026, 11, 1), "payment_term": "Net 30", "discount_date": D(2026, 10, 20)}]
		)
		with patch(f"{MOD}._term_dates", return_value=(D(2027, 1, 1), D(2026, 12, 12))) as term_dates:
			payment_schedule_dates.fix_past_due_dates(doc)
		term_dates.assert_called_once_with("Net 30", D(2026, 12, 2))
		self.assertEqual(doc.payment_schedule[0].due_date, D(2027, 1, 1))
		self.assertEqual(doc.payment_schedule[0].discount_date, D(2026, 12, 12))

	def test_unknown_term_falls_back_to_today(self, _now):
		doc = _order([{"due_date": D(2026, 11, 1), "payment_term": "Gone"}])
		with patch(f"{MOD}._term_dates", return_value=(None, None)):
			payment_schedule_dates.fix_past_due_dates(doc)
		self.assertEqual(doc.payment_schedule[0].due_date, D(2026, 12, 2))

	def test_rows_on_or_after_order_date_are_left_alone(self, _now):
		doc = _order([{"due_date": D(2026, 12, 2)}, {"due_date": D(2027, 2, 1), "payment_term": "Net 60"}])
		with patch(f"{MOD}._term_dates") as term_dates:
			payment_schedule_dates.fix_past_due_dates(doc)
		term_dates.assert_not_called()
		self.assertEqual([r.due_date for r in doc.payment_schedule], [D(2026, 12, 2), D(2027, 2, 1)])

	def test_future_dated_order_uses_order_date(self, _now):
		doc = _order([{"due_date": D(2026, 12, 1)}], transaction_date=D(2026, 12, 10))
		payment_schedule_dates.fix_past_due_dates(doc)
		self.assertEqual(doc.payment_schedule[0].due_date, D(2026, 12, 10))

	def test_discount_date_never_after_due_date(self, _now):
		doc = _order([{"due_date": D(2026, 11, 1), "discount_date": D(2026, 12, 20)}])
		payment_schedule_dates.fix_past_due_dates(doc)
		self.assertEqual(doc.payment_schedule[0].discount_date, D(2026, 12, 2))

	def test_submit_is_fixed_but_cancel_and_after_submit_edits_are_not(self, _now):
		submit = _order([{"due_date": D(2026, 11, 1)}], docstatus=1, action="submit")
		payment_schedule_dates.fix_past_due_dates(submit)
		self.assertEqual(submit.payment_schedule[0].due_date, D(2026, 12, 2))

		for doc in (
			_order([{"due_date": D(2026, 11, 1)}], docstatus=2),
			_order([{"due_date": D(2026, 11, 1)}], docstatus=1, action="update_after_submit"),
		):
			payment_schedule_dates.fix_past_due_dates(doc)
			self.assertEqual(doc.payment_schedule[0].due_date, D(2026, 11, 1))
