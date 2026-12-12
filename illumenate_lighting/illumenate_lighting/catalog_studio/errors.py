"""Readable save errors for Catalog Studio results.

Moved from the Catalog Builder's ``api/catalog_builder.py`` (PDR phase 4), which now imports them
from here, so the Studio no longer depends on the retiring builder API.
"""

import json
from contextlib import suppress

import frappe


def logged_messages():
	"""The distinct messages in the request's message log, as plain text."""
	messages = []
	for entry in getattr(frappe.local, "message_log", None) or []:
		if isinstance(entry, str):
			with suppress(ValueError):
				entry = json.loads(entry)
		text = entry.get("message", "") if isinstance(entry, dict) else str(entry)
		text = frappe.utils.strip_html_tags(str(text)).strip()
		if text and text not in messages:
			messages.append(text)
	return messages


def error_text(error):
	"""The row's error: the exception's own message.

	The message log can hold messages from errors that were caught and handled while the
	record saved (a failed lookup leaves "... not found" behind), so its last entry is used
	only when the exception has no text of its own, or for a missing mandatory field, whose
	exception text is a bare field list while the log has the readable message.
	"""
	messages = logged_messages()
	own = frappe.utils.strip_html_tags(str(error)).strip()
	if own and own in messages:
		text = own
	elif messages and (not own or isinstance(error, frappe.MandatoryError)):
		text = messages[-1]
	else:
		text = own
	if not (
		type(error).__module__.startswith("frappe.")
		or isinstance(error, (frappe.ValidationError, frappe.PermissionError))
	):
		text = f"{type(error).__name__}: {text}"
	return text[:1000]
