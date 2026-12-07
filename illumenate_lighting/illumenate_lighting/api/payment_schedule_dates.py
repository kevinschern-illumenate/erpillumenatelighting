# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Move Sales Order payment-schedule due dates that fall before the order date.

A Sales Order made from a Quotation copies the quote's Payment Schedule rows,
whose due dates were worked out from the quote's date. When the order is dated
later, ERPNext refuses to save it ("Due Date in the Payment Terms table cannot
be before Posting Date"). This runs before ERPNext's check and moves each such
row forward:

* a row with a Payment Term gets its due date (and discount date) worked out
  again from the order date, so Net 30 is still 30 days after the order;
* any other row, or a term whose date still comes out too early, is due today
  (or on the order date, if the order is dated after today).

Rows already due on or after the order date are left as they are. Runs on
save and submit, never on cancel or after-submit edits.
"""

from __future__ import annotations

import frappe
from frappe.utils import flt, getdate, nowdate


def _term_dates(term_name, order_date):
	"""(due_date, discount_date) for ``term_name`` counted from ``order_date``, or (None, None)."""
	if not term_name or not frappe.db.exists("Payment Term", term_name):
		return None, None

	from erpnext.controllers.accounts_controller import get_discount_date, get_due_date

	term = frappe.get_cached_doc("Payment Term", term_name)
	due = get_due_date(term, order_date)
	discount = get_discount_date(term, order_date) if flt(term.get("discount")) else None
	return due, discount


def fix_past_due_dates(doc, method=None):
	"""Sales Order ``before_validate``: no payment-schedule row is due before the order date."""
	# Save and submit only: never a cancel or an after-submit edit.
	if doc.docstatus == 2 or doc.get("_action") == "update_after_submit" or not doc.get("transaction_date"):
		return

	order_date = getdate(doc.transaction_date)
	fallback = max(order_date, getdate(nowdate()))

	for row in doc.get("payment_schedule") or []:
		if not row.due_date or getdate(row.due_date) >= order_date:
			continue

		due, discount = _term_dates(row.get("payment_term"), order_date)
		if due and getdate(due) >= order_date:
			row.due_date = getdate(due)
			if discount and row.get("discount_date"):
				row.discount_date = getdate(discount)
		else:
			row.due_date = fallback

		# A discount date may not come after the due date.
		if row.get("discount_date") and getdate(row.discount_date) > getdate(row.due_date):
			row.discount_date = row.due_date
