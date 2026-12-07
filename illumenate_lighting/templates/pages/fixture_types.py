# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Fixture type library page (/portal/fixture-types).

Dealers keep reusable other-manufacturer fixture types (``ilL-Fixture-Type``) for their company;
ilLumenate staff also publish Global types. The page script reads and writes them through
``illumenate_lighting.illumenate_lighting.portal.fixture_types``; this controller only signs the
user in and hands the script its choices.
"""

import frappe
from frappe import _

from illumenate_lighting.illumenate_lighting.portal.page_scripts import script_version
from illumenate_lighting.illumenate_lighting.portal.web_guard import require_login

no_cache = 1


def get_context(context):
	require_login()
	from illumenate_lighting.illumenate_lighting.doctype.ill_project.ill_project import _is_internal_user
	from illumenate_lighting.illumenate_lighting.system_design.dealer_data import VOLTAGES, dimming_choices

	context.no_cache = 1
	context.title = _("Fixture type library")
	context.is_staff = bool(_is_internal_user(frappe.session.user))
	context.voltages = list(VOLTAGES)
	context.dimming_protocols = dimming_choices()
	context.fixture_types_js_version = script_version("fixture_types")
	return context
