"""Command Center app page (/command-center): login redirect, layout switch, inlined assets, route."""

import re
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from test_services import Record, load_service

from illumenate_lighting.command_center import assets

REPO = Path(__file__).resolve().parents[2]
PAGE = "illumenate_lighting.templates.pages.command_center"
Redirect = type("Redirect", (Exception,), {})


@contextmanager
def page_for(user="jay@example.com", conf=None, shell=None):
	with load_service(PAGE, {"illumenate_lighting.command_center.assets": assets}) as (page, frappe):
		frappe.Redirect = Redirect
		frappe.local.flags = Record()
		frappe.session.user = user
		frappe.form_dict = Record(shell=shell) if shell else Record()
		frappe.sessions = SimpleNamespace(get_csrf_token=MagicMock(return_value="csrf-1"))
		frappe.db.get_singles_dict.return_value = {} if conf is None else conf
		with patch.object(page, "frappe", frappe):
			yield page, frappe


class CommandCenterPage(unittest.TestCase):
	def test_guest_is_sent_to_login_and_back(self):
		with page_for(user="Guest") as (page, frappe), self.assertRaises(Redirect):
			page.get_context(Record())
		self.assertEqual(frappe.local.flags.redirect_location, "/login?redirect-to=/command-center")

	def test_signed_in_user_gets_the_page_with_csrf_and_boot(self):
		with page_for() as (page, _):
			ctx = page.get_context(Record())
		self.assertEqual((ctx["no_cache"], ctx["sitemap"]), (1, 0))
		self.assertEqual(ctx["csrf_token"], "csrf-1")
		self.assertEqual(ctx["boot"]["user"], "jay@example.com")
		self.assertEqual(ctx["boot"]["shell"], "classic")
		self.assertTrue(ctx["boot"]["brief"])
		self.assertEqual(ctx["boot"]["tv_rotate"], 20)
		self.assertIn("ilLumenate Command Center", ctx["cc_js"])
		self.assertIn("--sp-1", ctx["cc_css"])  # tokens first
		self.assertIn("#cc .cc-top", ctx["cc_css"])

	def test_layout_follows_settings_and_the_url_wins(self):
		with page_for(conf={"new_shell": 1}) as (page, _):
			self.assertEqual(page.get_context(Record())["boot"]["shell"], "new")
		with page_for(conf={"new_shell": 1}, shell="classic") as (page, _):
			self.assertEqual(page.get_context(Record())["boot"]["shell"], "classic")
		with page_for(conf={}, shell="new") as (page, _):
			self.assertEqual(page.get_context(Record())["boot"]["shell"], "new")
		with page_for(conf={}, shell="<script>") as (page, _):
			self.assertEqual(page.get_context(Record())["boot"]["shell"], "classic")

	def test_settings_not_migrated_yet_still_renders(self):
		with page_for() as (page, frappe):
			frappe.db.get_singles_dict.side_effect = Exception("no table")
			self.assertEqual(page.get_context(Record())["boot"]["shell"], "classic")


class CommandCenterAssets(unittest.TestCase):
	def test_parts_join_into_one_closure(self):
		parts = assets.js_parts()
		self.assertEqual(parts[0].name, "00-header.js")
		self.assertEqual(parts[-1].name, "99-init.js")
		js = assets.script()
		self.assertTrue(js.lstrip().startswith("/* ilLumenate Command Center"))
		self.assertIn("(function () {", parts[0].read_text(encoding="utf-8"))
		self.assertTrue(js.rstrip().endswith("})();"))
		self.assertNotIn("</script", js.lower())

	def test_every_part_has_a_numbered_name(self):
		for p in assets.js_parts():
			self.assertRegex(p.name, r"^\d\d-[a-z0-9-]+\.js$")

	def test_inline_guard(self):
		with (
			patch.object(assets, "_cache", {}),
			patch("pathlib.Path.read_text", return_value="x='</SCRIPT>'"),
		):
			with self.assertRaises(ValueError):
				assets.script()

	def test_no_third_party_font_request(self):
		css = assets.styles()
		self.assertNotIn("fonts.googleapis.com", css)
		self.assertIn("/assets/illumenate_lighting/fonts/inter/InterVariable.woff2", css)
		self.assertTrue((REPO / "illumenate_lighting/public/fonts/inter/InterVariable.woff2").exists())


class CommandCenterTemplate(unittest.TestCase):
	def test_template_is_noindex_and_inlines_everything(self):
		html = (REPO / "illumenate_lighting/templates/pages/command_center.html").read_text(encoding="utf-8")
		self.assertIn('<meta name="robots" content="noindex', html)
		self.assertIn("{{ cc_js | safe }}", html)
		self.assertIn("{{ cc_css | safe }}", html)
		for el in ("ccmain", "ccnav", "ccq", "ccrefresh", "ccadd", "ccmodal", "ccsheet2", "cctoast"):
			self.assertRegex(html, rf'id="{el}"')
		self.assertEqual(len(re.findall(r"<script", html)), 2)

	def test_route_rule_is_registered(self):
		hooks = (REPO / "illumenate_lighting/hooks.py").read_text(encoding="utf-8")
		self.assertIn('{"from_route": "/command-center", "to_route": "command_center"}', hooks)

	def test_settings_doctype_is_in_the_workbench_settings(self):
		gateway = (REPO / "illumenate_lighting/command_center/ss/cc_gateway.py").read_text(encoding="utf-8")
		self.assertIn('"ilL-Command-Center-Settings"', gateway)


if __name__ == "__main__":
	unittest.main()
