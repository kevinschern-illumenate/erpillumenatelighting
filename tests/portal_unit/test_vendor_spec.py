"""Outside brands use the vendor's own spec sheet; nothing is generated (owner, 2026-12-28)."""

import io
import json
import sys
import types
import unittest
from unittest.mock import MagicMock

from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject
from test_services import ROOT, Record, load_service

CONTROLLER = "ilL-Controller-Template"


def template(**values):
	row = Record(
		{
			"doctype": CONTROLLER,
			"name": "E16-S-MK3",
			"template_name": "PixLite E16-S Mk3",
			"brand": "Advatek Lighting",
			"product_category": "Controllers",
			"target_brands": [Record(brand="illumenate", enabled=1)],
		}
	)
	row.update(values)
	return row


def vendor_pdf(encrypt=False):
	writer = PdfWriter()
	page = writer.add_blank_page(612, 792)
	# What InDesign writes: open on page 1.
	writer._root_object[NameObject("/OpenAction")] = ArrayObject(
		[page.indirect_reference, NameObject("/Fit")]
	)
	writer._root_object[NameObject("/AA")] = DictionaryObject()
	if encrypt:
		writer.encrypt(user_password="", owner_password="owner", algorithm="RC4-128")
	out = io.BytesIO()
	writer.write(out)
	return out.getvalue()


class Base(unittest.TestCase):
	service = ".vendor_spec"

	def setUp(self):
		context = load_service(ROOT + self.service)
		self.module, self.frappe = context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)
		throw = self.frappe.throw
		self.frappe.throw = lambda message, exc=ValueError, title=None: throw(message, exc)

	def stub(self, name, **attributes):
		module = types.ModuleType(f"{ROOT}.{name}")
		for key, value in attributes.items():
			setattr(module, key, value)
		sys.modules[module.__name__] = module
		package = sys.modules[ROOT]
		missing = object()
		old = getattr(package, name, missing)
		setattr(package, name, module)
		self.addCleanup(lambda: delattr(package, name) if old is missing else setattr(package, name, old))
		return module


class Rule(Base):
	def test_only_an_outside_brand_uses_the_vendors_sheet(self):
		for ours in (None, "", "ilLumenate Lighting", "206 Lighting", " illumenate lighting "):
			self.assertIsNone(self.module.vendor_brand({"brand": ours}), ours)
		self.assertEqual(self.module.vendor_brand({"brand": "Advatek Lighting"}), "Advatek Lighting")

	def test_a_sheet_we_generated_is_not_a_vendor_sheet(self):
		ours = "/files/ilLumenate%20Lighting_E16_Spec%20Sheet_AB12CD.pdf"
		theirs = "/files/Advatek Lighting_E16_Spec Sheet_AB12CD.pdf"
		self.assertFalse(self.module.has_vendor_sheet({"spec_sheet": ours}))
		self.assertTrue(self.module.has_vendor_sheet({"spec_sheet": ours, "spec_sheet_pending": theirs}))

	def test_nothing_is_read_before_the_field_is_migrated(self):
		self.frappe.get_meta.return_value.has_field.return_value = False
		self.assertFalse(self.module.uses_vendor_spec(CONTROLLER, "X"))
		self.assertFalse(self.module.uses_vendor_spec("ilL-Fixture-Template", "X"))
		self.frappe.db.get_value.assert_not_called()

	def test_the_form_field_links_to_erpnexts_brand_list(self):
		path = "illumenate_lighting/illumenate_lighting/doctype/ill_controller_template/ill_controller_template.json"
		with open(path) as handle:
			doctype = json.load(handle)
		field = next(row for row in doctype["fields"] if row["fieldname"] == "brand")
		self.assertEqual((field["fieldtype"], field["options"]), ("Link", "Brand"))
		self.assertIn("brand", doctype["field_order"])


class Upload(Base):
	def run_upload(self, content, row=None, attached_to="E16-S-MK3"):
		self.stub("template_link", require_template_access=MagicMock())
		self.stub(
			"spec_sheet_data",
			_brand=MagicMock(return_value="illumenate"),
			spec_sheet_naming=lambda template, brand: {
				"spec_sheet_file_name": f"{brand}_{template.template_name}_Spec Sheet_AB12CD.pdf"
			},
		)
		self.job = self.stub(
			"spec_sheet_job", PENDING="spec_sheet_pending", register_generated=MagicMock(return_value=True)
		)
		self.upload = MagicMock(attached_to_doctype=CONTROLLER, attached_to_name=attached_to)
		self.upload.get_content.return_value = content
		self.stored = MagicMock(file_url="/files/new.pdf")
		row = row or template()

		def get_doc(first, name=None):
			if isinstance(first, dict):
				self.saved = first
				return self.stored
			return self.upload if first == "File" else row

		self.saved = None
		self.frappe.get_doc = MagicMock(side_effect=get_doc)
		return self.module.use_uploaded_pdf(CONTROLLER, "E16-S-MK3", "FILE-1")

	def test_the_pdf_waits_for_approval_under_the_vendors_name(self):
		result = self.run_upload(vendor_pdf())
		self.assertEqual(result, {"file_url": "/files/new.pdf", "pending": True})
		self.assertEqual(self.saved["file_name"], "Advatek Lighting_PixLite E16-S Mk3_Spec Sheet_AB12CD.pdf")
		self.assertEqual(
			(self.saved["is_private"], self.saved["attached_to_field"]), (0, "spec_sheet_pending")
		)
		root = PdfReader(io.BytesIO(self.saved["content"])).trailer["/Root"]
		self.assertNotIn("/OpenAction", root)
		self.assertNotIn("/AA", root)
		self.job.register_generated.assert_called_once_with(CONTROLLER, "E16-S-MK3", "/files/new.pdf")
		self.upload.delete.assert_called_once()

	def test_a_locked_or_broken_pdf_is_refused_and_removed(self):
		for content in (vendor_pdf(encrypt=True), b"not a pdf"):
			with self.assertRaisesRegex(ValueError, "cannot be used"):
				self.run_upload(content)
			self.assertIsNone(self.saved)
			self.upload.delete.assert_called_once()
			self.job.register_generated.assert_not_called()

	def test_our_own_brand_and_another_records_file_are_refused(self):
		with self.assertRaisesRegex(ValueError, "Set an outside Brand"):
			self.run_upload(vendor_pdf(), row=template(brand=None))
		with self.assertRaisesRegex(PermissionError, "was not uploaded to"):
			self.run_upload(vendor_pdf(), attached_to="OTHER")
		self.upload.delete.assert_not_called()


class Check(Base):
	service = ".spec_sheet_check"

	def test_an_outside_brand_needs_only_the_vendors_pdf(self):
		self.module.webflow_site = lambda brand: None
		missing = self.module.check(template())["missing"]
		self.assertEqual(missing, ["Vendor Spec Sheet (Spec Sheet > Upload Vendor Spec)"])
		ready = template(spec_sheet_pending="/files/Advatek Lighting_E16_Spec Sheet_AB12CD.pdf")
		self.assertEqual(self.module.check(ready)["missing"], [])


class Generate(Base):
	service = ".spec_sheet_job"

	def test_generate_is_refused(self):
		self.stub("template_link", require_template_access=MagicMock())
		self.frappe.get_doc = MagicMock(return_value=template())
		self.frappe.conf = Record()  # no webflow_sync_scope: every type is on
		self.frappe.enqueue = MagicMock()
		with self.assertRaisesRegex(ValueError, "Advatek Lighting product"):
			self.module.generate_spec_sheet(CONTROLLER, "E16-S-MK3")
		self.frappe.enqueue.assert_not_called()


if __name__ == "__main__":
	unittest.main()
