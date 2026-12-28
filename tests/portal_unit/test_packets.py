import hashlib
import io
import types
import unittest
from unittest.mock import MagicMock

from PIL import Image
from pypdf import PdfReader, PdfWriter
from test_services import ROOT, Record, load_service

from illumenate_lighting.illumenate_lighting.portal.packet_manifest import assemble_manifest
from illumenate_lighting.illumenate_lighting.portal.packet_pages import contents_html


def pdf_bytes(pages=1, password=None, text=None):
	writer = PdfWriter()
	for _ in range(pages):
		page = writer.add_blank_page(width=612, height=792)
		if text:
			# A minimal text stream so the overlay is detectable on the merged page.
			from pypdf.generic import ContentStream, DictionaryObject, NameObject

			font = DictionaryObject(
				{
					NameObject("/Type"): NameObject("/Font"),
					NameObject("/Subtype"): NameObject("/Type1"),
					NameObject("/BaseFont"): NameObject("/Helvetica"),
				}
			)
			page[NameObject("/Resources")] = DictionaryObject(
				{NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
			)
			stream = ContentStream(None, writer)
			stream.set_data(f"BT /F1 18 Tf 72 720 Td ({text}) Tj ET".encode())
			page[NameObject("/Contents")] = writer._add_object(stream)
	if password:
		writer.encrypt(password)
	stream = io.BytesIO()
	writer.write(stream)
	return stream.getvalue()


def line(key, **values):
	return {
		"line_key": key,
		"line_id": "F1",
		"manufacturer_type": "OTHER",
		"qty": 1,
		"spec_document_url": "/private/files/source.pdf",
		**values,
	}


class PacketManifest(unittest.TestCase):
	def test_changed_approved_source_cannot_enter_packet(self):
		manifest, parts, errors = assemble_manifest(
			[line("one", expected_sha256="previous")], lambda _: (pdf_bytes(), "source.pdf")
		)
		self.assertFalse(parts)
		self.assertEqual(manifest[0]["status"], "failed")
		self.assertIn("after document approval", errors[0])

	def test_reference_document_does_not_replace_required_filled_spec(self):
		manifest, parts, errors = assemble_manifest(
			[
				line("configured", manufacturer_type="ILLUMENATE"),
				line("reference", manufacturer_type="ILLUMENATE", filled_required=False),
			],
			lambda _: (pdf_bytes(), "reference.pdf"),
		)
		self.assertEqual(len(parts), 1)
		self.assertEqual(manifest[0]["status"], "failed")
		self.assertTrue(errors)

	def test_repeated_designations_have_independent_page_ranges(self):
		content = pdf_bytes(2)
		manifest, parts, errors = assemble_manifest(
			[line("first"), line("second")], lambda _: (content, "source.pdf"), cover_pages=1
		)
		self.assertEqual(errors, [])
		self.assertEqual(len(parts), 2)
		self.assertEqual([(e["page_start"], e["page_end"]) for e in manifest], [(2, 3), (4, 5)])
		self.assertEqual(manifest[0]["sha256"], hashlib.sha256(content).hexdigest())

	def test_cover_does_not_hide_missing_required_source(self):
		manifest, parts, errors = assemble_manifest(
			[line("first", spec_document_url=None)],
			lambda _: self.fail("No source should be loaded"),
			cover_pages=2,
		)
		self.assertEqual(parts, [])
		self.assertEqual(manifest[0]["status"], "failed")
		self.assertEqual(len(errors), 2)

	def test_static_fallback_is_not_filled_success(self):
		_manifest, parts, errors = assemble_manifest(
			[line("first", manufacturer_type="ILLUMENATE")],
			lambda _: self.fail("Static fallback must not be loaded"),
		)
		self.assertFalse(parts)
		self.assertIn("filled submittal", errors[0])

	def test_failed_render_reports_its_reason_and_row(self):
		_manifest, _parts, errors = assemble_manifest(
			[
				line(
					"first",
					line_id=None,
					idx=3,
					manufacturer_type="ILLUMENATE",
					render_error="Failed to fill PDF form fields; PDF filling blocked: none of the 2 mapped field(s) exist",
				)
			],
			lambda _: self.fail("A failed render must not load a source"),
		)
		self.assertTrue(
			errors[0].startswith("Line Row 3 (first): The filled submittal could not be generated")
		)
		self.assertIn("none of the 2 mapped field(s) exist", errors[0])

	def test_corrupt_and_encrypted_documents_block_completion(self):
		for content in (b"%PDF-invalid", pdf_bytes(password="secret")):
			with self.subTest(encrypted=len(content) > 100):
				manifest, _, errors = assemble_manifest([line("one")], lambda _: (content, "source.pdf"))
				self.assertEqual(manifest[0]["status"], "failed")
				self.assertTrue(errors)

	def test_raster_source_converts_and_keeps_original_checksum(self):
		stream = io.BytesIO()
		Image.new("RGBA", (100, 150), (255, 0, 0, 128)).save(stream, "PNG")
		content = stream.getvalue()
		manifest, parts, errors = assemble_manifest([line("one")], lambda _: (content, "drawing.png"))
		self.assertFalse(errors)
		self.assertEqual(len(PdfReader(io.BytesIO(parts[0])).pages), 1)
		self.assertEqual(manifest[0]["sha256"], hashlib.sha256(content).hexdigest())
		self.assertNotEqual(manifest[0]["sha256"], manifest[0]["pdf_sha256"])

	def test_optional_accessory_exclusion_is_visible(self):
		manifest, _, errors = assemble_manifest(
			[
				line("one"),
				line("accessory", required=False, spec_document_url=None, manufacturer_type="ACCESSORY"),
			],
			lambda _: (pdf_bytes(), "source.pdf"),
		)
		self.assertFalse(errors)
		self.assertEqual(manifest[1]["status"], "excluded")

	def test_duplicate_stable_identity_is_rejected(self):
		with self.assertRaisesRegex(ValueError, "unique stable key"):
			assemble_manifest([line("one"), line("one")], lambda _: (pdf_bytes(), "source.pdf"))


PAGES_MANIFEST = (
	{
		"designation": "A",
		"part_number": "ILL-A",
		"source_kind": "filled_submittal",
		"status": "included",
		"page_start": 4,
	},
	{
		"designation": "B",
		"part_number": "ILL-B",
		"status": "failed",
		"reason": "Required source document is missing",
		"warnings": ["Line B: [DEBUG] noise", "Line B: used the T1 spec sheet"],
	},
	{"designation": "C", "status": "excluded", "reason": "No approved literature"},
)


class CustomerPages(unittest.TestCase):
	manifest = PAGES_MANIFEST

	def test_contents_lists_every_type_without_saying_why_one_is_missing(self):
		page = contents_html(self.manifest, schedule_title="Main", project_title="Tower <1>")
		self.assertIn(">4</td>", page)
		self.assertIn("ILL-B", page)
		self.assertEqual(page.count("&mdash;</td>"), 2)
		self.assertIn("Tower &lt;1&gt;", page)
		for reason in ("missing", "literature", "failed", "excluded", "omission"):
			self.assertNotIn(reason, page.lower())

	def test_issue_log_keeps_errors_and_warnings_for_staff(self):
		with load_service(ROOT + ".portal.packets", {}) as (module, _frappe):
			log, count = module._issue_log(self.manifest, ["Line B (b): Required source document is missing"])
		self.assertEqual(count, 1)
		self.assertIn("Errors (1):\n- Line B (b): Required source document is missing", log)
		self.assertIn("Warnings (1):\n- Line B: used the T1 spec sheet", log)
		self.assertNotIn("DEBUG", log)


class PacketCompression(unittest.TestCase):
	def test_repeated_documents_are_stored_once_without_changing_pages(self):
		stream = io.BytesIO()
		Image.frombytes("RGB", (600, 600), bytes(range(256)) * 4218 + bytes(192)).save(stream, "PDF")
		sheet = stream.getvalue()
		stubs = {
			ROOT + ".api.exports": types.SimpleNamespace(_save_file_ignore_permissions=MagicMock()),
			ROOT + ".portal.access": types.SimpleNamespace(),
		}
		with load_service(ROOT + ".api.spec_submittal", stubs) as (module, _frappe):
			merged = module._merge_pdfs([pdf_bytes(1, text="COVER"), sheet, sheet, sheet])
		reader = PdfReader(io.BytesIO(merged))
		self.assertEqual(len(reader.pages), 4)
		self.assertIn("COVER", reader.pages[0].extract_text())
		self.assertLess(len(merged), 2 * len(sheet))


class PacketGather(unittest.TestCase):
	kit_renderer = MagicMock(return_value={"success": True, "file_url": "/private/files/kit.pdf"})

	def gather(self, *rows, get_value=None):
		def unfillable(name, warnings=None, schedule_line=None):
			warnings.append(
				"PDF filling blocked: none of the 2 mapped field(s) exist in the PDF template /files/t.pdf."
			)
			return {"success": False, "message": "Failed to fill PDF form fields", "warnings": warnings}

		stubs = {
			ROOT + ".api.spec_submittal": types.ModuleType("spec_submittal"),
			ROOT + ".portal.build_documents": types.ModuleType("build_documents"),
			ROOT + ".portal.line_documents": types.ModuleType("line_documents"),
		}
		stubs[ROOT + ".api.spec_submittal"].__dict__.update(
			generate_filled_submittal=unfillable,
			generate_filled_neon_submittal=MagicMock(),
			generate_filled_sheet_submittal=MagicMock(),
			generate_filled_kit_submittal=self.kit_renderer,
		)
		stubs[ROOT + ".portal.build_documents"].generate_group = MagicMock()
		stubs[ROOT + ".portal.line_documents"].active = lambda schedule, line: []
		with load_service(ROOT + ".portal.packets", stubs) as (module, _frappe):
			if get_value:
				_frappe.db.get_value.side_effect = get_value
			warnings = []
			return module.gather(Record(name="S1", lines=list(rows)), warnings), warnings

	@staticmethod
	def templates(spec_sheets):
		"""Fixture CF1 belongs to template T1; spec_sheets maps template -> spec sheet URL."""

		def get_value(doctype, name, field, **_kwargs):
			if (doctype, field) == ("ilL-Configured-Fixture", "fixture_template"):
				return "T1"
			if field == "spec_sheet":
				return spec_sheets.get(name)
			return None

		return get_value

	def test_template_without_a_usable_submittal_falls_back_to_its_spec_sheet(self):
		row = dict(idx=1, line_id=None, qty=1, location=None, notes=None, manufacturer_type="ILLUMENATE")
		lines, warnings = self.gather(
			Record(row, name="R1", line_key="K1", configured_fixture="CF1"),
			get_value=self.templates({"T1": "/files/t1-spec-sheet.pdf"}),
		)
		self.assertEqual(lines[0]["spec_document_url"], "/files/t1-spec-sheet.pdf")
		self.assertEqual(lines[0]["source_kind"], "template_spec_sheet")
		self.assertNotIn("render_error", lines[0])
		self.assertIn("Line Row 1: used the T1 spec sheet", lines[0]["warnings"][0])
		self.assertIn("none of the 2 mapped field(s) exist", lines[0]["warnings"][0])
		self.assertIn(lines[0]["warnings"][0], warnings)
		manifest, parts, errors = assemble_manifest(lines, lambda _: (pdf_bytes(), "sheet.pdf"))
		self.assertEqual(errors, [])
		self.assertEqual(len(parts), 1)
		self.assertEqual(manifest[0]["status"], "included")
		self.assertEqual(manifest[0]["warnings"], lines[0]["warnings"])

	def test_template_without_any_document_warns_and_leaves_the_line_out(self):
		row = dict(idx=1, line_id=None, qty=1, location=None, notes=None, manufacturer_type="ILLUMENATE")
		lines, warnings = self.gather(
			Record(row, name="R1", line_key="K1", configured_fixture="CF1"),
			Record(
				row, name="R2", line_key="K2", idx=2, manufacturer_type="OTHER", spec_sheet="/files/o.pdf"
			),
			get_value=self.templates({}),
		)
		self.assertFalse(lines[0]["required"])
		self.assertIn("T1 has no spec submittal or spec sheet", lines[0]["warnings"][0])
		self.assertIn(lines[0]["warnings"][0], warnings)
		manifest, parts, errors = assemble_manifest(lines, lambda _: (pdf_bytes(), "other.pdf"))
		self.assertEqual(errors, [])
		self.assertEqual(len(parts), 1)
		self.assertEqual(manifest[0]["status"], "excluded")
		self.assertEqual(manifest[0]["reason"], "No spec submittal or spec sheet available")

	def test_unconfigured_line_still_reports_why(self):
		row = dict(idx=2, line_id=None, qty=1, location=None, notes=None, manufacturer_type="ILLUMENATE")
		lines, _warnings = self.gather(Record(row, name="R2", line_key="K2"))
		self.assertIn("no configured build", lines[0]["render_error"])
		_manifest, _parts, errors = assemble_manifest(lines, lambda _: self.fail("No source should load"))
		self.assertIn(
			"Line Row 2 (K2): The filled submittal could not be generated: The line has no", errors[0]
		)

	def test_unconfigured_kit_falls_back_to_its_spec_sheet(self):
		row = dict(idx=1, line_id="K", qty=4, location=None, notes=None, manufacturer_type="ILLUMENATE")
		self.kit_renderer = MagicMock(
			return_value={"success": False, "message": "Configure this extrusion kit before exporting"}
		)
		lines, _warnings = self.gather(
			Record(row, name="R1", line_key="K1", kit_template="KIT-A"),
			get_value=self.templates({"KIT-A": "/files/kit-a.pdf"}),
		)
		self.assertEqual(lines[0]["spec_document_url"], "/files/kit-a.pdf")
		self.assertEqual(lines[0]["provenance"]["template_type"], "ilL-Extrusion-Kit-Template")
		self.assertIn("Line K: used the KIT-A spec sheet", lines[0]["warnings"][0])

	def test_filled_submittal_carries_its_mapping_warnings(self):
		row = dict(idx=1, line_id="K", qty=4, location=None, notes=None, manufacturer_type="ILLUMENATE")

		def renderer(name, warnings=None, schedule_line=None):
			warnings += ["[DEBUG] noise", "2 PDF field(s) have no mapping and will be left blank: ['A', 'B']"]
			return {"success": True, "file_url": "/private/files/kit.pdf"}

		self.kit_renderer = renderer
		lines, _warnings = self.gather(Record(row, name="R1", line_key="K1", kit_template="KIT-A"))
		self.assertEqual(lines[0]["source_kind"], "filled_submittal")
		self.assertEqual(
			lines[0]["warnings"],
			["Line K: 2 PDF field(s) have no mapping and will be left blank: ['A', 'B']"],
		)

	def test_linear_line_carries_display_part_number_not_hash_name(self):
		row = dict(idx=1, line_id="A", qty=1, location=None, notes=None, manufacturer_type="ILLUMENATE")
		calls = []

		def get_value(doctype, name, field, **_kwargs):
			calls.append((doctype, name, field))
			return "ILL-SL-SW-I-30-HO-FR-SM-WH-48"

		lines, _warnings = self.gather(
			Record(row, name="R1", line_key="K1", configured_fixture="ILL-CF-" + "a" * 64),
			Record(row, name="R2", line_key="K2", manufacturer_type="OTHER", fixture_model_number="ACM-200"),
			get_value=get_value,
		)
		self.assertEqual(
			[entry["part_number"] for entry in lines], ["ILL-SL-SW-I-30-HO-FR-SM-WH-48", "ACM-200"]
		)
		self.assertEqual(calls[0], ("ilL-Configured-Fixture", "ILL-CF-" + "a" * 64, "display_part_number"))
		manifest, _parts, _errors = assemble_manifest(lines, lambda _: (pdf_bytes(), "source.pdf"))
		self.assertEqual(manifest[0]["part_number"], "ILL-SL-SW-I-30-HO-FR-SM-WH-48")

	def test_configured_kit_line_fills_its_template_submittal_with_the_kit_part_number(self):
		row = dict(idx=1, line_id="K", qty=4, location=None, notes=None, manufacturer_type="ILLUMENATE")
		self.kit_renderer = MagicMock(return_value={"success": True, "file_url": "/private/files/kit.pdf"})
		lines, _warnings = self.gather(
			Record(
				row,
				name="R1",
				line_key="K1",
				product_type="Extrusion Kit",
				kit_template="KIT-A",
				ill_item_code="ILL-KIT-A-WH",
			)
		)
		self.kit_renderer.assert_called_once()
		self.assertEqual(self.kit_renderer.call_args.args, ("KIT-A",))
		self.assertEqual(self.kit_renderer.call_args.kwargs["schedule_line"], "R1")
		self.assertEqual(lines[0]["part_number"], "ILL-KIT-A-WH")
		self.assertEqual(lines[0]["build"], {"doctype": "ilL-Extrusion-Kit-Template", "name": "KIT-A"})
		self.assertEqual(lines[0]["spec_document_url"], "/private/files/kit.pdf")
		self.assertTrue(lines[0]["has_submittal"])


class FullLiterature(unittest.TestCase):
	"""The full submittal adds the template spec sheet of every kind of configured build."""

	BUILDS = (
		("ilL-Configured-Fixture", "CF", "ilL-Fixture-Template", "FIXTURE-T"),
		("ilL-Configured-Tape-Neon", "CTN", "ilL-Tape-Neon-Template", "NEON-T"),
		("ilL-Configured-LED-Sheet", "CS", "ilL-LED-Sheet-Template", "SHEET-T"),
		("ilL-Configured-Group", "GROUP", "ilL-Tape-Neon-Template", "NEON-GROUP-T"),
		("ilL-Extrusion-Kit-Template", "KIT-T", "ilL-Extrusion-Kit-Template", "KIT-T"),
		("ilL-Driver-Template", "DRV-T", "ilL-Driver-Template", "DRV-T"),
		("ilL-Controller-Template", "CTL-T", "ilL-Controller-Template", "CTL-T"),
	)

	def literature(self, spec_sheets, entries, pinned=None):
		def get_value(doctype, name, field, **_kwargs):
			if doctype == "ilL-Configured-Group":
				return {"family": "LED Neon", "template": "NEON-GROUP-T"}
			if field == "spec_sheet":
				return spec_sheets.get((doctype, name))
			if field == "file_url":
				return f"/private/files/{name}.pdf"
			return {"CF": "FIXTURE-T", "CTN": "NEON-T", "CS": "SHEET-T"}.get(name)

		with load_service(ROOT + ".portal.packets", {}) as (module, frappe):
			frappe.db.get_value.side_effect = get_value
			schedule = Record(
				lines=[Record(name=e["schedule_line"], line_id=e["line_id"], idx=1) for e in entries]
			)
			warnings = []
			return module.full_literature(schedule, entries, pinned or {}, warnings), warnings

	@staticmethod
	def entry(number, doctype, name, **values):
		return {
			"line_key": f"K{number}",
			"schedule_line": f"R{number}",
			"line_id": f"F{number}",
			"manufacturer_type": "ILLUMENATE",
			"qty": 1,
			"spec_document_url": f"/private/files/submittal-{number}.pdf",
			"source_kind": "filled_submittal",
			"has_submittal": True,
			"build": {"doctype": doctype, "name": name},
			**values,
		}

	def test_every_configurable_template_adds_its_spec_sheet(self):
		sheets = {(t_doctype, t): f"/files/{t}-sheet.pdf" for _d, _n, t_doctype, t in self.BUILDS}
		entries = [self.entry(i, d, n) for i, (d, n, _t_doctype, _t) in enumerate(self.BUILDS)]
		lines, warnings = self.literature(sheets, entries)
		self.assertEqual(warnings, [])
		literature = [line for line in lines if line["line_key"].endswith(":literature")]
		self.assertEqual(
			[line["spec_document_url"] for line in literature],
			[f"/files/{t}-sheet.pdf" for _d, _n, _t_doctype, t in self.BUILDS],
		)
		self.assertEqual(
			[line["provenance"]["template_type"] for line in literature],
			[t_doctype for _d, _n, t_doctype, _t in self.BUILDS],
		)
		manifest, parts, errors = assemble_manifest(lines, lambda _: (pdf_bytes(), "source.pdf"))
		self.assertEqual(errors, [])
		self.assertEqual(len(parts), 2 * len(self.BUILDS))
		self.assertTrue(all(entry["status"] == "included" for entry in manifest))

	def test_neon_spec_sheet_follows_its_filled_submittal(self):
		entries = [self.entry(1, "ilL-Configured-Tape-Neon", "CTN")]
		lines, _warnings = self.literature(
			{("ilL-Tape-Neon-Template", "NEON-T"): "/files/neon-sheet.pdf"}, entries
		)
		self.assertEqual(
			[line["spec_document_url"] for line in lines],
			["/private/files/submittal-1.pdf", "/files/neon-sheet.pdf"],
		)
		self.assertEqual(lines[1]["source_kind"], "approved_literature")

	def test_template_without_a_spec_sheet_is_noted_for_staff_not_failed(self):
		entries = [self.entry(1, "ilL-Configured-Tape-Neon", "CTN")]
		lines, warnings = self.literature({}, entries)
		self.assertEqual(len(lines), 1)
		self.assertIn("Line F1: NEON-T has no spec sheet", warnings[0])
		self.assertEqual(lines[0]["warnings"], warnings)
		_manifest, _parts, errors = assemble_manifest(lines, lambda _: (pdf_bytes(), "source.pdf"))
		self.assertEqual(errors, [])

	def test_a_line_already_on_its_spec_sheet_does_not_repeat_it(self):
		entries = [self.entry(1, "ilL-Configured-Tape-Neon", "CTN", source_kind="template_spec_sheet")]
		lines, warnings = self.literature({("ilL-Tape-Neon-Template", "NEON-T"): "/files/n.pdf"}, entries)
		self.assertEqual((len(lines), warnings), (1, []))


if __name__ == "__main__":
	unittest.main()


class GeneratedGather(unittest.TestCase):
	"""generated_spec_submittals: each line gets its template's generated spec sheet, filled, or
	falls back by tier (1 filled, 2 unfilled generated sheet, 3 older submittal)."""

	def gather(self, *rows, resolved=None, inspect=None, fill=None, generated=True, pinned=None):
		saved = []
		stubs = {
			ROOT + ".api.spec_submittal": types.ModuleType("spec_submittal"),
			ROOT + ".api.spec_sheet_steps": types.ModuleType("spec_sheet_steps"),
			ROOT + ".api.spec_sheet_fill": types.ModuleType("spec_sheet_fill"),
			ROOT + ".api.exports": types.ModuleType("exports"),
			ROOT + ".portal.build_documents": types.ModuleType("build_documents"),
			ROOT + ".portal.line_documents": types.ModuleType("line_documents"),
		}
		submittal = stubs[ROOT + ".api.spec_submittal"]
		submittal.generate_filled_submittal = MagicMock(
			return_value={
				"success": True,
				"file_url": "/private/files/old.pdf",
				"provenance": {"template": "ILL-SH03-SW", "mapping": "M1"},
			}
		)
		submittal.generate_filled_neon_submittal = MagicMock()
		submittal.generate_filled_sheet_submittal = MagicMock()
		submittal.generate_filled_kit_submittal = MagicMock()
		submittal._get_file_doc_by_url = lambda url: types.SimpleNamespace(get_content=lambda: b"%PDF-sheet")
		resolve = stubs[ROOT + ".api.spec_sheet_steps"].resolve = MagicMock(
			return_value=resolved
			if resolved is not None
			else {
				"template_doctype": "ilL-Fixture-Template",
				"template": "ILL-SH03-SW",
				"build": {"doctype": "ilL-Configured-Fixture", "name": "CF1"},
				"config_hash": "abc123",
				"sheet_url": "/files/sh03.pdf",
				"part_number": "ILL-SH03-SW-20-30K",
				"steps": {"1": "20", "2": "30K"},
				"sources": {"1": "build", "2": "part_number"},
				"text": {"project_name": "P", "fixture_type": "L1", "project_location": "Lobby"},
				"warnings": ["CCT: the part number ILL-SH03-SW-20-30K says 30K, the build says 27K"],
			}
		)
		if isinstance(resolved, Exception):
			resolve.side_effect = resolved
		stubs[ROOT + ".api.spec_sheet_fill"].inspect = MagicMock(
			return_value=inspect
			or {"has_form": True, "steps": {"1": ["20"], "2": ["30K"]}, "sheet_version": "inferred:steps"}
		)
		fill_stub = stubs[ROOT + ".api.spec_sheet_fill"].fill = MagicMock(
			return_value=None
			if isinstance(fill, Exception)
			else fill
			or {
				"pdf": b"%PDF-filled",
				"selected": {"1": "20", "2": "30K"},
				"unmatched": {},
				"missing_steps": [],
				"highlights": 2,
				"highlight_tags": {"1:20": 1, "2:30k": 1},
				"highlight_style": "steps",
				"sheet_version": "inferred:steps",
			}
		)
		if isinstance(fill, Exception):
			fill_stub.side_effect = fill

		def save(name, content, doctype, docname):
			saved.append((name, content, doctype, docname))
			return types.SimpleNamespace(file_url=f"/private/files/{name}")

		stubs[ROOT + ".api.exports"]._save_file_ignore_permissions = save
		stubs[ROOT + ".portal.build_documents"].generate_group = MagicMock()
		stubs[ROOT + ".portal.line_documents"].active = lambda schedule, line: []
		self.stubs = stubs
		with load_service(ROOT + ".portal.packets", stubs) as (module, frappe):
			warnings = []
			frappe.db.get_value.side_effect = lambda doctype, name, field, **kw: (
				"T1"
				if field == "fixture_template"
				else "/private/files/pinned.pdf"
				if doctype == "File"
				else "/files/t1.pdf"
			)
			lines = module.gather(
				Record(name="S1", lines=list(rows)),
				warnings,
				pinned,
				job_name="JOB-1",
				generated=generated,
			)
			self.module = module
			return lines, warnings, saved

	@staticmethod
	def fixture_row(**values):
		return Record(
			dict(idx=1, line_id="L1", qty=2, location="Lobby", notes=None, manufacturer_type="ILLUMENATE"),
			name="R1",
			line_key="K1",
			configured_fixture="CF1",
			**values,
		)

	def test_a_fixture_line_gets_its_filled_generated_sheet(self):
		lines, warnings, saved = self.gather(self.fixture_row())
		entry = lines[0]
		self.assertEqual(entry["source_kind"], "generated_sheet")
		self.assertTrue(entry["has_submittal"])
		self.assertEqual(entry["spec_document_url"], "/private/files/L1 ILL-SH03-SW-20-30K.pdf")
		self.assertEqual(saved[0][1:], (b"%PDF-filled", "ilL-Export-Job", "JOB-1"))
		self.assertEqual(entry["generated_tier"], 1)
		provenance = entry["provenance"]
		self.assertEqual(provenance["template"], "ILL-SH03-SW")
		self.assertEqual(provenance["steps"], {"1": "20", "2": "30K"})
		self.assertEqual(provenance["sources"], {"1": "build", "2": "part_number"})
		self.assertEqual(provenance["highlight_tags"], {"1:20": 1, "2:30k": 1})
		self.assertEqual(
			(provenance["generated_tier"], provenance["config_hash"], provenance["sheet_version"]),
			(1, "abc123", "inferred:steps"),
		)
		self.assertEqual(provenance["part_number"], "ILL-SH03-SW-20-30K")
		self.assertIn("Line L1: CCT: the part number ILL-SH03-SW-20-30K says 30K", entry["warnings"][0])
		self.assertIn(entry["warnings"][0], warnings)
		fill = self.stubs[ROOT + ".api.spec_sheet_fill"].fill
		self.assertEqual(fill.call_args.kwargs["text"]["fixture_type"], "L1")
		self.assertEqual(fill.call_args.kwargs["title"], "L1 · ILL-SH03-SW-20-30K")
		self.stubs[ROOT + ".api.spec_submittal"].generate_filled_submittal.assert_not_called()
		manifest, _parts, errors = assemble_manifest(lines, lambda _: (pdf_bytes(), "sheet.pdf"))
		self.assertEqual(errors, [])
		self.assertEqual(manifest[0]["status"], "included")

	def vendor_line(self, sheet_url):
		return self.gather(
			self.fixture_row(),
			resolved={
				"template_doctype": "ilL-Controller-Template",
				"template": "E16-S-MK3",
				"build": None,
				"sheet_url": sheet_url,
				"part_number": "E16-S MK3",
				"warnings": ["not shown"],
				"vendor": True,
			},
		)

	def test_a_vendor_spec_sheet_goes_in_as_it_is(self):
		lines, warnings, saved = self.vendor_line("/files/advatek.pdf")
		self.assertEqual((saved, warnings), ([], []))
		self.assertEqual(lines[0]["spec_document_url"], "/files/advatek.pdf")
		self.assertEqual((lines[0]["source_kind"], lines[0]["generated_tier"]), ("template_spec_sheet", 2))
		self.assertEqual(lines[0]["build"], {"doctype": "ilL-Controller-Template", "name": "E16-S-MK3"})
		self.stubs[ROOT + ".api.spec_sheet_fill"].fill.assert_not_called()

	def test_a_vendor_product_without_its_pdf_says_so(self):
		lines, _warnings, _saved = self.vendor_line(None)
		self.assertIn("no vendor spec sheet", lines[0]["warnings"][0])

	def test_a_sheet_without_form_fields_falls_back_to_the_old_submittal_with_a_note(self):
		lines, warnings, saved = self.gather(self.fixture_row(), inspect={"has_form": False, "steps": {}})
		self.assertEqual(saved, [])
		self.assertEqual(lines[0]["source_kind"], "filled_submittal")
		self.assertEqual(lines[0]["spec_document_url"], "/private/files/old.pdf")
		self.assertIn("used the older submittal", lines[0]["warnings"][0])
		self.assertIn("has no form fields", lines[0]["warnings"][0])
		self.assertIn(lines[0]["warnings"][0], warnings)
		# Tier 3, kept in the provenance so a retry still counts it.
		self.assertEqual(lines[0]["generated_tier"], 3)
		self.assertEqual(
			lines[0]["provenance"], {"template": "ILL-SH03-SW", "mapping": "M1", "generated_tier": 3}
		)

	def test_a_sheet_that_cannot_be_filled_is_used_unfilled_with_a_note(self):
		lines, warnings, saved = self.gather(self.fixture_row(), fill=ValueError("bad widget"))
		entry = lines[0]
		self.assertEqual(saved, [])
		self.assertEqual(
			(entry["source_kind"], entry["spec_document_url"], entry["generated_tier"]),
			("template_spec_sheet", "/files/sh03.pdf", 2),
		)
		self.assertFalse(entry["filled_required"])
		self.assertEqual(entry["provenance"]["generated_tier"], 2)
		self.assertIn("used the unfilled ILL-SH03-SW spec sheet", entry["warnings"][0])
		self.assertIn("bad widget", entry["warnings"][0])
		self.assertIn(entry["warnings"][0], warnings)
		self.stubs[ROOT + ".api.spec_submittal"].generate_filled_submittal.assert_not_called()
		manifest, _parts, errors = assemble_manifest(lines, lambda _: (pdf_bytes(), "sheet.pdf"))
		self.assertEqual((errors, manifest[0]["status"]), ([], "included"))

	def test_a_template_without_a_spec_sheet_takes_the_older_submittal_with_a_note(self):
		resolved = {
			"template_doctype": "ilL-Fixture-Template",
			"template": "ILL-SH03-SW",
			"build": None,
			"sheet_url": None,
			"part_number": "P",
			"steps": {},
			"text": {},
			"warnings": [],
		}
		lines, _warnings, _saved = self.gather(self.fixture_row(), resolved=resolved)
		self.assertEqual((lines[0]["source_kind"], lines[0]["generated_tier"]), ("filled_submittal", 3))
		self.assertIn("ILL-SH03-SW has no spec sheet; run Generate Spec", lines[0]["warnings"][0])

	def test_selections_that_cannot_be_read_take_the_older_submittal_with_a_note(self):
		lines, _warnings, _saved = self.gather(self.fixture_row(), resolved=RuntimeError("bad rows"))
		self.assertEqual((lines[0]["source_kind"], lines[0]["generated_tier"]), ("filled_submittal", 3))
		self.assertIn("its selections could not be read: bad rows", lines[0]["warnings"][0])

	def test_lines_the_generated_path_does_not_cover_have_no_tier_and_no_note(self):
		# resolve() is None for 206 Lighting templates and other non-ilLumenate sources.
		lines, warnings, _saved = self.gather(self.fixture_row(), resolved=False)
		self.assertEqual(lines[0]["source_kind"], "filled_submittal")
		self.assertNotIn("generated_tier", lines[0])
		self.assertEqual(warnings, [])

	def test_a_retry_reuses_the_pinned_sheet_and_its_tier(self):
		pinned = {
			"K1": {
				"source_file": "FILE-1",
				"source_kind": "generated_sheet",
				"sha256": "abc",
				"provenance": {"template": "ILL-SH03-SW", "generated_tier": 1},
				"warnings": [],
			}
		}
		lines, _warnings, saved = self.gather(self.fixture_row(), pinned=pinned)
		self.assertEqual(saved, [])
		self.stubs[ROOT + ".api.spec_sheet_steps"].resolve.assert_not_called()
		self.assertEqual(
			(lines[0]["spec_document_url"], lines[0]["expected_sha256"], lines[0]["generated_tier"]),
			("/private/files/pinned.pdf", "abc", 1),
		)
		self.assertTrue(lines[0]["has_submittal"])

	def test_tiers_are_counted_and_summarized_for_the_issue_log(self):
		self.gather(self.fixture_row())
		module = self.module
		counts = module.tier_counts(
			[
				{"generated_tier": 1},
				{"generated_tier": 1},
				{"generated_tier": 3},
				{"generated_tier": None},
				{},
			]
		)
		self.assertEqual(counts, {1: 2, 3: 1})
		self.assertEqual(module.tier_summary(counts), "filled generated spec sheet: 2 · older submittal: 1")
		log, count = module._issue_log(
			[], [], ["1 of 3 lines are not on a filled generated spec sheet"], "x: 1"
		)
		self.assertTrue(log.startswith("Spec sheets: x: 1\n\nErrors (1):"))
		self.assertEqual(count, 1)
		self.assertEqual(module._issue_log([], [], [], "")[0], "")

	def test_codes_missing_from_the_sheet_are_noted_for_staff(self):
		fill = {
			"pdf": b"%PDF",
			"selected": {"1": "20"},
			"unmatched": {"10": "", "2": "35K"},
			"missing_steps": ["9"],
			"highlights": 0,
			"highlight_tags": {},
			"highlight_style": "rows",
			"sheet_version": "inferred:rows",
		}
		lines, _warnings, _saved = self.gather(self.fixture_row(), fill=fill)
		notes = " ".join(lines[0]["warnings"])
		self.assertIn("codes not on the spec sheet: step 2 35K, step 10 (blank)", notes)
		self.assertIn("steps not on the spec sheet: 9", notes)
		self.assertIn("predates highlight tags", notes)

	def test_lines_without_a_generated_sheet_keep_todays_path(self):
		other = Record(
			dict(idx=2, line_id="X1", qty=1, location=None, notes=None, manufacturer_type="OTHER"),
			name="R2",
			line_key="K2",
			spec_sheet="/files/other.pdf",
		)
		lines, _warnings, _saved = self.gather(other)
		self.assertEqual(lines[0]["source_kind"], "uploaded_literature")
		self.stubs[ROOT + ".api.spec_sheet_steps"].resolve.assert_not_called()

	def test_the_flag_off_never_resolves_a_generated_sheet(self):
		lines, _warnings, saved = self.gather(self.fixture_row(), generated=False)
		self.assertEqual(lines[0]["source_kind"], "filled_submittal")
		self.assertEqual(saved, [])
		self.stubs[ROOT + ".api.spec_sheet_steps"].resolve.assert_not_called()

	def test_generated_sheets_are_on_unless_the_kill_switch_is_set(self):
		with load_service(ROOT + ".portal.packets", {}) as (module, frappe):
			self.assertTrue(module.generated_enabled())
			for off in (0, "0", "false", False):
				frappe.conf["generated_spec_submittals"] = off
				self.assertFalse(module.generated_enabled(), off)
			frappe.conf["generated_spec_submittals"] = 1
			self.assertTrue(module.generated_enabled())


class PrintContents(unittest.TestCase):
	def test_contents_page_uses_the_print_design_and_names_spec_sheets(self):
		from illumenate_lighting.illumenate_lighting.portal.packet_pages import print_contents_html

		html = print_contents_html(
			[
				{
					"designation": "L1",
					"part_number": "ILL-SH03-SW-20",
					"status": "included",
					"page_start": 3,
					"source_kind": "generated_sheet",
				},
				{"designation": "L2", "part_number": "X", "status": "failed"},
			],
			schedule_title="Main",
			project_title="Seattle Library",
		)
		self.assertIn("Submittal Contents", html)
		self.assertIn("#172e48", html)
		self.assertIn("<td>Spec sheet</td>", html)
		self.assertIn('<td class="num">3</td>', html)
		self.assertIn("&mdash;", html)
		self.assertIn("Seattle Library &middot; Main", html)
