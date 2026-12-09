"""My Desk: the pure rules (no Frappe import, unit-tested directly).

- ``parse_quick_add``: "Call Acme re SO-68552 tomorrow #sales" -> title, date, record, tag.
- ``flag``: late / today / None from a date.
- ``apply_states``: hides snoozed, done and waiting items, and returns the waiting list.
- ``rank``: late first, then today, then by area order, then by date.
"""

import re
from datetime import date, timedelta

AREAS = ("To-dos", "Tickets", "Sales", "Design", "Purchasing", "Manufacturing", "Accounts")
WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
# record numbers people type -> (doctype, name fragment). The fragment is matched with LIKE on the server.
RECORD_PATTERNS = (
	(re.compile(r"\bSO[- ]?(\d{3,})\b", re.I), "Sales Order"),
	(re.compile(r"\bQ(?:TN)?[- ]?(\d{3,})\b", re.I), "Quotation"),
	(re.compile(r"\bPO[- ]?(\d{3,})\b", re.I), "Purchase Order"),
	(re.compile(r"\bWO[- ]?(\d{3,})\b", re.I), "Work Order"),
	(re.compile(r"\bMR[- ]?(\d{3,})\b", re.I), "Material Request"),
	(re.compile(r"\bHD[- ]?(\d{1,})\b", re.I), "HD Ticket"),
)
DATE_WORDS = (
	(re.compile(r"\btoday\b", re.I), lambda t, m: t),
	(re.compile(r"\btomorrow\b", re.I), lambda t, m: t + timedelta(days=1)),
	(re.compile(r"\bnext week\b", re.I), lambda t, m: t + timedelta(days=7 - t.weekday())),
	(re.compile(r"\bin (\d{1,3}) days?\b", re.I), lambda t, m: t + timedelta(days=int(m.group(1)))),
	(
		re.compile(r"\b(mon|tue|wed|thu|fri|sat|sun)(?:day|sday|nesday|rsday|urday)?\b", re.I),
		lambda t, m: t + timedelta(days=(WEEKDAYS[m.group(1).lower()] - t.weekday() - 1) % 7 + 1),
	),
	(re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"), lambda t, m: date(int(m.group(1)), int(m.group(2)), int(m.group(3)))),
	(re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])"), lambda t, m: _month_day(t, int(m.group(1)), int(m.group(2)))),
)
TAG = re.compile(r"(?<!\w)#([a-z][\w-]{1,30})", re.I)


def _month_day(today, month, day):
	d = date(today.year, month, day)
	return d if d >= today else date(today.year + 1, month, day)


def parse_quick_add(text, today):
	"""Split a one-line to-do into its parts. The record and date words stay in the title (they read well)."""
	text = " ".join(str(text or "").split())[:280]
	out = {"title": text, "date": None, "ref": None, "tag": None}
	for pattern, dt in RECORD_PATTERNS:
		m = pattern.search(text)
		if m:
			out["ref"] = (dt, m.group(1))
			break
	for pattern, when in DATE_WORDS:
		m = pattern.search(text)
		if not m:
			continue
		try:
			out["date"] = when(today, m).isoformat()
		except ValueError:  # 2/30 and the like: no date rather than an error
			continue
		break
	m = TAG.search(text)
	if m:
		out["tag"] = m.group(1).lower()
		out["title"] = TAG.sub("", text).strip()
	return out


def flag(value, today):
	if not value:
		return None
	d = str(value)[:10]
	t = today.isoformat()
	return "late" if d < t else "today" if d == t else None


def apply_states(items, states, today):
	"""items: dicts with id, modified. states: item_id -> {state, until, seen_modified, waiting_on, note}.

	Returns (visible, waiting). A Done record comes back when it changes; a snooze ends on its date;
	a waiting item returns to the list (flag "follow up") on its follow-up date.
	"""
	t = today.isoformat()
	visible, waiting = [], []
	for it in items:
		st = states.get(it["id"])
		if not st:
			visible.append(it)
			continue
		kind, until = st.get("state"), str(st.get("until") or "")[:10]
		if kind == "Snoozed" and until and until > t:
			continue
		if kind == "Done" and str(st.get("seen_modified") or "") == str(it.get("modified") or ""):
			continue
		if kind == "Waiting":
			w = dict(it, waiting_on=st.get("waiting_on"), follow_up=until or None, note=st.get("note"))
			if until and until <= t:
				visible.append(dict(w, flag="follow up"))
			else:
				waiting.append(w)
			continue
		visible.append(it)
	return visible, waiting


FLAG_ORDER = {"late": 0, "follow up": 1, "today": 2}


def rank(items):
	return sorted(
		items,
		key=lambda it: (
			FLAG_ORDER.get(it.get("flag"), 3),
			AREAS.index(it["area"]) if it.get("area") in AREAS else len(AREAS),
			it.get("date") or "9999",
			it.get("title") or "",
		),
	)
