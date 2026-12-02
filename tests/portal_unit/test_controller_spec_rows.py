"""Controller spec sheet rows (api/webflow_export_v2.py) and the ilL-Spec-Controller fields they read."""

import json
import unittest
from pathlib import Path

from test_services import ROOT, Record, load_service
from test_webflow_sync import _dependencies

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


EXPORT = ROOT + ".api.webflow_export_v2"
CALCULATIONS = ROOT + ".template_calculations"

PROTOCOLS = {
	"Bluetooth Mesh": {"label": "Bluetooth Mesh", "code": "BLE"},
	"PWM": {"label": "PWM", "code": "PWM"},
}


def bled_5c(**overrides):
	values = dict(
		input_voltage_min=12,
		input_voltage_max=24,
		input_voltage_type="VDC",
		channels=5,
		max_a_per_channel=3,
		max_load_amps=15,
		input_protocols=[Record(protocol="Bluetooth Mesh")],
		output_protocols=[Record(protocol="PWM")],
		width_mm=91,
		height_mm=37,
		depth_mm=21,
		dimming_range="0 - 100%",
		protection="Short-circuit, over-temperature, over-current, and reverse polarity protection, with automatic recovery",
		operating_temp_min_c=-25,
		operating_temp_max_c=55,
	)
	values.update(overrides)
	return Record(values)


def enrich(controller, existing=()):
	with load_service(EXPORT, _dependencies()) as (module, frappe):
		frappe.get_doc.return_value = controller
		frappe.db.get_value.side_effect = lambda doctype, name, fields, as_dict=False: PROTOCOLS.get(name)
		return module._enrich_controller_specs({"controller_spec": "BLED-5C"}, set(existing))


class ControllerHelpers(unittest.TestCase):
	def test_temperature_text_gives_fahrenheit_then_celsius(self):
		with load_service(EXPORT, _dependencies()) as (module, _):
			self.assertEqual(
				module.controller_temperature_text(-25, 55), "-13\u00b0F (-25\u00b0C) to 131\u00b0F (55\u00b0C)"
			)
			self.assertIsNone(module.controller_temperature_text(None, 55))
			# An unset Float field reads 0 (the template code's D43 rule): 0 and 0 is "not set".
			self.assertIsNone(module.controller_temperature_text(0, 0))
			self.assertIsNone(module.controller_temperature_text(0.0, 0.0))
			# A real range may touch 0 at one end.
			self.assertEqual(
				module.controller_temperature_text(0, 55), "32\u00b0F (0\u00b0C) to 131\u00b0F (55\u00b0C)"
			)
			self.assertEqual(
				module.controller_temperature_text(-25, 0), "-13\u00b0F (-25\u00b0C) to 32\u00b0F (0\u00b0C)"
			)

	def test_power_text(self):
		with load_service(EXPORT, _dependencies()) as (module, _):
			self.assertEqual(module.controller_power_text(3, 5, 15), "3A \u00d7 5CH Max. 15A")
			self.assertEqual(module.controller_power_text(2.5, 4, None), "2.5A \u00d7 4CH")
			self.assertIsNone(module.controller_power_text(0, 5, 15))

	def test_dimensions_text(self):
		with load_service(EXPORT, _dependencies()) as (module, _):
			self.assertEqual(
				module.controller_dimensions_text(91, 37, 21),
				"3.58\u201d (91mm) \u00d7 1.46\u201d (37mm) \u00d7 0.83\u201d (21mm)",
			)
			self.assertIsNone(module.controller_dimensions_text(None, None, None))


class ControllerRows(unittest.TestCase):
	def test_bled_5c_rows_match_the_reference(self):
		rows = [(row["spec_label"], row["spec_value"]) for row in enrich(bled_5c())]
		self.assertEqual(
			rows,
			[
				("Input Voltage", "12-24 VDC"),
				("Input Signal", "Bluetooth Mesh"),
				("Output Voltage", "5 \u00d7 (12-24 VDC)"),
				("Output Protocol", "PWM"),
				("Output Power", "3A \u00d7 5CH Max. 15A"),
				("Dimming Range", "0 - 100%"),
				("Protection", bled_5c().protection),
				("Dimensions", "3.58\u201d (91mm) \u00d7 1.46\u201d (37mm) \u00d7 0.83\u201d (21mm)"),
				("Operating Temperature", "-13\u00b0F (-25\u00b0C) to 131\u00b0F (55\u00b0C)"),
			],
		)

	def test_empty_fields_leave_their_rows_out(self):
		labels = [
			row["spec_label"]
			for row in enrich(bled_5c(channels=0, protection=None, operating_temp_min_c=None, dimming_range=""))
		]
		for gone in ("Output Voltage", "Output Power", "Protection", "Operating Temperature", "Dimming Range"):
			self.assertNotIn(gone, labels)

	def test_a_controller_with_unset_temperatures_has_no_temperature_row(self):
		rows = [row["spec_label"] for row in enrich(bled_5c(operating_temp_min_c=0.0, operating_temp_max_c=0.0))]
		self.assertNotIn("Operating Temperature", rows)

	def test_an_input_protocol_also_listed_as_output_stays_in_both_rows(self):
		rows = {
			row["spec_label"]: row["spec_value"]
			for row in enrich(bled_5c(input_protocols=[Record(protocol="PWM")]))
		}
		self.assertEqual(rows["Input Signal"], "PWM")
		self.assertEqual(rows["Output Protocol"], "PWM")


class ControllerLabels(unittest.TestCase):
	def test_new_labels_are_managed_and_available_models_is_skipped(self):
		with load_service(CALCULATIONS) as (module, _):
			for label in (
				"Input Signal",
				"Output Protocol",
				"Output Power",
				"Dimming Range",
				"Protection",
				"Available Models",
			):
				self.assertIn(label, module.MANAGED_LABELS)
			self.assertEqual(module.SKIPPED_LINKED_ROWS["Controller"], ("Available Models",))


if __name__ == "__main__":
	unittest.main()
