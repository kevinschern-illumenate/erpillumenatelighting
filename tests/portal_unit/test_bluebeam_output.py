"""Bluebeam phase 3: the drawing schedule PDF (ILOUT/ILRISER parity) and the checked PDF of an import."""

import copy
import importlib
import io
import json
import re
import types
import unittest
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, TextStringObject
from test_bluebeam_ingest import CATALOG, build_pdf, clean_marks, mark
from test_services import ROOT, Record, load_service

from illumenate_lighting.illumenate_lighting.portal import bluebeam_ingest
from illumenate_lighting.illumenate_lighting.system_design import pdf_markups

IMPORT = "CADI-0007"
EXTRA_MARKS = (
	mark("/Square", "IL Cabinet @CAB-1", "CAB1", rect=(500, 60, 600, 140)),
	mark("/Circle", "IL PSU PSU-96W @PS-1", "PSU1", rect=(540, 90, 560, 110)),
	mark("/Circle", "IL Fixture D1", "FIX1", rect=(300, 300, 310, 310)),
	mark("/Circle", "IL Fixture D1", "FIX2", rect=(320, 300, 330, 310)),
	mark("/PolyLine", "IL Run NOPE", "RUN9", points=[(100, 400), (130, 400)]),
	mark("/PolyLine", "IL Jumper", "JMP1", points=[(100, 420), (130, 420)]),
)
# One server check on a run (found through the markup map) and one on the drawing (no markup).
SERVER_ISSUES = [
	{"code": "RUN_OVER_MAX", "ref": "L1-02", "severity": "warning", "text": "L1-02 is longer than one run"},
	{"code": "SCALE_UNVERIFIED", "ref": "drawing", "severity": "warning", "text": "Confirm the scale"},
]


def marked_pdf(extra_pages=0):
	return build_pdf([(clean_marks(extra=EXTRA_MARKS), True)] + [([], False)] * extra_pages, labels=["E-101"])


def stored_import(data, source_tool="bluebeam", source_file="/private/files/plan.pdf"):
	"""An ilL-CAD-Import record as the commit stores it: package, receipt (with stray price keys)."""
	report = {}
	package = bluebeam_ingest.package_from_pdf(data, "plan.pdf", {}, report=report, catalog=CATALOG)
	for psu in package["psus"]:
		psu["runs"] = ["L1-01", "L1-02"]
	receipt = {
		"schema": "ilq-receipt/1",
		"import": IMPORT,
		"runs": [
			{
				"id": "L1-01",
				"fixture_type": "L1",
				"part_number": "TAPE-HD-27-0600",
				"configured_name": "CTN-0001",
				"server_length_in": 70.87,
				"cut_list_in": [70.87],
				"parts": [
					{
						"part": "build",
						"part_number": "TAPE-HD-27-0600",
						"watts": 26.4,
						"segments_in": [70.87],
						"runs_in": [70.87],
						"msrp": 777.77,
					}
				],
				"unit_price": 555.55,
			},
			{
				"id": "L1-02",
				"fixture_type": "L1",
				"part_number": "TAPE-HD-27-0800",
				"server_length_in": 94.49,
				"cut_list_in": [94.49],
				"parts": [{"part": "build", "part_number": "TAPE-HD-27-0800", "watts": 35.2, "rate": 888.88}],
			},
		],
		"groups": [],
		"fixture_counts": {"D1": 2},
	}
	return Record(
		name=IMPORT,
		schedule="S1",
		schedule_version=3,
		status="Committed",
		imported_on="2026-12-01 09:30:00",
		drawing_file="plan.pdf",
		drawing_rev=0,
		source_tool=source_tool,
		source_version="1.0",
		source_platform="Revu",
		scale_status="declared",
		package_json=json.dumps(package),
		receipt_json=json.dumps(receipt),
		fixture_counts_json=json.dumps({"D1": 2}),
		markup_map_json=json.dumps(report["markup_map"]),
		source_file=source_file,
	)


def page_text(data):
	return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages)


class OutputHarness(unittest.TestCase):
	def setUp(self):
		self.enabled = True
		self.readable = True
		self.pdf = marked_pdf()
		self.record = stored_import(self.pdf)
		self.schedule = Record(name="S1")

		def schedule_context(name, write=False, lock=False):
			if not self.readable:
				raise PermissionError("Schedule is unavailable")
			return self.schedule

		self.extras = {
			ROOT + ".portal.configuration": types.SimpleNamespace(schedule_context=schedule_context),
			ROOT + ".system_design.cad_access": types.SimpleNamespace(
				enabled_for=lambda user=None: self.enabled
			),
		}

	def _get_value(self, doctype, name, fields=None, as_dict=False, **kwargs):
		if doctype == "ilL-CAD-Import":
			if isinstance(name, dict) or name != self.record.name:
				# get_drawing_receipt and friends read by filters; this harness answers by name only.
				return None
			return Record({field: self.record.get(field) for field in fields})
		if doctype == "File":
			return "FILE-1" if name.get("file_url") == self.record.source_file else None
		return None

	@contextmanager
	def module(self, server_issues=SERVER_ISSUES, catalog=CATALOG):
		with load_service(ROOT + ".portal.bluebeam_output", self.extras) as (module, frappe):
			frappe.db.get_value.side_effect = self._get_value
			frappe.db.has_column.return_value = True
			frappe.get_all.side_effect = lambda doctype, **kwargs: [
				Record(name=self.record.name, receipt_json=self.record.receipt_json)
			]
			frappe.get_doc.side_effect = lambda doctype, name: Record(
				name=name, file_name="Level 1 plan.pdf", is_private=1, get_content=lambda: self.pdf
			)
			frappe.local.response = Record()
			frappe.log_error = MagicMock()
			drawing_import = importlib.import_module(ROOT + ".portal.drawing_import")
			cad_catalog = importlib.import_module(ROOT + ".system_design.cad_catalog")
			with (
				patch.object(cad_catalog, "cad_catalog", lambda user=None: copy.deepcopy(catalog)),
				patch.object(drawing_import, "server_issues", lambda package: copy.deepcopy(server_issues)),
			):
				self.frappe = frappe
				self.drawing_import = drawing_import
				yield module

	def download(self, endpoint, **options):
		with self.module(**options) as module:
			getattr(module, endpoint)(IMPORT)
			response = self.frappe.local.response
			return response.filename, response.filecontent, response.type


class SchedulePdf(OutputHarness):
	def test_schedule_lists_runs_types_counts_and_the_riser(self):
		name, content, kind = self.download("download_drawing_schedule_pdf")
		self.assertEqual(kind, "download")
		self.assertEqual(name, "plan-schedule.pdf")
		self.assertTrue(content.startswith(b"%PDF-"))
		text = page_text(content)
		for expected in (
			"Drawing schedule",
			"S1 (version 3)",
			IMPORT,
			"2026-12-01 09:30:00",
			"Bluebeam Revu 1.0 (Revu)",
			"L1-01",
			"L1-02",
			"HD 27K Dry",
			"Kitchen",
			"6'-0\"",
			"5'-10 7/8\"",
			"TAPE-HD-27-0600",
			"Line CTN-0001",
			"Cut list",
			"Fixture types",
			"Acme",
			"A-1",
			"Downlight",
			"Riser",
			"CAB-1",
			"PS-1",
			"PSU-96W",
			"26.4 W",
			"35.2 W",
			"61.6 W",
		):
			self.assertIn(expected, text)
		self.assertRegex(text, r"D1\s+Acme\s+A-1\s+Downlight\s+2")

	def test_no_price_reaches_the_pdf(self):
		_name, content, _kind = self.download("download_drawing_schedule_pdf")
		text = page_text(content).lower()
		for forbidden in ("777", "555", "888", "msrp", "price", "rate", "$"):
			self.assertNotIn(forbidden, text)
		with self.module() as module:
			_package, receipt, _counts = module.stored_data(self.record)
		self.assertEqual(json.dumps(receipt).count("msrp"), 0)
		self.assertNotIn("unit_price", json.dumps(receipt))

	def test_same_record_same_bytes(self):
		first = self.download("download_drawing_schedule_pdf")[1]
		second = self.download("download_drawing_schedule_pdf")[1]
		self.assertEqual(first, second)

	def test_every_source_tool(self):
		self.record = stored_import(self.pdf, source_tool="autocad", source_file=None)
		self.record["receipt_json"] = "{}"
		_name, content, _kind = self.download("download_drawing_schedule_pdf")
		text = page_text(content)
		self.assertIn("AutoCAD", text)
		self.assertIn("L1-01", text)
		# Without a receipt the riser falls back to the drawn lengths.
		self.assertIn("no watts", text)

	def test_runs_without_a_psu_and_cabinet_without_psus(self):
		package = json.loads(self.record.package_json)
		package["psus"] = []
		self.record["package_json"] = json.dumps(package)
		text = page_text(self.download("download_drawing_schedule_pdf")[1])
		self.assertIn("No PSU drawn in this cabinet", text)
		self.assertIn("Runs without a PSU in the drawing: L1-01, L1-02", text)

	def test_dmx_patch_table_lists_each_receiver_as_ildmx_patches_it(self):
		package = json.loads(self.record.package_json)
		package["controls"] = [
			{"id": "CTL-01", "handle": "C1", "item_code": "DMXC-WALL", "erp": {}},
			{
				"id": "DEC-02",
				"handle": "C2",
				"item_code": "DMXD-5",
				"dmx": {"universe": 2, "start_address": 10},
			},
			{
				"id": "DEC-01",
				"handle": "C3",
				"item_code": "DMXD-5",
				"dmx": {"universe": 2, "start_address": "auto"},
			},
			{"id": "DEC-03", "handle": "C4", "item_code": "DMXD-5"},
		]
		self.record["package_json"] = json.dumps(package)
		catalog = {
			**copy.deepcopy(CATALOG),
			"controllers": [
				{
					"code": "DMXC-WALL",
					"kind": "controller",
					"ports": [{"name": "DMX512", "protocol": "DMX512"}],
				},
				{"code": "DMXD-5", "kind": "decoder", "receives_dmx": True, "dmx_footprint": 5},
			],
		}
		with self.module(catalog=catalog) as module:
			rows = module.dmx_patch_rows(package, catalog)
		# drawing_checks.dmx_patch: by universe, then start; fixed starts kept, auto ones in the next free block.
		self.assertEqual(
			rows,
			[
				["1", "DEC-03", "1", "5", "auto"],
				["2", "DEC-01", "1", "5", "auto"],
				["2", "DEC-02", "10", "14", ""],
			],
		)
		text = page_text(self.download("download_drawing_schedule_pdf", catalog=catalog)[1])
		self.assertIn("DMX patch", text)
		self.assertIn("Preview; the System Designer exports the final patch.", text)
		self.assertRegex(text, r"UNIVERSE\s+CONTROL\s+START\s+END")
		self.assertRegex(text, r"2\s+DEC-02\s+10\s+14")
		self.assertRegex(text, r"1\s+DEC-03\s+1\s+5\s+auto")
		self.assertNotIn("CTL-01", text)

	def test_no_dmx_patch_table_without_dmx_receivers(self):
		self.assertNotIn("DMX patch", page_text(self.download("download_drawing_schedule_pdf")[1]))
		package = json.loads(self.record.package_json)
		package["controls"] = [{"id": "DEC-01", "handle": "C1", "item_code": "DMXD-5", "erp": {}}]
		self.record["package_json"] = json.dumps(package)
		# The control is no DMX receiver in this catalog (CATALOG has no controllers).
		self.assertNotIn("DMX patch", page_text(self.download("download_drawing_schedule_pdf")[1]))
		with (
			self.module() as module,
			patch.object(
				importlib.import_module(ROOT + ".system_design.cad_catalog"),
				"cad_catalog",
				MagicMock(side_effect=RuntimeError("no catalog")),
			),
		):
			module.download_drawing_schedule_pdf(IMPORT)
			content = self.frappe.local.response.filecontent
			self.frappe.log_error.assert_called_once_with(title="Drawing schedule: DMX patch skipped")
		self.assertNotIn("DMX patch", page_text(content))

	def test_ft_in(self):
		with self.module() as module:
			self.assertEqual(module.ft_in(72), "6'-0\"")
			self.assertEqual(module.ft_in(75.25), "6'-3 1/4\"")
			self.assertEqual(module.ft_in(11.9999), "1'-0\"")
			self.assertEqual(module.ft_in(None), "-")


class CheckedPdf(OutputHarness):
	def checked(self):
		name, content, kind = self.download("download_checked_pdf")
		self.assertEqual(kind, "download")
		return name, content

	def ours(self, reader):
		return [
			(index, annot.get_object())
			for index, page in enumerate(reader.pages)
			for annot in page.get("/Annots") or []
			if annot.get_object().get("/T") == "ilLumenate"
		]

	def test_one_square_per_issue_on_its_markup(self):
		name, content = self.checked()
		self.assertEqual(name, "Level 1 plan-checked.pdf")
		reader = PdfReader(io.BytesIO(content), strict=True)
		squares = [annot for _page, annot in self.ours(reader) if annot["/Subtype"] == "/Square"]
		by_subject = {annot["/Subj"]: annot for annot in squares}
		# Reader: unknown style (error) and a jumper drawn as a polyline (error: jumpers use the Length tool);
		# server: a warning on L1-02 (markup RUN2).
		self.assertEqual(
			sorted(by_subject),
			["IL Check BB_BAD_MARKUP", "IL Check BB_UNKNOWN_STYLE", "IL Check RUN_OVER_MAX"],
		)
		self.assertEqual([float(v) for v in by_subject["IL Check BB_UNKNOWN_STYLE"]["/C"]], [0.89, 0.1, 0.1])
		self.assertEqual([float(v) for v in by_subject["IL Check BB_BAD_MARKUP"]["/C"]], [0.89, 0.1, 0.1])
		self.assertEqual([float(v) for v in by_subject["IL Check RUN_OVER_MAX"]["/C"]], [1.0, 0.62, 0.0])
		self.assertEqual(by_subject["IL Check RUN_OVER_MAX"]["/Contents"], "L1-02 is longer than one run")
		names = sorted(annot["/NM"] for annot in squares)
		self.assertEqual(names, [f"ilcheck-{IMPORT}-{n}" for n in (1, 2, 3)])
		# Each square surrounds its markup's /Rect.
		original = {
			annot.get_object()["/NM"]: [float(v) for v in annot.get_object()["/Rect"]]
			for annot in PdfReader(io.BytesIO(self.pdf)).pages[0]["/Annots"]
		}
		square = [float(v) for v in by_subject["IL Check RUN_OVER_MAX"]["/Rect"]]
		target = original["RUN2"]
		self.assertTrue(
			square[0] < target[0]
			and square[1] < target[1]
			and square[2] > target[2]
			and square[3] > target[3]
		)
		for annot in squares:
			self.assertIn("/N", annot["/AP"])

	def test_layer_holds_every_added_markup(self):
		_name, content = self.checked()
		reader = PdfReader(io.BytesIO(content), strict=True)
		properties = reader.trailer["/Root"]["/OCProperties"]
		groups = [group.get_object() for group in properties["/OCGs"]]
		self.assertEqual([group["/Name"] for group in groups], ["ilLumenate check"])
		self.assertEqual(groups[0]["/Type"], "/OCG")
		layer = properties["/OCGs"][0].idnum
		self.assertEqual([item.idnum for item in properties["/D"]["/Order"]], [layer])
		added = self.ours(reader)
		self.assertEqual(len(added), 4)
		for _page, annot in added:
			self.assertEqual(annot.raw_get("/OC").idnum, layer)
		# The reader that imports PDFs still accepts the file and sees the layer.
		parsed = pdf_markups.probe(content)
		self.assertEqual(parsed["document"]["layers"], ["ilLumenate check"])

	def test_original_annotations_are_kept_unchanged(self):
		_name, content = self.checked()
		# An incremental update: the uploaded bytes come first, untouched.
		self.assertTrue(content.startswith(self.pdf))
		before = PdfReader(io.BytesIO(self.pdf), strict=True).pages[0]["/Annots"]
		after = PdfReader(io.BytesIO(content), strict=True).pages[0]["/Annots"]
		self.assertEqual(len(after), len(before) + 4)
		for old, new in zip(before, after, strict=False):
			self.assertEqual(old.idnum, new.idnum)
			self.assertEqual(dict(old.get_object()), dict(new.get_object()))

	def test_issues_without_a_markup_go_in_one_note(self):
		_name, content = self.checked()
		reader = PdfReader(io.BytesIO(content), strict=True)
		notes = [(page, annot) for page, annot in self.ours(reader) if annot["/Subtype"] == "/FreeText"]
		self.assertEqual(len(notes), 1)
		page, note = notes[0]
		self.assertEqual(page, 0)
		self.assertEqual(note["/Subj"], "IL Check Notes")
		self.assertEqual(note["/NM"], f"ilcheck-{IMPORT}-4")
		contents = note["/Contents"]
		self.assertIn("2 issues not on a markup", contents)
		self.assertIn(
			"[INFO] BB_IGNORED_MARKUPS drawing: 1 markups without an IL Subject were ignored", contents
		)
		self.assertIn("[WARNING] SCALE_UNVERIFIED drawing: Confirm the scale", contents)
		self.assertIn("/Font", note["/AP"]["/N"]["/Resources"])

	def test_same_record_same_bytes(self):
		self.assertEqual(self.checked()[1], self.checked()[1])

	def test_existing_layers_are_kept_and_ours_joins_their_order(self):
		writer = PdfWriter(clone_from=PdfReader(io.BytesIO(self.pdf)))
		theirs = writer._add_object(
			DictionaryObject(
				{NameObject("/Type"): NameObject("/OCG"), NameObject("/Name"): TextStringObject("Markups")}
			)
		)
		writer.root_object[NameObject("/OCProperties")] = DictionaryObject(
			{
				NameObject("/OCGs"): ArrayObject([theirs]),
				NameObject("/D"): DictionaryObject(
					{
						NameObject("/Order"): ArrayObject([theirs]),
						NameObject("/BaseState"): NameObject("/OFF"),
					}
				),
			}
		)
		buffer = io.BytesIO()
		writer.write(buffer)
		self.pdf = buffer.getvalue()
		_name, content = self.checked()
		properties = PdfReader(io.BytesIO(content)).trailer["/Root"]["/OCProperties"]
		self.assertEqual(
			[group.get_object()["/Name"] for group in properties["/OCGs"]], ["Markups", "ilLumenate check"]
		)
		self.assertEqual(
			[item.get_object()["/Name"] for item in properties["/D"]["/Order"]],
			["Markups", "ilLumenate check"],
		)
		# BaseState OFF: our layer is listed as on.
		self.assertEqual(
			[item.get_object()["/Name"] for item in properties["/D"]["/ON"]], ["ilLumenate check"]
		)

	def test_encrypted_pdf_is_refused(self):
		writer = PdfWriter(clone_from=PdfReader(io.BytesIO(self.pdf)))
		writer.encrypt(user_password="", owner_password="owner", algorithm="RC4-128")
		buffer = io.BytesIO()
		writer.write(buffer)
		self.pdf = buffer.getvalue()
		with self.module() as module, self.assertRaisesRegex(ValueError, "Encrypted PDFs are not supported"):
			module.download_checked_pdf(IMPORT)

	def test_only_bluebeam_imports_with_a_stored_pdf(self):
		self.record["source_tool"] = "autocad"
		with (
			self.module() as module,
			self.assertRaisesRegex(ValueError, "only made for Bluebeam PDF imports.*AutoCAD"),
		):
			module.download_checked_pdf(IMPORT)
		self.record["source_tool"] = "bluebeam"
		self.record["source_file"] = None
		with self.module() as module, self.assertRaisesRegex(ValueError, "no stored marked-up PDF"):
			module.download_checked_pdf(IMPORT)

	def test_no_issues_returns_the_pdf_as_uploaded(self):
		self.pdf = build_pdf([(clean_marks(), True)], labels=["E-101"])
		self.record = stored_import(self.pdf)
		with self.module(server_issues=[]) as module:
			with patch.object(module, "reader_issues", lambda parsed, filename, markup_map: []):
				module.download_checked_pdf(IMPORT)
			self.assertEqual(self.frappe.local.response.filecontent, self.pdf)

	def test_place_issues_by_name_then_by_markup_map(self):
		with self.module() as module:
			places = {"RUN1": (1, [0, 0, 1, 1]), "RUN2": (2, [0, 0, 2, 2])}
			issues = [
				{"code": "A", "severity": "error", "ref": "x", "text": "a", "nm": "RUN1"},
				{"code": "B", "severity": "warning", "ref": "L1-02", "text": "b", "nm": ""},
				{"code": "C", "severity": "info", "ref": "L9", "text": "c", "nm": "GONE"},
			]
			placed, loose = module.place_issues(issues, places, {"RUN2": "L1-02"})
		self.assertEqual([(issue["code"], issue["page"]) for issue in placed], [("A", 1), ("B", 2)])
		self.assertEqual([issue["code"] for issue in loose], ["C"])


class TaggedPdf(OutputHarness):
	"""docs/CAD_TAG_VIEWS_PLAN.md section 4: plan tags drawn beside the dealer's markups, in the tag views."""

	def tagged(self, views=None):
		if views is not None:
			self.record["tag_views_json"] = json.dumps(views)
		name, content, kind = self.download("download_tagged_pdf")
		self.assertEqual(kind, "download")
		return name, content

	def tags(self, content):
		reader = PdfReader(io.BytesIO(content), strict=True)
		return {
			annot.get_object()["/Contents"].split("\n")[0]: annot.get_object()
			for page in reader.pages
			for annot in page.get("/Annots") or []
			if str(annot.get_object().get("/NM") or "").startswith("iltag-")
		}

	def test_standard_tags_beside_each_run_cabinet_and_psu_on_their_own_layer(self):
		name, content = self.tagged()
		self.assertEqual(name, "Level 1 plan-tagged.pdf")
		self.assertTrue(content.startswith(self.pdf), "an incremental update keeps the dealer's bytes")
		tags = self.tags(content)
		self.assertEqual(sorted(tags), ["CAB-1", "L1-01", "L1-02", "PS-1"])
		self.assertEqual(tags["L1-01"]["/Subj"], "IL Tag Run")
		self.assertEqual(tags["CAB-1"]["/Subj"], "IL Tag Cabinet")
		self.assertEqual(tags["L1-01"]["/Contents"], "L1-01\nHD 27K Dry\n5'-10 7/8\" built")
		self.assertEqual(tags["CAB-1"]["/Contents"], "CAB-1\nDry")
		self.assertEqual(tags["PS-1"]["/Contents"], "PS-1\n61.6 W")
		self.assertNotIn("777", content.decode("latin-1"), "no prices")
		reader = PdfReader(io.BytesIO(content), strict=True)
		layers = [group.get_object()["/Name"] for group in reader.trailer["/Root"]["/OCProperties"]["/OCGs"]]
		self.assertEqual(layers, ["ilLumenate tags"])
		layer = reader.trailer["/Root"]["/OCProperties"]["/OCGs"][0].idnum
		for tag in tags.values():
			self.assertEqual(tag.raw_get("/OC").idnum, layer)
			self.assertEqual(tag["/Subtype"], "/FreeText")
		# Beside its markup: to the right of RUN1's rect, starting at its top.
		original = {
			annot.get_object()["/NM"]: [float(v) for v in annot.get_object()["/Rect"]]
			for annot in PdfReader(io.BytesIO(self.pdf)).pages[0]["/Annots"]
		}
		rect = [float(v) for v in tags["L1-01"]["/Rect"]]
		self.assertGreater(rect[0], max(original["RUN1"][0], original["RUN1"][2]))
		self.assertAlmostEqual(rect[3], max(original["RUN1"][1], original["RUN1"][3]), places=2)

	def test_views_per_kind_type_and_object(self):
		_name, content = self.tagged(
			{"kinds": {"RUN": "type", "CABINET": "none", "PSU": "model"}, "objects": {"L1-02": "full"}}
		)
		tags = self.tags(content)
		self.assertEqual(sorted(tags), ["L1", "L1-02  L1", "PSU-96W"])
		self.assertEqual(
			tags["L1-02  L1"]["/Contents"], "L1-02  L1\nHD 27K Dry\n7'-10 1/2\" built\nTAPE-HD-27-0800"
		)
		# A Type rule beats the kind default; the object's own view beats both.
		_name, content = self.tagged(
			{"kinds": {"RUN": "none"}, "types": {"L1": "id,length"}, "objects": {"L1-02": "type"}}
		)
		self.assertEqual(sorted(self.tags(content)), ["CAB-1", "L1", "L1-01", "PS-1"])

	def test_a_reupload_of_the_tagged_pdf_reads_like_the_original_and_tags_are_not_doubled(self):
		_name, content = self.tagged()
		report, plain_report = {}, {}
		package = bluebeam_ingest.package_from_pdf(content, "plan.pdf", {}, report=report, catalog=CATALOG)
		plain = bluebeam_ingest.package_from_pdf(
			self.pdf, "plan.pdf", {}, report=plain_report, catalog=CATALOG
		)
		package["drawing"].pop("hash", None)
		plain["drawing"].pop("hash", None)
		self.assertEqual(package, plain)
		self.assertEqual(report["markup_map"], plain_report["markup_map"])
		self.assertEqual(report["markups"]["counts"], plain_report["markups"]["counts"])
		self.assertTrue(bluebeam_ingest.is_check_markup({"Subj": "IL Tag Run"}))
		self.assertTrue(bluebeam_ingest.is_check_markup({"NM": "iltag-CADI-1-1"}))
		self.assertFalse(bluebeam_ingest.is_check_markup({"Subj": "IL Tagline"}))
		# The tagged PDF uploaded again and tagged again: the old tags are replaced, not doubled.
		self.pdf = content
		_name, again = self.tagged({"kinds": {"RUN": "type"}})
		reader = PdfReader(io.BytesIO(again), strict=True)
		names = [
			annot.get_object().get("/Contents")
			for annot in reader.pages[0]["/Annots"]
			if str(annot.get_object().get("/NM") or "").startswith("iltag-")
		]
		self.assertEqual(sorted(names), ["CAB-1\nDry", "L1", "L1", "PS-1\n61.6 W"])

	def test_same_record_same_bytes(self):
		self.assertEqual(self.tagged()[1], self.tagged()[1])

	def test_only_bluebeam_imports_with_their_pdf(self):
		self.record = stored_import(self.pdf, source_tool="autocad")
		with self.assertRaisesRegex(Exception, "only made for Bluebeam PDF imports.*ILTAGS"):
			self.tagged()

	def test_get_and_save_tag_views(self):
		written = {}
		with self.module() as module:
			self.frappe.db.set_value.side_effect = lambda doctype, name, field, value, **kw: written.update(
				{(doctype, name, field): value}
			)
			offered = module.get_tag_views(IMPORT)
			self.assertEqual(offered["types"], ["L1"])
			kinds = {item["kind"]: item for item in offered["kinds"]}
			self.assertEqual(kinds["RUN"]["ids"], ["L1-01", "L1-02"])
			self.assertEqual(kinds["CABINET"]["ids"], ["CAB-1"])
			self.assertIn({"label": "Type only", "view": "type"}, kinds["RUN"]["presets"])
			self.assertFalse(kinds["PSU"]["omit"])
			self.assertEqual(offered["views"], {"kinds": {}, "types": {}, "objects": {}})
			saved = module.save_tag_views(
				IMPORT,
				json.dumps(
					{
						"kinds": {"RUN": "Type", "NOPE": "id"},
						"types": {"L1": "FULL"},
						"objects": {"L1-02": "bogus"},
					}
				),
			)
		expected = {"kinds": {"RUN": "type"}, "types": {"L1": "full"}, "objects": {"L1-02": "standard"}}
		self.assertEqual(saved, {"views": expected})
		self.assertEqual(json.loads(written[("ilL-CAD-Import", IMPORT, "tag_views_json")]), expected)

	def test_saving_needs_schedule_write_access(self):
		calls = []
		schedule_context = self.extras[ROOT + ".portal.configuration"].schedule_context

		def guarded(name, write=False, lock=False):
			calls.append(write)
			if write:
				raise PermissionError("Schedule is unavailable")
			return schedule_context(name, write=write, lock=lock)

		self.extras[ROOT + ".portal.configuration"] = types.SimpleNamespace(schedule_context=guarded)
		with self.module() as module:
			with self.assertRaisesRegex(PermissionError, "Schedule is unavailable"):
				module.save_tag_views(IMPORT, {"kinds": {"RUN": "type"}})
			self.frappe.db.set_value.assert_not_called()
			self.assertEqual(module.save_tag_views.whitelist_options, {"methods": ["POST"]})
			self.assertEqual(module.get_tag_views.whitelist_options, {"methods": ["GET"]})
		self.assertIn(True, calls)

	def test_tag_views_must_be_an_object(self):
		with self.module() as module:
			for bad in ("[1, 2]", "not json", [1]):
				with self.assertRaisesRegex(ValueError, "Tag views must be an object"):
					module.save_tag_views(IMPORT, bad)
			self.frappe.db.set_value.assert_not_called()


class Access(OutputHarness):
	"""The same refusals as the drawing import's read endpoints (get_drawing_receipt)."""

	ENDPOINTS = ("download_drawing_schedule_pdf", "download_checked_pdf", "download_tagged_pdf")

	def refusal(self, call):
		try:
			call()
		except Exception as error:
			return type(error), str(error)
		return None

	def compare(self):
		with self.module() as module:
			ours = [self.refusal(lambda name=name: getattr(module, name)(IMPORT)) for name in self.ENDPOINTS]
			theirs = self.refusal(lambda: self.drawing_import.get_drawing_receipt("S1", IMPORT))
		return ours, theirs

	def test_disabled_users_are_refused_like_the_receipt(self):
		self.enabled = False
		ours, theirs = self.compare()
		self.assertEqual(theirs, (PermissionError, "Drawing import is not available for your account yet"))
		self.assertEqual(ours, [theirs] * len(self.ENDPOINTS))

	def test_guest_is_refused_like_the_receipt(self):
		with self.module() as module:
			self.frappe.session.user = "Guest"
			ours = [self.refusal(lambda name=name: getattr(module, name)(IMPORT)) for name in self.ENDPOINTS]
			theirs = self.refusal(lambda: self.drawing_import.get_drawing_receipt("S1", IMPORT))
		self.assertEqual(theirs, (PermissionError, "Please log in to import a drawing"))
		self.assertEqual(ours, [theirs] * len(self.ENDPOINTS))

	def test_users_who_cannot_read_the_schedule_are_refused_like_the_receipt(self):
		self.readable = False
		ours, theirs = self.compare()
		self.assertEqual(theirs, (PermissionError, "Schedule is unavailable"))
		self.assertEqual(ours, [theirs] * len(self.ENDPOINTS))

	def test_unknown_import(self):
		with self.module() as module:
			for name in self.ENDPOINTS:
				with self.assertRaisesRegex(LookupError, "Drawing import NOPE was not found"):
					getattr(module, name)("NOPE")

	def test_endpoints_are_whitelisted_gets(self):
		with self.module() as module:
			for name in self.ENDPOINTS:
				self.assertEqual(getattr(module, name).whitelist_options, {"methods": ["GET"]})


if __name__ == "__main__":
	unittest.main()
