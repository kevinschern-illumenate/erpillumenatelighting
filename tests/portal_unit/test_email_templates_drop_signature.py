"""patches/email_templates_drop_signature.py: the site's copies lose the template sign-off."""

import types
import unittest
from unittest.mock import MagicMock

from test_services import Record, load_service

from illumenate_lighting.illumenate_lighting.email_templates import library

PATCH = "illumenate_lighting.patches.email_templates_drop_signature"
RFQ_SIGN_OFF = (
	'{% if user_fullname is defined and user_fullname and user_fullname != "Administrator" %}'
	"<p>Thank you,<br>{{ user_fullname }}<br>{{ c.company }}</p>{% else %}{{ c.blocks.signature }}{% endif %}\n"
)


class DropSignaturePatch(unittest.TestCase):
	def test_a_shipped_copy_with_the_sign_off_becomes_todays_body(self):
		with load_service(PATCH) as (module, _frappe):
			for template in library.TEMPLATES:
				with self.subTest(template=template.name):
					body = template.body()
					sign_off = (
						RFQ_SIGN_OFF if template.slug == "rfq_request" else "{{ c.blocks.signature }}\n"
					)
					self.assertEqual(module.update(body + sign_off), body)
					self.assertEqual(module.update(body), body)

	def test_edited_copies_keep_everything_else(self):
		with load_service(PATCH) as (module, _frappe):
			text = "<p>Hi</p>\n{{ c.blocks.signature }}\n<p>Our own P.S.</p>\n{{ c.blocks.signature }}"
			self.assertEqual(module.update(text), "<p>Hi</p>\n<p>Our own P.S.</p>\n")
			self.assertEqual(module.update(None), None)

	def test_updates_only_copies_and_drafts_that_change(self):
		with load_service(PATCH) as (module, frappe):
			frappe.get_all.side_effect = lambda doctype, **_kw: (
				[
					Record(
						name="ilL - Quote sent",
						response_html="<p>Hi</p>\n{{ c.blocks.signature }}\n",
						response="",
					),
					Record(name="CEDIA", response_html="<p>Thank you,<br>Jay</p>", response=""),
				]
				if doctype == "Email Template"
				else [
					Record(name="RFQ-1", mfs_html="<p>Quote please</p>\n" + RFQ_SIGN_OFF),
					Record(name="RFQ-2", mfs_html=None),
				]
			)
			result = module.execute()
		self.assertEqual(result, {"templates": ["ilL - Quote sent"], "drafts": ["RFQ-1"]})
		frappe.db.set_value.assert_any_call(
			"Email Template", "ilL - Quote sent", {"response_html": "<p>Hi</p>\n"}
		)
		frappe.db.set_value.assert_any_call(
			"Request for Quotation", "RFQ-1", "mfs_html", "<p>Quote please</p>\n", update_modified=False
		)
		self.assertEqual(frappe.db.set_value.call_count, 2)


class RfqButtonSignature(unittest.TestCase):
	"""The RFQ's Send Supplier Emails skips the composer, so it adds the sender's signature itself."""

	def load(self):
		controller = types.ModuleType("erpnext.buying.doctype.request_for_quotation.request_for_quotation")
		controller.RequestforQuotation = type("RequestforQuotation", (), {})
		return load_service(
			"illumenate_lighting.illumenate_lighting.email_templates.rfq",
			extras={"erpnext.buying.doctype.request_for_quotation.request_for_quotation": controller},
		)

	def test_erpnext_signature_then_name_then_nothing(self):
		with self.load() as (module, frappe):
			frappe.utils.get_fullname = MagicMock(return_value="Sam Rivera")
			frappe.db.get_value.return_value = "<p>Sam Rivera<br>VP</p>"
			self.assertEqual(
				module.with_signature("<p>Hi</p>", "sam@x"), "<p>Hi</p><br><p>Sam Rivera<br>VP</p>"
			)
			frappe.db.get_value.return_value = None
			self.assertEqual(
				module.with_signature("<p>Hi</p>", "sam@x"), "<p>Hi</p><br><p>Thank you,<br>Sam Rivera</p>"
			)
			self.assertEqual(module.with_signature("<p>Hi</p>", "Administrator"), "<p>Hi</p>")


if __name__ == "__main__":
	unittest.main()
