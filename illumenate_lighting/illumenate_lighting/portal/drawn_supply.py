"""Power supplies drawn in CAD (``ILPSU``) honoured by the drawing import.

A PSU in an ``ilq/2`` package lists the runs it feeds and, when the dealer chose one, the Item it is
(``item_code``). The import used to ignore that and let every run plan its own supply, so eight runs on
one drawn supply imported as eight supply lines. Now a run (or a whole group) fed by a drawn supply is
built without supplies of its own, and the drawn supply becomes one accessory line, quantity 1, matched
by the PSU's id on re-import.

The drawn supply is checked, never silently replaced: when its rated load or outputs cannot carry the
runs it feeds, the import still happens and the supply's row says so. A PSU with no ``item_code`` or no
runs, and runs no PSU feeds, keep the automatic supplies.

Pure functions plus one catalogue lookup (:func:`driver_candidate`); the planner in
``drawing_import`` wires them in.
"""

from frappe import _

from illumenate_lighting.illumenate_lighting.api.power_planner import GROUPED, MAX_CIRCUITS, plan_power

KIT_PART = "kit"


def drawn_supplies(package):
	"""``{psu id: psu}`` for PSUs that name an Item and feed at least one run, in drawing order."""
	return {psu["id"]: psu for psu in package.get("psus") or [] if psu.get("item_code") and psu.get("runs")}


def covered_runs(package, supplies):
	"""``(covered, partial)``: ``covered`` maps run id to the drawn PSU that feeds it, ``partial`` maps a
	group id to the drawn PSUs feeding only some of its runs.

	A run on two PSUs takes the first. A group has one power plan, so its members count as covered only
	when drawn supplies feed every one of them; otherwise the group keeps its automatic supplies.
	"""
	fed = {}
	for psu_id, psu in supplies.items():
		for run_id in psu.get("runs") or []:
			fed.setdefault(run_id, psu_id)
	covered = dict(fed)
	partial = {}
	for group in package.get("groups") or []:
		members = list(group.get("runs") or [])
		feeding = [fed[run_id] for run_id in members if run_id in fed]
		if feeding and len(feeding) < len(members):
			for run_id in members:
				covered.pop(run_id, None)
			partial[group["id"]] = sorted(set(feeding))
	return covered, partial


def circuits_by_supply(rows, covered):
	"""``{psu id: [{"run_key", "watts"}]}`` from the planned rows: one circuit per electrical run.

	A single run contributes its build's watts split over its built runs; a group contributes each
	member's. A row that did not plan (error, choice open) has no watts and is left out.
	"""
	circuits = {}

	def add(psu_id, run_id, watts, count):
		if not psu_id or not watts:
			return
		count = max(int(count or 1), 1)
		for number in range(count):
			circuits.setdefault(psu_id, []).append(
				{"run_key": f"{run_id}#{number + 1}", "watts": float(watts) / count}
			)

	for row in rows:
		if row.get("kind") == "group":
			for member in row.get("members") or []:
				add(
					covered.get(member.get("run")),
					f"{row.get('id')}/{member.get('member_key') or member.get('run')}",
					member.get("watts"),
					member.get("circuits"),
				)
			continue
		build = next((part for part in row.get("parts") or [] if part.get("part") != KIT_PART), None)
		# runs_count is circuits (one leader, one driver output each), also for a multi-strip
		# fixture (api/tape_strips.py), so its watts split evenly over them.
		if build:
			add(covered.get(row.get("id")), row.get("id"), build.get("watts"), build.get("runs_count"))
	return circuits


def driver_candidate(driver):
	"""The ``plan_power`` candidate for a supply's ``ilL-Spec-Driver`` row (as ``frappe.get_all`` returns
	it with ``item``, ``max_wattage``, ``max_wattage_per_output``, ``usable_load_factor``,
	``outputs_count`` and ``independent_outputs_count``), or ``None`` without a rated wattage.

	``outputs_count`` is the independent outputs only; ``None`` when the spec does not declare them, and
	the outputs are then not checked.
	"""
	if not driver or not driver.get("max_wattage"):
		return None
	physical = int(driver.get("outputs_count") or 1)
	independent = driver.get("independent_outputs_count") or (1 if physical == 1 else 0)
	outputs = int(independent) if 1 <= int(independent) <= physical else None
	return {
		"item_code": driver.get("item"),
		"max_wattage": float(driver["max_wattage"]),
		"max_wattage_per_output": float(driver.get("max_wattage_per_output") or driver["max_wattage"]),
		"usable_load_factor": float(driver.get("usable_load_factor") or 1),
		"outputs_count": outputs,
	}


def load_warnings(psu_id, candidate, circuits):
	"""Why the drawn supply cannot carry ``circuits``, as texts; empty when it can (or nothing is known).

	Circuits may share an output when their load fits it (the grouped allocation), which is how a
	drawn supply is wired, so the check is whether *some* allocation fits within the supply's total and
	per-output limits.
	"""
	if candidate is None:
		return [_("{0} has no electrical spec in the catalog, so its load was not checked").format(psu_id)]
	if not circuits:
		return []
	total = sum(circuit["watts"] for circuit in circuits)
	usable = candidate["max_wattage"] * candidate["usable_load_factor"]
	if total > usable + 1e-9:
		return [
			_(
				"{0} carries {1} W of runs but is rated {2} W usable: add a supply or draw a larger one"
			).format(psu_id, round(total, 1), round(usable, 1))
		]
	if candidate.get("outputs_count") and len(circuits) <= MAX_CIRCUITS:
		# plan_power may use several units of the candidate; the drawn supply is one unit.
		try:
			plan = plan_power(circuits, [candidate], allocation=GROUPED)
			units = sum(row["qty"] for row in plan["drivers"])
		except ValueError:
			units = None
		if units != 1:
			return [
				_("{0} has {1} outputs of {2} W and cannot carry these {3} runs as one supply").format(
					psu_id,
					candidate["outputs_count"],
					round(candidate["max_wattage_per_output"], 1),
					len(circuits),
				)
			]
	return []
