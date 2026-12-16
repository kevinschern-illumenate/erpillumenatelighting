"""Driver Template documents work for both configured and fixture-selected supply lines."""

import io
import json
import sys
import types
import unittest
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, FloatObject, NameObject, TextStringObject
from test_driver_configuration import DRIVER_AXES, _axis, driver_module
from test_packets import pdf_bytes
from test_services import ROOT, Record, load_service

from illumenate_lighting.illumenate_lighting.portal.packet_manifest import assemble_manifest


def form_pdf(fields):
	"""A real fillable master, so field values and per-document flattening are exercised."""
	writer = PdfWriter()
	page = writer.add_blank_page(width=612, height=792)
	font = writer._add_object(
		DictionaryObject(
			{
				NameObject("/Type"): NameObject("/Font"),
				NameObject("/Subtype"): NameObject("/Type1"),
				NameObject("/BaseFont"): NameObject("/Helvetica"),
			}
		)
	)
	resources = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/Helv"): font})})
	widgets = ArrayObject()
	for index, field in enumerate(fields):
		widget = DictionaryObject(
			{
				NameObject("/Type"): NameObject("/Annot"),
				NameObject("/Subtype"): NameObject("/Widget"),
				NameObject("/FT"): NameObject("/Tx"),
				NameObject("/T"): TextStringObject(field),
				NameObject("/V"): TextStringObject(""),
				NameObject("/DA"): TextStringObject("/Helv 12 Tf 0 g"),
				NameObject("/Rect"): ArrayObject(
					[FloatObject(n) for n in (20, 740 - index * 30, 590, 765 - index * 30)]
				),
			}
		)
		widgets.append(writer._add_object(widget))
	page[NameObject("/Annots")] = widgets
	page[NameObject("/Resources")] = resources
	writer._root_object[NameObject("/AcroForm")] = writer._add_object(
		DictionaryObject(
			{
				NameObject("/Fields"): widgets,
				NameObject("/DR"): resources,
				NameObject("/DA"): TextStringObject("/Helv 12 Tf 0 g"),
			}
		)
	)
	stream = io.BytesIO()
	writer.write(stream)
	return stream.getvalue()


class DriverSubmittal(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		# The real configurator, for the saved-variant remap the submittal path calls.
		deps = {
			ROOT + ".doctype.ill_controller_template.ill_controller_template": types.SimpleNamespace(
				CONTROLLER_VARIANT_AXES={}
			),
			ROOT + ".doctype.ill_driver_template.ill_driver_template": types.SimpleNamespace(
				DRIVER_VARIANT_AXES=DRIVER_AXES, _normalise_axis_value=_axis
			),
		}
		with load_service(ROOT + ".api.driver_controller_configurator", deps) as (configurator, _):
			cls.configurator = configurator

	def setUp(self):
		self.variant = Record(
			name="row100",
			parent="DRV",
			driver_spec="SPEC-100",
			item=None,
			wattage=100,
			voltage_output="24V",
			is_active=1,
			is_default=0,
		)
		self.template = Record(
			doctype="ilL-Driver-Template",
			name="DRV",
			spec_submittal_template="/files/master.pdf",
			spec_sheet="/files/driver-sheet.pdf",
			variants=[Record(name="row60", driver_spec="SPEC-60", is_active=1, is_default=1), self.variant],
		)
		self.line = Record(
			name="PS-ROW",
			line_key="PS-KEY",
			line_id="L1",
			idx=2,
			qty=4,
			location="Lobby",
			notes=None,
			manufacturer_type="ACCESSORY",
			accessory_item="ITEM-100",
			power_supply_for_line="FIXTURE-KEY",
			parent="S",
			parenttype="ilL-Project-Fixture-Schedule",
		)
		self.schedule = Record(name="S", lines=[self.line], ill_project="P")
		self.project = Record(project_name="Project Alpha", location="Building A")
		self.mappings = [
			{
				"pdf_field_name": "watts",
				"source_doctype": "ilL-Spec-Driver",
				"source_field": "max_wattage",
				"suffix": " W",
			},
			{"pdf_field_name": "project", "source_doctype": "ilL-Project", "source_field": "project_name"},
			{
				"pdf_field_name": "fixture",
				"source_doctype": "ilL-Child-Fixture-Schedule-Line",
				"source_field": "line_id",
			},
			{
				"pdf_field_name": "location",
				"source_doctype": "ilL-Child-Fixture-Schedule-Line",
				"source_field": "location",
			},
			{
				"pdf_field_name": "part",
				"source_doctype": "ilL-Driver-Template",
				"source_field": "name",
				"webflow_field": "part_number",
			},
		]
		self.master = form_pdf([row["pdf_field_name"] for row in self.mappings])
		self.saved_content = {}
		self.saved = MagicMock(side_effect=self.save_file)
		self.records = {
			("ilL-Driver-Template", "DRV"): self.template,
			("ilL-Spec-Driver", "SPEC-100"): Record(name="SPEC-100", item="ITEM-100", max_wattage=100),
			("ilL-Spec-Driver", "SPEC-60"): Record(name="SPEC-60", item="ITEM-60", max_wattage=60),
			("ilL-Child-Fixture-Schedule-Line", "PS-ROW"): self.line,
			("ilL-Project-Fixture-Schedule", "S"): self.schedule,
			("ilL-Project", "P"): self.project,
		}
		self.candidates = [self.variant]
		self.controller_variant = Record(
			name="ctl-row",
			parent="CTL",
			controller_spec="CTL-ITEM",
			item="CTL-ITEM",
			variant_code="4Z",
			is_active=1,
			is_default=1,
			channels=4,
		)
		self.records[("ilL-Controller-Template", "CTL")] = Record(
			doctype="ilL-Controller-Template",
			name="CTL",
			spec_submittal_template="/files/master.pdf",
			spec_sheet="/files/controller-sheet.pdf",
			variants=[self.controller_variant],
		)
		self.records[("ilL-Spec-Controller", "CTL-ITEM")] = Record(name="CTL-ITEM", item="CTL-ITEM")
		self.controller_mappings = [
			{
				"pdf_field_name": "watts",
				"source_doctype": "ilL-Child-Controller-Template-Variant",
				"source_field": "channels",
				"suffix": " zones",
			},
			{
				"pdf_field_name": "fixture",
				"source_doctype": "ilL-Child-Fixture-Schedule-Line",
				"source_field": "line_id",
			},
		]

	def save_file(self, filename, content, doctype, name, **kwargs):
		url = f"/private/files/{filename}"
		self.saved_content[url] = content
		return Record(name="GENERATED", file_url=url)

	def get_all(self, doctype, **kwargs):
		if doctype == "ilL-Spec-Driver":
			return ["SPEC-100"] if kwargs["filters"]["item"] == "ITEM-100" else []
		if doctype == "ilL-Child-Driver-Template-Variant":
			filters = kwargs["filters"]
			return [
				row
				for row in self.candidates
				if (
					row.driver_spec in filters["driver_spec"][1]
					if "driver_spec" in filters
					else row.get("item") == filters["item"]
				)
				and (not filters.get("parent") or row.parent == filters["parent"])
			]
		if doctype == "ilL-Driver-Submittal-Mapping":
			return self.mappings
		if doctype == "ilL-Spec-Controller":
			return ["CTL-ITEM"] if kwargs["filters"]["item"] == "CTL-ITEM" else []
		if doctype == "ilL-Child-Controller-Template-Variant":
			filters = kwargs["filters"]
			row = self.controller_variant
			if "controller_spec" in filters:
				return [row] if row.controller_spec in filters["controller_spec"][1] else []
			return [row] if row.item == filters.get("item") else []
		if doctype == "ilL-Controller-Submittal-Mapping":
			return self.controller_mappings
		return []

	def get_value(self, doctype, name, field, **kwargs):
		if doctype == "ilL-Item-Literature":
			return None
		if doctype == "File":
			return None
		if doctype == "ilL-Configured-Fixture":
			return "LINEAR-PART"
		record = self.records.get((doctype, name))
		return record.get(field) if record else None

	def modules(self):
		return {
			ROOT + ".api.exports": types.SimpleNamespace(_save_file_ignore_permissions=self.saved),
			ROOT + ".portal.access": types.SimpleNamespace(can_read_schedule=MagicMock(return_value=True)),
			ROOT + ".api.driver_controller_configurator": self.configurator,
		}

	def configure(self, pdf, frappe):
		frappe.get_doc.side_effect = lambda doctype, name: self.records[(doctype, name)]
		frappe.get_all.side_effect = self.get_all
		frappe.db.exists.side_effect = lambda doctype, name: (doctype, name) in self.records
		frappe.db.get_value.side_effect = self.get_value
		frappe.log_error = MagicMock()
		pdf._get_linked_webflow_product = MagicMock(return_value=None)
		pdf._get_file_doc_by_url = MagicMock(
			return_value=Record(name="MASTER", get_content=lambda: self.master)
		)

	def gather(self, *lines):
		with (
			driver_module() as (helpers, _),
			load_service(
				ROOT + ".api.spec_submittal",
				{**self.modules(), ROOT + ".portal.driver_configuration": helpers},
			) as (pdf, frappe),
		):
			self.configure(pdf, frappe)
			pdf.generate_filled_submittal = MagicMock(
				return_value={"success": True, "file_url": "/files/fixture.pdf"}
			)
			with load_service(
				ROOT + ".portal.packets",
				{
					ROOT + ".api.spec_submittal": pdf,
					ROOT + ".portal.driver_configuration": helpers,
					ROOT + ".portal.build_documents": types.SimpleNamespace(generate_group=MagicMock()),
					ROOT + ".portal.line_documents": types.SimpleNamespace(active=lambda *args: []),
				},
			) as (packets, packet_frappe):
				packet_frappe.db.get_value.side_effect = self.get_value
				warnings = []
				entries = packets.gather(Record(name="S", lines=list(lines or [self.line])), warnings)
				return entries, warnings

	def test_included_and_standalone_supplies_fill_the_exact_variant_with_schedule_values(self):
		for standalone in (False, True):
			with self.subTest(standalone=standalone):
				if standalone:
					self.line.update(
						driver_template="DRV",
						variant_selections=json.dumps(
							{
								"product_category": "Driver",
								"variant_name": "row100",
								"part_number": "SPEC-100",
							}
						),
					)
				entries, warnings = self.gather()
				self.assertEqual(entries[0]["source_kind"], "filled_submittal", warnings)
				self.assertEqual(entries[0]["build"], {"doctype": "ilL-Driver-Template", "name": "DRV"})
				reader = PdfReader(io.BytesIO(self.saved_content[entries[0]["spec_document_url"]]))
				text = reader.pages[0].extract_text()
				for value in ("100 W", "Project Alpha", "L1", "Lobby", "SPEC-100"):
					self.assertIn(value, text)
				self.assertNotIn("60 W", text)
				self.assertFalse(reader.get_fields(), "Generated driver form fields must be flattened")
				self.assertEqual(entries[0]["provenance"]["build"]["item"], "ITEM-100")

	def test_fixture_and_its_included_supply_both_reach_the_packet_manifest(self):
		fixture = Record(
			self.line,
			name="FIXTURE-ROW",
			line_key="FIXTURE-KEY",
			idx=1,
			manufacturer_type="ILLUMENATE",
			configured_fixture="CF",
			accessory_item=None,
		)
		entries, warnings = self.gather(fixture, self.line)
		manifest, parts, errors = assemble_manifest(
			entries, lambda url: (self.saved_content.get(url) or pdf_bytes(), "product.pdf")
		)
		self.assertEqual(errors, [], warnings)
		self.assertEqual([entry["status"] for entry in manifest], ["included", "included"])
		self.assertEqual(len(parts), 2)
		self.assertEqual([entry["quantity"] for entry in manifest], [4, 4])

	@contextmanager
	def packet_service(self):
		"""packets.generate wired to the real submittal renderer; yields (packets, rendered HTML pages)."""
		self.schedule.update(doctype="ilL-Project-Fixture-Schedule", modified="revision")
		self.records[("ilL-Export-Job", "JOB")] = Record(name="JOB")
		self.template["set"] = self.template.__setitem__
		stubs = self.modules()
		exports = stubs[ROOT + ".api.exports"]
		exports._check_schedule_access = lambda name: (True, None)
		exports._update_export_job_status = MagicMock()
		exports._get_schedule_data = MagicMock(return_value={})
		exports._generate_pdf_content = MagicMock(return_value="<html>Schedule</html>")
		pages = []

		def get_pdf(html):
			pages.append(html)
			return pdf_bytes()

		stubs.update(
			{
				ROOT + ".portal.quotes": types.SimpleNamespace(_snapshot=lambda schedule: {}),
				ROOT + ".portal.packet_jobs": types.SimpleNamespace(
					InterruptedPacket=type("InterruptedPacket", (Exception,), {}),
					checkpoint=MagicMock(),
					lock_running=MagicMock(),
				),
				ROOT + ".portal.build_documents": types.SimpleNamespace(generate_group=MagicMock()),
				ROOT + ".portal.line_documents": types.SimpleNamespace(active=lambda *args: []),
				"frappe.utils.pdf": types.SimpleNamespace(get_pdf=get_pdf),
			}
		)

		def source_file(url, *args):
			content = self.saved_content.get(url)
			if content is None:
				content = self.master if url == "/files/master.pdf" else pdf_bytes(text="DRIVER-SHEET")
			return Record(
				name="SOURCE",
				file_name="source.pdf",
				is_private=0,
				get_content=lambda: content,
				is_downloadable=lambda: True,
			)

		with (
			driver_module() as (helpers, _),
			load_service(
				ROOT + ".api.spec_submittal", {**stubs, ROOT + ".portal.driver_configuration": helpers}
			) as (pdf, frappe),
		):
			self.configure(pdf, frappe)
			pdf._get_file_doc_by_url = source_file
			frappe.get_traceback = MagicMock(return_value="traceback")
			# These tests cover the older submittal path: generated spec sheets are on by default,
			# so turn them off with the kill switch (the generated test turns them back on).
			frappe.conf["generated_spec_submittals"] = 0
			with load_service(
				ROOT + ".portal.packets",
				{
					**stubs,
					ROOT + ".api.spec_submittal": pdf,
					ROOT + ".portal.driver_configuration": helpers,
				},
			) as (packets, _):
				# Both services share one Frappe request and its packet-job flag in production.
				packets.frappe = frappe
				yield packets, pages

	def test_standard_and_full_packet_requests_both_include_driver_documents(self):
		with self.packet_service() as (packets, _pages):
			for standalone in (False, True):
				if standalone:
					self.line.update(
						driver_template="DRV",
						variant_selections=json.dumps(
							{
								"product_category": "Driver",
								"variant_name": "row100",
								"part_number": "SPEC-100",
							}
						),
					)
				for export_type in ("SPEC_SUBMITTAL", "SPEC_SUBMITTAL_FULL"):
					with self.subTest(standalone=standalone, export_type=export_type):
						result = packets.generate("S", export_type, include_cover=False, job_name="JOB")
						self.assertTrue(result["success"], result)
						self.assertEqual(result["status"], "COMPLETE")
						self.assertTrue(all(entry["status"] == "included" for entry in result["manifest"]))
						self.assertEqual(len(result["manifest"]), 2 if export_type.endswith("FULL") else 1)
						reader = PdfReader(io.BytesIO(self.saved_content[result["file_url"]]))
						text = "\n".join(page.extract_text() for page in reader.pages)
						self.assertIn("100 W", text)
						if export_type.endswith("FULL"):
							self.assertIn("DRIVER-SHEET", text)

	def test_generated_packets_open_with_the_schedule_print_and_skip_cover_and_extras(self):
		steps = types.ModuleType("spec_sheet_steps")
		steps.resolve = MagicMock(return_value=None)
		with self.packet_service() as (packets, pages):
			exports = sys.modules[ROOT + ".api.exports"]
			exports.print_schedule_pdf = MagicMock(return_value=pdf_bytes(text="PRINT-SCHEDULE"))
			packets.frappe.conf["generated_spec_submittals"] = 1
			with patch.dict(sys.modules, {ROOT + ".api.spec_sheet_steps": steps}):
				for export_type in ("SPEC_SUBMITTAL", "SPEC_SUBMITTAL_FULL"):
					with self.subTest(export_type=export_type):
						result = packets.generate("S", export_type, include_cover=True, job_name="JOB")
						self.assertTrue(result["success"], result)
						# Full is the same packet as Standard (owner, 2026-11-23).
						self.assertEqual(len(result["manifest"]), 1)
						reader = PdfReader(io.BytesIO(self.saved_content[result["file_url"]]))
						self.assertIn("PRINT-SCHEDULE", reader.pages[0].extract_text())
						self.assertIn("100 W", "\n".join(page.extract_text() for page in reader.pages))
						self.assertIn("Submittal Contents", pages[-1])
			exports.print_schedule_pdf.assert_called_with(self.schedule, priced=False)
			self.assertNotIn("<html>Schedule</html>", pages)

	def test_a_line_on_the_older_submittal_keeps_a_generated_packet_for_staff_review(self):
		steps = types.ModuleType("spec_sheet_steps")
		steps.resolve = MagicMock(
			return_value={
				"template_doctype": "ilL-Driver-Template",
				"template": "DRV",
				"build": None,
				"sheet_url": None,
				"part_number": "SPEC-100",
				"steps": {},
				"sources": {},
				"text": {},
				"warnings": [],
			}
		)
		job_values = {}

		def set_value(doctype, name, field, value=None, **kwargs):
			if doctype == "ilL-Export-Job":
				job_values.update(field if isinstance(field, dict) else {field: value})

		with self.packet_service() as (packets, _pages):
			exports = sys.modules[ROOT + ".api.exports"]
			exports.print_schedule_pdf = MagicMock(return_value=pdf_bytes(text="PRINT-SCHEDULE"))
			packets.frappe.conf["generated_spec_submittals"] = 1
			packets.frappe.db.set_value = MagicMock(side_effect=set_value)
			with patch.dict(sys.modules, {ROOT + ".api.spec_sheet_steps": steps}):
				result = packets.generate("S", "SPEC_SUBMITTAL", include_cover=False, job_name="JOB")
		self.assertTrue(result["success"], result)
		# The supply still reaches the packet on its older submittal, but staff must review it.
		self.assertEqual(result["status"], "INCOMPLETE")
		self.assertEqual([entry["status"] for entry in result["manifest"]], ["included"])
		self.assertEqual(result["manifest"][0]["provenance"]["generated_tier"], 3)
		log = job_values["issue_log"]
		self.assertTrue(log.startswith("Spec sheets: older submittal: 1"), log)
		self.assertIn("1 of 1 lines are not on a filled generated spec sheet (older submittal: 1)", log)
		self.assertIn("DRV has no spec sheet; run Generate Spec on the template", log)
		self.assertEqual(job_values["issue_count"], 1)

	def test_a_merge_that_runs_out_of_memory_fails_the_packet_with_its_reason(self):
		# 2026-12-16: a 59 MB packet killed the worker during the merge and the job only said
		# "Worker interrupted". The merge now runs in its own process from files on disk.
		import glob
		import os
		import tempfile

		from illumenate_lighting.illumenate_lighting.portal import packet_merge

		seen = {}

		def killed(paths, out_path, **kwargs):
			seen["paths"] = list(paths)
			seen["exist"] = all(os.path.exists(path) for path in paths)
			raise packet_merge.MergeError("Merging the packet's documents ran out of memory (3 documents, 59 MB)")

		before = set(glob.glob(os.path.join(tempfile.gettempdir(), "ill-packet-*")))
		with self.packet_service() as (packets, _pages):
			exports = sys.modules[ROOT + ".api.exports"]
			with patch.object(packet_merge, "merge_in_child", side_effect=killed):
				result = packets.generate("S", "SPEC_SUBMITTAL", include_cover=False, job_name="JOB")
		self.assertFalse(result["success"])
		self.assertIn("ran out of memory", result["message"])
		exports._update_export_job_status.assert_called_with(
			"JOB", "FAILED", error_log="Merging the packet's documents ran out of memory (3 documents, 59 MB)"
		)
		# Schedule, contents and the line's document were files on disk, and are removed afterwards.
		self.assertEqual(len(seen["paths"]), 3)
		self.assertTrue(seen["exist"])
		self.assertFalse(any(os.path.exists(path) for path in seen["paths"]))
		self.assertEqual(set(glob.glob(os.path.join(tempfile.gettempdir(), "ill-packet-*"))), before)

	def test_standard_submittal_always_exports_and_logs_omissions_for_staff(self):
		missing = Record(
			name="OTHER-ROW",
			line_key="OTHER-KEY",
			line_id="X9",
			idx=3,
			qty=1,
			location=None,
			notes=None,
			manufacturer_type="OTHER",
			spec_sheet=None,
			fixture_model_number="ACME-1",
		)
		self.schedule["lines"] = [self.line, missing]
		job_values = {}

		def set_value(doctype, name, field, value=None, **kwargs):
			if doctype == "ilL-Export-Job":
				job_values.update(field if isinstance(field, dict) else {field: value})

		with self.packet_service() as (packets, pages):
			packets.frappe.db.set_value = MagicMock(side_effect=set_value)
			result = packets.generate("S", "SPEC_SUBMITTAL", include_cover=False, job_name="JOB")
			self.assertTrue(result["success"], result)
			self.assertEqual(result["status"], "INCOMPLETE")
			self.assertTrue(result["file_url"].endswith("Spec_Submittal_JOB.pdf"))
			self.assertEqual([entry["status"] for entry in result["manifest"]], ["included", "failed"])
			# The customer's pages name the missing type but never why it is missing.
			contents = pages[-1]
			self.assertIn("X9", contents)
			self.assertNotIn("missing", contents.lower())
			self.assertNotIn("omission", contents.lower())
			self.assertIn("Required source document is missing", job_values["issue_log"])
			self.assertEqual(job_values["issue_count"], 1)

			# The full submittal follows the same rule and adds the supply's spec sheet.
			full = packets.generate("S", "SPEC_SUBMITTAL_FULL", include_cover=False, job_name="JOB")
			self.assertTrue(full["success"], full)
			self.assertEqual(full["status"], "INCOMPLETE")
			self.assertEqual(
				[entry["status"] for entry in full["manifest"]], ["included", "failed", "included"]
			)
			self.assertIn("Required source document is missing", job_values["issue_log"])

	def test_both_supply_paths_use_the_template_spec_sheet_when_no_mappings_exist(self):
		self.mappings = []
		self.template["spec_submittal_template"] = None
		for standalone in (False, True):
			with self.subTest(standalone=standalone):
				if standalone:
					self.line.update(
						driver_template="DRV",
						variant_selections=json.dumps(
							{
								"product_category": "Driver",
								"variant_name": "row100",
								"part_number": "SPEC-100",
							}
						),
					)
				entries, warnings = self.gather()
				self.assertEqual(entries[0]["spec_document_url"], "/files/driver-sheet.pdf")
				self.assertEqual(entries[0]["source_kind"], "template_spec_sheet")
				self.assertIn("No field mappings", warnings[-1])
				self.assertEqual(entries[0]["warnings"], [warnings[-1]])
				_manifest, parts, errors = assemble_manifest(entries, lambda url: (pdf_bytes(), "sheet.pdf"))
				self.assertFalse(errors)
				self.assertEqual(len(parts), 1)
		self.saved.assert_not_called()

	def test_wrong_pdf_field_mapping_uses_template_sheet_and_keeps_the_reason(self):
		self.mappings = [
			{"pdf_field_name": "missing", "source_doctype": "ilL-Spec-Driver", "source_field": "max_wattage"}
		]
		entries, warnings = self.gather()
		self.assertEqual(entries[0]["source_kind"], "template_spec_sheet")
		self.assertIn("none of the 1 mapped field(s) exist", warnings[-1])
		self.saved.assert_not_called()

	def test_missing_and_wrong_saved_variants_never_fall_back_to_the_default_supply(self):
		for variant in ("deleted-row", "row60"):
			with self.subTest(variant=variant):
				self.line.update(
					driver_template="DRV",
					variant_selections=json.dumps(
						{
							"product_category": "Driver",
							"variant_name": variant,
						}
					),
				)
				entries, warnings = self.gather()
				self.assertEqual(entries[0]["source_kind"], "template_spec_sheet", warnings)
		self.saved.assert_not_called()

	def saved_line(self, variant, spec, selections):
		self.line.update(
			driver_template="DRV",
			variant_selections=json.dumps(
				{
					"product_category": "Driver",
					"variant_name": variant,
					"spec_name": spec,
					"selections": selections,
				}
			),
		)

	def test_a_line_on_a_re_entered_variant_row_fills_the_row_on_its_saved_spec(self):
		"""PS-UNIV, 2026-12-08: rows deleted and added again got new names; lines kept the old ones."""
		self.variant.update(input_protocol="ELV")
		self.template.variants.append(Record(self.variant, name="row100-triac", input_protocol="TRIAC"))
		self.saved_line(
			"deleted-row", "SPEC-100", {"wattage": "100", "voltage_output": "24V", "input_protocol": "ELV"}
		)
		remap = self.configurator.current_driver_variant_name
		self.assertEqual(remap(self.template.variants, json.loads(self.line.variant_selections)), "row100")
		entries, warnings = self.gather()
		self.assertEqual(entries[0]["source_kind"], "filled_submittal", warnings)
		self.saved.assert_called_once()

	def test_saved_variants_are_remapped_only_onto_one_product_on_the_saved_spec(self):
		remap = self.configurator.current_driver_variant_name
		triac = Record(self.variant, name="row100-triac", input_protocol="TRIAC")
		self.variant.update(input_protocol="ELV")
		rows = [*self.template.variants, triac]
		saved = {"variant_name": "deleted-row", "spec_name": "SPEC-100"}
		cases = [
			# A row that still exists is never replaced.
			({"variant_name": "row60", "spec_name": "SPEC-100"}, rows, "row60"),
			# Without a saved spec nothing identifies the product.
			({"variant_name": "deleted-row", "selections": {"wattage": "100"}}, rows, "deleted-row"),
			({**saved, "selections": {"wattage": 100.0, "input_protocol": "TRIAC"}}, rows, "row100-triac"),
			# Rows on the spec that order the same thing are interchangeable.
			({**saved, "selections": {"input_protocol": "DALI"}}, rows, "row100"),
			({**saved, "selections": {}}, rows, "row100"),
			# Rows that differ in what they order stay ambiguous; inactive rows never match.
			({**saved, "selections": {}}, [self.variant, Record(triac, variant_code="X")], "deleted-row"),
			({**saved, "selections": {}}, [Record(self.variant, is_active=0)], "deleted-row"),
		]
		for config, variants, expected in cases:
			with self.subTest(config=config, rows=[row.name for row in variants]):
				self.assertEqual(remap(variants, config), expected)

	def test_a_gone_row_whose_spec_has_no_row_or_another_item_stays_unavailable(self):
		for spec in ("SPEC-OLD", "SPEC-60"):
			with self.subTest(spec=spec):
				self.saved_line("deleted-row", spec, {"wattage": "60"})
				entries, warnings = self.gather()
				self.assertEqual(entries[0]["source_kind"], "template_spec_sheet", warnings)
		self.saved.assert_not_called()

	def test_ambiguous_item_associations_report_a_failure_instead_of_choosing_a_supply(self):
		self.candidates.append(Record(self.variant, name="another-row", parent="OTHER-DRV"))
		entries, warnings = self.gather()
		self.assertIn("matches multiple template variants", warnings[0])
		_manifest, _parts, errors = assemble_manifest(entries, lambda url: (pdf_bytes(), "sheet.pdf"))
		self.assertIn("Required source document is missing", errors[0])
		self.saved.assert_not_called()

	def test_retired_rows_on_the_items_spec_do_not_make_it_ambiguous(self):
		"""PS-UNIV keeps its per-protocol rows inactive on the one spec each wattage uses."""
		self.candidates.append(Record(self.variant, name="retired-elv", is_active=0))
		entries, warnings = self.gather()
		self.assertEqual(entries[0]["source_kind"], "filled_submittal", warnings)
		self.saved.assert_called_once()
		self.candidates.append(Record(self.variant, name="another-active-row"))
		self.saved.reset_mock()
		entries, warnings = self.gather()
		self.assertIn("matches multiple template variants", warnings[0])
		self.saved.assert_not_called()

	def test_ordinary_accessory_still_uses_approved_item_literature(self):
		self.line["accessory_item"] = "BRACKET"
		get_value = self.get_value
		self.get_value = lambda doctype, name, field, **kwargs: (
			Record(document="BRACKET-FILE", no_document_required=0, sha256=None)
			if doctype == "ilL-Item-Literature"
			else "/files/bracket.pdf"
			if doctype == "File"
			else get_value(doctype, name, field, **kwargs)
		)
		entries, _warnings = self.gather()
		self.assertEqual(entries[0]["source_kind"], "approved_item_literature")
		self.assertEqual(entries[0]["spec_document_url"], "/files/bracket.pdf")
		self.saved.assert_not_called()

	def test_supply_is_found_through_the_variants_own_item_link(self):
		# The driver spec carries no Item, but the template variant names the scheduled Item.
		get_all = self.get_all
		self.get_all = lambda doctype, **kwargs: (
			[] if doctype == "ilL-Spec-Driver" else get_all(doctype, **kwargs)
		)
		self.variant["item"] = "ITEM-100"
		entries, warnings = self.gather()
		self.assertEqual(entries[0]["build"], {"doctype": "ilL-Driver-Template", "name": "DRV"}, warnings)
		self.assertEqual(entries[0]["source_kind"], "filled_submittal", warnings)

	def test_controller_line_fills_its_template_submittal(self):
		self.line.update(
			accessory_item="CTL-ITEM",
			power_supply_for_line=None,
			variant_selections=json.dumps({"template": "CTL", "variant_code": "4Z", "item_code": "CTL-ITEM"}),
		)
		self.master = form_pdf(["watts", "fixture"])
		entries, warnings = self.gather()
		self.assertEqual(entries[0]["build"], {"doctype": "ilL-Controller-Template", "name": "CTL"}, warnings)
		self.assertEqual(entries[0]["source_kind"], "filled_submittal", warnings)
		text = (
			PdfReader(io.BytesIO(self.saved_content[entries[0]["spec_document_url"]])).pages[0].extract_text()
		)
		self.assertIn("4 zones", text)
		self.assertIn("L1", text)

	def test_controller_without_mappings_uses_its_spec_sheet(self):
		self.line.update(accessory_item="CTL-ITEM", power_supply_for_line=None)
		self.controller_mappings = []
		entries, warnings = self.gather()
		self.assertEqual(entries[0]["spec_document_url"], "/files/controller-sheet.pdf")
		self.assertEqual(entries[0]["source_kind"], "template_spec_sheet")
		self.assertIn("controller submittal could not be generated", warnings[-1])

	def test_full_packet_reads_a_spec_sheet_saved_as_this_sites_link(self):
		self.template["spec_sheet"] = "https://erp.example.com/files/driver-sheet.pdf"
		with self.packet_service() as (packets, _pages):
			result = packets.generate("S", "SPEC_SUBMITTAL_FULL", include_cover=False, job_name="JOB")
		self.assertTrue(result["success"], result)
		self.assertEqual([entry["status"] for entry in result["manifest"]], ["included", "included"])
		self.assertEqual(
			result["manifest"][1]["source_url"], "https://erp.example.com/files/driver-sheet.pdf"
		)

	def test_schedule_access_is_checked_before_driver_documents_are_resolved(self):
		stubs = self.modules()
		stubs[ROOT + ".portal.access"].can_read_schedule.return_value = False
		with load_service(ROOT + ".api.spec_submittal", stubs) as (pdf, frappe):
			self.configure(pdf, frappe)
			with self.assertRaisesRegex(PermissionError, "Schedule access denied"):
				pdf.generate_filled_driver_line_submittal("DRV", schedule_line=self.line.name)
			frappe.get_all.assert_not_called()
		self.saved.assert_not_called()


if __name__ == "__main__":
	unittest.main()
