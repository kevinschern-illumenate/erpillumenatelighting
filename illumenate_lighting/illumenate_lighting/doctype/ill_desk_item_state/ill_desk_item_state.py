# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class ilLDeskItemState(Document):
	"""One person's mark on one My Desk item: Done (until the record changes), Snoozed (until a date)
	or Waiting (on someone, with a follow-up date). Written only through command_center.my_desk."""

	pass
