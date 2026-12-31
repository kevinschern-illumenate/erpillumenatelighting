"""ILROUTE: evenly spaced parallel wires on a shared path, from the pure geometry (il-route.lsp) to the
command on a fake drawing, and what the rest of the toolkit and the portal make of the wires."""

import json
import math
import random
import unittest
from itertools import pairwise

import test_cad_lisp as cad
from test_cad_lisp import alist, lst, to_python_json
from test_services import ROOT, load_service

SPACING = 6.0


def points(items):
	return lst([lst([float(x), float(y)]) for x, y in items])


def segments(vertices):
	return list(pairwise(vertices))


def crossings(one, other):
	"""How often two paths of horizontal and vertical legs cross away from their ends."""
	count = 0
	for a, b in segments(one):
		for c, d in segments(other):
			if (abs(a[1] - b[1]) < 1e-6) == (abs(c[1] - d[1]) < 1e-6):
				continue
			flat, tall = ((a, b), (c, d)) if abs(a[1] - b[1]) < 1e-6 else ((c, d), (a, b))
			xs, ys = sorted(p[0] for p in flat), sorted(p[1] for p in tall)
			count += xs[0] + 0.01 < tall[0][0] < xs[1] - 0.01 and ys[0] + 0.01 < flat[0][1] < ys[1] - 0.01
	return count


class Geometry(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.lisp = cad.interpreter()

	def route(self, home, corners, ends, radius=0.0, direction="auto", leave="nearest"):
		result = alist(
			self.lisp.call(
				"il-route",
				lst([float(v) for v in home]),
				points(corners),
				points(ends),
				SPACING,
				radius,
				direction,
				leave,
			)
		)
		return result, [alist(wire)["corners"] for wire in result["wires"]]

	def assertPath(self, corners, expected):
		self.assertEqual(
			[(round(c[0], 6), round(c[1], 6)) for c in corners], [(float(x), float(y)) for x, y in expected]
		)

	def test_one_wire_is_an_exact_elbow(self):
		_result, wires = self.route((0, 0), [], [(100, 50)])
		self.assertPath(wires[0], [(0, 0), (100, 0), (100, 50)])
		_result, wires = self.route((0, 0), [], [(100, 50)], direction="v")
		self.assertPath(wires[0], [(0, 0), (0, 50), (100, 50)])

	def test_a_row_of_fixtures_gets_even_lanes_in_leaving_order(self):
		result, wires = self.route((0, 0), [], [(40, 100), (80, 100), (120, 100)])
		self.assertEqual((result["clashes"], result["main"]), (0, "h"))
		self.assertPath(wires[0], [(0, 6), (40, 6), (40, 100)])
		self.assertPath(wires[1], [(0, 0), (80, 0), (80, 100)])
		self.assertPath(wires[2], [(0, -6), (120, -6), (120, 100)])

	def test_wires_follow_the_corners_round_a_wall(self):
		ends = [(200, -30), (240, -30)]
		result, wires = self.route((0, 0), [(60, 0), (60, 120), (160, 120), (160, 20)], ends)
		self.assertEqual(result["clashes"], 0)
		self.assertPath(
			wires[0], [(0, -3), (63, -3), (63, 117), (157, 117), (157, 17), (200, 17), (200, -30)]
		)
		self.assertPath(wires[1], [(0, 3), (57, 3), (57, 123), (163, 123), (163, 23), (240, 23), (240, -30)])

	def test_a_loose_corner_is_straightened_and_one_out_of_line_gets_an_elbow(self):
		trunk = self.lisp.call(
			"il-route-trunk", lst([0.0, 0.0]), points([(100, 2.5), (150, 80)]), "h", SPACING
		)
		self.assertPath(trunk, [(0, 0), (150, 0), (150, 80)])

	def test_leaving_at_the_end_keeps_wires_on_the_whole_path(self):
		# The fixture sits beside the first leg; "nearest" cuts across to it, "end" goes round.
		corners, ends = [(0, 100), (200, 100)], [(60, 40)]
		_result, nearest = self.route((0, 0), corners, ends)
		self.assertPath(nearest[0], [(0, 0), (0, 40), (60, 40)])
		_result, end = self.route((0, 0), corners, ends, leave="end")
		self.assertPath(end[0], [(0, 0), (0, 100), (200, 100), (200, 40), (60, 40)])

	def test_fixtures_in_line_with_the_supply_are_wired_round_each_other(self):
		result, wires = self.route((0, 0), [], [(40, 0), (80, 0), (120, 0)])
		self.assertEqual((result["clashes"], result["main"]), (0, "v"))
		self.assertEqual([c[:2] for c in (w[-1] for w in wires)], [[40.0, 0.0], [80.0, 0.0], [120.0, 0.0]])
		# Made to run along the row, they would pass over each other's connections: that is reported.
		result, _wires = self.route((0, 0), [], [(40, 0), (80, 0), (120, 0)], direction="h")
		self.assertGreater(result["clashes"], 0)

	def test_rounded_corners_share_a_centre_and_keep_the_spacing(self):
		_result, wires = self.route(
			(0, 0), [(100, 0), (100, 200)], [(140, 150), (180, 200), (60, 180)], radius=4.0
		)
		arcs = []
		for corners in wires:
			vertices = self.lisp.call("il-route-round", corners)
			start = next(i for i, v in enumerate(vertices) if v[2])
			arc = self.lisp.call("il-bulge-arc", vertices[start], vertices[start + 1], vertices[start][2])
			self.assertAlmostEqual(abs(arc[3]), math.pi / 2)
			arcs.append((arc[0], arc[1]))
			# The drawn length is the square path less the corners cut.
			square = self.lisp.call("il-path-length", corners, None)[0].cdr
			cut = sum((2 - math.pi / 2) * r for r in self.radii(vertices))
			self.assertAlmostEqual(
				self.lisp.call("il-path-length", vertices, None)[0].cdr, square - cut, places=3
			)
		for center, _radius in arcs:
			self.assertAlmostEqual(center[0], arcs[0][0][0])
			self.assertAlmostEqual(center[1], arcs[0][0][1])
		self.assertEqual(sorted(round(radius, 6) for _center, radius in arcs), [4.0, 10.0, 16.0])

	def radii(self, vertices):
		return [math.dist(a[:2], b[:2]) / math.sqrt(2) for a, b in segments(vertices) if a[2]]

	def test_a_radius_too_big_for_a_leg_is_cut_down(self):
		corners = lst(
			[lst([float(x), float(y), 0.0, 50.0]) for x, y in [(0, 0), (20, 0), (20, 10), (60, 10)]]
		)
		vertices = self.lisp.call("il-route-round", corners)
		self.assertEqual([round(r, 6) for r in self.radii(vertices)], [5.0, 5.0])
		self.assertEqual((vertices[0][:2], vertices[-1][:2]), ([0.0, 0.0], [60.0, 10.0]))

	def test_any_layout_ends_exactly_squarely_and_without_crossing(self):
		seed = random.Random(7)
		paths = ([], [(150, 0)], [(0, 150)], [(150, 0), (150, 200)], [(0, 150), (-250, 150)])
		for trial in range(40):
			cells = seed.sample(
				[(i, j) for i in range(-6, 7) for j in range(-6, 7) if i and j], seed.randint(2, 9)
			)
			ends = [(i * 90 + 37, j * 90 + 41) for i, j in cells]
			corners = paths[trial % len(paths)]
			result, wires = self.route((0, 0), corners, ends)
			with self.subTest(trial=trial, corners=corners, ends=ends):
				for end, wire in zip(ends, wires, strict=True):
					self.assertEqual(tuple(wire[-1][:2]), end)
					self.assertLessEqual(math.dist(wire[0][:2], (0, 0)), SPACING * len(ends) / 2)
					for a, b in segments(wire):
						self.assertTrue(
							abs(a[0] - b[0]) < 1e-6 or abs(a[1] - b[1]) < 1e-6, "square legs only"
						)
				crossed = sum(
					crossings(one, other) > 0 for i, one in enumerate(wires) for other in wires[i + 1 :]
				)
				self.assertLessEqual(crossed, result["clashes"], "every crossing is reported")
				self.assertEqual(result["clashes"], 0)

	def test_wire_rows_total_each_kind_and_everything(self):
		def wire(id_, end, kind, inches):
			return cad.to_alist({"id": id_, "from": "PS-01", "to": end, "kind": kind, "length_in": inches})

		model = cad.to_alist(
			{
				"wires": lst(
					[
						wire("W-10", "L1-02", "lv", 120.0),
						wire("W-02", "FX-0001", "lv", 60.0),
						wire("W-03", "DEC-01", "data", 30.0),
					]
				),
				"fixtures": lst([cad.to_alist({"id": "FX-0001", "circuit": "4"})]),
			}
		)
		self.assertEqual(
			self.lisp.call("il-wire-rows", model),
			[
				["WIRE", "FROM", "TO", "KIND", "LENGTH FT"],
				["W-02", "PS-01", "FX-0001 ckt 4", "Class 2 low voltage", "5"],
				["W-03", "PS-01", "DEC-01", "Data", "2.5"],
				["W-10", "PS-01", "L1-02", "Class 2 low voltage", "10"],
				["", "", "2 wires", "Class 2 low voltage", "15"],
				["", "", "1 wire", "Data", "2.5"],
				["TOTAL", "", "3 wires", "", "17.5"],
			],
		)


class Command(cad.ToolkitDrawing):
	"""ILROUTE (and ILWIRE, ILCONNECT) on the fake drawing."""

	def setUp(self):
		super().setUp()
		self.queue, self.printed = [], []
		self.lisp.set("getpoint", lambda *a: self.point())
		self.lisp.set("getdist", lambda *a: self.queue.pop(0) if self.queue else None)
		self.lisp.set("princ", lambda text=None: self.printed.append(text) or text)
		self.psu = self.drawing.insert(
			"50",
			"IL-PSUTAG",
			(0.0, 0.0, 0.0),
			48.0,
			{"kind": "PSU", "id": "PS-01", "self": "50"},
			[
				("TAG", "PS-01", (0.0, 0.0, 0.0), 4.5),
				("LOAD", "", (0.0, 0.0, 0.0), 4.5),
				("MODEL", "", (0.0, 0.0, 0.0), 4.5),
			],
		)

	def point(self):
		value = self.queue.pop(0) if self.queue else None
		return lst([float(value[0]), float(value[1]), 0.0]) if isinstance(value, tuple) else value

	def run_at(self, handle, run_id, x, y, length=48, **extra):
		return self.drawing.polyline(
			handle,
			[(x, y), (x + length, y)],
			{"kind": "RUN", "id": run_id, "type": "L1", "style": "preset:P1", "self": handle, **extra},
			closed=False,
		)

	def fixture(self, handle, id_, x, y, **extra):
		return self.drawing.insert(
			handle,
			"ILX-D1",
			(float(x), float(y), 0.0),
			48.0,
			{"kind": "FIXTURE", "id": id_, "type": "D1", "self": handle, **extra},
		)

	def ilroute(self, *prompts, select=None, words=()):
		self.queue, self.printed = list(prompts), []
		self.drawing.selection = select if select is not None else []
		self.answers["getkword"] = list(words)
		self.lisp.call("c:ILROUTE")
		self.assertEqual((self.queue, self.answers["getkword"]), ([], []), "every answer was asked for")
		return self.wires()

	def wires(self):
		return [e for e in self.drawing.order if self.drawing.xdata[e].get("kind") == "WIRE"]

	def tags(self, wire):
		d = self.drawing
		return [
			e for e in d.order if d.value(e, 2) == "IL-WIRETAG" and d.xdata[e].get("owner") == wire.handle
		]

	def text(self):
		return "".join(str(item) for item in self.printed if item)

	def model_wires(self):
		return [alist(wire) for wire in alist(self.lisp.call("il-model"))["wires"]]

	def test_selected_runs_are_wired_as_ilwire_would_and_connected(self):
		d = self.drawing
		runs = [self.run_at(f"1{i}", f"L1-0{i}", 60 * i, 100) for i in (3, 1, 2)]
		wires = self.ilroute((0, 0), select=[*runs, self.psu], words=[None, None])
		self.assertEqual(
			[d.xdata[w] for w in wires],
			[
				{
					"kind": "WIRE",
					"id": f"W-0{i}",
					"from": "PS-01",
					"to": f"L1-0{i}",
					"wire": "lv",
					"self": w.handle,
					"sv": "1",
				}
				for i, w in enumerate(wires, 1)
			],
		)
		self.assertEqual(
			{(d.value(w, 0), d.value(w, 8), d.value(w, 70)) for w in wires},
			{("LWPOLYLINE", "E-LITE-WIRE-CL2", 0)},
		)
		self.assertEqual(d.vertices(wires[0]), [(0.0, 6.0), (60.0, 6.0), (60.0, 100.0)])
		self.assertEqual(d.vertices(wires[2]), [(0.0, -6.0), (180.0, -6.0), (180.0, 100.0)])
		# A tag each, on the part of the wire that runs alone, with its own length.
		tags = [self.tags(w) for w in wires]
		self.assertEqual([len(t) for t in tags], [1, 1, 1])
		self.assertEqual(
			[d.value(t[0], 10) for t in tags], [(60.0, 53.0, 0.0), (120.0, 53.0, 0.0), (180.0, 53.0, 0.0)]
		)
		self.assertEqual([d.value(d.attribute(t[0], "LENGTH"), 1) for t in tags], ["12.8'", "18.3'", "23.8'"])
		self.assertIn("3 wires, 55 ft of path", self.text())
		# Connected like ILCONNECT, and known to the model the package is written from.
		self.assertEqual(d.xdata[self.psu]["runs"], "L1-01,L1-02,L1-03")
		self.assertEqual(
			[(w["id"], w["to"], w["kind"], w["length_in"]) for w in self.model_wires()],
			[("W-01", "L1-01", "lv", 154), ("W-02", "L1-02", "lv", 220), ("W-03", "L1-03", "lv", 286)],
		)

	def test_each_wire_is_edited_and_measured_on_its_own(self):
		d = self.drawing
		wires = self.ilroute(
			(0, 0),
			select=[self.run_at("11", "L1-01", 60, 100), self.run_at("12", "L1-02", 120, 100)],
			words=[None, "No"],
		)
		self.assertNotIn("runs", d.xdata[self.psu])
		before = d.value(d.attribute(self.tags(wires[1])[0], "LENGTH"), 1)
		groups = d.groups[wires[0]]
		groups[max(i for i, g in enumerate(groups) if g[0] == 10)] = (10, (60.0, 220.0))  # a grip edit
		self.lisp.call("c:ILUPDATE")
		self.assertEqual(d.value(d.attribute(self.tags(wires[0])[0], "LENGTH"), 1), "23.1'")
		self.assertEqual(d.value(d.attribute(self.tags(wires[1])[0], "LENGTH"), 1), before)

	def test_wires_route_again_in_place_after_a_move_or_with_other_settings(self):
		d = self.drawing
		run, other = self.run_at("11", "L1-01", 60, 100), self.run_at("12", "L1-02", 120, 100)
		first, second = self.ilroute((0, 0), select=[run, other], words=[None, None])
		d.groups[run] = [g if g[0] != 10 else (10, (g[1][0], g[1][1] + 50)) for g in d.groups[run]]
		# A window over everything: the wires are routed again, the runs they serve are not wired twice.
		self.ilroute(
			"Settings",
			4.0,
			3.0,
			(0, 0),
			select=[run, first, other, second, *self.tags(first)],
			words=["Horizontal", "Rounded", None, None],
		)
		self.assertEqual(self.wires(), [first, second])
		self.assertEqual((d.xdata[first]["id"], d.xdata[second]["id"]), ("W-01", "W-02"))
		self.assertEqual(d.vertices(first), [(0.0, 2.0), (57.0, 2.0), (60.0, 5.0), (60.0, 150.0)])
		self.assertEqual([round(v, 6) for c, v in d.groups[first] if c == 42], [0.0, 0.414214, 0.0, 0.0])
		self.assertEqual(len(self.tags(first)), 1)
		settings = self.settings()
		self.assertEqual(
			[settings[k] for k in ("route_spacing_in", "route_direction", "route_radius_in", "route_leave")],
			[4, "h", 3, "nearest"],
		)
		# Selecting only the runs says they are wired rather than doubling the wires.
		self.ilroute((0, 0), select=[run, other], words=[None])
		self.assertIn("Already wired to PS-01: L1-01, L1-02", self.text())
		self.assertEqual(self.wires(), [first, second])

	def test_a_wire_ilwire_drew_towards_the_supply_keeps_its_direction(self):
		d = self.drawing
		run = self.run_at("11", "L1-01", 60, 100)
		old = d.polyline(
			"2A",
			[(60, 100), (10, 40), (0, 0)],
			{"kind": "WIRE", "id": "W-07", "from": "L1-01", "to": "PS-01", "wire": "lv", "self": "2A"},
			closed=False,
		)
		self.ilroute((0, 0), select=[old], words=[None, None])
		self.assertEqual(d.vertices(old), [(60.0, 100.0), (0.0, 100.0), (0.0, 0.0)])
		self.assertEqual(
			(d.xdata[old]["id"], d.xdata[old]["from"], d.xdata[run].get("cabinet")), ("W-07", "L1-01", None)
		)

	def test_picked_points_are_exact_and_corners_guide_the_wires(self):
		d = self.drawing
		run, fixture = self.run_at("11", "L1-01", 200, 100), self.fixture("60", "FX-0001", 260, 40)
		d.picks = {(212.5, 100.0): run, (260.0, 40.0): fixture}
		wires = self.ilroute(
			(0, 0),
			(999, 999),
			(212.5, 100),
			(260, 40),
			None,
			(100, 0),
			(5, 5),
			"Undo",
			(100, 70),
			select=[],
			words=["Data"],
		)
		self.assertIn("pick again", self.text())
		self.assertEqual([d.xdata[w]["to"] for w in wires], ["L1-01", "FX-0001"])
		self.assertEqual([d.value(w, 8) for w in wires], ["E-LITE-DATA"] * 2)
		self.assertEqual(d.vertices(wires[0]), [(0.0, 3.0), (97.0, 3.0), (97.0, 100.0), (212.5, 100.0)])
		self.assertEqual(d.vertices(wires[1]), [(0.0, -3.0), (103.0, -3.0), (103.0, 40.0), (260.0, 40.0)])

	def test_a_double_end_run_gets_a_wire_to_each_end(self):
		wires = self.ilroute(
			(0, 0), select=[self.run_at("11", "L1-01", 60, 100, feed="double-end")], words=[None, "No"]
		)
		self.assertEqual([self.drawing.vertices(w)[-1] for w in wires], [(60.0, 100.0), (108.0, 100.0)])

	def test_wires_that_do_not_fit_the_symbol_all_start_at_the_picked_point(self):
		runs = [self.run_at(f"1{i}", f"L1-0{i}", 60 * i, 100) for i in range(1, 6)]
		wires = self.ilroute((0, 0), select=runs, words=[None, "No"])
		self.assertEqual({self.drawing.vertices(w)[0] for w in wires}, {(0.0, 0.0)})
		self.assertEqual(
			self.drawing.vertices(wires[0]), [(0.0, 0.0), (0.0, 12.0), (60.0, 12.0), (60.0, 100.0)]
		)
		# In a cabinet with room for them they start side by side.
		cabinet = self.drawing.polyline(
			"70",
			[(-20, -20), (20, -20), (20, 20), (-20, 20)],
			{"kind": "CABINET", "id": "CAB-01", "self": "70"},
		)
		self.drawing.picks = {(10.0, 0.0): cabinet}
		wires = self.ilroute((10, 0), select=runs, words=["Line"])[5:]
		self.assertEqual(
			[self.drawing.vertices(w)[0] for w in wires],
			[(10.0, 12.0), (10.0, 6.0), (10.0, 0.0), (10.0, -6.0), (10.0, -12.0)],
		)

	def test_connecting_moves_a_run_off_its_other_supply(self):
		d = self.drawing
		other = d.insert(
			"51",
			"IL-PSUTAG",
			(500.0, 0.0, 0.0),
			48.0,
			{"kind": "PSU", "id": "PS-02", "self": "51", "runs": "L1-01,L1-09"},
		)
		self.run_at("19", "L1-09", 600, 100)
		self.ilroute((0, 0), select=[self.run_at("11", "L1-01", 60, 100)], words=[None, "Yes"])
		self.assertEqual((d.xdata[self.psu]["runs"], d.xdata[other]["runs"]), ("L1-01", "L1-09"))

	def test_ilconnect_adds_and_removes_as_before(self):
		d = self.drawing
		runs = [self.run_at("11", "L1-01", 60, 100), self.run_at("12", "L1-02", 120, 100)]
		d.xdata[self.psu]["cabinet"] = "CAB-01"
		self.lisp.set("entsel", lambda *a: lst([self.psu, lst([0.0, 0.0, 0.0])]))
		d.selection = runs
		self.lisp.call("c:ILCONNECT")
		self.assertEqual((d.xdata[self.psu]["runs"], d.xdata[runs[0]]["cabinet"]), ("L1-01,L1-02", "CAB-01"))
		d.selection, self.answers["getkword"] = runs[:1], ["Remove"]
		self.lisp.call("c:ILCONNECT")
		self.assertEqual(d.xdata[self.psu]["runs"], "L1-02")

	def test_controls_and_symbols_under_wires_are_wire_ends(self):
		d = self.drawing
		control = d.insert(
			"52", "IL-CONTROLLER", (300.0, 0.0, 0.0), 19.2, {"kind": "CONTROL", "id": "CTL-01", "self": "52"}
		)
		self.run_at("11", "L1-01", 0, 500)
		d.picks = {(300.0, 0.0): control}

		def end_at(x, y):
			return self.lisp.call("il-end-at", lst([float(x), float(y), 0.0]))

		self.assertEqual(end_at(300, 0), "CTL-01")
		self.assertEqual(self.lisp.call("il-connect-points", control), [[326.88, 17.52]])
		# A pick finds the wire on top; the PSU under it is still the end.
		wire = d.polyline(
			"2A", [(0, 0), (120, 0)], {"kind": "WIRE", "id": "W-01", "self": "2A"}, closed=False
		)
		d.picks = {(5.0, 0.0): wire}
		self.assertEqual(end_at(5, 0), "PS-01")
		self.assertIsNone(end_at(60, 0))

	def test_lengths_lists_every_wire_and_draws_the_schedule(self):
		self.drawing.polyline(
			"2A",
			[(0, 0), (120, 0)],
			{"kind": "WIRE", "id": "W-09", "from": "PS-01", "to": "L1-01", "wire": "line", "self": "2A"},
			closed=False,
		)
		self.ilroute((0, 0), select=[self.run_at("11", "L1-01", 60, 60, copies="3")], words=[None, "No"])
		self.assertIn("1 wire, 10 ft of path; 20 ft with the other wires at PS-01", self.text())
		self.ilroute("Lengths", (0, -200))
		self.assertIn("TOTAL  2 wires  20 ft", self.text())
		self.assertIn("counted once", self.text())
		table = [self.drawing.value(e, 1) for e in self.drawing.order if self.drawing.value(e, 0) == "TEXT"]
		self.assertEqual(table[:5], ["WIRE", "FROM", "TO", "KIND", "LENGTH FT"])
		self.assertEqual(table[-5:], ["TOTAL", "", "2 wires", "", "20"])

	def test_nothing_picked_draws_nothing(self):
		before = list(self.drawing.order)
		self.ilroute(None)
		self.ilroute((0, 0), None, words=[None])
		self.assertEqual(self.drawing.order, before)

	def test_a_wire_to_a_fixture_passes_ilcheck_and_the_portal(self):
		d = self.drawing
		self.store["SETTINGS"] = json.dumps({"symbol_scale": 48, "schedule": "SCH-1"})
		d.define_block("ILX-D1", (0.0, 0.0, 0.0), [("CIRCLE", [(8, "0"), (10, (0.0, 0.0, 0.0)), (40, 0.1)])])
		defn = {
			"code": "D1",
			"description": "Downlight",
			"manufacturer_name": "Acme",
			"fixture_model_number": "A1",
			"size_rule": "symbol",
			"unit_scale": 1,
		}
		self.lisp.call("il-type-save", cad.from_python_json(defn))
		self.ilroute((0, 0), select=[self.fixture("60", "FX-0001", 100, 40, circuit="4")], words=[None])
		self.assertEqual([w["to"] for w in self.model_wires()], ["FX-0001"])
		self.assertEqual(self.lisp.call("il-wire-rows", self.lisp.call("il-model"))[1][2], "FX-0001 ckt 4")
		self.lisp.run(
			'(setq the-model (il-model) the-catalog (il-obj (list (cons "snapshot_hash" "a") (cons "hash" "b"))))'
		)
		issues = [alist(i)["code"] for i in self.lisp.run('(il-check the-model nil "2026-12-31")') or []]
		self.assertNotIn("WIRE_UNKNOWN_END", issues)
		package = to_python_json(self.lisp.run('(il-package the-model the-catalog nil "test")'))
		self.assertEqual([p["to"] for p in package["wire_paths"]], ["FX-0001"])
		with load_service(ROOT + ".system_design.ilq_schema") as (schema, _frappe):
			self.assertEqual([p for p in schema.reference_problems(package) if "FX-0001" in p], [])
			package["fixtures"] = []
			self.assertEqual(
				[p for p in schema.reference_problems(package) if "FX-0001" in p],
				["wire_paths/0/to: Unknown end: FX-0001"],
			)


class Names(unittest.TestCase):
	def test_no_function_is_defined_twice(self):
		# The files are joined into one: a second definition silently replaces the first.
		names = [
			form[1].name
			for path in sorted(cad.LISP.glob("*.lsp"))
			for form in cad.mini_lisp.read_all(path.read_text(encoding="ascii"))
			if isinstance(form, list) and form[0] is cad.Sym("DEFUN")
		]
		self.assertEqual(sorted({name for name in names if names.count(name) > 1}), [])


if __name__ == "__main__":
	unittest.main()
