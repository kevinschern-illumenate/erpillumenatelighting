# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Turn each gallery's old Case Study rich text into case study rows: a standalone Text element for the text and
a standalone Image element for each picture in it, in order.

The Case Study field was replaced by the case study table. The old text stays in its database column
(nothing is deleted); a gallery that already has blocks is left alone, so a rerun changes nothing.
"""

import frappe

from illumenate_lighting.illumenate_lighting.api.gallery_case_study import from_legacy_html

GALLERY = "ilL-Webflow-Gallery"
BLOCK = "ilL-Child-Gallery-Case-Study-Block"


def execute():
	if not frappe.db.exists("DocType", GALLERY):
		return
	frappe.reload_doc("illumenate_lighting", "doctype", "ill_child_gallery_case_study_block")
	frappe.reload_doc("illumenate_lighting", "doctype", "ill_webflow_gallery")
	if not frappe.db.has_column(GALLERY, "case_study"):
		return
	for row in frappe.db.sql(
		"select name, case_study from `tabilL-Webflow-Gallery` where ifnull(case_study, '') != ''",
		as_dict=True,
	):
		if frappe.db.exists(BLOCK, {"parent": row.name, "parenttype": GALLERY}):
			continue
		for index, block in enumerate(from_legacy_html(row.case_study), start=1):
			frappe.get_doc(
				{
					"doctype": BLOCK,
					"parent": row.name,
					"parenttype": GALLERY,
					"parentfield": "case_study_blocks",
					"idx": index,
					**block,
				}
			).db_insert()
