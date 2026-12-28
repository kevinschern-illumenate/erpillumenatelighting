"""Preview Spec Sheet (owner, 2026-12-11): the spec sheet page filled with the template's data,
shown in the browser to check the data before Generate Spec. No n8n run, no PDF, nothing saved.

The browser runs the spec workflow's own code (n8n_workflows/lib: "Get Product Info", then
"(ilL) Format Data to Inject"), so the preview fills the page exactly as a generation does.
This module hands it what those nodes read: the spec sheet data, the Webflow template page and
the two scripts. The page is downloaded here because illumenate.lighting allows no other site to
read its pages from a browser.
"""

from pathlib import Path

import frappe
import requests
from frappe import _

from illumenate_lighting.illumenate_lighting import spec_sheet_data

TEMPLATE_PAGES = "https://illumenate.lighting/spec-sheet-templates/"
# The "(ilL) Fetch Webflow Template" node's product type -> page slug.
PAGE_SLUGS = {
	"Extrusion Kit": "extrusion-kit",
	"Fixture Template": "linear-fixtures",
	"LED Tape": "tape-sheets",
	"COB Tape": "tape-sheets",
	"LED Sheet": "tape-sheets",
	"LED Neon": "neon",
	"Driver": "power-supply",
	"Controller": "controller",
}
LIB = Path(__file__).resolve().parents[2] / "n8n_workflows" / "lib"
SCRIPTS = {"record": "spec_sheet_record.js", "format": "ill_format_data_to_inject.js"}
# The staging origin written in the scripts; tools/build_spec_sync_workflow.py swaps it per site.
STAGING_ORIGIN = "https://stagingillumenate.v.frappe.cloud"
BRAND = "illumenate"


def page_url(product_type):
	"""The ilLumenate spec sheet page for one product type, as the workflow builds it."""
	slug = PAGE_SLUGS.get(product_type) or str(product_type or "").lower().replace(" ", "-")
	return TEMPLATE_PAGES + slug


def scripts(base_url):
	return {
		key: (LIB / name).read_text(encoding="utf-8").replace(STAGING_ORIGIN, base_url)
		for key, name in SCRIPTS.items()
	}


@frappe.whitelist()
def preview_inputs(template_doctype, template_id):
	"""What the preview needs: the spec sheet data, the page HTML, the scripts, and what
	Generate Spec would still refuse the template for."""
	from illumenate_lighting.illumenate_lighting.spec_sheet_check import check
	from illumenate_lighting.illumenate_lighting.vendor_spec import refuse_generation

	template = frappe.get_doc(template_doctype, template_id)
	refuse_generation(template)
	data = spec_sheet_data.get_spec_sheet_data(template_doctype, template_id, check_ready=False)
	brand = (data.get("context") or {}).get("brand")
	if brand != BRAND:
		frappe.throw(
			_("Preview Spec Sheet is for ilLumenate spec sheets only; this template is {0}.").format(brand)
		)
	url = page_url((data.get("context") or {}).get("product_type"))
	try:
		response = requests.get(url, timeout=20)
		response.raise_for_status()
	except requests.RequestException as error:
		frappe.throw(_("The spec sheet page {0} could not be downloaded: {1}").format(url, error))
	missing = check(template)["missing"]
	return {
		"data": data,
		"html": response.text,
		"page_url": url,
		"scripts": scripts(spec_sheet_data._base_url() or frappe.utils.get_url()),
		"missing": missing,
	}
