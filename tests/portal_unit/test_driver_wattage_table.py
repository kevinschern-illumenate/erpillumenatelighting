"""Spec sheet fields on drivers (owner, 2026-12-08)."""

import json
import unittest

from test_services import ROOT  # noqa: F401  (keeps the import path set up)
from pathlib import Path

DOCTYPES = Path(__file__).resolve().parents[2] / "illumenate_lighting" / "illumenate_lighting" / "doctype"

EXPECTED = {
	"ill_spec_driver": {
		"input_frequency": "Data",
		"start_up_time": "Data",
		"minimum_load": "Data",
		"power_factor_text": "Small Text",
		"thd_text": "Small Text",
		"efficiency_text": "Small Text",
		"inrush_text": "Small Text",
		"max_input_current_text": "Small Text",
		"dim_current_draw_ma": "Float",
	},
	"ill_child_driver_input_protocol": {"dimming_range": "Data"},
	"ill_driver_template": {
		"safety_certifications": "Small Text",
		"operating_temp_min_c": "Float",
		"operating_temp_max_c": "Float",
	},
}


class SheetFields(unittest.TestCase):
	def test_sheet_fields_exist(self):
		for folder, expected in EXPECTED.items():
			data = json.loads((DOCTYPES / folder / f"{folder}.json").read_text())
			types = {f["fieldname"]: f["fieldtype"] for f in data["fields"]}
			for name, fieldtype in expected.items():
				self.assertEqual(types.get(name), fieldtype, f"{folder}.{name}")
				self.assertIn(name, data["field_order"], f"{folder}.{name}")
