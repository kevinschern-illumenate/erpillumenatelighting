"""Reply-To points at the sending account's inbox, not Frappe's Default Incoming (info@)."""

import unittest
from contextlib import contextmanager

from test_services import ROOT, Record, load_service

MODULE = ROOT + ".email_templates.reply_to"

ACCOUNTS = {
	"Info": Record(
		name="Info",
		email_id="info@illumenate.lighting",
		enable_incoming=1,
		add_reply_to_header=1,
		reply_to_addresses=[Record(email="sales@illumenate.lighting")],
	),
	"Purchasing": Record(
		name="Purchasing",
		email_id="purchasing@illumenate.lighting",
		enable_incoming=1,
		add_reply_to_header=1,
		reply_to_addresses=[],
	),
	"Sales": Record(
		name="Sales", email_id="Sales@illumenate.lighting", enable_incoming=1, add_reply_to_header=1, reply_to_addresses=[]
	),
	"Notifications": Record(
		name="Notifications",
		email_id="notifications@illumenate.lighting",
		enable_incoming=0,
		add_reply_to_header=1,
		reply_to_addresses=[],
	),
	"No Header": Record(
		name="No Header", email_id="noheader@illumenate.lighting", enable_incoming=1, add_reply_to_header=0, reply_to_addresses=[]
	),
}


def message(reply_to="info@illumenate.lighting", newline="\n"):
	lines = ["Content-Type: multipart/alternative", "From: Kevin Schern <purchasing@illumenate.lighting>"]
	if reply_to is not None:
		lines.append(f"Reply-To: {reply_to}")
	lines += ["Subject: Purchase order PUR-ORD-2026-00068", "", "Reply-To: body text stays", ""]
	return newline.join(lines)


class Queue(Record):
	def __setattr__(self, key, value):
		self[key] = value

	def get_email_account(self):
		return ACCOUNTS.get(self.get("email_account"))


@contextmanager
def service():
	with load_service(MODULE) as (module, frappe):

		def get_all(doctype, filters=None, pluck=None, **kw):
			assert doctype == "Email Account" and pluck == "email_id"
			return [a.email_id for a in ACCOUNTS.values() if a.enable_incoming]

		frappe.get_all.side_effect = get_all
		yield module


class OwnReplyTo(unittest.TestCase):
	def test_reads_reply_to_addresses(self):
		with service() as module:
			self.assertEqual(module.reply_to_addresses(message("Info <INFO@illumenate.lighting>")), ["info@illumenate.lighting"])
			self.assertEqual(module.reply_to_addresses(message(None)), [])
			self.assertEqual(module.reply_to_addresses(""), [])

	def test_purchase_order_replies_go_to_purchasing(self):
		with service() as module:
			queue = Queue(email_account="Purchasing", message=message())
			self.assertTrue(module.own_reply_to(queue))
			head, body = queue.message.split("\n\n", 1)
			self.assertIn("Reply-To: purchasing@illumenate.lighting", head)
			self.assertNotIn("info@", head)
			self.assertEqual(body, "Reply-To: body text stays\n")

	def test_quotation_replies_go_to_sales_with_crlf(self):
		with service() as module:
			queue = Queue(email_account="Sales", message=message(newline="\r\n"))
			self.assertTrue(module.own_reply_to(queue))
			self.assertIn("\r\nReply-To: Sales@illumenate.lighting\r\n", queue.message)

	def test_already_right_or_chosen_on_purpose(self):
		with service() as module:
			for reply_to in (
				"Kevin Schern <purchasing@illumenate.lighting>",  # a reply in a thread
				"dana@dealer.test",  # someone picked it
				"info@illumenate.lighting, dana@dealer.test",
			):
				original = message(reply_to)
				queue = Queue(email_account="Purchasing", message=original)
				self.assertFalse(module.own_reply_to(queue), reply_to)
				self.assertEqual(queue.message, original)
			queue = Queue(email_account="Purchasing", message=message(None))
			self.assertFalse(module.own_reply_to(queue))

	def test_accounts_that_keep_their_reply_to(self):
		with service() as module:
			for account in ("Info", "Notifications", "No Header", "Missing", None):
				original = message("sales@illumenate.lighting" if account == "Info" else "info@illumenate.lighting")
				queue = Queue(email_account=account, message=original)
				self.assertFalse(module.own_reply_to(queue), account)
				self.assertEqual(queue.message, original)

	def test_queue_override_sets_reply_to_after_the_mailbox_move(self):
		source = ROOT.replace(".", "/") + "/portal/email_queue.py"
		with open(source, encoding="utf-8") as handle:
			text = handle.read()
		self.assertLess(text.index("use_purchasing_account(self)"), text.index("own_reply_to(self)"))


if __name__ == "__main__":
	unittest.main()
