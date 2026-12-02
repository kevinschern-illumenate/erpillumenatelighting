"""Controller spec sheet rows (api/webflow_export_v2.py) and the ilL-Spec-Controller fields they read."""

import json
import unittest
from pathlib import Path

DOCTYPE_JSON = (
	Path(__file__).resolve().parents[2]
	/ "illumenate_lighting/illumenate_lighting/doctype/ill_spec_controller/ill_spec_controller.json"
)


class SpecControllerFieldsTest(unittest.TestCase):
	def test_new_fields_exist_in_doctype_json(self):
		doctype = json.loads(DOCTYPE_JSON.read_text())
		fields = {field["fieldname"]: field["fieldtype"] for field in doctype["fields"]}
		expected = {
			"dimming_range": "Data",
			"protection": "Small Text",
			"operating_temp_min_c": "Float",
			"operating_temp_max_c": "Float",
		}
		for fieldname, fieldtype in expected.items():
			self.assertIn(fieldname, doctype["field_order"])
			self.assertEqual(fields.get(fieldname), fieldtype)


if __name__ == "__main__":
	unittest.main()
