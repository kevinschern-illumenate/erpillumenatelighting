"""DESK-10: buyers are reminded before an issued offer expires; staff see it in a queue.

Staff often create the schedule and raise the quote request for a dealer, and
offers.can_read lets sales staff through on its staff branch. The reminder is a
dealer email, so it uses the "Quote ready" audience (notifications.schedule_recipients):
dealer-side users only, judged by can_read on the real offer.
"""

import types
import unittest
from datetime import date, timedelta
from unittest.mock import MagicMock

from test_services import ROOT, Record, load_service

STAFF = "kevin@illumenate.test"
STAFF_DEALER = "rep@illumenate.test"  # staff account that also holds Dealer
DEALER = "buyer@acme.test"
OTHER_DEALER = "second@acme.test"
VIEWER = "designer@studio.test"  # VIEW collaborator: sees the schedule, no prices

USERS = {
	STAFF: Record(user_type="System User", enabled=1),
	STAFF_DEALER: Record(user_type="System User", enabled=1),
	DEALER: Record(user_type="Website User", enabled=1),
	OTHER_DEALER: Record(user_type="Website User", enabled=1),
	VIEWER: Record(user_type="Website User", enabled=1),
}
ROLES = {
	STAFF: ["ilL Sales Review", "Sales User"],
	STAFF_DEALER: ["ilL Sales Review", "Dealer"],
	DEALER: ["Dealer"],
	OTHER_DEALER: ["Dealer"],
	VIEWER: [],
}
SALES_STAFF = {STAFF, STAFF_DEALER}
ACME_DEALERS = {DEALER, OTHER_DEALER, STAFF_DEALER}


class OfferReminders(unittest.TestCase):
	def service(self, offers=None, schedules=None, contacts=(), requesters=(), collaborators=()):
		"""Real offers + notifications modules sharing one Frappe double; access and staff are doubles."""
		self.notify = MagicMock()
		actor = lambda user=None: types.SimpleNamespace(  # noqa: E731
			user=user,
			is_guest=not user,
			is_company_dealer_for=lambda customer: customer == "Acme" and user in ACME_DEALERS,
		)
		access = types.SimpleNamespace(can_read_schedule=MagicMock(return_value=True), get_actor=actor)
		staff = types.SimpleNamespace(
			allowed=lambda capability, user=None: user in SALES_STAFF,
			require=MagicMock(),
			CAPABILITIES={"sales": {"ilL Sales Review", "ilL Order Approver"}, "support": {"ilL Support"}},
		)
		# offers imports notify_user / schedule_recipients from here at call time.
		notifications_entry = types.SimpleNamespace(notify_user=self.notify)
		context = load_service(
			ROOT + ".portal.offers",
			{
				ROOT + ".portal.access": access,
				ROOT + ".portal.staff": staff,
				ROOT + ".portal.notifications": notifications_entry,
			},
		)
		module, frappe = context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)
		brand = types.SimpleNamespace(
			portal_email=lambda title, paragraphs=(), action=None, **kw: f"<p>{title}</p>{action[1]}"
		)
		notifications_context = load_service(
			ROOT + ".portal.notifications",
			{
				ROOT + ".portal.offers": module,
				ROOT + ".portal.staff": staff,
				ROOT + ".email_templates": types.SimpleNamespace(brand=brand),
				ROOT + ".email_templates.brand": brand,
				ROOT + ".doctype.ill_project.ill_project": types.SimpleNamespace(
					INTERNAL_ROLES={"System Manager", "Administrator"}
				),
			},
		)
		notifications, _ = notifications_context.__enter__()
		self.addCleanup(notifications_context.__exit__, None, None, None)
		notifications.frappe = frappe
		notifications_entry.schedule_recipients = notifications.schedule_recipients

		module.nowdate = lambda: "2026-10-14"
		module.getdate = lambda value: date.fromisoformat(str(value)[:10])
		frappe.utils.add_days = lambda value, days: value + timedelta(days=days)
		frappe.utils.escape_html = lambda value: str(value).replace("<", "&lt;")
		frappe.utils.format_date = str
		frappe.get_roles = lambda user: ROLES.get(user, [])
		frappe.db.exists = MagicMock(return_value=True)
		frappe.db.get_value = lambda doctype, name, fields, as_dict=False: {
			"User": lambda: USERS.get(name),
			"ilL-Project": lambda: "Acme",
		}[doctype]()

		offers = offers or {}
		schedules = schedules or {}
		project = Record(
			name="PROJ-1",
			collaborators=[Record(user=user, access_level=level, is_active=1) for user, level in collaborators],
		)
		frappe.get_doc = MagicMock(
			side_effect=lambda doctype, name: project if doctype == "ilL-Project" else schedules[name]
		)
		frappe.has_permission = MagicMock(return_value=True)  # staff may read the Quotation

		def get_all(doctype, filters=None, fields=None, pluck=None, distinct=False):
			if doctype == "ilL-Quote-Offer" and fields:
				return offers.get(filters["valid_until"], [])
			if doctype == "Dynamic Link":
				self.assertEqual(filters["link_name"], "Acme")
				return [f"CONTACT-{index}" for index, _ in enumerate(contacts)]
			if doctype == "Contact":
				return list(contacts)
			if doctype == "ilL-Quote-Offer":  # offers on the schedule -> their quote requests
				return ["QR-1"] if requesters else []
			if doctype == "ilL-Quote-Request" and pluck == "name":
				return ["QR-1"] if requesters else []
			if doctype == "ilL-Quote-Request" and pluck == "requested_by":
				return list(requesters)
			raise AssertionError(f"unexpected query on {doctype}")

		frappe.get_all = MagicMock(side_effect=get_all)
		return module, frappe

	def offer(self, name="QO-3", valid_until="2026-10-17"):
		return Record(
			name=name, customer="Acme", schedule="SCH-1", quotation="SAL-QTN-1", quote_request="QR-1",
			valid_until=valid_until,
		)

	def schedule(self, owner):
		return {"SCH-1": Record(name="SCH-1", owner=owner, ill_project="PROJ-1", customer="Acme")}

	def sent(self):
		return [(call.args[0], call.args[1], call.kwargs["event_key"]) for call in self.notify.call_args_list]

	def test_three_day_and_one_day_reminders_go_to_the_dealer_buyer(self):
		offers = {
			date(2026, 10, 17): [self.offer("QO-3", "2026-10-17")],
			date(2026, 10, 15): [self.offer("QO-1", "2026-10-15")],
		}
		module, frappe = self.service(offers, self.schedule(DEALER), requesters=[DEALER])
		module.remind_expiring()
		self.assertEqual(
			self.sent(),
			[
				(DEALER, "notify_quotes", "QO-3:expiring:2026-10-17:3"),
				(DEALER, "notify_quotes", "QO-1:expiring:2026-10-15:1"),
			],
		)
		self.assertEqual(self.notify.call_args_list[0].args[2], "Quote QO-3 expires in 3 days")
		self.assertEqual(self.notify.call_args_list[1].args[2], "Quote QO-1 expires tomorrow")
		self.assertIn("/portal/quotes/QO-3", self.notify.call_args_list[0].args[3])
		self.assertEqual(
			self.notify.call_args_list[0].kwargs["reference_doctype"], "ilL-Quote-Offer"
		)
		self.assertEqual(frappe.get_all.call_args_list[0].kwargs["filters"]["state"], "ISSUED")

	def test_staff_requester_and_owner_are_excluded_and_the_dealer_contact_is_reminded(self):
		# Staff created the schedule and raised the request for the dealer; staff can
		# read the offer (sales branch of can_read) but must not get the dealer email.
		offer = self.offer()
		module, _frappe = self.service(
			{date(2026, 10, 17): [offer]},
			self.schedule(STAFF),
			contacts=[DEALER, STAFF_DEALER],
			requesters=[STAFF],
		)
		self.assertTrue(module.can_read(offer, STAFF))  # the hole this closes
		module.remind_expiring()
		self.assertEqual(self.sent(), [(DEALER, "notify_quotes", "QO-3:expiring:2026-10-17:3")])

	def test_view_collaborator_is_excluded_by_the_offer_access_check(self):
		offer = self.offer()
		module, _frappe = self.service(
			{date(2026, 10, 17): [offer]},
			self.schedule(STAFF),
			contacts=[DEALER],
			collaborators=[(VIEWER, "VIEW"), (OTHER_DEALER, "EDIT")],
		)
		checked = []
		real_can_read = module.can_read
		module.can_read = lambda scope, user: checked.append((scope, user)) or real_can_read(scope, user)
		module.remind_expiring()
		self.assertEqual([user for user, _, _ in self.sent()], [DEALER, OTHER_DEALER])
		# The real offer, not a stand-in, is what can_read judged the viewer on.
		self.assertIn((offer, VIEWER), [(scope, user) for scope, user in checked])
		self.assertTrue(all(scope is offer for scope, _ in checked))

	def test_offer_with_only_staff_around_sends_nothing(self):
		module, _frappe = self.service(
			{date(2026, 10, 17): [self.offer()]}, self.schedule(STAFF), requesters=[STAFF]
		)
		module.remind_expiring()
		self.notify.assert_not_called()

	def test_staff_queue_lists_offers_valid_for_three_more_days_at_most(self):
		module, _frappe = self.service()
		self.assertEqual(
			module.expiring_queue_filters(),
			{"valid_until": ["between", [date(2026, 10, 14), date(2026, 10, 17)]]},
		)


if __name__ == "__main__":
	unittest.main()
