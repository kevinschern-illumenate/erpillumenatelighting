"""Bluebeam WP5/WP6/WP8: a Revu-marked-up PDF becomes an ilq/2 package (synthetic PDFs built with pypdf)."""

import base64
import csv
import hashlib
import io
import sys
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
	sys.path.insert(0, str(REPO_ROOT))

from pypdf import PdfWriter
from pypdf.generic import (
	ArrayObject,
	ByteStringObject,
	DecodedStreamObject,
	DictionaryObject,
	FloatObject,
	NameObject,
	NumberObject,
	TextStringObject,
)

from illumenate_lighting.illumenate_lighting.portal import bluebeam_ingest
from illumenate_lighting.illumenate_lighting.system_design import ilq_schema

# 1 in of paper = 4 ft: 72 user space units are 48 in, so one unit is 2/3 in.
FT_PER_UNIT = 4 / 72
IN_PER_UNIT = 48 / 72

CATALOG = {
	"schema": "cad-catalog/1",
	"snapshot_hash": "a" * 64,
	"hash": "b" * 64,
	"generated_at": "2026-12-01T10:00:00",
	"styles": [
		{
			"id": "preset:PRE-1",
			"code": "HD27-DRY",
			"label": "HD 27K Dry",
			"family": "LED Tape",
			"template": "led-hd-sw",
			"selections": {"cct": "2700K"},
			"scope": "mine",
		},
		{
			"id": "preset:PRE-2",
			"code": "KIT-A",
			"label": "Kit A",
			"family": "Extrusion Kit",
			"template": "KIT-1",
			"selections": {"finish": "Black"},
			"tape": {"family": "LED Tape", "template": "led-hd-sw", "selections": {"cct": "3000K"}},
			"scope": "company",
		},
	],
	"templates": [{"family": "LED Tape", "code": "led-hd-sw"}, {"family": "LED Neon", "code": "neon-x"}],
	"fixture_templates": [{"family": "Linear Fixture", "code": "ILL-RA01-SW"}],
	"kit_templates": [{"family": "Extrusion Kit", "code": "KIT-1"}],
	"library_types": [
		{
			"id": "FT-0001",
			"version": 2,
			"code": "D1",
			"description": "Downlight",
			"size_rule": "symbol",
			"manufacturer_name": "Acme",
			"fixture_model_number": "A-1",
			"watts_each": 10,
			"voltage_class": "Line Voltage",
			"third_party_drive": "bogus",
			"symbol": {"entities": [{"kind": "circle", "c": [0, 0], "r": 0.1}]},
		}
	],
}


def name(value):
	return NameObject(value)


def numbers(*values):
	return ArrayObject(FloatObject(v) for v in values)


def number_format(unit, factor):
	return DictionaryObject(
		{
			name("/Type"): name("/NumberFormat"),
			name("/U"): TextStringObject(unit),
			name("/C"): FloatObject(factor),
			name("/D"): NumberObject(100),
		}
	)


def measure(x_factor=FT_PER_UNIT):
	return DictionaryObject(
		{
			name("/Type"): name("/Measure"),
			name("/Subtype"): name("/RL"),
			name("/R"): TextStringObject("1 in = 4 ft"),
			name("/X"): ArrayObject([number_format("ft", x_factor), number_format("in", 12)]),
			name("/D"): ArrayObject([number_format("ft", 1), number_format("in", 12)]),
			name("/A"): ArrayObject([number_format("sq ft", 1)]),
		}
	)


def mark(subtype, subject, nm=None, *, points=None, rect=None, contents=None, path=None, own_measure=None):
	"""One annotation: ``points`` are /Vertices (or /L for a Line); /Rect defaults to their box."""
	values = {name("/Type"): name("/Annot"), name("/Subtype"): name(subtype)}
	if subject is not None:
		values[name("/Subj")] = TextStringObject(subject)
	if nm:
		values[name("/NM")] = TextStringObject(nm)
	if contents:
		values[name("/Contents")] = TextStringObject(contents)
	flat = [value for point in points or [] for value in point]
	if points:
		values[name("/L" if subtype == "/Line" else "/Vertices")] = numbers(*flat)
	if path:
		values[name("/Path")] = ArrayObject(numbers(*entry) for entry in path)
		flat = flat or [value for entry in path for value in entry]
	if rect is None and flat:
		xs, ys = flat[0::2], flat[1::2]
		rect = (min(xs) - 2, min(ys) - 2, max(xs) + 2, max(ys) + 2)
	values[name("/Rect")] = numbers(*(rect or (0, 0, 10, 10)))
	if own_measure is not None:
		values[name("/Measure")] = own_measure
	return DictionaryObject(values)


def build_pdf(pages, labels=None, private=None):
	"""``pages``: ``[(annotations, scaled)]``; a scaled page has one viewport over the whole sheet.
	``private``: ``{annotation index on page 1: {key: function(writer) -> value}}`` for private keys that
	need the writer (indirect objects, streams)."""
	writer = PdfWriter()
	for index, keys in (private or {}).items():
		for key, make in keys.items():
			pages[0][0][index][name(key)] = make(writer)
	for annotations, scaled in pages:
		page = writer.add_blank_page(1224, 792)
		if scaled:
			page[name("/VP")] = ArrayObject(
				[
					DictionaryObject(
						{
							name("/Type"): name("/Viewport"),
							name("/BBox"): numbers(0, 0, 1224, 792),
							name("/Name"): TextStringObject("Plan"),
							name("/Measure"): measure(),
						}
					)
				]
			)
		if annotations:
			page[name("/Annots")] = ArrayObject(writer._add_object(item) for item in annotations)
	for index, label in enumerate(labels or []):
		writer.set_page_label(index, index, prefix=label)
	buffer = io.BytesIO()
	writer.write(buffer)
	return buffer.getvalue()


KITCHEN = [(50, 50), (650, 50), (650, 450), (50, 450)]
PANTRY = [(400, 300), (600, 300), (600, 440), (400, 440)]


def clean_marks(order=1, extra=()):
	"""Two runs of one style in a room, and a markup that is not ilLumenate's."""
	items = [
		mark("/Polygon", "IL Room Kitchen", "ROOM1", points=KITCHEN),
		mark(
			"/PolyLine",
			"IL Run HD27-DRY @L1",
			"RUN1",
			points=[(100, 100), (172, 100), (172, 136)],
			contents="6' 0\"",
		),
		mark("/PolyLine", "IL Run HD27-DRY @L1", "RUN2", points=[(100, 200), (244, 200)]),
		mark("/Line", "Length Measurement", "OTHER1", points=[(10, 10), (20, 10)]),
		*extra,
	]
	return items[::order]


def clean_pdf(order=1, extra=()):
	return build_pdf([(clean_marks(order, extra), True)], labels=["E-101"])


def full_pdf():
	page1 = [
		mark("/Polygon", "IL Room Kitchen", "ROOM1", points=KITCHEN),
		mark("/Polygon", "IL Room  pantry", "ROOM2", points=PANTRY),
		mark(
			"/PolyLine",
			"IL Run HD27-DRY @L1",
			"RUN1",
			points=[(100, 100), (172, 100), (172, 136)],
			contents="6' 0\"",
		),
		mark("/Line", "il  run   hd27-dry", "RUN2", points=[(100, 200), (208, 200)], contents="7' 0\""),
		mark("/PolyLine", "IL Run led-hd-sw @L3", "RUN3", points=[(450, 320), (522, 320)]),
		mark("/PolyLine", "IL Run NOPE", "RUN4", points=[(100, 400), (130, 400)]),
		mark("/PolyLine", "IL Run KIT-1", "RUN5", points=[(100, 420), (130, 420)]),
		mark("/Polygon", "IL Run HD27-DRY", "RUN6", points=[(100, 430), (130, 430), (130, 440)]),
		mark("/Circle", "IL Fixture D1", "FIX1", rect=(300, 300, 310, 310)),
		mark("/Circle", "IL Fixture X9", "FIX2", rect=(320, 300, 330, 310)),
		mark("/Square", "IL Cabinet @CAB-A", "CAB1", rect=(700, 50, 800, 150)),
		mark("/Circle", "IL PSU PS-96-24", "PSU1", rect=(720, 60, 730, 70)),
		mark("/Circle", "IL Control DMXC-TW @C-01", "CTL1", rect=(740, 60, 750, 70)),
		mark("/PolyLine", "IL Wire lv", "WIRE1", points=[(725, 65), (725, 103), (103, 103)]),
		mark("/PolyLine", "IL Wire lv", "WIRE2", points=[(745, 65), (1000, 700)]),
		mark("/Circle", "IL Feed", "FEED1", rect=(170, 132, 174, 140)),
		mark("/Line", "IL Jumper", "JMP1", points=[(172, 136), (180, 136)]),
		mark("/Line", "IL Foo bar", "FOO1", points=[(172, 136), (180, 136)]),
		mark("/Line", "Length Measurement", "OTHER1", points=[(10, 10), (20, 10)]),
		mark("/Polygon", "Cloud", "OTHER2", points=[(10, 10), (20, 10), (20, 20)]),
		mark("/Popup", None, "POP1"),
	]
	page2 = [
		mark("/PolyLine", "IL Run HD27-DRY @L1", "RUN9", points=[(100, 100), (200, 100)]),
		mark("/Circle", "IL Fixture D1", "FIX9", rect=(300, 300, 310, 310)),
		mark("/Polygon", "IL Room Kitchen", "ROOM9", points=KITCHEN),
	]
	return build_pdf([(page1, True), (page2, False)], labels=["E-101", "E-102"])


def read(data, options=None, catalog=CATALOG):
	report = {}
	package = bluebeam_ingest.package_from_pdf(data, "plan.pdf", options or {}, report, catalog)
	return package, report


def handle(nm):
	return hashlib.sha256(nm.encode()).hexdigest()[:16].upper()


class FullPlan(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.package, cls.report = read(full_pdf())
		cls.runs = {run["id"]: run for run in cls.package["runs"]}

	def codes(self, code):
		return [issue for issue in self.report["issues"] if issue["code"] == code]

	def test_package_validates_and_names_bluebeam(self):
		self.assertEqual(ilq_schema.validate_package(self.package), [])
		self.assertEqual(
			self.package["source"],
			{"tool": "bluebeam", "version": "0.1.0", "platform": "Revu", "input": "pdf"},
		)
		self.assertEqual(self.package["toolkit"], {"version": "0.1.0", "platform": "Bluebeam Revu"})
		drawing = self.package["drawing"]
		self.assertEqual(
			(drawing["units"], drawing["scale_verified"], drawing["file"]), ("in", False, "plan.pdf")
		)
		self.assertRegex(drawing["hash"], r"^sha256:[0-9a-f]{64}$")
		self.assertEqual(
			self.package["catalog"], {"snapshot_hash": "a" * 64, "hash": "b" * 64, "generated_at": ""}
		)
		again, _report = read(full_pdf())
		self.assertEqual(again, self.package)
		ilq_schema.parse_package(self.package)

	def test_a_run_from_a_viewport_measure(self):
		run = self.runs["L1-01"]
		self.assertEqual(run["segments"], [{"path_length_in": 72.0, "end_type": "ENDCAP"}])
		self.assertEqual(
			run["style"],
			{
				"preset": "HD 27K Dry",
				"family": "LED Tape",
				"template": "led-hd-sw",
				"selections": {"cct": "2700K"},
			},
		)
		self.assertEqual(
			(run["identity"], run["handle"], run["sheet"]), ("markup_name", handle("RUN1"), "E-101")
		)
		self.assertEqual((run["room"], run["location"]), ("Z-Kitchen", "Kitchen"))
		self.assertEqual(run["feed"], {"method": "end", "point_handles": [handle("FEED1")]})

	def test_subjects_ignore_case_and_spaces_and_types_skip_fixture_codes(self):
		run = self.runs["D2-01"]  # D1 is a fixture type's code
		self.assertEqual(run["fixture_type"], "D2")
		self.assertEqual(run["segments"][0]["path_length_in"], 72.0)
		self.assertEqual(run["style"]["preset"], "HD 27K Dry")

	def test_a_template_code_leaves_its_options_to_the_preview_and_the_smallest_room_wins(self):
		run = self.runs["L3-01"]
		self.assertEqual(run["style"], {"family": "LED Tape", "template": "led-hd-sw", "selections": {}})
		self.assertEqual(run["room"], "Z-pantry")

	def test_markups_that_cannot_be_read_are_errors(self):
		unknown = self.codes("BB_UNKNOWN_STYLE")
		self.assertEqual([issue["subject"] for issue in unknown], ["IL Run NOPE", "IL Run KIT-1"])
		self.assertIn("needs a drawing style", unknown[1]["text"])
		bad = self.codes("BB_BAD_MARKUP")
		self.assertEqual([issue["subject"] for issue in bad], ["IL Run HD27-DRY", "IL Jumper"])
		self.assertIn("drawn with the Area tool; use: Length, Polylength", bad[0]["text"])
		self.assertIn("start at the end of one run", bad[1]["text"])
		no_scale = self.codes("BB_NO_SCALE")
		self.assertEqual({(issue["page"], issue["kind"]) for issue in no_scale}, {(2, "run"), (2, "fixture")})
		self.assertTrue(all(issue["severity"] == "error" and not issue["kept"] for issue in no_scale))
		self.assertIn("page 2 has no calibrated scale", no_scale[0]["text"])
		self.assertEqual(len(self.package["runs"]), 3)
		errors = [issue for issue in self.report["issues"] if issue["severity"] == "error"]
		self.assertEqual(self.package["check"]["errors"], len(errors))
		self.assertEqual(self.package["check"]["errors"], 6)

	def test_revu_length_that_differs_by_more_than_one_percent_is_a_warning_on_the_run(self):
		(issue,) = self.codes("BB_LENGTH_MISMATCH")
		self.assertEqual((issue["ref"], issue["severity"], issue["kept"]), ("D2-01", "warning", True))
		self.assertIn("Revu shows 84", issue["text"])

	def test_fixtures_take_library_fields_and_unknown_types_are_left_out(self):
		(fixture,) = self.package["fixtures"]
		self.assertEqual(fixture["type"], "D1")
		self.assertEqual(fixture["at"], [203.3333, 203.3333])
		self.assertEqual(
			(fixture["room"], fixture["sheet"], fixture["id"]), ("Z-Kitchen", "E-101", "FX-0001")
		)
		(kind,) = self.package["fixture_types"]
		self.assertEqual(kind["library"], {"id": "FT-0001", "version": 2})
		self.assertEqual(kind["voltage_class"], "Line Voltage")
		self.assertNotIn("third_party_drive", kind)
		self.assertNotIn("symbol", kind)
		(unknown,) = self.codes("BB_UNKNOWN_TYPE")
		self.assertEqual(unknown["severity"], "warning")
		self.assertIn("No fixture type X9", unknown["text"])

	def test_cabinets_psus_controls_and_wires_by_position(self):
		self.assertEqual(self.package["cabinets"], [{"id": "CAB-A", "location_rating": "Dry"}])
		self.assertEqual(
			self.package["psus"], [{"id": "PS-01", "runs": [], "item_code": "PS-96-24", "cabinet": "CAB-A"}]
		)
		(control,) = self.package["controls"]
		self.assertEqual(
			(control["id"], control["item_code"], control["cabinet"]), ("C-01", "DMXC-TW", "CAB-A")
		)
		(wire,) = self.package["wire_paths"]
		self.assertEqual(
			(wire["id"], wire["from"], wire["to"], wire["kind"]), ("W-01", "PS-01", "L1-01", "lv")
		)
		self.assertAlmostEqual(wire["path_length_in"], (38 + 622) * IN_PER_UNIT, places=3)
		(loose,) = self.codes("BB_UNCONNECTED")
		self.assertEqual(loose["severity"], "warning")

	def test_jumpers_and_unknown_kinds_are_reported_and_other_markups_counted(self):
		self.assertEqual([issue["subject"] for issue in self.codes("BB_NOT_SUPPORTED")], ["IL Foo bar"])
		# A jumper is read now: this one joins nothing, so it is a bad markup, not an unsupported one.
		self.assertIn("IL Jumper", [issue["subject"] for issue in self.codes("BB_BAD_MARKUP")])
		(ignored,) = self.codes("BB_IGNORED_MARKUPS")
		self.assertEqual(ignored["severity"], "info")
		self.assertEqual(
			self.report["markups"]["ignored"],
			[
				{"page": 1, "subject": "Cloud", "count": 1},
				{"page": 1, "subject": "Length Measurement", "count": 1},
			],
		)
		self.assertEqual(self.report["ignored_count"], 2)

	def test_sheets_from_page_labels_with_their_scale(self):
		first, second = self.package["sheets"]
		self.assertEqual((first["id"], first["label"], first["page"]), ("E-101", "E-101", 1))
		self.assertEqual((first["scale"]["status"], first["scale"]["unit"]), ("declared", "ft"))
		self.assertAlmostEqual(first["scale"]["ratio"], IN_PER_UNIT, places=6)
		self.assertEqual((second["id"], second["scale"]), ("E-102", {"status": "unverified"}))
		kitchen = next(room for room in self.package["rooms"] if room["id"] == "Z-Kitchen")
		self.assertNotIn("sheet", kitchen)  # drawn on both pages
		self.assertEqual(kitchen["env"], "dry-concealed")
		pantry = next(room for room in self.package["rooms"] if room["id"] == "Z-pantry")
		self.assertEqual(pantry["sheet"], "E-101")

	def test_report_counts_by_kind_and_page_and_styles(self):
		markups = self.report["markups"]
		self.assertEqual(markups["counts"]["run"], 7)
		self.assertEqual(markups["read"]["runs"], 3)
		self.assertEqual(markups["read"]["feeds"], 1)
		pages = {page["page"]: page for page in markups["pages"]}
		self.assertEqual(pages[2]["counts"], {"fixture": 1, "room": 1, "run": 1})
		self.assertEqual(pages[1]["ignored"], 2)
		styles = {row["layer"]: row for row in self.report["layers"]}
		self.assertEqual(styles["HD27-DRY"]["preset"], "HD 27K Dry")
		self.assertTrue(styles["led-hd-sw"]["needs_preset"])
		self.assertIn("warning", styles["NOPE"])
		self.assertEqual(self.report["markup_map"]["RUN1"], "L1-01")
		self.assertEqual(self.report["markup_map"]["ROOM2"], "Z-pantry")
		self.assertEqual(self.report["markup_map"]["PSU1"], "PS-01")

	def test_no_measure_detail_names_the_page(self):
		issue = next(issue for issue in self.codes("BB_NO_SCALE") if issue["kind"] == "fixture")
		self.assertEqual(issue["ref"], "Page 2 markup 2")


class Identity(unittest.TestCase):
	def test_a_reupload_keeps_ids_by_markup_name(self):
		package, report = read(clean_pdf())
		first = {run["handle"]: run["id"] for run in package["runs"]}
		self.assertEqual(sorted(first.values()), ["L1-01", "L1-02"])
		new = mark("/PolyLine", "IL Run HD27-DRY @L1", "NEW", points=[(300, 100), (400, 100)])
		moved, _report = read(clean_pdf(order=-1, extra=[new]), {"markup_map": report["markup_map"]})
		ids = {run["handle"]: run["id"] for run in moved["runs"]}
		self.assertEqual({key: ids[key] for key in first}, first)
		self.assertEqual(ids[handle("NEW")], "L1-03")
		without, _report = read(clean_pdf(order=-1, extra=[new]))
		self.assertNotEqual(
			{key: {run["handle"]: run["id"] for run in without["runs"]}[key] for key in first}, first
		)

	def test_a_markup_without_a_name_is_proposed(self):
		package, _report = read(
			build_pdf([([mark("/Line", "IL Run HD27-DRY", None, points=[(0, 0), (72, 0)])], True)])
		)
		(run,) = package["runs"]
		self.assertEqual((run["identity"], run["id"], run["sheet"]), ("proposed", "D1-01", "P1"))

	def test_a_repeated_name_keeps_it_only_for_the_first(self):
		marks = [
			mark("/Line", "IL Run HD27-DRY @L1", "SAME", points=[(0, 0), (72, 0)]),
			mark("/Line", "IL Run HD27-DRY @L1", "SAME", points=[(0, 100), (72, 100)]),
		]
		package, _report = read(build_pdf([(marks, True)]))
		self.assertEqual([run["identity"] for run in package["runs"]], ["markup_name", "proposed"])
		self.assertEqual(len({run["handle"] for run in package["runs"]}), 2)

	def test_tags_win_and_a_repeated_tag_is_warned(self):
		marks = [
			mark("/Circle", "IL PSU PS-1 @PS-07", "A", rect=(0, 0, 10, 10)),
			mark("/Circle", "IL PSU PS-1 @PS-07", "B", rect=(20, 0, 30, 10)),
			mark("/Circle", "IL PSU PS-1", "C", rect=(40, 0, 50, 10)),
		]
		package, report = read(build_pdf([(marks, True)]), {"markup_map": {"C": "PS-07"}})
		self.assertEqual([psu["id"] for psu in package["psus"]], ["PS-07", "PS-07-2", "PS-01"])
		self.assertEqual([issue["code"] for issue in report["issues"]], ["BB_DUPLICATE_TAG"])


class Options(unittest.TestCase):
	def test_types_and_presets_by_style(self):
		marks = [
			mark("/Line", "IL Run led-hd-sw", "R1", points=[(0, 0), (72, 0)]),
			mark("/Line", "IL Run hd27-dry", "R2", points=[(0, 100), (72, 100)]),
		]
		package, report = read(
			build_pdf([(marks, True)]), {"types": {"LED-HD-SW": "T9"}, "presets": {"led-hd-sw": "PRE-1"}}
		)
		runs = {run["handle"]: run for run in package["runs"]}
		self.assertEqual(runs[handle("R1")]["fixture_type"], "T9")
		self.assertEqual(runs[handle("R1")]["style"]["preset"], "HD 27K Dry")
		self.assertEqual(runs[handle("R2")]["fixture_type"], "D1")
		self.assertEqual([row["layer"] for row in report["layers"]], ["hd27-dry", "led-hd-sw"])

	def test_a_kit_preset_carries_its_tape(self):
		package, _report = read(
			build_pdf([([mark("/Line", "IL Run KIT-A @K1", "R1", points=[(0, 0), (72, 0)])], True)])
		)
		self.assertEqual(
			package["runs"][0]["style"]["tape"],
			{"family": "LED Tape", "template": "led-hd-sw", "selections": {"cct": "3000K"}},
		)

	def test_an_old_kit_is_reported_when_the_options_say_which(self):
		_package, report = read(clean_pdf(), {"kit": {"version": "0.0.9", "catalog_hash": "c" * 64}})
		self.assertEqual(
			[issue["code"] for issue in report["issues"] if issue["code"] == "BB_KIT_OUTDATED"],
			["BB_KIT_OUTDATED"] * 2,
		)
		_package, report = read(clean_pdf())
		self.assertFalse([issue for issue in report["issues"] if issue["code"] == "BB_KIT_OUTDATED"])

	def test_columns_fill_what_the_subject_leaves_out_and_the_subject_wins_a_conflict(self):
		self.assertEqual(bluebeam_ingest.column_values({"extra_keys": {"/BSIColumnData": ["x"]}}), {})
		with patch.object(
			bluebeam_ingest, "column_values", return_value={"ilL Type": "L7", "ilL Feed": "Center"}
		):
			package, report = read(clean_pdf())
			free, _report = read(
				build_pdf([([mark("/Line", "IL Run HD27-DRY", "R1", points=[(0, 0), (72, 0)])], True)])
			)
		self.assertEqual({run["fixture_type"] for run in package["runs"]}, {"L1"})
		self.assertEqual({run["feed"]["method"] for run in package["runs"]}, {"center"})
		conflicts = [issue for issue in report["issues"] if issue["code"] == "BB_COLUMN_CONFLICT"]
		self.assertEqual(
			[(issue["ref"], issue["severity"], issue["kept"]) for issue in conflicts],
			[("L1-01", "warning", True), ("L1-02", "warning", True)],
		)
		self.assertIn("column ilL Type says L7 but the Subject says L1", conflicts[0]["text"])
		self.assertEqual(free["runs"][0]["fixture_type"], "L7")


class Geometry(unittest.TestCase):
	def test_an_annotation_measure_wins_and_curves_give_a_radius(self):
		k = 0.5523 * 72
		curve = mark(
			"/PolyLine",
			"IL Run HD27-DRY @L1",
			"C1",
			path=[[100, 100], [100 + k, 100, 172, 172 - k, 172, 172]],
		)
		own = mark(
			"/Line", "IL Run HD27-DRY @L2", "M1", points=[(0, 500), (72, 500)], own_measure=measure(8 / 72)
		)
		package, _report = read(build_pdf([([curve, own], True)]))
		runs = {run["handle"]: run for run in package["runs"]}
		segment = runs[handle("C1")]["segments"][0]
		self.assertAlmostEqual(segment["path_length_in"], math_quarter(48), delta=0.1)
		self.assertAlmostEqual(segment["min_arc_radius_in"], 48, delta=0.5)
		self.assertEqual(runs[handle("M1")]["segments"][0]["path_length_in"], 96.0)

	def test_subject_parsing(self):
		parse = bluebeam_ingest.parse_subject
		self.assertEqual(parse("  il   RUN  HD27-DRY   @L1 "), ("run", "HD27-DRY", "L1"))
		self.assertEqual(parse("IL Cabinet @CAB-1"), ("cabinet", "", "CAB-1"))
		self.assertEqual(parse("IL Room Men's @ Room"), ("room", "Men's @ Room", None))
		self.assertEqual(parse("IL Bogus x"), ("?Bogus", "x", None))
		self.assertIsNone(parse("ILLUMENATE Run"))
		self.assertIsNone(parse(""))


def math_quarter(radius):
	import math

	return math.pi * radius / 2


class Refusals(unittest.TestCase):
	def test_nothing_to_read_or_unsafe_files_are_refused(self):
		with self.assertRaisesRegex(bluebeam_ingest.BluebeamError, "No ilLumenate markups"):
			read(build_pdf([([mark("/Line", "Length", "X", points=[(0, 0), (1, 0)])], True)]))
		with self.assertRaisesRegex(bluebeam_ingest.BluebeamError, "cannot be read"):
			read(b"%PDF-1.7 not really")
		with self.assertRaisesRegex(bluebeam_ingest.BluebeamError, "empty"):
			read(b"")
		writer = PdfWriter()
		writer.add_blank_page(100, 100)
		writer._root_object[name("/OpenAction")] = DictionaryObject(
			{name("/S"): name("/JavaScript"), name("/JS"): TextStringObject("app.alert(1)")}
		)
		buffer = io.BytesIO()
		writer.write(buffer)
		with self.assertRaisesRegex(bluebeam_ingest.BluebeamError, "actions"):
			read(buffer.getvalue())

	def test_a_run_type_that_is_a_fixture_type_code_is_refused_with_the_reason(self):
		marks = [
			mark("/Line", "IL Run HD27-DRY @D1", "R1", points=[(0, 0), (72, 0)]),
			mark("/Circle", "IL Fixture D1", "F1", rect=(0, 50, 10, 60)),
		]
		with self.assertRaisesRegex(bluebeam_ingest.BluebeamError, "Type D1 is used by"):
			read(build_pdf([(marks, True)]))


def columns(**values):
	"""A parsed annotation whose private key holds ``values`` (as the decoder sees it)."""
	return {"private": values}


class ColumnDecoder(unittest.TestCase):
	"""``column_values``: Revu's private data in every shape the decoder accepts, and none it should."""

	def decode(self, value, key="/BSIColumnData"):
		return bluebeam_ingest.column_values(columns(**{key: value}))

	def test_a_dictionary_keyed_by_column_name_with_numbers_coerced(self):
		self.assertEqual(
			self.decode({"ilL Type": "L1", "ilL Copies": "3", "ilL Lead (in)": '12"', "Color": "red"}),
			{"ilL Copies": 3.0, "ilL Lead (in)": 12.0, "ilL Type": "L1"},
		)

	def test_pairs_alternating_names_and_name_value_dictionaries(self):
		self.assertEqual(
			self.decode([["ilL Type", "L1"], ["ilL Zone", "Cove"]]), {"ilL Type": "L1", "ilL Zone": "Cove"}
		)
		self.assertEqual(
			self.decode(["ilL Type", "L1", "ilL Lead (in)", 6]), {"ilL Lead (in)": 6.0, "ilL Type": "L1"}
		)
		self.assertEqual(
			self.decode([{"Name": "ilL Type", "Value": "L1"}, {"key": "ilL Group", "val": "Shelves"}]),
			{"ilL Group": "Shelves", "ilL Type": "L1"},
		)

	def test_nested_and_any_private_key_not_only_bsicolumndata(self):
		self.assertEqual(self.decode({"a": [{"b": {"ilL Group": "G"}}]}, key="/RevuData"), {"ilL Group": "G"})

	def test_names_ignore_case_spaces_and_punctuation(self):
		self.assertEqual(
			self.decode({"ILL  TYPE": "L1", "ill_lead_in": "1", "/ilL#20Zone": "Z"}),
			{"ilL Lead (in)": 1.0, "ilL Type": "L1", "ilL Zone": "Z"},
		)

	def test_xml_json_and_name_value_text(self):
		xml = (
			'<?xml version="1.0" encoding="utf-8"?><Columns><Column Name="ilL Type">L1</Column>'
			'<Column Name="ilL Feed" Value="Center"/><ilL_x0020_Zone>Z1</ilL_x0020_Zone>'
			"<Item><Name>ilL Group</Name><Value>Shelves</Value></Item></Columns>"
		)
		self.assertEqual(
			self.decode(xml),
			{"ilL Feed": "Center", "ilL Group": "Shelves", "ilL Type": "L1", "ilL Zone": "Z1"},
		)
		self.assertEqual(self.decode('{"columns": {"ilL Type": "L1"}}'), {"ilL Type": "L1"})
		self.assertEqual(
			self.decode("ilL Type=L1\nilL Lead (in): 12\nOther=1"), {"ilL Lead (in)": 12.0, "ilL Type": "L1"}
		)

	def test_hex_base64_zlib_and_streams_are_unwrapped(self):
		packed = zlib.compress(b'{"ilL Type": "L4"}')
		self.assertEqual(self.decode({"hex": packed.hex()}), {"ilL Type": "L4"})
		self.assertEqual(
			self.decode(base64.b64encode(zlib.compress(b"<a ilL_Zone='Z9'/>")).decode()), {"ilL Zone": "Z9"}
		)
		self.assertEqual(self.decode({"stream": True, "dict": {}, "data": "ilL Type=L5"}), {"ilL Type": "L5"})

	def test_anything_else_gives_nothing(self):
		self.assertEqual(self.decode({"ilL Bogus": "x", "Color": "red"}), {})
		self.assertEqual(self.decode('<!DOCTYPE x [<!ENTITY a "ilL Type">]><x Name="&a;">L1</x>'), {})
		self.assertEqual(self.decode({"hex": "00ff00ff"}), {})
		self.assertEqual(self.decode(float("nan")), {})
		self.assertEqual(self.decode(["x"]), {})
		self.assertEqual(bluebeam_ingest.column_values({"private": "not a dict"}), {})
		self.assertEqual(bluebeam_ingest.column_values({}), {})

	def test_real_pdf_private_data_through_indirect_objects_and_flate_streams(self):
		def add_private(writer):
			stream = DecodedStreamObject()
			stream.set_data(b'<Columns><Column Name="ilL Type">L8</Column></Columns>')
			holder = DictionaryObject({name("/Data"): writer._add_object(stream.flate_encode())})
			return writer._add_object(holder)

		run = mark("/Line", "IL Run HD27-DRY", "R1", points=[(0, 0), (72, 0)])
		fixture = mark("/Circle", "IL Fixture D1", "F1", rect=(0, 50, 10, 60))
		fixture[name("/BSIColumnData")] = ByteStringObject(b'{"ilL Mount": "Pendant"}')
		package, report = read(
			build_pdf([([run, fixture], True)], private={0: {"/BSIColumnData": add_private}})
		)
		self.assertEqual(package["runs"][0]["fixture_type"], "L8")
		self.assertEqual(package["fixtures"][0]["mount"], "Pendant")
		self.assertEqual(report["markups"]["columns"], {"from_pdf": 2, "unread": 0})
		self.assertFalse([issue for issue in report["issues"] if issue["code"] == "BB_COLUMNS_UNREAD"])

	def test_private_data_that_gives_no_column_is_counted_once(self):
		marks = [
			mark("/Line", "IL Run HD27-DRY", "R1", points=[(0, 0), (72, 0)]),
			mark("/Line", "IL Run HD27-DRY", "R2", points=[(0, 100), (72, 100)]),
			mark("/Line", "Other", "O1", points=[(0, 200), (72, 200)]),
		]
		for item in marks:
			item[name("/BSIColumnData")] = ByteStringObject(bytes(range(200)))
		_package, report = read(build_pdf([(marks, True)]))
		(unread,) = [issue for issue in report["issues"] if issue["code"] == "BB_COLUMNS_UNREAD"]
		self.assertEqual((unread["severity"], unread["ref"]), ("info", "drawing"))
		self.assertTrue(unread["text"].startswith("2 IL markups"))
		self.assertEqual(report["markups"]["columns"]["unread"], 2)


def column_marks():
	"""A plan whose custom columns come from the Markups Summary (``column_summary``)."""
	return [
		mark("/Polygon", "IL Room Kitchen", "ROOM1", points=KITCHEN),
		mark("/Square", "IL Cabinet", "CAB1", rect=(700, 50, 800, 150)),
		mark("/Circle", "IL PSU", "PSU1", rect=(720, 60, 730, 70)),
		mark("/Circle", "IL PSU PS-60 @PS-08", "PSU2", rect=(900, 600, 910, 610)),
		mark("/Circle", "IL Control", "CTL1", rect=(740, 60, 750, 70)),
		mark("/Line", "IL Run HD27-DRY", "RUN1", points=[(100, 100), (172, 100)]),
		mark("/Line", "IL Run HD27-DRY", "RUN2", points=[(100, 200), (172, 200)]),
		mark("/Line", "IL Run HD27-DRY @L2", "RUN3", points=[(100, 300), (172, 300)]),
		mark("/Line", "IL Run HD27-DRY @L3", "RUN4", points=[(100, 400), (172, 400)]),
		mark("/Circle", "IL Fixture D1", "FIX1", rect=(300, 300, 310, 310)),
	]


SUMMARY_HEADER = [
	"ID",
	"Parent",
	"Subject",
	"Page Label",
	"Length",
	"Comments",
	"ilL Kind",
	"ilL Type",
	"ilL Style",
	"ilL Feed",
	"ilL Lead (in)",
	"ilL Env",
	"ilL Level",
	"ilL Label",
	"ilL Mount",
	"ilL Aim",
	"ilL Circuit",
	"ilL Zone",
	"ilL Note",
	"ilL Catalog",
	"ilL PSU",
	"ilL Cabinet",
	"ilL Group",
	"ilL Copies",
	"ilL Item",
	"ilL Rating",
]


def summary_rows():
	rows = [
		{"ID": "ROOM1", "Subject": "IL Room Kitchen", "ilL Env": "Wet", "ilL Level": "L2"},
		{"ID": "{cab1}", "Subject": "IL Cabinet", "ilL Label": "CAB-K", "ilL Rating": "damp"},
		{"ID": "PSU1", "Subject": "IL PSU", "ilL Label": "PS-07", "ilL Item": "PS-96-24"},
		{"ID": "PSU2", "Subject": "IL PSU PS-60 @PS-08", "ilL Cabinet": "cab-k"},
		{"ID": "CTL1", "Subject": "IL Control", "ilL Label": "C-09", "ilL Item": "DMXC-TW"},
		{
			"ID": "RUN1",
			"Subject": "IL Run HD27-DRY",
			"ilL Type": "L1",
			"ilL Group": "Shelves",
			"ilL PSU": "ps-07",
			"ilL Feed": "Double-end",
			"ilL Lead (in)": "24",
			"ilL Zone": "Kitchen cove",
			"ilL Catalog": "cccccccc kit 0.0.9",
		},
		{
			"ID": "RUN2",
			"Subject": "IL Run HD27-DRY",
			"ilL Type": "L1",
			"ilL Group": "shelves",
			"ilL Copies": "2",
			"ilL Cabinet": "CAB-K",
			"ilL Zone": "kitchen  cove",
		},
		{
			"ID": "RUN3",
			"Subject": "IL Run HD27-DRY @L2",
			"ilL Type": "L9",
			"ilL Style": "led-hd-sw",
			"ilL Copies": "3",
			"ilL PSU": "PS-99",
		},
		# No ID: joined by page, Subject and length (72 units are 4 ft).
		{
			"Subject": "IL Run HD27-DRY @L3",
			"Page Label": "E-101",
			"Length": "4' 0\"",
			"ilL Feed": "sideways",
			"ilL Lead (in)": "abc",
		},
		{"Subject": "IL Run HD27-DRY @L3", "Page Label": "E-101", "Length": "99' 0\""},
		{"ID": "CLOUD", "Subject": "Cloud"},
		# A grouped Count: the parent row is no markup; its child inherits the parent's blank columns.
		{"ID": "P1", "Subject": "IL Fixture D1", "ilL Note": "from the parent", "ilL Mount": "Wall"},
		{
			"ID": "FIX1",
			"Parent": "P1",
			"Subject": "IL Fixture D1",
			"ilL Kind": "Run",
			"ilL Label": "A",
			"ilL Mount": "Ceiling",
			"ilL Aim": "Down",
			"ilL Circuit": "C1",
			"ilL Zone": "Z1",
		},
	]
	return rows


def summary_csv(rows=None, delimiter=","):
	buffer = io.StringIO()
	writer = csv.DictWriter(buffer, fieldnames=SUMMARY_HEADER, delimiter=delimiter)
	writer.writeheader()
	for row in rows or summary_rows():
		writer.writerow(row)
	return buffer.getvalue().encode("utf-8-sig")


def summary_xml(rows=None):
	from xml.sax.saxutils import escape

	def tag(column):
		return column.replace(" ", "_x0020_").replace("(", "_x0028_").replace(")", "_x0029_")

	body = "".join(
		"<Markup>"
		+ "".join(f"<{tag(key)}>{escape(value)}</{tag(key)}>" for key, value in row.items())
		+ "</Markup>"
		for row in rows or summary_rows()
	)
	return ('<?xml version="1.0" encoding="utf-8"?><Markups>' + body + "</Markups>").encode("utf-8")


def read_summary_plan(summary, name="markups.csv"):
	report = {}
	package = bluebeam_ingest.package_from_pdf(
		build_pdf([(column_marks(), True)], labels=["E-101"]),
		"plan.pdf",
		{},
		report,
		CATALOG,
		summary=(name, summary),
	)
	return package, report


class Summary(unittest.TestCase):
	"""Bluebeam phase 3: every column from the Markups Summary, joined by ID and by page/Subject/length."""

	@classmethod
	def setUpClass(cls):
		cls.package, cls.report = read_summary_plan(summary_csv())
		cls.runs = {run["id"]: run for run in cls.package["runs"]}

	def codes(self, code):
		return [issue for issue in self.report["issues"] if issue["code"] == code]

	def test_the_package_validates(self):
		self.assertEqual(ilq_schema.validate_package(self.package), [])
		ilq_schema.parse_package(self.package)

	def test_rows_join_by_id_then_by_page_subject_and_length(self):
		stats = self.report["markups"]["summary"]
		self.assertEqual(
			{
				key: stats[key]
				for key in ("rows", "by_id", "by_measure", "unmatched", "skipped_parents", "other")
			},
			{"rows": 13, "by_id": 9, "by_measure": 1, "unmatched": 1, "skipped_parents": 1, "other": 1},
		)
		self.assertEqual(stats["file"], "markups.csv")
		self.assertIn("ilL Group", stats["columns"])
		(unmatched,) = self.codes("BB_SUMMARY_UNMATCHED")
		self.assertTrue(unmatched["text"].startswith("1 IL rows"))
		(read,) = self.codes("BB_SUMMARY_READ")
		self.assertEqual(read["severity"], "info")

	def test_room_cabinet_psu_and_control_columns(self):
		self.assertEqual(self.package["rooms"][0]["env"], "wet")
		self.assertEqual(self.package["rooms"][0]["level"], "L2")
		self.assertEqual(self.package["cabinets"], [{"id": "CAB-K", "location_rating": "Damp"}])
		psus = {psu["id"]: psu for psu in self.package["psus"]}
		self.assertEqual(
			psus["PS-07"], {"id": "PS-07", "runs": ["L1-01"], "item_code": "PS-96-24", "cabinet": "CAB-K"}
		)
		self.assertEqual(psus["PS-08"]["cabinet"], "CAB-K")  # the column, not containment
		(control,) = self.package["controls"]
		self.assertEqual(
			(control["id"], control["item_code"], control["cabinet"]), ("C-09", "DMXC-TW", "CAB-K")
		)

	def test_feed_lead_cabinet_and_types(self):
		self.assertEqual(sorted(self.runs), ["L1-01", "L1-02", "L2-01", "L3-01"])
		self.assertEqual(self.runs["L1-01"]["feed"]["method"], "double-end")
		self.assertEqual(self.runs["L1-01"]["segments"][0]["lead_length_in"], 24.0)
		self.assertEqual(self.runs["L1-02"]["cabinet"], "CAB-K")
		self.assertEqual(self.runs["L3-01"]["feed"]["method"], "end")
		self.assertNotIn("lead_length_in", self.runs["L3-01"]["segments"][0])
		invalid = self.codes("BB_COLUMN_INVALID")
		self.assertEqual([issue["ref"] for issue in invalid], ["L3-01", "L3-01"])
		self.assertTrue(all(issue["kept"] for issue in invalid))

	def test_groups_copies_and_a_stack_group(self):
		groups = {group["id"]: group for group in self.package["groups"]}
		self.assertEqual(sorted(groups), ["G-L2-01", "G-Shelves"])
		shelves = groups["G-Shelves"]
		self.assertEqual(
			{key: shelves[key] for key in ("runs", "fixture_type", "room", "sheet", "location", "power")},
			{
				"runs": ["L1-01", "L1-02"],
				"fixture_type": "L1",
				"room": "Z-Kitchen",
				"sheet": "E-101",
				"location": "Kitchen",
				"power": {"include_supplies": True, "allocation": "grouped"},
			},
		)
		self.assertRegex(shelves["handle"], r"^[0-9A-F]{16}$")
		self.assertEqual(self.runs["L1-02"]["copies"], 2)
		self.assertNotIn("copies", self.runs["L1-01"])
		self.assertEqual((groups["G-L2-01"]["runs"], self.runs["L2-01"]["copies"]), (["L2-01"], 3))

	def test_zones_from_runs(self):
		self.assertEqual(
			self.package["zones"],
			[{"id": "ZN-Kitchen-cove", "name": "Kitchen cove", "method": "none", "runs": ["L1-01", "L1-02"]}],
		)

	def test_fixture_placement_and_parent_columns(self):
		(fixture,) = self.package["fixtures"]
		self.assertEqual(
			{key: fixture.get(key) for key in ("label", "mount", "aim", "circuit", "zone", "note")},
			{
				"label": "A",
				"mount": "Ceiling",
				"aim": "Down",
				"circuit": "C1",
				"zone": "Z1",
				"note": "from the parent",
			},
		)

	def test_conflicts_unknown_psu_and_the_catalog_column(self):
		conflicts = self.codes("BB_COLUMN_CONFLICT")
		texts = " | ".join(issue["text"] for issue in conflicts)
		self.assertIn("column ilL Style says led-hd-sw but the Subject says HD27-DRY", texts)
		self.assertIn("column ilL Type says L9 but the Subject says L2", texts)
		self.assertIn("column ilL Kind says Run", texts)
		self.assertEqual(self.runs["L2-01"]["style"]["preset"], "HD 27K Dry")
		(psu,) = self.codes("BB_UNKNOWN_PSU")
		self.assertEqual((psu["ref"], psu["kept"]), ("L2-01", True))
		self.assertEqual(len(self.codes("BB_KIT_OUTDATED")), 2)
		self.assertEqual(self.package["check"]["errors"], 0)

	def test_xml_and_semicolon_csv_give_the_same_package(self):
		xml_package, _report = read_summary_plan(summary_xml(), "markups.xml")
		self.assertEqual(xml_package, self.package)
		semicolon, _report = read_summary_plan(summary_csv(delimiter=";"))
		self.assertEqual(semicolon, self.package)

	def test_refused_or_unreadable_summaries(self):
		with self.assertRaisesRegex(bluebeam_ingest.SummaryError, "DOCTYPE"):
			read_summary_plan(b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY b "c">]><a>&b;</a>', "m.xml")
		with self.assertRaisesRegex(bluebeam_ingest.SummaryError, "Subject column"):
			read_summary_plan(b"Name,Value\nx,y\n")
		with self.assertRaisesRegex(bluebeam_ingest.SummaryError, "20 MB"):
			bluebeam_ingest.read_summary("m.csv", b"x" * (bluebeam_ingest.MAX_SUMMARY_BYTES + 1))
		cp1252 = summary_csv([{"ID": "ROOM1", "Subject": "IL Room Kitchen", "ilL Level": "Café"}])
		package, _report = read_summary_plan(cp1252.decode("utf-8-sig").encode("cp1252"))
		self.assertEqual(package["rooms"][0]["level"], "Café")

	def test_a_page_index_and_area_join_rows_without_an_id(self):
		rows = [{"Subject": "IL Run HD27-DRY @L3", "Length": "48", "ilL Zone": "Z"}]
		header = ["Subject", "Page Index", "Length", "Measurement Unit", "ilL Zone"]
		buffer = io.StringIO()
		writer = csv.DictWriter(buffer, fieldnames=header)
		writer.writeheader()
		writer.writerow({**rows[0], "Page Index": "1", "Measurement Unit": "in"})
		package, report = read_summary_plan(buffer.getvalue().encode())
		self.assertEqual(report["markups"]["summary"]["by_measure"], 1)
		self.assertEqual(package["zones"][0]["runs"], ["L3-01"])


def jumper_pdf(*extra, b_subject="IL Run HD27-DRY @L1"):
	marks = [
		mark("/Line", "IL Run HD27-DRY @L1", "A", points=[(100, 100), (172, 100)]),
		mark("/Line", b_subject, "B", points=[(180, 100), (250, 100)]),
		*extra,
	]
	return build_pdf([(marks, True)], labels=["E-101"])


class Jumpers(unittest.TestCase):
	def test_a_jumper_joins_run_b_to_the_end_of_run_a(self):
		for points in ([(172, 100), (180, 100)], [(180, 100), (172, 100)]):
			package, report = read(jumper_pdf(mark("/Line", "IL Jumper", "J1", points=points)))
			(run,) = package["runs"]
			self.assertEqual(run["id"], "L1-01")
			self.assertEqual(
				run["segments"],
				[
					{"path_length_in": 48.0, "end_type": "JUMPER", "jumper_length_in": 5.3333},
					{"path_length_in": 46.6667, "end_type": "ENDCAP"},
				],
			)
			self.assertEqual(report["markup_map"]["B"], "L1-01")
			self.assertEqual(report["markups"]["read"]["jumpers"], 1)
			self.assertFalse([issue for issue in report["issues"] if issue["severity"] != "info"])
			self.assertEqual(ilq_schema.validate_package(package), [])

	def test_the_next_upload_keeps_b_on_a(self):
		_package, report = read(jumper_pdf(mark("/Line", "IL Jumper", "J1", points=[(172, 100), (180, 100)])))
		again, _report = read(
			jumper_pdf(mark("/Line", "IL Jumper", "J1", points=[(172, 100), (180, 100)])),
			{"markup_map": report["markup_map"]},
		)
		self.assertEqual([run["id"] for run in again["runs"]], ["L1-01"])

	def test_jumpers_chain_and_wires_and_feeds_on_b_go_to_a(self):
		extra = [
			mark("/Line", "IL Run HD27-DRY @L1", "C", points=[(260, 100), (300, 100)]),
			mark("/Line", "IL Jumper", "J1", points=[(172, 100), (180, 100)]),
			mark("/Line", "IL Jumper", "J2", points=[(250, 100), (260, 100)]),
			mark("/Circle", "IL PSU PS-1", "P1", rect=(400, 300, 410, 310)),
			mark("/PolyLine", "IL Wire lv", "W1", points=[(405, 305), (300, 100)]),
			mark("/Circle", "IL Feed", "F1", rect=(296, 96, 304, 104)),
		]
		package, report = read(jumper_pdf(*extra))
		(run,) = package["runs"]
		self.assertEqual([segment["end_type"] for segment in run["segments"]], ["JUMPER", "JUMPER", "ENDCAP"])
		self.assertEqual(package["wire_paths"][0]["to"], "L1-01")
		self.assertEqual(run["feed"]["point_handles"], [handle("F1")])
		self.assertEqual(report["markup_map"]["C"], "L1-01")

	def test_other_styles_loose_ends_and_double_jumpers_are_bad_markups(self):
		_package, report = read(
			jumper_pdf(
				mark("/Line", "IL Jumper", "J1", points=[(172, 100), (180, 100)]),
				b_subject="IL Run led-hd-sw @L1",
			)
		)
		(bad,) = [issue for issue in report["issues"] if issue["code"] == "BB_BAD_MARKUP"]
		self.assertIn("different styles", bad["text"])
		self.assertEqual(bad["severity"], "error")
		package, report = read(jumper_pdf(mark("/Line", "IL Jumper", "J1", points=[(500, 700), (520, 700)])))
		self.assertEqual(len(package["runs"]), 2)
		self.assertIn("start at the end of one run", report["issues"][0]["text"])
		package, report = read(
			jumper_pdf(
				mark("/Line", "IL Jumper", "J1", points=[(172, 100), (180, 100)]),
				mark("/Line", "IL Jumper", "J2", points=[(173, 101), (181, 101)]),
			)
		)
		self.assertIn("already has a jumper", report["issues"][0]["text"])
		self.assertEqual(len(package["runs"]), 1)
		self.assertFalse([issue for issue in report["issues"] if issue["code"] == "BB_NOT_SUPPORTED"])


class GroupLimits(unittest.TestCase):
	def plan(self, rows):
		header = ["ID", "Subject", "ilL Group", "ilL Copies"]
		buffer = io.StringIO()
		writer = csv.DictWriter(buffer, fieldnames=header)
		writer.writeheader()
		for row in rows:
			writer.writerow(row)
		marks = [
			mark("/Line", "IL Run HD27-DRY @L1", "R1", points=[(100, 100), (172, 100)]),
			mark("/Line", "IL Run HD27-DRY @L1", "R2", points=[(100, 200), (172, 200)]),
		]
		report = {}
		package = bluebeam_ingest.package_from_pdf(
			build_pdf([(marks, True)]),
			"plan.pdf",
			{},
			report,
			CATALOG,
			summary=("m.csv", buffer.getvalue().encode()),
		)
		return package, report

	def test_a_group_over_twelve_members_is_an_error_without_an_invalid_package(self):
		package, report = self.plan(
			[
				{"ID": "R1", "Subject": "IL Run HD27-DRY @L1", "ilL Group": "Big", "ilL Copies": "8"},
				{"ID": "R2", "Subject": "IL Run HD27-DRY @L1", "ilL Group": "Big", "ilL Copies": "5"},
			]
		)
		self.assertNotIn("groups", package)
		self.assertTrue(all("copies" not in run for run in package["runs"]))
		(bad,) = [issue for issue in report["issues"] if issue["code"] == "BB_BAD_MARKUP"]
		self.assertEqual((bad["ref"], bad["severity"], bad["kept"]), ("G-Big", "error", False))
		self.assertIn("13 runs, copies included", bad["text"])
		self.assertEqual(ilq_schema.validate_package(package), [])

	def test_more_than_twelve_copies_is_an_error_on_the_run(self):
		package, report = self.plan([{"ID": "R1", "Subject": "IL Run HD27-DRY @L1", "ilL Copies": "13"}])
		(bad,) = [issue for issue in report["issues"] if issue["code"] == "BB_BAD_MARKUP"]
		self.assertEqual((bad["ref"], bad["kept"]), ("L1-01", True))
		self.assertNotIn("groups", package)

	def test_a_package_the_schema_refuses_for_its_groups_is_repaired_with_errors(self):
		package, _report = self.plan(
			[
				{"ID": "R1", "Subject": "IL Run HD27-DRY @L1", "ilL Group": "Pair"},
				{"ID": "R2", "Subject": "IL Run HD27-DRY @L1", "ilL Group": "Pair"},
			]
		)
		self.assertEqual(len(package["groups"]), 1)
		real = bluebeam_ingest.validate_package
		calls = []

		def fake(value):
			calls.append(1)
			return ["groups/0/runs/1: Run is in two groups: L1-02"] if len(calls) == 1 else real(value)

		with patch.object(bluebeam_ingest, "validate_package", side_effect=fake):
			package, report = self.plan(
				[
					{"ID": "R1", "Subject": "IL Run HD27-DRY @L1", "ilL Group": "Pair"},
					{"ID": "R2", "Subject": "IL Run HD27-DRY @L1", "ilL Group": "Pair"},
				]
			)
		self.assertNotIn("groups", package)
		self.assertEqual(package["check"]["errors"], 1)
		self.assertIn("Run is in two groups", report["issues"][-1]["text"])


class CheckedPdfMarkups(unittest.TestCase):
	def test_the_checked_pdfs_own_markups_are_skipped_silently(self):
		marks = [
			*clean_marks(),
			mark("/Square", "IL Check BB_NO_SCALE", "ilcheck-CADI-00001-1", rect=(0, 0, 20, 20)),
			mark("/Square", "il  check RUN_OVER_MAX", "X-2", rect=(0, 0, 20, 20)),
			mark("/FreeText", "Note", "ilcheck-CADI-00001-note", rect=(0, 0, 20, 20)),
		]
		package, report = read(build_pdf([(marks, True)], labels=["E-101"]))
		plain, plain_report = read(clean_pdf())
		self.assertEqual(package, plain)
		self.assertEqual(report["markup_map"], plain_report["markup_map"])
		self.assertEqual(report["ignored_count"], plain_report["ignored_count"])
		self.assertEqual(report["markups"]["counts"], plain_report["markups"]["counts"])
		self.assertFalse([issue for issue in report["issues"] if issue["code"] == "BB_NOT_SUPPORTED"])
		self.assertTrue(bluebeam_ingest.is_check_markup({"Subj": "IL Check"}))
		self.assertFalse(bluebeam_ingest.is_check_markup({"Subj": "IL Checkpoint"}))


if __name__ == "__main__":
	unittest.main()


class CabinetColumn(unittest.TestCase):
	"""ilL Cabinet names a cabinet by its id or tag; a name that matches none is warned and ignored."""

	def setUp(self):
		self.reader = bluebeam_ingest.Reader({"pages": []}, "plan.pdf", {}, CATALOG)
		self.reader.cabinet_keys = {bluebeam_ingest.column_key("CAB-1"): "CAB-1"}
		self.markup = {"columns": {}, "subject": "IL PSU PS-96-24", "kind": "psu", "page": 1, "nm": "PSU1"}

	def test_a_known_cabinet_by_id_or_tag_in_any_case(self):
		self.assertEqual(self.reader.cabinet_column(self.markup, "cab-1"), "CAB-1")
		self.assertNotIn("later", self.markup)

	def test_an_unknown_cabinet_is_warned_and_ignored(self):
		self.assertIsNone(self.reader.cabinet_column(self.markup, "CAB-9"))
		((code, text),) = self.markup["later"]
		self.assertEqual(code, "BB_UNKNOWN_CABINET")
		self.assertIn("CAB-9", text)

	def test_no_value_means_no_cabinet_and_no_warning(self):
		self.assertIsNone(self.reader.cabinet_column(self.markup, ""))
		self.assertNotIn("later", self.markup)
