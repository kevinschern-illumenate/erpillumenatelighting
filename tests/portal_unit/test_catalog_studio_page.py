"""The /catalog-studio page: login, catalog access, boot options, assets and route."""

import ast
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_catalog_builder import catalog_service

REPO = Path(__file__).resolve().parents[2]
PAGE = "illumenate_lighting.templates.pages.catalog_studio"
API = "/api/method/illumenate_lighting.illumenate_lighting.catalog_studio.api."


class CatalogStudioPage(unittest.TestCase):
	def test_guest_redirects_to_login_with_return_path(self):
		with catalog_service(PAGE, user="Guest") as (page, frappe):
			frappe.local.request = SimpleNamespace(path="/catalog-studio", query_string=b"")
			with self.assertRaises(frappe.Redirect):
				page.get_context({})
			self.assertEqual(frappe.local.flags.redirect_location, "/login?redirect-to=/catalog-studio")
			frappe.sessions.get_csrf_token.assert_not_called()

	def test_non_catalog_users_are_refused_even_embedded(self):
		for access in ({"roles": ["Dealer"]}, {"roles": []}, {"enabled": 0}, {"user_type": "Website User"}):
			for embed in ("", "1"):
				with (
					self.subTest(access=access, embed=embed),
					catalog_service(PAGE, **access) as (page, frappe),
				):
					frappe.form_dict["embed"] = embed
					with self.assertRaises(PermissionError):
						page.get_context({})
					frappe.sessions.get_csrf_token.assert_not_called()

	def test_staff_get_uncached_boot_options_and_versioned_assets(self):
		cases = (
			({}, False),
			({"roles": ["System Manager"]}, True),
			({"user": "Administrator", "roles": []}, True),
		)
		for access, manager in cases:
			with self.subTest(access=access), catalog_service(PAGE, **access) as (page, frappe):
				self.assertEqual(
					page.BUNDLE, REPO / "illumenate_lighting/public/catalog_studio/catalog-studio.js"
				)
				with tempfile.TemporaryDirectory() as directory:
					bundle = Path(directory) / "bundle.js"
					bundle.write_text("// test bundle", encoding="utf-8")
					with patch.object(page, "BUNDLE", bundle):
						context = page.get_context({})
						self.assertEqual(context["asset_version"], int(bundle.stat().st_mtime))
				self.assertEqual((page.no_cache, context["no_cache"]), (1, 1))
				self.assertEqual(
					context["assets"], "/assets/illumenate_lighting/catalog_studio/catalog-studio"
				)
				self.assertIs(context["embedded"], False)
				self.assertEqual(
					context["mount_options"],
					{
						"csrfToken": "test-csrf",
						"apiBase": API,
						"user": frappe.session.user,
						"manager": manager,
					},
				)

	def test_embed_flag(self):
		for value, expected in (("1", True), ("true", True), ("0", False), ("", False)):
			with self.subTest(embed=value), catalog_service(PAGE) as (page, frappe):
				frappe.form_dict["embed"] = value
				context = page.get_context({})
				self.assertIs(context["embedded"], expected)
				self.assertEqual(context["mount_options"].get("embedded", False), expected)

	def test_template_mounts_the_bundle_and_marks_embedded_pages(self):
		import jinja2

		source = (REPO / "illumenate_lighting/templates/pages/catalog_studio.html").read_text(
			encoding="utf-8"
		)
		template = jinja2.Environment(autoescape=True).from_string(source)
		options = {"assets": "/a", "asset_version": 7, "mount_options": {"csrfToken": "</script><script>x()"}}
		html = template.render(embedded=False, **options)
		self.assertIn('<body class="studio-page">', html)
		self.assertIn("/a.js?v=7", html)
		self.assertIn('IllCatalogStudio.mount("catalog-studio-root"', html)
		self.assertIn('<script type="module" src="/a.js?v=7">', html)
		self.assertNotIn("</script><script>x()", html)
		self.assertIn('<body class="studio-page embedded">', template.render(embedded=True, **options))

	def test_route_and_committed_bundle(self):
		hooks = ast.parse((REPO / "illumenate_lighting/hooks.py").read_text(encoding="utf-8"))
		rules = next(
			ast.literal_eval(node.value)
			for node in hooks.body
			if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "website_route_rules"
		)
		self.assertIn({"from_route": "/catalog-studio", "to_route": "catalog_studio"}, rules)
		bundle = REPO / "illumenate_lighting/public/catalog_studio/catalog-studio.js"
		self.assertTrue(bundle.exists(), "build tools/catalog_studio_ui and commit the bundle")
		entry = bundle.read_text(encoding="utf-8")
		self.assertIn("IllCatalogStudio", entry)
		# The entry loads the Studio from a hashed main chunk; dialogs load later (speed PDR SD5).
		main = re.search(r"catalog-studio-main-[\w-]+\.js", entry)
		self.assertTrue(main, "the entry imports the main chunk")
		size = bundle.stat().st_size + (bundle.parent / main.group(0)).stat().st_size
		self.assertLess(size, 380_000, "PDR 7.7 bundle budget (tablet PDR TD5)")
		for chunk in bundle.parent.glob("catalog-studio-*.js"):
			# Chunks never import the entry, which the page loads with ?v=: React would load twice.
			self.assertNotIn('"./catalog-studio.js"', chunk.read_text(encoding="utf-8"), chunk.name)
