"""DC jack leaders on LED Tape, COB Tape and LED Neon: feed-type leader lookup,
the stocked 24" pigtail or wire cut to length plus a jack, and part numbers."""

import unittest
from unittest.mock import MagicMock

from test_services import ROOT, Record, load_service

ITEMS = {
	"TAPE": Record(stock_uom="Inch", disabled=0),
	"FML-2C-BK": Record(stock_uom="Inch", disabled=0),
	"FML-2C-DC-F": Record(
		stock_uom="Ea",
		disabled=0,
		ill_cable_assembly_length_mm=610,
		ill_cable_custom_wire_item="FML-2C-BK",
		ill_cable_custom_connector_item="DC-F",
	),
	"DC-F": Record(stock_uom="Ea", disabled=0),
}
MAP = [
	Record(tape_spec="SPEC", power_feed_type="Soldered-End", leader_item="FML-2C-BK", environment_rating=None),
	Record(tape_spec="SPEC", power_feed_type="DC-Jack", leader_item="FML-2C-DC-F", environment_rating=None),
]
OFFERED = [
	Record(power_feed_type="Soldered-End", is_default=0, idx=1),
	Record(power_feed_type="DC-Jack", is_default=0, idx=2),
]
CODES = {"Soldered-End": "E", "DC-Jack": "D"}


def get_value(doctype, name, field=None, as_dict=False, **kwargs):
	if doctype == "Item":
		item = ITEMS.get(name)
		if item is None or as_dict or isinstance(field, list):
			return item
		return item.get(field)
	if doctype == "ilL-Attribute-Power Feed Type":
		return CODES.get(name)
	return None


def get_all(doctype, filters=None, **kwargs):
	filters = filters or {}
	if doctype == "ilL-Rel-Leader-Cable-Map":
		return [r for r in MAP if r.tape_spec == filters.get("tape_spec")]
	if doctype == "ilL-Child-Tape-Neon-Allowed-Option":
		return list(OFFERED) if filters.get("parent") == "led-hd-sw" else []
	return []


def wire_frappe(frappe):
	frappe.db.get_value = MagicMock(side_effect=get_value)
	frappe.get_all = MagicMock(side_effect=get_all)


def row(code, qty, uom, role=None):
	value = {"item_code": code, "qty": qty, "uom": uom, "stock_uom": uom}
	if role:
		value["role"] = role
	return value


class LeaderForFeed(unittest.TestCase):
	def setUp(self):
		self.ctx = load_service(ROOT + ".api.cable_materials")
		self.module, frappe = self.ctx.__enter__()
		wire_frappe(frappe)

	def tearDown(self):
		self.ctx.__exit__(None, None, None)

	def test_the_chosen_feed_picks_its_mapped_leader(self):
		pick = self.module.leader_for_feed
		self.assertEqual(pick("SPEC", "DC-Jack", "FML-2C-BK"), "FML-2C-DC-F")
		self.assertEqual(pick("SPEC", "Soldered-End", "FML-2C-BK"), "FML-2C-BK")

	def test_no_feed_or_an_unmapped_spec_keeps_the_spec_leader(self):
		pick = self.module.leader_for_feed
		self.assertEqual(pick("SPEC", None, "FML-2C-BK"), "FML-2C-BK")
		self.assertEqual(pick("OTHER-SPEC", "DC-Jack", "FML-2C-WH"), "FML-2C-WH")

	def test_a_mapped_spec_never_borrows_another_feeds_cable(self):
		MAP.append(Record(tape_spec="ONLY-SOLDERED", power_feed_type="Soldered-End", leader_item="FML-2C-BK"))
		self.addCleanup(MAP.pop)
		with self.assertRaisesRegex(ValueError, "No leader cable is mapped for power feed 'DC-Jack'"):
			self.module.leader_for_feed("ONLY-SOLDERED", "DC-Jack", "FML-2C-BK")


class Manifest(unittest.TestCase):
	def result(self, lead_in, jumper_in=0):
		segments = [
			{
				"manufacturable_length_mm": 914.4,
				"start_lead_length_inches": lead_in,
				"end_feed_length_inches": jumper_in,
				"end_type": "Jumper" if jumper_in else "Endcap",
				"runs_count": 1,
			}
		]
		if jumper_in:
			segments.append(
				{
					"manufacturable_length_mm": 304.8,
					"start_lead_length_inches": jumper_in,
					"end_feed_length_inches": 0,
					"end_type": "Endcap",
					"runs_count": 1,
				}
			)
		return {
			"selections": {"feed_type": "DC-Jack"},
			"resolved_items": {"tape_item": "TAPE", "leader_cable_item": "FML-2C-DC-F", "driver_plan": {}},
			"computed": {"segments": segments},
		}

	def manifest(self, result):
		with load_service(ROOT + ".api.tape_neon_build") as (engine, frappe):
			wire_frappe(frappe)
			return engine.physical_manifest(result)

	def test_a_24_inch_dc_lead_is_one_stocked_pigtail(self):
		components, cables = self.manifest(self.result(24))
		self.assertIn(row("FML-2C-DC-F", 1, "Ea", "leader"), components)
		self.assertNotIn("components", cables[0])
		self.assertEqual((cables[0]["item_code"], cables[0]["qty"]), ("FML-2C-DC-F", 1))

	def test_any_other_dc_lead_is_wire_cut_to_length_plus_one_jack(self):
		components, cables = self.manifest(self.result(120))
		leads = [r for r in components if r["role"] == "leader"]
		self.assertEqual(leads, [row("FML-2C-BK", 120, "Inch", "leader"), row("DC-F", 1, "Ea", "leader")])
		self.assertEqual(cables[0]["item_code"], "FML-2C-DC-F")
		self.assertEqual(cables[0]["components"], leads)

	def test_jumpers_are_plain_wire_not_jack_pigtails(self):
		components, cables = self.manifest(self.result(24, jumper_in=12))
		jumper = next(c for c in cables if c["role"] == "jumper")
		self.assertEqual(jumper["item_code"], "FML-2C-BK")
		self.assertAlmostEqual(jumper["qty"], 12)
		self.assertNotIn("DC-F", [r["item_code"] for r in components])


class TemplateFeed(unittest.TestCase):
	def service(self):
		ctx = load_service(ROOT + ".api.tape_neon_configurator")
		service, frappe = ctx.__enter__()
		self.addCleanup(ctx.__exit__, None, None, None)
		wire_frappe(frappe)
		return service

	def test_default_feed_keeps_numbers_and_dc_jack_marks_them(self):
		service = self.service()
		spec = Record(name="SPEC", leader_cable_item="FML-2C-BK")
		self.assertEqual(
			service._resolve_feed_leader("led-hd-sw", {"feed_type": "Soldered-End"}, spec), ("FML-2C-BK", "")
		)
		self.assertEqual(
			service._resolve_feed_leader("led-hd-sw", {"feed_type": "DC-Jack"}, spec), ("FML-2C-DC-F", "D")
		)
		self.assertEqual(service._resolve_feed_leader("led-hd-sw", {}, spec), ("FML-2C-BK", ""))

	def test_a_feed_the_template_does_not_offer_is_refused(self):
		service = self.service()
		spec = Record(name="SPEC", leader_cable_item="FML-2C-BK")
		with self.assertRaisesRegex(ValueError, "not offered on this template"):
			service._resolve_feed_leader("led-hd-sw", {"feed_type": "Press-Fit"}, spec)

	def test_neon_and_jumpered_part_numbers_carry_a_non_default_feed_code(self):
		service = self.service()
		service._spec_item_code = lambda spec: "NON-PNC"
		service._offering_codes = lambda sel, spec, offering: []
		service._get_feed_direction_code = lambda direction: "E"
		seg = {"segment_index": 1, "manufacturable_length_in": 150, "start_feed_direction": "End", "start_lead_length_inches": 24}
		self.assertEqual(service._build_neon_part_number({}, None, None, [seg]), "NON-PNC-150-E2-C")
		self.assertEqual(service._build_neon_part_number({}, None, None, [seg], feed_code="D"), "NON-PNC-150-DE2-C")
		jumpered = service._build_neon_part_number({}, None, None, [seg, {**seg, "segment_index": 2}], feed_code="D")
		self.assertRegex(jumpered, r"^NON-PNC-300-D-J\([0-9A-F]{4}\)$")
		plain = service._build_neon_part_number({}, None, None, [seg, {**seg, "segment_index": 2}])
		self.assertRegex(plain, r"^NON-PNC-300-J\([0-9A-F]{4}\)$")


class RawSalesOrderLines(unittest.TestCase):
	def test_neon_dc_lead_and_jumper_lines(self):
		class Order:
			def __init__(self):
				self.items = []

			def append(self, field, value):
				line = Record(value)
				self.items.append(line)
				return line

		with load_service(ROOT + ".api.tape_neon_configurator") as (service, frappe):
			wire_frappe(frappe)
			order = Order()
			config = {
				"product_category": "LED Neon",
				"resolved_items": {"tape_item": "TAPE", "leader_cable_item": "FML-2C-DC-F"},
				"computed": {
					"segments": [
						{"segment_index": 1, "start_lead_length_inches": 120, "manufacturable_length_in": 36, "end_feed_length_inches": 12},
						{"segment_index": 2, "start_lead_length_inches": 24, "manufacturable_length_in": 12},
					]
				},
			}
			service.create_tape_neon_so_lines(order, Record(), config, qty_multiplier=2)
		lines = [(i.item_code, round(i.qty, 6)) for i in order.items]
		self.assertEqual(
			lines,
			[
				("FML-2C-BK", 240), ("DC-F", 2),  # 120" custom lead: wire + jack
				("TAPE", 72),
				("FML-2C-BK", 24),  # jumper: plain wire
				("FML-2C-DC-F", 2),  # 24" lead: stocked pigtail
				("TAPE", 24),
			],
		)


if __name__ == "__main__":
	unittest.main()
