"""Fill gallery sync_targets from publications that already have a Webflow item."""

import frappe

from illumenate_lighting.illumenate_lighting.api import gallery_publication as publication


def execute():
	for row in frappe.get_all(
		publication.STATE,
		filters={"remote_item_id": ["is", "set"]},
		fields=["gallery", "brand", "state", "remote_item_id", "last_error"],
		limit_page_length=0,
	):
		status = {"STAGED": "COMPLETE", "LIVE": "COMPLETE", "RETIRED": "COMPLETE", "FAILED": "FAILED"}
		job = frappe._dict(state=status.get(row.state), last_error=row.last_error)
		publication._record_sync(job, row)
