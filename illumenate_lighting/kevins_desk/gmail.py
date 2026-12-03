"""A deliberately small Gmail API client for Kevin's Desk.

It can list and read threads, list and create labels, and add or remove the desk's own three labels.
It cannot send, trash, delete, archive or mark anything read: there is no call for it here, and
``modify_thread`` refuses any label but @Action, @Waiting and @Quote (so INBOX, UNREAD, TRASH and
SPAM can never change). Phase 5 adds drafts; sending stays out (tests/portal_unit enforces this).

No Frappe calls in here: the access token is passed in, and reads run in a small thread pool.

Gmail meters every user's calls (about 10 quota units per thread read, list or modify). When it throttles
(HTTP 429, or 403 rateLimitExceeded / "Quota exceeded"), a call waits briefly and tries again, then raises
GmailQuotaError and sets ``throttled``; after that ``threads`` stops reading rather than adding to the bill.
"""

import time
from concurrent.futures import ThreadPoolExecutor

import requests

API = "https://gmail.googleapis.com/gmail/v1/users/me"
MANAGED_LABELS = ("@Action", "@Waiting", "@Quote")
HEADERS = (
	"From",
	"To",
	"Cc",
	"Subject",
	"Date",
	"Message-ID",
	"List-Unsubscribe",
	"List-Id",
	"Precedence",
	"Auto-Submitted",
)
TIMEOUT = 15
WORKERS = 4
RETRIES = 2  # extra tries after Gmail throttles a call
BACKOFF = 2  # seconds before the first retry, doubling; Retry-After wins, capped at MAX_WAIT
MAX_WAIT = 10
RATE_LIMIT_MARKERS = ("rateLimitExceeded", "userRateLimitExceeded", "RATE_LIMIT_EXCEEDED", "Quota exceeded")


class GmailError(Exception):
	pass


class GmailQuotaError(GmailError):
	"""Gmail is throttling this mailbox: stop calling it until the next run."""


def rate_limited(response):
	if response.status_code == 429:
		return True
	return response.status_code == 403 and any(m in (response.text or "") for m in RATE_LIMIT_MARKERS)


def retry_after(response, attempt):
	try:
		wait = float((getattr(response, "headers", None) or {}).get("Retry-After"))
	except (TypeError, ValueError):
		wait = BACKOFF * 2**attempt
	return max(0.0, min(wait, MAX_WAIT))


class Gmail:
	def __init__(self, auth_header, session=None):
		self.session = session or requests.Session()
		self.session.headers.update(auth_header)
		self.label_ids = {}  # managed label name -> id, filled by ensure_labels()
		self.throttled = False  # Gmail refused a call for quota during this client's life
		self.skipped = 0  # threads threads() did not return (failed, or not read once throttled)

	def call(self, method, path, **kwargs):
		for attempt in range(RETRIES + 1):
			r = self.session.request(method, API + path, timeout=TIMEOUT, **kwargs)
			if r.status_code < 400:
				return r.json() if r.content else {}
			error = f"Gmail {method} {path.split('?')[0]}: HTTP {r.status_code} {(r.text or '')[:200]}"
			if not rate_limited(r):
				raise GmailError(error)
			if self.throttled or attempt == RETRIES:
				break
			time.sleep(retry_after(r, attempt))
		self.throttled = True
		raise GmailQuotaError(error)

	def list_threads(self, q=None, label_ids=None, limit=50):
		"""[{"id", "historyId"}] for a search; historyId changes whenever anything in the thread does."""
		params = {"maxResults": min(limit, 100)}
		if q:
			params["q"] = q
		if label_ids:
			params["labelIds"] = list(label_ids)
		return [
			{"id": t["id"], "historyId": t.get("historyId")}
			for t in self.call("GET", "/threads", params=params).get("threads") or []
		]

	def thread_ids(self, q=None, label_ids=None, limit=50):
		return [t["id"] for t in self.list_threads(q, label_ids, limit)]

	def thread(self, thread_id):
		params = {"format": "metadata", "metadataHeaders": list(HEADERS)}
		return self.call("GET", f"/threads/{thread_id}", params=params)

	def threads(self, ids):
		"""Fetch many threads in parallel; a thread that fails is skipped, not fatal.

		Once Gmail throttles, the rest are not read at all. ``skipped`` counts what was not returned.
		"""
		ids = list(dict.fromkeys(ids))

		def one(thread_id):
			if self.throttled:
				return None
			try:
				return self.thread(thread_id)
			except (GmailError, requests.RequestException):
				return None

		with ThreadPoolExecutor(max_workers=WORKERS) as pool:
			got = [t for t in pool.map(one, ids) if t]
		self.skipped += len(ids) - len(got)
		return got

	def ensure_labels(self):
		"""Look up @Action/@Waiting/@Quote, creating any that are missing."""
		have = {lb["name"]: lb["id"] for lb in self.call("GET", "/labels").get("labels") or []}
		for name in MANAGED_LABELS:
			if name not in have:
				made = self.call(
					"POST",
					"/labels",
					json={"name": name, "labelListVisibility": "labelShow", "messageListVisibility": "show"},
				)
				have[name] = made["id"]
			self.label_ids[name] = have[name]
		return dict(self.label_ids)

	def modify_thread(self, thread_id, add=(), remove=()):
		"""Add/remove managed labels only (by name)."""
		for name in (*add, *remove):
			if name not in MANAGED_LABELS or name not in self.label_ids:
				raise GmailError(f"Refusing to change label {name!r}")
		if not add and not remove:
			return None
		body = {
			"addLabelIds": [self.label_ids[n] for n in add],
			"removeLabelIds": [self.label_ids[n] for n in remove],
		}
		return self.call("POST", f"/threads/{thread_id}/modify", json=body)
