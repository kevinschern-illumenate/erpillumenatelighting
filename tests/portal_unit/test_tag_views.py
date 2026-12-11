"""Tag views (docs/CAD_TAG_VIEWS_PLAN.md): the Python model and the toolkit's il-tag-* agree on every case."""

import json
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from illumenate_lighting.illumenate_lighting.system_design import tag_views
from tools.cad_toolkit.test import mini_lisp
from tools.cad_toolkit.test.mini_lisp import from_python_json, to_alist

LISP = REPO / "tools/cad_toolkit/lisp"
CASES = json.loads(
	(REPO / "tools/system_designer/fixtures/cad/tag-view-cases.json").read_text(encoding="utf-8")
)


def interpreter():
	interp = mini_lisp.Interpreter()
	for name in (
		"il-util.lsp",
		"il-json.lsp",
		"il-math.lsp",
		"il-sha256.lsp",
		"il-catalog.lsp",
		"il-model.lsp",
	):
		interp.load(LISP / name)
	return interp


def lisp_settings(views):
	"""The drawing settings object the toolkit keeps: kind defaults in tag_views, Type rules in tag_types."""
	return from_python_json({"tag_views": views.get("kinds") or {}, "tag_types": views.get("types") or {}})


class PythonModel(unittest.TestCase):
	def test_cases(self):
		for case in CASES["lines"]:
			with self.subTest(case):
				self.assertEqual(tag_views.normalize(case["kind"], case["view"]), case["normalized"])
				self.assertEqual(
					[list(line) for line in tag_views.lines(case["kind"], case["view"], case["values"])],
					case["lines"],
				)
		for case in CASES["resolve"]:
			with self.subTest(case):
				self.assertEqual(
					tag_views.resolve(case["kind"], case["views"], case["object"], case["type"]),
					case["expected"],
				)

	def test_presets_and_labels(self):
		self.assertEqual(
			tag_views.presets("RUN"),
			[
				("Standard", ""),
				("Full", "id,type,style,length,part"),
				("Type only", "type"),
				("Type and length", "type,length"),
				("Tag only", "id"),
				("None", "none"),
			],
		)
		self.assertEqual(
			[name for name, _view in tag_views.presets("CABINET")], ["Standard", "Full", "Tag only", "None"]
		)
		self.assertEqual(tag_views.label("RUN", "TYPE"), "Type only")
		self.assertEqual(tag_views.label("RUN", "length,type"), "Custom: Length, Type")
		self.assertEqual(tag_views.label("PSU", "standard"), "Standard")

	def test_clean_views_keeps_known_kinds_and_bounded_rules(self):
		cleaned = tag_views.clean_views(
			{
				"kinds": {"RUN": "Type", "TOASTER": "id", "WIRE": "", "PSU": "none"},
				"types": {"L1": "type,length,bogus", " ": "type", "L2": "", "L3": "NONE", "L4": "Full"},
				"objects": {"CAB-01": "rating", "X": 4},
				"other": 1,
			}
		)
		self.assertEqual(
			cleaned,
			{
				"kinds": {"RUN": "type", "PSU": "none"},
				"types": {"L1": "type,length", "L2": "standard", "L3": "none", "L4": "full"},
				"objects": {"CAB-01": "rating", "X": "standard"},
			},
		)
		self.assertEqual(tag_views.clean_views(None), {"kinds": {}, "types": {}, "objects": {}})
		with self.assertRaises(ValueError):
			tag_views.clean_views(["RUN"])


class LispParity(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.lisp = interpreter()

	def test_lines_and_normalized_views_match(self):
		for case in CASES["lines"]:
			with self.subTest(case):
				self.assertEqual(
					self.lisp.call("il-tag-normalize", case["kind"], case["view"]), case["normalized"]
				)
				lines = self.lisp.call("il-tag-lines", case["kind"], case["view"], to_alist(case["values"]))
				self.assertEqual(
					[[line.car, line.cdr] if hasattr(line, "car") else list(line) for line in lines],
					case["lines"],
				)

	def test_resolution_order_matches(self):
		for case in CASES["resolve"]:
			with self.subTest(case):
				override = (case["views"].get("objects") or {}).get(case["object"])
				view = self.lisp.call(
					"il-tag-resolve", case["kind"], override, case["type"], lisp_settings(case["views"])
				)
				self.assertEqual(view, case["expected"])

	def test_presets_and_labels_match(self):
		for kind in tag_views.KINDS:
			with self.subTest(kind):
				presets = self.lisp.call("il-tag-presets", kind)
				pairs = [(item.car, item.cdr) if hasattr(item, "car") else tuple(item) for item in presets]
				self.assertEqual(pairs, tag_views.presets(kind))
				self.assertEqual(self.lisp.call("il-tag-label", kind, "id"), tag_views.label(kind, "id"))
		self.assertEqual(self.lisp.call("il-tag-label", "RUN", "length,type"), "Custom: Length, Type")

	def test_kinds_match(self):
		for kind, spec in tag_views.KINDS.items():
			with self.subTest(kind):
				self.assertEqual(self.lisp.call("il-tag-slots", kind), list(spec["slots"]))
				self.assertEqual(self.lisp.call("il-tag-known", kind), list(spec["fields"]))
				self.assertEqual(bool(self.lisp.call("il-tag-omit-p", kind)), spec["omit"])


if __name__ == "__main__":
	unittest.main()
