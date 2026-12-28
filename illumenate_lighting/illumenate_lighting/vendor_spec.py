"""Products of an outside brand use the vendor's own spec sheet (owner, 2026-12-28).

A template's Brand (ERPNext's Brand list) says who makes the product. Blank or one of our own
brands: the spec sheet is generated, as before. Any other brand is one we only resell and may not
put our branding on, so nothing is generated: staff upload the vendor's PDF, which then takes the
same path as a generated sheet (Spec Sheet (Pending Approval), then ``publish_spec_sheet``), so the
stable link, the Webflow Product and the portal follow it.

Brand is not Target Brand: that one is the website the product is listed on, and stays ours.
"""

import frappe
from frappe import _

# The template types that have the Brand field.
DOCTYPES = ("ilL-Controller-Template",)
OUR_BRANDS = frozenset(("illumenate", "illumenate lighting", "206 lighting"))
# How the generated sheets' files start (spec_sheet_data.spec_sheet_file_name).
OUR_FILE_PREFIXES = ("illumenate lighting_", "206 lighting_")
NO_PDF = "Vendor Spec Sheet (Spec Sheet > Upload Vendor Spec)"


def vendor_brand(template):
	"""Pure: the template's outside brand, or None when its spec sheet is generated."""
	brand = (template.get("brand") or "").strip()
	return brand if brand and brand.casefold() not in OUR_BRANDS else None


def uses_vendor_spec(doctype, name):
	# The field check keeps controllers working between a deploy and its migrate.
	if doctype not in DOCTYPES or not frappe.get_meta(doctype).has_field("brand"):
		return False
	return bool(vendor_brand({"brand": frappe.db.get_value(doctype, name, "brand")}))


def is_our_sheet(file_url):
	"""Pure: True for a sheet we generated, e.g. from before the template got its outside brand."""
	from urllib.parse import unquote

	return unquote((file_url or "").rsplit("/", 1)[-1]).casefold().startswith(OUR_FILE_PREFIXES)


def has_vendor_sheet(template):
	"""Pure: a vendor PDF is uploaded, published or not."""
	return any(
		url and not is_our_sheet(url)
		for url in (template.get("spec_sheet_pending"), template.get("spec_sheet"))
	)


def refuse_generation(template):
	brand = vendor_brand(template)
	if brand:
		frappe.throw(
			_(
				"{0} is a {1} product, so its spec sheet is not generated. Upload the vendor's PDF instead."
			).format(template.name, brand),
			title=_("Vendor spec sheet"),
		)


def clean_pdf(content):
	"""The PDF without scripts and open actions, which packets refuse; its pages are unchanged."""
	import io

	from pypdf import PdfReader, PdfWriter

	from illumenate_lighting.illumenate_lighting.api.pdf_scripts import strip_javascript

	reader = PdfReader(io.BytesIO(content))
	if reader.is_encrypted:
		return content  # refused by validate_content
	content = strip_javascript(content)
	root = PdfReader(io.BytesIO(content)).trailer["/Root"]
	if "/OpenAction" not in root and "/AA" not in root:
		return content
	writer = PdfWriter(clone_from=PdfReader(io.BytesIO(content)))
	for key in ("/OpenAction", "/AA"):
		if key in writer._root_object:
			del writer._root_object[key]
	output = io.BytesIO()
	writer.write(output)
	return output.getvalue()


@frappe.whitelist(methods=["POST"])
def use_uploaded_pdf(template_doctype, template_id, file):
	"""Hold the vendor PDF just uploaded to the template (``file``: its File) for approval.

	It is stored again under the spec sheet naming, as a public file, and the upload is deleted.
	Returns the same as a finished generation: ``{file_url, pending}``.
	"""
	from illumenate_lighting.illumenate_lighting import spec_sheet_data, spec_sheet_job
	from illumenate_lighting.illumenate_lighting.portal.file_validation import stored_bytes, validate_content
	from illumenate_lighting.illumenate_lighting.template_link import require_template_access

	if template_doctype not in DOCTYPES:
		frappe.throw(_("{0} does not use vendor spec sheets.").format(template_doctype))
	require_template_access(template_doctype, template_id)
	template = frappe.get_doc(template_doctype, template_id)
	brand = vendor_brand(template)
	if not brand:
		frappe.throw(
			_("Set an outside Brand on {0} before uploading a vendor spec sheet.").format(template_id)
		)
	spec_sheet_data._brand(template)  # the stable link needs the Target Brand
	upload = frappe.get_doc("File", file)
	if (upload.attached_to_doctype, upload.attached_to_name) != (template_doctype, template_id):
		frappe.throw(_("That file was not uploaded to {0}.").format(template_id), frappe.PermissionError)
	try:
		content = clean_pdf(stored_bytes(upload))
		validate_content("vendor.pdf", content)
	except Exception as error:
		upload.delete()
		# Commit, so the refused upload does not come back with the rollback.
		frappe.db.commit()
		frappe.throw(
			_("This PDF cannot be used: {0}. If it is locked, ask the vendor for an unlocked copy.").format(
				error
			),
			title=_("Vendor spec sheet"),
		)
	stored = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": spec_sheet_data.spec_sheet_naming(template, brand)["spec_sheet_file_name"],
			"attached_to_doctype": template_doctype,
			"attached_to_name": template_id,
			"attached_to_field": spec_sheet_job.PENDING,
			"is_private": 0,
			"content": content,
		}
	)
	stored.insert()
	upload.delete()
	pending = spec_sheet_job.register_generated(template_doctype, template_id, stored.file_url)
	return {"file_url": stored.file_url, "pending": pending}
