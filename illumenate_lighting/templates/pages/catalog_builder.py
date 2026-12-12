"""/catalog-builder: retired (Catalog Studio PDR, phase 4). Old links and bookmarks open Catalog Studio.

The redirect keeps the query string, so ``?embed=1`` from an old Command Center link still embeds.
It is a temporary (302) redirect while the old ``api/catalog_builder.py`` endpoints remain, so a
rollback is not undone by browsers that cached a permanent redirect. The Studio page checks sign-in
and the catalog capability itself.
"""

from urllib.parse import urlencode

import frappe

no_cache = 1
TARGET = "/catalog-studio"


def get_context(context):
	params = {
		key: value
		for key, value in (frappe.form_dict or {}).items()
		if isinstance(value, str) and key != "cmd"
	}
	frappe.local.flags.redirect_location = TARGET + ("?" + urlencode(params) if params else "")
	raise frappe.Redirect(302)
