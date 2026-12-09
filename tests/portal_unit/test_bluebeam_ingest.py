"""Bluebeam WP5/WP6/WP8: a Revu-marked-up PDF becomes an ilq/2 package (synthetic PDFs built with pypdf)."""

import hashlib
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
	sys.path.insert(0, str(REPO_ROOT))

from pypdf import PdfWriter
from pypdf.generic import (
	ArrayObject,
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


def build_pdf(pages, labels=None):
	"""``pages``: ``[(annotations, scaled)]``; a scaled page has one viewport over the whole sheet."""
	writer = PdfWriter()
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
		self.assertEqual([issue["subject"] for issue in bad], ["IL Run HD27-DRY"])
		self.assertIn("drawn with the Area tool; use: Length, Polylength", bad[0]["text"])
		no_scale = self.codes("BB_NO_SCALE")
		self.assertEqual({(issue["page"], issue["kind"]) for issue in no_scale}, {(2, "run"), (2, "fixture")})
		self.assertTrue(all(issue["severity"] == "error" and not issue["kept"] for issue in no_scale))
		self.assertIn("page 2 has no calibrated scale", no_scale[0]["text"])
		self.assertEqual(len(self.package["runs"]), 3)
		errors = [issue for issue in self.report["issues"] if issue["severity"] == "error"]
		self.assertEqual(self.package["check"]["errors"], len(errors))
		self.assertEqual(self.package["check"]["errors"], 5)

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
		self.assertEqual(
			[issue["subject"] for issue in self.codes("BB_NOT_SUPPORTED")], ["IL Jumper", "IL Foo bar"]
		)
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

	def test_custom_columns_override_the_subject_when_the_reader_gets_them(self):
		self.assertEqual(bluebeam_ingest.column_values({"extra_keys": {"/BSIColumnData": ["x"]}}), {})
		with patch.object(
			bluebeam_ingest, "column_values", return_value={"ilL Type": "L7", "ilL Feed": "Center"}
		):
			package, _report = read(clean_pdf())
		self.assertEqual({run["fixture_type"] for run in package["runs"]}, {"L7"})
		self.assertEqual({run["feed"]["method"] for run in package["runs"]}, {"center"})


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


if __name__ == "__main__":
	unittest.main()
