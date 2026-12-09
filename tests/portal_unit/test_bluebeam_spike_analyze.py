"""Bluebeam spike analyzer (WP0 spike kit) on a synthetic job folder: PDFs, Tool Set, CSV, XML."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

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

from tools.bluebeam_spike import analyze_spike

FT_PER_UNIT = 4 / 72  # 1 in of paper = 4 ft
TOOL_RAW = b"<</Type/Annot/Subtype/Circle/Subj(IL Fixture D1)/BSIColumnData[(ilL Type)(D1)]>>"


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


def measure():
	return DictionaryObject(
		{
			name("/Type"): name("/Measure"),
			name("/Subtype"): name("/RL"),
			name("/R"): TextStringObject("1 in = 4 ft"),
			name("/X"): ArrayObject([number_format("ft", FT_PER_UNIT)]),
			name("/D"): ArrayObject([number_format("ft", 1), number_format("in", 12)]),
		}
	)


def annot(subtype, subject, nm, vertices, intent=None, columns=None):
	entries = {
		name("/Type"): name("/Annot"),
		name("/Subtype"): name(subtype),
		name("/Subj"): TextStringObject(subject),
		name("/NM"): TextStringObject(nm),
		name("/Rect"): numbers(90, 90, 400, 400),
	}
	if subtype == "/Circle":
		entries[name("/Rect")] = numbers(300, 300, 318, 318)
	else:
		entries[name("/Vertices")] = numbers(*vertices)
	if intent:
		entries[name("/IT")] = name(intent)
	if columns:
		entries[name("/BSIColumnData")] = ArrayObject(TextStringObject(v) for v in columns)
	return DictionaryObject(entries)


def build_pdf(run_nm="RUN0000000000002"):
	writer = PdfWriter()
	page = writer.add_blank_page(1224, 792)
	page[name("/VP")] = ArrayObject(
		[
			DictionaryObject(
				{
					name("/Type"): name("/Viewport"),
					name("/BBox"): numbers(36, 36, 1188, 756),
					name("/Name"): TextStringObject("Plan"),
					name("/Measure"): measure(),
				}
			)
		]
	)
	annots = [
		# 72 + 36 = 108 units = 6 ft
		annot(
			"/PolyLine",
			"IL Run HD27-DRY @L1",
			"RUN0000000000001",
			(100, 100, 172, 100, 172, 136),
			"/PolyLineDimension",
			["Run", "L1", "HD27-DRY", "note-alpha"],
		),
		# 144 units = 8 ft
		annot("/PolyLine", "IL Run HD27-DAMP", run_nm, (100, 200, 244, 200), "/PolyLineDimension"),
		annot("/Polygon", "IL Room Kitchen", "ROOM000000000001", (50, 50, 194, 50, 194, 194, 50, 194)),
		annot("/Circle", "IL Fixture D1", "FIX0000000000001", (), columns=["Fixture", "D1"]),
		annot("/PolyLine", "IL Lamp X", "BAD0000000000001", (300, 300, 336, 300)),
		annot("/Line", "Length Measurement", "OTH0000000000001", ()),
	]
	annots[-1][name("/L")] = numbers(400, 400, 472, 400)
	page[name("/Annots")] = ArrayObject(writer._add_object(a) for a in annots)
	buffer = io.BytesIO()
	writer.write(buffer)
	return buffer.getvalue()


def btx_xml(raw=TOOL_RAW):
	payload = zlib.compress(raw).hex().upper()
	return (
		'<?xml version="1.0" encoding="utf-8"?>\n'
		'<BluebeamRevuToolSet Version="1">\n'
		"  <Title>ilLumenate</Title>\n"
		'  <ToolChestItem Version="1">\n'
		"    <Name>IL Fixture D1</Name>\n"
		"    <Mode>drawing</Mode>\n"
		f"    <Raw>{payload}</Raw>\n"
		"  </ToolChestItem>\n"
		"</BluebeamRevuToolSet>\n"
	).encode()


CSV_TEXT = (
	"Subject,Page Index,Measurement,ID,Parent,ilL Type,ilL Style,ilL Note\r\n"
	"IL Run HD27-DRY @L1,1,6' 0\",RUN0000000000001,,L1,HD27-DRY,note-alpha\r\n"
	"IL Run HD27-DAMP,1,8' 0\",RUN0000000000002,,,HD27-DAMP,\r\n"
	"IL Fixture D1,1,,FIX0000000000001,GROUP01,D1,,\r\n"
)

SUMMARY_XML = """<?xml version="1.0" encoding="utf-8"?>
<MarkupSummary>
  <Markup><Subject>IL Run HD27-DRY @L1</Subject><Page_Index>1</Page_Index><Measurement>6' 0"</Measurement>
    <ID>RUN0000000000001</ID><Parent/><ilL_Type>L1</ilL_Type></Markup>
  <Markup><Subject>IL Run HD27-DAMP</Subject><Page_Index>1</Page_Index><Measurement>8' 0"</Measurement>
    <ID>XXXX</ID><Parent/><ilL_Type/></Markup>
</MarkupSummary>
"""

COLUMNS_XML = """<?xml version="1.0"?>
<Columns><Column Name="ilL Type" Type="Text"/><Column Name="ilL Kind" Type="Choice">
<Choice>Run</Choice></Column></Columns>
"""


class AnalyzeJobTests(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.tmp = tempfile.TemporaryDirectory()
		cls.job = Path(cls.tmp.name) / "job"
		cls.job.mkdir()
		(cls.job / "plan.pdf").write_bytes(build_pdf())
		(cls.job / "plan.saved-again.pdf").write_bytes(build_pdf(run_nm="RUN00000000000ZZ"))
		(cls.job / "toolset.btx").write_bytes(btx_xml())
		(cls.job / "markups.csv").write_bytes(b"\xef\xbb\xbf" + CSV_TEXT.encode("utf-8"))
		(cls.job / "markups.xml").write_text(SUMMARY_XML, encoding="utf-8")
		(cls.job / "columns.xml").write_text(COLUMNS_XML, encoding="utf-8")
		(cls.job / "evil.xml").write_text(
			'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><x>&e;</x>',
			encoding="utf-8",
		)
		conventions = analyze_spike.load_conventions(analyze_spike.DEFAULT_CONVENTIONS)
		cls.result = analyze_spike.analyze_job(cls.job, conventions)

	@classmethod
	def tearDownClass(cls):
		cls.tmp.cleanup()

	def container(self, file):
		return next(c for c in self.result["containers"] if c["file"] == file)

	def item(self, number):
		return next(i for i in self.result["items"] if i["item"] == number)

	def test_result_is_json_safe(self):
		json.dumps(self.result)
		kinds = {f["name"]: f["kind"] for f in self.result["files"]}
		self.assertEqual(kinds["plan.pdf"], "plan")
		self.assertEqual(kinds["plan.saved-again.pdf"], "variant")
		self.assertEqual(kinds["toolset.btx"], "btx")
		self.assertEqual(kinds["columns.xml"], "columns")

	def test_btx_hex_zlib_payload_decoded(self):
		btx = self.container("toolset.btx")
		self.assertEqual(btx["status"], "xml")
		self.assertEqual(btx["xml"]["root"], "BluebeamRevuToolSet")
		self.assertIn("/BluebeamRevuToolSet/ToolChestItem/Raw", btx["xml"]["elements"])
		(payload,) = btx["xml"]["payloads"]
		self.assertEqual(payload["encoding"], "hex")
		self.assertEqual(payload["compression"], "zlib")
		self.assertEqual(payload["looks_like"], "pdf-dict")
		self.assertIn("/Subj(IL Fixture D1)", payload["preview"])
		self.assertEqual(payload["pdf"]["strings"]["Subj"], ["IL Fixture D1"])
		self.assertIn("BSIColumnData", payload["pdf"]["names"])
		self.assertTrue(payload["mentions"]["BSIColumnData"])
		self.assertEqual(payload["mentions"]["columns"], ["ilL Type"])

	def test_doctype_refused(self):
		self.assertEqual(self.container("evil.xml")["status"], "refused")
		self.assertIn("DOCTYPE", self.container("evil.xml")["reason"])
		with self.assertRaises(analyze_spike.UnsafeInput):
			analyze_spike.parse_xml(b'<!DOCTYPE a [<!ENTITY b "c">]><a>&b;</a>')
		with self.assertRaises(analyze_spike.UnsafeInput):
			analyze_spike.parse_xml("﻿<!doctype a><a/>".encode("utf-16"))

	def test_columns_xml_names(self):
		columns = self.container("columns.xml")["xml"]["columns"]
		self.assertEqual(columns["found"], ["ilL Kind", "ilL Type"])
		self.assertEqual(columns["where"]["ilL Type"]["attrib"], {"Name": "ilL Type", "Type": "Text"})

	def test_pdf_markups_and_nonstandard_keys(self):
		pdf = self.result["pdfs"]["plan.pdf"]
		self.assertEqual(pdf["status"], "ok")
		self.assertEqual(pdf["strict_parse"], "ok")
		first = pdf["markups"][0]
		self.assertEqual(first["Subj"], "IL Run HD27-DRY @L1")
		self.assertEqual(first["NM"], "RUN0000000000001")
		self.assertEqual(first["IT"], "/PolyLineDimension")
		self.assertEqual(first["vertices"], 3)
		self.assertAlmostEqual(first["computed_length"], 6.0, places=6)
		self.assertEqual(first["measure_source"], "viewport[0]")
		column_data = first["nonstandard"]["/BSIColumnData"]
		self.assertEqual(column_data["t"], "array")
		self.assertEqual(column_data["n"], 4)
		self.assertEqual(column_data["items"][1], {"t": "string", "enc": "pdfdoc", "v": "L1"})
		self.assertEqual(pdf["viewports"][0]["R"], "1 in = 4 ft")

	def test_nm_diff(self):
		diff = self.result["nm_diff"]["saved-again"]
		self.assertEqual(diff["same"], 5)
		self.assertEqual(diff["edited"], [])
		self.assertEqual(
			diff["changed"],
			[{"old": "RUN0000000000002", "new": "RUN00000000000ZZ", "Subj": "IL Run HD27-DAMP", "page": 1}],
		)
		self.assertEqual(diff["added"], [])
		self.assertEqual(diff["removed"], [])
		self.assertTrue(diff["verdict"].startswith("NOT stable"))

	def test_nm_diff_added_removed_edited(self):
		base = self.result["pdfs"]["plan.pdf"]["markups"]
		variant = [dict(m) for m in base[:3]]
		variant[0]["vertices"] = 4
		variant.append(dict(base[0], NM="NEW", page=2))
		variant.append(dict(base[1]))
		diff = analyze_spike.nm_diff(base, variant)
		self.assertEqual(diff["same"], 2)
		self.assertEqual(
			diff["edited"],
			[{"NM": "RUN0000000000001", "Subj": "IL Run HD27-DRY @L1", "changed": ["vertices"]}],
		)
		self.assertEqual([a["NM"] for a in diff["added"]], ["NEW"])
		self.assertEqual(len(diff["removed"]), 3)
		self.assertEqual(diff["duplicates_in_variant"], ["RUN0000000000002"])

	def test_csv_summary(self):
		csv_summary = next(s for s in self.result["summaries"] if s["file"] == "markups.csv")
		self.assertEqual(csv_summary["encoding"], "utf-8-sig")
		self.assertEqual(csv_summary["delimiter"], ",")
		self.assertEqual(csv_summary["row_count"], 3)
		self.assertEqual(csv_summary["custom_columns"]["exact"], ["ilL Type", "ilL Style", "ilL Note"])
		self.assertIn("ilL Kind", csv_summary["custom_columns"]["missing"])
		self.assertEqual(csv_summary["id_column"], "ID")
		self.assertEqual(csv_summary["parent_column"], "Parent")
		self.assertEqual(csv_summary["rows_with_parent"], 1)
		match = csv_summary["match"]
		self.assertEqual(match["matched"], 3)
		self.assertEqual(match["matched_id_equals_nm"], 3)
		self.assertEqual(match["verdict"], "ID equals /NM on all 3 matched rows")
		self.assertEqual(match["page_index_base"], {"1-based": 3})
		self.assertEqual(match["custom_values_found_in_pdf"]["ilL Note"], {"found": 1, "filled": 1})
		self.assertEqual(match["custom_values_found_in_pdf"]["ilL Type"], {"found": 2, "filled": 2})

	def test_csv_cp1252_and_semicolon(self):
		data = "Subject;ilL Note\r\nIL Room Caf\xe9;x\r\nIL Room Bar;y\r\n".encode("cp1252")
		parsed = analyze_spike.parse_csv_bytes(data)
		self.assertEqual(parsed["encoding"], "cp1252")
		self.assertEqual(parsed["delimiter"], ";")
		self.assertEqual(parsed["rows"][0]["Subject"], "IL Room Caf\xe9")

	def test_xml_summary(self):
		xml_summary = next(s for s in self.result["summaries"] if s["file"] == "markups.xml")
		self.assertEqual(xml_summary["row_count"], 2)
		self.assertEqual(xml_summary["custom_columns"]["normalized"], ["ilL Type (as 'ilL_Type')"])
		self.assertEqual(xml_summary["match"]["matched"], 2)
		self.assertEqual(xml_summary["match"]["matched_id_equals_nm"], 1)

	def test_subjects_against_conventions(self):
		check = self.result["subjects"]["plan.pdf"]
		self.assertEqual(check["by_kind"], {"run": 2, "room": 1, "fixture": 1})
		self.assertEqual(check["non_matching"], {"IL Lamp X": 1})
		self.assertEqual(check["ignored"], {"Length Measurement": 1})
		self.assertEqual(self.result["subjects"]["toolset.btx"]["by_kind"], {"fixture": 1})
		compiled = analyze_spike.compile_subjects(
			analyze_spike.load_conventions(analyze_spike.DEFAULT_CONVENTIONS)
		)
		result = analyze_spike.classify_subject("il  run HD27-DRY @L1", compiled, "IL")
		self.assertEqual(result, {"kind": "run", "values": {"style": "HD27-DRY", "type": "L1"}})

	def test_item_status(self):
		self.assertEqual([i["item"] for i in self.result["items"]], list(range(1, 11)))
		self.assertEqual(self.item(1)["status"], "partial")
		self.assertEqual(self.item(2)["status"], "answered")
		self.assertEqual(self.item(3)["status"], "answered")
		self.assertEqual(self.item(4)["status"], "answered")
		self.assertEqual(self.item(5)["status"], "answered")
		self.assertEqual(self.item(8)["status"], "n/a")
		self.assertEqual(self.item(10)["status"], "partial")
		self.assertTrue(any("saved-again: NOT stable" in e for e in self.item(10)["evidence"]))

	def test_edit_btx_roundtrip(self):
		out = Path(self.tmp.name) / "toolset.edited.btx"
		counts = analyze_spike.edit_btx(self.job / "toolset.btx", "IL Fixture D1", "IL Fixture D9", out)
		self.assertEqual(counts, {"inside payloads": 1, "payloads re-encoded": 1, "in plain text": 1})
		conventions = analyze_spike.load_conventions(analyze_spike.DEFAULT_CONVENTIONS)
		edited = analyze_spike.analyze_container(out, conventions)
		(payload,) = edited["xml"]["payloads"]
		self.assertEqual(payload["pdf"]["strings"]["Subj"], ["IL Fixture D9"])
		self.assertEqual(
			edited["xml"]["text_samples"]["/BluebeamRevuToolSet/ToolChestItem/Name"], "IL Fixture D9"
		)
		with self.assertRaises(analyze_spike.UnsafeInput):
			analyze_spike.edit_btx(out, "a", "b", out)

	def test_main_writes_outputs(self):
		out_dir = Path(self.tmp.name) / "out"
		stdout = io.StringIO()
		with contextlib.redirect_stdout(stdout):
			code = analyze_spike.main([str(self.job), "--out-dir", str(out_dir)])
		self.assertEqual(code, 0)
		data = json.loads((out_dir / "analysis.json").read_text(encoding="utf-8"))
		self.assertEqual(data["job"], "job")
		markdown = (out_dir / "analysis.md").read_text(encoding="utf-8")
		self.assertIn("## Item 10.", markdown)
		self.assertIn("--edit-btx", stdout.getvalue())
		self.assertIn("[    answered]  4.", stdout.getvalue())


class PayloadTests(unittest.TestCase):
	def test_base64_and_gzip(self):
		import base64
		import gzip

		text = b"<Tool><Subject>IL Room Kitchen</Subject></Tool>" * 3
		payload = analyze_spike.decode_payload(base64.b64encode(gzip.compress(text)).decode())
		self.assertEqual((payload["encoding"], payload["compression"]), ("base64", "gzip"))
		self.assertEqual(payload["data"], text)

	def test_decompression_is_bounded(self):
		bomb = zlib.compress(b"\0" * (analyze_spike.MAX_DECODED_BYTES + 1000))
		method, data, truncated = analyze_spike._try_decompress(bomb)
		self.assertEqual(method, "zlib")
		self.assertTrue(truncated)
		self.assertEqual(len(data), analyze_spike.MAX_DECODED_BYTES)

	def test_plain_text_is_not_a_payload(self):
		self.assertIsNone(analyze_spike.decode_payload("IL Run HD27-DRY @L1"))
		self.assertIsNone(analyze_spike.decode_payload("0123456789abcdef0123456789abcdef"))


if __name__ == "__main__":
	unittest.main()
