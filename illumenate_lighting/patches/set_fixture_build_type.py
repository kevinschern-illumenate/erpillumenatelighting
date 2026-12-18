"""Every fixture template that exists before Pre-Assembled fixtures is Built In-House
(docs/PRE_ASSEMBLED_LINEAR_FIXTURES_PDR_2026_12.md, WP1).

The column's default fills new rows; this sets any row the migration left empty. Stored
directly: templates are not saved, so nothing is recalculated and nothing syncs.
"""

import frappe

DOCTYPE = "ilL-Fixture-Template"
BUILT_IN_HOUSE = "Built In-House"


def execute():
	if not frappe.db.has_column(DOCTYPE, "build_type"):
		return
	frappe.db.sql(
		"""update `tabilL-Fixture-Template` set build_type = %s
		where build_type is null or build_type = ''""",
		(BUILT_IN_HOUSE,),
	)
