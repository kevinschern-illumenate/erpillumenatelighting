"""Spec sheet payload v2: template and product kept apart, legacy view unchanged (plan 4.6)."""

import json
import types
import unittest
from pathlib import Path

from test_services import ROOT, load_service

APP = Path(__file__).resolve().parents[2] / "illumenate_lighting/illumenate_lighting"
LAYOUT = {"Section Break", "Column Break", "Tab Break", "HTML", "Button", "Fold", "Heading"}


class Row(dict):
	def __getattr__(self, key):
		return self.get(key)

	def as_dict(self):
		return dict(self)


class Doc(Row):
	def __init__(self, doctype, name, **values):
		super().__init__(values, name=name)
		self.doctype = doctype

	def __setattr__(self, key, value):
		self[key] = value

	def as_dict(self):
		return {
			"doctype": self.doctype,
			**{k: ([dict(r) for r in v] if isinstance(v, list) else v) for k, v in self.items()},
		}


def export_stub():
	"""Stand-in for api.webflow_export_v2 (its imports need a site): controller_temperature_text
	is tested in test_controller_spec_rows; here only its wiring is checked."""
	export = types.ModuleType(ROOT + ".api.webflow_export_v2")
	export.controller_temperature_text = lambda min_c, max_c: (
		f"{min_c:g}C to {max_c:g}C" if min_c not in (None, "") and max_c not in (None, "") and (min_c or max_c) else None
	)
	return {export.__name__: export}


class Payload(unittest.TestCase):
	def setUp(self):
		context = load_service(ROOT + ".spec_sheet_data", export_stub())
		self.module, self.frappe = context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)
		self.frappe.conf = {"illumenate_environment": "staging"}

	def test_every_webflow_product_field_has_an_owner(self):
		doc = json.loads((APP / "doctype/ill_webflow_product/ill_webflow_product.json").read_text())
		fields = {f["fieldname"] for f in doc["fields"] if f["fieldtype"] not in LAYOUT}
		owned = {field for field, _note in self.module.PRODUCT_FIELDS}
		classified = owned | set(self.module.MIRRORED) | set(self.module.NOT_LISTING)
		self.assertEqual(sorted(fields - classified), [], "classify new Webflow Product fields")
		self.assertEqual(sorted(classified - fields), [], "drop removed fields")
		self.assertFalse(owned & set(self.module.MIRRORED))

	def test_sections_keep_owners_apart_and_legacy_is_passed_through(self):
		template = Doc(
			"ilL-Extrusion-Kit-Template",
			"KIT-RA01",
			template_name="Rainier Kit",
			webflow_product="kit-ra01",
			specifications=[{"spec_label": "CRI", "spec_value": "90", "parent": "KIT-RA01", "idx": 1}],
			modified="x",
		)
		product = Doc(
			"ilL-Webflow-Product",
			"kit-ra01",
			product_slug="kit-ra01",
			webflow_status="Published",
			webflow_specifications=[{"spec_label": "CRI", "spec_value": "90"}],
			sync_targets=[Row(brand="illumenate", webflow_item_id="abc", sync_status="Synced")],
			sync_status="Pending",
		)
		legacy = {"name": "kit-ra01", "custom_webflow_status": "Published", "configurator_options": []}
		data = self.module.build(template, product, "illumenate", legacy)
		self.assertEqual(data["schema_version"], 2)
		self.assertEqual(data["context"]["environment"], "staging")
		self.assertEqual(data["template"]["specifications"], [{"spec_label": "CRI", "spec_value": "90"}])
		self.assertNotIn("modified", data["template"])
		self.assertNotIn("webflow_specifications", data["product"])
		self.assertEqual(data["product"]["webflow_status"], "Published")
		self.assertEqual(data["webflow"]["webflow_item_id"], "abc")
		self.assertEqual(data["webflow"]["sync_status"], "Synced")
		self.assertIs(data["legacy"], legacy)

	def test_led_packages_come_from_the_allowed_tape_offerings(self):
		calls = []

		def get_all(doctype, filters=None, pluck=None):
			calls.append((doctype, filters, pluck))
			return ["ilLumenate Static White", None, "ilLumenate Static White", "ilLumenate Dim to Warm"]

		self.frappe.get_all = get_all
		template = Doc(
			"ilL-Fixture-Template",
			"ILL-SH01-SW",
			allowed_tape_offerings=[Row(tape_offering="A"), Row(tape_offering="B"), Row(tape_offering=None)],
		)
		self.assertEqual(
			self.module.led_packages(template), ["ilLumenate Dim to Warm", "ilLumenate Static White"]
		)
		self.assertEqual(calls, [("ilL-Rel-Tape Offering", {"name": ["in", ["A", "B"]]}, "led_package")])
		self.assertEqual(self.module.led_packages(Doc("ilL-Fixture-Template", "X")), [])

	def test_tape_neon_led_packages_come_from_the_allowed_tape_specs(self):
		self.frappe.get_all = lambda doctype, filters=None, pluck=None: (
			["ilLumenate RGBW"] if doctype == "ilL-Spec-LED Tape" else []
		)
		template = Doc("ilL-Tape-Neon-Template", "non-cow-sw", allowed_tape_specs=[Row(tape_spec="S1")])
		self.assertEqual(self.module.led_packages(template), ["ilLumenate RGBW"])

	def test_mounting_accessories_are_the_map_rows_items_once_each(self):
		calls = []

		def get_all(doctype, filters=None, pluck=None, order_by=None):
			calls.append((doctype, filters, order_by))
			return ["ACC-COW-MC", "ACC-COW-CH-SV", "ACC-COW-MC", None]

		self.frappe.get_all = get_all
		self.frappe.db.get_value = lambda doctype, name, field: {"ACC-COW-MC": "Metal Mounting Clip"}.get(
			name
		)
		template = Doc("ilL-Tape-Neon-Template", "non-cow-sw")
		self.assertEqual(
			self.module.mounting_accessories(template),
			[
				{"code": "ACC-COW-MC", "label": "Metal Mounting Clip"},
				{"code": "ACC-COW-CH-SV", "label": "ACC-COW-CH-SV"},
			],
		)
		self.assertEqual(
			calls[0][1],
			{"template_type": "ilL-Tape-Neon-Template", "fixture_template": "non-cow-sw", "is_active": 1},
		)
		self.assertEqual(self.module.mounting_accessories(Doc("ilL-Driver-Template", "X")), [])

	def test_environment_ratings_are_the_allowed_tape_specs_ratings_and_codes(self):
		# Owner, 2026-12-02: the Dry/Damp/Wet Rated badges follow the IP Rating step.
		calls = []

		def get_all(doctype, filters=None, fields=None):
			calls.append((doctype, filters))
			return [Row(name="Dry", code="20"), Row(name="Wet", code="67"), Row(name="Damp", code=None)]

		self.frappe.get_all = get_all
		template = Doc(
			"ilL-Tape-Neon-Template",
			"led-hd-sw",
			allowed_tape_specs=[
				Row(tape_spec="A", environment_rating="Dry"),
				Row(tape_spec="B", environment_rating="Wet"),
				Row(tape_spec="C", environment_rating="Dry"),
				Row(tape_spec="D", environment_rating="Damp"),
			],
		)
		self.assertEqual(self.module.environment_ratings(template), {"Dry": "20", "Wet": "67"})
		self.assertEqual(calls, [("ilL-Attribute-Environment Rating", {"name": ["in", ["Damp", "Dry", "Wet"]]})])
		self.assertEqual(self.module.environment_ratings(Doc("ilL-Fixture-Template", "X")), {})

	def test_a_template_without_a_product(self):
		data = self.module.build(Doc("ilL-Driver-Template", "PS-UNIV"), None, "illumenate")
		self.assertIsNone(data["product"])
		self.assertIsNone(data["webflow"])
		self.assertIsNone(data["legacy"])

	def test_a_spec_sheet_is_only_for_the_templates_own_brand(self):
		self.frappe._ = lambda text: text
		template = Doc(
			"ilL-Extrusion-Kit-Template", "KIT-RA01", target_brands=[Row(brand="illumenate", enabled=1)]
		)
		self.assertEqual(self.module._brand(template), "illumenate")
		self.assertEqual(self.module._brand(template, "illumenate"), "illumenate")
		with self.assertRaises(ValueError):
			self.module._brand(template, "lighting_206")
		with self.assertRaises(ValueError):
			self.module._brand(Doc("ilL-Extrusion-Kit-Template", "KIT-RA02", target_brands=[]))

	def test_the_file_name_has_the_brand_and_keeps_brackets(self):
		name = self.module.spec_sheet_file_name
		kit = Doc(
			"ilL-Extrusion-Kit-Template",
			"KIT-RA01",
			display_name="Rainier [SF] Extrusion Kit",
			template_name="Rainier [SF]-6.5ft Extrusion Kit",
		)
		self.assertEqual(
			name(kit, "illumenate"), "ilLumenate Lighting_Rainier [SF] Extrusion Kit_Spec Sheet.pdf"
		)
		self.assertEqual(name(kit, "lighting_206"), "206 Lighting_Rainier [SF] Extrusion Kit_Spec Sheet.pdf")
		driver = Doc("ilL-Driver-Template", "PS-UNIV", display_name="", template_name="")
		self.assertEqual(name(driver, "illumenate"), "ilLumenate Lighting_PS-UNIV_Spec Sheet.pdf")
		odd = Doc("ilL-Driver-Template", "X", template_name='A/B: "C"  D')
		self.assertEqual(name(odd, "illumenate"), "ilLumenate Lighting_AB C D_Spec Sheet.pdf")

	def test_each_generation_gets_a_tag_in_the_file_name_and_on_the_sheet(self):
		from datetime import datetime

		kit = Doc("ilL-Extrusion-Kit-Template", "KIT-RA01", display_name="Rainier [AN] Extrusion Kit")
		names = self.module.spec_sheet_naming(
			kit, "illumenate", tag="c2174d", now=datetime(2026, 11, 4, 23, 30)
		)
		self.assertEqual(
			names["spec_sheet_file_name"],
			"ilLumenate Lighting_Rainier [AN] Extrusion Kit_Spec Sheet_C2174D.pdf",
		)
		self.assertEqual(
			names["spec_sheet_display_name"], "ilLumenate Lighting_Rainier [AN] Extrusion Kit_Spec Sheet.pdf"
		)
		self.assertEqual(names["spec_sheet_stamp"], "C2174D.110426")

	def test_the_ownership_table_names_each_field_once(self):
		fields = [row[0] for row in self.module.ownership_table()]
		self.assertEqual(len(fields), len(set(fields)))


if __name__ == "__main__":
	unittest.main()


class ControllerSeries(unittest.TestCase):
	def setUp(self):
		context = load_service(ROOT + ".spec_sheet_data", export_stub())
		self.module, self.frappe = context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)

	def test_series_details_for_a_controller_template(self):
		self.frappe.db.get_value.return_value = {"code": "BLED", "series_name": "Bluetooth Mesh Decoder"}
		self.assertEqual(
			self.module.series_details("BLED"),
			{"series_code": "BLED", "series_name": "Bluetooth Mesh Decoder"},
		)
		self.frappe.db.get_value.assert_called_once_with(
			"ilL-Attribute-Series", "BLED", ["code", "series_name"], as_dict=True
		)

	def test_series_details_empty_without_a_series_or_record(self):
		self.assertEqual(self.module.series_details(None), {})
		self.frappe.db.get_value.return_value = None
		self.assertEqual(self.module.series_details("GONE"), {})

	def test_only_a_controller_template_section_carries_the_series(self):
		self.frappe.db.get_value.return_value = {"code": "BLED", "series_name": "Bluetooth Mesh Decoder"}
		controller = self.module.template_section(
			Doc("ilL-Controller-Template", "BLED-PWM-5C-SF", series="BLED")
		)
		self.assertEqual(controller["series_code"], "BLED")
		self.assertEqual(controller["series_name"], "Bluetooth Mesh Decoder")
		fixture = self.module.template_section(Doc("ilL-Fixture-Template", "ILL-SH03-SW", series="SH03"))
		self.assertNotIn("series_code", fixture)

	def test_a_pre_assembled_fixture_sheet_carries_its_sku_series_code(self):
		def section(build_type):
			return self.module.template_section(
				Doc("ilL-Fixture-Template", "ILL-LNC-SW", build_type=build_type, sku_series_code="LIN-LNC-SW")
			)

		self.assertEqual(section("Pre-Assembled")["series_code"], "LIN-LNC-SW")
		self.assertNotIn("series_code", section("Built In-House"))

	def test_series_and_temperature_for_a_driver_template(self):
		self.frappe.db.get_value.return_value = {
			"code": "PS",
			"series_name": "AC to DC Constant Voltage Power Supply",
		}
		driver = self.module.template_section(
			Doc(
				"ilL-Driver-Template",
				"ILL-PS-24V",
				series="PS",
				operating_temp_min_c=-20,
				operating_temp_max_c=50,
			)
		)
		self.assertEqual(driver["series_code"], "PS")
		self.assertEqual(driver["series_name"], "AC to DC Constant Voltage Power Supply")
		self.assertEqual(driver["operating_temperature"], "-20C to 50C")
		unset = self.module.template_section(Doc("ilL-Driver-Template", "ILL-PS-12V"))
		self.assertEqual(unset["operating_temperature"], "")
		self.assertNotIn("series_code", unset)
