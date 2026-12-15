"""Schedule lines → builds and readiness (System Designer H8.1, WP-2.3), and the D4 gate answer.

The TEST records in ``packages/core-schemas/fixtures/open-design/erp-records.json`` produce the committed
``expected.json``; the TypeScript suite parses it and expands the runs. Regenerate after a deliberate
change with ``python3 -B tests/portal_unit/test_system_design_expansion.py --write``.
"""

import copy
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from test_services import ROOT, Record, load_service

EXPANSION = ROOT + ".system_design.expansion"
GATE = ROOT + ".system_design.gate"
FIXTURES = (
	Path(__file__).resolve().parents[2] / "tools/system_designer/packages/core-schemas/fixtures/open-design"
)
RECORDS = json.loads((FIXTURES / "erp-records.json").read_text(encoding="utf-8"))


def expected_payload(module, records):
	context = records["context"]
	lines = [
		module.serialize_line(line, idx, context["engine"]) for idx, line in enumerate(records["lines"], 1)
	]
	builds = {}
	for doc in records["docs"]:
		builds.setdefault(doc["doctype"], {})[doc["name"]] = module.BUILDERS[doc["doctype"]](doc, context)
	return {
		"lines": lines,
		"builds": builds,
		"readiness": module.readiness_summary(lines, builds, records["catalog_kinds"]),
	}


class Expansion(unittest.TestCase):
	def setUp(self):
		self.context = load_service(EXPANSION)
		self.module, _frappe = self.context.__enter__()
		self.payload = expected_payload(self.module, copy.deepcopy(RECORDS))
		self.lines = {line["lineId"]: line for line in self.payload["lines"]}
		self.builds = {
			name: build for group in self.payload["builds"].values() for name, build in group.items()
		}

	def tearDown(self):
		self.context.__exit__(None, None, None)

	def test_committed_payload_matches(self):
		expected = json.loads((FIXTURES / "expected.json").read_text(encoding="utf-8"))
		self.assertEqual(json.loads(json.dumps(self.payload)), expected)

	def test_line_kinds_and_keys(self):
		kinds = {line_id: line["kind"] for line_id, line in self.lines.items()}
		self.assertEqual(
			kinds,
			{
				"A1": "configured",
				"B1": "configured",
				"C1": "configured",
				"D1": "configured",
				"E1": "third-party",
				"F1": "third-party",
				"G1": "configured",
				"H1": "accessory",
				"I1": "unconfigured",
				"WIRE1": "writeback",
			},
		)
		self.assertEqual(self.lines["G1"]["key"], "G1-7")
		self.assertIsNone(self.lines["G1"]["lineKey"])
		self.assertEqual(self.lines["D1"]["configured"]["doctype"], "ilL-Configured-Group")
		third = self.lines["E1"]["thirdParty"]
		self.assertEqual(
			(third["wattsEach"], third["dimming"], third["voltageClass"]),
			(12, "phase-forward", "Line Voltage"),
		)

	def test_linear_runs_in_order_with_tape_catalog_id(self):
		build = self.builds["ILL-CF-LINEAR"]
		self.assertEqual([run["runIndex"] for run in build["runs"]], [1, 2])
		self.assertEqual(build["runs"][0], {"runIndex": 1, "lengthFt": 6, "watts": 26.4, "feedMethod": "end"})
		self.assertEqual(build["catalogId"], "tape:TEST-TAPE-24:4.4:50")
		self.assertEqual(build["environment"], "dry-concealed")
		self.assertEqual(
			build["allocations"][1], {"runKey": "2", "supply": 1, "output": 2, "itemCode": "TEST-PSU-96"}
		)
		wet = self.builds["ILL-CF-WET"]
		self.assertEqual((wet["environment"], wet["runs"][0]["feedMethod"]), ("wet", "center"))
		self.assertEqual(wet["catalogId"], "tape:TEST-TAPE-24:6.2:100")

	def test_tape_strip_circuits_expand_one_design_run_each(self):
		doc = copy.deepcopy(next(d for d in RECORDS["docs"] if d["name"] == "ILL-CF-LINEAR"))
		# Separate Feeds: one row per strip, each its own circuit of one strip.
		doc["runs"] = [
			{"run_index": 1, "run_len_mm": 1828.8, "run_watts": 26.4, "run_group": 1, "strip_index": 1, "strip_count": 2},
			{"run_index": 2, "run_len_mm": 1828.8, "run_watts": 26.4, "run_group": 1, "strip_index": 2, "strip_count": 2},
		]
		runs = self.module.linear_build(doc, RECORDS["context"])["runs"]
		self.assertEqual([run["runIndex"] for run in runs], [1, 2])
		self.assertTrue(all("strips" not in run for run in runs))
		# Single Feed: one row carries both strips on one leader.
		doc["runs"] = [
			{"run_index": 1, "run_len_mm": 1828.8, "run_watts": 52.8, "run_group": 1, "strip_index": None, "strip_count": 2}
		]
		runs = self.module.linear_build(doc, RECORDS["context"])["runs"]
		self.assertEqual(runs, [{"runIndex": 1, "lengthFt": 6, "watts": 52.8, "feedMethod": "end", "strips": 2}])

	def test_single_strip_rows_carry_no_strips(self):
		for row in ({}, {"strip_count": 1}, {"strip_count": 0, "strip_index": None}):
			self.assertIsNone(self.module._run_strips(row))
		self.assertEqual(self.module._run_strips({"strip_count": 3}), 3)
		self.assertIsNone(self.module._run_strips({"strip_count": 3, "strip_index": 2}))

	def test_part_number_is_the_configured_products_own(self):
		# A fixture shows its own part number, never its tape's; other builds fall back in order.
		self.assertEqual(self.builds["ILL-CF-LINEAR"]["partNumber"], "TEST-FX-LINEAR-30K-12FT")
		self.assertEqual(self.builds["ILL-CF-WET"]["partNumber"], "TEST-CFG-ITEM-WET")
		self.assertEqual(self.builds["ILL-CTN-00001"]["partNumber"], "TEST-TN-24-30K-WET")
		# A multi-run group is known by its members' part numbers, never its ILL-GRP-<hash> Item code.
		group = self.builds["ILL-CG-00001"]
		self.assertEqual(group["partNumber"], "TEST-TN-24-30K-3FT, TEST-TN-24-30K-6FT")
		self.assertEqual(
			[r["partNumber"] for r in group["runs"]], ["TEST-TN-24-30K-3FT", "TEST-TN-24-30K-6FT"]
		)
		self.assertNotIn("partNumber", self.builds["ILL-CF-LINEAR"]["runs"][0])

	def test_group_without_member_part_numbers_hides_its_item_code(self):
		doc = copy.deepcopy(next(d for d in RECORDS["docs"] if d["name"] == "ILL-CG-00001"))
		snapshot = json.loads(doc["build_snapshot_json"])
		for member in snapshot["members"]:
			member["build"].pop("part_number", None)
		doc["build_snapshot_json"] = json.dumps(snapshot)
		build = self.module.group_build(doc, RECORDS["context"])
		self.assertIsNone(build["partNumber"])

	def test_linear_group_members_find_their_tape_offering(self):
		doc = copy.deepcopy(next(d for d in RECORDS["docs"] if d["name"] == "ILL-CG-00001"))
		snapshot = json.loads(doc["build_snapshot_json"])
		for member in snapshot["members"]:
			member["build"].pop("resolved_items")
			member["build"]["inputs"] = {"tape_offering_id": "TEST-TAPE-24-3000K-STD"}
		doc["build_snapshot_json"] = json.dumps(snapshot)
		self.assertEqual(self.module._offering_names([doc]), {"TEST-TAPE-24-3000K-STD"})
		build = self.module.group_build(doc, RECORDS["context"])
		self.assertEqual(build["catalogId"], "tape:TEST-TAPE-24:4.4:50")
		self.assertEqual(build["offering"], "TEST-TAPE-24-3000K-STD")

	def test_jumpered_tape_runs_are_connected(self):
		build = self.builds["ILL-CTN-00001"]
		self.assertEqual(
			[(run["runIndex"], run["lengthFt"], run["watts"]) for run in build["runs"]],
			[(1, 4.9213, 21.6), (2, 9.8425, 43.3)],
		)
		self.assertEqual(build["protocols"], ["DMX512"])
		self.assertEqual(build["maxRunFtEffective"], 16)

	def test_jumper_over_the_limit_is_an_issue(self):
		records = copy.deepcopy(RECORDS)
		tape = next(doc for doc in records["docs"] if doc["name"] == "ILL-CTN-00001")
		snapshot = json.loads(tape["build_snapshot_json"])
		snapshot["computed"]["max_run_ft_effective"] = 4
		tape["build_snapshot_json"] = json.dumps(snapshot)
		build = self.module.tape_neon_build(tape, records["context"])
		self.assertIn("exceeds the approved run limit", build["issues"][0])

	def test_sheet_and_group(self):
		sheet = self.builds["ILL-CLS-00001"]
		self.assertEqual(
			[(r["runIndex"], r["lengthFt"], r["watts"]) for r in sheet["runs"]],
			[(1, None, 50), (2, None, 40)],
		)
		self.assertEqual(sheet["catalogId"], "sheet:TEST-SHEET")
		group = self.builds["ILL-CG-00001"]
		self.assertEqual(
			[(r["runIndex"], r["lengthFt"], r["watts"]) for r in group["runs"]], [(1, 3, 13.2), (2, 6, 26.4)]
		)
		self.assertEqual([a["runKey"] for a in group["allocations"]], ["1", "2"])
		self.assertIsNone(group["environment"])
		self.assertEqual(group["catalogId"], "tape:TEST-TAPE-24:4.4:50")

	def test_readiness(self):
		readiness = self.payload["readiness"]
		self.assertEqual(readiness["ready"], ["a1linear", "b1tape", "d1group", "e1other", "G1-7"])
		self.assertEqual(
			readiness["needs_data"], [{"key": "f1other", "reason": "Enter the watts for this fixture"}]
		)
		self.assertEqual(readiness["unconfigured"], ["i1new"])
		self.assertEqual(
			readiness["catalog_gaps"],
			[
				{
					"key": "c1sheet",
					"catalogId": "sheet:TEST-SHEET",
					"reason": "This product is not in the design catalog yet",
				}
			],
		)
		self.assertEqual(readiness["missing_line_keys"], ["G1-7"])

	def test_environment_rules(self):
		env = self.module.environment_for
		self.assertEqual(env("Indoor"), "dry-concealed")
		self.assertEqual(env("Outdoor Wet"), "outdoor-exposed")
		self.assertEqual(env("X", {"X": ("Direct Burial", "DB")}), "direct-burial")
		self.assertIsNone(env("Mystery"))
		self.assertIsNone(env(None))


class Gate(unittest.TestCase):
	def values(self, **changes):
		values = {"review_gate_enabled": 1, "review_gate_watts": 1500, "review_gate_dmx": 1}
		return Record(**{**values, "review_gate_phase_dimming": 1, **changes})

	def test_off_unless_settings_and_site_flag(self):
		with load_service(GATE) as (module, _frappe), load_service(EXPANSION) as (expansion, _f):
			payload = expected_payload(expansion, copy.deepcopy(RECORDS))
			with patch.object(module, "gate_enabled", return_value=False):
				result = module.review_requirement(payload["lines"], payload["builds"], self.values())
			self.assertEqual(
				result,
				{
					"required": False,
					"reasons": [],
					"satisfied": True,
					"approved_design": None,
					"override": None,
				},
			)
			with patch.object(module, "gate_enabled", return_value=True):
				result = module.review_requirement(payload["lines"], payload["builds"], self.values())
			self.assertEqual([r["code"] for r in result["reasons"]], ["DMX", "PHASE_DIMMING"])
			self.assertFalse(result["satisfied"])
			reasons = module.reasons_for(
				payload["lines"], payload["builds"], self.values(review_gate_watts=100)
			)
			self.assertEqual(reasons[0]["code"], "LOAD_OVER_THRESHOLD")
			self.assertEqual(reasons[0]["detail"], "403 W")

	def test_satisfied_by_a_matching_approval_or_an_override(self):
		with load_service(GATE) as (module, _frappe), load_service(EXPANSION) as (expansion, _f):
			payload = expected_payload(expansion, copy.deepcopy(RECORDS))
			lines, builds, values = payload["lines"], payload["builds"], self.values()
			prints = {"G1-1": {"fingerprint": "a" * 64, "qty": 2}}
			approved = {
				"name": "SYSD-1",
				"status": "Approved",
				"line_fingerprint_json": json.dumps(prints),
			}
			with patch.object(module, "gate_enabled", return_value=True):
				result = module.review_requirement(lines, builds, values, approved, prints)
				self.assertTrue(result["satisfied"])
				self.assertEqual(result["approved_design"], "SYSD-1")
				changed = {"G1-1": {"fingerprint": "a" * 64, "qty": 3}}
				result = module.review_requirement(lines, builds, values, approved, changed)
				self.assertFalse(result["satisfied"])
				self.assertIsNone(result["approved_design"])
				drafted = {**approved, "status": "In Review"}
				self.assertFalse(
					module.review_requirement(lines, builds, values, drafted, prints)["satisfied"]
				)
				override = {"by": "approver@example.com", "reason": "Customer accepted", "on": "2026-10-09"}
				result = module.review_requirement(lines, builds, values, drafted, prints, override)
				self.assertTrue(result["satisfied"])
				self.assertEqual(result["override"], override)

	def test_design_zones_add_reasons_the_lines_do_not_show(self):
		with load_service(GATE) as (module, _frappe):
			values = self.values()
			design = {"uses_dmx": 1, "uses_phase_dimming": 1}
			self.assertEqual(
				[r["code"] for r in module.design_reasons([], design, values)], ["DMX", "PHASE_DIMMING"]
			)
			self.assertEqual(
				[r["code"] for r in module.design_reasons([{"code": "DMX"}], design, values)],
				["DMX", "PHASE_DIMMING"],
			)
			self.assertEqual(
				module.design_reasons([], design, self.values(review_gate_dmx=0))[0]["code"], "PHASE_DIMMING"
			)
			self.assertEqual(module.design_reasons([], None, values), [])

	def test_override_key_follows_the_lines(self):
		with load_service(GATE) as (module, _frappe):
			one = module.override_key("SCH-1", {"a": {"fingerprint": "x", "qty": 1}})
			self.assertTrue(one.startswith("system_design_gate_override:SCH-1:"))
			self.assertLessEqual(len(one), 140)
			self.assertEqual(one, module.override_key("SCH-1", {"a": {"qty": 1, "fingerprint": "x"}}))
			self.assertNotEqual(one, module.override_key("SCH-1", {"a": {"fingerprint": "x", "qty": 2}}))

	def test_order_block_never_blocks_with_the_flag_off_and_fails_closed_with_it_on(self):
		with load_service(GATE) as (module, frappe_stub):
			frappe_stub.log_error = MagicMock()
			schedule = Record(name="SCH-1")
			with (
				patch.object(module, "_flag_on", return_value=False),
				patch.object(module, "schedule_requirement", side_effect=AssertionError("not called")),
			):
				self.assertIsNone(module.order_block(schedule))
			with (
				patch.object(module, "_flag_on", return_value=True),
				patch.object(module, "schedule_requirement", side_effect=RuntimeError("boom")),
			):
				self.assertIn("could not run", module.order_block(schedule))
			frappe_stub.log_error.assert_called_once()
			required = {
				"required": True,
				"satisfied": False,
				"reasons": [{"code": "DMX", "detail": "DMX control"}],
			}
			with (
				patch.object(module, "_flag_on", return_value=True),
				patch.object(module, "schedule_requirement", return_value=required),
			):
				self.assertEqual(
					module.order_block(schedule),
					"ilLumenate review of the system design is required before ordering: DMX control",
				)
			with (
				patch.object(module, "_flag_on", return_value=True),
				patch.object(module, "schedule_requirement", return_value={**required, "satisfied": True}),
			):
				self.assertIsNone(module.order_block(schedule))


def write_expected():
	with load_service(EXPANSION) as (module, _frappe):
		payload = expected_payload(module, copy.deepcopy(RECORDS))
		(FIXTURES / "expected.json").write_text(
			json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8"
		)


if __name__ == "__main__":
	if "--write" in sys.argv:
		write_expected()
	else:
		unittest.main()
