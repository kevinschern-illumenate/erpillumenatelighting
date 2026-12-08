# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Add the expanded set of Helpdesk saved replies and warm up the original six.

Creates the new ``ilL - ...`` saved replies that are missing. The six that shipped first
(order status, invoice copy, quote copy, warranty claim, damaged in transit, resolved) get
the new wording only if nobody has edited them in Helpdesk, so staff changes are kept and
a reply staff deleted stays deleted. Safe to re-run.

	bench --site <site> execute illumenate_lighting.patches.add_helpdesk_saved_replies.execute
"""

import frappe

from illumenate_lighting.illumenate_lighting.email_templates.seed import (
	add_new_saved_replies,
	refresh_saved_replies,
)


def execute():
	result = {"created": add_new_saved_replies(), **refresh_saved_replies()}
	frappe.db.commit()
	return result
