"""Pixel light engines take a supply by voltage: their data protocol comes from the pixel controller."""

import types
import unittest
from unittest.mock import MagicMock, patch

from test_fixture_groups import request as group_request
from test_services import ROOT, Record, load_service

PIXEL_PACKAGE = "Color Changing Pixel"
SUPPLY = {
	"item_code": "PS-96",
	"outputs_count": 1,
	"priority": 0,
	"cost": 10,
	"max_wattage": 96,
	"max_wattage_per_output": 96,
	"usable_load_factor": 0.8,
}


def tape(protocol="SPI", package=PIXEL_PACKAGE, **values):
	return Record(
		doctype="ilL-Spec-LED Tape",
		input_voltage="24VDC",
		input_protocol=protocol,
		led_package=package,
		**values,
	)


def pixel_flags(frappe):
	def get_value(doctype, name, field, *args, **kwargs):
		if (doctype, field) != ("ilL-Attribute-LED Package", "is_pixel"):
			raise AssertionError((doctype, name, field))
		return 1 if name == PIXEL_PACKAGE else 0

	frappe.db.get_value.side_effect = get_value


def recorder():
	"""A driver catalog that records what output protocol each caller asked for."""
	return types.SimpleNamespace(
		candidates=MagicMock(return_value=([SUPPLY], {"PS-96": {"name": "PS-96"}})),
		catalog_candidates=MagicMock(return_value=([], {})),
	)


class TapeAndNeon(unittest.TestCase):
	def plan(self, spec):
		"""Plan a supply through the real catalog, against an ordinary PWM-output power supply."""

		def get_all(doctype, **kwargs):
			if doctype == "ilL-Rel-Driver-Eligibility":
				return [Record(driver_spec="PS-96", priority=0)]
			if doctype == "ilL-Spec-Driver":
				return [
					Record(
						name="PS-96",
						item="PS-96",
						cost=10,
						voltage_output="24VDC",
						output_type="Constant Voltage",
						output_protocol="PWM",
						max_wattage=96,
						max_wattage_per_output=96,
						usable_load_factor=0.8,
						outputs_count=1,
						independent_outputs_count=1,
					)
				]
			return []

		with load_service(ROOT + ".api.driver_catalog") as (catalog, catalog_frappe):
			catalog_frappe.get_all.side_effect = get_all
			with load_service(ROOT + ".api.tape_neon_power", {ROOT + ".api.driver_catalog": catalog}) as (
				power,
				frappe,
			):
				pixel_flags(frappe)
				frappe.get_doc.return_value = spec
				return power.select_plan("led-hd-px16", 1, 20, Record(tape_spec="PX16"))[0]

	def test_pixel_tape_takes_an_ordinary_supply_at_its_voltage(self):
		for protocol in ("SPI", "DMX512"):
			with self.subTest(protocol):
				self.assertEqual(self.plan(tape(protocol))["drivers"][0]["driver_item"], "PS-96")

	def test_other_tape_still_has_to_match_the_supply_protocol(self):
		with self.assertRaises(ValueError):
			self.plan(tape("SPI", package="Static White"))


class OtherCallers(unittest.TestCase):
	def test_linear_run_limit(self):
		catalog = recorder()
		with load_service(ROOT + ".api.linear_power", {ROOT + ".api.driver_catalog": catalog}) as (
			linear,
			frappe,
		):
			pixel_flags(frappe)
			frappe.get_doc.return_value = tape()
			linear.run_watt_limit("TPL", Record(tape_spec="PX16"))
		self.assertIsNone(catalog.candidates.call_args.args[3])

	def test_run_groups(self):
		def preview(_request, geometry):
			return {
				"build": {"engine_version": "fixture-2", "components": [], "cables": []},
				"pricing_inputs": {},
				"circuits": [{"run_key": "1", "watts": 3}],
				"voltage": "24VDC",
				"output_protocol": "SPI",
				"supply_protocol": None,
				"unit_msrp": 50,
			}

		catalog = recorder()
		extras = {
			ROOT + ".api.driver_catalog": catalog,
			ROOT + ".api.tape_neon_build": types.SimpleNamespace(
				item_row=lambda item, qty, role: {
					"item_code": item,
					"qty": qty,
					"stock_uom": "Nos",
					"uom": "Nos",
					"role": role,
				}
			),
			ROOT + ".api.tape_neon_pricing": types.SimpleNamespace(selling_amount=lambda item, qty: 20 * qty),
		}
		with load_service(ROOT + ".api.fixture_group_configurator", extras) as (engine, frappe):
			frappe.get_doc.return_value = Record(is_active=1)
			with patch.object(engine, "_preview_member", side_effect=preview):
				group = engine.calculate(group_request())
		self.assertIsNone(catalog.candidates.call_args.args[3])
		self.assertEqual(group["build"]["power_plan"]["drivers"], [{"driver_item": "PS-96", "qty": 3}])

	def test_led_sheet_supplies(self):
		catalog = recorder()
		with load_service(ROOT + ".api.led_sheet_bundle") as (engine, frappe):
			pixel_flags(frappe)
			with patch.dict("sys.modules", {ROOT + ".api.driver_catalog": catalog}):
				with patch(ROOT + ".api.driver_catalog", catalog, create=True):
					engine._drivers("Snowfield", tape(), 20)
		self.assertIsNone(catalog.candidates.call_args.args[3])

	def test_publication_readiness(self):
		catalog = recorder()
		issues = []
		with load_service(ROOT + ".api.product_readiness") as (readiness, frappe):
			pixel_flags(frappe)
			frappe.get_doc.return_value = tape()
			with patch.dict("sys.modules", {ROOT + ".api.driver_catalog": catalog}):
				readiness._electrical_preflight(
					Record(doctype="ilL-Tape-Neon-Template", name="led-hd-px16"),
					[{"doctype": "ilL-Spec-LED Tape", "name": "PX16"}],
					lambda *args: issues.append(args),
				)
		self.assertEqual(issues, [])
		self.assertIsNone(catalog.candidates.call_args.args[3])


if __name__ == "__main__":
	unittest.main()
