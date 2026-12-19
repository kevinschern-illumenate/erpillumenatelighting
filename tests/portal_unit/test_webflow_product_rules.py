"""Webflow Product rules of 2026-11-05 (plan 4.17): features, 16:9 and power supply links."""

import json
import unittest

from test_services import ROOT, load_service

MODULE = ROOT + ".webflow_product_rules"


class Features(unittest.TestCase):
	def test_rows_become_the_features_json_in_order(self):
		with load_service(MODULE) as (module, _frappe):
			value = module.features_json(
				[
					{"title": " IDEAL FOR ", "description": "Coves"},
					{"title": "", "description": ""},
					{"title": "FINISH", "description": None},
				]
			)
		self.assertEqual(
			json.loads(value),
			[{"title": "IDEAL FOR", "description": "Coves"}, {"title": "FINISH", "description": ""}],
		)

	def test_no_rows_clear_features(self):
		with load_service(MODULE) as (module, _frappe):
			self.assertIsNone(module.features_json([]))

	def test_existing_json_is_read_back_into_rows(self):
		with load_service(MODULE) as (module, _frappe):
			self.assertEqual(
				module.feature_rows('[{"title": "A", "description": "B"}, "C"]'),
				[{"title": "A", "description": "B"}, {"title": "C", "description": ""}],
			)
			self.assertEqual(module.feature_rows(None), [])
			self.assertIsNone(module.feature_rows("{not json"))
			self.assertIsNone(module.feature_rows("[1, 2]"))


class AspectRatio(unittest.TestCase):
	def test_16_9_within_one_percent(self):
		with load_service(MODULE) as (module, _frappe):
			self.assertTrue(module.is_16_9(1920, 1080))
			self.assertTrue(module.is_16_9(1919, 1080))
			self.assertFalse(module.is_16_9(1600, 1200))
			self.assertTrue(module.is_16_9(0, 0))


class PowerSupplyLinks(unittest.TestCase):
	def test_calculated_rows_are_replaced_and_hand_rows_kept(self):
		with load_service(MODULE) as (module, _frappe):
			rows = [
				{"related_product": "ps-old", "relationship_type": "Recommended With", "is_calculated": 1},
				{"related_product": "ps-hand", "relationship_type": "Recommended With", "is_calculated": 0},
				{"related_product": "tape-b", "relationship_type": "Recommended With", "is_calculated": 1},
				{"related_product": "ps-univ", "relationship_type": "Works With", "is_calculated": 0},
			]
			result = module.calculated_compatibility(
				rows, ["ps-univ", "ps-hand"], {"ps-old", "ps-hand", "ps-univ"}
			)
		self.assertEqual(
			[(r["related_product"], r["relationship_type"], r["is_calculated"]) for r in result],
			[
				("ps-hand", "Recommended With", 0),
				# A reverse row on a power supply (pointing at a tape) is not this product's to manage.
				("tape-b", "Recommended With", 1),
				("ps-univ", "Works With", 0),
				("ps-univ", "Recommended With", 1),
			],
		)


class KitTapeLinks(unittest.TestCase):
	"""An Extrusion Kit's Compatible Tapes become calculated Recommended With rows (owner,
	2026-12-16): each tape template's own Webflow Product, only when it is Published on
	Webflow (owner, 2026-12-16)."""

	def test_kit_tapes_are_recommended(self):
		import types
		from unittest.mock import MagicMock

		supplies = types.ModuleType(ROOT + ".template_power_supplies")
		supplies.DOCTYPES = ("ilL-Fixture-Template",)
		supplies.power_supply_products = lambda part_numbers: ([], [])
		supplies.power_supply_product_names = lambda: {"ps-univ"}
		package = types.ModuleType(ROOT)
		package.template_power_supplies = supplies
		extras = {ROOT: package, ROOT + ".template_power_supplies": supplies}
		with load_service(MODULE, extras) as (module, frappe):
			tables = {
				"ilL-Child-Kit-Compatible-Tape": ["LED-HD-SW", "COB-SD-SW", "NO-PRODUCT", "LED-HD-SW"],
				"ilL-Webflow-Product": ["led-hd-sw", "cob-sd-sw", "led-old"],
			}
			published = ["led-hd-sw"]

			def get_all(doctype, **kw):
				if (kw.get("filters") or {}).get("webflow_status") == "Published":
					return [name for name in published if name in kw["filters"]["name"][1]]
				return tables.get(doctype, [])

			frappe.get_all = MagicMock(side_effect=get_all)
			products = {"LED-HD-SW": "led-hd-sw", "COB-SD-SW": "cob-sd-sw"}
			frappe.db.get_value = MagicMock(side_effect=lambda doctype, name, field: products.get(name))
			frappe.db.exists = MagicMock(return_value=True)
			frappe.msgprint = MagicMock()
			module.linked_template = lambda doc: ("ilL-Extrusion-Kit-Template", "KIT-RA01")
			rows = [
				{"related_product": "led-old", "relationship_type": "Recommended With", "is_calculated": 1},
				# cob-sd-sw is not Published, so its old calculated row goes.
				{"related_product": "cob-sd-sw", "relationship_type": "Recommended With", "is_calculated": 1},
				{
					"related_product": "hand-picked",
					"relationship_type": "Recommended With",
					"is_calculated": 0,
				},
			]
			doc = types.SimpleNamespace(name="kit-ra01", get=lambda field: rows, set=MagicMock())
			module.recommend_power_supplies(doc)
		result = doc.set.call_args.args[1]
		self.assertEqual(
			[(r["related_product"], r["relationship_type"], r["is_calculated"]) for r in result],
			[
				("hand-picked", "Recommended With", 0),
				("led-hd-sw", "Recommended With", 1),
			],
		)
		# The tape template without a Webflow Product is named.
		self.assertIn("NO-PRODUCT", frappe.msgprint.call_args.args[0])


class TapeKitLinks(unittest.TestCase):
	"""A tape's product lists the Published kits whose Compatible Tapes name the tape
	(owner, 2026-12-19); each side calculates its own rows, so the mirror skips them."""

	def test_tape_lists_published_kits(self):
		import types
		from unittest.mock import MagicMock

		supplies = types.ModuleType(ROOT + ".template_power_supplies")
		supplies.DOCTYPES = ("ilL-Fixture-Template",)
		supplies.power_supply_products = lambda part_numbers: ([], [])
		supplies.power_supply_product_names = lambda: {"ps-univ"}
		package = types.ModuleType(ROOT)
		package.template_power_supplies = supplies
		extras = {ROOT: package, ROOT + ".template_power_supplies": supplies}
		with load_service(MODULE, extras) as (module, frappe):
			published = ["kit-a", "kit-b"]

			def get_all(doctype, **kw):
				filters = kw.get("filters") or {}
				if filters.get("webflow_status") == "Published":
					return [name for name in published if name in filters["name"][1]]
				if filters.get("kit_template"):
					return ["kit-a", "kit-b", "kit-draft", "kit-old"]
				if doctype == "ilL-Child-Kit-Compatible-Tape":
					return ["KIT-A", "KIT-A", "KIT-B", "KIT-DRAFT"]
				return []

			frappe.get_all = MagicMock(side_effect=get_all)
			kits = {"KIT-A": "kit-a", "KIT-B": "kit-b", "KIT-DRAFT": "kit-draft"}
			frappe.db.get_value = MagicMock(side_effect=lambda doctype, name, field: kits.get(name))
			frappe.db.exists = MagicMock(return_value=True)
			frappe.msgprint = MagicMock()
			module.linked_template = lambda doc: ("ilL-Tape-Neon-Template", "COB-SD-FS")
			rows = [
				{"related_product": "kit-old", "relationship_type": "Recommended With", "is_calculated": 1},
				{"related_product": "kit-b", "relationship_type": "Recommended With", "is_calculated": 0},
				{"related_product": "cob-sd-sw", "relationship_type": "Alternative To", "is_calculated": 0},
			]
			doc = types.SimpleNamespace(name="cob-sd-fs", get=lambda field: rows, set=MagicMock())
			module.recommend_power_supplies(doc)
			both = module.calculated_both_ways
		result = doc.set.call_args.args[1]
		self.assertEqual(
			[(r["related_product"], r["relationship_type"], r["is_calculated"]) for r in result],
			[
				("kit-b", "Recommended With", 0),
				("cob-sd-sw", "Alternative To", 0),
				("kit-a", "Recommended With", 1),
			],
		)
		frappe.msgprint.assert_not_called()
		kit, tape, fixture = {"kit_template": "K"}, {"tape_neon_template": "T"}, {"fixture_template": "F"}
		self.assertTrue(both(kit, tape))
		self.assertTrue(both(tape, kit))
		self.assertFalse(both(fixture, tape))
		self.assertFalse(both(kit, kit))


if __name__ == "__main__":
	unittest.main()
