# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Which QuickBooks payment links are safe to store and to put in an ``href``.

One rule for every place that handles ``custom_qbo_payment_link``: the n8n
write-back (``api.qbo_invoices``), invoice emails (``email_templates.context``)
and the dealer portal (``portal.orders``). Kept free of frappe so it can be
imported anywhere, unit tests included.
"""

from urllib.parse import urlparse

PAY_LINK_DOMAIN = "intuit.com"


def safe_qbo_pay_link(value):
	"""The trimmed link if it is a plain https link on intuit.com, else ``""``.

	Only ``https://intuit.com/...`` or ``https://<sub>.intuit.com/...`` counts.
	A link with user info, a port, a backslash, whitespace or control characters
	is refused too: Python's ``urlparse`` and browsers disagree about such links,
	and a browser can open another host than the one checked here. For example
	``https://evil.com\\.connect.intuit.com/`` and ``https://evil.com\\@pay.intuit.com/``
	both open evil.com, because browsers read ``\\`` as ``/`` in an https link.
	"""
	value = "" if value is None else str(value).strip()
	if not value or "\\" in value or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value):
		return ""
	try:
		parsed = urlparse(value)
		host = (parsed.hostname or "").lower()
	except ValueError:
		return ""
	# netloc equal to the host: no user info, no port, nothing a browser could read differently.
	if parsed.scheme.lower() != "https" or not host or parsed.netloc.lower() != host:
		return ""
	if host == PAY_LINK_DOMAIN or host.endswith("." + PAY_LINK_DOMAIN):
		return value
	return ""
