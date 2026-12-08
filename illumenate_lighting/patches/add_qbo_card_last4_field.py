# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Add the last four digits of the card or bank account to Payment Entry.

The QBO payment sync fills it from the QuickBooks Payments charge (card) or eCheck
(ACH) behind a QBO Payment, and the ilL Sales Invoice print shows it next to the
payment method ("Visa ending 1234").
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	create_custom_fields(
		{
			"Payment Entry": [
				{
					"fieldname": "custom_qbo_account_last4",
					"fieldtype": "Data",
					"label": "QBO Card / Account Last 4",
					"description": "Last four digits of the card or bank account used in QuickBooks Payments. Shown on the invoice print.",
					"read_only": 1,
					"no_copy": 1,
					"allow_on_submit": 1,
					"depends_on": "custom_qbo_id",
					"insert_after": "custom_qbo_payment_ref_num",
				},
			],
		},
		update=True,
	)
	frappe.db.commit()
