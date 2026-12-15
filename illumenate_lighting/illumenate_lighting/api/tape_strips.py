"""Parallel strips of LED tape in one linear extrusion.

Some extrusions hold more than one strip of tape side by side. The Fixture
Template records how many (``tape_strip_count``) and how the strips are fed
(``tape_strip_feed_mode``):

* **Single Feed**: the strips are wired together inside the extrusion and one
  leader feeds all of them, so one circuit carries every strip;
* **Separate Feeds**: each strip has its own leader, so each strip is its own
  circuit.

Words: a *strip* is one length of tape inside the extrusion; a *physical run* is
one stretch of fixture fed from one place; a *circuit* is one leader cable and
one driver output. The engine's ``runs`` rows are circuits, so every consumer
that reads "one row = one leader, one load, one driver output" stays right.

These are pure functions (no Frappe) so every caller - the engine, the cable
manifest, BOMs, spec rows and CAD export - applies the same rule. A template
with one strip (blank, 0 or 1) gives ``(1, None)`` and every helper is then the
identity, so single-strip builds keep their exact numbers and build identity.
"""

SINGLE_FEED = "Single Feed"
SEPARATE_FEEDS = "Separate Feeds"
FEED_MODES = (SINGLE_FEED, SEPARATE_FEEDS)
MAX_STRIPS = 4
MM_PER_FOOT = 304.8
COUNT_FIELD = "tape_strip_count"
MODE_FIELD = "tape_strip_feed_mode"
# Strip letters used in shop and customer text ("Run 1, strip A").
STRIP_LETTERS = "ABCD"


def _field(source, name):
	if source is None:
		return None
	if isinstance(source, dict):
		return source.get(name)
	getter = getattr(source, "get", None)
	if callable(getter):
		try:
			return getter(name)
		except Exception:
			pass
	return getattr(source, name, None)


def _count(value):
	"""A whole strip count, or None when the value is not a whole number."""
	if value in (None, ""):
		return 0
	if isinstance(value, bool):
		return None
	try:
		number = float(str(value).strip())
	except (TypeError, ValueError):
		return None
	if number != int(number):
		return None
	return int(number)


def validate_fields(count, mode):
	"""Normalised ``(count, mode)`` for saving a template; raise ValueError if invalid.

	Blank or 0 means one strip. A count from 2 to MAX_STRIPS needs a feed mode;
	a count of 1 clears it.
	"""
	number = _count(count)
	if number is None:
		raise ValueError(f"Tape strips per fixture must be a whole number from 1 to {MAX_STRIPS}")
	if number == 0:
		number = 1
	if number < 1 or number > MAX_STRIPS:
		raise ValueError(f"Tape strips per fixture must be from 1 to {MAX_STRIPS}")
	if number == 1:
		return 1, None
	mode = (mode or "").strip() if isinstance(mode, str) else mode
	if not mode:
		raise ValueError("Choose how the tape strips are fed (Single Feed or Separate Feeds)")
	if mode not in FEED_MODES:
		raise ValueError(f"Tape strip feed mode must be one of: {', '.join(FEED_MODES)}")
	return number, mode


def strip_setup(source):
	"""``(count, mode)`` of a template, fixture build or computed dict; ``(1, None)`` for one strip.

	Lenient, for reading: saved templates are validated by ``validate_fields``.
	A value that slipped past validation (a direct database write) is read
	conservatively: an unreadable count is one strip, a count above the cap is
	the cap, and a missing feed mode is Separate Feeds (every strip on its own
	leader, so no lead is ever asked to carry more than one strip).
	"""
	number = _count(_field(source, COUNT_FIELD))
	if not number or number <= 1:
		return 1, None
	number = min(number, MAX_STRIPS)
	mode = _field(source, MODE_FIELD)
	if mode not in FEED_MODES:
		mode = SEPARATE_FEEDS
	return number, mode


def is_multi_strip(source):
	return strip_setup(source)[0] > 1


def strips_per_circuit(count, mode):
	"""Strips one leader and driver output carry: all of them in Single Feed, else one."""
	if not count or count <= 1:
		return 1
	return int(count) if mode == SINGLE_FEED else 1


def circuits_per_run(count, mode):
	"""Leaders (circuits) per physical run: one in Single Feed, one per strip otherwise."""
	if not count or count <= 1:
		return 1
	return 1 if mode == SINGLE_FEED else int(count)


def cables_per_joint(count, mode):
	"""Jumper cables at a segment joint, and end leaders at a far-end feed.

	Separate Feeds keeps every strip its own circuit all the way along, so each
	strip needs its own jumper and end leader. Single Feed re-bridges the strips
	at the start of the next segment, so one cable serves them all.
	"""
	return circuits_per_run(count, mode)


def watt_cap_run_ft(cap_watts, watts_per_ft, count, mode):
	"""Longest run (ft) one circuit can carry under the watt cap; inf with no load."""
	load = float(watts_per_ft or 0) * strips_per_circuit(count, mode)
	if load <= 0:
		return float("inf")
	return float(cap_watts) / load


def expand_runs(physical_runs, count, mode, watts_per_ft):
	"""Circuit rows for the physical runs.

	``physical_runs`` are dicts with at least ``run_len_mm`` (the length of one
	strip in the run; a float is kept exact for the watts) and any other keys
	(``segment_index``, ``leader_item``, ``leader_len_mm``) copied to each
	circuit. Rows are numbered 1..n over all circuits, ordered physical run 1
	strip 1, run 1 strip 2, run 2 strip 1, ... With one strip the rows are the
	physical runs with only ``run_index`` and ``run_watts`` set, as before.
	"""
	per_circuit = strips_per_circuit(count, mode)
	circuits = circuits_per_run(count, mode)
	multi = bool(count and count > 1)
	rows = []
	for group, run in enumerate(physical_runs, 1):
		length = float(run.get("run_len_mm") or 0)
		watts = round(length / MM_PER_FOOT * float(watts_per_ft or 0) * per_circuit, 2)
		for strip in range(1, circuits + 1):
			row = dict(run)
			row["run_index"] = len(rows) + 1
			row["run_len_mm"] = int(length)
			row["run_watts"] = watts
			if multi:
				row["run_group"] = group
				row["strip_index"] = strip if mode != SINGLE_FEED else None
				row["strip_count"] = per_circuit
			rows.append(row)
	return rows


def tape_material_mm(per_strip_mm, count):
	"""Tape bought and cut: the per-strip length times the strips."""
	return float(per_strip_mm or 0) * max(1, int(count or 1))


def fixture_watts_per_ft(watts_per_ft, count):
	"""Watts per foot of fixture (every strip)."""
	return float(watts_per_ft or 0) * max(1, int(count or 1))


def strip_letter(index):
	if not index:
		return ""
	index = int(index)
	return STRIP_LETTERS[index - 1] if 0 < index <= len(STRIP_LETTERS) else str(index)


def describe(count, mode):
	"""Short text: '2 tape strips, single feed'; '' for one strip."""
	if not count or count <= 1:
		return ""
	return f"{int(count)} tape strips, {(mode or SEPARATE_FEEDS).lower()}"


def feed_summary(count, mode):
	"""What the feed mode means, for authors and travelers."""
	if not count or count <= 1:
		return ""
	if mode == SINGLE_FEED:
		return f"One leader feeds all {int(count)} strips (strips wired together inside the extrusion)."
	return f"Each of the {int(count)} strips has its own leader."


def tape_text(per_strip_mm, count, unit="ft"):
	"""'Tape: 2 strips x 20.0 ft = 40.0 ft' (or the plain length for one strip)."""
	per_strip = float(per_strip_mm or 0)
	if unit == "mm":
		single = f"{per_strip:.0f} mm"
		total = f"{tape_material_mm(per_strip, count):.0f} mm"
	else:
		single = f"{per_strip / MM_PER_FOOT:.1f} ft"
		total = f"{tape_material_mm(per_strip, count) / MM_PER_FOOT:.1f} ft"
	if not count or count <= 1:
		return f"Tape: {single}"
	return f"Tape: {int(count)} strips x {single} = {total}"


def computed_keys(count, mode, physical_runs_count, per_strip_tape_mm, watts_per_ft):
	"""Computed keys a multi-strip build adds; {} for one strip (keeps identity)."""
	if not count or count <= 1:
		return {}
	return {
		"tape_strip_count": int(count),
		"tape_strip_feed_mode": mode,
		"physical_runs_count": int(physical_runs_count),
		"tape_material_length_mm": round(tape_material_mm(per_strip_tape_mm, count)),
		"watts_per_ft_per_strip": round(float(watts_per_ft or 0), 2),
		"watts_per_ft_total": round(fixture_watts_per_ft(watts_per_ft, count), 2),
	}


def physical_runs(rows):
	"""One row per physical run (strip 1 of each), for drawings and previews."""
	seen, result = set(), []
	for row in rows or []:
		group = _field(row, "run_group")
		if not group:
			result.append(row)
			continue
		if group in seen:
			continue
		seen.add(group)
		result.append(row)
	return result


def physical_runs_count(computed):
	"""Physical runs of a computed dict or build (falls back to the circuit count)."""
	value = _field(computed, "physical_runs_count")
	if value:
		return int(value)
	return int(_field(computed, "runs_count") or 0)
