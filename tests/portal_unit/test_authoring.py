"""Engineering readiness is the same data contract for Desk, imports and Catalog Studio."""

import csv
import tempfile
import unittest
from pathlib import Path

from illumenate_lighting.illumenate_lighting.api.authoring_contract import record_issues


class Authoring(unittest.TestCase):
	def test_csv_unknown_fields_and_nonfinite_wattage_fail_preflight(self):
		from tools.validate_authoring_csv import validate

		with tempfile.TemporaryDirectory() as directory:
			path = Path(directory) / "ilL-Spec-LED-Sheet.csv"
			path.write_text(
				"Item,Unknown Electrical Guess,Total Sheet Watts\nPANEL,20,nan\n", encoding="utf-8"
			)
			result = validate(path)
			self.assertFalse(result["valid"])
			self.assertTrue(any(issue["field"] == "Unknown Electrical Guess" for issue in result["issues"]))
			self.assertTrue(any(issue["field"] == "total_sheet_watts" for issue in result["issues"]))

	def test_driver_color_channels_are_not_assumed_independent(self):
		driver = dict(
			item="PS",
			voltage_output="24V",
			output_type="Constant Voltage",
			output_protocol="PWM",
			outputs_count=2,
			max_wattage=100,
			max_wattage_per_output=60,
			usable_load_factor=0.8,
			input_protocols=[{"protocol": "0-10V"}],
		)
		self.assertIn(
			"independent_outputs_count", {row["field"] for row in record_issues("ilL-Spec-Driver", driver)}
		)
		driver["independent_outputs_count"] = 1
		self.assertEqual(record_issues("ilL-Spec-Driver", driver), [])
		driver["usable_load_factor"] = 1.1
		self.assertIn(
			"usable_load_factor", {row["field"] for row in record_issues("ilL-Spec-Driver", driver)}
		)

	def test_sheet_accepts_full_watts_and_driver_defined_feed_capacity(self):
		spec = dict(
			item="SHEET",
			input_voltage="24V",
			input_protocol="PWM",
			led_package="TW",
			cct="Tunable White",
			sheet_width_ft=1,
			sheet_height_ft=2,
			total_sheet_watts=40,
			max_panels_per_feed=0,
		)
		self.assertEqual(record_issues("ilL-Spec-LED-Sheet", spec), [])
		spec["total_sheet_watts"] = float("nan")
		self.assertIn(
			"total_sheet_watts", {row["field"] for row in record_issues("ilL-Spec-LED-Sheet", spec)}
		)

	def test_specs_need_their_item_but_submittal_mappings_have_none(self):
		self.assertIn("item", {row["field"] for row in record_issues("ilL-Spec-Profile", {"family": "CA01"})})
		mapping = {
			"fixture_template": "ILL-CA01-SW",
			"pdf_field_name": "Model",
			"source_field": "template_code",
		}
		self.assertEqual(record_issues("ilL-Spec-Submittal-Mapping", mapping), [])

	def test_ambiguous_option_codes_or_defaults_are_reported(self):
		options = [
			{"option_type": "CCT", "option_code": "30", "attribute_link": "3000K", "is_default": 1},
			{"option_type": "CCT", "option_code": "30", "attribute_link": "3500K", "is_default": 1},
		]
		issues = record_issues("ilL-Driver-Template", {"name": "driver", "allowed_options": options})
		self.assertEqual(len(issues), 2)
		self.assertTrue(
			all(row["record"] == "driver" and row["field"] == "allowed_options" for row in issues)
		)

	def test_feed_directions_take_one_default_per_feed_position(self):
		# Owner, 2026-12-07: a default Start and a default End feed direction are both fine.
		def issues(*positions):
			options = [
				{"option_type": "Feed Direction", "feed_direction": "Back", "feed_position": p, "is_default": 1}
				for p in positions
			]
			return record_issues("ilL-Fixture-Template", {"name": "fx", "allowed_options": options})

		def messages(*positions):
			return [row for row in issues(*positions) if row["field"] == "allowed_options"]

		self.assertEqual(messages("Start", "End"), [])
		self.assertEqual(len(messages("End", "End")), 1)
