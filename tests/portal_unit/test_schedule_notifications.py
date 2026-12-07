"""Who receives the dealer "Quote ready" / "Action needed" schedule emails.

Staff create schedules and raise quote requests on a dealer's behalf, so the
schedule owner and the requester are often staff. These emails go to the dealer
side: portal users who can open the schedule's quotes, never staff, and never
collaborators who see the schedule without prices.
"""

import types
import unittest
from unittest.mock import MagicMock

from test_services import ROOT, Record, load_service

STAFF = "kevin@illumenate.test"
STAFF_DEALER = "rep@illumenate.test"  # staff account that also holds Dealer
DEALER = "buyer@acme.test"
OTHER_DEALER = "second@acme.test"
VIEWER = "designer@studio.test"  # VIEW collaborator: sees the schedule, no prices
SESSION = "approver@illumenate.test"

USERS = {
	STAFF: Record(user_type="System User", enabled=1),
	STAFF_DEALER: Record(user_type="System User", enabled=1),
	SESSION: Record(user_type="System User", enabled=1),
	DEALER: Record(user_type="Website User", enabled=1),
	OTHER_DEALER: Record(user_type="Website User", enabled=1),
	VIEWER: Record(user_type="Website User", enabled=1),
}
ROLES = {
	STAFF: ["ilL Sales Review", "Sales User"],
	STAFF_DEALER: ["ilL Order Approver", "Dealer"],
	SESSION: ["ilL Order Approver"],
	DEALER: ["Dealer"],
	OTHER_DEALER: ["Dealer"],
	VIEWER: [],
}
# What the portal quote page (offers.can_read) answers for schedule SCH-1 / customer Acme.
QUOTE_READERS = {STAFF, STAFF_DEALER, SESSION, DEALER, OTHER_DEALER}


class _dict(dict):
	__getattr__ = dict.get


class ScheduleStatusRecipients(unittest.TestCase):
	def service(self, contacts=(), requesters=(), collaborators=()):
		self.can_read = MagicMock(
			side_effect=lambda scope, user: (
				scope.customer == "Acme" and scope.schedule == "SCH-1" and user in QUOTE_READERS
			)
		)
		offers = types.SimpleNamespace(
			DOCTYPE="ilL-Quote-Offer",
			REQUEST="ilL-Quote-Request",
			can_read=self.can_read,
			commercial_customer=lambda schedule: "Acme",
		)
		brand = types.SimpleNamespace(portal_email=lambda title, **kw: f"<p>{title}</p>")
		staff = types.SimpleNamespace(
			CAPABILITIES={"sales": {"ilL Sales Review", "ilL Order Approver"}, "support": {"ilL Support"}}
		)
		identity = types.SimpleNamespace(INTERNAL_ROLES={"System Manager", "Administrator"})
		context = load_service(
			ROOT + ".portal.notifications",
			{
				ROOT + ".portal.offers": offers,
				ROOT + ".portal.staff": staff,
				ROOT + ".portal.status": types.SimpleNamespace(SALES_EMAIL="sales@illumenate.test"),
				ROOT + ".email_templates": types.SimpleNamespace(brand=brand),
				ROOT + ".email_templates.brand": brand,
				ROOT + ".doctype.ill_project.ill_project": identity,
			},
		)
		module, frappe = context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)
		frappe._dict = _dict
		frappe.session.user = SESSION
		frappe.get_roles = lambda user: ROLES.get(user, [])
		frappe.db.get_value = lambda doctype, name, fields, as_dict=False: (
			USERS.get(name) if doctype == "User" else None
		)
		frappe.db.exists = MagicMock(return_value=True)
		frappe.get_doc = MagicMock(
			return_value=Record(
				name="PROJ-1",
				collaborators=[Record(user=user, access_level=level, is_active=1) for user, level in collaborators],
			)
		)

		def get_all(doctype, filters=None, pluck=None, distinct=False):
			if doctype == "Dynamic Link":
				self.assertEqual(filters["link_name"], "Acme")
				return [f"CONTACT-{index}" for index, _ in enumerate(contacts)]
			if doctype == "Contact":
				return list(contacts)
			if doctype == "ilL-Quote-Request" and pluck == "name":
				return ["QR-1"] if requesters else []
			if doctype == "ilL-Quote-Offer":
				return ["QR-1"] if requesters else []
			if doctype == "ilL-Quote-Request" and pluck == "requested_by":
				return list(requesters)
			raise AssertionError(f"unexpected query on {doctype}")

		frappe.get_all = MagicMock(side_effect=get_all)
		module.notify_user = MagicMock()
		return module

	def schedule(self, owner):
		return Record(
			name="SCH-1", doctype="ilL-Project-Fixture-Schedule", schedule_name="Cove", owner=owner, ill_project="PROJ-1"
		)

	def sent(self, module):
		return [(call.args[0], call.args[1], call.args[2]) for call in module.notify_user.call_args_list]

	def test_staff_owned_schedule_emails_the_dealer_contact_and_not_staff(self):
		# Staff created the schedule and raised the request on the dealer's behalf.
		module = self.service(contacts=[DEALER, STAFF_DEALER], requesters=[STAFF])
		module.notify_schedule_status(self.schedule(STAFF), "QUOTED")
		self.assertEqual(self.sent(module), [(DEALER, "notify_quotes", "Quote ready: Cove")])
		kwargs = module.notify_user.call_args.kwargs
		self.assertEqual(
			(kwargs["reference_doctype"], kwargs["reference_name"]), ("ilL-Project-Fixture-Schedule", "SCH-1")
		)
		# Same idempotency as before: the outbox keys the event on the schedule's revision.
		self.assertIsNone(kwargs.get("event_key"))

	def test_dealer_owned_schedule_still_emails_its_owner(self):
		module = self.service(contacts=[DEALER], requesters=[DEALER])
		module.notify_schedule_status(self.schedule(DEALER), "QUOTED")
		self.assertEqual(self.sent(module), [(DEALER, "notify_quotes", "Quote ready: Cove")])
		kwargs = module.notify_user.call_args.kwargs
		self.assertEqual(
			kwargs,
			{"reference_doctype": "ilL-Project-Fixture-Schedule", "reference_name": "SCH-1"},
		)

	def test_view_only_collaborator_gets_no_pricing_email(self):
		module = self.service(
			contacts=[DEALER, OTHER_DEALER], collaborators=[(VIEWER, "VIEW"), (OTHER_DEALER, "EDIT")]
		)
		module.notify_schedule_status(self.schedule(STAFF), "QUOTED")
		self.assertEqual(
			[user for user, _, _ in self.sent(module)], [DEALER, OTHER_DEALER]
		)
		# Excluded by the quote page's own access check, not by a local rule.
		self.assertIn(VIEWER, {call.args[1] for call in self.can_read.call_args_list})

	def test_no_dealer_with_quote_access_means_no_email_rather_than_a_staff_email(self):
		module = self.service(collaborators=[(VIEWER, "VIEW")])
		module.notify_schedule_status(self.schedule(STAFF), "QUOTED")
		module.notify_user.assert_not_called()

	def test_issue_without_an_order_goes_to_the_dealer_not_the_staff_owner(self):
		module = self.service(contacts=[DEALER])
		module.notify_schedule_status(self.schedule(STAFF), "ISSUE")
		self.assertEqual(
			self.sent(module), [(DEALER, "notify_orders", "Action needed on your order request: Cove")]
		)

	def test_order_recipients_path_also_drops_staff(self):
		module = self.service()
		module.order_recipients = MagicMock(return_value={DEALER, STAFF_DEALER})
		module.notify_schedule_status(self.schedule(STAFF), "ISSUE", sales_order="SO-1")
		self.assertEqual([user for user, _, _ in self.sent(module)], [DEALER])

	def test_session_user_is_not_emailed_about_their_own_change(self):
		module = self.service(contacts=[DEALER])
		module.frappe.session.user = DEALER
		module.notify_schedule_status(self.schedule(STAFF), "QUOTED")
		module.notify_user.assert_not_called()

	def test_other_statuses_send_nothing(self):
		module = self.service(contacts=[DEALER])
		for status in ("DRAFT", "READY", "ORDER_REQUESTED", "ORDERED"):
			module.notify_schedule_status(self.schedule(STAFF), status)
		module.notify_user.assert_not_called()


if __name__ == "__main__":
	unittest.main()
