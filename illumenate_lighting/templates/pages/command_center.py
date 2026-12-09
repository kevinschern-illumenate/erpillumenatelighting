"""The Command Center at /command-center (an app route since Dec 2026; it was a Web Page record).

A guest is sent to the login page and comes back here. A signed-in user without a Command Center role
still gets the page: its data calls answer 403 and the page shows "You don't have access yet", as before.
CSS and JS are inlined from illumenate_lighting/command_center (see command_center/assets.py), so the
deploy is the app deploy: no records to sync, and git is the version history.

Which layout: ``?shell=new`` or ``?shell=classic`` for this visit, else ilL-Command-Center-Settings →
"Use the new layout".
"""

import frappe
from frappe.utils import cint

from illumenate_lighting.command_center import assets

no_cache = 1
sitemap = 0

SETTINGS = "ilL-Command-Center-Settings"
LOGIN = "/login?redirect-to=/command-center"


def settings():
	try:
		return frappe.db.get_singles_dict(SETTINGS) or {}
	except Exception:
		return {}


def shell_for(conf, asked):
	if asked in ("new", "classic"):
		return asked
	return "new" if cint(conf.get("new_shell")) else "classic"


def get_context(context):
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = LOGIN
		raise frappe.Redirect
	conf = settings()
	context.update(
		{
			"title": "Command Center",
			"no_cache": 1,
			"sitemap": 0,
			"cc_css": assets.styles(),
			"cc_js": assets.script(),
			"boot": {
				"user": frappe.session.user,
				"shell": shell_for(conf, frappe.form_dict.get("shell")),
				"roles": frappe.get_roles(),
				"brief": bool(cint(conf.get("brief_enabled", 1))),
				"tv_rotate": cint(conf.get("tv_rotate_seconds")) or 20,
				"tv_money": bool(cint(conf.get("tv_show_money"))),
			},
			"csrf_token": frappe.sessions.get_csrf_token(),
		}
	)
	return context
