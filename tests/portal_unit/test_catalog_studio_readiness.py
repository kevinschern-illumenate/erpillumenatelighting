"""Catalog Studio readiness worklist: each report's rows in one shape, the records the Studio can open,
and the cached, permission-checked endpoints (docs/CATALOG_STUDIO_READINESS_WORKLIST_PLAN.md).

Pure tests for the shaping; the endpoints run against the Frappe test double (not Bench tests).
"""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from test_catalog_studio_engine import api

from illumenate_lighting.illumenate_lighting.catalog_studio import readiness

T = "ilL-Fixture-Template"
K = "ilL-Extrusion-Kit-Template"
P = "ilL-Webflow-Product"


def labels(known):
	"""A field_label double: {(doctype, field): label}."""
	return lambda doctype, field: known.get((doctype, field))


class Shaping(unittest.TestCase):
	def test_sources_are_listed_in_order_with_the_slow_ones_off(self):
		rows = readiness.sources()
		self.assertEqual(
			[row["key"] for row in rows],
			["cad", "submittal", "designer", "products", "spec_sheet", "listing"],
		)
		self.assertEqual([row["key"] for row in rows if not row["default"]], ["spec_sheet", "listing"])
		self.assertEqual(set(readiness.LOADERS), set(readiness.SOURCE_KEYS))
		rows[0]["label"] = "changed"
		self.assertEqual(readiness.sources()[0]["label"], "AutoCAD")

	def test_cad_rows_keep_the_report_row(self):
		rows = readiness.cad_rows(
			[
				{
					"doctype": K,
					"template": "KIT-1",
					"family": "Extrusion Kit",
					"severity": "error",
					"field": "allowed_options",
					"problem": "AutoCAD cannot build this kit",
					"fix": "Fill in the maps",
				},
				{"doctype": "Item", "template": None, "severity": "info", "problem": "nameless"},
			]
		)
		self.assertEqual(
			rows,
			[
				{
					"source": "cad",
					"severity": "error",
					"doctype": K,
					"name": "KIT-1",
					"label": "KIT-1",
					"family": "Extrusion Kit",
					"field": "allowed_options",
					"problem": "AutoCAD cannot build this kit",
					"fix": "Fill in the maps",
				}
			],
		)

	def test_submittal_rows_list_missing_fields_and_notes_of_incomplete_templates(self):
		generic = "Submittals come from Generate Spec and the configured spec sheet"
		rows = readiness.submittal_rows(
			[
				{
					"kind": "Fixture",
					"doctype": T,
					"name": "OK",
					"status": "ready",
					"missing": [],
					"notes": [],
				},
				{
					"kind": "Fixture",
					"doctype": T,
					"name": "CA01",
					"label": "Channel A",
					"status": "incomplete",
					"missing": ["spec_sheet", "odd_field"],
					"notes": ["spec_sheet is attached but no File record matches it: /files/a.pdf", generic],
				},
			],
			generic,
		)
		self.assertEqual(
			[(row["severity"], row["field"], row["problem"]) for row in rows],
			[
				("error", "spec_sheet", "No spec sheet PDF, or no File record for it"),
				("error", "odd_field", "odd_field is missing"),
				("info", None, "spec_sheet is attached but no File record matches it: /files/a.pdf"),
			],
		)
		self.assertEqual({row["label"] for row in rows}, {"Channel A"})
		self.assertEqual({row["family"] for row in rows}, {"Fixture"})

	def test_designer_rows_list_each_field_of_incomplete_specs(self):
		rows = readiness.designer_rows(
			[
				{
					"product_type": "Tape",
					"doctype": "ilL-Spec-LED Tape",
					"name": "T1",
					"label": "Tape 1",
					"status": "incomplete",
					"missing": ["input_voltage", "channels"],
					"notes": ["24 V"],
				},
				{
					"product_type": "Controller",
					"doctype": "ilL-Spec-Controller",
					"name": "S",
					"status": "not modelled",
					"missing": [],
					"notes": ["Sensor"],
				},
				{
					"product_type": "Driver",
					"doctype": "ilL-Spec-Driver",
					"name": "D",
					"status": "ready",
					"missing": [],
					"notes": [],
				},
			]
		)
		self.assertEqual(
			[(row["name"], row["severity"], row["field"]) for row in rows],
			[("T1", "error", "input_voltage"), ("T1", "error", "channels"), ("T1", "info", None)],
		)
		self.assertEqual(rows[0]["family"], "Tape")

	def test_product_rows_take_red_and_amber_cells_of_active_products(self):
		cell = lambda status, message, field=None, doctype=P, name="P1": {  # noqa: E731
			"status": status,
			"message": message,
			"field": field,
			"doctype": doctype,
			"name": name,
		}
		rows = readiness.product_rows(
			[
				{
					"product": "P1",
					"product_name": "Channel A",
					"product_type": "Fixture Template",
					"is_active": True,
					"cells": {
						"identity": cell("ok", "Complete"),
						"images": cell("fail", "Add the main product image", "hero_image", T, "CA01"),
						"docs": cell("warn", "No documents", "documents"),
						"publication": cell("warn", "Not requested"),
						"spec_sheet": cell("na", "No family template"),
						"webflow_sync": cell("warn", "Never Synced", "sync_status", P, None),
					},
				},
				{
					"product": "OLD",
					"is_active": False,
					"cells": {"identity": cell("fail", "Missing", "product_name")},
				},
			]
		)
		self.assertEqual(
			[(row["doctype"], row["name"], row["severity"], row["field"], row["label"]) for row in rows],
			[
				(T, "CA01", "error", "hero_image", "CA01"),
				(P, "P1", "warning", "documents", "Channel A"),
				(P, "P1", "warning", None, "Channel A"),
				(P, "P1", "warning", "sync_status", "Channel A"),
			],
		)
		self.assertEqual(rows[0]["problem"], "Images: Add the main product image")
		self.assertEqual(rows[0]["family"], "Fixture Template")

	def test_spec_sheet_and_listing_name_the_same_gap_alike(self):
		sheet = readiness.spec_sheet_rows(
			T,
			"CA01",
			"Channel A",
			{
				"missing": [
					"Hero Image",
					"Target Brand (one enabled row)",
					"Part No. Configurator step 2: Option Type",
				],
				"warnings": ["Certification UL has no Badge Image (its badge is skipped)"],
			},
		)
		listing = readiness.listing_rows(
			"CA01",
			"Channel A",
			{
				"fill_in": ["Webflow Product link", "Hero Image", "Target Brand"],
				"from_product": ["Hero Image (check)", "Sublabel"],
				"calculated": ["Specifications (needs Allowed Options)"],
				"optional": ["Spec Gallery"],
			},
		)
		self.assertEqual(
			[(row["severity"], row["field"], row["problem"]) for row in sheet],
			[
				("error", "hero_image", "Hero Image is missing"),
				("error", "target_brands", "No enabled Target Brand"),
				("error", "part_no_configurator", "Part No. Configurator step 2: Option Type"),
				("warning", "certifications", "Certification UL has no Badge Image (its badge is skipped)"),
			],
		)
		self.assertEqual(
			[(row["severity"], row["field"], row["problem"]) for row in listing],
			[
				("warning", "webflow_product", "Not linked to a Webflow Product"),
				("warning", "hero_image", "Hero Image is missing"),
				("warning", "target_brands", "No enabled Target Brand"),
				("info", "hero_image", "Hero Image is on the Webflow Product but not the template"),
				("info", "sublabel", "Sublabel is on the Webflow Product but not the template"),
				("info", "specifications", "Not calculated yet: Specifications (needs Allowed Options)"),
			],
		)
		self.assertTrue(listing[3]["fix"].startswith("Check it, then copy"))
		self.assertTrue(listing[4]["fix"].startswith("Copy it"))
		self.assertEqual({row["family"] for row in sheet + listing}, {"Linear Fixture"})

	def test_field_for(self):
		self.assertEqual(readiness.field_for("Kit Components row 2: Description")[0], "kit_components")
		self.assertEqual(
			readiness.field_for("Dimensions (or width and height) on Default Profile Spec P1")[0],
			"default_profile_spec",
		)
		self.assertEqual(readiness.field_for("Something new"), (None, "Something new"))


class Finish(unittest.TestCase):
	def test_access_focus_repeats_and_order(self):
		gap = readiness.gap
		rows = [
			gap("cad", "info", T, "CA01", "No side bend", field="minimum_side_bend_diameter_mm"),
			gap("cad", "error", T, "CA01", "No combination", field="allowed_tape_offerings"),
			gap("cad", "error", T, "CA01", "No combination", field="allowed_tape_offerings"),
			gap("cad", "warning", T, "CA01", "No tape width", field="tape_width_mm (tape spec)"),
			gap("cad", "error", "ilL-Spec-Profile", "GONE", "Not in the catalog", field="is_active"),
			gap("products", "warning", "ilL-Product-Publication", "PUB-1", "Publication: READY"),
			gap("cad", "error", T, "CA02", "Unknown field", field="no_such_field"),
		]
		out = readiness.finish(
			rows,
			{T: {"CA01", "CA02"}, "ilL-Spec-Profile": set()},
			labels(
				{
					(T, "allowed_tape_offerings"): "Allowed Tape Offerings",
					(T, "minimum_side_bend_diameter_mm"): "Side Bend Diameter",
				}
			),
		)
		self.assertEqual(
			[(row["severity"], row["name"], row["access"], row["focus"], row["field_label"]) for row in out],
			[
				("error", "CA01", "studio", "allowed_tape_offerings", "Allowed Tape Offerings"),
				("error", "CA02", "studio", None, "no_such_field"),
				("error", "GONE", "missing", None, "is_active"),
				("warning", "CA01", "studio", None, "tape_width_mm (tape spec)"),
				("warning", "PUB-1", "desk", None, ""),
				("info", "CA01", "studio", "minimum_side_bend_diameter_mm", "Side Bend Diameter"),
			],
		)
		self.assertEqual([row["openable"] for row in out], [True, True, False, True, False, True])

	def test_gap_cleans_its_values(self):
		self.assertIsNone(readiness.gap("cad", "error", T, "", "x"))
		self.assertIsNone(readiness.gap("cad", "error", None, "A", "x"))
		row = readiness.gap("cad", "loud", T, 12, None, field="")
		self.assertEqual(
			(row["severity"], row["name"], row["field"], row["problem"]), ("info", "12", None, "")
		)


class Report(unittest.TestCase):
	def endpoint(self, **access):
		return api(**access)

	def prepare(self, frappe, cached=None):
		frappe.cache().get_value.return_value = cached
		frappe.cache().set_value.reset_mock()
		frappe.log_error = MagicMock()
		frappe.get_list = MagicMock(side_effect=lambda doctype, **kwargs: ["CA01"] if doctype == T else [])
		doc_meta = MagicMock()
		doc_meta.get_field.side_effect = lambda field: (
			SimpleNamespace(label="Hero Image") if field == "hero_image" else None
		)
		frappe.get_meta = MagicMock(return_value=doc_meta)

	def test_endpoints_need_catalog_access_and_are_gets(self):
		with self.endpoint(roles=["Dealer"]) as (service, _frappe):
			for method, args in (("readiness_sources", ()), ("readiness", ("cad",))):
				with self.subTest(method=method), self.assertRaises(PermissionError):
					getattr(service, method)(*args)
			self.assertEqual(service.readiness.whitelist_options, {"methods": ["GET"]})
			self.assertEqual(service.readiness_sources.whitelist_options, {"methods": ["GET"]})

	def test_unknown_report_is_refused(self):
		with self.endpoint() as (service, frappe):
			self.prepare(frappe)
			with self.assertRaisesRegex(ValueError, "Unknown readiness report"):
				service.readiness("payroll")

	def test_rows_are_marked_cached_per_user_and_refresh_reads_again(self):
		rows = [
			readiness.gap("cad", "error", T, "CA01", "Hero Image is missing", field="hero_image"),
			readiness.gap("cad", "error", T, "GONE", "x"),
			readiness.gap("cad", "info", "ilL-Product-Publication", "PUB-1", "y"),
		]
		loader = MagicMock(return_value=rows)
		with (
			self.endpoint() as (service, frappe),
			patch.dict(readiness.LOADERS, {"cad": loader}),
			patch.object(service.meta, "authorable_doctypes", return_value=[T, "Item"]),
		):
			self.prepare(frappe)
			result = service.readiness("cad")
			self.assertIsNone(result["error"])
			self.assertFalse(result["cached"])
			self.assertEqual(
				[(row["name"], row["access"], row["focus"], row["field_label"]) for row in result["rows"]],
				[
					("CA01", "studio", "hero_image", "Hero Image"),
					("GONE", "missing", None, ""),
					("PUB-1", "desk", None, ""),
				],
			)
			key, stored = frappe.cache().set_value.call_args.args
			self.assertEqual(key, "ill_catalog_studio_readiness:cad:publisher@example.com")
			self.assertEqual(frappe.cache().set_value.call_args.kwargs, {"expires_in_sec": 120})
			self.assertNotIn("cached", stored)
			frappe.get_list.assert_called_once()
			self.assertEqual(frappe.get_list.call_args.kwargs["filters"], [["name", "in", ["CA01", "GONE"]]])
			self.assertEqual(loader.call_count, 1)

			self.prepare(frappe, cached=stored)
			again = service.readiness("cad")
			self.assertTrue(again["cached"])
			self.assertEqual(again["rows"], result["rows"])
			self.assertEqual(loader.call_count, 1)

			fresh = service.readiness("cad", refresh="1")
			self.assertFalse(fresh["cached"])
			self.assertEqual(loader.call_count, 2)

	def test_unreadable_doctypes_open_in_the_desk(self):
		rows = [readiness.gap("cad", "error", T, "CA01", "x")]
		with (
			self.endpoint() as (service, frappe),
			patch.dict(readiness.LOADERS, {"cad": MagicMock(return_value=rows)}),
			patch.object(service.meta, "authorable_doctypes", return_value=[T]),
		):
			self.prepare(frappe)
			frappe.has_permission = MagicMock(return_value=False)
			result = service.readiness("cad")
			self.assertEqual(result["rows"][0]["access"], "desk")
			frappe.get_list.assert_not_called()

	def test_a_failing_report_returns_its_error_and_is_not_cached(self):
		with (
			self.endpoint() as (service, frappe),
			patch.dict(readiness.LOADERS, {"products": MagicMock(side_effect=RuntimeError("timeout"))}),
		):
			self.prepare(frappe)
			result = service.readiness("products")
			self.assertEqual(result["rows"], [])
			self.assertEqual(result["error"], "This report could not be read: timeout")
			frappe.log_error.assert_called_once()
			frappe.cache().set_value.assert_not_called()


if __name__ == "__main__":
	unittest.main()
