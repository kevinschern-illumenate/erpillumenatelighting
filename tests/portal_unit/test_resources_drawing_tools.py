"""Implementation plan WP 1.12: the Resources page offers the CAD toolkit to the CAD rollout only."""

import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from test_services import ROOT, load_service

MODULE = "illumenate_lighting.templates.pages.resources"


class DrawingTools(unittest.TestCase):
	def tools(self, enabled, presets=True, user="drafter@dealer.test", roles=("Dealer",)):
		extras = {
			ROOT + ".system_design.cad_access": types.SimpleNamespace(enabled_for=lambda user=None: enabled),
			ROOT + ".portal.site_flags": types.SimpleNamespace(presets_enabled=lambda: presets),
		}
		with load_service(MODULE, extras) as (module, frappe):
			frappe.session.user = user
			frappe.get_roles.return_value = list(roles)
			return module.drawing_tools(), module

	def test_signed_in_users_with_presets_on_may_upload_styles(self):
		self.assertTrue(self.tools(True)[0]["style_upload"])
		self.assertFalse(self.tools(True, presets=False)[0]["style_upload"])
		self.assertFalse(self.tools(True, user="Guest")[0]["style_upload"])
		self.assertIsNone(self.tools(True)[0]["readiness"], "dealers get no readiness banner")

	def test_only_the_cad_rollout_sees_the_section(self):
		self.assertIsNone(self.tools(False)[0])
		tools, module = self.tools(True)
		self.assertTrue(tools["toolkit"]["url"].startswith(module.TOOLKIT_URL))
		self.assertIn("download_cad_catalog", tools["catalog_url"])

	def test_the_newest_committed_bundle_is_offered(self):
		_tools, module = self.tools(True)
		with tempfile.TemporaryDirectory() as folder:
			for name in (
				"ilLumenate-cad-toolkit-0.9.0.zip",
				"ilLumenate-cad-toolkit-0.10.0.zip",
				"other.zip",
			):
				Path(folder, name).write_bytes(b"")
			self.assertEqual(module.toolkit_zip(folder), ("ilLumenate-cad-toolkit-0.10.0.zip", "0.10.0"))
			self.assertIsNone(module.toolkit_zip(Path(folder, "missing")))


class ReadinessBanner(unittest.TestCase):
	"""Staff with the CAD Catalog Readiness report's roles see its counts on the Resources page."""

	def banner(self, roles, cached=None, counts=None, fails=False):
		with load_service(MODULE) as (module, frappe):
			frappe.session.user = "ae@illumenate.test"
			frappe.get_roles.return_value = list(roles)
			frappe.cache().get_value.return_value = cached
			frappe.log_error = MagicMock()

			def build():
				if fails:
					raise RuntimeError("catalog could not be built")
				return counts

			module.readiness_counts = build
			result = module.readiness_banner()
			return result, frappe

	def test_only_the_reports_roles_see_it(self):
		self.assertIsNone(self.banner(["Dealer", "ilL Sales Review"])[0])
		result, frappe = self.banner(["ilL Applications Engineer"], counts={"error": 2, "warning": 5, "info": 1, "families": {"Extrusion Kit": 2}})
		self.assertEqual(result["error"], 2)
		self.assertEqual(result["url"], "/app/query-report/CAD Catalog Readiness")
		_key, value = frappe.cache().set_value.call_args.args
		self.assertEqual(value["families"], {"Extrusion Kit": 2})
		self.assertEqual(frappe.cache().set_value.call_args.kwargs["expires_in_sec"], 600)

	def test_cached_counts_are_reused_and_a_failure_never_breaks_the_page(self):
		result, frappe = self.banner(["System Manager"], cached={"error": 0, "warning": 1, "info": 0, "families": {}})
		self.assertEqual(result["warning"], 1)
		frappe.cache().set_value.assert_not_called()
		result, frappe = self.banner(["System Manager"], fails=True)
		self.assertIsNone(result)
		frappe.log_error.assert_called_once()

	def test_counts_come_from_the_readiness_rows(self):
		rows = [
			{"severity": "error", "family": "Extrusion Kit"},
			{"severity": "error", "family": "LED Neon"},
			{"severity": "error", "family": "Extrusion Kit"},
			{"severity": "warning", "family": "LED Tape"},
			{"severity": "info", "family": "Profile"},
		]
		catalog = types.SimpleNamespace(load_data=lambda staff, user: {}, build_payload=lambda data: {})
		readiness = types.SimpleNamespace(readiness=lambda payload, data, excluded: rows)
		report = types.SimpleNamespace(excluded_templates=lambda: [])
		extras = {
			ROOT + ".system_design.cad_catalog": catalog,
			ROOT + ".system_design.cad_readiness": readiness,
			ROOT + ".system_design": types.SimpleNamespace(cad_catalog=catalog, cad_readiness=readiness),
			ROOT + ".report.cad_catalog_readiness.cad_catalog_readiness": report,
		}
		with load_service(MODULE, extras) as (module, _frappe):
			counts = module.readiness_counts()
		self.assertEqual(counts, {"error": 3, "warning": 1, "info": 1, "families": {"Extrusion Kit": 2, "LED Neon": 1}})


if __name__ == "__main__":
	unittest.main()
