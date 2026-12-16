"""``ilq/2`` package contract parity with the TypeScript schema (draw-to-quote plan 1.5)."""

import copy
import json
import unittest
from pathlib import Path

from test_services import ROOT, load_service

FIXTURES = Path(__file__).resolve().parents[2] / "tools/system_designer/fixtures/cad/packages"


def fixture(path):
	return json.loads((FIXTURES / path).read_text(encoding="utf-8"))


class IlqContract(unittest.TestCase):
	def setUp(self):
		self.context = load_service(ROOT + ".system_design.ilq_schema")
		self.module, _frappe = self.context.__enter__()

	def tearDown(self):
		self.context.__exit__(None, None, None)

	def test_python_accepts_and_rejects_the_same_fixtures(self):
		for path in sorted((FIXTURES / "valid").glob("*.json")):
			with self.subTest(path.name):
				self.assertEqual(self.module.validate_package(fixture(f"valid/{path.name}")), [])
		for path in sorted((FIXTURES / "invalid").glob("*.json")):
			with self.subTest(path.name):
				self.assertNotEqual(self.module.validate_package(fixture(f"invalid/{path.name}")), [])

	def test_parse_fills_defaults(self):
		package = self.module.parse_package(json.dumps(fixture("valid/minimal.json")))
		self.assertEqual(package["rooms"], [])
		self.assertEqual(package["runs"][0]["segments"][0]["end_type"], "ENDCAP")
		self.assertEqual(package["runs"][0]["feed"], {"method": "end", "point_handles": []})
		self.assertEqual(package["target"], {"schedule": "", "schedule_version": 0, "project": ""})

	def test_problems_name_the_path(self):
		with self.assertRaises(self.module.PackageError) as caught:
			self.module.parse_package(fixture("invalid/unknown-room.json"))
		self.assertIn("runs/0/room", caught.exception.problems[0])

	def test_size_and_json_limits(self):
		with self.assertRaisesRegex(self.module.PackageError, "5 MB"):
			self.module.parse_package("x" * (5 * 1024 * 1024 + 1))
		with self.assertRaisesRegex(self.module.PackageError, "not valid JSON"):
			self.module.parse_package("{")

	def test_windows_code_page_files_are_read(self):
		# AutoCAD writes text in the Windows code page: toolkits before 0.10.1 wrote a degree sign as byte
		# 0xB0, which is not UTF-8 ("The file could not be read").
		package = fixture("valid/minimal.json")
		package["rooms"] = [{"id": "R-1", "name": "Bay 90\u00b0 \u2013 Caf\u00e9"}]
		package["runs"][0]["room"] = "R-1"
		raw = json.dumps(package, ensure_ascii=False).encode("cp1252")
		with self.assertRaises(UnicodeDecodeError):
			raw.decode("utf-8")
		self.assertEqual(self.module.parse_package(raw)["rooms"][0]["name"], "Bay 90\u00b0 \u2013 Caf\u00e9")
		utf8 = json.dumps(package, ensure_ascii=False).encode("utf-8-sig")
		self.assertEqual(self.module.parse_package(utf8)["rooms"][0]["name"], "Bay 90\u00b0 \u2013 Caf\u00e9")
		self.assertEqual(self.module.decode_text(b"\x81\xb0"), "\x81\u00b0")

	def test_room_ids_from_older_toolkits_are_repaired(self):
		# Toolkits before 0.10.2 kept an apostrophe from the room name in its id ("is not valid under any
		# of the given schemas"); the import gives the room a valid id and points every reference at it.
		package = fixture("valid/fixture-types.json")
		package["rooms"] = [
			{"id": "Z-117-MEN'S-RESTROOM", "name": "117 MEN'S RESTROOM"},
			{"id": "Z-117-MENS-RESTROOM", "name": "117 Mens Restroom"},
			{"id": "Z-116-WOMEN'S-RESTROOM", "name": "116 WOMEN'S RESTROOM"},
		]
		for fixture_row in package["fixtures"]:
			fixture_row["room"] = "Z-117-MEN'S-RESTROOM"
		package["fixtures"][-1]["room"] = "Z-116-WOMEN'S-RESTROOM"
		package["runs"][0]["room"] = "Z-116-WOMEN'S-RESTROOM"
		parsed = self.module.parse_package(json.dumps(package))
		self.assertEqual(
			[room["id"] for room in parsed["rooms"]],
			["Z-117-MENS-RESTROOM-2", "Z-117-MENS-RESTROOM", "Z-116-WOMENS-RESTROOM"],
		)
		self.assertEqual(parsed["fixtures"][0]["room"], "Z-117-MENS-RESTROOM-2")
		self.assertEqual(parsed["fixtures"][-1]["room"], "Z-116-WOMENS-RESTROOM")
		self.assertEqual(parsed["runs"][0]["room"], "Z-116-WOMENS-RESTROOM")

	def test_run_ids_from_older_toolkits_are_repaired(self):
		# Toolkits before 0.13.1 made a run id from its schedule Type as typed, so a Type with a space gave
		# "DEN LEFT-01" ("psus/0/runs/0: 'DEN LEFT-01' does not match ..."); the import cleans the id and
		# points the PSU run lists, wire ends and overrides at it.
		package = fixture("valid/minimal.json")
		base = package["runs"][0]
		package["runs"] = []
		for run_id, handle, fixture_type in (
			("DEN LEFT-01", "1A", "DEN LEFT"),
			("DEN RIGHT-01", "1B", "DEN RIGHT"),
			("T1-01", "1C", "T1"),
			("WALL 1-01", "1D", "WALL 1"),
		):
			run = copy.deepcopy(base)
			run.update(id=run_id, handle=handle, fixture_type=fixture_type)
			package["runs"].append(run)
		package["cabinets"] = [{"id": "CAB-01"}]
		package["psus"] = [
			{"id": "PS-01", "cabinet": "CAB-01", "runs": ["WALL 1-01", "T1-01"]},
			{"id": "PS-02", "cabinet": "CAB-01", "runs": ["DEN RIGHT-01"]},
		]
		package["wire_paths"] = [
			{"id": "W-01", "from": "PS-01", "to": "WALL 1-01", "kind": "lv", "path_length_in": 50},
			{"id": "W-02", "from": "CAB-01", "to": "DEN LEFT-01", "kind": "lv", "path_length_in": 40},
		]
		package["check"]["overrides"] = [{"code": "TAPE_RUN_TOO_LONG", "ref": "DEN LEFT-01", "note": "Split"}]
		self.assertTrue(self.module.validate_package(package))
		parsed = self.module.parse_package(json.dumps(package))
		self.assertEqual(
			[(run["id"], run["fixture_type"]) for run in parsed["runs"]],
			[("DEN-LEFT-01", "DEN LEFT"), ("DEN-RIGHT-01", "DEN RIGHT"), ("T1-01", "T1"), ("WALL-1-01", "WALL 1")],
		)
		self.assertEqual([psu["runs"] for psu in parsed["psus"]], [["WALL-1-01", "T1-01"], ["DEN-RIGHT-01"]])
		self.assertEqual(
			[(wire["from"], wire["to"]) for wire in parsed["wire_paths"]],
			[("PS-01", "WALL-1-01"), ("CAB-01", "DEN-LEFT-01")],
		)
		self.assertEqual(parsed["check"]["overrides"][0]["ref"], "DEN-LEFT-01")
		# A valid package is left exactly as it was.
		valid = fixture("valid/job-20-runs.json")
		self.assertEqual(self.module.repair_run_ids(valid), {})
		self.assertEqual(valid, fixture("valid/job-20-runs.json"))

	def test_repaired_run_ids_are_unique_and_follow_groups_and_zones(self):
		package = {
			"runs": [
				{"id": "WALL 1-01"},
				{"id": "A/B-01"},
				{"id": "A B-01"},
				{"id": "A-B-01"},
				{"id": "''"},
				{"id": "X" * 39 + " 1-01"},
				{"id": "OK-01"},
			],
			"psus": [{"id": "WALL-1-01", "runs": ["WALL 1-01"]}],
			"groups": [{"id": "G-01", "runs": ["A/B-01", "A B-01", "OK-01"]}],
			"zones": [{"id": "ZN-1", "runs": ["A B-01", "OK-01"]}],
			"wire_paths": [{"id": "W-01", "from": "WALL-1-01", "to": "WALL 1-01"}],
		}
		renamed = self.module.repair_run_ids(package)
		self.assertEqual(
			renamed,
			{
				"''": "Run",
				"A B-01": "A-B-01-2",
				"A/B-01": "A-B-01-3",
				"WALL 1-01": "WALL-1-01-2",
				"X" * 39 + " 1-01": "X" * 39,
			},
		)
		for new in renamed.values():
			self.assertRegex(new, self.module.CAD_ID)
		self.assertEqual(package["psus"][0]["runs"], ["WALL-1-01-2"])
		self.assertEqual(package["groups"][0]["runs"], ["A-B-01-3", "A-B-01-2", "OK-01"])
		self.assertEqual(package["zones"][0]["runs"], ["A-B-01-2", "OK-01"])
		self.assertEqual((package["wire_paths"][0]["from"], package["wire_paths"][0]["to"]), ("WALL-1-01", "WALL-1-01-2"))
		self.assertEqual(self.module.repair_run_ids(package), {}, "a second pass changes nothing")
		self.assertEqual(self.module.repair_run_ids({"runs": "x"}), {})
		self.assertEqual(self.module.repair_run_ids([]), {})

	def test_handles_are_unique_ignoring_case(self):
		package = fixture("valid/minimal.json")
		run = copy.deepcopy(package["runs"][0])
		run.update(id="T1-02", handle="1a")
		package["runs"].append(run)
		self.assertTrue(any("Duplicate handle" in problem for problem in self.module.validate_package(package)))

	def test_sources_are_derived_for_old_packages(self):
		package = self.module.parse_package(fixture("valid/minimal.json"))
		self.assertEqual(package["source"]["tool"], "autocad")
		self.assertEqual(package["source"]["input"], "ilq")
		self.assertEqual(package["sheets"], [])
		self.assertEqual(package["counts"], [])
		dxf = fixture("valid/minimal.json")
		dxf["toolkit"] = {"version": "dxf-1", "platform": "DXF upload"}
		self.assertEqual(self.module.parse_package(dxf)["source"]["tool"], "dxf")

	def test_sheets_counts_and_scale_claims(self):
		package = self.module.parse_package(fixture("valid/sheets-two-levels.json"))
		self.assertEqual([sheet["id"] for sheet in package["sheets"]], ["L1", "L2"])
		self.assertEqual(package["source"]["tool"], "autocad")
		for name, path in (
			("unknown-sheet.json", "runs/1/sheet"),
			("count-unknown-room.json", "counts/0/room"),
			("scale-claim-mismatch.json", "sheets/1/scale/status"),
		):
			with self.subTest(name):
				problems = self.module.validate_package(fixture(f"invalid/{name}"))
				self.assertTrue(any(problem.startswith(path) for problem in problems), problems)

	def test_twenty_run_job(self):
		package = self.module.parse_package(fixture("valid/job-20-runs.json"))
		self.assertEqual(len(package["runs"]), 20)
		self.assertEqual({run["style"]["family"] for run in package["runs"]}, {"LED Tape", "LED Neon", "COB Tape", "Extrusion Kit", "Linear Fixture"})


	def test_groups_and_stacked_copies(self):
		package = self.module.parse_package(fixture("valid/group-stack.json"))
		self.assertEqual(package["runs"][0]["copies"], 4)
		self.assertEqual(package["groups"][0]["power"], {"include_supplies": True, "allocation": "grouped"})
		self.assertEqual(package["groups"][0]["erp"], {})
		# Packages without groups get the defaults, so the import reads every key the same way.
		plain = self.module.parse_package(fixture("valid/minimal.json"))
		self.assertEqual(plain["groups"], [])
		self.assertEqual(plain["runs"][0]["copies"], 1)
		for name, problem in (
			("group-unknown-run.json", "groups/0/runs/1: Unknown run: T9-99"),
			("group-run-twice.json", "groups/1/runs/0: Run is in two groups: T1-01"),
			("group-too-many.json", "groups/0/runs: Group G-01 has 13 runs; a group holds at most 12"),
			("group-copies-without-group.json", "runs/0/copies: Stacked run T1-01 is in no group"),
			("group-id-clash.json", "groups: Group id is used elsewhere: PS-01"),
		):
			with self.subTest(name):
				problems = self.module.validate_package(fixture(f"invalid/{name}"))
				self.assertTrue(any(p.startswith(problem) for p in problems), problems)

	def test_a_group_over_12_runs_is_named_not_listed(self):
		package = fixture("invalid/group-too-many.json")
		runs = package["runs"]
		for index in range(16 - len(runs)):
			runs.append({**runs[-1], "id": f"T1-{50 + index}", "handle": f"7{index:02X}", "copies": 1})
		package["groups"][0]["runs"] = [run["id"] for run in runs[:16]]
		for run in runs:
			run["copies"] = 1
		problems = self.module.validate_package(package)
		self.assertIn(
			"groups/0/runs: Group G-01 has 16 runs; a group holds at most 12 (copies included). "
			"Split it into smaller groups: in AutoCAD, ILGROUP Split divides it evenly",
			problems,
		)
		self.assertFalse([problem for problem in problems if "is too long" in problem], problems)

	def test_a_wire_may_end_at_a_group(self):
		package = fixture("valid/group-stack.json")
		self.assertEqual(package["wire_paths"][0]["to"], "G-01")
		self.assertEqual(self.module.validate_package(package), [])


if __name__ == "__main__":
	unittest.main()
