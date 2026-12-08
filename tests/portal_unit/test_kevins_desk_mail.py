"""Kevin's Desk Phase 3: the Gmail client's limits, thread state and labels, mailboxes, ranking, warm job."""

import ast
import types
import unittest
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

from test_services import Record, load_service

from illumenate_lighting.kevins_desk import gmail, ranking, schedule

REPO = Path(__file__).resolve().parents[2]
PKG = "illumenate_lighting.kevins_desk"
OWNER = "kevins@illumenate.example"
OURS = {"illumenate.example"}
ME = {"sales@illumenate.example", OWNER}
NOW = datetime(2026, 11, 20, 18, 0, tzinfo=UTC)
TEAM = {"jay@illumenate.example": {"key": "jay", "name": "Jay", "owns": "sales calls"}}
DIRECTORY = {
	"emails": {"buyer@acme.example": ["Customer", "Acme"], "pm@gmail.com": ["Lead", "LEAD-9"]},
	"domains": {"acme.example": ["Customer", "Acme"], "tapeco.example": ["Supplier", "Tape Co"]},
}
LABEL_IDS = {"@Action": "L1", "@Waiting": "L2", "@Quote": "L3"}


def msg(
	sender, days_ago, to="kevins@illumenate.example", subject="Hello", labels=("INBOX",), extra=None, mid="m"
):
	headers = [
		{"name": "From", "value": sender},
		{"name": "To", "value": to},
		{"name": "Subject", "value": subject},
		{"name": "Message-ID", "value": f"<{mid}@mail>"},
	]
	headers += [{"name": k, "value": v} for k, v in (extra or {}).items()]
	at = NOW - timedelta(days=days_ago)
	return {
		"id": mid,
		"internalDate": str(int(at.timestamp() * 1000)),
		"labelIds": list(labels),
		"snippet": f"snippet {mid}",
		"payload": {"headers": headers},
	}


def thread(tid, *messages):
	return {"id": tid, "messages": list(messages)}


class FakeSession:
	"""Records Gmail calls; answers labels, thread lists and threads from canned data."""

	def __init__(
		self, threads=(), labels=None, profile="sales@illumenate.example", history=None, throttle=None
	):
		self.headers, self.calls = {}, []
		self.threads = {t["id"]: t for t in threads}
		self.labels = [{"name": n, "id": i} for n, i in (labels if labels is not None else LABEL_IDS).items()]
		self.profile = profile
		self.history = history or {}  # thread id -> historyId in thread lists
		self.throttle = throttle  # (method, path) -> True to answer Gmail's per-user quota 403

	def request(self, method, url, timeout=None, params=None, json=None):
		path = url.replace(gmail.API, "")
		self.calls.append((method, path, params, json))
		if self.throttle and self.throttle(method, path):
			text = "Quota exceeded for quota metric 'Total Query Cost' and limit 'Units per minute per user'"
			return types.SimpleNamespace(
				status_code=403, content=b"x", json=lambda: {}, text=text, headers={}
			)
		body = {}
		if path == "/labels" and method == "GET":
			body = {"labels": self.labels}
		elif path == "/labels":
			made = {"name": json["name"], "id": "NEW-" + json["name"]}
			self.labels.append(made)
			body = made
		elif path == "/profile":
			body = {"emailAddress": self.profile}
		elif path == "/threads":
			body = {"threads": [{"id": t, "historyId": self.history.get(t)} for t in self.threads]}
		elif path.startswith("/threads/") and path.endswith("/modify"):
			body = {}
		elif path.startswith("/threads/"):
			if path.split("/")[2] not in self.threads:
				return types.SimpleNamespace(status_code=404, content=b"x", json=lambda: {}, text="not found")
			body = self.threads[path.split("/")[2]]
		return types.SimpleNamespace(status_code=200, content=b"x", json=lambda: body, text="")

	def modifies(self):
		return {p.split("/")[2]: j for m, p, _, j in self.calls if p.endswith("/modify")}

	def reads(self):
		return [p.split("/")[2] for m, p, _, _j in self.calls if m == "GET" and p.count("/") == 2]


class GmailClientLimits(unittest.TestCase):
	def test_the_client_has_no_way_to_send_trash_delete_or_archive(self):
		src = (REPO / "illumenate_lighting/kevins_desk/gmail.py").read_text(encoding="utf-8")
		strings = [
			n.value
			for n in ast.walk(ast.parse(src))
			if isinstance(n, ast.Constant) and isinstance(n.value, str)
		]
		for word in ("/send", "trash", "/delete", "batchDelete", "batchModify", "/messages/", "/drafts/send"):
			self.assertFalse(
				[s for s in strings if word in s and not s.startswith(("A deliberately", "Add/remove"))], word
			)
		self.assertNotIn('"DELETE"', src)
		self.assertNotIn('"PUT"', src)

	def test_only_the_desks_own_labels_can_change(self):
		gm = gmail.Gmail({"Authorization": "Bearer t"}, session=FakeSession())
		gm.ensure_labels()
		for bad in ("INBOX", "UNREAD", "TRASH", "SPAM", "STARRED", "Label_123"):
			with self.subTest(bad=bad):
				with self.assertRaises(gmail.GmailError):
					gm.modify_thread("t1", remove=[bad])
				with self.assertRaises(gmail.GmailError):
					gm.modify_thread("t1", add=[bad])
		gm.modify_thread("t1", add=["@Action"], remove=["@Waiting"])
		self.assertEqual(gm.session.modifies(), {"t1": {"addLabelIds": ["L1"], "removeLabelIds": ["L2"]}})

	def test_missing_labels_are_created(self):
		gm = gmail.Gmail({}, session=FakeSession(labels={"@Action": "L1"}))
		self.assertEqual(
			gm.ensure_labels(), {"@Action": "L1", "@Waiting": "NEW-@Waiting", "@Quote": "NEW-@Quote"}
		)

	def test_threads_reads_metadata_only_and_skips_failures(self):
		s = FakeSession(threads=[thread("a", msg("x@acme.example", 1))])
		gm = gmail.Gmail({}, session=s)
		got = gm.threads(["a", "a", "missing"])
		self.assertEqual([t["id"] for t in got], ["a"])
		params = next(p for m, path, p, _ in s.calls if path == "/threads/a")
		self.assertEqual(params["format"], "metadata")


@contextmanager
def mail_module(rows=(), statuses=None):
	mb = types.ModuleType(PKG + ".mailboxes")
	mb.rows = MagicMock(return_value=list(rows))
	mb.status = MagicMock(
		side_effect=lambda row, owner: dict(row, **(statuses or {}).get(row["mailbox"], {}))
	)
	pipe = types.ModuleType(PKG + ".pipeline")
	pipe.desk_url = lambda dt, name: f"/desk/{dt.lower().replace(' ', '-')}/{name}"
	extras = {
		PKG + ".mailboxes": mb,
		PKG + ".pipeline": pipe,
		PKG + ".gmail": gmail,
		PKG + ".ranking": ranking,
	}
	with load_service(PKG + ".mail", extras) as (mail, frappe):
		frappe.log_error = MagicMock()
		yield mail, frappe, mb


class ThreadState(unittest.TestCase):
	def read(self, t):
		with mail_module() as (mail, _, _mb):
			return mail.read_thread(t, ME, OURS, NOW, TEAM)

	def test_customer_wrote_last_in_the_inbox_needs_a_reply(self):
		info = self.read(
			thread(
				"t",
				msg("Kevin <kevins@illumenate.example>", 5, labels=("SENT",), mid="a"),
				msg('"Bo Byer" <Buyer@Acme.example>', 1, mid="b"),
			)
		)
		self.assertEqual(
			(info["state"], info["counterpart"], info["counterpart_name"]),
			("reply", "buyer@acme.example", "Bo Byer"),
		)
		self.assertEqual((info["message_id"], info["rfc_message_id"]), ("b", "<b@mail>"))
		self.assertFalse(info["automated"])

	def test_customer_wrote_last_but_archived_is_handled(self):
		self.assertEqual(self.read(thread("t", msg("buyer@acme.example", 1, labels=())))["state"], "none")

	def test_we_wrote_last_three_or_more_days_ago_is_waiting(self):
		info = self.read(
			thread(
				"t",
				msg("buyer@acme.example", 9, mid="a"),
				msg("kevins@illumenate.example", 4, to="buyer@acme.example", labels=("SENT",), mid="b"),
			)
		)
		self.assertEqual((info["state"], info["counterpart"]), ("waiting", "buyer@acme.example"))
		self.assertEqual(
			self.read(thread("t", msg("kevins@illumenate.example", 1, to="buyer@acme.example")))["state"],
			"recent",
		)

	def test_a_thread_we_started_waits_on_who_we_wrote_to(self):
		info = self.read(
			thread("t", msg("kevins@illumenate.example", 5, to="Jay <jay@illumenate.example>, pm@gmail.com"))
		)
		self.assertEqual((info["state"], info["counterpart"]), ("waiting", "pm@gmail.com"))

	def test_a_colleague_answering_a_customer_counts_as_us(self):
		info = self.read(
			thread(
				"t",
				msg("buyer@acme.example", 6, mid="a"),
				msg("jay@illumenate.example", 4, to="buyer@acme.example", mid="b"),
			)
		)
		self.assertEqual((info["state"], info["counterpart"]), ("waiting", "buyer@acme.example"))

	def test_a_colleague_asking_internally_needs_our_reply(self):
		info = self.read(thread("t", msg("Jay <jay@illumenate.example>", 0.5, to="sales@illumenate.example")))
		self.assertEqual((info["state"], info["counterpart"]), ("reply", "jay@illumenate.example"))

	def test_automated_mail_is_recognised(self):
		cases = {
			"list header": msg("news@acme.example", 1, extra={"List-Unsubscribe": "<mailto:x>"}),
			"bulk": msg("buyer@acme.example", 1, extra={"Precedence": "bulk"}),
			"auto-submitted": msg("buyer@acme.example", 1, extra={"Auto-Submitted": "auto-replied"}),
			"no-reply sender": msg("no-reply@vendor.example", 1),
			"notifications sender": msg("notifications@vendor.example", 1),
			"skipped domain": msg("builds@mail.github.com", 1),
			"google": msg("calendar-notification@google.com", 1),
		}
		for label, m in cases.items():
			with self.subTest(label):
				self.assertTrue(self.read(thread("t", m))["automated"])
		self.assertFalse(self.read(thread("t", msg("Auto Parts <sales@autoparts.example>", 1)))["automated"])

	def test_a_note_to_self_is_a_task_while_unread_in_the_inbox(self):
		def note(labels, to=OWNER, cc=None):
			extra = {"Cc": cc} if cc else None
			return thread(
				"n", msg(f"Kevin <{OWNER}>", 2, to=to, subject="CALL JAY", labels=labels, extra=extra)
			)

		info = self.read(note(("INBOX", "UNREAD", "SENT")))
		self.assertEqual((info["state"], info["counterpart"], info["automated"]), ("note", "", False))
		self.assertEqual(self.read(note(("INBOX", "SENT")))["state"], "none")  # read: handled
		self.assertEqual(self.read(note(("SENT", "UNREAD")))["state"], "none")  # archived: handled
		self.assertEqual(  # the desk's other mailbox counts as me
			self.read(note(("INBOX", "UNREAD"), to="sales@illumenate.example"))["state"], "note"
		)
		self.assertNotEqual(  # anyone else on it makes it a conversation, not a note
			self.read(note(("INBOX", "UNREAD"), cc="jay@illumenate.example"))["state"], "note"
		)
		self.assertEqual(
			self.read(note(("INBOX", "UNREAD"), to="buyer@acme.example"))["counterpart"], "buyer@acme.example"
		)


def said(message, snippet):
	message["snippet"] = snippet
	return message


class NoiseRules(unittest.TestCase):
	"""Real shapes from the first live run (Nov 23): what is owed, and what is noise."""

	def read(self, t, team=TEAM):
		with mail_module() as (mail, _, _mb):
			return mail.read_thread(t, ME, OURS, NOW, team)

	def test_jay_writing_to_a_customer_from_sales_is_waiting_on_the_customer(self):
		info = self.read(
			thread(
				"t", msg("Jay <jay@illumenate.example>", 1, to="kelly@life.example, sales@illumenate.example")
			)
		)
		self.assertEqual(
			(info["state"], info["counterpart"], info["automated"]), ("recent", "kelly@life.example", False)
		)
		info = self.read(thread("t", msg("jay@illumenate.example", 5, to="kelly@life.example")))
		self.assertEqual(info["state"], "waiting")

	def test_company_system_senders_owe_nothing(self):
		for sender in (
			"info@illumenate.example",
			"Jared Payne <info@illumenate.example>",
			"notifications@illumenate.example",
		):
			with self.subTest(sender=sender):
				info = self.read(thread("t", msg(sender, 0.5, subject="Ticket 0185 reopened")))
				self.assertTrue(info["automated"])

	def test_accounting_alias_is_charlotte_not_a_system(self):
		team = dict(TEAM, **{"accounting@illumenate.example": {"key": "charlotte", "name": "Charlotte"}})
		info = self.read(
			thread(
				"t", said(msg("accounting@illumenate.example", 1), "What is the project name for invoice 24?")
			),
			team,
		)
		self.assertEqual((info["state"], info["automated"]), ("reply", False))

	def test_a_thank_you_owes_nothing_but_a_thanks_with_a_request_does(self):
		acks = {
			"esther": (
				"Esther <esther@gl.example>",
				"Thank you so much, Kevin! ------------- Thanks&amp;Best regards! Esther Guo International Sales",
			),
			"lenny": (
				"Lenny Halvorsen <lenny@desco.example>",
				"Thank you, Kevin. -Lenny Sent from my iPhone On Nov 18, 2026, at 5:26 PM",
			),
			"shine": (
				"shine@blueview.example",
				"Hi Kevin, Thank you so much! Best regards. Shine Quick Holiday Reminder No orders",
			),
			"britian": (
				"Britian Whitley <b@backcountry.example>",
				"Awesome, thank you all for making this happen? Britian Whitley | Backcountry Electric",
			),
		}
		for key, (sender, snippet) in acks.items():
			with self.subTest(key):
				self.assertEqual(self.read(thread("t", said(msg(sender, 1), snippet)))["state"], "none")
		owed = {
			"benj": (
				"Benjamin Dunn <benj@sound.example>",
				"Thanks Kevin! Here is what I am up against. See attached. Half moon cabinet toe kick light has to be Lutron",
			),
			"kelly": (
				"Kelly <kelly@life.example>",
				"Thanks for that Jay. What does shipping time look like from time of order? Reach out anytime",
			),
			"ron": (
				"Ron <ron@tda.example>",
				"This is fine for short term Kevin and thank you for the help getting us something",
			),
		}
		for key, (sender, snippet) in owed.items():
			with self.subTest(key):
				self.assertEqual(self.read(thread("t", said(msg(sender, 1), snippet)))["state"], "reply")

	def test_vendor_system_subdomains_are_automated(self):
		for sender in ("feedback@service.alibaba.com", "credit@notice.alibaba.com"):
			with self.subTest(sender=sender):
				self.assertTrue(self.read(thread("t", msg(sender, 1)))["automated"])

	def test_waiting_more_than_30_days_is_stale(self):
		info = self.read(
			thread("t", msg("kevins@illumenate.example", 31, to="buyer@acme.example", labels=("SENT", "L2")))
		)
		self.assertEqual(info["state"], "stale")

	def test_cold_pitches_from_unknown_senders_are_dropped_and_unlabelled(self):
		s_ = FakeSession(
			threads=[
				thread(
					"kent",
					said(
						msg(
							"kent@woojong.example",
							1,
							subject="Special Promotion - Great Price",
							labels=("INBOX", "L1"),
						),
						"Hope you are doing well! We are running a special promotion",
					),
				),
				thread(
					"fair",
					said(
						msg("us01@lumiland.example", 1, subject="ilLumenate x Lumiland"),
						"We would like to invite you to the Hong Kong International Lighting Fair",
					),
				),
				thread(
					"acme",
					said(
						msg("buyer@acme.example", 1, subject="New products for the lobby?"),
						"Can you quote your new products for the lobby?",
					),
				),
			]
		)
		with mail_module() as (mail, _, _mb):
			items, _changed = mail.ingest(
				gmail.Gmail({}, session=s_), "sales@illumenate.example", ME, OURS, TEAM, DIRECTORY, NOW
			)
		self.assertEqual(
			[i["name"] for i in items], ["acme"]
		)  # a known customer saying "new products" is still owed
		self.assertEqual(s_.modifies()["kent"], {"addLabelIds": [], "removeLabelIds": ["L1"]})


class TeamAliases(unittest.TestCase):
	def test_accounting_resolves_to_charlotte(self):
		with load_service(PKG + ".team") as (team, frappe):
			frappe.db.get_value.side_effect = lambda dt, filters, field: {
				"jay@%": "jay@illumenate.example",
				"charlotte@%": "charlotte@illumenate.example",
			}.get(filters["name"][1])
			out = team.resolve()
		self.assertEqual(out["accounting@illumenate.example"]["name"], "Charlotte")
		self.assertIs(out["accounting@illumenate.example"], out["charlotte@illumenate.example"])
		self.assertNotIn("ryanb@illumenate.example", out)


class Ingest(unittest.TestCase):
	def run_ingest(self, threads):
		s = FakeSession(threads=threads)
		with mail_module() as (mail, _, _mb):
			items, changed = mail.ingest(
				gmail.Gmail({}, session=s), "sales@illumenate.example", ME, OURS, TEAM, DIRECTORY, NOW
			)
		return items, changed, s

	def test_labels_follow_the_thread_state_and_only_ours_change(self):
		threads = [
			thread("reply", msg("buyer@acme.example", 3, subject="Re: lobby", labels=("INBOX", "L2"))),
			thread("quote", msg("new@studio.example", 0.2, subject="RFQ for 40 coves")),
			thread(
				"waiting", msg("kevins@illumenate.example", 5, to="buyer@acme.example", labels=("SENT", "L1"))
			),
			thread(
				"recent", msg("kevins@illumenate.example", 1, to="buyer@acme.example", labels=("SENT", "L1"))
			),
			thread("auto", msg("news@acme.example", 1, labels=("INBOX", "L1"), extra={"List-Id": "x"})),
			thread("done", msg("buyer@acme.example", 2, labels=("L1", "L3"))),
		]
		items, changed, s = self.run_ingest(threads)
		self.assertEqual(
			s.modifies(),
			{
				"reply": {"addLabelIds": ["L1"], "removeLabelIds": ["L2"]},
				"quote": {"addLabelIds": ["L1", "L3"], "removeLabelIds": []},
				"waiting": {"addLabelIds": ["L2"], "removeLabelIds": ["L1"]},
				"recent": {"addLabelIds": [], "removeLabelIds": ["L1"]},
				"auto": {"addLabelIds": [], "removeLabelIds": ["L1"]},
				"done": {"addLabelIds": [], "removeLabelIds": ["L1"]},  # @Quote is never removed
			},
		)
		self.assertEqual(changed, 6)
		self.assertEqual(sorted(i["name"] for i in items), ["quote", "reply", "waiting"])
		self.assertFalse(
			[c for c in s.calls if c[0] == "POST" and not c[1].endswith("/modify")]
		)  # labels existed

	def test_items_carry_who_stack_link_and_threading_ids(self):
		items, _, _s = self.run_ingest(
			[
				thread("reply", msg("buyer@acme.example", 3, subject="Lobby coves", mid="m9")),
				thread("tape", msg("orders@tapeco.example", 1, subject="Your order shipped")),
				thread(
					"jay",
					msg(
						"jay@illumenate.example",
						0.5,
						to="sales@illumenate.example",
						subject="Can you review?",
					),
				),
				thread("late", msg("pm@gmail.com", 0.5, subject="Coves arrived damaged")),
			]
		)
		got = {i["name"]: i for i in items}
		r = got["reply"]
		self.assertEqual(
			(r["who"], r["party"], r["party_link"]["url"], r["stack"], r["hat"], r["flag"]),
			("customer", "Acme", "/desk/customer/Acme", 2, "sales", "late"),
		)
		self.assertEqual(
			(r["message_id"], r["rfc_message_id"], r["status"]), ("m9", "<m9@mail>", "Needs reply")
		)
		self.assertEqual(
			r["url"], "https://mail.google.com/mail/?authuser=sales@illumenate.example#all/reply"
		)
		self.assertEqual(
			(got["tape"]["who"], got["tape"]["stack"], got["tape"]["hat"]), ("supplier", 3, "ops")
		)
		self.assertEqual((got["jay"]["who"], got["jay"]["party"], got["jay"]["stack"]), ("team", "Jay", 5))
		self.assertEqual(
			(got["late"]["who"], got["late"]["stack"], got["late"]["topic"]), ("lead", 1, "risk")
		)

	def test_unread_notes_to_self_are_items_ranked_by_what_they_say(self):
		def note(tid, subject, labels=("INBOX", "UNREAD", "SENT")):
			return thread(tid, msg(OWNER, 9, to=OWNER, subject=subject, labels=labels, mid=tid))

		items, changed, s = self.run_ingest(
			[
				note("sales", "JAMES GARRETT EXTRUSION ORDER"),
				note("risk", "12 ENDCAPS TO OBSIDIAN ASAP"),
				note("systems", "Fix the QuickBooks sync for Blueview"),
				note("read", "Already read", labels=("INBOX", "SENT")),
			]
		)
		got = {i["name"]: i for i in items}
		self.assertEqual(sorted(got), ["risk", "sales", "systems"])
		n = got["sales"]
		self.assertEqual(
			(n["who"], n["party"], n["party_link"], n["status"], n["kind"], n["email"]),
			("self", "Note to self", None, "Note to self", "note", ""),
		)
		self.assertEqual((n["stack"], n["hat"], n["flag"], n["message_id"]), (2, "sales", "late", "sales"))
		self.assertEqual((got["risk"]["stack"], got["systems"]["stack"]), (1, 6))
		self.assertEqual((s.modifies(), changed), ({}, 0))  # no @Action/@Waiting, nothing marked read

	def test_a_thread_marked_done_stays_hidden_until_a_new_message(self):
		threads = [
			thread("seen", msg("buyer@acme.example", 2, subject="Lobby", labels=("INBOX", "L1"), mid="m1")),
			thread(
				"moved",
				msg("kevins@illumenate.example", 5, to="buyer@acme.example", labels=("SENT", "L2"), mid="m2"),
				msg("buyer@acme.example", 1, subject="Re: Lobby", labels=("INBOX",), mid="m3"),
			),
			thread("open", msg("buyer@acme.example", 2, subject="Coves", labels=("INBOX",), mid="m4")),
		]
		done = {
			("sales@illumenate.example", "seen"): "m1",  # still the last message: hidden
			("sales@illumenate.example", "moved"): "m2",  # they wrote since: back on the list
			("kevins@illumenate.example", "open"): "m4",  # another mailbox's thread with the same id
		}
		s = FakeSession(threads=threads)
		with mail_module() as (mail, _, _mb):
			items, _changed = mail.ingest(
				gmail.Gmail({}, session=s),
				"sales@illumenate.example",
				ME,
				OURS,
				TEAM,
				DIRECTORY,
				NOW,
				done=done,
			)
		self.assertEqual(sorted(i["name"] for i in items), ["moved", "open"])
		self.assertEqual(s.modifies()["seen"], {"addLabelIds": [], "removeLabelIds": ["L1"]})
		self.assertEqual(s.modifies()["moved"], {"addLabelIds": ["L1"], "removeLabelIds": ["L2"]})

	def test_build_passes_the_done_threads_to_every_mailbox(self):
		rows = [{"mailbox": "sales@illumenate.example", "label": "sales@"}]
		statuses = {"sales@illumenate.example": {"state": "connected", "auth_header": {"Authorization": "B"}}}
		s = FakeSession(threads=[thread("t", msg("buyer@acme.example", 1, mid="m1"))])
		with mail_module(rows, statuses) as (mail, _frappe, _mb):
			mail.Gmail = lambda header: gmail.Gmail(header, session=s)
			mail.load_directory = MagicMock(return_value=DIRECTORY)
			out = mail.build(OWNER, TEAM, NOW, done={("sales@illumenate.example", "t"): "m1"})
		self.assertEqual(out["threads"], [])
		self.assertEqual(out["mailboxes"][0]["threads"], 0)


class GmailQuota(unittest.TestCase):
	"""Gmail meters each mailbox per minute: retry briefly, then stop, and only read what changed."""

	def setUp(self):
		self.sleeps = []
		self._sleep, gmail.time.sleep = gmail.time.sleep, self.sleeps.append

	def tearDown(self):
		gmail.time.sleep = self._sleep

	def test_a_throttled_call_waits_and_retries(self):
		left = [2]

		def throttle(method, path):
			left[0] -= 1
			return left[0] >= 0

		gm = gmail.Gmail({}, session=FakeSession(throttle=throttle))
		self.assertEqual(gm.call("GET", "/profile"), {"emailAddress": "sales@illumenate.example"})
		self.assertEqual(self.sleeps, [2, 4])
		self.assertFalse(gm.throttled)

	def test_retry_after_is_honoured_but_capped(self):
		r = types.SimpleNamespace(headers={"Retry-After": "120"})
		self.assertEqual(gmail.retry_after(r, 0), gmail.MAX_WAIT)
		self.assertEqual(gmail.retry_after(types.SimpleNamespace(headers={"Retry-After": "3"}), 0), 3)

	def test_other_403s_are_not_retried(self):
		def refuse(method, path):
			return True

		s = FakeSession(throttle=refuse)
		s.request = lambda *a, **k: types.SimpleNamespace(status_code=403, content=b"x", text="forbidden")
		gm = gmail.Gmail({}, session=s)
		with self.assertRaises(gmail.GmailError) as e:
			gm.call("GET", "/profile")
		self.assertNotIsInstance(e.exception, gmail.GmailQuotaError)
		self.assertEqual(self.sleeps, [])

	def test_once_throttled_reads_stop(self):
		s = FakeSession(
			threads=[thread(t, msg("x@acme.example", 1)) for t in "abcdef"],
			throttle=lambda m, p: p.startswith("/threads/"),
		)
		gm = gmail.Gmail({}, session=s)
		with self.assertRaises(gmail.GmailQuotaError):
			gm.call("GET", "/threads/z")
		self.assertTrue(gm.throttled)
		self.assertEqual(gm.threads(list("abcdef")), [])
		self.assertEqual(gm.skipped, 6)
		self.assertEqual(s.reads(), ["z", "z", "z"])  # the first call and its two retries, then nothing

	def ingest(self, s, cache, stats=None):
		with mail_module() as (mail, frappe, _mb):
			frappe.cache = MagicMock(return_value=cache)
			items, changed = mail.ingest(
				gmail.Gmail({}, session=s),
				"sales@illumenate.example",
				ME,
				OURS,
				TEAM,
				DIRECTORY,
				NOW,
				stats=stats,
			)
			return items, changed, frappe

	def test_unchanged_threads_are_not_read_again(self):
		cache = FakeCache()
		threads = [thread("a", msg("buyer@acme.example", 1)), thread("b", msg("buyer@acme.example", 2))]
		first = FakeSession(threads=threads, history={"a": "100", "b": "200"})
		items, _, _ = self.ingest(first, cache)
		self.assertEqual(sorted(first.reads()), ["a", "b"])
		again = FakeSession(threads=threads, history={"a": "100", "b": "201"})
		items2, _, _ = self.ingest(again, cache)
		self.assertEqual(again.reads(), ["b"])  # only the thread whose history moved
		self.assertEqual(sorted(i["name"] for i in items2), sorted(i["name"] for i in items))

	def test_quota_while_labelling_stops_labelling_and_logs_once(self):
		threads = [thread(t, msg("buyer@acme.example", 1)) for t in "abcd"]
		s = FakeSession(threads=threads, throttle=lambda m, p: p.endswith("/modify"))
		stats = {}
		items, changed, frappe = self.ingest(s, FakeCache(), stats)
		self.assertEqual(len(items), 4)  # the desk still shows everything
		self.assertEqual(changed, 0)
		self.assertEqual(len(s.modifies()), 1)  # one try (and its retries), then no more modifies
		self.assertEqual(stats, {"stale": 0, "labels_pending": 4})
		frappe.log_error.assert_called_once()
		self.assertIn("rate limit", frappe.log_error.call_args.kwargs["title"])

	def test_throttled_reads_fall_back_to_the_last_copy_and_leave_its_labels(self):
		cache = FakeCache()
		threads = [thread("a", msg("buyer@acme.example", 1, labels=("INBOX", "L1")))]
		self.ingest(FakeSession(threads=threads, history={"a": "1"}), cache)
		s = FakeSession(
			threads=[thread("a", msg("buyer@acme.example", 1, labels=("INBOX",)))],
			history={"a": "2"},
			throttle=lambda m, p: p.startswith("/threads/"),
		)
		stats = {}
		items, _changed, _ = self.ingest(s, cache, stats)
		self.assertEqual([i["name"] for i in items], ["a"])
		self.assertEqual(s.modifies(), {})
		self.assertEqual(stats, {"stale": 1, "labels_pending": 0})

	def test_a_throttled_mailbox_stays_connected_with_a_note(self):
		rows = [{"mailbox": "sales@illumenate.example", "label": "sales@"}]
		statuses = {"sales@illumenate.example": {"state": "connected", "auth_header": {}}}
		with mail_module(rows, statuses) as (mail, _frappe, _mb):
			s = FakeSession(
				threads=[thread("t", msg("buyer@acme.example", 1))],
				throttle=lambda m, p: p.endswith("/modify"),
			)
			mail.Gmail = lambda header: gmail.Gmail(header, session=s)
			mail.load_directory = MagicMock(return_value=DIRECTORY)
			out = mail.build(OWNER, TEAM, NOW)
		box = out["mailboxes"][0]
		self.assertEqual(box["state"], "connected")
		self.assertEqual(box["threads"], 1)
		self.assertIn("rate limit", box["note"])


class FakeCache:
	def __init__(self):
		self.store = {}

	def get_value(self, key):
		return self.store.get(key)

	def set_value(self, key, value, expires_in_sec=None):
		self.store[key] = value


class Scopes(unittest.TestCase):
	def inbox_query(self, scope):
		s = FakeSession()
		with mail_module() as (mail, _, _mb):
			mail.ingest(
				gmail.Gmail({}, session=s), "sales@illumenate.example", ME, OURS, TEAM, DIRECTORY, NOW, scope
			)
		return next(
			p for m, path, p, _ in s.calls if path == "/threads" and p.get("q") and "in:inbox" in p["q"]
		)

	def test_each_mailbox_scope_reads_its_own_slice_of_the_inbox(self):
		unread = self.inbox_query("Unread only")
		self.assertIn("is:unread", unread["q"])
		self.assertIn("-category:promotions", unread["q"])
		self.assertEqual(unread["maxResults"], 100)
		everything = self.inbox_query("All inbox")
		self.assertNotIn("newer_than", everything["q"])
		self.assertNotIn("is:unread", everything["q"])
		self.assertNotIn("category:", everything["q"])
		self.assertIn("-from:github.com", everything["q"])  # the skipped senders stay skipped
		recent = self.inbox_query("Recent (21 days)")
		self.assertIn("newer_than:21d", recent["q"])
		self.assertEqual(self.inbox_query("something else")["q"], recent["q"])

	def test_the_seed_gives_kevins_unread_and_sales_everything(self):
		src = (REPO / "illumenate_lighting/patches/seed_desk_mailboxes.py").read_text(encoding="utf-8")
		self.assertIn('scopes = {owner: "Unread only", sales: "All inbox"}', src)


class MergeCopies(unittest.TestCase):
	"""kevins@ replies with sales@ in cc: one conversation, two Gmail threads, one desk item."""

	def item(self, mailbox, tid, last_at, ids, mid):
		return {
			"id": f"gmail:{mailbox}:{tid}",
			"mailbox": mailbox,
			"last_at": last_at,
			"message_id": mid,
			"rfc_ids": ids,
		}

	def test_copies_sharing_a_message_id_become_one_item_from_the_newest_copy(self):
		k, s = "kevins@illumenate.example", "sales@illumenate.example"
		items = [
			self.item(s, "s1", "2026-11-20T10:00:00+00:00", ["<a@x>", "<b@x>"], "sb"),
			self.item(k, "k1", "2026-11-20T10:00:00+00:00", ["<b@x>"], "kb"),
			self.item(s, "s2", "2026-11-19T10:00:00+00:00", ["<c@x>"], "sc"),
			self.item(k, "k3", "2026-11-18T10:00:00+00:00", [], "kn"),
		]
		with mail_module() as (mail, _, _mb):
			out = mail.merge_copies(items, k)
		self.assertEqual([i["id"] for i in out], [f"gmail:{k}:k1", f"gmail:{s}:s2", f"gmail:{k}:k3"])
		self.assertEqual(out[0]["copies"], [{"id": f"gmail:{s}:s1", "mailbox": s, "message_id": "sb"}])
		self.assertNotIn("copies", out[1])
		self.assertFalse([i for i in out if "rfc_ids" in i])

	def test_the_newest_copy_wins_and_chains_join(self):
		k, s = "kevins@illumenate.example", "sales@illumenate.example"
		items = [
			self.item(k, "k1", "2026-11-19T10:00:00+00:00", ["<a@x>"], "ka"),
			self.item(s, "s1", "2026-11-20T10:00:00+00:00", ["<b@x>"], "sb"),
			self.item("info@illumenate.example", "i1", "2026-11-18T10:00:00+00:00", ["<a@x>", "<b@x>"], "ia"),
		]
		with mail_module() as (mail, _, _mb):
			out = mail.merge_copies(items, k)
		self.assertEqual(len(out), 1)
		self.assertEqual(out[0]["id"], f"gmail:{s}:s1")
		self.assertEqual(sorted(c["mailbox"] for c in out[0]["copies"]), ["info@illumenate.example", k])

	def test_build_shows_a_cc_copy_once(self):
		k, s = "kevins@illumenate.example", "sales@illumenate.example"
		rows = [{"mailbox": k, "label": "kevins@"}, {"mailbox": s, "label": "sales@"}]
		statuses = {
			r["mailbox"]: {"state": "connected", "auth_header": {"Authorization": r["mailbox"]}} for r in rows
		}
		reply = msg(k, 5, to="buyer@acme.example", subject="Re: quote", mid="r1")
		sessions = {
			k: FakeSession(threads=[thread("k1", dict(reply, labelIds=["SENT"]))], profile=k),
			s: FakeSession(threads=[thread("s1", dict(reply, labelIds=["INBOX"]))], profile=s),
		}
		with mail_module(rows, statuses) as (mail, _frappe, _mb):
			mail.Gmail = lambda header: gmail.Gmail(header, session=sessions[header["Authorization"]])
			mail.load_directory = MagicMock(return_value=DIRECTORY)
			out = mail.build(OWNER, TEAM, NOW)
		self.assertEqual(len(out["threads"]), 1)
		t = out["threads"][0]
		self.assertEqual((t["mailbox"], t["status"]), (k, "Waiting 5d"))
		self.assertEqual(t["copies"], [{"id": f"gmail:{s}:s1", "mailbox": s, "message_id": "r1"}])
		self.assertEqual([m["threads"] for m in out["mailboxes"]], [1, 1])


class MailBuild(unittest.TestCase):
	def test_mailbox_states_are_reported_without_tokens(self):
		rows = [
			{"mailbox": "kevins@illumenate.example", "label": "kevins@"},
			{"mailbox": "sales@illumenate.example", "label": "sales@"},
			{"mailbox": "info@illumenate.example", "label": "info@"},
		]
		statuses = {
			"kevins@illumenate.example": {
				"state": "not_set_up",
				"redirect_uri": "https://x/cb/kevins-desk-kevins",
			},
			"sales@illumenate.example": {
				"state": "connected",
				"auth_header": {"Authorization": "Bearer SECRET"},
			},
			"info@illumenate.example": {
				"state": "connected",
				"auth_header": {"Authorization": "Bearer SECRET2"},
			},
		}
		sessions = {
			"Bearer SECRET": FakeSession(threads=[thread("t", msg("buyer@acme.example", 1))]),
			"Bearer SECRET2": FakeSession(profile="kevins@illumenate.example"),
		}
		with mail_module(rows, statuses) as (mail, _frappe, _mb):
			mail.Gmail = lambda header: gmail.Gmail(header, session=sessions[header["Authorization"]])
			mail.load_directory = MagicMock(return_value=DIRECTORY)
			out = mail.build(OWNER, TEAM, NOW)
		states = {m["mailbox"]: m for m in out["mailboxes"]}
		self.assertEqual(states["kevins@illumenate.example"]["state"], "not_set_up")
		self.assertEqual(states["sales@illumenate.example"]["state"], "connected")
		self.assertEqual(states["sales@illumenate.example"]["threads"], 1)
		self.assertEqual(states["info@illumenate.example"]["state"], "wrong_account")
		self.assertNotIn("SECRET", repr(out))
		self.assertEqual([t["mailbox"] for t in out["threads"]], ["sales@illumenate.example"])

	def test_one_failing_mailbox_does_not_stop_the_others(self):
		rows = [
			{"mailbox": "sales@illumenate.example", "label": "sales@"},
			{"mailbox": "kevins@illumenate.example", "label": "k"},
		]
		statuses = {
			r["mailbox"]: {"state": "connected", "auth_header": {"Authorization": "Bearer " + r["label"]}}
			for r in rows
		}
		with mail_module(rows, statuses) as (mail, frappe, _mb):
			ok = FakeSession(
				threads=[thread("t", msg("buyer@acme.example", 1))], profile="kevins@illumenate.example"
			)

			def make(header):
				if header["Authorization"] == "Bearer sales@":
					raise gmail.GmailError("HTTP 401")
				return gmail.Gmail(header, session=ok)

			mail.Gmail = make
			mail.load_directory = MagicMock(return_value=DIRECTORY)
			out = mail.build(OWNER, TEAM, NOW)
		self.assertEqual([m["state"] for m in out["mailboxes"]], ["error", "connected"])
		self.assertEqual(len(out["threads"]), 1)
		frappe.log_error.assert_called_once()

	def test_who_matches_team_customers_by_email_or_domain_but_not_generic_domains(self):
		with mail_module() as (mail, _, _mb):
			self.assertEqual(mail.who("jay@illumenate.example", TEAM, DIRECTORY, OURS), ("team", None))
			self.assertEqual(mail.who("info@illumenate.example", TEAM, DIRECTORY, OURS), ("internal", None))
			self.assertEqual(mail.who("anyone@acme.example", TEAM, DIRECTORY, OURS)[0], "customer")
			self.assertEqual(mail.who("pm@gmail.com", TEAM, DIRECTORY, OURS)[0], "lead")
			self.assertEqual(mail.who("someone@gmail.com", TEAM, DIRECTORY, OURS), ("unknown", None))


@contextmanager
def mailboxes_module(rows=({"mailbox": "sales@illumenate.example", "enabled": 1, "label": "sales@"},)):
	access = types.ModuleType(PKG + ".access")
	access.SETTINGS = "ilL-Desk-Settings"
	with load_service(PKG + ".mailboxes", {PKG + ".access": access}) as (mb, frappe):
		frappe.get_single = MagicMock(return_value=Record(mailboxes=[Record(r) for r in rows]))
		mb.get_url = lambda path: "https://site.example" + path
		yield mb, frappe


class Mailboxes(unittest.TestCase):
	def test_app_names_and_redirect_uris_are_fixed(self):
		with mailboxes_module() as (mb, _):
			self.assertEqual(mb.app_name("Sales@illumenate.example"), "kevins-desk-sales")
			self.assertEqual(mb.app_name("ryan.b@x.example"), "kevins-desk-ryan-b")
			self.assertEqual(
				mb.redirect_uri("kevins-desk-sales"),
				"https://site.example/api/method/frappe.integrations.doctype.connected_app.connected_app.callback/kevins-desk-sales",
			)

	def test_only_configured_mailboxes_can_be_connected(self):
		with mailboxes_module() as (mb, frappe):
			for bad in ("", None, "ceo@illumenate.example"):
				with self.subTest(bad=bad), self.assertRaises(LookupError):
					mb.connect(bad, OWNER, "/kd/x")
			frappe.get_doc.assert_not_called()

	def test_a_new_mailbox_app_copies_the_template_and_asks_for_offline_access(self):
		with mailboxes_module() as (mb, frappe):
			frappe.db.exists.side_effect = lambda dt, name=None: name == "tmpl"
			frappe.db.get_single_value.return_value = "tmpl"
			template = MagicMock(client_id="cid", scopes=[Record(scope="https://mail.google.com/")])
			template.get = lambda f: {
				"client_id": "cid",
				"token_uri": "https://oauth2.googleapis.com/token",
			}.get(f)
			template.get_password.return_value = "secret"
			new = MagicMock()
			new.is_new.return_value = True
			new.append = MagicMock()
			frappe.new_doc = MagicMock(return_value=new)
			frappe.get_doc.side_effect = lambda dt, name=None: template
			self.assertEqual(mb.ensure_app("sales@illumenate.example"), "kevins-desk-sales")
		appended = [c.args for c in new.append.call_args_list]
		self.assertIn(("scopes", {"scope": "https://mail.google.com/"}), appended)
		self.assertIn(("query_parameters", {"key": "access_type", "value": "offline"}), appended)
		self.assertIn(("query_parameters", {"key": "prompt", "value": "consent"}), appended)
		self.assertIn(
			("query_parameters", {"key": "login_hint", "value": "sales@illumenate.example"}), appended
		)
		self.assertEqual(new.client_secret, "secret")
		new.insert.assert_called_once_with(ignore_permissions=True, set_name="kevins-desk-sales")

	def test_status_hides_nothing_but_never_says_connected_without_a_token(self):
		row = {"mailbox": "sales@illumenate.example", "label": "sales@"}
		with mailboxes_module() as (mb, frappe):
			frappe.db.exists.return_value = False
			self.assertEqual(mb.status(row, OWNER)["state"], "not_set_up")
			frappe.db.exists.return_value = True
			app = MagicMock()
			frappe.get_doc.return_value = app
			app.get_active_token.return_value = None  # refresh failed / revoked
			self.assertEqual(mb.status(row, OWNER)["state"], "not_connected")
			token = MagicMock()
			token.get_password.return_value = "at"
			token.get_auth_header.return_value = {"Authorization": "Bearer at"}
			token.get_expires_in.return_value = 3000
			app.get_active_token.return_value = token
			st = mb.status(row, OWNER)
		self.assertEqual((st["state"], st["auth_header"]), ("connected", {"Authorization": "Bearer at"}))
		app.get_active_token.assert_called_with(OWNER)
		app.get_oauth2_session.assert_not_called()  # plenty of time left: no refresh

	def token_status(self, seconds_left, after_reload=None, refresh_error=None):
		"""status() for a token with seconds_left; returns (status, app, token, locks taken)."""
		row = {"mailbox": "sales@illumenate.example", "label": "sales@"}
		left = [seconds_left]
		token = MagicMock()
		token.name = "kevins-desk-sales-" + OWNER
		token.get_password.return_value = "at"
		token.get_auth_header.return_value = {"Authorization": "Bearer at"}
		token.get_expires_in.side_effect = lambda: left[0]
		token.reload.side_effect = lambda: after_reload is not None and left.__setitem__(0, after_reload)
		token.update_data.side_effect = lambda data: left.__setitem__(0, data["expires_in"])
		app = MagicMock()
		app.get_active_token.return_value = token
		app.get_oauth2_session.return_value.refresh_token.side_effect = refresh_error
		app.get_oauth2_session.return_value.refresh_token.return_value = {
			"access_token": "new",
			"expires_in": 3599,
		}
		locks = []

		@contextmanager
		def lock(name):
			locks.append(name)
			yield

		with mailboxes_module() as (mb, frappe):
			frappe.db.exists.return_value = True
			frappe.get_doc.return_value = app
			frappe.log_error = MagicMock()
			mb.token_lock = lock
			st = mb.status(row, OWNER)
		return st, app, token, locks

	def test_a_token_close_to_expiry_is_refreshed_before_gmail_sees_it(self):
		st, app, token, locks = self.token_status(25)
		self.assertEqual(st["state"], "connected")
		token.update_data.assert_called_once_with({"access_token": "new", "expires_in": 3599})
		app.get_oauth2_session.assert_called_once_with(OWNER)
		self.assertEqual(locks, [token.name])  # under the same lock Frappe refreshes with

	def test_no_second_refresh_when_another_worker_just_refreshed(self):
		_st, app, token, _locks = self.token_status(25, after_reload=3500)
		app.get_oauth2_session.assert_not_called()
		token.update_data.assert_not_called()

	def test_a_failed_early_refresh_keeps_a_token_with_time_left(self):
		st, _app, _token, _locks = self.token_status(300, refresh_error=RuntimeError("Google down"))
		self.assertEqual(st["state"], "connected")

	def test_a_failed_refresh_of_an_expiring_token_asks_to_reconnect(self):
		st, _app, _token, _locks = self.token_status(20, refresh_error=RuntimeError("invalid_grant"))
		self.assertEqual((st["state"], st["error"]), ("error", "Token refresh failed; reconnect"))
		self.assertNotIn("auth_header", st)


class Ranking(unittest.TestCase):
	def test_topics(self):
		self.assertEqual(ranking.topic("Driver flicker at 10%"), "risk")
		self.assertEqual(ranking.topic("RFQ: lobby coves"), "quote")
		self.assertEqual(ranking.topic("PO #4471 attached"), "order")
		self.assertEqual(ranking.topic("Warranty question"), "support")
		self.assertIsNone(ranking.topic("Lunch Friday?"))
		self.assertIsNone(ranking.topic("New template ideas"))  # "late" inside a word is not risk

	def test_todo_stack(self):
		team = {"jay@x.example": {}}
		self.assertEqual(ranking.todo_stack({"ref": {"dt": "Quotation"}}, team), (2, "sales"))
		self.assertEqual(ranking.todo_stack({"ref": {"dt": "Sales Order"}}, team), (3, "ops"))
		self.assertEqual(
			ranking.todo_stack({"assigned_by": "Jay@x.example", "title": "x"}, team), (5, "growth")
		)
		self.assertEqual(
			ranking.todo_stack({"title": "Customer says coves arrived damaged"}, team), (1, "sales")
		)
		self.assertEqual(ranking.todo_stack({"title": "Renew domain"}, team), (7, None))
		self.assertEqual(
			ranking.todo_stack({"title": "Frappe Cloud reported Bench Deploy Failed"}, team), (6, "systems")
		)
		self.assertEqual(
			ranking.todo_stack({"title": "Re-run failed QBO bill-payment syncs"}, team), (6, "systems")
		)

	def test_merge_ranks_by_stack_owed_before_waiting_then_late_then_oldest(self):
		def it(i, stack, hat, date, flag=None):
			return {"id": i, "stack": stack, "hat": hat, "date": date, "flag": flag, "title": i}

		pipeline = {
			"widgets": [
				{
					"items": [
						it("q-old", 2, "sales", "2026-11-01"),
						it("so-late", 1, "sales", "2026-11-18", "late"),
					]
				},
				{"items": [it("so-wk", 3, "ops", "2026-11-21"), it("q-old", 2, "sales", "2026-11-01")]},
			],
			"todos": [{"id": "td", "title": "Renew domain", "date": "2026-11-19", "flag": "late"}],
		}
		mail = {
			"threads": [
				dict(it("g-wait", 2, "sales", "2026-10-01", "late"), kind="waiting"),
				dict(it("g-new", 2, "sales", "2026-11-20", "late"), kind="reply"),
				it("g-team", 5, "growth", "2026-11-19"),
			]
		}
		out = ranking.merge(pipeline, mail, {}, schedule.HATS)
		order = [i["id"] for i in out["top"]]
		self.assertEqual(order, ["so-late", "g-new", "q-old", "g-wait", "so-wk", "g-team", "td"])
		self.assertEqual([g["hat"] for g in out["groups"]], ["sales", "ops", "growth", "none"])
		self.assertEqual(out["groups"][-1]["label"], "No hat · admin")
		self.assertEqual([i["rank"] for i in out["groups"][0]["items"]], [1, 2, 3, 4])
		self.assertEqual(out["counts"], {1: 1, 2: 3, 3: 1, 5: 1, 7: 1})
		self.assertEqual(out["total"], 7)
		self.assertEqual({i["source"] for i in out["top"]}, {"erpnext", "gmail", "todo"})

	def test_high_priority_todos_lead_their_stack_and_low_ones_trail(self):
		def td(i, priority, flag=None):
			return {
				"id": i,
				"title": "Renew domain",
				"date": "2026-11-19",
				"flag": flag,
				"priority": priority,
			}

		pipeline = {"todos": [td("low", "Low", "late"), td("med", "Medium", "late"), td("high", "High")]}
		mail = {"threads": [{"id": "g", "stack": 7, "hat": None, "date": "2026-11-01", "flag": "late"}]}
		order = [i["id"] for i in ranking.merge(pipeline, mail, {}, schedule.HATS)["top"]]
		self.assertEqual(order, ["high", "g", "med", "low"])

	def test_a_note_to_self_a_todo_already_links_is_not_listed_twice(self):
		todo = {"id": "td", "title": "Quote James", "date": None, "gmail_threads": ["1a2524e138807a66"]}
		note = {"id": "gmail:k:1a2524e138807a66", "name": "1a2524e138807a66", "kind": "note", "stack": 2}
		other = dict(note, id="gmail:k:1a2524e138807a67", name="1a2524e138807a67")
		reply = dict(note, id="gmail:k:r", name="1a2524e138807a66", kind="reply")  # a conversation stays
		out = ranking.merge({"todos": [todo]}, {"threads": [note, other, reply]}, {}, schedule.HATS)
		self.assertEqual(sorted(i["id"] for i in out["top"]), ["gmail:k:1a2524e138807a67", "gmail:k:r", "td"])


class WarmJob(unittest.TestCase):
	@contextmanager
	def tasks(self, conf, owner_ok=True):
		access = types.ModuleType(PKG + ".access")
		access.config = MagicMock(return_value=conf)
		access.is_owner = MagicMock(return_value=owner_ok)
		api = types.ModuleType(PKG + ".api")
		api.build_today = MagicMock()
		api.cached = MagicMock()
		pipe = types.ModuleType(PKG + ".pipeline")
		pipe.signals = MagicMock()
		with load_service(
			PKG + ".tasks", {PKG + ".access": access, PKG + ".api": api, PKG + ".pipeline": pipe}
		) as (t, frappe):
			frappe.session.user = "Administrator"
			frappe.set_user = MagicMock(
				side_effect=lambda u: (
					setattr(frappe.session, "user", u) or frappe.session.__setitem__("user", u)
				)
			)
			frappe.log_error = MagicMock()
			yield t, frappe, api

	def test_rebuilds_as_the_owner_and_restores_the_user(self):
		with self.tasks({"enabled": 1, "desk_owner": OWNER}) as (t, frappe, api):
			api.build_today.side_effect = lambda owner, refresh: self.assertEqual(frappe.session.user, OWNER)
			t.warm()
			api.build_today.assert_called_once_with(OWNER, refresh=True)
			self.assertEqual(frappe.session.user, "Administrator")

	def test_does_nothing_when_off_or_owner_invalid(self):
		for conf, ok in (
			({"enabled": 0, "desk_owner": OWNER}, True),
			({"enabled": 1}, True),
			({"enabled": 1, "desk_owner": OWNER}, False),
		):
			with self.subTest(conf=conf, ok=ok), self.tasks(conf, ok) as (t, frappe, api):
				t.warm()
				api.build_today.assert_not_called()
				frappe.set_user.assert_not_called()

	def test_a_failure_is_logged_and_the_user_restored(self):
		with self.tasks({"enabled": 1, "desk_owner": OWNER}) as (t, frappe, api):
			api.build_today.side_effect = RuntimeError("gmail down")
			t.warm()
			frappe.log_error.assert_called_once()
			self.assertEqual(frappe.session.user, "Administrator")


class Hooks(unittest.TestCase):
	def test_warm_runs_every_ten_minutes_in_weekday_working_hours(self):
		hooks = (REPO / "illumenate_lighting/hooks.py").read_text(encoding="utf-8")
		self.assertIn('"*/10 6-17 * * 1-5": ["illumenate_lighting.kevins_desk.tasks.warm"]', hooks)
		patches = (
			(REPO / "illumenate_lighting/patches.txt")
			.read_text(encoding="utf-8")
			.split("[post_model_sync]")[1]
		)
		self.assertLess(patches.index("seed_desk_settings"), patches.index("seed_desk_mailboxes"))


if __name__ == "__main__":
	unittest.main()
