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
			"scenes": "Int",
		}
		for fieldname, fieldtype in expected.items():
			self.assertIn(fieldname, doctype["field_order"])
			self.assertEqual(fields.get(fieldname), fieldtype)



	def test_scenes_sits_right_after_zones_in_the_control_section(self):
		order = json.loads(DOCTYPE_JSON.read_text())["field_order"]
		self.assertEqual(order[order.index("zones") + 1], "scenes")


class ProtocolChannelsTest(unittest.TestCase):
	def test_protocol_rows_have_an_optional_channels_column(self):
		path = DOCTYPE_JSON.parents[1] / "ill_child_controller_protocol/ill_child_controller_protocol.json"
		doctype = json.loads(path.read_text())
		fields = {field["fieldname"]: field for field in doctype["fields"]}
		self.assertEqual(fields["channels"]["fieldtype"], "Int")
		self.assertIn("channels", doctype["field_order"])


class AllowedOptionTypesTest(unittest.TestCase):
	def test_finish_and_output_count_are_option_types(self):
		path = DOCTYPE_JSON.parents[1] / "ill_child_controller_allowed_option/ill_child_controller_allowed_option.json"
		fields = {field["fieldname"]: field for field in json.loads(path.read_text())["fields"]}
		types = fields["option_type"]["options"].split("\n")
		self.assertIn("Finish", types)
		self.assertIn("Output Count", types)
		self.assertIn("ilL-Attribute-Finish", fields["attribute_doctype"]["options"].split("\n"))
		self.assertIn("Output Count", fields["option_value"]["depends_on"])


EXPORT = ROOT + ".api.webflow_export_v2"
CALCULATIONS = ROOT + ".template_calculations"

PROTOCOLS = {
	"Bluetooth Mesh": {"label": "Bluetooth Mesh", "code": "BLE"},
	"PWM": {"label": "PWM", "code": "PWM"},
	"DMX512": {"label": "DMX512", "code": "DMX"},
}


def bled_5c(**overrides):
	values = dict(
		input_voltage_min=12,
		input_voltage_max=24,
		input_voltage_type="VDC",
		channels=5,
		max_load_amps=15,
		max_load_watts=0,
		zones=0,
		scenes=0,
		mounting_type="Surface",
		weight_grams=46,
		input_protocols=[Record(protocol="Bluetooth Mesh", channels=0)],
		output_protocols=[Record(protocol="PWM", channels=0)],
		wireless_protocols=[Record(protocol="Bluetooth")],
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


def dmxd_5c(**overrides):
	values = dict(
		input_voltage_min=12,
		input_voltage_max=48,
		channels=5,
		max_load_amps=25,
		max_load_watts=1200,
		input_protocols=[Record(protocol="DMX512", channels=0)],
		output_protocols=[Record(protocol="PWM", channels=0)],
		wireless_protocols=[],
	)
	values.update(overrides)
	return bled_5c(**values)


def template_with_finishes(*names):
	return Record(
		allowed_options=[Record(option_type="Finish", attribute_link=name, is_active=1) for name in names]
		+ [Record(option_type="Channels", option_value="5", is_active=1)]
	)


def enrich(controller, existing=(), template=None, product=None):
	product = product if product is not None else {}
	product.setdefault("controller_spec", "BLED-5C")
	if template is not None:
		product["controller_template"] = "TPL"
	with load_service(EXPORT, _dependencies()) as (module, frappe):
		docs = {"ilL-Spec-Controller": controller, "ilL-Controller-Template": template}
		frappe.get_doc.side_effect = lambda doctype, name=None: docs[doctype]

		def get_value(doctype, name, fields, as_dict=False):
			if doctype == "ilL-Attribute-Finish":
				return name
			return PROTOCOLS.get(name)

		frappe.db.get_value.side_effect = get_value
		return module._enrich_controller_specs(product, set(existing))


def rows_of(specs):
	return [(row["spec_label"], row["spec_value"]) for row in specs]


class ControllerHelpers(unittest.TestCase):
	def test_temperature_text_gives_fahrenheit_then_celsius(self):
		with load_service(EXPORT, _dependencies()) as (module, _):
			self.assertEqual(
				module.controller_temperature_text(-25, 55), "-13\u00b0F (-25\u00b0C) to 131\u00b0F (55\u00b0C)"
			)
			self.assertIsNone(module.controller_temperature_text(None, 55))
			# An unset Float field reads 0 (the template code's D43 rule): 0 and 0 is "not set".
			self.assertIsNone(module.controller_temperature_text(0, 0))
			self.assertEqual(
				module.controller_temperature_text(0, 55), "32\u00b0F (0\u00b0C) to 131\u00b0F (55\u00b0C)"
			)

	def test_current_load_text(self):
		with load_service(EXPORT, _dependencies()) as (module, _):
			self.assertEqual(module.controller_current_load_text(25, 5), "5A \u00d7 5CH")
			self.assertEqual(module.controller_current_load_text(48, 16), "3A \u00d7 16CH")
			self.assertEqual(module.controller_current_load_text(25, 3), "8.33A \u00d7 3CH")
			self.assertIsNone(module.controller_current_load_text(0, 5))
			self.assertIsNone(module.controller_current_load_text(25, 0))

	def test_power_per_channel_text_names_the_voltage(self):
		with load_service(EXPORT, _dependencies()) as (module, _):
			self.assertEqual(module.controller_power_per_channel_text(1200, 5, 48), "240W \u00d7 5CH @ 48V")
			self.assertEqual(module.controller_power_per_channel_text(1152, 16, 24), "72W \u00d7 16CH @ 24V")
			self.assertIsNone(module.controller_power_per_channel_text(0, 5, 48))
			self.assertIsNone(module.controller_power_per_channel_text(1200, 5, 0))

	def test_output_power_text_steps_of_12_within_the_input_range(self):
		with load_service(EXPORT, _dependencies()) as (module, _):
			self.assertEqual(
				module.controller_output_power_text(25, 12, 48),
				"300W@12V, 600W@24V, 900W@36V, 1200W@48V",
			)
			self.assertEqual(module.controller_output_power_text(48, 12, 24), "576W@12V, 1152W@24V")
			self.assertEqual(module.controller_output_power_text(15, 12, 24), "180W@12V, 360W@24V")
			self.assertEqual(module.controller_output_power_text(10, 24, 24), "240W@24V")
			self.assertIsNone(module.controller_output_power_text(0, 12, 24))
			self.assertIsNone(module.controller_output_power_text(25, 0, 0))
			self.assertIsNone(module.controller_output_power_text(25, 100, 240))

	def test_weight_text_gives_pounds_then_grams(self):
		with load_service(EXPORT, _dependencies()) as (module, _):
			self.assertEqual(module.controller_weight_text(763.3), "1.68lb (763.3g)")
			self.assertEqual(module.controller_weight_text(370), "0.82lb (370g)")
			self.assertIsNone(module.controller_weight_text(0))
			self.assertIsNone(module.controller_weight_text(None))

	def test_protocol_text_puts_the_channel_count_in_front(self):
		with load_service(EXPORT, _dependencies()) as (module, _):
			rows = [Record(protocol="DMX512", channels=2), Record(protocol="PWM", channels=0)]
			self.assertEqual(module.controller_protocol_text(rows), "2CH DMX512, PWM")
			self.assertIsNone(module.controller_protocol_text([]))

	def test_dimensions_text(self):
		with load_service(EXPORT, _dependencies()) as (module, _):
			self.assertEqual(
				module.controller_dimensions_text(91, 37, 21),
				"3.58\u201d (91mm) \u00d7 1.46\u201d (37mm) \u00d7 0.83\u201d (21mm)",
			)
			self.assertIsNone(module.controller_dimensions_text(None, None, None))


class ControllerRows(unittest.TestCase):
	def test_bled_rows_follow_the_owner_s_order(self):
		self.assertEqual(
			rows_of(enrich(bled_5c())),
			[
				("Input Voltage", "12-24 VDC"),
				("Amp Max Load", "15A"),
				("Wattage Max Load", "360W"),
				("Input Protocols", "Bluetooth Mesh"),
				("Output Protocols", "PWM"),
				("Current Load", "3A \u00d7 5CH"),
				("Power per Channel", "72W \u00d7 5CH @ 24V"),
				("Output Power", "180W@12V, 360W@24V"),
				("Wireless Protocols", "Bluetooth"),
				("Dimming Range", "0 - 100%"),
				("Protection", bled_5c().protection),
				("Mounting", "Surface"),
				("Dimensions", "3.58\u201d (91mm) \u00d7 1.46\u201d (37mm) \u00d7 0.83\u201d (21mm)"),
				("Weight", "0.1lb (46g)"),
				("Operating Temperature", "-13\u00b0F (-25\u00b0C) to 131\u00b0F (55\u00b0C)"),
			],
		)

	def test_the_rows_are_sorted_by_display_order_in_that_order(self):
		orders = [row["display_order"] for row in enrich(bled_5c(), template=template_with_finishes("Black"))]
		self.assertEqual(orders, sorted(orders))

	def test_output_voltage_is_gone(self):
		self.assertNotIn("Output Voltage", [row["spec_label"] for row in enrich(bled_5c())])

	def test_dmxd_5c_matches_its_datasheet(self):
		rows = dict(rows_of(enrich(dmxd_5c())))
		self.assertEqual(rows["Amp Max Load"], "25A")
		self.assertEqual(rows["Wattage Max Load"], "1200W")
		self.assertEqual(rows["Current Load"], "5A \u00d7 5CH")
		self.assertEqual(rows["Power per Channel"], "240W \u00d7 5CH @ 48V")
		self.assertEqual(rows["Output Power"], "300W@12V, 600W@24V, 900W@36V, 1200W@48V")

	def test_a_typed_wattage_that_disagrees_warns_and_leaves_power_per_channel_out(self):
		product = {}
		specs = enrich(dmxd_5c(max_load_watts=1000), product=product)
		rows = dict(rows_of(specs))
		self.assertEqual(rows["Wattage Max Load"], "1000W")
		self.assertNotIn("Power per Channel", rows)
		self.assertEqual(rows["Output Power"], "300W@12V, 600W@24V, 900W@36V, 1200W@48V")
		self.assertEqual(len(product["_spec_warnings"]), 1)
		self.assertIn("1000", product["_spec_warnings"][0])
		self.assertIn("1200", product["_spec_warnings"][0])

	def test_a_matching_wattage_does_not_warn(self):
		product = {}
		enrich(dmxd_5c(), product=product)
		self.assertEqual(product.get("_spec_warnings", []), [])

	def test_empty_fields_leave_their_rows_out(self):
		controller = bled_5c(
			channels=0,
			max_load_amps=0,
			protection=None,
			operating_temp_min_c=None,
			dimming_range="",
			weight_grams=0,
			mounting_type="",
			wireless_protocols=[],
		)
		labels = [row["spec_label"] for row in enrich(controller)]
		for gone in (
			"Amp Max Load",
			"Wattage Max Load",
			"Current Load",
			"Power per Channel",
			"Output Power",
			"Protection",
			"Operating Temperature",
			"Dimming Range",
			"Weight",
			"Mounting",
			"Wireless Protocols",
			"Zones",
			"Scenes",
		):
			self.assertNotIn(gone, labels)

	def test_zones_and_scenes_show_only_when_above_zero(self):
		rows = dict(rows_of(enrich(bled_5c(zones=4, scenes=8))))
		self.assertEqual(rows["Zones"], "4")
		self.assertEqual(rows["Scenes"], "8")
		labels = [row["spec_label"] for row in enrich(bled_5c(zones=0, scenes=0))]
		self.assertNotIn("Zones", labels)
		self.assertNotIn("Scenes", labels)

	def test_zones_and_scenes_come_between_wireless_and_dimming(self):
		labels = [row["spec_label"] for row in enrich(bled_5c(zones=4, scenes=8))]
		self.assertEqual(
			labels[labels.index("Wireless Protocols") : labels.index("Dimming Range") + 1],
			["Wireless Protocols", "Zones", "Scenes", "Dimming Range"],
		)

	def test_finish_lists_the_template_s_finish_options(self):
		rows = dict(rows_of(enrich(bled_5c(), template=template_with_finishes("Black", "White"))))
		self.assertEqual(rows["Finish"], "Black, White")
		self.assertNotIn("Finish", dict(rows_of(enrich(bled_5c()))))

	def test_finish_sits_between_mounting_and_dimensions(self):
		labels = [row["spec_label"] for row in enrich(bled_5c(), template=template_with_finishes("Black"))]
		self.assertEqual(labels[labels.index("Mounting") : labels.index("Dimensions") + 1], ["Mounting", "Finish", "Dimensions"])

	def test_channels_in_protocol_rows_print_before_the_protocol(self):
		controller = bled_5c(
			input_protocols=[Record(protocol="DMX512", channels=2)],
			output_protocols=[Record(protocol="PWM", channels=5), Record(protocol="DMX512", channels=0)],
		)
		rows = dict(rows_of(enrich(controller)))
		self.assertEqual(rows["Input Protocols"], "2CH DMX512")
		self.assertEqual(rows["Output Protocols"], "5CH PWM, DMX512")

	def test_a_controller_with_unset_temperatures_has_no_temperature_row(self):
		rows = [row["spec_label"] for row in enrich(bled_5c(operating_temp_min_c=0.0, operating_temp_max_c=0.0))]
		self.assertNotIn("Operating Temperature", rows)


class ControllerReadiness(unittest.TestCase):
	"""A controller with no zones is ready: its Zones row is simply left out (owner, 2026-12-03)."""

	def issues(self, **overrides):
		from illumenate_lighting.illumenate_lighting.api.authoring_contract import record_issues

		record = dict(
			item="BLED-PWM-5C-SF",
			controller_type="Wireless Receiver",
			mounting_type="Surface",
			input_voltage_type="VDC",
			input_voltage_min=12,
			input_voltage_max=24,
			channels=5,
			zones=0,
			input_protocols=[{"protocol": "Bluetooth Mesh"}],
			output_protocols=[{"protocol": "PWM"}],
		)
		record.update(overrides)
		return record_issues("ilL-Spec-Controller", record)

	def test_zero_zones_is_not_an_issue(self):
		self.assertEqual([issue for issue in self.issues(zones=0) if issue["field"] == "zones"], [])
		self.assertEqual([issue for issue in self.issues(zones=None) if issue["field"] == "zones"], [])

	def test_the_other_numeric_checks_still_apply(self):
		fields = [issue["field"] for issue in self.issues(channels=0, input_voltage_min=0)]
		self.assertIn("channels", fields)
		self.assertIn("input_voltage_min", fields)


class ControllerLabels(unittest.TestCase):
	def test_new_labels_are_managed_and_available_models_is_skipped(self):
		with load_service(CALCULATIONS) as (module, _):
			for label in (
				"Input Protocols",
				"Output Protocols",
				"Amp Max Load",
				"Wattage Max Load",
				"Current Load",
				"Power per Channel",
				"Output Power",
				"Wireless Protocols",
				"Zones",
				"Scenes",
				"Dimming Range",
				"Protection",
				"Mounting",
				"Finish",
				"Weight",
				"Available Models",
				# The old names stay managed so a row saved under them is rebuilt away.
				"Input Signal",
				"Output Protocol",
			):
				self.assertIn(label, module.MANAGED_LABELS)
			self.assertEqual(module.SKIPPED_LINKED_ROWS["Controller"], ("Available Models",))


if __name__ == "__main__":
	unittest.main()
