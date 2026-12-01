# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class ilLFixtureType(Document):
	"""Another manufacturer's fixture in a fixture type library (see ``portal/fixture_types.py``)."""

	def validate(self):
		from illumenate_lighting.illumenate_lighting.portal.fixture_types import validate_type

		validate_type(self)
