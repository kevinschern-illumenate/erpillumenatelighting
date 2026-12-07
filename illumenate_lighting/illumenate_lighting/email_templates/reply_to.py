# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Replies come back to the mailbox that sent the email.

Frappe picks a new email's Reply-To with ``EmailAccount.find_incoming``, and that returns
the Default Incoming account (Info) *before* it looks for the sending account's own inbox
(frappe/email/doctype/email_account/email_account.py, ``find_incoming``). So a Purchase
Order or RFQ sent from purchasing@, or a Quotation sent from sales@, went out with
``Reply-To: info@illumenate.lighting``. The supplier or customer pressed Reply, the answer
went to info@, and it never reached the inbox ERPNext reads for that document.

``own_reply_to`` (Email Queue before_insert) points Reply-To back at the sending account
when all of these hold:

- the account reads its own inbox (Enable Incoming) and adds a Reply-To header;
- the account has no Reply-To Addresses of its own: Frappe puts those on every email the
  account sends, so Info's "replies go to sales@" is kept as configured;
- every address in the message's Reply-To is another account's inbox, which is the
  default-inbox fallback. A Reply-To that names anyone else (a person, a customer) was
  chosen on purpose and is left alone.
"""

from email.parser import HeaderParser
from email.utils import getaddresses

import frappe


def _lower(value):
	return (value or "").strip().lower()


def reply_to_addresses(message):
	"""The addresses in a queued MIME message's Reply-To header, lowercased, in order."""
	if not message:
		return []
	newline = "\r\n" if "\r\n" in message else "\n"
	split = message.find(newline + newline)
	head = message[:split] if split >= 0 else message
	values = HeaderParser().parsestr(head, headersonly=True).get_all("Reply-To") or []
	return [_lower(address) for _name, address in getaddresses([str(v) for v in values]) if address]


def _incoming_addresses():
	return {
		_lower(address)
		for address in frappe.get_all(
			"Email Account", filters={"enable_incoming": 1}, pluck="email_id", limit_page_length=0
		)
		if address
	}


def own_reply_to(queue):
	"""Email Queue before_insert: a reply goes to the inbox of the account that sent the email.

	Returns True when the Reply-To header was changed.
	"""
	from illumenate_lighting.illumenate_lighting.email_templates.brand import replace_header

	account = queue.get_email_account() if hasattr(queue, "get_email_account") else None
	if not account:
		return False
	own = _lower(account.get("email_id"))
	if not own or not int(account.get("enable_incoming") or 0):
		return False
	if not int(account.get("add_reply_to_header") or 0) or account.get("reply_to_addresses"):
		return False
	current = reply_to_addresses(queue.get("message"))
	if not current or own in current:
		return False
	if not set(current) <= _incoming_addresses() - {own}:
		return False
	queue.message = replace_header(queue.message, "Reply-To", account.get("email_id").strip())
	return True
