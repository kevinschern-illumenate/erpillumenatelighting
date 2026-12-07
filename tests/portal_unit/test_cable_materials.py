"""DC jack leaders: the stocked 24" pigtail, or wire cut to length plus a jack."""

import unittest
from unittest.mock import MagicMock

from test_fixture_fulfillment import ITEMS as FULFILLMENT_ITEMS
from test_fixture_fulfillment import fake_db
from test_services import ROOT, Record, load_service

PIGTAIL_MM = 610  # supplier spec: 610 mm 20AWG pigtail

ITEMS = {
	"FML-2C-DC-F": Record(
		stock_uom="Ea",
		disabled=0,
		ill_cable_assembly_length_mm=PIGTAIL_MM,
		ill_cable_custom_wire_item="FML-2C-BK",
		ill_cable_custom_connector_item="DC-F",
	),
	"FML-2C-BK": Record(stock_uom="Inch", disabled=0),
	"DC-F": Record(stock_uom="Ea", disabled=0),
	"FML-2C-5": Record(stock_uom="Ea", disabled=0, ill_cable_assembly_length_mm=1524),
}


def item_lookup(items):
	def get_value(doctype, name, fields=None, as_dict=False, **kwargs):
		return items.get(name) if doctype == "Item" else None

	return MagicMock(side_effect=get_value)


def row(code, qty, uom):
	return {"item_code": code, "qty": qty, "uom": uom, "stock_uom": uom}


class CableRows(unittest.TestCase):
	def setUp(self):
		self.ctx = load_service(ROOT + ".api.cable_materials")
		self.module, self.frappe = self.ctx.__enter__()
		self.frappe.db.get_value = item_lookup(ITEMS)

	def tearDown(self):
		self.ctx.__exit__(None, None, None)

	def test_stock_length_uses_one_pigtail_including_inch_entry_rounding(self):
		# The portal stores round(24 * 25.4) = 610 mm; the leader map says 609 mm.
		for mm in (609, 609.6, 610):
			self.assertEqual(self.module.cable_rows("FML-2C-DC-F", mm), [row("FML-2C-DC-F", 1, "Ea")])

	def test_any_other_length_is_wire_cut_to_length_plus_one_jack(self):
		rows = self.module.cable_rows("FML-2C-DC-F", 3048)  # 10 ft
		self.assertEqual(rows, [row("FML-2C-BK", 120, "Inch"), row("DC-F", 1, "Ea")])
		shorter = self.module.cable_rows("FML-2C-DC-F", 305)
		self.assertEqual([r["item_code"] for r in shorter], ["FML-2C-BK", "DC-F"])

	def test_bulk_wire_and_plain_assemblies_are_unchanged(self):
		self.assertEqual(self.module.cable_rows("FML-2C-BK", 254), [row("FML-2C-BK", 10, "Inch")])
		self.assertEqual(self.module.cable_rows("FML-2C-5", 1524), [row("FML-2C-5", 1, "Ea")])
		with self.assertRaisesRegex(ValueError, "exact fixed-length assembly"):
			self.module.cable_rows("FML-2C-5", 3048)

	def test_disabled_jack_or_wire_is_refused(self):
		items = {**ITEMS, "DC-F": Record(stock_uom="Ea", disabled=1)}
		self.frappe.db.get_value = item_lookup(items)
		with self.assertRaisesRegex(ValueError, "missing or disabled"):
			self.module.cable_rows("FML-2C-DC-F", 3048)
		# The stocked pigtail itself does not need the jack.
		self.assertEqual(self.module.cable_rows("FML-2C-DC-F", 610), [row("FML-2C-DC-F", 1, "Ea")])

	def test_jumpers_use_the_leaders_plain_wire(self):
		self.assertEqual(self.module.jumper_item("FML-2C-DC-F"), "FML-2C-BK")
		self.assertEqual(self.module.jumper_item("FML-2C-BK"), "FML-2C-BK")
		self.assertIsNone(self.module.jumper_item(None))


class Manifest(unittest.TestCase):
	def fixture(self, leader_mm, jumper_mm=0):
		return Record(
			is_multi_segment=1,
			leader_item="FML-2C-DC-F",
			segments=[
				Record(
					segment_index=1,
					start_leader_len_mm=leader_mm,
					start_leader_item="FML-2C-DC-F",
					end_jumper_item="FML-2C-BK",
					end_jumper_len_mm=jumper_mm,
				)
			],
			runs=[Record(run_index=1, leader_item="FML-2C-DC-F", leader_len_mm=leader_mm)],
		)

	def test_pigtail_cut_keeps_the_plain_manifest_shape(self):
		with load_service(ROOT + ".api.linear_build") as (engine, frappe):
			frappe.db.get_value = item_lookup(ITEMS)
			cuts = engine.cable_manifest(self.fixture(610))
			self.assertNotIn("components", cuts[0])
			self.assertEqual((cuts[0]["item_code"], cuts[0]["qty"], cuts[0]["stock_uom"]), ("FML-2C-DC-F", 1, "Ea"))
			self.assertEqual(engine.cable_bom_rows(cuts), [row("FML-2C-DC-F", 1, "Ea")])

	def test_custom_length_lead_puts_wire_and_jack_on_the_bom(self):
		with load_service(ROOT + ".api.linear_build") as (engine, frappe):
			frappe.db.get_value = item_lookup(ITEMS)
			cuts = engine.cable_manifest(self.fixture(3048, jumper_mm=254))
			self.assertEqual(cuts[0]["item_code"], "FML-2C-DC-F")
			self.assertEqual(cuts[0]["components"], [row("FML-2C-BK", 120, "Inch"), row("DC-F", 1, "Ea")])
			self.assertEqual(
				engine.cable_bom_rows(cuts),
				[row("DC-F", 1, "Ea"), row("FML-2C-BK", 130, "Inch")],
			)

	def test_work_order_traveler_names_the_wire_and_jack(self):
		with load_service(ROOT + ".api.linear_build") as (engine, frappe):
			frappe.db.get_value = item_lookup(ITEMS)
			cuts = engine.cable_manifest(self.fixture(3048))
		with load_service(ROOT + ".api.build_artifacts") as (artifacts, _):
			with load_service(ROOT + ".api.manufacturing_order", {ROOT + ".api.build_artifacts": artifacts}) as (
				orders,
				_,
			):
				text = orders.traveler({"cables": cuts})
		self.assertIn("build 3048 mm from FML-2C-BK x 120.0 Inch + DC-F x 1 Ea", text)


class ShipInPieces(unittest.TestCase):
	def test_each_light_engine_gets_a_built_dc_lead_and_the_kit_excludes_it(self):
		items = {**FULFILLMENT_ITEMS, **ITEMS}
		with load_service(ROOT + ".api.fixture_fulfillment") as (module, frappe):
			fake_db(frappe)
			lookup = frappe.db.get_value.side_effect

			def get_value(doctype, name, field=None, as_dict=False, **kwargs):
				if doctype == "Item" and name in ITEMS:
					return items[name] if as_dict else items[name].get(field)
				return lookup(doctype, name, field, as_dict, **kwargs)

			frappe.db.get_value = MagicMock(side_effect=get_value)
			fixture = Record(
				fixture_template="AX01",
				profile_item="PROFILE",
				lens_item="LENS",
				runs=[Record(run_index=1, run_len_mm=5000), Record(run_index=2, run_len_mm=4742)],
				segments=[],
				tape_cut_length_mm=9742,
			)
			cables = [
				{
					"key": "feed-1",
					"role": "leader",
					"item_code": "FML-2C-DC-F",
					"length_mm": 3048,
					"components": [row("FML-2C-BK", 120, "Inch"), row("DC-F", 1, "Ea")],
				}
			]
			components = [
				row("TAPE", 9742 / 25.4, "Inch"),
				row("PROFILE", 1, "Ea"),
				row("FML-2C-BK", 120, "Inch"),
				row("DC-F", 1, "Ea"),
			]
			block, _ = module.plan(
				fixture, {"user_segments": [{"user_segment_index": 1, "profile_cut_len_mm": 9742}]},
				components, cables, "TAPE",
			)
		self.assertEqual(block["mode"], module.SHIP_PIECES)
		self.assertNotIn("DC-F", [r["item_code"] for r in block["kit"]])
		self.assertNotIn("FML-2C-BK", [r["item_code"] for r in block["kit"]])
		for engine in block["light_engines"]:
			codes = {r["item_code"]: r["qty"] for r in engine["components"]}
			self.assertEqual(codes["DC-F"], 1)
			self.assertAlmostEqual(codes["FML-2C-BK"], 120)


class LeaderMap(unittest.TestCase):
	ROWS = (
		Record(leader_item="FML-2C-BK", power_feed_type="Soldered-End", environment_rating=None),
		Record(leader_item="FML-2C-DC-F", power_feed_type="DC-Jack", environment_rating=None),
	)

	def template(self, *feeds, default=None):
		return Record(
			allowed_options=[
				Record(option_type="Power Feed Type", power_feed_type=f, is_active=1, is_default=int(f == default))
				for f in feeds
			]
		)

	def test_chosen_feed_uses_its_own_cable(self):
		with load_service(ROOT + ".api.configurator_engine") as (engine, _):
			template = self.template("Soldered-End", "DC-Jack")
			for feed, item in (("DC-Jack", "FML-2C-DC-F"), ("Soldered-End", "FML-2C-BK")):
				for rows in (self.ROWS, list(reversed(self.ROWS))):
					self.assertEqual(engine._pick_leader_item(rows, "Dry", feed, template), item)

	def test_chosen_feed_without_a_map_row_never_borrows_another_cable(self):
		with load_service(ROOT + ".api.configurator_engine") as (engine, _):
			self.assertIsNone(
				engine._pick_leader_item(self.ROWS[:1], "Dry", "DC-Jack", self.template("Soldered-End", "DC-Jack"))
			)

	def test_no_feed_chosen_uses_the_template_default_feed(self):
		with load_service(ROOT + ".api.configurator_engine") as (engine, _):
			rows = list(reversed(self.ROWS))  # DC-Jack row first
			self.assertEqual(engine._pick_leader_item(rows, "Dry", None, self.template("Soldered-End", "DC-Jack")), "FML-2C-BK")
			self.assertEqual(
				engine._pick_leader_item(self.ROWS, "Dry", None, self.template("Soldered-End", "DC-Jack", default="DC-Jack")),
				"FML-2C-DC-F",
			)


if __name__ == "__main__":
	unittest.main()
