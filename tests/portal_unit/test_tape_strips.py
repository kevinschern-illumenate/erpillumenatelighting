"""Two (or more) parallel strips of LED tape in one linear extrusion (api/tape_strips.py).

A run row is a circuit (one leader, one driver output). Single Feed: one leader feeds
every strip. Separate Feeds: each strip has its own leader. Single-strip templates
keep their exact numbers and build identity.
"""

import json
import types
import unittest
from unittest.mock import MagicMock, patch

from test_services import ROOT, Record, load_service

from illumenate_lighting.illumenate_lighting.api import tape_strips
from illumenate_lighting.illumenate_lighting.api.authoring_contract import record_issues
from illumenate_lighting.illumenate_lighting.api.tape_selection import closest_tape, delivered_lm_ft

MM_PER_FOOT = 304.8
CUT_MM = 50.8
SINGLE, SEPARATE = tape_strips.SINGLE_FEED, tape_strips.SEPARATE_FEEDS


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


class Normalisation(unittest.TestCase):
	def test_blank_zero_and_one_are_one_strip_with_no_mode(self):
		for count in (None, "", 0, "0", 1, "1"):
			with self.subTest(count=count):
				self.assertEqual(tape_strips.validate_fields(count, SINGLE), (1, None))
				self.assertEqual(tape_strips.strip_setup({"tape_strip_count": count}), (1, None))

	def test_two_strips_need_a_feed_mode(self):
		self.assertEqual(tape_strips.validate_fields(2, SEPARATE), (2, SEPARATE))
		self.assertEqual(tape_strips.validate_fields("2", SINGLE), (2, SINGLE))
		for mode in (None, "", "Dual Feed"):
			with self.subTest(mode=mode), self.assertRaises(ValueError):
				tape_strips.validate_fields(2, mode)

	def test_counts_outside_one_to_four_or_not_whole_are_refused(self):
		for count in (5, -1, "abc", 1.5, "2.5", True):
			with self.subTest(count=count), self.assertRaises(ValueError):
				tape_strips.validate_fields(count, SINGLE)
		self.assertEqual(tape_strips.validate_fields(4, SINGLE), (4, SINGLE))

	def test_reading_is_lenient_and_conservative(self):
		# A value that slipped past validation: unreadable is one strip, missing mode is
		# Separate Feeds (no lead ever carries more than one strip), above the cap is the cap.
		self.assertEqual(tape_strips.strip_setup({"tape_strip_count": "abc"}), (1, None))
		self.assertEqual(tape_strips.strip_setup({"tape_strip_count": 2}), (2, SEPARATE))
		self.assertEqual(
			tape_strips.strip_setup({"tape_strip_count": 9, "tape_strip_feed_mode": SINGLE}), (4, SINGLE)
		)
		self.assertEqual(tape_strips.strip_setup(None), (1, None))
		self.assertEqual(tape_strips.strip_setup(Record()), (1, None))
		self.assertEqual(
			tape_strips.strip_setup(types.SimpleNamespace(tape_strip_count=2, tape_strip_feed_mode=SINGLE)),
			(2, SINGLE),
		)

	def test_circuit_rules(self):
		self.assertEqual(
			(tape_strips.strips_per_circuit(1, None), tape_strips.circuits_per_run(1, None)), (1, 1)
		)
		self.assertEqual(
			(tape_strips.strips_per_circuit(2, SINGLE), tape_strips.circuits_per_run(2, SINGLE)), (2, 1)
		)
		self.assertEqual(
			(tape_strips.strips_per_circuit(2, SEPARATE), tape_strips.circuits_per_run(2, SEPARATE)), (1, 2)
		)
		# Jumpers and end leaders: one per strip in Separate Feeds, one in Single Feed.
		self.assertEqual(tape_strips.cables_per_joint(2, SEPARATE), 2)
		self.assertEqual(tape_strips.cables_per_joint(2, SINGLE), 1)
		self.assertEqual(tape_strips.cables_per_joint(1, None), 1)

	def test_expand_runs_orders_circuits_by_physical_run_then_strip(self):
		physical = [
			{"run_len_mm": 16.4 * MM_PER_FOOT, "segment_index": 1},
			{"run_len_mm": 3.6 * MM_PER_FOOT, "segment_index": 2},
		]
		rows = tape_strips.expand_runs(physical, 2, SEPARATE, 4.0)
		self.assertEqual([r["run_index"] for r in rows], [1, 2, 3, 4])
		self.assertEqual([(r["run_group"], r["strip_index"]) for r in rows], [(1, 1), (1, 2), (2, 1), (2, 2)])
		self.assertEqual([r["segment_index"] for r in rows], [1, 1, 2, 2])
		self.assertEqual([r["run_watts"] for r in rows], [65.6, 65.6, 14.4, 14.4])
		self.assertEqual({r["strip_count"] for r in rows}, {1})
		single = tape_strips.expand_runs(physical, 2, SINGLE, 4.0)
		self.assertEqual(
			[(r["run_group"], r["strip_index"], r["strip_count"]) for r in single],
			[(1, None, 2), (2, None, 2)],
		)
		self.assertEqual([r["run_watts"] for r in single], [131.2, 28.8])
		# Both modes carry the same total load: L_ft x W/ft x strips.
		self.assertAlmostEqual(sum(r["run_watts"] for r in rows), 20 * 4.0 * 2, places=6)
		self.assertAlmostEqual(sum(r["run_watts"] for r in single), 20 * 4.0 * 2, places=6)

	def test_one_strip_adds_no_keys(self):
		rows = tape_strips.expand_runs([{"run_len_mm": 1000.0}], 1, None, 4.0)
		self.assertEqual(set(rows[0]), {"run_len_mm", "run_index", "run_watts"})
		self.assertEqual(tape_strips.computed_keys(1, None, 2, 6000, 4.0), {})

	def test_tape_material_and_text(self):
		self.assertEqual(tape_strips.tape_material_mm(6096, 2), 12192)
		self.assertEqual(tape_strips.tape_material_mm(6096, 1), 6096)
		self.assertEqual(tape_strips.tape_text(6096, 2), "Tape: 2 strips x 20.0 ft = 40.0 ft")
		self.assertEqual(tape_strips.tape_text(6096, 1), "Tape: 20.0 ft")
		self.assertEqual(tape_strips.describe(2, SINGLE), "2 tape strips, single feed")
		keys = tape_strips.computed_keys(2, SEPARATE, 2, 6096, 4.0)
		self.assertEqual(keys["tape_material_length_mm"], 12192)
		self.assertEqual((keys["watts_per_ft_per_strip"], keys["watts_per_ft_total"]), (4.0, 8.0))

	def test_physical_runs_keeps_strip_one_of_each_run(self):
		rows = tape_strips.expand_runs([{"run_len_mm": 100.0}, {"run_len_mm": 50.0}], 2, SEPARATE, 4.0)
		self.assertEqual([r["run_group"] for r in tape_strips.physical_runs(rows)], [1, 2])
		plain = [{"run_index": 1}, {"run_index": 2}]
		self.assertEqual(tape_strips.physical_runs(plain), plain)


# ---------------------------------------------------------------------------
# Engine: both run planners
# ---------------------------------------------------------------------------


def engine():
	return load_service(ROOT + ".api.configurator_engine")


def tape_docs(frappe, watts_per_foot=4.0, voltage_drop=16.4, **template):
	spec = Record(
		cut_increment_mm=CUT_MM, watts_per_foot=watts_per_foot, voltage_drop_max_run_length_ft=voltage_drop
	)
	frappe.get_doc.side_effect = lambda doctype, name=None: spec
	frappe.db.exists.return_value = False
	frappe.db.get_value.return_value = None
	frappe.get_all.return_value = []
	doc = Record(
		leader_allowance_mm_per_fixture=15,
		default_profile_stock_len_mm=2000,
		assembled_max_len_mm=2590,
		**template,
	)
	offering = Record(tape_spec="TAPE", cut_increment_mm_override=None, watts_per_ft_override=None)
	return doc, offering


# 20 ft of tape exactly: 20 ft + the 15 mm leader allowance, on 2 in cut points.
TWENTY_FEET = 6096 + 15


def single_segment(length_mm=TWENTY_FEET, **kwargs):
	template = {key: kwargs.pop(key) for key in ("tape_strip_count", "tape_strip_feed_mode") if key in kwargs}
	with engine() as (module, frappe):
		doc, offering = tape_docs(
			frappe, kwargs.pop("watts_per_foot", 4.0), kwargs.pop("voltage_drop", 16.4), **template
		)
		return module._compute_manufacturable_outputs(
			"ILL-SH01-SW",
			"TAPE-OFFERING",
			length_mm,
			None,
			None,
			"End",
			"Frosted",
			"White",
			template_doc=doc,
			tape_offering_doc=offering,
			**kwargs,
		)


def multi_segment(segments, **kwargs):
	template = {key: kwargs.pop(key) for key in ("tape_strip_count", "tape_strip_feed_mode") if key in kwargs}
	with engine() as (module, frappe):
		doc, offering = tape_docs(frappe, 4.0, kwargs.pop("voltage_drop", 16.4), **template)
		return module._compute_multisegment_outputs(
			"ILL-SH01-SW",
			"TAPE-OFFERING",
			segments,
			"Dry",
			"White",
			"White",
			"Frosted",
			template_doc=doc,
			tape_offering_doc=offering,
			**kwargs,
		)


class SingleSegmentPlanner(unittest.TestCase):
	def test_worked_example_today(self):
		result = single_segment()
		self.assertEqual(result["tape_cut_length_mm"], 6096)
		self.assertEqual(result["max_run_ft_effective"], 16.4)
		self.assertEqual((result["runs_count"], result["leader_qty"]), (2, 2))
		self.assertAlmostEqual(result["total_watts"], 80, places=1)
		for key in (
			"tape_strip_count",
			"physical_runs_count",
			"tape_material_length_mm",
			"watts_per_ft_total",
		):
			self.assertNotIn(key, result)

	def test_separate_feeds_keep_the_max_run_and_double_the_leaders(self):
		result = single_segment(tape_strip_count=2, tape_strip_feed_mode=SEPARATE)
		self.assertEqual(result["max_run_ft_effective"], 16.4)
		self.assertEqual(result["max_run_ft_by_watts"], 21.25)
		self.assertEqual(
			(result["runs_count"], result["leader_qty"], result["physical_runs_count"]), (4, 4, 2)
		)
		self.assertEqual([r["run_watts"] for r in result["runs"]], [65.6, 65.6, 14.4, 14.4])
		self.assertAlmostEqual(result["total_watts"], 160, places=1)
		self.assertEqual([r["run_index"] for r in result["runs"]], [1, 2, 3, 4])
		self.assertEqual(
			[(r["run_group"], r["strip_index"]) for r in result["runs"]], [(1, 1), (1, 2), (2, 1), (2, 2)]
		)
		# The tape cut length stays per strip (pricing, preview); material is every strip.
		self.assertEqual(result["tape_cut_length_mm"], 6096)
		self.assertEqual(result["tape_material_length_mm"], 12192)
		self.assertEqual((result["tape_strip_count"], result["tape_strip_feed_mode"]), (2, SEPARATE))
		self.assertEqual((result["watts_per_ft_per_strip"], result["watts_per_ft_total"]), (4.0, 8.0))
		# Every circuit uses the run's leader length.
		self.assertEqual({r["leader_len_mm"] for r in result["runs"]}, {15})

	def test_single_feed_holds_one_leader_to_the_watt_cap(self):
		result = single_segment(tape_strip_count=2, tape_strip_feed_mode=SINGLE)
		self.assertEqual(result["max_run_ft_by_watts"], 10.62)
		self.assertAlmostEqual(result["max_run_ft_effective"], 10.62, places=2)
		self.assertEqual(
			(result["runs_count"], result["leader_qty"], result["physical_runs_count"]), (2, 2, 2)
		)
		self.assertEqual([r["run_watts"] for r in result["runs"]], [85.0, 75.0])
		self.assertAlmostEqual(result["total_watts"], 160, places=1)
		self.assertEqual(
			[(r["run_group"], r["strip_index"], r["strip_count"]) for r in result["runs"]],
			[(1, None, 2), (2, None, 2)],
		)

	def test_voltage_drop_binding_keeps_single_feed_max_run(self):
		# 2 W/ft tape: 85 / 4 = 21.25 ft is above the 16.4 ft voltage-drop limit.
		result = single_segment(tape_strip_count=2, tape_strip_feed_mode=SINGLE, watts_per_foot=2.0)
		self.assertEqual(result["max_run_ft_effective"], 16.4)

	def test_override_replaces_both_limits(self):
		result = single_segment(tape_strip_count=2, tape_strip_feed_mode=SINGLE, override_max_run_ft=15)
		self.assertEqual(result["max_run_ft_effective"], 15)
		self.assertEqual(result["physical_runs_count"], 2)
		self.assertEqual([r["run_len_mm"] for r in result["runs"]], [4572, 1524])

	def test_equal_runs(self):
		result = single_segment(
			tape_strip_count=2, tape_strip_feed_mode=SEPARATE, override_max_run_ft=15, equal_length_runs=True
		)
		self.assertEqual([r["run_len_mm"] for r in result["runs"]], [3048, 3048, 3048, 3048])
		self.assertEqual(result["runs_count"], 4)
		self.assertTrue(result["equal_length_runs"])

	def test_supply_output_limit_applies_to_the_circuit(self):
		result = single_segment(tape_strip_count=2, tape_strip_feed_mode=SINGLE, max_watts_per_run=60)
		self.assertTrue(all(r["run_watts"] <= 60 for r in result["runs"]))
		self.assertEqual(result["max_run_ft_by_watts"], 7.5)

	def test_one_strip_template_values_are_byte_identical(self):
		baseline = single_segment()
		for count in (None, "", 0, 1):
			with self.subTest(count=count):
				result = single_segment(tape_strip_count=count, tape_strip_feed_mode=SINGLE)
				self.assertEqual(json.dumps(result, sort_keys=True), json.dumps(baseline, sort_keys=True))


class MultiSegmentPlanner(unittest.TestCase):
	def segments(self):
		return [
			{"requested_length_mm": 3048, "end_type": "Jumper", "start_leader_cable_length_mm": 1829},
			{"requested_length_mm": 3048, "end_type": "Endcap"},
		]

	def test_separate_feeds(self):
		plain = multi_segment(self.segments())
		result = multi_segment(self.segments(), tape_strip_count=2, tape_strip_feed_mode=SEPARATE)
		self.assertEqual(result["physical_runs_count"], plain["runs_count"])
		self.assertEqual(result["runs_count"], plain["runs_count"] * 2)
		self.assertEqual(result["leader_qty"], result["runs_count"])
		self.assertAlmostEqual(result["total_watts"], plain["total_watts"] * 2, places=1)
		self.assertEqual(result["max_run_ft_effective"], plain["max_run_ft_effective"])
		# Both strips of a physical run share its starting segment and segment 1's leader.
		groups = {}
		for run in result["runs"]:
			groups.setdefault(run["run_group"], set()).add(run["segment_index"])
		self.assertTrue(all(len(v) == 1 for v in groups.values()))
		self.assertEqual({r["leader_len_mm"] for r in result["runs"]}, {1829})
		self.assertAlmostEqual(result["tape_material_length_mm"], plain["total_tape_length_mm"] * 2, delta=1)
		self.assertEqual(result["total_tape_length_mm"], plain["total_tape_length_mm"])

	def test_single_feed(self):
		result = multi_segment(self.segments(), tape_strip_count=2, tape_strip_feed_mode=SINGLE)
		self.assertAlmostEqual(result["max_run_ft_by_watts"], 10.62, places=2)
		self.assertEqual(result["runs_count"], result["physical_runs_count"])
		self.assertTrue(all(r["run_watts"] <= 85 for r in result["runs"]))
		self.assertAlmostEqual(
			result["total_watts"], result["total_tape_length_mm"] / MM_PER_FOOT * 4.0 * 2, places=1
		)

	def test_one_strip_template_values_are_byte_identical(self):
		baseline = multi_segment(self.segments())
		result = multi_segment(self.segments(), tape_strip_count=1, tape_strip_feed_mode=SINGLE)
		self.assertEqual(json.dumps(result, sort_keys=True), json.dumps(baseline, sort_keys=True))


class EngineMessages(unittest.TestCase):
	def test_run_guard_names_physical_runs(self):
		with engine() as (module, _frappe):
			messages, blocked = module._validate_computed_edge_cases(
				{
					"internal_length_mm": 1,
					"tape_cut_length_mm": 1,
					"profile_stock_len_mm": 2000,
					"runs_count": 102,
					"physical_runs_count": 51,
					"tape_strip_count": 2,
				}
			)
		self.assertTrue(blocked)
		self.assertTrue(any("102 circuits (51 physical runs x 2 tape strips)" in m["text"] for m in messages))

	def test_profile_heat_rating_is_a_warning(self):
		computed = {
			"tape_strip_count": 2,
			"tape_strip_feed_mode": SINGLE,
			"runs_count": 2,
			"physical_runs_count": 2,
			"watts_per_ft_per_strip": 4.0,
			"watts_per_ft_total": 8.0,
		}
		with engine() as (module, frappe):
			frappe.db.get_value.return_value = 6
			messages = module._tape_strip_messages(computed, "PROFILE")
			self.assertEqual([m["severity"] for m in messages], ["info", "warning"])
			frappe.db.get_value.return_value = 10
			self.assertEqual(
				[m["severity"] for m in module._tape_strip_messages(computed, "PROFILE")], ["info"]
			)
			self.assertEqual(module._tape_strip_messages({"runs_count": 2}, "PROFILE"), [])

	def test_run_rows_and_build_fields(self):
		with engine() as (module, _frappe):
			doc = BuildDoc()
			module._set_tape_strips(doc, {"runs_count": 2})
			self.assertNotIn("tape_strip_count", doc)
			module._set_tape_strips(doc, {"tape_strip_count": 2, "tape_strip_feed_mode": SINGLE})
			self.assertEqual((doc["tape_strip_count"], doc["tape_strip_feed_mode"]), (2, SINGLE))
			self.assertEqual(module._strip_run_fields({"run_index": 1}), {})
			self.assertEqual(
				module._strip_run_fields({"run_group": 1, "strip_index": None, "strip_count": 2}),
				{"run_group": 1, "strip_index": 0, "strip_count": 2},
			)


# ---------------------------------------------------------------------------
# Cables, identity, BOM
# ---------------------------------------------------------------------------


class BuildDoc(Record):
	__setattr__ = dict.__setitem__

	def _renumber_user_segments(self):
		pass

	def before_save(self):
		pass

	def _generate_part_number(self):
		return "ILL-SH01-SW-EXAMPLE"


def fixture(count=None, mode=None, runs=2, multi_segment=1):
	rows = []
	circuits = tape_strips.circuits_per_run(
		*tape_strips.strip_setup({"tape_strip_count": count, "tape_strip_feed_mode": mode})
	)
	for group in range(1, runs + 1):
		for strip in range(1, circuits + 1):
			row = Record(run_index=len(rows) + 1, leader_item="WIRE", leader_len_mm=300, run_len_mm=3000)
			if count and count > 1:
				row.update(
					run_group=group,
					strip_index=strip if mode == SEPARATE else 0,
					strip_count=1 if mode == SEPARATE else count,
				)
			rows.append(row)
	value = BuildDoc(
		name="PREVIEW",
		fixture_template="ILL-SH01-SW",
		leader_item="WIRE",
		is_multi_segment=multi_segment,
		segments=[
			Record(
				segment_index=1,
				start_leader_len_mm=1828.8,
				start_leader_item="WIRE",
				end_jumper_item="WIRE",
				end_jumper_len_mm=304.8,
			)
		],
		runs=rows,
		flags=BuildDoc(),
	)
	if count:
		value.update(tape_strip_count=count, tape_strip_feed_mode=mode)
	return value


class CableManifest(unittest.TestCase):
	def manifest(self, doc):
		with load_service(ROOT + ".api.linear_build") as (module, frappe):
			frappe.db.get_value.return_value = Record(stock_uom="Foot", disabled=0)
			return module.cable_manifest(doc)

	def test_separate_feeds_list_a_leader_per_strip_and_a_jumper_per_strip(self):
		cuts = self.manifest(fixture(2, SEPARATE))
		feeds = [c for c in cuts if c["role"] in ("leader", "additional feed")]
		self.assertEqual([c["role"] for c in feeds], ["leader"] + ["additional feed"] * 3)
		self.assertEqual([(c["run_group"], c["strip"]) for c in feeds], [(1, 1), (1, 2), (2, 1), (2, 2)])
		# Every circuit uses segment 1's start leader length, never the 300 mm allowance row.
		self.assertEqual({c["length_mm"] for c in feeds}, {1828.8})
		jumpers = [c for c in cuts if c["role"] == "jumper"]
		self.assertEqual([c["key"] for c in jumpers], ["end-1", "end-1-s2"])
		self.assertEqual([c["strip"] for c in jumpers], [1, 2])
		self.assertEqual(len({c["key"] for c in cuts}), len(cuts))

	def test_single_feed_lists_one_leader_per_run_and_one_jumper(self):
		cuts = self.manifest(fixture(2, SINGLE))
		self.assertEqual([c["role"] for c in cuts], ["leader", "additional feed", "jumper"])
		self.assertEqual([c["key"] for c in cuts], ["feed-1", "feed-2", "end-1"])
		self.assertEqual([c.get("strip") for c in cuts], [None, None, None])
		self.assertEqual({c["length_mm"] for c in cuts if c["role"] != "jumper"}, {1828.8})

	def test_end_leaders_follow_the_same_rule(self):
		cuts = self.manifest(fixture(2, SEPARATE, runs=1, multi_segment=0))
		self.assertEqual([c["role"] for c in cuts if c["role"] == "end leader"], ["end leader", "end leader"])

	def test_one_strip_manifest_is_unchanged(self):
		plain = self.manifest(fixture())
		self.assertEqual([c["role"] for c in plain], ["leader", "additional feed", "jumper"])
		self.assertEqual([c["length_mm"] for c in plain], [1828.8, 300, 304.8])
		self.assertEqual(self.manifest(fixture(1, SINGLE)), plain)
		for cut in plain:
			self.assertFalse({"run_group", "strip"} & set(cut))


class BuildIdentity(unittest.TestCase):
	def finish(self, doc):
		material = types.SimpleNamespace(
			build_fixture_bom_items=lambda doc: [
				{"item_code": "WIRE", "qty": 7, "uom": "Foot", "stock_uom": "Foot"}
			]
		)
		with load_service(ROOT + ".api.linear_build", {ROOT + ".api.manufacturing_generator": material}) as (
			module,
			frappe,
		):
			frappe.db.get_value.return_value = Record(stock_uom="Foot", disabled=0)
			return module.finish(doc, {"length": 6000}, {"watts": 80}, {}, True, None, in_memory=True)

	def test_strip_builds_seal_as_linear_3_and_one_strip_as_linear_2(self):
		self.assertEqual(self.finish(fixture()).engine_version, "linear-2")
		self.assertEqual(self.finish(fixture(2, SEPARATE)).engine_version, "linear-3")
		self.assertEqual(
			json.loads(self.finish(fixture(2, SINGLE)).build_snapshot_json)["engine_version"], "linear-3"
		)

	def test_one_strip_build_hash_is_unchanged(self):
		self.assertEqual(self.finish(fixture()).config_hash, self.finish(fixture(1, None)).config_hash)
		self.assertNotEqual(self.finish(fixture()).config_hash, self.finish(fixture(2, SINGLE)).config_hash)


class TapeMaterial(unittest.TestCase):
	def bom(self, **strips):
		doc = Record(
			build_schema_version=2,
			is_multi_segment=1,
			segments=[Record(end_type="Endcap", tape_cut_len_mm=304.8) for _ in range(2)],
			drivers=[],
			cable_manifest_json="[]",
			**strips,
		)
		with load_service(ROOT + ".api.manufacturing_generator") as (module, frappe):
			frappe.db.get_value.side_effect = lambda doctype, code, field: "Foot"
			with patch.object(module, "_get_tape_item", return_value="TAPE"):
				rows = {row["item_code"]: row for row in module.build_fixture_bom_items(doc)}
			return rows, module, doc

	def test_tape_quantity_counts_every_strip(self):
		rows, _module, _doc = self.bom()
		self.assertEqual(rows["TAPE"]["qty"], 2)
		rows, module, doc = self.bom(tape_strip_count=2, tape_strip_feed_mode=SEPARATE)
		self.assertEqual(rows["TAPE"]["qty"], 4)
		self.assertEqual(module._calculate_total_tape_length(doc), 609.6)
		self.assertEqual(module._calculate_tape_material_length(doc), 1219.2)

	def test_text_and_jumper_counts(self):
		_rows, module, doc = self.bom(tape_strip_count=2, tape_strip_feed_mode=SEPARATE)
		doc["runs"] = [
			Record(run_index=1, run_group=1, strip_index=1),
			Record(run_index=2, run_group=1, strip_index=2),
		]
		doc["runs_count"] = 2
		lines = module._strip_lines(doc)
		self.assertIn("Tape: 2 strips x 2.0 ft = 4.0 ft", lines)
		self.assertIn("Physical Runs: 1; Leader Cables / Circuits: 2", lines)
		self.assertEqual(module._circuit_label(doc["runs"][1]), " - Run 1, strip B")
		self.assertEqual(module._circuit_label(Record(run_index=1)), "")
		self.assertEqual(module._cut_strip_label({"run_group": 2, "strip": 1}), " (run 2, strip A)")
		doc["segments"] = [Record(end_jumper_item="JUMP", end_jumper_len_mm=300)]
		self.assertEqual(module._calculate_jumper_cable_items(doc), [{"item_code": "JUMP", "qty": 2}])


class BuildPoints(unittest.TestCase):
	def test_a_circuit_is_a_powered_run(self):
		with load_service(ROOT + ".api.build_points") as (module, _frappe):
			cuts = [
				{"role": "leader"},
				{"role": "additional feed"},
				{"role": "additional feed"},
				{"role": "jumper"},
				{"role": "jumper"},
			]
			runs, fmc = module.linear_runs(cuts, 2, False)
			self.assertEqual((len(runs), fmc), (3, 2))


class PowerPlan(unittest.TestCase):
	def test_circuit_limit_is_twelve(self):
		with load_service(ROOT + ".api.power_planner") as (module, _frappe):
			circuits = [{"run_key": str(i), "watts": 40} for i in range(1, 14)]
			candidate = {"item_code": "PS", "usable_load_factor": 0.8, "outputs_count": 1, "max_wattage": 100}
			with self.assertRaisesRegex(ValueError, "supported search size"):
				module.plan_power(circuits, [candidate])
			self.assertEqual(module.MAX_CIRCUITS, 12)


# ---------------------------------------------------------------------------
# Light output, published rows, authoring
# ---------------------------------------------------------------------------


class LightOutput(unittest.TestCase):
	def test_two_strips_deliver_twice_the_light(self):
		self.assertAlmostEqual(delivered_lm_ft(300, 0.56), 168.0)
		self.assertAlmostEqual(delivered_lm_ft(300, 0.56, 2), 336.0)
		self.assertEqual(delivered_lm_ft(300, 56, 1), delivered_lm_ft(300, 56))

	def test_auto_select_picks_tape_of_target_over_strips(self):
		tapes = [{"output_value_lm_ft": 200}, {"output_value_lm_ft": 400}]
		self.assertEqual(closest_tape(tapes, 400, 1.0)["output_value_lm_ft"], 400)
		self.assertEqual(closest_tape(tapes, 400, 1.0, strips=2)["output_value_lm_ft"], 200)

	def test_published_rows_are_fixture_values(self):
		with load_service(ROOT + ".template_output_options") as (options, _frappe):
			self.published_rows(options)

	def published_rows(self, options):
		tape = (300, None, 4.0, 16.4)
		self.assertEqual(options.multi_strip_tape(tape, 2, SEPARATE), (600.0, None, 8.0, 16.4))
		self.assertEqual(options.multi_strip_tape(tape, 2, SINGLE), (600.0, None, 8.0, 10.6))
		# The offering's W/ft override comes first, as in the engine.
		self.assertEqual(options.multi_strip_tape(tape, 2, SEPARATE, 5.0)[2], 10.0)
		rows = options.table(
			[("Frosted", 1.0)], [options.multi_strip_tape(tape, 2, SINGLE)], [{"name": "600", "value": 600}]
		)
		self.assertEqual(
			(rows[0]["fixture_wattage"], rows[0]["max_run_length"], rows[0]["max_footage_100w"]),
			("8.0W", "10.6ft", "10ft"),
		)


class Authoring(unittest.TestCase):
	def issues(self, **fields):
		record = {
			"template_code": "T",
			"default_profile_spec": "P",
			"default_profile_stock_len_mm": 2000,
			"assembled_max_len_mm": 2590,
			**fields,
		}
		return [
			e for e in record_issues("ilL-Fixture-Template", record) if e["field"].startswith("tape_strip")
		]

	def test_strip_fields_are_checked_at_authoring_time(self):
		self.assertEqual(self.issues(), [])
		self.assertEqual(self.issues(tape_strip_count=2, tape_strip_feed_mode=SINGLE), [])
		self.assertEqual(self.issues(tape_strip_count=1), [])
		for count in (0, None, ""):
			self.assertEqual(self.issues(tape_strip_count=count), [])
		self.assertEqual([e["field"] for e in self.issues(tape_strip_count=5)], ["tape_strip_count"])
		self.assertEqual([e["field"] for e in self.issues(tape_strip_count="abc")], ["tape_strip_count"])
		self.assertEqual([e["field"] for e in self.issues(tape_strip_count=2)], ["tape_strip_feed_mode"])

	def test_template_save_normalises_and_refuses(self):
		with load_service(
			ROOT + ".doctype.ill_fixture_template.ill_fixture_template",
			{
				ROOT + ".template_link": MagicMock(),
				ROOT + ".template_listing": MagicMock(),
				ROOT + ".web_listing": MagicMock(),
				"frappe.model": types.ModuleType("frappe.model"),
				"frappe.model.document": types.SimpleNamespace(Document=Record),
			},
		) as (module, _frappe):

			class Template(module.ilLFixtureTemplate):
				__setattr__ = dict.__setitem__

				def is_new(self):
					return True

			doc = Template(tape_strip_count=1, tape_strip_feed_mode=SINGLE)
			doc._validate_tape_strips()
			self.assertEqual((doc["tape_strip_count"], doc["tape_strip_feed_mode"]), (1, None))
			doc = Template(tape_strip_count=0)
			doc._validate_tape_strips()
			self.assertEqual(doc["tape_strip_count"], 1)
			for bad in ({"tape_strip_count": 5}, {"tape_strip_count": 2}, {"tape_strip_count": "abc"}):
				with self.subTest(bad=bad), self.assertRaises(ValueError):
					Template(**bad)._validate_tape_strips()


# ---------------------------------------------------------------------------
# Ship in pieces
# ---------------------------------------------------------------------------


class ShipInPieces(unittest.TestCase):
	def test_light_engines_follow_physical_runs(self):
		from test_fixture_fulfillment import fake_db, row

		with load_service(ROOT + ".api.fixture_fulfillment") as (module, frappe):
			fake_db(frappe)
			runs = [
				Record(run_index=1, run_group=1, strip_index=1, run_len_mm=4871),
				Record(run_index=2, run_group=1, strip_index=2, run_len_mm=4871),
				Record(run_index=3, run_group=2, strip_index=1, run_len_mm=4871),
				Record(run_index=4, run_group=2, strip_index=2, run_len_mm=4871),
			]
			doc = Record(
				fixture_template="AX01",
				profile_item="PROFILE",
				lens_item="LENS",
				runs=runs,
				segments=[],
				tape_cut_length_mm=9742,
				tape_strip_count=2,
				tape_strip_feed_mode=SEPARATE,
			)
			cables = [
				{
					"role": "leader" if i == 1 else "additional feed",
					"item_code": "LEADER",
					"length_mm": 3048,
					"key": f"feed-{i}",
				}
				for i in range(1, 5)
			]
			components = [
				row("TAPE", 2 * 9742 / 25.4, "Inch"),
				row("LEADER", 480, "Inch"),
				row("PROFILE", 1),
				row("LENS", 1),
			]
			block, shipped = module.plan(
				doc, {"manufacturable_overall_length_mm": 9742}, components, cables, "TAPE"
			)
			self.assertEqual(block["mode"], "SHIP_PIECES")
			[engine] = block["light_engines"]
			self.assertEqual(
				(engine["qty"], engine["runs"], engine["strips"], engine["leads"]), (2, [1, 2], 2, 2)
			)
			parts = {r["item_code"]: r["qty"] for r in engine["components"]}
			self.assertAlmostEqual(parts["TAPE"], 2 * 4871 / 25.4, places=4)
			self.assertAlmostEqual(parts["LEADER"], 240, places=4)
			totals = {r["item_code"]: r["qty"] for r in shipped}
			self.assertAlmostEqual(totals["TAPE"], 2 * 9742 / 25.4, places=4)
			self.assertAlmostEqual(totals["LEADER"], 480, places=4)
			self.assertIn("2 strips x", module.engine_description(Record(name="CF"), engine))

	def test_strip_copies_of_a_jumper_sit_at_its_joint(self):
		with load_service(ROOT + ".api.fixture_fulfillment") as (module, _frappe):
			doc = Record(
				segments=[
					Record(segment_index=1, tape_cut_len_mm=1500),
					Record(segment_index=2, tape_cut_len_mm=1500),
				]
			)
			cables = [{"role": "jumper", "key": "end-1"}, {"role": "jumper", "key": "end-1-s2"}]
			self.assertEqual([p for p, _c in module._jumper_positions(doc, cables)], [1500.0, 1500.0])


# ---------------------------------------------------------------------------
# Submittal virtual fields
# ---------------------------------------------------------------------------


class Submittal(unittest.TestCase):
	def test_per_foot_tape_values_are_per_fixture_foot(self):
		with load_service(ROOT + ".api.spec_submittal") as (module, _frappe):
			two = types.SimpleNamespace(tape_strip_count=2)
			one = types.SimpleNamespace(tape_strip_count=0)
			self.assertEqual(module._per_fixture_foot(two, "watts_per_foot", "4.4"), 8.8)
			self.assertEqual(module._per_fixture_foot(one, "watts_per_foot", "4.4"), "4.4")
			self.assertEqual(module._per_fixture_foot(two, "input_voltage", "24V"), "24V")


# ---------------------------------------------------------------------------
# Group summary leader text
# ---------------------------------------------------------------------------


class GroupSummary(unittest.TestCase):
	def member(self, computed):
		geometry = {"segments": [{"requested_length_mm": 3048, "start_leader_cable_length_mm": 1524}]}
		return {"member_key": "m1", "geometry": geometry, "build": {"computed": computed}, "circuits": []}

	def test_strip_members_count_their_leaders(self):
		with load_service(ROOT + ".portal.group_display") as (module, _frappe):
			one = module._member(1, self.member({"runs": [{}], "leader_qty": 1}), None)
			self.assertNotIn("leader_count", one)
			two = module._member(
				1, self.member({"runs": [{}, {}], "leader_qty": 2, "tape_strip_count": 2}), None
			)
			self.assertEqual(two["leader_count"], 2)
			self.assertEqual(two["leader"], one["leader"])


if __name__ == "__main__":
	unittest.main()
