"""Phase 3: read the desk's Gmail mailboxes into ranked items and keep @Action / @Waiting / @Quote labels.

Per mailbox, the desk reads (metadata only, never bodies):
    * the inbox, by the mailbox's scope (ilL-Desk-Mailbox.scope): the last 21 days, unread only, or all of
      it; never the senders Kevin asked to skip (GitHub, Frappe Cloud, Vercel, Amazon, Intuit, LinkedIn,
      Google), and except for "All inbox" never promotions, social and forums
    * sent mail for the last 30 days
    * threads already labelled @Action or @Waiting (so labels can be cleared when a thread moves on)

Thread state, from the last message:
    reply    someone wrote last, it needs an answer, and the thread is in the inbox  -> @Action
    waiting  we wrote last and nobody answered for 3+ days                          -> @Waiting
    recent   we wrote last, under 3 days ago                                        -> no label
    none     handled: left the inbox, or the last message only says thanks       -> no label
    stale    we wrote last more than 30 days ago                                    -> no label
    note     a note to self (only the desk's own addresses on it), still unread in the inbox -> no label;
             once read it is "none"
Automated mail (List-Unsubscribe / List-Id / bulk precedence / Auto-Submitted / no-reply style senders /
vendor-system subdomains / the skipped domains), company system senders (info@, notifications@) and cold
pitches from unknown senders never become items and lose @Action/@Waiting. So does a thread Kevin marked done
on the desk (done.py) while its last message is still the one he saw. @Quote is added to quote threads and
never removed. Nothing is archived, marked read, trashed or sent.
"""

import html
import re
from datetime import UTC, datetime
from email.utils import getaddresses, parseaddr

import frappe

from illumenate_lighting.kevins_desk import mailboxes
from illumenate_lighting.kevins_desk.gmail import Gmail, GmailError, GmailQuotaError
from illumenate_lighting.kevins_desk.pipeline import desk_url
from illumenate_lighting.kevins_desk.ranking import thread_stack

SKIP_DOMAINS = (
	"github.com",
	"frappe.cloud",
	"frappe.io",
	"vercel.com",
	"amazon.com",
	"intuit.com",
	"quickbooks.com",
	"linkedin.com",
	"google.com",
)
GENERIC_DOMAINS = {
	"gmail.com",
	"googlemail.com",
	"yahoo.com",
	"outlook.com",
	"hotmail.com",
	"live.com",
	"msn.com",
	"icloud.com",
	"me.com",
	"aol.com",
	"comcast.net",
	"att.net",
	"verizon.net",
	"sbcglobal.net",
	"protonmail.com",
	"proton.me",
}
AUTOMATED_SENDER = re.compile(
	r"^(no-?reply|do-?not-?reply|donotreply|notifications?|notify|mailer-daemon|postmaster|bounces?|alerts?|"
	r"automated|news(?:letter)?|marketing|updates?|feedback|notices?|system|mailer)\b",
	re.I,
)
SKIP_Q = " ".join(f"-from:{d}" for d in SKIP_DOMAINS)
NOISE_Q = "-category:promotions -category:social -category:forums"
# ilL-Desk-Mailbox.scope -> (inbox query, how many threads to read)
SCOPES = {
	"Recent (21 days)": (f"in:inbox newer_than:21d {NOISE_Q} {SKIP_Q}", 50),
	"Unread only": (f"in:inbox is:unread {NOISE_Q} {SKIP_Q}", 100),
	"All inbox": (f"in:inbox {SKIP_Q}", 100),
}
DEFAULT_SCOPE = "Recent (21 days)"
INBOX_Q = SCOPES[DEFAULT_SCOPE][0]
# vendor systems send from subdomains like notice.alibaba.com / service.alibaba.com
AUTOMATED_DOMAIN = re.compile(
	r"^(notice|notices|notification|notifications|service|mailer|bounces?|news|email|em)\."
)
# cold pitches from senders who are not a customer, supplier, lead or teammate
COLD = re.compile(
	r"\b(special promotion|promotions?|new products?|introduce our|introducing our|partnership|line of credit|"
	r"funding|valuation|investors?|back(?:ing)? businesses|headset video|webinar|thanks for (?:joining|attending)|"
	r"trade (?:show|fair)|lighting fair|exhibit(?:ion)?)\b",
	re.I,
)
# a reply that only says thanks: nothing is owed
ACK_START = re.compile(
	r"^(thanks?|thank you|many thanks|great|awesome|perfect|got it|sounds good|received(?: with thanks)?|noted|"
	r"will do|appreciate(?:d| it)?|cheers|much appreciated)\b",
	re.I,
)
GREETING = re.compile(r"^(hi|hello|hey|dear|good (?:morning|afternoon|day))\b[^,!.]{0,30}[,!.]?\s*", re.I)
SIGNATURE = re.compile(
	r"(--|—|\bbest\b|\bregards\b|\bsent from\b|\bthanks?\s*&|\bthank you,|\b[mo]:|\(\d{3}\)|\d{3}[-. ]\d{3}[-. ]\d{4}|"
	r"\bon (?:mon|tue|wed|thu|fri|sat|sun)[a-z]*,)",
	re.I,
)
STALE_DAYS = 30
SENT_Q = "in:sent newer_than:30d"
WAIT_DAYS = 3
LATE = {"reply": 2, "waiting": 7, "note": 7}  # days before an item is flagged late
OWED = ("reply", "waiting", "note")  # thread states that become items on the desk
PER_QUERY = 50
DIRECTORY_TTL = 3600
THREAD_CACHE_TTL = 6 * 3600  # read threads, kept by historyId so only changed threads are read again


def domain(address):
	return (address or "").rsplit("@", 1)[-1].lower()


def skipped_domain(address):
	d = domain(address)
	return any(d == s or d.endswith("." + s) for s in SKIP_DOMAINS)


def headers(message):
	return {h["name"].lower(): h["value"] for h in (message.get("payload") or {}).get("headers") or []}


def is_automated(message, address):
	h = headers(message)
	if "list-unsubscribe" in h or "list-id" in h:
		return True
	if h.get("precedence", "").lower() in ("bulk", "list", "junk"):
		return True
	if h.get("auto-submitted", "no").lower() != "no":
		return True
	return (
		bool(AUTOMATED_SENDER.match(address.split("@")[0]))
		or skipped_domain(address)
		or bool(AUTOMATED_DOMAIN.match(domain(address)))
	)


def is_ack(snippet, counterpart_name=""):
	"""True when the message only says thanks (no question, nothing else before the signature)."""
	text = GREETING.sub("", html.unescape(snippet or "").strip())
	m = ACK_START.match(text)
	if not m:
		return False
	first_end = re.search(r"[.!?\n]", text[m.end() :])
	rest = text[m.end() + (first_end.end() if first_end else len(text)) :]
	first = (counterpart_name or "").split()[0] if (counterpart_name or "").split() else ""
	cut = SIGNATURE.search(rest)
	if first:
		named = re.search(r"(?:^|\W)-?" + re.escape(first) + r"\b", rest, re.I)
		if named and (not cut or named.start() < cut.start()):
			cut = named
	body = rest[: cut.start()] if cut else rest
	return "?" not in text[: m.end() + len(body) + 1] and len(re.sub(r"[^a-z]", "", body.lower())) < 25


def is_cold(*texts):
	return bool(COLD.search(" ".join(html.unescape(t or "") for t in texts)))


def read_thread(thread, me, ours, now, team=()):
	"""The facts the desk needs from one thread. Pure.

	``me``: the mailbox and the desk owner's addresses; ``ours``: the company's email domains;
	``team``: teammates' addresses (including aliases such as accounting@ for Charlotte).
	"We wrote last" means one of ``me`` did, or a teammate did on a thread with anyone outside the company
	(as sender or recipient: they answered or wrote to the customer). A teammate writing last on an
	internal thread is asking us something. Any other company address (info@, notifications@) is a system
	sender: Helpdesk tickets and portal notices, covered by the desk's pipeline, so nothing is owed in Gmail.
	A reply that only says thanks owes nothing; a thread waiting more than 30 days is stale.
	A thread only ``me`` wrote, to nobody but ``me``, is a note to self: a task while it is unread in the inbox.
	"""
	msgs = sorted(thread.get("messages") or [], key=lambda m: int(m.get("internalDate") or 0))
	if not msgs:
		return None
	last = msgs[-1]
	last_h = headers(last)
	name, sender = parseaddr(last_h.get("from", ""))
	sender = sender.lower()
	external = [(m, parseaddr(headers(m).get("from", ""))) for m in msgs]
	external = [(m, n, a.lower()) for m, (n, a) in external if domain(a) not in ours]
	outside_party = bool(external) or any(
		domain(a) not in ours
		for m in msgs
		for _, a in getaddresses([headers(m).get("to", ""), headers(m).get("cc", "")])
		if a
	)
	system_sender = domain(sender) in ours and sender not in me and sender not in team
	people = {
		a.lower()
		for m in msgs
		for k in ("from", "to", "cc", "bcc")
		if headers(m).get(k)
		for _, a in getaddresses([headers(m)[k]])
		if a
	}
	self_note = bool(people) and people <= me
	last_ours = sender in me or (sender in team and outside_party)
	if not last_ours:
		counterpart_name, counterpart = name, sender
	elif external:
		_, counterpart_name, counterpart = external[-1]
	else:  # we started it and nobody outside has answered: the counterpart is who we wrote to
		to = [(n, a.lower()) for n, a in getaddresses([last_h.get("to", ""), last_h.get("cc", "")]) if a]
		to = [p for p in to if p[1] not in me]
		outside = [p for p in to if domain(p[1]) not in ours] or to
		counterpart_name, counterpart = outside[0] if outside else ("", "")
	automated = (
		system_sender
		or (not counterpart)
		or any(is_automated(m, a) for m, _, a in external)
		or (bool(counterpart) and is_automated({}, counterpart))
	)
	last_at = datetime.fromtimestamp(int(last.get("internalDate") or 0) / 1000, tz=UTC)
	age = (now - last_at).total_seconds() / 86400
	labels = {lb for m in msgs for lb in m.get("labelIds") or []}
	if self_note:
		counterpart_name, counterpart, automated = "", "", False
		state = "note" if {"INBOX", "UNREAD"} <= labels else "none"
	elif not last_ours:
		owed = "INBOX" in labels and not is_ack(last.get("snippet"), name)
		state = "reply" if owed else "none"
	else:
		state = "stale" if age > STALE_DAYS else "waiting" if age >= WAIT_DAYS else "recent"
	return {
		"id": thread["id"],
		"subject": (headers(msgs[0]).get("subject") or "").strip(),
		"snippet": last.get("snippet") or "",
		"counterpart": counterpart,
		"counterpart_name": (counterpart_name or "").strip().strip('"'),
		"last_at": last_at.isoformat(timespec="seconds"),
		"age_days": age,
		"state": state,
		"automated": automated,
		"labels": labels,
		"message_id": last.get("id"),
		"rfc_message_id": last_h.get("message-id"),
		"rfc_ids": sorted({(headers(m).get("message-id") or "").strip().lower() for m in msgs} - {""}),
	}


def load_directory():
	"""Customer / supplier / lead by email and by (non-generic) domain. Cached for an hour."""
	cache = frappe.cache()
	hit = cache.get_value("kevins_desk:directory")
	if hit:
		return hit
	emails, domains = {}, {}
	ce, dl = frappe.qb.DocType("Contact Email"), frappe.qb.DocType("Dynamic Link")
	rows = (
		frappe.qb.from_(ce)
		.join(dl)
		.on((dl.parent == ce.parent) & (dl.parenttype == "Contact"))
		.select(ce.email_id, dl.link_doctype, dl.link_name)
		.where(dl.link_doctype.isin(["Customer", "Supplier"]))
		.limit(20000)
		.run(as_dict=True)
	)
	leads = frappe.get_all(
		"Lead",
		filters={"email_id": ["is", "set"], "status": ["!=", "Converted"]},
		fields=["name", "email_id", "company_name", "lead_name"],
		limit_page_length=5000,
	)
	for r in [*rows, *({"email_id": x.email_id, "link_doctype": "Lead", "link_name": x.name} for x in leads)]:
		address = (r.get("email_id") or "").strip().lower()
		if "@" not in address:
			continue
		entry = [r["link_doctype"], r["link_name"]]
		# a customer wins over a supplier or lead sharing the same address or domain
		if address not in emails or entry[0] == "Customer":
			emails[address] = entry
		d = domain(address)
		if d not in GENERIC_DOMAINS and (d not in domains or entry[0] == "Customer"):
			domains[d] = entry
	data = {"emails": emails, "domains": domains}
	cache.set_value("kevins_desk:directory", data, expires_in_sec=DIRECTORY_TTL)
	return data


def who(address, team, directory, ours):
	"""(who, link) for a counterpart: team / customer / supplier / lead / internal / unknown."""
	address = (address or "").lower()
	if address in team:
		return "team", None
	match = directory["emails"].get(address) or directory["domains"].get(domain(address))
	if domain(address) in ours:
		return "internal", None
	if match:
		return match[0].lower(), {"dt": match[0], "name": match[1], "url": desk_url(match[0], match[1])}
	return "unknown", None


def gmail_url(mailbox, thread_id):
	return f"https://mail.google.com/mail/?authuser={mailbox}#all/{thread_id}"


def to_item(info, mailbox, team, directory, ours):
	note = info["state"] == "note"
	kind, link = ("self", None) if note else who(info["counterpart"], team, directory, ours)
	title = info["subject"] or "(no subject)"
	stack, hat, topic = thread_stack({"title": title, "snippet": info["snippet"], "who": kind})
	days = int(info["age_days"])
	party = (
		("Note to self" if note else None)
		or (team.get(info["counterpart"]) or {}).get("name")
		or (link and link["name"])
		or info["counterpart_name"]
	)
	return {
		"id": f"gmail:{mailbox}:{info['id']}",
		"dt": "Gmail",
		"name": info["id"],
		"kind": info["state"],
		"mailbox": mailbox,
		"title": title,
		"party": party or info["counterpart"],
		"party_link": link,
		"who": kind,
		"email": info["counterpart"],
		"date": info["last_at"][:10],
		"last_at": info["last_at"],
		"age_days": days,
		"snippet": info["snippet"][:200],
		"amount": None,
		"status": {"reply": "Needs reply", "note": "Note to self"}.get(info["state"], f"Waiting {days}d"),
		"flag": "late" if info["age_days"] >= LATE[info["state"]] else None,
		"url": gmail_url(mailbox, info["id"]),
		"hat": hat,
		"stack": stack,
		"topic": topic,
		"message_id": info["message_id"],
		"rfc_message_id": info["rfc_message_id"],
		"rfc_ids": info["rfc_ids"],  # internal: merge_copies matches mailboxes on these, then drops them
	}


def wanted_labels(info, topic):
	if info["automated"] or info.get("done") or info["state"] not in ("reply", "waiting"):
		return set()
	want = {"@Action"} if info["state"] == "reply" else {"@Waiting"}
	if topic == "quote":
		want.add("@Quote")
	return want


def thread_cache_key(mailbox):
	return f"kevins_desk:threads:{mailbox}"


def fetch_threads(gm, mailbox, listed):
	"""Threads for listed ids ({id: historyId}, in order), reading from Gmail only what changed.

	A thread whose historyId matches the cached copy is not read again (Gmail bumps historyId on any new
	message or label change). A thread Gmail would not return (throttled, or gone) falls back to its last
	cached copy; those ids come back as ``stale`` so their labels are left alone this run.
	"""
	cache = frappe.cache()
	saved = cache.get_value(thread_cache_key(mailbox))
	saved = saved if isinstance(saved, dict) else {}
	keep, need = {}, []
	for tid, history in listed.items():
		hit = saved.get(tid)
		if history and isinstance(hit, dict) and hit.get("h") == history:
			keep[tid] = hit
		else:
			need.append(tid)
	for t in gm.threads(need):
		keep[t["id"]] = {"h": listed.get(t["id"]), "t": t}
	stale = set()
	for tid in need:
		if tid not in keep and isinstance(saved.get(tid), dict):
			keep[tid] = saved[tid]
			stale.add(tid)
	cache.set_value(
		thread_cache_key(mailbox),
		{k: v for k, v in keep.items() if v.get("h")},
		expires_in_sec=THREAD_CACHE_TTL,
	)
	return [keep[tid]["t"] for tid in listed if tid in keep], stale


def list_ids(gm, mailbox, label_ids, scope):
	"""{thread id: historyId} for the inbox slice, sent mail and the desk's labels; the cached ids if throttled."""
	inbox_q, inbox_limit = SCOPES.get(scope) or SCOPES[DEFAULT_SCOPE]
	try:
		found = gm.list_threads(inbox_q, limit=inbox_limit) + gm.list_threads(SENT_Q, limit=PER_QUERY)
		for name in ("@Action", "@Waiting"):
			found += gm.list_threads(label_ids=[label_ids[name]], limit=PER_QUERY)
	except GmailQuotaError:
		saved = frappe.cache().get_value(thread_cache_key(mailbox))
		return dict.fromkeys(saved if isinstance(saved, dict) else ())
	listed = {}
	for t in found:
		listed[t["id"]] = listed.get(t["id"]) or t.get("historyId")
	return listed


def ingest(gm, mailbox, me, ours, team, directory, now, scope=DEFAULT_SCOPE, done=None, stats=None):
	"""Items for one mailbox, and how many threads had labels changed.

	done: {(mailbox, thread_id): message_id} of threads marked done (done.marks()).
	stats: a dict to fill with "stale" (threads shown from the last read) and "labels_pending" (label
	changes left for the next run) when Gmail throttles.
	"""
	done = done or {}
	label_ids = gm.ensure_labels()
	names = {v: k for k, v in label_ids.items()}
	threads, stale = fetch_threads(gm, mailbox, list_ids(gm, mailbox, label_ids, scope))
	items, changed, pending = [], 0, 0
	for thread in threads:
		info = read_thread(thread, me, ours, now, team)
		if not info:
			continue
		mark = done.get((mailbox, info["id"]))
		info["done"] = bool(mark) and mark == info["message_id"]
		item = (
			None
			if info["automated"] or info["done"] or info["state"] not in OWED
			else to_item(info, mailbox, team, directory, ours)
		)
		if item and item["who"] == "unknown" and is_cold(item["title"], info["snippet"]):
			item, info["automated"] = None, True  # a cold pitch: no item, and @Action/@Waiting come off
		have = {names[lb] for lb in info["labels"] if lb in names}
		want = wanted_labels(info, item and item["topic"])
		add = sorted(want - have)
		remove = sorted(({"@Action", "@Waiting"} - want) & have)
		if (add or remove) and (gm.throttled or info["id"] in stale):
			pending += 1  # Gmail is throttling (or this copy is old): the next run catches up
		elif add or remove:
			try:
				gm.modify_thread(info["id"], add=add, remove=remove)
				changed += 1
			except GmailQuotaError:
				pending += 1
			except GmailError:
				frappe.log_error(title=f"Kevin's Desk: labelling a {mailbox} thread failed")
		if item:
			items.append(item)
	if gm.throttled:
		frappe.log_error(
			title=f"Kevin's Desk: Gmail rate limit for {mailbox}",
			message=(
				f"Gmail throttled {mailbox} (quota per user per minute). {len(stale)} thread(s) shown from the "
				f"last read and {pending} label change(s) left for the next run; nothing is lost."
			),
		)
	if stats is not None:
		stats.update(stale=len(stale), labels_pending=pending)
	return items, changed


def merge_copies(items, owner=""):
	"""One item per conversation, however many of the desk's mailboxes hold a copy. Pure.

	A reply from kevins@ with sales@ in cc lands in both mailboxes as two Gmail threads with different ids;
	the copies share the messages' Message-ID headers. Items sharing any Message-ID are one conversation:
	the copy with the newest message stays (the owner's own mailbox on a tie) and lists the others in
	``copies`` so Done can hide every copy. ``rfc_ids`` is dropped from every item.
	"""
	groups = []  # [Message-IDs, items]
	for it in items:
		ids = set(it.pop("rfc_ids", None) or ())
		hits = [g for g in groups if ids & g[0]]
		if not hits:
			groups.append([ids, [it]])
			continue
		first = hits[0]
		for g in hits[1:]:
			first[0] |= g[0]
			first[1] += g[1]
			groups.remove(g)
		first[0] |= ids
		first[1].append(it)
	out = []
	for _ids, group in groups:
		group.sort(key=lambda x: (x["last_at"], x["mailbox"] == owner), reverse=True)
		keep, rest = group[0], group[1:]
		if rest:
			keep = dict(
				keep,
				copies=[
					{"id": x["id"], "mailbox": x["mailbox"], "message_id": x["message_id"]} for x in rest
				],
			)
		out.append(keep)
	return out


def build(owner, team, now=None, done=None):
	"""Threads from every connected mailbox, and each mailbox's state (no tokens in the output).

	done: {(mailbox, thread_id): message_id} of threads marked done (done.marks()); they are left out.
	The same conversation in two mailboxes is one item (merge_copies).
	"""
	now = now or datetime.now(UTC)
	rows = mailboxes.rows()
	ours = {domain(owner)} | {domain(r["mailbox"]) for r in rows}
	out = {"mailboxes": [], "threads": []}
	directory = None
	for row in rows:
		st = mailboxes.status(row, owner)
		entry = {k: st.get(k) for k in ("mailbox", "label", "state", "error", "redirect_uri")}
		if st["state"] == "connected":
			try:
				gm = Gmail(st["auth_header"])
				actual = (gm.call("GET", "/profile").get("emailAddress") or "").lower()
				if actual != row["mailbox"]:
					entry.update(
						state="wrong_account", error=f"Connected as {actual}; reconnect as {row['mailbox']}"
					)
				else:
					directory = directory or load_directory()
					me = {row["mailbox"], owner.lower()}
					threads, changed = ingest(
						gm,
						row["mailbox"],
						me,
						ours,
						team,
						directory,
						now,
						row.get("scope") or DEFAULT_SCOPE,
						done,
					)
					out["threads"] += threads
					entry.update(threads=len(threads), labels_changed=changed)
					if gm.throttled:
						entry["note"] = (
							"Gmail rate limit: some threads from the last read; labels catch up next run"
						)
			except GmailQuotaError:
				# throttled before anything could be read: still connected, nothing to reconnect
				entry.update(threads=0, note="Gmail rate limit: skipped this run, retrying in 10 minutes")
			except Exception as e:
				frappe.log_error(title=f"Kevin's Desk: Gmail {row['mailbox']} failed")
				entry.update(state="error", error=str(e)[:200])
		out["mailboxes"].append(entry)
	out["threads"] = merge_copies(out["threads"], (owner or "").lower())
	return out
