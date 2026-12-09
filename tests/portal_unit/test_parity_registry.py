"""The feature parity registry (``tools/parity/features.json``) is complete and honest.

One row per toolkit command, ILCHECK code, ``ilq/2`` package key, ``cad-catalog/1`` key, Bluebeam custom
column and Subject kind, and Bluebeam reader check, with what AutoCAD, Bluebeam and the DXF upload do for
it. These gates fail when one of those lists changes without its row, when a row claims Bluebeam support
without tests that exist, or when a check said to run on the server is neither ported nor handled by a
function that exists. See ``tools/parity/README.md``.
"""

import ast
import json
import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from illumenate_lighting.illumenate_lighting.system_design import drawing_checks
from tools.cad_toolkit import package_bundle

REGISTRY = REPO / "tools/parity/features.json"
LISP = REPO / "tools/cad_toolkit/lisp"
ILQ_SCHEMA = REPO / "illumenate_lighting/public/system_designer/schema/ilq.schema.json"
CATALOG_SAMPLE = REPO / "tools/system_designer/fixtures/cad/catalog.sample.json"
CAD_CATALOG = REPO / "illumenate_lighting/illumenate_lighting/system_design/cad_catalog.py"
CONVENTIONS = REPO / "tools/bluebeam/conventions.json"
SYMBOL_GENERATOR = REPO / "tools/cad_toolkit/symbols/build_symbol_library.py"
SYMBOLS_JSON = REPO / "tools/cad_toolkit/symbols/symbols.json"
BLUEBEAM_KIT = REPO / "illumenate_lighting/illumenate_lighting/system_design/bluebeam_kit.py"
BLUEBEAM_READER = REPO / "illumenate_lighting/illumenate_lighting/portal/bluebeam_ingest.py"

SCHEMA = "parity-features/1"
STATUSES = ("supported", "server", "planned", "not_applicable", "toolkit_only")
KINDS = ("command", "check", "package", "catalog", "column", "subject", "reader_check")
FRONT_ENDS = ("autocad", "bluebeam", "dxf")
READER_CHECKS = {
	"BB_NO_SCALE",
	"BB_LENGTH_MISMATCH",
	"BB_UNKNOWN_STYLE",
	"BB_KIT_OUTDATED",
	"BB_IGNORED_MARKUPS",
}
# Catalog keys build_payload adds only when the loaded data has them.
OPTIONAL_CATALOG_KEYS = {"dimming_protocols", "library_types"}
# The kit ships the registry and refuses price or cost keys in it (cad_catalog.forbidden_keys, D6).
FORBIDDEN_KEY = re.compile(r"price|cost|msrp|^rate$|^rank$|selling_rate", re.IGNORECASE)

DATA = json.loads(REGISTRY.read_text(encoding="utf-8"))
FEATURES = DATA["features"]


def rows(kind):
	return [row for row in FEATURES if row["kind"] == kind]


def names(kind):
	return {row.get("name", row["id"]) for row in rows(kind)}


def lisp_codes():
	"""Every ILCHECK code the toolkit emits: ``(il-add "CODE" ...)`` / ``(il-issue "CODE" ...)``, and the
	codes ``il-length-limit`` returns for il-check to add."""
	codes = set()
	for path in sorted(LISP.glob("*.lsp")):
		text = path.read_text(encoding="ascii")
		codes |= set(re.findall(r'\((?:il-add|il-issue)\s+"([A-Z][A-Z0-9_]+)"', text))
		codes |= set(re.findall(r'\(list\s+"(RUN_(?:UNDER_MIN|OVER_MAX)_LENGTH)"', text))
	return codes


def build_payload_keys():
	"""The top-level keys ``cad_catalog.build_payload`` writes: its ``payload = {...}`` literal and every
	``payload["key"] = ...`` after it (read from the source: the module needs Frappe)."""
	tree = ast.parse(CAD_CATALOG.read_text(encoding="utf-8"))
	function = next(
		node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "build_payload"
	)
	keys = set()
	for node in ast.walk(function):
		if not isinstance(node, ast.Assign):
			continue
		for target in node.targets:
			if isinstance(target, ast.Name) and target.id == "payload" and isinstance(node.value, ast.Dict):
				keys |= {key.value for key in node.value.keys if isinstance(key, ast.Constant)}
			if (
				isinstance(target, ast.Subscript)
				and isinstance(target.value, ast.Name)
				and target.value.id == "payload"
				and isinstance(target.slice, ast.Constant)
			):
				keys.add(target.slice.value)
	return keys


def symbol_names():
	"""The block names of ``build_symbol_library.PLAN`` and ``REAL`` (read from the source: the module
	draws with ezdxf, a dev-only dependency)."""
	tree = ast.parse(SYMBOL_GENERATOR.read_text(encoding="utf-8"))
	found = []
	for node in tree.body:
		if (
			isinstance(node, ast.Assign)
			and any(isinstance(target, ast.Name) and target.id in ("PLAN", "REAL") for target in node.targets)
			and isinstance(node.value, ast.List)
		):
			found += [entry.elts[1].value for entry in node.value.elts if isinstance(entry, ast.Tuple)]
	return found


def entries():
	"""``(row, front end, entry)`` for every front end of every row."""
	for row in FEATURES:
		for front_end in FRONT_ENDS:
			yield row, front_end, row.get(front_end)


def function_exists(reference):
	"""``path/to/module.py::name``: the file exists and defines ``name``."""
	path, _sep, name = reference.partition("::")
	source = REPO / path
	return (
		bool(name)
		and source.is_file()
		and re.search(rf"\bdef {re.escape(name)}\(", source.read_text(encoding="utf-8"))
	)


class Shape(unittest.TestCase):
	def test_schema_and_statuses(self):
		self.assertEqual(DATA["schema"], SCHEMA)
		self.assertEqual(tuple(DATA["statuses"]), STATUSES)

	def test_ids_are_unique(self):
		ids = [row["id"] for row in FEATURES]
		self.assertEqual(sorted(id_ for id_ in set(ids) if ids.count(id_) > 1), [])

	def test_every_row_says_what_each_front_end_does(self):
		for row, front_end, entry in entries():
			with self.subTest(row["id"], front_end=front_end):
				self.assertIn(row["kind"], KINDS)
				self.assertIsInstance(entry, dict)
				self.assertIn(entry.get("status"), STATUSES)
				self.assertTrue(str(entry.get("how") or "").strip(), "say how, or why not")

	def test_planned_rows_name_their_work_package(self):
		for row, front_end, entry in entries():
			if entry["status"] == "planned" and front_end == "bluebeam":
				with self.subTest(row["id"]):
					self.assertRegex(entry.get("wp") or "", r"^WP\d+$")

	def test_supported_bluebeam_rows_list_tests_that_exist(self):
		for row, front_end, entry in entries():
			listed = entry.get("tests") or []
			if front_end == "bluebeam" and entry["status"] == "supported":
				with self.subTest(row["id"]):
					self.assertTrue(listed, "a supported Bluebeam row lists the tests that prove it")
			for test in listed:
				with self.subTest(row["id"], front_end=front_end, test=test):
					self.assertRegex(test, r"^tests/.+\.py::test_\w+$")
					self.assertTrue(function_exists(test), f"{test} does not exist")

	def test_handled_by_names_a_function_that_exists(self):
		for row, front_end, entry in entries():
			if entry.get("handled_by"):
				with self.subTest(row["id"], front_end=front_end):
					self.assertTrue(
						function_exists(entry["handled_by"]), f"{entry['handled_by']} does not exist"
					)

	def test_no_price_or_cost_keys(self):
		def keys(value):
			if isinstance(value, dict):
				for key, child in value.items():
					yield key
					yield from keys(child)
			elif isinstance(value, list):
				for child in value:
					yield from keys(child)

		self.assertEqual([key for key in keys(DATA) if FORBIDDEN_KEY.search(str(key))], [])


class Complete(unittest.TestCase):
	def test_every_toolkit_command_has_a_row(self):
		self.assertEqual(names("command"), set(package_bundle.COMMANDS))

	def test_every_ilcheck_code_has_a_row(self):
		codes = lisp_codes()
		self.assertTrue(drawing_checks.PORTED_CODES <= codes, "the scan finds every ported code")
		self.assertEqual(names("check"), codes)

	def test_server_checks_are_ported_or_handled_elsewhere(self):
		for row in rows("check"):
			entry = row["bluebeam"]
			if entry["status"] == "server":
				with self.subTest(row["id"]):
					self.assertTrue(
						row["id"] in drawing_checks.PORTED_CODES or entry.get("handled_by"),
						"not in drawing_checks.PORTED_CODES: name the function that handles it in handled_by",
					)

	def test_every_ported_check_runs_on_the_server_for_bluebeam(self):
		status = {row["id"]: row["bluebeam"]["status"] for row in rows("check")}
		for code in sorted(drawing_checks.PORTED_CODES):
			with self.subTest(code):
				self.assertEqual(status.get(code), "server")

	def test_every_package_key_has_a_row(self):
		schema = json.loads(ILQ_SCHEMA.read_text(encoding="utf-8"))
		self.assertEqual(names("package"), set(schema["properties"]))

	def test_every_catalog_key_has_a_row(self):
		sample = set(json.loads(CATALOG_SAMPLE.read_text(encoding="utf-8")))
		built = build_payload_keys()
		self.assertTrue(OPTIONAL_CATALOG_KEYS <= built)
		self.assertEqual(names("catalog"), sample | built)

	def test_every_bluebeam_column_and_subject_has_a_row(self):
		conventions = json.loads(CONVENTIONS.read_text(encoding="utf-8"))
		self.assertEqual(names("column"), {column["name"] for column in conventions["columns"]})
		self.assertEqual(names("subject"), {subject["kind"] for subject in conventions["subjects"]})

	def test_every_reader_check_has_a_row(self):
		expected = set(READER_CHECKS)
		if BLUEBEAM_READER.is_file():
			expected |= set(
				re.findall(r'"(BB_[A-Z][A-Z0-9_]+)"', BLUEBEAM_READER.read_text(encoding="utf-8"))
			)
		self.assertEqual(names("reader_check"), expected)

	def test_every_symbol_reaches_the_bluebeam_kit(self):
		if not BLUEBEAM_KIT.is_file():
			self.skipTest("system_design/bluebeam_kit.py (the Bluebeam kit generator) does not exist yet")
		kit = BLUEBEAM_KIT.read_text(encoding="utf-8")
		if "symbols.json" not in kit or 'symbols.get("symbols")' not in kit:
			self.skipTest("bluebeam_kit.py does not read symbols.json and make a tool per symbol yet")
		if not SYMBOLS_JSON.is_file():
			self.skipTest("tools/cad_toolkit/symbols/symbols.json is not generated yet")
		library = {
			symbol["name"] for symbol in json.loads(SYMBOLS_JSON.read_text(encoding="utf-8"))["symbols"]
		}
		expected = symbol_names()
		self.assertTrue(expected, "PLAN and REAL list the symbols")
		self.assertEqual(
			sorted(set(expected) - library), [], "run build_symbol_library and commit symbols.json"
		)


if __name__ == "__main__":
	unittest.main()
