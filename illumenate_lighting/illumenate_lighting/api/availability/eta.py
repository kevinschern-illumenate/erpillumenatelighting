# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""The one ETA rule for open purchase supply. Pure: no Frappe.

Order of precedence:

1. Line ETA (``ill_eta`` on the PO Item)
2. PO ETA (``ill_eta`` on the Purchase Order)
3. Line Required By
4. PO Required By
5. Order date plus lead time

The purchasing board, the production board and the availability tab all use this
rule, so they never disagree about when parts arrive.
"""

from datetime import timedelta

from illumenate_lighting.illumenate_lighting.api.availability.engine import as_date


def eta(po_row, header, lead):
	"""(date, source): line ETA -> header ETA -> Required By -> order date + lead time."""
	po_row, header = po_row or {}, header or {}
	for value, source in (
		(po_row.get("ill_eta"), "line"),
		(header.get("ill_eta"), "po"),
		(po_row.get("schedule_date"), "required by"),
		(header.get("schedule_date"), "required by"),
	):
		if value:
			return as_date(value), source
	start = as_date(header.get("transaction_date"))
	if start and lead:
		return start + timedelta(days=int(lead)), "lead time"
	return None, "none"


def late_flags(eta_date, need_by, today, received=False):
	eta_date, need_by, today = as_date(eta_date), as_date(need_by), as_date(today)
	return {
		"overdue": bool(eta_date and not received and eta_date < today),
		"will_miss": bool(eta_date and need_by and not received and eta_date > need_by),
	}
