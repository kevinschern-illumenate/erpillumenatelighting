# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Take the "Thank you, <name>" sign-off out of the site's Email Templates.

The person sending adds their own ERPNext email signature, so the template's sign-off
printed a second one. Only the sign-off lines go; the rest of a copy, edited or not,
stays as it is. Draft RFQs whose message was copied from the RFQ template lose it too.
"""

import frappe

SIGN_OFFS = (
	"{{ c.blocks.signature }}\n",
	'{% if user_fullname is defined and user_fullname and user_fullname != "Administrator" %}'
	"<p>Thank you,<br>{{ user_fullname }}<br>{{ c.company }}</p>{% else %}{{ c.blocks.signature }}{% endif %}\n",
)


def update(text):
	"""``text`` without the sign-off lines (also when one ends the text with no line break)."""
	if not text:
		return text
	for line in SIGN_OFFS:
		text = text.replace(line, "")
		bare = line.rstrip("\n")
		if text.endswith(bare):
			text = text[: -len(bare)]
	return text


def execute():
	updated = {"templates": [], "drafts": []}
	for row in frappe.get_all("Email Template", fields=["name", "response_html", "response"]):
		changes = {
			field: update(row.get(field))
			for field in ("response_html", "response")
			if update(row.get(field)) != row.get(field)
		}
		if changes:
			frappe.db.set_value("Email Template", row.name, changes)
			updated["templates"].append(row.name)

	for rfq in frappe.get_all("Request for Quotation", filters={"docstatus": 0}, fields=["name", "mfs_html"]):
		changed = update(rfq.mfs_html)
		if changed != rfq.mfs_html:
			frappe.db.set_value("Request for Quotation", rfq.name, "mfs_html", changed, update_modified=False)
			updated["drafts"].append(rfq.name)

	frappe.db.commit()
	return updated
