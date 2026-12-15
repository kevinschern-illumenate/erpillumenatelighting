# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""The case study preview on the gallery form: the blocks exactly as the sync would send them."""

import json

import frappe

from illumenate_lighting.illumenate_lighting.api import gallery_case_study
from illumenate_lighting.illumenate_lighting.api.gallery_projection import absolute_url
from illumenate_lighting.illumenate_lighting.api.gallery_readiness import _is_image_type, is_public_file
from illumenate_lighting.illumenate_lighting.portal.staff import require_catalog_reader


@frappe.whitelist(methods=["POST"])
def preview(rows):
	"""{blocks, images, errors, warnings} for the form's (possibly unsaved) case study rows.

	Uses the same builder and checks as the sync, so what the preview draws is what Webflow receives. File
	paths stay site-relative (the browser is already on the ERP site); the sync makes them absolute.
	"""
	require_catalog_reader()
	if isinstance(rows, str):
		rows = json.loads(rows or "[]")
	rows = [row for row in (rows or []) if isinstance(row, dict)]
	built = gallery_case_study.build(rows, lambda url: absolute_url(url, "")) or {"blocks": [], "images": []}
	errors, warnings = gallery_case_study.problems(rows, is_public_file, _is_image_type)
	return {**built, "errors": errors, "warnings": warnings}
