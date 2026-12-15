"""Standard sets (speed PDR B1, B2, B4): validation, seeding groups and where sets come from."""

import unittest
from types import SimpleNamespace

from illumenate_lighting.illumenate_lighting.catalog_studio import sets

DRIVER_SEED = next(seed for seed in sets.SEEDS if seed["id"] == "driver-list")
ENDCAP_SEED = next(seed for seed in sets.SEEDS if seed["id"] == "endcap-pattern")
FEED_SEED = next(seed for seed in sets.SEEDS if seed["id"] == "feed-lengths")


def drivers(template, specs, kind="ilL-Fixture-Template"):
	return [
		{
			"fixture_template": template,
			"template_type": kind,
			"driver_spec": spec,
			"is_allowed": 1,
			"is_active": 1,
		}
		for spec in specs
	]


def endcaps(template, family):
	return [
		{
			"fixture_template": template,
			"endcap_style": style,
			"endcap_color": color,
			"endcap_item": f"EC-{family}-{color}-{suffix}",
			"is_active": 1,
		}
		for style, suffix in (("Solid", "NO"), ("Feed Through", "HO"))
		for color in ("BK", "WH")
	]


class SetValidation(unittest.TestCase):
	def test_a_good_records_set_and_a_good_table_set_pass(self):
		records = {
			"shape": "records",
			"doctype": "R",
			"bind": "t",
			"for": "T",
			"keys": ["a"],
			"rows": [{"a": 1}],
		}
		table = {"shape": "table", "doctype": "T", "table": "c", "for": "T", "rows": [{"a": 1}]}
		self.assertEqual(sets.validate(records), [])
		self.assertEqual(sets.validate(table), [])

	def test_problems_are_named(self):
		problems = sets.validate({"shape": "records", "doctype": "R", "rows": []})
		self.assertIn("A records set needs the link field that binds it", problems)
		self.assertIn("A set needs at least one row", problems)
		self.assertIn("A set needs the DocType it is applied to", problems)
		self.assertEqual(sets.validate([]), ["A set must be a JSON object"])


class Seeding(unittest.TestCase):
	def test_the_most_common_driver_list_wins_and_retired_templates_are_left_out(self):
		rows = []
		for i in range(4):
			rows += drivers(f"ILL-A{i}-SW", ["PS-UNIV-30W", "PS-UNIV-60W"])
		for i in range(3):
			rows += drivers(f"ILL-B{i}-SW", ["PS-NON-30W"])
		rows += drivers("ILL-C0-SW", ["PS-ODD"])
		for i in range(5):
			rows += drivers(f"zzz_ILL-D{i}-SW", ["PS-OLD"])
		groups = sets.group(rows, DRIVER_SEED)
		self.assertEqual([len(group["targets"]) for group in groups], [4, 3])
		self.assertEqual([row["driver_spec"] for row in groups[0]["rows"]], ["PS-UNIV-30W", "PS-UNIV-60W"])
		self.assertNotIn("fixture_template", groups[0]["rows"][0])
		self.assertEqual(groups[0]["for"], "ilL-Fixture-Template")

	def test_the_template_type_splits_groups(self):
		rows = []
		for i in range(3):
			rows += drivers(f"ILL-A{i}-SW", ["PS-1"])
			rows += drivers(f"TN-A{i}", ["PS-1"], kind="ilL-Tape-Neon-Template")
		self.assertEqual(
			sorted(group["for"] for group in sets.group(rows, DRIVER_SEED)),
			[
				"ilL-Fixture-Template",
				"ilL-Tape-Neon-Template",
			],
		)

	def test_family_codes_become_a_token_so_families_share_one_pattern(self):
		rows = (
			endcaps("ILL-BN01-DW", "BN01") + endcaps("ILL-RA01-SW", "RA01") + endcaps("ILL-SH02-FS", "SH02")
		)
		[group] = sets.group(rows, ENDCAP_SEED)
		self.assertEqual(len(group["targets"]), 3)
		self.assertEqual(group["segment"], 1)
		self.assertIn("EC-{family}-BK-NO", [row["endcap_item"] for row in group["rows"]])

	def test_family_segment_ignores_repeated_and_short_parts(self):
		self.assertEqual(sets.family_segment("ILL-BN01-DW", [{"item": "EC-BN01-BK"}]), 1)
		self.assertIsNone(sets.family_segment("ILL-BN01-DW", [{"item": "PS-30W"}]))
		self.assertIsNone(sets.family_segment("AB-AB", [{"item": "AB"}]))
		self.assertEqual(
			sets.tokenize([{"x": "EC-BN01-BK", "n": 2}], "ILL-BN01-DW", 1), [{"x": "EC-{family}-BK", "n": 2}]
		)
		self.assertEqual(
			sets.tokenize([{"x": "XBN01"}], "ILL-BN01-DW", 1), [{"x": "XBN01"}], "whole segments only"
		)

	def test_seed_bodies_are_valid_sets_with_a_name_to_change(self):
		rows = []
		for i in range(3):
			rows += [
				{"parent": f"ILL-A{i}-SW", "step": n, "label": f"{n} ft", "code": f"{n}F", "display_order": n}
				for n in (2, 5, 10)
			]
		[document] = sets.seed_bodies(FEED_SEED, rows)
		self.assertEqual(sets.validate(document["body"]), [])
		self.assertEqual(document["source"], "seed:feed-lengths:1")
		self.assertTrue(document["recipe_name"].startswith("Feed lengths 1: "))
		self.assertEqual(document["body"]["table"], "feed_lengths")
		self.assertEqual(document["body"]["seeded_from"], 3)
		self.assertIn("Rename it", document["description"])

	def test_a_group_needs_three_targets(self):
		self.assertEqual(
			sets.group(drivers("ILL-A0-SW", ["PS-1"]) + drivers("ILL-A1-SW", ["PS-1"]), DRIVER_SEED), []
		)


class Sources(unittest.TestCase):
	def test_plain_and_dynamic_links_bind(self):
		field = lambda **kw: SimpleNamespace(**{"options": None, **kw})  # noqa: E731
		metas = {
			"Endcap": SimpleNamespace(
				fields=[field(fieldname="fixture_template", fieldtype="Link", options="Tpl")]
			),
			"Driver": SimpleNamespace(
				fields=[
					field(fieldname="template_type", fieldtype="Select", options="Tpl\nTape"),
					field(fieldname="fixture_template", fieldtype="Dynamic Link", options="template_type"),
				]
			),
			"Other": SimpleNamespace(fields=[field(fieldname="x", fieldtype="Link", options="Item")]),
		}
		found = sets.sources("Tpl", list(metas), metas.__getitem__)
		self.assertEqual(
			found,
			[
				{"doctype": "Endcap", "bind": "fixture_template", "type_field": None},
				{"doctype": "Driver", "bind": "fixture_template", "type_field": "template_type"},
			],
		)


if __name__ == "__main__":
	unittest.main()
