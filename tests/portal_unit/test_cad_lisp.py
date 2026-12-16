"""The AutoCAD toolkit's pure AutoLISP (draw-to-quote plan 1.7, 3.10), run in CI by the mini interpreter.

The math must match the golden cases (and so the configurator), the JSON reader must read the CAD
catalog, and the package the LISP writes must pass the same ``ilq/2`` validator the portal import uses.
"""

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from test_services import ROOT, load_service

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from tools.cad_toolkit import package_bundle
from tools.cad_toolkit.reference import cad_subset
from tools.cad_toolkit.test import mini_lisp
from tools.cad_toolkit.test.mini_lisp import (
	Sym,
	alist,
	from_python_json,
	lst,
	to_alist,
	to_python_json,
)

LISP = REPO / "tools/cad_toolkit/lisp"
FIXTURES = REPO / "tools/system_designer/fixtures/cad"
PURE = (
	"il-util.lsp",
	"il-json.lsp",
	"il-math.lsp",
	"il-sha256.lsp",
	"il-catalog.lsp",
	"il-model.lsp",
	"il-controls.lsp",
)
CASES = json.loads((FIXTURES / "lisp-subset.json").read_text(encoding="utf-8"))


def interpreter():
	interp = mini_lisp.Interpreter()
	for name in PURE:
		interp.load(LISP / name)
	return interp


def plain(value):
	"""LISP results as Python: alists become dicts, T/nil booleans where the reference has them."""
	if (
		isinstance(value, list)
		and value
		and all(
			isinstance(item, mini_lisp.Pair) or (isinstance(item, list) and isinstance(item[0], str))
			for item in value
		)
	):
		return {key: plain(item) for key, item in alist(value).items()}
	if isinstance(value, list):
		return [plain(item) for item in value]
	if value is mini_lisp.T:
		return True
	return value


class GoldenMath(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.lisp = interpreter()

	def test_cut_snap(self):
		for case in CASES["cut_snap"]:
			with self.subTest(case):
				result = plain(
					self.lisp.call(
						"il-cut-snap",
						float(case["length_in"]),
						case["cut_mm"],
						mini_lisp.T if case["free_cut"] else None,
					)
				)
				self.assertEqual(result, case["expected"])

	def test_run_split(self):
		for case in CASES["run_split"]:
			with self.subTest(case):
				result = plain(
					self.lisp.call(
						"il-run-split",
						float(case["length_in"]),
						case["w_per_ft"],
						case["cut_mm"],
						mini_lisp.T if case["free_cut"] else None,
						case["max_run_vd_ft"],
						case["override_ft"],
					)
				)
				expected = dict(case["expected"])
				self.assertEqual(result["runs_count"], expected["runs_count"])
				self.assertEqual(result["max_run_ft"], expected["max_run_ft"])
				self.assertEqual(result["pct_of_max"], expected["pct_of_max"])
				self.assertEqual(result["runs_in"], expected["runs_in"])

	def test_psu_load(self):
		for case in CASES["psu_load"]:
			with self.subTest(case):
				result = plain(
					self.lisp.call(
						"il-psu-load", lst(case["loads_w"]), case["rated_w"], case["usable_load_factor"]
					)
				)
				expected = dict(case["expected"])
				self.assertEqual(bool(result.get("over")), expected.pop("over"))
				result.pop("over", None)
				self.assertEqual(result, expected)

	def test_path_length(self):
		for case in CASES["path_length"]:
			with self.subTest(case):
				vertices = lst(lst(float(v) for v in vertex) for vertex in case["vertices"])
				result = plain(
					self.lisp.call("il-path-length", vertices, mini_lisp.T if case["closed"] else None)
				)
				self.assertEqual(result, case["expected"])

	def test_split_vertices_at_jumpers(self):
		vertices = lst([lst([0.0, 0.0, 0.0]), lst([48.0, 0.0, 0.0]), lst([48.0, 30.0, 0.0])])
		segments = self.lisp.call("il-split-vertices", vertices, lst([1]))
		self.assertEqual(len(segments), 2)
		self.assertEqual(plain(segments[0]), [[0.0, 0.0, 0.0], [48.0, 0.0, 0.0]])
		self.assertEqual(plain(segments[1]), [[48.0, 0.0, 0.0], [48.0, 30.0, 0.0]])

	def test_kit_quantity(self):
		for case in CASES["kit_quantity"]:
			with self.subTest(case):
				self.assertEqual(self.lisp.call("il-kit-quantity", case["length_in"], case["stock_in"]), case["expected"])

	def test_linear_lit(self):
		for case in CASES["linear_lit"]:
			with self.subTest(case):
				result = plain(
					self.lisp.call(
						"il-linear-lit",
						lst([float(value) for value in case["lengths_in"]]),
						case["endcap_in"],
						case["leader_in"],
						case["cut_mm"],
						mini_lisp.T if case["free_cut"] else None,
					)
				)
				self.assertEqual(result, case["expected"])

	def test_number_text(self):
		self.assertEqual(self.lisp.call("il-num->str", 12.5, 4), "12.5")
		self.assertEqual(self.lisp.call("il-num->str", 12.0, 2), "12")
		self.assertEqual(self.lisp.call("il-num->str", -0.00001, 2), "0")
		self.assertEqual(self.lisp.call("il-round-even", 2.5), 2)
		self.assertEqual(self.lisp.call("il-round-even", 3.5), 4)


class Copies(unittest.TestCase):
	"""Pure parts of ILUPDATE's copy handling and ILSETUP's rescale."""

	@classmethod
	def setUpClass(cls):
		cls.lisp = interpreter()

	def copies(self, *records):
		result = self.lisp.call("il-copies", lst(lst(record) for record in records))
		return [(pair.car, pair.cdr) for pair in result or []]

	def test_copies_keep_the_oldest_and_renumber_the_rest(self):
		self.assertEqual(
			self.copies(["a", "L1-01", None, "1A"], ["b", "L1-01", None, "2B"], ["c", "L1-02", None, "2C"]),
			[("b", "1A")],
		)

	def test_the_entity_on_its_own_handle_keeps_the_id(self):
		# "a" was pasted from another drawing (new, smaller handle, stale self); "b" is the tagged original.
		self.assertEqual(self.copies(["a", "L1-01", "9F", "1A"], ["b", "L1-01", "2B", "2B"]), [("a", "2B")])

	def test_handles_compare_as_hex_numbers(self):
		self.assertEqual(self.copies(["a", "L1-01", None, "FF"], ["b", "L1-01", None, "100"]), [("b", "FF")])

	def test_unique_and_missing_ids_are_not_copies(self):
		self.assertEqual(
			self.copies(["a", "L1-01", None, "1A"], ["b", None, None, "1B"], ["c", "", None, "1C"]), []
		)

	def test_id_prefix(self):
		for given, expected in (("L1-03", "L1-"), ("CAB-2", "CAB-"), ("kitchen", "kitchen-"), ("W-10", "W-")):
			self.assertEqual(self.lisp.call("il-id-prefix", given), expected)

	def test_scale_about(self):
		self.assertEqual(
			self.lisp.call("il-scale-about", lst([10.0, 10.0, 0.0]), lst([20.0, 30.0, 0.0]), 0.5),
			[15.0, 20.0, 0.0],
		)


class Polylines(unittest.TestCase):
	"""Pure geometry behind ILJUMPER, ILFEED and tag placement."""

	@classmethod
	def setUpClass(cls):
		cls.lisp = interpreter()

	def call(self, name, *args):
		return self.lisp.call(name, *args)

	def v(self, *points):
		return lst(lst([float(x), float(y), float(b)]) for x, y, b in points)

	def length(self, vertices):
		return plain(self.call("il-path-length", vertices, None))["length_in"]

	def assertPoint(self, actual, expected):
		for a, e in zip(actual, expected, strict=True):
			self.assertAlmostEqual(a, e, places=6)

	def test_bulge_arc(self):
		center, radius, start, sweep = self.call("il-bulge-arc", lst([0.0, 0.0]), lst([2.0, 0.0]), 1.0)
		self.assertPoint(center, [1.0, 0.0])
		self.assertAlmostEqual(radius, 1.0)
		self.assertAlmostEqual(abs(start), math.pi)
		self.assertAlmostEqual(sweep, math.pi)
		self.assertIsNone(self.call("il-bulge-arc", lst([0.0, 0.0]), lst([2.0, 0.0]), 0.0))

	def test_path_point(self):
		self.assertPoint(
			self.call("il-path-point", self.v((0, 0, 0), (10, 0, 0), (10, 10, 0)), 0.5), [10.0, 0.0, 0.0]
		)
		self.assertPoint(self.call("il-path-point", self.v((0, 0, 1), (2, 0, 0)), 0.5), [1.0, -1.0, 0.0])

	def test_jumper_target_splits_a_straight_run(self):
		kind, index, u, point = self.call(
			"il-jumper-target", self.v((0, 0, 0), (48, 0, 0)), lst([20.0, 1.0, 0.0]), 4.8
		)
		self.assertEqual((kind, index), ("split", 0))
		self.assertAlmostEqual(u, 20 / 48)
		self.assertPoint(point, [20.0, 0.0])

	def test_jumper_target_snaps_to_a_nearby_vertex_or_an_end(self):
		vertices = self.v((0, 0, 0), (48, 0, 0), (48, 30, 0))
		self.assertEqual(self.call("il-jumper-target", vertices, lst([47.0, 2.0, 0.0]), 4.8), ["vertex", 1])
		self.assertEqual(self.call("il-jumper-target", vertices, lst([2.0, 0.5, 0.0]), 4.8), ["vertex", 0])

	def test_snapped_points_land_exactly(self):
		vertices = self.v((0, 0, 0), (48, 0, 0), (48, 30, 0))
		kind, index, _u, point = self.call("il-jumper-target", vertices, lst([47.0, 0.0, 0.0]), 0.01)
		self.assertEqual((kind, index), ("split", 0))
		self.assertPoint(point, [47.0, 0.0])
		self.assertEqual(
			self.call("il-jumper-target", vertices, lst([48.0, 0.004, 0.0]), 0.01), ["vertex", 1]
		)
		self.assertEqual(
			self.call("il-jumper-target", vertices, lst([47.995, -2.0, 0.0]), 0.01), ["vertex", 1]
		)  # off the run, its nearest point is the corner
		self.assertAlmostEqual(self.call("il-distance-to-path", vertices, None, lst([20.0, 3.0, 0.0])), 3.0)
		self.assertAlmostEqual(
			self.call(
				"il-distance-to-path",
				self.v((0, 0, 0), (10, 0, 0), (10, 10, 0)),
				mini_lisp.T,
				lst([5.0, 5.5, 0.0]),
			),
			0.5 / math.sqrt(2),
			places=6,
		)  # the closing side counts

	def test_insert_vertex_keeps_the_path(self):
		straight = self.call("il-insert-vertex", self.v((0, 0, 0), (48, 0, 0)), 0, 0.25)
		self.assertEqual(plain(straight), [[0.0, 0.0, 0.0], [12.0, 0.0, 0.0], [48.0, 0.0, 0.0]])
		arc = self.v((0, 0, 1), (2, 0, 0))
		split = self.call("il-insert-vertex", arc, 0, 0.5)
		self.assertPoint(split[1][:2], [1.0, -1.0])
		self.assertAlmostEqual(split[0][2], math.tan(math.pi / 8))
		self.assertAlmostEqual(self.length(split), self.length(arc), places=3)

	def pieces(self, vertices, closed=False, breaks=(), spans=(), jumper=12.0):
		result = self.call(
			"il-run-pieces",
			self.v(*vertices),
			mini_lisp.T if closed else None,
			lst(breaks),
			lst(spans),
			jumper,
		)
		return [(self.length(piece[0]), piece[1] is mini_lisp.T, piece[2]) for piece in result or []]

	def test_spans_are_jumper_cable_not_tape(self):
		line = [(0, 0, 0), (60, 0, 0), (96, 0, 0), (156, 0, 0)]
		self.assertEqual(self.pieces(line, spans=[1]), [(60.0, True, 36.0), (60.0, False, None)])
		self.assertEqual(
			self.pieces(line, spans=[0]), [(96.0, False, None)]
		)  # a span at an end joins nothing
		self.assertEqual(self.pieces(line, breaks=[1], spans=[2]), [(60.0, True, 12.0), (36.0, False, None)])
		self.assertEqual(self.pieces(line, spans=[0, 1, 2]), [])
		self.assertEqual(self.pieces(line), [(156.0, False, None)])

	def test_closed_runs_keep_their_closing_side(self):
		square = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)]
		self.assertEqual(self.pieces(square, closed=True), [(40.0, False, None)])
		self.assertEqual(
			self.pieces(square, closed=True, breaks=[2]), [(20.0, True, 12.0), (20.0, False, None)]
		)

	def test_span_bookkeeping(self):
		self.assertEqual(self.call("il-split-spans", lst([1, 3]), 1), [1, 2, 4])
		self.assertEqual(self.call("il-reverse-spans", lst([0, 1]), 5), [2, 3])
		self.assertEqual(self.call("il-span-group", lst([1, 2, 5]), 2), [1, 2])
		self.assertIsNone(self.call("il-span-group", lst([1, 2]), 3))
		self.assertEqual(
			self.call(
				"il-nearest-segment", self.v((0, 0, 0), (10, 0, 0), (10, 10, 0)), lst([11.0, 6.0, 0.0])
			),
			1,
		)

	def test_arc_piece(self):
		piece = self.call("il-arc-piece", lst([0.0, 0.0, 0.0]), 10.0, 0.0, math.pi / 2)
		self.assertPoint(piece[0], [10.0, 0.0, math.tan(math.pi / 8)])
		self.assertPoint(piece[1][:2], [0.0, 10.0])
		wrapped = self.call("il-arc-piece", lst([0.0, 0.0, 0.0]), 10.0, 3 * math.pi / 2, math.pi / 2)
		self.assertAlmostEqual(wrapped[0][2], math.tan(math.pi / 4))  # 270 -> 90 degrees sweeps 180

	def test_chain_joins_touching_pieces_in_any_order_and_direction(self):
		pieces = lst(
			[
				self.v((10, 0, 0), (10, 10, 0)),
				self.v((0, 0, 0), (10, 0, 0)),
				self.v((20, 10, 0), (10, 10, 0)),
				self.v((50, 50, 0), (60, 50, 0)),
			]
		)
		chains = self.call("il-chain-pieces", pieces, 0.01)
		self.assertEqual(len(chains), 2)
		joined = [vertex[:2] for vertex in chains[0][0]]
		self.assertIn(
			joined,
			(
				[[20.0, 10.0], [10.0, 10.0], [10.0, 0.0], [0.0, 0.0]],
				[[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [20.0, 10.0]],
			),
		)
		self.assertEqual(sorted(chains[0][1:]), [0, 1, 2])
		self.assertEqual(chains[1][1:], [3])

	def test_reverse_keeps_the_path_and_moves_breaks(self):
		vertices = self.v((0, 0, 0.5), (10, 0, 0), (10, 10, 0))
		reversed_ = self.call("il-reverse-vertices", vertices)
		self.assertPoint(reversed_[0][:2], [10.0, 10.0])
		self.assertAlmostEqual(reversed_[1][2], -0.5)
		self.assertAlmostEqual(self.length(reversed_), self.length(vertices), places=6)
		self.assertPoint(self.call("il-path-point", reversed_, 1.0), [0.0, 0.0, 0.0])
		self.assertEqual(self.call("il-reverse-breaks", lst([1]), 4), [2])
		self.assertEqual(self.call("il-shift-breaks", lst([1, 3]), 1), [1, 4])


class Ename:
	def __init__(self, drawing, handle):
		self.drawing, self.handle = drawing, handle

	def __repr__(self):
		return f"<Entity name: {self.handle}>"


class FakeDrawing:
	"""Just enough of AutoCAD's entity API (entget, entmod, ssget _X and at a point, handent, entnext) to
	run the toolkit's ILUPDATE copy pass, ILSETUP rescale and commands against entities built in Python.
	An erased entity's entget is nil, like AutoCAD's; ``picks`` maps (x, y) to what a pick there finds.
	Block definitions (entmake BLOCK ... ENDBLK, tblsearch/tblobjname/tblnext "BLOCK", entnext through a
	definition) are kept in ``blocks``; a toolkit IL-* block reads as defined, like a drawing after ILSETUP.
	``selection`` answers a user selection (ssget with no mode), ``implied`` the pickfirst set (ssget "_I")."""

	def __init__(self, interp):
		self.order, self.groups, self.xdata, self.picks, self.made = [], {}, {}, {}, 0
		self.blocks, self.building, self.cursor = {}, None, None
		self.selection, self.implied = None, None
		for name, function in {
			"entget": self.entget,
			"entmod": self.entmod,
			"entupd": lambda ename: ename,
			"regapp": lambda name: name,
			"ssget": self.ssget,
			"sslength": len,
			"ssname": lambda ss, index: ss[index],
			"handent": self.handent,
			"entnext": self.entnext,
			"getvar": lambda name: None,
			"entmake": self.entmake,
			"entlast": self.entlast,
			"tblsearch": self.tblsearch,
			"tblobjname": self.tblobjname,
			"tblnext": self.tblnext,
			"entdel": self.entdel,
		}.items():
			interp.set(name, function)

	def add(self, kind, handle, groups, xdata=None):
		ename = Ename(self, handle)
		self.order.append(ename)
		self.groups[ename] = [(0, kind), *groups]
		self.xdata[ename] = dict(xdata or {})
		return ename

	def polyline(self, handle, points, xdata, closed=True):
		return self.add(
			"LWPOLYLINE", handle, [(70, 1 if closed else 0), *((10, (x, y)) for x, y in points)], xdata
		)

	def vertices(self, ename):
		return [value for code, value in self.groups[ename] if code == 10]

	def entdel(self, ename):
		self.order.remove(ename)
		return ename

	def live(self, ename):
		return (
			ename in self.order
			or any(ename in block["entities"] for block in self.blocks.values())
			or any(ename is block["header"] for block in self.blocks.values())
		)

	def insert(self, handle, block, point, scale, xdata=None, attributes=()):
		ename = self.add(
			"INSERT", handle, [(2, block), (10, point), (41, scale), (42, scale), (43, scale)], xdata
		)
		for offset, (tag, value, position, height) in enumerate(attributes, 1):
			self.add("ATTRIB", f"{handle}{offset}", [(2, tag), (1, value), (10, position), (40, height)])
		return ename

	def entmake(self, data):
		groups, xdata = [], {}
		for g in data:
			code = mini_lisp.car(g)
			if code == -3:
				values = [mini_lisp.cdr(item) for item in g[1][1:]]
				xdata = dict(zip(values[::2], values[1::2], strict=True))
			else:
				groups.append((code, tuple(g[1:]) if isinstance(g, list) else g.cdr))
		kind = dict(groups)[0]
		if kind == "BLOCK":
			name = dict(groups)[2]
			self.made += 1
			header = Ename(self, f"F{self.made:03X}")
			self.groups[header], self.xdata[header] = list(groups[1:]), {}
			self.blocks[name] = {"header": header, "entities": []}
			self.building = name
		elif kind == "ENDBLK":
			self.building = None
		elif self.building:
			self.made += 1
			ename = Ename(self, f"F{self.made:03X}")
			self.groups[ename] = [(0, kind), *(g for g in groups if g[0] != 0)]
			self.xdata[ename] = xdata
			self.blocks[self.building]["entities"].append(ename)
		elif kind != "SEQEND":
			self.made += 1
			self.add(kind, f"F{self.made:03X}", [g for g in groups if g[0] != 0], xdata)
		return data

	def define_block(self, name, base, entities):
		"""A block definition built in Python: ENTITIES are (kind, groups, xdata) like ``add``."""
		self.entmake(
			[mini_lisp.Pair(0, "BLOCK"), mini_lisp.Pair(2, name), mini_lisp.Pair(70, 0), [10, *base]]
		)
		for kind, groups, *xdata in entities:
			self.made += 1
			ename = Ename(self, f"F{self.made:03X}")
			self.groups[ename] = [(0, kind), *groups]
			self.xdata[ename] = dict(xdata[0]) if xdata else {}
			self.blocks[name]["entities"].append(ename)
		self.building = None

	def block_of(self, ename):
		return next((name for name, block in self.blocks.items() if ename in block["entities"]), None)

	def block_entities(self, name):
		return list(self.blocks[name]["entities"]) if name in self.blocks else []

	def tblsearch(self, table, name, *rest):
		if table.upper() == "BLOCK":
			block = next((block for key, block in self.blocks.items() if key.upper() == name.upper()), None)
			if block:
				return self.entget(block["header"])[2:]
			if name.upper().startswith("ILX-"):
				return None
		return mini_lisp.T

	def tblobjname(self, table, name):
		block = next((block for key, block in self.blocks.items() if key.upper() == name.upper()), None)
		return block["header"] if block and table.upper() == "BLOCK" else None

	def tblnext(self, table, rewind=None):
		names = sorted(self.blocks)
		if rewind is not None or self.cursor is None:
			self.cursor = 0
		if self.cursor >= len(names):
			return None
		self.cursor += 1
		return self.entget(self.blocks[names[self.cursor - 1]]["header"])[2:]

	def entlast(self):
		return next(e for e in reversed(self.order) if self.value(e, 0) != "ATTRIB")

	def handent(self, handle):
		return next((ename for ename in self.order if ename.handle == handle), None)

	def entnext(self, ename):
		for block in self.blocks.values():
			if ename is block["header"]:
				return block["entities"][0] if block["entities"] else None
			if ename in block["entities"]:
				index = block["entities"].index(ename) + 1
				return block["entities"][index] if index < len(block["entities"]) else None
		index = self.order.index(ename) + 1
		return self.order[index] if index < len(self.order) else None

	def entget(self, ename, apps=None):
		if not self.live(ename):
			return None
		data = [mini_lisp.Pair(-1, ename), mini_lisp.Pair(5, ename.handle)]
		for code, value in self.groups[ename]:
			data.append([code, *value] if isinstance(value, tuple) else mini_lisp.Pair(code, value))
		if apps and self.xdata[ename]:
			items = ["ILLUMENATE"]
			for key, value in self.xdata[ename].items():
				items += [mini_lisp.Pair(1000, key), mini_lisp.Pair(1000, value)]
			data.append([-3, items])
		return data

	def entmod(self, data):
		ename, groups = None, []
		for group in data:
			code = mini_lisp.car(group)
			if code == -1:
				ename = mini_lisp.cdr(group)
			elif code == -3:
				values = [mini_lisp.cdr(item) for item in group[1][1:]]
				self.xdata[ename] = dict(zip(values[::2], values[1::2], strict=True))
			elif code != 5:
				groups.append((code, tuple(group[1:]) if isinstance(group, list) else group.cdr))
		self.groups[ename] = groups
		return data

	def value(self, ename, code):
		return dict(self.groups[ename]).get(code)

	def attribute(self, insert, tag):
		ename = self.entnext(insert)
		while ename and self.value(ename, 0) == "ATTRIB":
			if self.value(ename, 2) == tag:
				return ename
			ename = self.entnext(ename)
		return None

	def ssget(self, mode=None, filters=None):
		import fnmatch

		if isinstance(mode, list) and isinstance(mode[0], (mini_lisp.Pair, list)):  # (ssget filters)
			mode, filters = None, mode
		if isinstance(mode, list):  # a pick at a point
			ename = self.picks.get((float(mode[0]), float(mode[1])))
			return [ename] if ename in self.order else None
		if mode == "_I" and self.implied is None:
			return None
		pool = (
			self.implied
			if mode == "_I"
			else self.selection
			if mode is None and self.selection is not None
			else self.order
		)
		found = []
		for ename in [e for e in pool if e in self.order]:
			keep = True
			for item in filters or []:
				code = mini_lisp.car(item)
				if code == -3:
					keep = keep and bool(self.xdata[ename])
				elif code in (0, 2):
					keep = keep and any(
						fnmatch.fnmatchcase(str(self.value(ename, code) or ""), pattern)
						for pattern in mini_lisp.cdr(item).split(",")
					)
			if keep:
				found.append(ename)
		return found or None


class CopiedEntities(unittest.TestCase):
	"""ILUPDATE's copy pass and ILSETUP's rescale, run through the toolkit's own AutoCAD-side code."""

	def setUp(self):
		self.lisp = mini_lisp.Interpreter()
		self.drawing = FakeDrawing(self.lisp)
		text = package_bundle.joined_lisp()
		self.lisp.run(
			text.replace(
				'(princ (strcat "\\nilLumenate CAD toolkit " *il-version* " loaded. Type ILHELP."))', ""
			)
		)

	def test_copies_get_new_ids_and_lose_portal_links(self):
		d = self.drawing
		run = {"kind": "RUN", "id": "L1-01", "type": "L1", "line_key": "row-7", "part_number": "ILL-TAPE-1"}
		original = d.polyline("1A", [(0, 0), (12, 0)], run)
		old_copy = d.polyline("2B", [(0, 20), (12, 20)], run)
		new_copy = d.polyline("2C", [(0, 40), (12, 40)], {**run, "self": "1A"})
		room = d.polyline(
			"30", [(0, 0), (10, 0), (10, 10), (0, 10)], {"kind": "ROOM", "id": "kitchen", "self": "30"}
		)
		d.insert(
			"31",
			"IL-ROOMTAG",
			(5.0, 5.0, 0.0),
			1.0,
			{"kind": "TAG", "owner": "30"},
			[("ID", "kitchen", (5.0, 5.0, 0.0), 0.1)],
		)
		room_copy = d.polyline(
			"40", [(100, 0), (110, 0), (110, 10), (100, 10)], {"kind": "ROOM", "id": "kitchen", "self": "30"}
		)
		tag_copy = d.insert(
			"41",
			"IL-ROOMTAG",
			(105.0, 5.0, 0.0),
			1.0,
			{"kind": "TAG", "owner": "30"},
			[("ID", "kitchen", (105.0, 5.0, 0.0), 0.1)],
		)
		psu = {"kind": "PSU", "id": "PS-01", "runs": "L1-01"}
		d.insert("50", "IL-PSUTAG", (0.0, 0.0, 0.0), 1.0, psu, [("TAG", "PS-01", (0.0, 0.0, 0.0), 0.1)])
		psu_copy = d.insert(
			"60", "IL-PSUTAG", (50.0, 0.0, 0.0), 1.0, psu, [("TAG", "PS-01", (50.0, 0.0, 0.0), 0.1)]
		)

		self.lisp.call("il-fix-copies", None)

		self.assertEqual(d.xdata[original]["id"], "L1-01")
		self.assertEqual(d.xdata[original]["line_key"], "row-7")
		self.assertEqual({d.xdata[old_copy]["id"], d.xdata[new_copy]["id"]}, {"L1-02", "L1-03"})
		for copy in (old_copy, new_copy):
			self.assertNotIn("line_key", d.xdata[copy])
			self.assertNotIn("part_number", d.xdata[copy])
		for ename in (original, old_copy, new_copy, room, room_copy):
			self.assertEqual(d.xdata[ename]["self"], ename.handle)
		self.assertEqual(d.xdata[room]["id"], "kitchen")
		self.assertEqual(d.xdata[room_copy]["id"], "kitchen-01")
		self.assertEqual(d.xdata[tag_copy]["owner"], "40")
		self.assertEqual(d.value(d.attribute(tag_copy, "ID"), 1), "kitchen-01")
		self.assertEqual(d.xdata[d.handent("31")]["owner"], "30")
		self.assertEqual(d.xdata[psu_copy]["id"], "PS-02")
		self.assertNotIn("runs", d.xdata[psu_copy])
		self.assertEqual(d.value(d.attribute(psu_copy, "TAG"), 1), "PS-02")

		# A second pass finds nothing left to fix.
		before = {ename: dict(d.xdata[ename]) for ename in d.order}
		self.lisp.call("il-fix-copies", None)
		self.assertEqual(before, {ename: dict(d.xdata[ename]) for ename in d.order})

	def test_a_copied_group_lists_the_copies_of_its_runs(self):
		d = self.drawing
		run = {
			"kind": "RUN",
			"id": "L1-01",
			"type": "L1",
			"copies": "4",
			"label": "Shelf",
			"line_key": "row-1",
		}
		original = d.polyline("1A", [(0, 0), (96, 0)], {**run, "self": "1A"}, closed=False)
		group = {
			"kind": "GROUP",
			"id": "G-01",
			"type": "L1",
			"runs": "L1-01",
			"include": "1",
			"line_key": "row-1",
		}
		d.insert(
			"1B",
			"IL-GROUPTAG",
			(48.0, -10.0, 0.0),
			1.0,
			{**group, "self": "1B"},
			[("TAG", "G-01", (48.0, -10.0, 0.0), 0.1)],
		)
		# ARRAY of the bay: two more runs and two more tags, each tag under its own run.
		near = d.polyline("2A", [(0, 200), (96, 200)], {**run, "self": "1A"}, closed=False)
		far = d.polyline("3A", [(0, 400), (96, 400)], {**run, "self": "1A"}, closed=False)
		far_tag = d.insert(
			"3B",
			"IL-GROUPTAG",
			(48.0, 390.0, 0.0),
			1.0,
			{**group, "self": "1B"},
			[("TAG", "G-01", (48.0, 390.0, 0.0), 0.1)],
		)
		near_tag = d.insert(
			"2B",
			"IL-GROUPTAG",
			(48.0, 190.0, 0.0),
			1.0,
			{**group, "self": "1B"},
			[("TAG", "G-01", (48.0, 190.0, 0.0), 0.1)],
		)

		self.lisp.call("il-fix-copies", None)

		self.assertEqual((d.xdata[original]["id"], d.xdata[d.handent("1B")]["runs"]), ("L1-01", "L1-01"))
		self.assertEqual(d.xdata[d.handent("1B")]["line_key"], "row-1")
		for tag, copy in ((near_tag, near), (far_tag, far)):
			self.assertEqual(d.xdata[tag]["runs"], d.xdata[copy]["id"])
			self.assertNotIn("line_key", d.xdata[tag])
			self.assertEqual(d.value(d.attribute(tag, "TAG"), 1), d.xdata[tag]["id"])
			self.assertEqual(d.xdata[copy]["copies"], "4")
		self.assertEqual({d.xdata[near_tag]["id"], d.xdata[far_tag]["id"]}, {"G-02", "G-03"})

	def test_a_group_tag_reads_as_a_model_group(self):
		d = self.drawing
		tag = d.insert(
			"1B",
			"IL-GROUPTAG",
			(0.0, 0.0, 0.0),
			1.0,
			{
				"kind": "GROUP",
				"id": "G-01",
				"type": "L1",
				"runs": "L1-01,L1-02",
				"include": "0",
				"allocation": "per_run",
				"override": "18",
			},
		)
		group = alist(self.lisp.call("il-group-from-entity", tag))
		self.assertEqual((group["id"], group["fixture_type"], group["handle"]), ("G-01", "L1", "1B"))
		self.assertEqual(plain(group["runs"]), ["L1-01", "L1-02"])
		self.assertEqual((group["include"], group["allocation"], group["override"]), ("0", "per_run", 18))
		self.assertIsNone(self.lisp.call("il-group-include-p", self.lisp.call("il-group-from-entity", tag)))

	def test_runs_know_their_layout(self):
		d = self.drawing
		paper = d.add(
			"LWPOLYLINE",
			"1A",
			[(70, 0), (410, "Level 2"), (10, (0, 0)), (10, (12, 0))],
			{"kind": "RUN", "id": "L1-01", "type": "L1"},
		)
		model = d.polyline(
			"1B", [(0, 0), (12, 0)], {"kind": "RUN", "id": "L1-02", "type": "L1"}, closed=False
		)
		self.assertEqual(alist(self.lisp.call("il-run-from-entity", paper))["layout"], "Level 2")
		self.assertEqual(
			self.lisp.call("il-item-layout", self.lisp.call("il-run-from-entity", model)), "Model"
		)

	def test_tags_are_placed_centred(self):
		insert = self.lisp.call("il-insert", "IL-RUNTAG", lst([10.0, 10.0, 0.0]), 48.0, "E-ANNO-TAGS", None)
		d = self.drawing
		attribute = d.attribute(insert, "TAG")
		self.assertEqual(d.value(attribute, 72), 1)
		self.assertEqual(d.value(attribute, 74), 0)
		self.assertEqual(d.value(attribute, 11), (10.0, 7.744, 0.0))
		self.assertEqual(d.value(d.attribute(insert, "STYLE"), 11), (10.0, -2.0, 0.0))

	def test_title_block_fields_stay_left(self):
		insert = self.lisp.call("il-insert", "IL-TB-ARCH-D", lst([0.0, 0.0, 0.0]), 1.0, "E-ANNO-TTLB", None)
		attribute = self.drawing.attribute(insert, "PROJECT")
		self.assertEqual(self.drawing.value(attribute, 72), 0)
		self.assertIsNone(self.drawing.value(attribute, 11))

	def test_old_left_tags_are_recentred_once(self):
		d = self.drawing
		old = d.insert(
			"1A",
			"IL-ROOMTAG",
			(100.0, 50.0, 0.0),
			48.0,
			{"kind": "TAG"},
			[("NAME", "Kitchen", (100.0, 50.0, 0.0), 6.0), ("ID", "kitchen", (100.0, 41.36, 0.0), 4.5)],
		)
		d.groups[old].append((50, 0.0))
		title = d.insert(
			"2A", "IL-TB-ARCH-D", (0.0, 0.0, 0.0), 1.0, None, [("PROJECT", "Job", (30.0, 20.0, 0.0), 0.125)]
		)

		self.assertEqual(self.lisp.call("il-recenter-tags"), 2)
		name = d.attribute(old, "NAME")
		self.assertEqual((d.value(name, 72), d.value(name, 11)), (1, (100.0, 50.0, 0.0)))
		self.assertEqual(d.value(d.attribute(old, "ID"), 11), (100.0, 41.36, 0.0))
		self.assertIsNone(d.value(d.attribute(title, "PROJECT"), 72))
		self.assertEqual(self.lisp.call("il-recenter-tags"), 0)

	def stub(self, **functions):
		for name, function in functions.items():
			self.lisp.set(name.replace("_", "-"), function)

	def pick(self, ename, x, y):
		self.stub(entsel=lambda *args: lst([ename, lst([float(x), float(y), 0.0])]))

	def points(self, *answers):
		queue = iter(answers)
		self.stub(getpoint=lambda *a: next(queue))

	def command_stubs(self, **extra):
		self.stub(
			command=lambda *a: None,
			setvar=lambda *a: None,
			initget=lambda *a: None,
			il_pick_tolerance=lambda: 0.5,
			il_tag_run=lambda e: None,
			getreal=lambda *a: None,
			**extra,
		)

	def test_iljumper_puts_the_jumper_exactly_on_the_snapped_point(self):
		d = self.drawing
		run = d.polyline(
			"1A", [(0.0, 0.0), (48.0, 0.0), (48.0, 30.0)], {"kind": "RUN", "id": "L1-01"}, closed=False
		)
		self.command_stubs()
		self.points(lst([47.0, 0.0, 0.0]))  # 1 in from the corner: a new vertex there, not the corner
		self.lisp.call("c:ILJUMPER")
		self.assertEqual(d.vertices(run), [(0.0, 0.0), (47.0, 0.0), (48.0, 0.0), (48.0, 30.0)])
		self.assertEqual((d.xdata[run]["breaks"], d.xdata[run]["jumper_in"]), ("1", "12"))
		self.points(lst([48.0, 0.0, 0.0]))  # Endpoint snap on the corner
		self.lisp.call("c:ILJUMPER")
		self.assertEqual(d.xdata[run]["breaks"], "1,2")
		self.points(lst([47.0, 0.0, 0.0]))  # the same point again takes it off
		self.lisp.call("c:ILJUMPER")
		self.assertEqual(d.xdata[run]["breaks"], "2")
		self.points(lst([0.0, 0.0, 0.0]))  # a run end is refused
		self.lisp.call("c:ILJUMPER")
		self.assertEqual(d.xdata[run]["breaks"], "2")
		self.points(lst([200.0, 200.0, 0.0]))  # nowhere near a run
		self.lisp.call("c:ILJUMPER")
		self.assertEqual(len(d.vertices(run)), 4)

	def test_iljumper_span_between_snapped_points_and_off_again(self):
		d = self.drawing
		run = d.polyline("1A", [(0.0, 0.0), (48.0, 0.0)], {"kind": "RUN", "id": "L1-01"}, closed=False)
		self.command_stubs()
		self.points("Span", lst([10.25, 0.0, 0.0]), lst([30.5, 0.0, 0.0]))
		self.lisp.call("c:ILJUMPER")
		self.assertEqual(d.vertices(run), [(0.0, 0.0), (10.25, 0.0), (30.5, 0.0), (48.0, 0.0)])
		self.assertEqual(d.xdata[run]["spans"], "1")
		self.points("Span", lst([20.0, 0.0, 0.0]))
		self.lisp.call("c:ILJUMPER")
		self.assertNotIn("spans", d.xdata[run])

	def test_runs_meeting_at_a_point_ask_which_one(self):
		d = self.drawing
		first = d.polyline("1A", [(0.0, 0.0), (48.0, 0.0)], {"kind": "RUN", "id": "L1-01"}, closed=False)
		second = d.polyline("1B", [(48.0, 0.0), (48.0, 30.0)], {"kind": "RUN", "id": "L1-02"}, closed=False)
		self.stub(il_pick_tolerance=lambda: 0.5, entsel=lambda *a: lst([second, lst([48.0, 1.0, 0.0])]))
		self.assertIs(self.lisp.call("il-run-at", lst([48.0, 0.0, 0.0])), second)
		self.assertIs(self.lisp.call("il-run-at", lst([20.0, 0.1, 0.0])), first)
		self.assertIsNone(self.lisp.call("il-run-at", lst([20.0, 5.0, 0.0])))

	def test_ilfeed_turns_the_run_round_to_start_at_the_feed(self):
		d = self.drawing
		run = d.polyline(
			"1A",
			[(0.0, 0.0), (10.0, 0.0), (20.0, 0.0), (20.0, 10.0)],
			{"kind": "RUN", "id": "L1-01", "breaks": "1", "spans": "2", "feed": "end"},
			closed=False,
		)
		self.command_stubs(getkword=lambda *a: "Double", il_choose=lambda *a: "Back")
		self.stub(getreal=lambda *a: 18.0)
		self.points(lst([20.0, 10.0, 0.0]))
		self.lisp.call("c:ILFEED")
		self.assertEqual(d.vertices(run), [(20.0, 10.0), (20.0, 0.0), (10.0, 0.0), (0.0, 0.0)])
		x = d.xdata[run]
		self.assertEqual(
			(x["breaks"], x["spans"], x["start_feed"], x["lead_in"], x["feed"]),
			("2", "0", "Back", "18", "double-end"),
		)

	def test_ilconvert_joins_lines_and_arcs_into_one_run(self):
		d = self.drawing
		first = d.add("LINE", "1A", [(8, "0"), (10, (0.0, 0.0, 0.0)), (11, (10.0, 0.0, 0.0))])
		arc = d.add(
			"ARC", "1B", [(8, "0"), (10, (10.0, 10.0, 0.0)), (40, 10.0), (50, 3 * math.pi / 2), (51, 0.0)]
		)
		last = d.add("LINE", "1C", [(8, "0"), (10, (30.0, 10.0, 0.0)), (11, (20.0, 10.0, 0.0))])
		made = []
		self.stub(
			command=lambda *a: None,
			setvar=lambda *a: None,
			il_symbol_scale=lambda: 48.0,
			initget=lambda *a: None,
			ssget=lambda *args: [first, arc, last],
			getkword=lambda *a: None,
			il_ask_type=lambda: "L1",
			il_require_catalog=lambda: mini_lisp.T,
			il_require_style=lambda: mini_lisp.T,
			il_assets_ensure=lambda: mini_lisp.T,
			il_run_layer=lambda style: "E-LITE-TAPE",
			il_style_by_id=lambda i: None,
			il_make_run=lambda ename, fixture: made.append(ename),
		)
		self.lisp.call("c:ILCONVERT")
		self.assertEqual(len(made), 1)
		self.assertTrue(all(e not in d.order for e in (first, arc, last)))
		vertices = d.vertices(made[0])
		self.assertEqual(vertices[0], (0.0, 0.0))
		self.assertEqual(len(vertices), 4)
		self.assertAlmostEqual(vertices[-1][0], 30.0)
		self.assertAlmostEqual(
			[value for code, value in d.groups[made[0]] if code == 42][1], math.tan(math.pi / 8)
		)

	def test_ilconnect_moves_a_run_from_its_old_psu(self):
		d = self.drawing
		run = d.polyline("1A", [(0.0, 0.0), (48.0, 0.0)], {"kind": "RUN", "id": "L1-01"}, closed=False)
		old = d.insert(
			"2A",
			"IL-PSUTAG",
			(0.0, 0.0, 0.0),
			1.0,
			{"kind": "PSU", "id": "PS-01", "runs": "L1-01,L1-02"},
			[("LOAD", "", (0.0, 0.0, 0.0), 0.1)],
		)
		new = d.insert(
			"3A",
			"IL-PSUTAG",
			(9.0, 0.0, 0.0),
			1.0,
			{"kind": "PSU", "id": "PS-02"},
			[("LOAD", "", (9.0, 0.0, 0.0), 0.1)],
		)
		self.stub(
			command=lambda *a: None,
			setvar=lambda *a: None,
			initget=lambda *a: None,
			getkword=lambda *a: None,
			entsel=lambda *a: lst([new, lst([9.0, 0.0, 0.0])]),
			il_update_psu_tag=lambda e: None,
			ssget=lambda mode=None, filters=None: d.ssget(mode, filters) if mode == "_X" else [run],
		)
		self.lisp.call("c:ILCONNECT")
		self.assertEqual(d.xdata[new]["runs"], "L1-01")
		self.assertEqual(d.xdata[old]["runs"], "L1-02")

	def test_choose_asks_again_and_ids_stay_unique(self):
		answers = iter([9, 2])
		self.stub(getint=lambda *a: next(answers), initget=lambda *a: None)
		self.assertEqual(self.lisp.call("il-choose", "Pick", lst(["a", "b", "c"]), 1), "b")
		self.assertIsNone(self.lisp.call("il-choose", "Pick", None, 1))
		self.drawing.insert("1A", "IL-CABINET", (0.0, 0.0, 0.0), 1.0, {"kind": "CABINET", "id": "CAB-01"})
		self.stub(getstring=lambda *a: "CAB-01")
		self.assertEqual(self.lisp.call("il-ask-id", "CABINET", "Cabinet tag", "CAB-"), "CAB-02")
		self.stub(getstring=lambda *a: "")
		self.assertEqual(self.lisp.call("il-ask-id", "CABINET", "Cabinet tag", "CAB-"), "CAB-02")

	def test_prune_links_drops_deleted_runs(self):
		d = self.drawing
		d.polyline("1A", [(0.0, 0.0), (48.0, 0.0)], {"kind": "RUN", "id": "L1-01"}, closed=False)
		psu = d.insert(
			"2A", "IL-PSUTAG", (0.0, 0.0, 0.0), 1.0, {"kind": "PSU", "id": "PS-01", "runs": "L1-01,L1-09"}
		)
		self.stub(namedobjdict=lambda: None, dictsearch=lambda *a: None)
		self.lisp.set(
			"*il-json-cache*",
			lst(
				[
					mini_lisp.Pair(
						"ZONES",
						self.lisp.run(
							'(il-arr (list (il-obj (list (cons "id" "ZN-1") (cons "runs" (il-arr (list "L1-01" "L1-09")))))))'
						),
					)
				]
			),
		)
		stored = {}
		self.stub(il_store=lambda key, text: stored.setdefault(key, text))
		self.lisp.call("il-prune-links")
		self.assertEqual(d.xdata[psu]["runs"], "L1-01")
		self.assertIn('"runs":["L1-01"]', stored["ZONES"].replace(" ", ""))

	def test_run_markers_are_owned_and_loose_ones_cleared(self):
		self.stub(il_symbol_scale=lambda: 48.0)
		loose = self.drawing.insert("9A", "IL-FEED", (0.0, 0.0, 0.0), 48.0)
		run = self.lisp.run(
			'(list (cons "vertices" \'((0.0 0.0 0.0) (10.0 0.0 0.0) (20.0 0.0 0.0))) (cons "breaks" \'(1)) (cons "feed_method" "double-end"))'
		)
		self.lisp.call("il-run-markers", run, "1A")
		self.lisp.call("il-clear-loose-markers")
		markers = [
			(self.drawing.value(e, 2), self.drawing.value(e, 10), self.drawing.xdata[e].get("owner"))
			for e in self.drawing.order
		]
		self.assertNotIn(loose, self.drawing.order)
		self.assertEqual(
			sorted(markers),
			[
				("IL-FEED", (0.0, 0.0, 0.0), "1A"),
				("IL-FEED", (20.0, 0.0, 0.0), "1A"),
				("IL-JUMPER", (10.0, 0.0, 0.0), "1A"),
			],
		)

	def test_rescale_resizes_symbols_but_not_title_blocks(self):
		d = self.drawing
		tag = d.insert(
			"1A",
			"IL-RUNTAG",
			(10.0, 10.0, 0.0),
			48.0,
			{"kind": "TAG"},
			[("TAG", "L1-01", (-2.48, 7.744, 0.0), 4.5)],
		)
		title = d.insert(
			"1C", "IL-TB-ARCH-D", (0.0, 0.0, 0.0), 1.0, None, [("PROJECT", "Job", (30.0, 20.0, 0.0), 0.125)]
		)
		other = d.insert("1E", "DOOR", (0.0, 0.0, 0.0), 1.0)

		self.assertEqual(self.lisp.call("il-rescale-symbols", 0.5), 1)

		self.assertEqual([d.value(tag, code) for code in (41, 42, 43)], [24.0, 24.0, 24.0])
		attribute = d.attribute(tag, "TAG")
		self.assertEqual(d.value(attribute, 40), 2.25)
		self.assertEqual(d.value(attribute, 10), (3.76, 8.872, 0.0))
		self.assertEqual(d.value(title, 41), 1.0)
		self.assertEqual(d.value(d.attribute(title, "PROJECT"), 40), 0.125)
		self.assertEqual(d.value(other, 41), 1.0)


class Cabinets(unittest.TestCase):
	"""ILCAB (0.6.2): real-size cabinet outlines with an owned label, and old cabinet blocks next to them."""

	def setUp(self):
		self.lisp = mini_lisp.Interpreter()
		self.drawing = FakeDrawing(self.lisp)
		text = package_bundle.joined_lisp()
		self.lisp.run(
			text.replace(
				'(princ (strcat "\\nilLumenate CAD toolkit " *il-version* " loaded. Type ILHELP."))', ""
			)
		)
		self.store = {"SETTINGS": json.dumps({"symbol_scale": 48})}
		self.stub(
			il_fetch=lambda key: self.store.get(key),
			il_store=lambda key, text: self.store.__setitem__(key, text) or text,
			command=lambda *a: None,
			setvar=lambda *a: None,
			initget=lambda *a: None,
			getenv=lambda *a: None,
		)
		self.answer()

	def stub(self, **functions):
		for name, function in functions.items():
			self.lisp.set(name.replace("_", "-"), function)

	def answer(self, points=(), corners=(), dists=(), words=(), strings=(), picks=()):
		"""Queue the answers to each kind of prompt; a missing answer is Enter (nil)."""
		queues = {
			"getpoint": iter(points),
			"getcorner": iter(corners),
			"getdist": iter(dists),
			"getkword": iter(words),
			"getstring": iter(strings),
			"entsel": iter(picks),
		}

		def asker(name, convert):
			return lambda *a: convert(next(queues[name], None))

		def point(value):
			return lst([float(value[0]), float(value[1]), 0.0]) if isinstance(value, tuple) else value

		self.stub(
			getpoint=asker("getpoint", point),
			getcorner=asker("getcorner", point),
			getdist=asker("getdist", lambda value: value),
			getkword=asker("getkword", lambda value: value),
			getstring=asker("getstring", lambda value: "" if value is None else value),
			entsel=asker("entsel", lambda value: lst([value, lst([0.0, 0.0, 0.0])]) if value else None),
		)

	def settings(self):
		return json.loads(self.store["SETTINGS"])

	def cabinets(self):
		return [e for e in self.drawing.order if self.drawing.xdata[e].get("kind") == "CABINET"]

	def labels(self, owner):
		d = self.drawing
		return [
			e for e in d.order if d.value(e, 2) == "IL-CABTAG" and d.xdata[e].get("owner") == owner.handle
		]

	def label(self, owner):
		labels = self.labels(owner)
		self.assertEqual(len(labels), 1)
		return labels[0]

	def text(self, insert, tag):
		return self.drawing.value(self.drawing.attribute(insert, tag), 1)

	def room(self):
		return self.drawing.polyline(
			"30",
			[(0, 0), (400, 0), (400, 400), (0, 400)],
			{"kind": "ROOM", "id": "Z-Kitchen", "name": "Kitchen", "self": "30"},
		)

	def legacy(self, handle="7A", point=(50.0, 50.0), **xdata):
		return self.drawing.insert(
			handle,
			"IL-CABINET",
			(*point, 0.0),
			48.0,
			{
				"kind": "CABINET",
				"id": "CAB-07",
				"room": "Z-Kitchen",
				"rating": "Damp",
				"access": "Panel",
				"self": handle,
				**xdata,
			},
			[("TAG", "CAB-07", (point[0], point[1] + 18.24, 0.0), 6.0)],
		)

	def ilcab(self, **answers):
		self.answer(**answers)
		self.lisp.call("c:ILCAB")
		return self.cabinets()[-1]

	def test_blocks_have_no_cross_line_and_a_label(self):
		cabinet = self.lisp.call("il-block-data", "IL-CABINET")
		self.assertNotIn("LINE", [item[0] for item in cabinet[2:]])
		label = self.lisp.call("il-block-data", "IL-CABTAG")
		self.assertEqual([item[0] for item in label[2:]], ["ATTDEF"] * 3)
		self.assertEqual([item[1] for item in label[2:]], ["TAG", "RATING", "ACCESS"])

	def test_two_corners_draw_a_real_size_outline_with_its_label(self):
		d = self.drawing
		self.room()
		outline = self.ilcab(
			points=[(10, 20)], corners=[(34, 38)], words=["Wet"], strings=["", "Under stair"]
		)
		self.assertEqual(d.value(outline, 0), "LWPOLYLINE")
		self.assertEqual((d.value(outline, 8), d.value(outline, 70)), ("E-POWR-CABN", 1))
		self.assertEqual(d.vertices(outline), [(10.0, 20.0), (34.0, 20.0), (34.0, 38.0), (10.0, 38.0)])
		x = d.xdata[outline]
		self.assertEqual(
			(x["id"], x["room"], x["rating"], x["access"], x["self"]),
			("CAB-01", "Z-Kitchen", "Wet", "Under stair", outline.handle),
		)
		label = self.label(outline)
		self.assertEqual((d.value(label, 10), d.value(label, 41)), ((22.0, 38.0, 0.0), 48))
		self.assertEqual((self.text(label, "TAG"), self.text(label, "RATING")), ("CAB-01", "Wet"))
		self.assertEqual(self.text(label, "ACCESS"), "Under stair")
		self.assertEqual(d.value(d.attribute(label, "TAG"), 11), (22.0, 48.56, 0.0))  # above the top edge
		self.assertEqual((self.settings()["cabinet_w_in"], self.settings()["cabinet_d_in"]), (24, 18))

	def test_size_then_point_and_enter_reuse_the_last_size(self):
		d = self.drawing
		first = self.ilcab(points=["Size", (100, 100)], dists=[36.0, 12.0])
		self.assertEqual(d.vertices(first), [(82.0, 94.0), (118.0, 94.0), (118.0, 106.0), (82.0, 106.0)])
		self.assertEqual((d.xdata[first]["id"], d.xdata[first]["rating"]), ("CAB-01", "Dry"))
		self.assertEqual((self.settings()["cabinet_w_in"], self.settings()["cabinet_d_in"]), (36, 12))
		second = self.ilcab(points=["Point", (200, 0)])
		self.assertEqual(d.vertices(second), [(182.0, -6.0), (218.0, -6.0), (218.0, 6.0), (182.0, 6.0)])
		third = self.ilcab(points=[None, (0, 0)])  # Enter at the first prompt is Point
		self.assertEqual(d.vertices(third), [(-18.0, -6.0), (18.0, -6.0), (18.0, 6.0), (-18.0, 6.0)])
		self.assertEqual([d.xdata[e]["id"] for e in self.cabinets()], ["CAB-01", "CAB-02", "CAB-03"])
		# Size keeps a typed side and takes Enter as the last one; a first size is 24 x 18.
		self.store = {"SETTINGS": json.dumps({"symbol_scale": 48})}
		fourth = self.ilcab(points=["Size", (0, 100)], dists=[None, 30.0])
		self.assertEqual(d.vertices(fourth)[0], (-12.0, 85.0))
		self.answer(points=[(0, 0)], corners=[(0.5, 30)])  # too thin to be a cabinet
		self.lisp.call("c:ILCAB")
		self.assertEqual(len(self.cabinets()), 4)

	def test_edit_changes_rating_note_and_size_about_the_centre_and_keeps_the_id(self):
		d = self.drawing
		outline = self.ilcab(
			points=[(10, 20)], corners=[(34, 38)], words=["Wet"], strings=["", "Under stair"]
		)
		self.ilcab(points=["Edit", (22, 29)], words=["Damp"], dists=[48.0])
		self.assertEqual(self.cabinets(), [outline])
		x = d.xdata[outline]
		self.assertEqual(
			(x["id"], x["rating"], x["access"], x["self"]), ("CAB-01", "Damp", "Under stair", outline.handle)
		)
		self.assertEqual(d.vertices(outline), [(-2.0, 20.0), (46.0, 20.0), (46.0, 38.0), (-2.0, 38.0)])
		label = self.label(outline)
		self.assertEqual((self.text(label, "TAG"), self.text(label, "RATING")), ("CAB-01", "Damp"))
		self.assertEqual(self.settings()["cabinet_w_in"], 48)
		# Picking its label works too; "-" clears the note and Enter keeps the rest.
		d.picks[(22.0, 45.0)] = label
		self.ilcab(points=["Edit", (22, 45)], strings=["-"])
		self.assertNotIn("access", d.xdata[outline])
		self.assertEqual(d.xdata[outline]["rating"], "Damp")
		self.assertEqual(d.vertices(outline)[0], (-2.0, 20.0))
		self.assertEqual(self.text(self.label(outline), "ACCESS"), "")

	def test_edit_turns_an_old_cabinet_block_into_an_outline(self):
		d = self.drawing
		block = self.legacy()
		d.picks[(50.0, 50.0)] = block
		self.ilcab(points=["Edit", (50, 50)])
		self.assertNotIn(block, d.order)
		[outline] = self.cabinets()
		self.assertEqual(d.vertices(outline), [(38.0, 41.0), (62.0, 41.0), (62.0, 59.0), (38.0, 59.0)])
		x = d.xdata[outline]
		self.assertEqual(
			(x["id"], x["room"], x["rating"], x["access"], x["self"]),
			("CAB-07", "Z-Kitchen", "Damp", "Panel", outline.handle),
		)
		self.assertEqual(self.text(self.label(outline), "TAG"), "CAB-07")
		# Near an old block (within 1.5 symbol sizes) without hitting it finds it as well.
		other = self.legacy("8A", (300.0, 50.0), id="CAB-08")
		self.ilcab(points=["Edit", (330, 50)], dists=[30.0, 20.0])
		self.assertNotIn(other, d.order)
		self.assertEqual(d.vertices(self.cabinets()[-1])[0], (285.0, 40.0))

	def test_cabinet_for_prefers_the_outline_a_point_is_in(self):
		outer = self.ilcab(points=[(0, 0)], corners=[(24, 18)])
		inner = self.ilcab(points=[(2, 2)], corners=[(10, 10)])
		block = self.legacy("9A", (30.0, 9.0), id="CAB-09")
		self.assertIs(self.lisp.call("il-cabinet-for", lst([20.0, 9.0, 0.0])), outer)
		self.assertIs(self.lisp.call("il-cabinet-for", lst([5.0, 5.0, 0.0])), inner)
		self.assertIs(self.lisp.call("il-cabinet-for", lst([24.2, 9.0, 0.0])), outer)  # on the edge
		self.assertIs(self.lisp.call("il-cabinet-for", lst([40.0, 9.0, 0.0])), block)
		self.answer(picks=[self.label(outer)])
		self.assertIs(self.lisp.call("il-cabinet-for", lst([500.0, 500.0, 0.0])), outer)
		self.answer(picks=[None])
		self.assertIsNone(self.lisp.call("il-cabinet-for", lst([500.0, 500.0, 0.0])))

	def test_ilpsu_inside_an_outline_goes_in_that_cabinet(self):
		d = self.drawing
		self.ilcab(points=[(0, 0)], corners=[(24, 18)])
		self.stub(il_choose=lambda *a: "Choose in the System Designer")
		self.answer(points=[(6, 9)])
		self.lisp.call("c:ILPSU")
		psu = next(e for e in d.order if d.xdata[e].get("kind") == "PSU")
		self.assertEqual((d.xdata[psu]["id"], d.xdata[psu]["cabinet"]), ("PS-01", "CAB-01"))

	def test_wire_ends_inside_or_on_a_cabinet_or_its_label(self):
		d = self.drawing
		outline = self.ilcab(points=[(0, 0)], corners=[(24, 18)])
		psu = d.insert("5A", "IL-PSUTAG", (6.0, 9.0, 0.0), 48.0, {"kind": "PSU", "id": "PS-01"})
		d.picks[(6.0, 9.0)] = psu
		d.picks[(12.0, 20.0)] = self.label(outline)
		self.stub(il_pick_tolerance=lambda: 0.5)

		def end(x, y):
			return self.lisp.call("il-end-at", lst([float(x), float(y), 0.0]))

		self.assertEqual(end(6, 9), "PS-01")
		self.assertEqual(end(18, 3), "CAB-01")
		self.assertEqual(end(24, 3), "CAB-01")
		self.assertEqual(end(12, 20), "CAB-01")
		self.assertIsNone(end(100, 100))
		self.answer(points=[(100, 100), (18, 3)])
		self.assertEqual(self.lisp.call("il-pick-end", "Where"), "CAB-01")
		self.answer(points=[None])
		self.assertIsNone(self.lisp.call("il-pick-end", "Where"))

	def test_ilupdate_follows_a_stretched_outline_and_erases_orphan_labels(self):
		d = self.drawing
		outline = self.ilcab(points=[(10, 20)], corners=[(34, 38)])
		self.legacy()
		room = d.polyline(
			"40",
			[(0, 0), (100, 0), (100, 30), (0, 30)],
			{"kind": "ROOM", "id": "Z-Hall", "name": "Hall", "self": "40"},
		)
		# Grip-stretch the top edge up to y=60: the label follows and the centre (22, 40) leaves the hall.
		d.groups[outline] = [
			(c, (v[0], 60.0) if c == 10 and v[1] == 38.0 else v) for c, v in d.groups[outline]
		]
		self.lisp.call("il-update-all", None)
		self.assertEqual(d.value(self.label(outline), 10), (22.0, 60.0, 0.0))
		self.assertNotIn("room", d.xdata[outline])
		d.groups[room] = [(c, (v[0], 100.0) if c == 10 and v[1] == 30.0 else v) for c, v in d.groups[room]]
		self.lisp.call("il-update-all", None)
		self.assertEqual(d.xdata[outline]["room"], "Z-Hall")
		self.label(outline)  # still one label after two passes
		orphan = d.insert("6A", "IL-RUNTAG", (0.0, 0.0, 0.0), 48.0, {"kind": "TAG", "owner": "DEAD"})
		loose = d.insert("6B", "IL-ROOMTAG", (0.0, 0.0, 0.0), 48.0, {"kind": "TAG", "owner": "DEAD"})
		label = self.label(outline)
		d.entdel(outline)
		self.lisp.call("il-update-all", None)
		self.assertNotIn(label, d.order)
		self.assertNotIn(orphan, d.order)
		self.assertIn(loose, d.order)  # room tags are not redrawn by ILUPDATE, so they stay

	def test_ilupdate_repairs_room_ids_the_package_would_refuse(self):
		# Toolkits before 0.10.2 kept an apostrophe from the room's name in its id; the package refuses it.
		d = self.drawing
		bad = "Z-117-MEN'S-RESTROOM"
		room = d.polyline(
			"40", [(0, 0), (100, 0), (100, 100), (0, 100)], {"kind": "ROOM", "id": bad, "name": "117 MEN'S RESTROOM", "self": "40"}
		)
		tag = d.insert("41", "IL-ROOMTAG", (50.0, 50.0, 0.0), 48.0, {"kind": "TAG", "owner": "40"}, [("ID", bad, (50.0, 50.0, 0.0), 6.0)])
		outline = self.ilcab(points=[(10, 20)], corners=[(34, 38)])
		d.xdata[outline]["room"] = bad
		self.lisp.call("il-update-all", None)
		self.assertEqual(d.xdata[room]["id"], "Z-117-MENS-RESTROOM")
		self.assertEqual(d.xdata[outline]["room"], "Z-117-MENS-RESTROOM")
		self.assertEqual(self.text(tag, "ID"), "Z-117-MENS-RESTROOM")
		self.lisp.call("il-update-all", None)
		self.assertEqual(d.xdata[room]["id"], "Z-117-MENS-RESTROOM", "a valid id is left alone")

	def test_room_ids_are_cleaned_like_the_portal_cleans_older_packages(self):
		from illumenate_lighting.illumenate_lighting.system_design import ilq_schema

		for name, expected in (
			("117 MEN'S RESTROOM", "Z-117-MENS-RESTROOM"),
			("Kitchen / Pantry", "Z-Kitchen---Pantry"),
			('Joe\u2019s "Den" #2', "Z-Joes-Den--2"),
			("Caf\u00e9 & Bar", "Z-Caf----Bar"),
			("  ", "Z-Room"),
			("A" * 60, "Z-" + "A" * 38),
		):
			with self.subTest(name):
				self.assertEqual(self.lisp.call("il-room-slug", name), expected)
				portal = ilq_schema.clean_id("Z-" + name.strip())
				self.assertEqual("Z-Room" if portal == "Z" else portal, expected)
				self.assertTrue(self.lisp.call("il-cad-id-p", expected))
		self.assertFalse(self.lisp.call("il-cad-id-p", "Z-117-MEN'S-RESTROOM"))
		self.assertFalse(self.lisp.call("il-cad-id-p", "-Z"))

	def test_model_keeps_its_shape_and_the_package_validates(self):
		self.room()
		self.ilcab(points=[(10, 20)], corners=[(34, 38)], words=["Wet"], strings=["", "Under stair"])
		self.legacy()
		self.stub(il_choose=lambda *a: "Choose in the System Designer")
		self.answer(points=[(12, 22)])
		self.lisp.call("c:ILPSU")
		self.stub(getvar=lambda name: "job.dwg" if name == "DWGNAME" else None)
		model = self.lisp.call("il-model")
		cabinets = [plain(cabinet) for cabinet in alist(model)["cabinets"]]
		self.assertEqual(
			cabinets,
			[
				{"id": "CAB-01", "room": "Z-Kitchen", "location_rating": "Wet", "access_note": "Under stair"},
				{"id": "CAB-07", "room": "Z-Kitchen", "location_rating": "Damp", "access_note": "Panel"},
			],
		)
		self.assertEqual(plain(alist(model)["psus"])[0]["cabinet"], "CAB-01")
		catalog = self.lisp.call("il-catalog-read", str(FIXTURES / "catalog.sample.json"))
		model = alist(model)
		model["drawing"] = to_alist({**alist(model["drawing"]), "hash": "sha256:" + "c" * 64, "rev": 1})
		model = to_alist(model)
		issues = self.lisp.call("il-check", model, catalog, "2026-11-25")
		package = to_python_json(self.lisp.call("il-package", model, catalog, issues, "AutoCAD 2025"))
		with load_service(ROOT + ".system_design.ilq_schema") as (module, _frappe):
			self.assertEqual(module.validate_package(package), [])
		self.assertEqual(
			package["cabinets"],
			[
				{"id": "CAB-01", "room": "Z-Kitchen", "location_rating": "Wet", "access_note": "Under stair"},
				{"id": "CAB-07", "room": "Z-Kitchen", "location_rating": "Damp", "access_note": "Panel"},
			],
		)

	def test_rescale_keeps_the_outline_and_resizes_the_label(self):
		d = self.drawing
		outline = self.ilcab(points=[(10, 20)], corners=[(34, 38)])
		label = self.label(outline)
		height = d.value(d.attribute(label, "TAG"), 40)
		self.assertEqual(self.lisp.call("il-rescale-symbols", 0.5), 1)
		self.assertEqual(d.vertices(outline), [(10.0, 20.0), (34.0, 20.0), (34.0, 38.0), (10.0, 38.0)])
		self.assertEqual(d.value(label, 41), 24.0)
		self.assertEqual(d.value(d.attribute(label, "TAG"), 40), height / 2)

	def test_copies_get_new_ids_and_the_copied_label(self):
		d = self.drawing
		outline = self.ilcab(points=[(10, 20)], corners=[(34, 38)])
		label = self.label(outline)
		copy = d.polyline("C1", [(110, 20), (134, 20), (134, 38), (110, 38)], dict(d.xdata[outline]))
		label_copy = d.insert(
			"C2",
			"IL-CABTAG",
			(122.0, 38.0, 0.0),
			48.0,
			dict(d.xdata[label]),
			[("TAG", "CAB-01", (122.0, 48.56, 0.0), 6.0)],
		)
		self.lisp.call("il-fix-copies", None)
		self.assertEqual((d.xdata[outline]["id"], d.xdata[copy]["id"]), ("CAB-01", "CAB-02"))
		self.assertEqual(d.xdata[copy]["self"], "C1")
		self.assertEqual((d.xdata[label]["owner"], d.xdata[label_copy]["owner"]), (outline.handle, "C1"))
		self.assertEqual(self.text(label_copy, "TAG"), "CAB-02")
		self.lisp.call("il-update-all", None)
		self.assertEqual(self.text(self.label(copy), "TAG"), "CAB-02")
		self.assertEqual(d.value(self.label(copy), 10), (122.0, 38.0, 0.0))


class Json(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.lisp = interpreter()

	def test_reads_the_cad_catalog_file(self):
		catalog = self.lisp.call("il-catalog-read", str(FIXTURES / "catalog.sample.json"))
		expected = json.loads((FIXTURES / "catalog.sample.json").read_text(encoding="utf-8"))
		self.assertEqual(to_python_json(catalog), expected)

	def test_round_trip_through_text_and_file(self):
		value = {"a": [1, 2.5, -3e-05, 'x"y\\z\n', True, False, None], "b": {"c": {}}, "d": []}
		text = self.lisp.call("il-json-text", from_python_json(value))
		self.assertEqual(json.loads(text), value)
		parsed = self.lisp.call("il-json-parse", text)
		self.assertEqual(to_python_json(parsed), value)
		with tempfile.TemporaryDirectory() as folder:
			path = str(Path(folder) / "out.json")
			big = {"rows": [{"id": f"R-{index:03d}", "w": index * 1.5} for index in range(300)]}
			self.lisp.call("il-json-write-file", from_python_json(big), path)
			self.assertEqual(json.loads(Path(path).read_text()), big)
			self.assertLess(max(len(line) for line in Path(path).read_text().splitlines()), 400)

	def test_bad_json_reports_an_error(self):
		self.assertIsNone(self.lisp.call("il-json-parse", '{"a": [1, 2'))
		self.assertTrue(self.lisp.get("*il-jr-error*"))

	def test_unicode_escapes_become_characters(self):
		self.assertEqual(self.lisp.call("il-json-parse", '"0\\u201310 V \\u0041 90\\u00b0"'), "0\u201310 V A 90\u00b0")
		self.assertEqual(self.lisp.call("il-json-parse", '"\\u0007\\u0085"'), "??")

	def test_writes_plain_ascii_whatever_the_code_page(self):
		# A degree sign and an en dash as AutoCAD 2021+ gives them (Unicode), a right quote as AutoCAD
		# before 2021 gives it (Windows-1252 byte 146), and a byte Windows-1252 leaves undefined (129).
		text = self.lisp.call("il-json-text", from_python_json({"room": "Bay 90\u00b0 \u2013 Joe" + chr(146) + "s" + chr(129)}))
		self.assertTrue(text.isascii())
		self.assertEqual(text, '{"room":"Bay 90\\u00b0 \\u2013 Joe\\u2019s?"}')
		self.assertEqual(json.loads(text), {"room": "Bay 90\u00b0 \u2013 Joe\u2019s?"})
		self.assertEqual(to_python_json(self.lisp.call("il-json-parse", text)), {"room": "Bay 90\u00b0 \u2013 Joe\u2019s?"})


def run(run_id, vertices, style, room="Z-Kitchen", fixture_type="L1", **extra):
	values = {
		"id": run_id,
		"handle": format(abs(hash(run_id)) % 0xFFFF + 0x100, "X"),
		"fixture_type": fixture_type,
		"room": room,
		"location": "Kitchen",
		"style": style,
		"vertices": lst(lst(float(v) for v in vertex) for vertex in vertices),
		"feed_method": "end",
		"start_feed": "End",
		"lead_in": 60.0,
		"cabinet": "CAB-1",
	}
	values.update(extra)
	return to_alist(values)


class Model(unittest.TestCase):
	def setUp(self):
		self.lisp = interpreter()
		self.catalog = self.lisp.call("il-catalog-read", str(FIXTURES / "catalog.sample.json"))
		styles = [
			{
				"id": "preset:PRE-0001",
				"label": "HD 27K Dry",
				"family": "LED Tape",
				"template": "led-hd-sw",
				"selections": {"environment_rating": "Dry", "cct": "2700K", "output_level": "300 lm/ft"},
			},
			{
				"id": "custom:1",
				"family": "LED Neon",
				"template": "non-pnc-sw",
				"selections": {"cct": "2700K", "output_level": "200 lm/ft"},
			},
			{
				"id": "custom:kit",
				"family": "Extrusion Kit",
				"template": "KIT-AZ01",
				"selections": {"finish": "Anodized Silver"},
				"tape": {
					"family": "LED Tape",
					"template": "led-hd-sw",
					"selections": {"environment_rating": "Wet", "cct": "2700K", "output_level": "300 lm/ft"},
				},
			},
			{"id": "custom:gone", "family": "LED Tape", "template": "led-xx-gone", "selections": {}},
		]
		self.runs = [
			run("L1-01", [[0, 0, 0], [96, 0, 0]], "preset:PRE-0001"),
			run(
				"L1-02",
				[[0, 0, 0], [48.25, 0, 0], [48.25, 30, 0]],
				"preset:PRE-0001",
				breaks=lst([1]),
				jumper_in=12.0,
			),
			run("L2-01", [[0, 0, 0], [499, 0, 0]], "preset:PRE-0001", fixture_type="L2"),
			run("L3-01", [[0, 0, 0.4142135623730951], [1, 1, 0]], "custom:1", fixture_type="L3"),
			run("L5-01", [[0, 0, 0.05], [78.75, 0, 0]], "custom:kit", fixture_type="L5"),
			run(
				"L6-01",
				[[0, 0, 0], [60, 0, 0], [96, 0, 0], [156, 0, 0]],
				"preset:PRE-0001",
				fixture_type="L6",
				spans=lst([1]),
			),
		]
		self.model = to_alist(
			{
				"drawing": to_alist(
					{
						"file": "job.dwg",
						"rev": 2,
						"hash": "sha256:" + "c" * 64,
						"scale_verified": mini_lisp.T,
						"schedule": "SCH-1",
					}
				),
				"rooms": lst(
					[to_alist({"id": "Z-Kitchen", "name": "Kitchen", "level": "L1", "env": "dry-concealed"})]
				),
				"cabinets": lst([to_alist({"id": "CAB-1", "room": "Z-Kitchen", "location_rating": "Dry"})]),
				"runs": lst(self.runs),
				"styles": lst(from_python_json(style) for style in styles),
				"psus": lst(
					[
						to_alist(
							{
								"id": "PS-01",
								"cabinet": "CAB-1",
								"item_code": "PS-96-24",
								"runs": lst(["L1-01", "L1-02", "L2-01"]),
							}
						)
					]
				),
				"wires": lst(
					[
						to_alist(
							{"id": "W-01", "from": "PS-01", "to": "L1-01", "kind": "lv", "length_in": 240.0}
						)
					]
				),
				"others": lst(
					[
						from_python_json(
							{
								"fixture_type": "X1",
								"qty": 4,
								"manufacturer_name": "Acme Lighting",
								"watts_each": 12,
							}
						)
					]
				),
				"overrides": lst(
					[to_alist({"code": "TAPE_RUN_TOO_LONG", "ref": "L2-01", "note": "Center feed on site"})]
				),
			}
		)

	def issues(self):
		return [
			plain(issue) for issue in self.lisp.call("il-check", self.model, self.catalog, "2026-11-25") or []
		]

	def test_hint_snaps_and_splits_like_the_configurator(self):
		style = self.lisp.call("il-model-style", self.model, "preset:PRE-0001")
		hint = plain(self.lisp.call("il-run-hint", self.runs[2], style, self.catalog))
		snapped = cad_subset.cut_snap(499, 50)["mfg_in"]
		split = cad_subset.run_split(snapped, 4.4, 50)
		self.assertEqual(hint["length_in"], 499.0)
		self.assertEqual(hint["snapped_in"], round(snapped, 2))
		self.assertEqual(hint["runs_count"], split["runs_count"])
		self.assertEqual(hint["max_run_ft"], split["max_run_ft"])
		self.assertEqual(hint["runs_in"], split["runs_in"])
		text = self.lisp.call(
			"il-hint-text", self.lisp.call("il-run-hint", self.runs[0], style, self.catalog)
		)
		self.assertEqual(text, "94.49 in  34.7 W  41% max")

	def test_check_finds_geometry_issues_and_counts_overrides(self):
		model = alist(self.model)
		model["runs"] = lst(
			[
				*self.runs,
				run(
					"L9-01",
					[[0, 0, 0], [10, 0, 0]],
					"custom:gone",
					fixture_type="L9",
					room=None,
					cabinet=None,
				),
				run("L1-01", [[0, 0, 0], [1, 0, 0]], "preset:PRE-0001"),
			]
		)
		self.model = to_alist(model)
		issues = self.issues()
		codes = {(issue["code"], issue["ref"]) for issue in issues}
		self.assertIn(("TAPE_RUN_TOO_LONG", "L2-01"), codes)
		self.assertIn(("BEND_RADIUS", "L3-01"), codes)  # 1 in arc; the neon bends to 1.97 in
		self.assertIn(("TEMPLATE_DISCONTINUED", "L9-01"), codes)
		self.assertIn(("RUN_NO_ROOM", "L9-01"), codes)
		self.assertIn(("RUN_UNCONNECTED", "L9-01"), codes)
		self.assertIn(("RUN_DUPLICATE_ID", "L1-01"), codes)
		self.assertIn(("CUT_SNAP", "L1-01"), codes)
		self.assertIn(("PROFILE_NOT_CURVE_CAPABLE", "L5-01"), codes)
		self.assertNotIn(("TAPE_WIDER_THAN_PROFILE", "L5-01"), codes)  # 0.47 in tape in a 0.685 in channel
		errors, warnings = self.lisp.call(
			"il-issue-counts",
			self.lisp.call("il-check", self.model, self.catalog, "2026-11-25"),
			alist(self.model)["overrides"],
		)
		self.assertGreaterEqual(errors, 3)
		self.assertGreaterEqual(warnings, 1)

	def test_package_passes_the_portal_validator(self):
		issues = self.lisp.call("il-check", self.model, self.catalog, "2026-11-25")
		package = to_python_json(
			self.lisp.call("il-package", self.model, self.catalog, issues, "AutoCAD 2025")
		)
		text = self.lisp.call(
			"il-json-text", self.lisp.call("il-package", self.model, self.catalog, issues, "AutoCAD 2025")
		)
		self.assertEqual(json.loads(text), package)
		with load_service(ROOT + ".system_design.ilq_schema") as (module, _frappe):
			self.assertEqual(module.validate_package(package), [])
		self.assertEqual(package["schema"], "ilq/2")
		self.assertEqual(package["catalog"]["snapshot_hash"], "0" * 63 + "1")
		jumpered = next(item for item in package["runs"] if item["id"] == "L1-02")
		self.assertEqual([segment["end_type"] for segment in jumpered["segments"]], ["JUMPER", "ENDCAP"])
		self.assertEqual(jumpered["segments"][0]["jumper_length_in"], 12.0)
		self.assertEqual(jumpered["segments"][0]["lead_length_in"], 60.0)
		self.assertEqual(jumpered["style"]["preset"], "HD 27K Dry")
		kit = next(item for item in package["runs"] if item["id"] == "L5-01")
		self.assertEqual(kit["style"]["tape"]["template"], "led-hd-sw")
		arc = next(item for item in package["runs"] if item["id"] == "L3-01")
		self.assertAlmostEqual(arc["segments"][0]["min_arc_radius_in"], 1.0, places=3)
		spanned = next(item for item in package["runs"] if item["id"] == "L6-01")
		self.assertEqual(
			[(s["path_length_in"], s["end_type"], s.get("jumper_length_in")) for s in spanned["segments"]],
			[(60.0, "JUMPER", 36.0), (60.0, "ENDCAP", None)],
		)
		self.assertEqual(package["check"]["overrides"][0]["code"], "TAPE_RUN_TOO_LONG")
		self.assertEqual(package["other_lines"][0]["manufacturer_name"], "Acme Lighting")
		self.assertNotIn("price", text.lower())

	def test_receipt_stamps_erp_keys(self):
		receipt = from_python_json(
			{
				"schema": "ilq-receipt/1",
				"runs": [
					{
						"id": "L1-01",
						"line_key": "LK1",
						"configured_name": "CTN-1",
						"config_hash": "abc",
						"part_number": "PN-1",
						"server_length_in": 94.49,
					}
				],
			}
		)
		index = self.lisp.call("il-receipt-index", receipt)
		stamped = alist(self.lisp.call("il-run-with-receipt", self.runs[0], index))
		self.assertEqual(
			(stamped["line_key"], stamped["part_number"], stamped["server_in"]), ("LK1", "PN-1", 94.49)
		)
		untouched = alist(self.lisp.call("il-run-with-receipt", self.runs[1], index))
		self.assertNotIn("line_key", untouched)

	def grouped(self):
		"""The model with L1-01 stacked four high in G-01 and a wire into the group's tag."""
		runs = [
			to_alist({**alist(item), "copies": 4.0, "label": "Shelf"})
			if alist(item)["id"] == "L1-01"
			else item
			for item in self.runs
		]
		group = to_alist(
			{
				"id": "G-01",
				"handle": "9F",
				"fixture_type": "L1",
				"room": "Z-Kitchen",
				"runs": lst(["L1-01"]),
				"include": "1",
				"allocation": "grouped",
			}
		)
		values = alist(self.model)
		values.update(runs=lst(runs), groups=lst([group]))
		return to_alist(values)

	def test_groups_and_stacked_copies_are_written_and_validated(self):
		model = self.grouped()
		issues = self.lisp.call("il-check", model, self.catalog, "2026-11-25")
		package = to_python_json(self.lisp.call("il-package", model, self.catalog, issues, "AutoCAD 2025"))
		with load_service(ROOT + ".system_design.ilq_schema") as (module, _frappe):
			self.assertEqual(module.validate_package(package), [])
		stacked = next(item for item in package["runs"] if item["id"] == "L1-01")
		self.assertEqual((stacked["copies"], stacked["label"]), (4, "Shelf"))
		self.assertNotIn("copies", next(item for item in package["runs"] if item["id"] == "L1-02"))
		self.assertEqual(
			package["groups"],
			[
				{
					"id": "G-01",
					"handle": "9F",
					"fixture_type": "L1",
					"room": "Z-Kitchen",
					"sheet": "Model",
					"runs": ["L1-01"],
					"power": {"include_supplies": True, "allocation": "grouped"},
					"erp": {},
				}
			],
		)
		# A drawing without groups writes no groups key, so its content hash is the 0.5.x one.
		self.assertNotIn("groups", self.package(self.model, "AutoCAD 2025"))
		self.assertNotEqual(
			self.lisp.call("il-model-hash", model, self.catalog),
			self.lisp.call("il-model-hash", self.model, self.catalog),
		)

	def test_stacked_copies_load_the_supply_and_group_wires_feed_members(self):
		codes = {(issue["code"], issue["ref"]) for issue in self.issues()}
		self.model = self.grouped()
		grouped = [
			issue for issue in self.issues() if issue["ref"] == "PS-01" and issue["code"] == "PSU_OVERLOAD"
		]
		self.assertTrue(grouped)
		self.assertIn("W on 76.8 W usable", grouped[0]["text"])
		self.assertNotIn(("COPIES_NOT_IN_GROUP", "L1-01"), {(i["code"], i["ref"]) for i in self.issues()})
		self.assertIn(("PSU_OVERLOAD", "PS-01"), codes)  # Already over before the stack.
		values = alist(self.model)
		values["wires"] = lst(
			[to_alist({"id": "W-02", "from": "CAB-1", "to": "G-01", "kind": "lv", "length_in": 12.0})]
		)
		values["psus"] = lst([])
		model = to_alist(values)
		self.assertIs(self.lisp.call("il-run-fed-p", model, "L1-01"), mini_lisp.T)
		self.assertIsNone(self.lisp.call("il-run-fed-p", model, "L1-02"))

	def test_receipt_stamps_groups(self):
		receipt = from_python_json(
			{
				"schema": "ilq-receipt/1",
				"runs": [],
				"groups": [
					{
						"id": "G-01",
						"line_key": "LK7",
						"configured_name": "GRP-1",
						"config_hash": "h",
						"part_number": "GPN-1",
					}
				],
			}
		)
		index = self.lisp.call("il-receipt-groups", receipt)
		group = alist(self.lisp.call("il-group-with-receipt", to_alist({"id": "G-01"}), index))
		self.assertEqual(
			(group["line_key"], group["part_number"], group["config_hash"]), ("LK7", "GPN-1", "h")
		)
		other = alist(self.lisp.call("il-group-with-receipt", to_alist({"id": "G-02"}), index))
		self.assertNotIn("line_key", other)
		self.assertIsNone(self.lisp.call("il-receipt-groups", from_python_json({"schema": "other"})))

	def linear(self):
		template = self.lisp.call("il-cat-template", self.catalog, "Linear Fixture", "ILL-RA01-SW")
		return template, self.lisp.call("il-j", template, "linear")

	def test_linear_cascade_narrows_like_the_configurator(self):
		_template, linear = self.linear()

		def values(entries):
			return [to_python_json(entry)["value"] for entry in entries or []]

		choices = lambda *args: values(self.lisp.call("il-linear-choices", linear, *args))  # noqa: E731
		self.assertEqual(choices("led_packages", "led_package", None, None, None), ["SW-2835", "TW-2835"])
		self.assertEqual(choices("environments", "environment", "SW-2835", None, None), ["Dry", "Wet"])
		self.assertEqual(choices("ccts", "cct", "SW-2835", "Wet", None), ["3000K"])
		self.assertEqual(choices("ccts", "cct", "TW-2835", "Wet", None), ["2700K", "3000K"])
		outputs = [
			to_python_json(entry)
			for entry in self.lisp.call("il-linear-outputs", linear, "SW-2835", "Dry", "2700K", "White")
		]
		self.assertEqual(
			outputs, [{"value": 150, "label": "150 lm/ft"}, {"value": 350, "label": "350 lm/ft"}]
		)
		self.assertIsNone(self.lisp.call("il-linear-outputs", linear, "SW-2835", "Wet", "2700K", "White"))
		lens = to_python_json(
			self.lisp.call(
				"il-linear-lens-entry",
				from_python_json({"value": "White", "label": "White", "transmission_pct": 56.0}),
			)
		)
		self.assertEqual(lens["label"], "White (56% transmission)")

	def linear_style(self, output=350):
		template, _linear = self.linear()
		choices = to_alist({"package": "SW-2835", "environment": "Dry", "cct": "2700K", "lens": "White", "output": output})
		return template, self.lisp.call("il-linear-style", template, choices, "Shelf light")

	def test_a_linear_run_shows_the_watts_of_its_lit_tape(self):
		template, style = self.linear_style()
		hint = plain(self.lisp.call("il-run-hint", run("F1-01", [[0, 0, 0], [96, 0, 0]], "custom:Shelf light"), style, self.catalog))
		# 600 lm/ft tape behind White (56 %) delivers 350: T-RA-24, 4.4 W/ft, 50 mm cuts.
		endcap = to_python_json(template)["endcap_allowance_in"]
		leader = to_python_json(template)["leader_allowance_in"]
		lit = cad_subset.linear_lit([96.0], endcap, leader, 50)
		split = cad_subset.run_split(lit["lit_in"], 4.4, 50, False, 32.8)
		self.assertEqual(hint["lit_in"], round(lit["lit_in"], 2))
		self.assertEqual(hint["snapped_in"], round(lit["build_in"], 2))
		self.assertEqual(hint["watts"], cad_subset.run_watts(lit["lit_in"], 4.4))
		self.assertEqual((hint["max_run_ft"], hint["pct_of_max"], hint["runs_count"]), (split["max_run_ft"], split["pct_of_max"], split["runs_count"]))
		self.assertIn(" W  ", self.lisp.call("il-hint-text", self.lisp.call("il-run-hint", run("F1-01", [[0, 0, 0], [96, 0, 0]], "custom:Shelf light"), style, self.catalog)))

	def test_a_long_linear_run_splits_and_a_preset_output_as_text_still_matches(self):
		_template, style = self.linear_style(output="350")
		hint = plain(self.lisp.call("il-run-hint", run("F1-01", [[0, 0, 0], [480, 0, 0]], "custom:Shelf light"), style, self.catalog))
		self.assertGreater(hint["runs_count"], 1)
		self.assertIsNotNone(hint["watts"])

	def test_a_linear_style_the_catalog_cannot_place_has_no_watts(self):
		_template, style = self.linear_style(output=999)
		hint = plain(self.lisp.call("il-run-hint", run("F1-01", [[0, 0, 0], [96, 0, 0]], "custom:Shelf light"), style, self.catalog))
		self.assertIsNone(hint["watts"])
		self.assertEqual(hint["snapped_in"], 96.0)

	def test_a_two_strip_linear_run_splits_on_the_circuit_watts(self):
		"""Separate Feeds: watts are the fixture's (both strips), the 85 W split caps one strip's circuit;
		Single Feed: one leader carries both strips, so the split caps the fixture watts."""
		sample = json.loads((FIXTURES / "catalog.sample.json").read_text(encoding="utf-8"))
		for mode, circuit in (("Separate Feeds", 4.4), ("Single Feed", 8.8)):
			catalog = json.loads(json.dumps(sample))
			template = catalog["fixture_templates"][0]
			template.update(tape_strips=2, strip_feed_mode=mode)
			for combo in template["linear"]["combos"]:
				for tape in combo["tapes"]:
					tape["w_per_ft_circuit"] = round(tape["w_per_ft"] * (1 if mode == "Separate Feeds" else 2), 4)
					tape["w_per_ft"] = round(tape["w_per_ft"] * 2, 4)
			with tempfile.TemporaryDirectory() as folder:
				path = Path(folder) / "catalog.json"
				path.write_text(json.dumps(catalog), encoding="utf-8")
				loaded = self.lisp.call("il-catalog-read", str(path))
			lisp_template = self.lisp.call("il-cat-template", loaded, "Linear Fixture", "ILL-RA01-SW")
			choices = to_alist({"package": "SW-2835", "environment": "Dry", "cct": "2700K", "lens": "White", "output": 350})
			style = self.lisp.call("il-linear-style", lisp_template, choices, "Shelf light")
			with self.subTest(mode=mode):
				hint = plain(self.lisp.call("il-run-hint", run("F1-01", [[0, 0, 0], [480, 0, 0]], "custom:Shelf light"), style, loaded))
				endcap = to_python_json(lisp_template)["endcap_allowance_in"]
				leader = to_python_json(lisp_template)["leader_allowance_in"]
				lit = cad_subset.linear_lit([480.0], endcap, leader, 50)
				variant = {"w_per_ft": 8.8, "w_per_ft_circuit": circuit}
				split = cad_subset.run_split(lit["lit_in"], cad_subset.split_w_per_ft(variant), 50, False, 32.8)
				self.assertEqual(hint["watts"], cad_subset.run_watts(lit["lit_in"], 8.8))
				self.assertEqual((hint["max_run_ft"], hint["runs_count"]), (split["max_run_ft"], split["runs_count"]))
				self.assertEqual(hint["max_run_ft"], round(min(85 / circuit, 32.8), 2))

	def test_a_linear_run_counts_toward_its_drawn_supply(self):
		_template, style = self.linear_style()
		values = alist(self.model)
		values["styles"] = lst([*values["styles"], style])
		values["runs"] = lst([run("F1-01", [[0, 0, 0], [480, 0, 0]], "custom:Shelf light", fixture_type="F1")])
		values["psus"] = lst([to_alist({"id": "PS-01", "item_code": "PS-96-24", "runs": lst(["F1-01"])})])
		hint = plain(self.lisp.call("il-run-hint", values["runs"][0], style, self.catalog))
		self.assertGreater(hint["watts"], 96)
		issues = [plain(item) for item in self.lisp.call("il-check", to_alist(values), self.catalog, "2026-11-25") or []]
		self.assertIn(("PSU_OVERLOAD", "PS-01"), {(issue["code"], issue["ref"]) for issue in issues})

	def test_a_linear_style_imports_with_the_portal_configurator_keys(self):
		template, _linear = self.linear()
		choices = to_alist(
			{
				"package": "SW-2835",
				"environment": "Dry",
				"cct": "2700K",
				"lens": "White",
				"output": 350,
				"mounting": "Surface",
				"finish": "BK",
				"feed_type": "Wire Leads",
				"feed_direction": "End",
			}
		)
		self.assertEqual(
			self.lisp.call("il-linear-style-name", template, choices), "ILL-RA01-SW 2700K 350lm White"
		)
		style = self.lisp.call("il-linear-style", template, choices, "Shelf light")
		values = alist(self.model)
		values["styles"] = lst([*values["styles"], style])
		values["runs"] = lst([run("F1-01", [[0, 0, 0], [96, 0, 0]], "custom:Shelf light", fixture_type="F1")])
		values["psus"] = lst([])
		values["wires"] = lst([])
		values["overrides"] = lst([])
		package = self.package(to_alist(values))
		with load_service(ROOT + ".system_design.ilq_schema") as (module, _frappe):
			self.assertEqual(module.validate_package(package), [])
			package = module.with_defaults(package)
		self.assertEqual(package["runs"][0]["style"]["family"], "Linear Fixture")
		with load_service(ROOT + ".portal.drawing_import") as (module, _frappe):
			[(part, request)] = module.requests_for(package["runs"][0])
		self.assertEqual(part, "build")
		selections = request["selections"]
		self.assertEqual(
			{key: selections[key] for key in selections if key != "segments"},
			{
				"fixture_template_code": "ILL-RA01-SW",
				"led_package_code": "SW-2835",
				"environment_rating_code": "Dry",
				"cct_code": "2700K",
				"lens_appearance_code": "White",
				"delivered_output_value": 350,
				"mounting_method_code": "Surface",
				"finish_code": "BK",
			},
		)
		segment = selections["segments"][0]
		self.assertEqual(
			(segment["start_power_feed_type"], segment["start_feed_direction"]), ("Wire Leads", "End")
		)
		self.assertEqual(
			(segment["requested_length_mm"], segment["start_leader_cable_length_mm"]), (2438, 1524)
		)

	def test_stale_catalog_warning(self):
		self.assertIsNone(self.lisp.call("il-catalog-stale", self.catalog, "2026-12-01"))
		self.assertIn("days old", self.lisp.call("il-catalog-stale", self.catalog, "2027-01-15"))

	def with_layouts(self, layouts, room_layout=None, scale_verified=mini_lisp.T):
		model = alist(self.model)
		model["runs"] = lst(
			to_alist({**alist(item), "layout": layouts.get(alist(item)["id"])}) for item in self.runs
		)
		model["rooms"] = lst(to_alist({**alist(room), "layout": room_layout}) for room in model["rooms"])
		model["drawing"] = to_alist({**alist(model["drawing"]), "scale_verified": scale_verified})
		return to_alist(model)

	def package(self, model, platform="AutoCAD 2025"):
		issues = self.lisp.call("il-check", model, self.catalog, "2026-11-25")
		return to_python_json(self.lisp.call("il-package", model, self.catalog, issues, platform))

	def test_package_names_its_source_and_one_sheet_per_layout_with_runs(self):
		model = self.with_layouts(
			{"L2-01": "Level 2 / East", "L3-01": "Level 2 / East", "L5-01": "Model"},
			room_layout="Level 2 / East",
		)
		package = self.package(model)
		with load_service(ROOT + ".system_design.ilq_schema") as (module, _frappe):
			self.assertEqual(module.validate_package(package), [])
		self.assertEqual(
			package["source"],
			{
				"tool": "autocad",
				"version": self.lisp.get("*il-version*"),
				"platform": "AutoCAD 2025",
				"input": "ilq",
			},
		)
		self.assertEqual(
			package["sheets"],
			[
				{"id": "Model", "label": "Model", "scale": {"status": "verified", "unit": "in"}},
				{
					"id": "Level-2-East",
					"label": "Level 2 / East",
					"scale": {"status": "verified", "unit": "in"},
				},
			],
		)
		sheets = {item["id"]: item["sheet"] for item in package["runs"]}
		self.assertEqual(
			sheets,
			{
				"L1-01": "Model",
				"L1-02": "Model",
				"L2-01": "Level-2-East",
				"L3-01": "Level-2-East",
				"L5-01": "Model",
				"L6-01": "Model",
			},
		)
		self.assertEqual({item["identity"] for item in package["runs"]}, {"xdata"})
		self.assertEqual(package["rooms"][0]["sheet"], "Level-2-East")
		self.assertTrue(package["drawing"]["scale_verified"])

	def test_unverified_scale_is_declared_and_rooms_off_the_sheets_name_none(self):
		model = self.with_layouts({}, room_layout="Site plan", scale_verified=None)
		package = self.package(model)
		issues = [plain(issue) for issue in self.lisp.call("il-check", model, self.catalog, "2026-11-25")]
		self.assertIn(("SCALE_UNVERIFIED", "drawing"), {(issue["code"], issue["ref"]) for issue in issues})
		with load_service(ROOT + ".system_design.ilq_schema") as (module, _frappe):
			self.assertEqual(module.validate_package(package), [])
			self.assertEqual(
				module.validate_package(
					{**package, "drawing": {**package["drawing"], "scale_verified": True}}
				)[0].split(":")[0],
				"sheets/0/scale/status",
			)
		self.assertEqual(
			package["sheets"],
			[{"id": "Model", "label": "Model", "scale": {"status": "declared", "unit": "in"}}],
		)
		self.assertFalse(package["drawing"]["scale_verified"])
		self.assertNotIn("sheet", package["rooms"][0])

	def test_content_hash_ignores_source_sheets_and_layouts(self):
		plain_hash = self.lisp.call("il-model-hash", self.model, self.catalog)
		moved = self.with_layouts({"L1-01": "Layout1", "L2-01": "Level 2"}, room_layout="Layout1")
		self.assertEqual(self.lisp.call("il-model-hash", moved, self.catalog), plain_hash)
		# The 0.4.x content (no source, sheets, run sheet or identity) hashes the same, so an upgrade does not
		# report DRAWING_CHANGED_SINCE_IMPORT.
		package = self.package(self.model, "hash")
		old = {
			key: value
			for key, value in package.items()
			if key not in ("toolkit", "source", "drawing", "check", "catalog", "sheets")
		}
		old["runs"] = [
			{key: value for key, value in item.items() if key not in ("sheet", "identity")}
			for item in old["runs"]
		]
		old["rooms"] = [
			{key: value for key, value in item.items() if key != "sheet"} for item in old["rooms"]
		]
		self.assertEqual(
			self.lisp.call("il-sha256", self.lisp.call("il-json-text", from_python_json(old))), plain_hash
		)

	def test_sheet_ids_are_cad_ids(self):
		import re

		cases = {
			None: "Model",
			"Model": "Model",
			"Layout1": "Layout1",
			"Level 2 / East": "Level-2-East",
			"  -Plan (A)  ": "Plan-A",
			"E1.01_Lighting": "E1.01_Lighting",
			"***": "Sheet",
			"x" * 60: "x" * 40,
		}
		for layout, expected in cases.items():
			with self.subTest(layout):
				slug = self.lisp.call("il-sheet-slug", layout)
				self.assertEqual(slug, expected)
				self.assertRegex(slug, re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$"))
		self.assertEqual(self.lisp.call("il-unique-slug", "Level-2", lst(["Level-2"])), "Level-2-2")
		self.assertEqual(
			self.lisp.call("il-unique-slug", "a" * 40, lst(["a" * 40, "a" * 38 + "-2"])), "a" * 38 + "-3"
		)
		sheets = self.lisp.call(
			"il-model-sheets", self.with_layouts({"L1-01": "Level 2", "L1-02": "Level-2", "L2-01": "Level 2"})
		)
		self.assertEqual(
			[(alist(sheet)["layout"], alist(sheet)["id"]) for sheet in sheets],
			[("Level 2", "Level-2"), ("Level-2", "Level-2-2"), ("Model", "Model")],
		)

	def test_version_comparison(self):
		for a, b, expected in (
			("0.4.5", "0.5.0", True),
			("0.5.0", "0.5.0", False),
			("0.5", "0.5.0", False),
			("0.5.0", "0.5", False),
			("0.9.0", "0.10.0", True),
			("0.10.0", "0.9.9", False),
			("1.0.0", "0.99", False),
			("0.5.0", "0.5.1", True),
		):
			with self.subTest(a=a, b=b):
				self.assertEqual(self.lisp.call("il-version<", a, b) is not None, expected)

	def catalog_with(self, settings):
		catalog = to_python_json(self.catalog)
		catalog["settings"] = {**catalog.get("settings", {}), **settings}
		return from_python_json(catalog)

	def test_toolkit_outdated_warning(self):
		version = self.lisp.get("*il-version*")
		for minimum, outdated in (("99.0.0", True), (version, False), ("0.4.9", False), (None, False)):
			with self.subTest(minimum):
				catalog = self.catalog_with({"min_toolkit_version": minimum})
				warning = self.lisp.call("il-toolkit-outdated", catalog)
				issues = [
					plain(issue) for issue in self.lisp.call("il-check", self.model, catalog, "2026-11-25")
				]
				flagged = [issue for issue in issues if issue["code"] == "TOOLKIT_OUTDATED"]
				if outdated:
					self.assertIn("Resources page", warning)
					self.assertIn("99.0.0", warning)
					self.assertEqual(
						[(issue["ref"], issue["severity"]) for issue in flagged], [("drawing", "warning")]
					)
				else:
					self.assertIsNone(warning)
					self.assertEqual(flagged, [])


COVE = {
	"label": "Cove 24V",
	"family": "LED Tape",
	"color": 30,
	"w_per_ft": 4.4,
	"voltage_v": 24,
	"cut_in": 12,
	"max_run_ft": 10,
	"part_number": "SAMPLE-1",
	"notes": "2700K, 90 CRI",
}


class CustomStyles(unittest.TestCase):
	"""Styles the user builds in CAD without a template (ILSTYLE "Custom style"): code, definition,
	hints from their own numbers, ILCHECK, the ilq/2 writer and run colours."""

	setUp = Model.setUp
	issues = Model.issues

	def custom(self, code="COVE-24V", **fields):
		answers = to_alist({**COVE, **fields})
		return self.lisp.call("il-custom-style", code, answers)

	def with_custom(self, *runs, style=None, psu_runs=None):
		model = alist(self.model)
		model["styles"] = lst([*model["styles"], style or self.custom()])
		model["runs"] = lst([*self.runs, *runs])
		if psu_runs is not None:
			model["psus"] = lst(
				[
					to_alist(
						{"id": "PS-09", "cabinet": "CAB-1", "item_code": "PS-96-24", "runs": lst(psu_runs)}
					)
				]
			)
		self.model = to_alist(model)

	def test_code_is_an_upper_case_slug_unique_in_the_drawing(self):
		slug = lambda label: self.lisp.call("il-custom-slug", label)  # noqa: E731
		self.assertEqual(slug("Cove 24V 4.4 W/ft"), "COVE-24V-4-4-W-FT")
		self.assertEqual(slug("  --kitchen   toe kick!"), "KITCHEN-TOE-KICK")
		self.assertEqual(slug("A very long custom style name indeed"), "A-VERY-LONG-CUSTOM-STYLE")
		self.assertEqual(slug("!!!"), "CUSTOM")
		styles = lst(
			[
				from_python_json({"id": "custom:COVE", "family": "Custom", "template": "COVE"}),
				# A tape style named "COVE-2" holds the id "custom:COVE-2" a new custom style would take.
				from_python_json({"id": "custom:COVE-2", "family": "LED Tape", "template": "led-hd-sw"}),
			]
		)
		self.assertEqual(self.lisp.call("il-custom-new-code", "cove", styles), "COVE-3")
		self.assertEqual(self.lisp.call("il-custom-new-code", "Slot", styles), "SLOT")
		long = lst([from_python_json({"id": "custom:" + "A" * 24, "family": "Custom", "template": "A" * 24})])
		self.assertEqual(self.lisp.call("il-custom-new-code", "a" * 30, long), "A" * 22 + "-2")
		for code in ("COVE-3", "A" * 22 + "-2", slug("  --kitchen   toe kick!")):
			self.assertRegex(code, r"^[A-Z0-9][A-Z0-9-]{0,23}$")

	def test_numbers_typed_at_the_prompts(self):
		parse = lambda text: self.lisp.call("il-parse-number", text)  # noqa: E731
		self.assertEqual([parse(x) for x in ("4.4", " 24 ", ".5", "1.97")], [4.4, 24.0, 0.5, 1.97])
		self.assertEqual([parse(x) for x in ("", ".", "1.2.3", "12in", "-3", "abc")], [None] * 6)

	def test_style_object_from_the_answers(self):
		style = to_python_json(self.custom())
		self.assertEqual(
			style,
			{
				"id": "custom:COVE-24V",
				"label": "Cove 24V",
				"family": "Custom",
				"template": "COVE-24V",
				"selections": {},
				"custom": {"code": "COVE-24V", **COVE},
			},
		)
		self.assertEqual(self.lisp.call("il-style-label", self.custom()), "Cove 24V (custom)")
		# Blank label: the code. No colour: the family's. Out-of-range numbers and blank texts are left out.
		bare = to_python_json(
			self.custom(
				"NEON-1",
				label=" ",
				family="LED Neon",
				color=None,
				w_per_ft=-1.0,
				voltage_v=0,
				cut_in=None,
				max_run_ft=20000,
				part_number="",
				notes=None,
			)
		)
		self.assertEqual(
			bare["custom"], {"code": "NEON-1", "label": "NEON-1", "family": "LED Neon", "color": 6}
		)
		self.assertEqual(
			to_python_json(self.custom(family="Pendant", color=300))["custom"]["family"], "Other"
		)
		self.assertEqual(to_python_json(self.custom(family="Pendant", color=300))["custom"]["color"], 7)
		self.assertEqual(
			[
				self.lisp.call("il-custom-default-color", family)
				for family in self.lisp.get("*il-custom-families*")
			],
			[30, 40, 6, 4, 5, 7],
		)

	def test_hints_use_the_custom_numbers(self):
		style = self.custom()
		variant = to_python_json(self.lisp.call("il-style-variant", self.catalog, style))
		self.assertEqual(variant["cut_mm"], 12 * 25.4)
		self.assertEqual(
			(variant["w_per_ft"], variant["max_run_vd_ft"], variant["free_cut"]), (4.4, 10, False)
		)
		# 23.9 in at a 12 in cut builds 12 in.
		hint = plain(
			self.lisp.call(
				"il-run-hint", run("C1-01", [[0, 0, 0], [23.9, 0, 0]], "custom:COVE-24V"), style, None
			)
		)
		self.assertEqual((hint["snapped_in"], hint["watts"]), (12.0, 4.4))
		# 300 in is over the 10 ft max run: the split is in whole 12 in cuts.
		hint = plain(
			self.lisp.call(
				"il-run-hint", run("C1-01", [[0, 0, 0], [300, 0, 0]], "custom:COVE-24V"), style, None
			)
		)
		split = cad_subset.run_split(300.0, 4.4, 12 * 25.4, False, 10)
		self.assertEqual(
			(hint["runs_count"], hint["runs_in"], hint["max_run_ft"]), (3, [108.0, 96.0, 96.0], 10.0)
		)
		self.assertEqual((hint["runs_count"], hint["runs_in"]), (split["runs_count"], split["runs_in"]))
		# No cut increment: it cuts anywhere.
		free = self.custom(cut_in=None, max_run_ft=None)
		self.assertTrue(to_python_json(self.lisp.call("il-style-variant", None, free))["free_cut"])
		hint = plain(
			self.lisp.call(
				"il-run-hint", run("C1-01", [[0, 0, 0], [23.9, 0, 0]], "custom:COVE-24V"), free, None
			)
		)
		self.assertEqual(hint["snapped_in"], 23.9)
		self.assertEqual(hint["max_run_ft"], round(85 / 4.4, 2))  # only the 85 W rule is left
		# A max run longer than 85 W allows still wins: 30 ft at 4.4 W/ft (132 W) stays one run.
		long = self.custom(max_run_ft=40)
		hint = plain(
			self.lisp.call(
				"il-run-hint", run("C1-01", [[0, 0, 0], [360, 0, 0]], "custom:COVE-24V"), long, None
			)
		)
		self.assertEqual((hint["runs_count"], hint["max_run_ft"]), (1, 40.0))
		self.assertEqual(
			to_python_json(self.lisp.call("il-style-variant", None, long))["max_run_override_ft"], 40
		)
		self.assertEqual(
			self.lisp.call(
				"il-hint-text",
				self.lisp.call("il-run-hint", run("C1-01", [[0, 0, 0], [24, 0, 0]], "x"), style, None),
			),
			"24 in  8.8 W  20% max",
		)

	def test_check_skips_template_rules_and_notes_the_custom_style(self):
		self.with_custom(
			run(
				"C1-01",
				[[0, 0, 0.4142135623730951], [0.25, 0.25, 0], [24.5, 0.25, 0]],
				"custom:COVE-24V",
				fixture_type="C1",
			),
			style=self.custom(family="LED Neon"),
		)
		# A 0.25 in arc on a neon-like custom style: no bend radius, template or profile issue; the
		# 24.64 in drawn builds 24 in at its 12 in cut.
		issues = [issue for issue in self.issues() if issue["ref"] == "C1-01"]
		self.assertEqual(
			[(issue["code"], issue["severity"]) for issue in issues],
			[("CUSTOM_STYLE", "info"), ("CUT_SNAP", "info")],
		)
		self.assertEqual(
			issues[0]["text"],
			"Uses custom style Cove 24V (COVE-24V); the import maps it to a preset, or adds a custom line for Sales to price",
		)

	def test_psu_load_from_custom_watts(self):
		# Two 120 in runs at 40 W/ft cut anywhere: 400 W on a 96 W x 0.8 supply.
		self.with_custom(
			run("C1-01", [[0, 0, 0], [120, 0, 0]], "custom:COVE-24V", fixture_type="C1"),
			run("C1-02", [[0, 0, 0], [120, 0, 0]], "custom:COVE-24V", fixture_type="C1"),
			style=self.custom(w_per_ft=40, cut_in=None, max_run_ft=None),
			psu_runs=["C1-01", "C1-02"],
		)
		overload = [issue for issue in self.issues() if issue["code"] == "PSU_OVERLOAD"]
		self.assertEqual(
			[(issue["ref"], issue["text"]) for issue in overload],
			[("PS-09", "800 W on 76.8 W usable; the System Designer will reassign outputs")],
		)

	def test_package_writes_the_custom_definition_and_validates(self):
		self.with_custom(
			run("C1-01", [[0, 0, 0], [96, 0, 0]], "custom:COVE-24V", fixture_type="C1"),
			style=self.custom(part_number=None, notes='2700K, 90 CRI, "warm"'),
		)
		issues = self.lisp.call("il-check", self.model, self.catalog, "2026-11-25")
		text = self.lisp.call(
			"il-json-text", self.lisp.call("il-package", self.model, self.catalog, issues, "AutoCAD 2025")
		)
		package = json.loads(text)
		with load_service(ROOT + ".system_design.ilq_schema") as (module, _frappe):
			self.assertEqual(module.validate_package(package), [])
		written = next(item for item in package["runs"] if item["id"] == "C1-01")["style"]
		expected = {**COVE, "notes": '2700K, 90 CRI, "warm"'}
		del expected["part_number"]
		self.assertEqual(
			written,
			{
				"family": "Custom",
				"template": "COVE-24V",
				"selections": {},
				"custom": {"code": "COVE-24V", **expected},
			},
		)
		self.assertIsInstance(written["custom"]["voltage_v"], int)
		self.assertIsInstance(written["custom"]["w_per_ft"], float)
		self.assertEqual(
			package["check"]["errors"],
			self.lisp.call("il-issue-counts", issues, alist(self.model)["overrides"])[0],
		)

	def test_package_cleans_a_stored_definition(self):
		stored = from_python_json(
			{
				"id": "custom:SLOT",
				"label": "Slot",
				"family": "Custom",
				"template": "SLOT",
				"selections": {"cct": "2700K"},
				"custom": {
					"code": "OLD",
					"label": "Slot",
					"family": "Linear Fixture",
					"color": 4.0,
					"w_per_ft": "9",
					"cut_in": 0,
				},
			}
		)
		self.assertEqual(
			to_python_json(self.lisp.call("il-package-style", stored)),
			{
				"family": "Custom",
				"template": "SLOT",
				"selections": {},
				"custom": {"code": "SLOT", "label": "Slot", "family": "Linear Fixture", "color": 4},
			},
		)

	def test_run_colours(self):
		style = self.custom()
		tape = alist(self.model)["styles"][0]
		colour = lambda state, s: self.lisp.call("il-run-color", state, s)  # noqa: E731
		self.assertEqual(
			[colour(state, style) for state in ("error", "warning", "ok", "imported")], [1, 2, 30, 30]
		)
		self.assertEqual(
			[colour(state, tape) for state in ("error", "warning", "ok", "imported")], [1, 2, 3, 256]
		)
		self.assertEqual(colour("ok", None), 3)


class CustomStyleCommands(unittest.TestCase):
	"""ILSTYLE's custom style prompts and il-color-run, through the toolkit's AutoCAD-side code."""

	def setUp(self):
		self.lisp = mini_lisp.Interpreter()
		self.drawing = FakeDrawing(self.lisp)
		self.lisp.run(
			package_bundle.joined_lisp().replace(
				'(princ (strcat "\\nilLumenate CAD toolkit " *il-version* " loaded. Type ILHELP."))', ""
			)
		)
		self.styles, self.settings = [], {}

		def save(style):
			self.styles = [s for s in self.styles if to_python_json(s)["id"] != to_python_json(style)["id"]]
			self.styles.insert(0, style)
			return style

		self.stub(
			il_begin=lambda: mini_lisp.T,
			il_end=lambda: None,
			il_require_catalog=lambda: mini_lisp.T,
			il_styles=lambda: lst(self.styles),
			il_save_style=save,
			il_set_setting=lambda key, value: self.settings.__setitem__(key, value),
			il_tag_run=lambda ename: None,
		)

	def stub(self, **functions):
		for name, function in functions.items():
			self.lisp.set(name.replace("_", "-"), function)

	def answer(self, choices, typed):
		"""il-choose answers by title (else its default) and getstring answers in order."""
		typed = iter(typed)

		def choose(title, items, default):
			pick = choices.get(title)
			if callable(pick):
				return pick(items)
			return pick if pick is not None else items[default - 1]

		self.stub(il_choose=choose, getstring=lambda *args: next(typed))

	def saved(self):
		return to_python_json(self.styles[0])

	def test_new_custom_style(self):
		self.styles = [
			from_python_json(
				{
					"id": "custom:COVE-24V",
					"family": "Custom",
					"template": "COVE-24V",
					"custom": {"code": "COVE-24V", "label": "Cove 24V", "family": "LED Tape"},
				}
			)
		]
		self.answer(
			{"Run style": "Custom style (no template)", "What it is": "LED Neon"},
			["Cove 24V", "", "4.4", "24", "abc", "1.97", "", "SAMPLE-1", "2700K, 90 CRI"],
		)
		self.lisp.call("c:ILSTYLE")
		self.assertEqual(
			self.saved(),
			{
				"id": "custom:COVE-24V-2",
				"label": "Cove 24V",
				"family": "Custom",
				"template": "COVE-24V-2",
				"selections": {},
				"custom": {
					"code": "COVE-24V-2",
					"label": "Cove 24V",
					"family": "LED Neon",
					"color": 6,
					"w_per_ft": 4.4,
					"voltage_v": 24.0,
					"cut_in": 1.97,
					"part_number": "SAMPLE-1",
					"notes": "2700K, 90 CRI",
				},
			},
		)
		self.assertEqual(self.settings["current_style"], "custom:COVE-24V-2")

	def test_edit_keeps_the_code_and_repaints_its_runs(self):
		d = self.drawing
		self.styles = [self.lisp.call("il-custom-style", "COVE", to_alist(COVE))]
		painted = d.polyline(
			"1A", [(0, 0), (12, 0)], {"kind": "RUN", "id": "C1-01", "style": "custom:COVE"}, closed=False
		)
		d.groups[painted].append((62, 30))
		flagged = d.polyline(
			"1B", [(0, 9), (12, 9)], {"kind": "RUN", "id": "C1-02", "style": "custom:COVE"}, closed=False
		)
		d.groups[flagged].append((62, 1))
		self.answer(
			{"Run style": "Recent style in this drawing", "Cove 24V (custom)": "Edit"},
			["Kitchen cove", "5", "5", "-", "", "", "", "-"],
		)
		self.lisp.call("c:ILSTYLE")
		custom = self.saved()["custom"]
		self.assertEqual(self.saved()["id"], "custom:COVE")
		self.assertEqual(len(self.styles), 1)
		self.assertEqual(
			custom,
			{
				"code": "COVE",
				"label": "Kitchen cove",
				"family": "LED Tape",
				"color": 5,
				"w_per_ft": 5.0,
				"cut_in": 12,
				"max_run_ft": 10,
				"part_number": "SAMPLE-1",
			},
		)
		self.assertEqual(d.value(painted, 62), 5)  # showed the old colour: repainted
		self.assertEqual(d.value(flagged, 62), 1)  # red for an open error: left for ILCHECK

	def test_ilstyleout_writes_the_catalog_styles_and_leaves_custom_ones_out(self):
		kit = {
			"id": "kit:Cove kit",
			"label": "Cove kit",
			"code": "COVE",
			"family": "Extrusion Kit",
			"template": "KIT-AZ01",
			"selections": {"finish": "Black"},
			"tape": {"family": "LED Tape", "template": "led-hd-sw", "selections": {"cct": "2700K"}},
		}
		preset = {"id": "preset:PRE-1", "label": "HD 27K", "family": "LED Tape", "template": "led-hd-sw", "selections": {}}
		self.styles = [from_python_json(kit), from_python_json(preset), self.lisp.call("il-custom-style", "COVE", to_alist(COVE))]
		written = []
		self.stub(
			getfiled=lambda *args: "C:/jobs/job-styles.json",
			getvar=lambda name: {"DWGPREFIX": "C:/jobs/", "DWGNAME": "job.dwg"}.get(name),
			vl_filename_base=lambda name: name.rsplit(".", 1)[0],
			il_json_write_file=lambda value, path: written.append((to_python_json(value), path)) or mini_lisp.T,
		)
		printed = []
		self.stub(princ=lambda text=None: printed.append(text) or text)
		self.lisp.call("c:ILSTYLEOUT")
		[(value, path)] = written
		self.assertEqual(path, "C:/jobs/job-styles.json")
		self.assertEqual((value["schema"], value["drawing"], value["toolkit"]["version"]), ("ilstyles/1", "job.dwg", self.lisp.get("*il-version*")))
		self.assertEqual([style["label"] for style in value["styles"]], ["Cove kit", "HD 27K"])
		first = value["styles"][0]
		self.assertEqual((first["code"], first["family"], first["tape"]["template"]), ("COVE", "Extrusion Kit", "led-hd-sw"))
		self.assertNotIn("id", first)
		self.assertEqual(value["styles"][1]["preset"], "HD 27K")
		self.assertTrue(any("1 custom styles left out" in str(text) for text in printed))

	def test_ilstyleout_with_only_custom_styles_writes_nothing(self):
		self.styles = [self.lisp.call("il-custom-style", "COVE", to_alist(COVE))]
		getfiled = MagicMock()
		self.stub(getfiled=getfiled)
		self.lisp.call("c:ILSTYLEOUT")
		getfiled.assert_not_called()

	def test_a_kit_style_in_the_drawing_can_be_edited(self):
		catalog = self.lisp.call("il-catalog-read", str(FIXTURES / "catalog.sample.json"))
		self.stub(il_require_catalog=lambda: catalog)
		kit = {
			"id": "kit:Cove kit",
			"label": "Cove kit",
			"family": "Extrusion Kit",
			"template": "KIT-AZ01",
			"selections": {"finish": "Anodized Silver", "lens_appearance": "White", "mounting_method": "Mounting Clip"},
			"tape": {"family": "LED Tape", "template": "led-hd-sw", "selections": {"cct": "2700K"}},
		}
		self.styles = [from_python_json(kit)]
		run = self.drawing.polyline("1B", [(0, 0), (96, 0)], {"kind": "RUN", "id": "K1-01", "style": "kit:Cove kit"}, closed=False)
		tagged = []
		self.stub(il_tag_run=lambda ename: tagged.append(ename))
		self.answer(
			{
				"Run style": "Recent style in this drawing",
				"Cove kit": "Edit",
				"Finish": lambda items: items[1],
				"Tape for the kit (now led-hd-sw)": "Keep this tape",
			},
			["Black cove"],
		)
		self.lisp.call("c:ILSTYLE")
		saved = self.saved()
		self.assertEqual((saved["id"], saved["label"], saved["selections"]["finish"]), ("kit:Cove kit", "Black cove", "Black"))
		self.assertEqual(len(self.styles), 1)
		self.assertEqual(tagged, [run], "its runs are retagged")
		self.assertEqual(self.settings["current_style"], "kit:Cove kit")

	def test_use_without_editing_and_colour_by_state(self):
		d = self.drawing
		self.styles = [self.lisp.call("il-custom-style", "COVE", to_alist(COVE))]
		self.answer({"Run style": "Recent style in this drawing", "Cove 24V (custom)": "Use"}, [])
		self.lisp.call("c:ILSTYLE")
		self.assertEqual(self.settings["current_style"], "custom:COVE")
		ename = d.polyline(
			"1A", [(0, 0), (12, 0)], {"kind": "RUN", "id": "C1-01", "style": "custom:COVE"}, closed=False
		)
		for state, expected in (("ok", 30), ("warning", 2), ("imported", 30), ("error", 1)):
			self.lisp.call("il-color-run", ename, state)
			self.assertEqual(d.value(ename, 62), expected)
		self.assertEqual(self.lisp.call("il-run-layer", self.styles[0]), "E-LITE-TAPE")
		slot = self.lisp.call("il-custom-style", "SLOT", to_alist({**COVE, "family": "Linear Fixture"}))
		self.assertEqual(self.lisp.call("il-run-layer", slot), "E-LITE-EXTR")


def control(control_id, code, **extra):
	values = {
		"id": control_id,
		"handle": format(0x3A00 + int(control_id[-2:]) + (0x80 if control_id.startswith("DEC") else 0), "X"),
		"item_code": code,
		"start": "auto",
	}
	values.update(extra)
	return to_alist(values)


class Controls(unittest.TestCase):
	"""Controls in v1 (PRD question 7): placement, zones, DMX patch and control checks."""

	issues = Model.issues

	def setUp(self):
		Model.setUp(self)
		model = alist(self.model)
		model["controls"] = lst(
			[
				control("CTL-01", "DMXC-TW-BK-WALL", room="Z-Kitchen"),
				control(
					"DEC-01", "DMXD-PWM-5C-SF", cabinet="CAB-1", universe=1, start=1, control_from="CTL-01"
				),
				control("DEC-02", "DMXD-PWM-5C-SF", cabinet="CAB-1", universe=1),
				control("DEC-03", "DMXD-PWM-5C-SF", cabinet="CAB-1", universe=1, start=11),
				control("CTL-02", "PIX-4", cabinet="CAB-1"),
			]
		)
		model["zones"] = lst(
			[
				to_alist(
					{
						"id": "ZN-1",
						"name": "Kitchen",
						"method": "DMX512",
						"control": "CTL-01",
						"port": "DMX512",
						"runs": lst(["L1-01", "L1-02"]),
					}
				),
				to_alist(
					{
						"id": "ZN-2",
						"name": "Wrong",
						"method": "DMX512",
						"control": "CTL-02",
						"port": "OUT1",
						"runs": lst(["L2-01"]),
					}
				),
				to_alist({"id": "ZN-3", "name": "Twice", "method": "0-10V", "runs": lst(["L1-02"])}),
			]
		)
		model["wires"] = lst(
			[
				*model["wires"],
				to_alist({"id": "W-02", "from": "CTL-02", "to": "L3-01", "kind": "data", "length_in": 240.0}),
			]
		)
		self.model = to_alist(model)

	def test_dmx_patch_keeps_fixed_addresses_and_fills_auto_ones(self):
		patch = [plain(row) for row in self.lisp.call("il-dmx-patch", self.model, self.catalog)]
		self.assertEqual(
			patch, [[1, "DEC-01", 1, 5, None], [1, "DEC-02", 6, 10, True], [1, "DEC-03", 11, 15, None]]
		)

	def test_control_checks(self):
		codes = {(issue["code"], issue["ref"]) for issue in self.issues()}
		self.assertIn(("PROTOCOL_MISMATCH", "ZN-2"), codes)  # DMX zone on an SPI output
		self.assertIn(("RUN_IN_TWO_ZONES", "L1-02"), codes)
		self.assertIn(("DATA_TOO_LONG", "W-02"), codes)  # 20 ft of pixel data, 15 ft allowed
		self.assertIn(("CONTROL_NO_SIGNAL", "DEC-02"), codes)
		self.assertNotIn(("CONTROL_NO_SIGNAL", "DEC-01"), codes)
		self.assertNotIn(("PROTOCOL_MISMATCH", "ZN-1"), codes)

	def test_overlap_and_full_universe(self):
		model = alist(self.model)
		model["controls"] = lst(
			[
				control("DEC-01", "DMXD-PWM-5C-SF", universe=2, start=10),
				control("DEC-02", "DMXD-PWM-5C-SF", universe=2, start=12),
				control("DEC-03", "DMXD-PWM-5C-SF", universe=2, start=510),
			]
		)
		model["zones"] = None
		self.model = to_alist(model)
		codes = {(issue["code"], issue["ref"]) for issue in self.issues()}
		self.assertIn(("DMX_ADDRESS_OVERLAP", "DEC-01"), codes)
		self.assertIn(("DMX_UNIVERSE_FULL", "DEC-03"), codes)

	def test_unknown_control(self):
		model = alist(self.model)
		model["controls"] = lst([control("CTL-09", "NOPE")])
		model["zones"] = None
		self.model = to_alist(model)
		self.assertIn(
			("CONTROL_UNKNOWN", "CTL-09"), {(issue["code"], issue["ref"]) for issue in self.issues()}
		)

	def test_package_with_controls_and_zones_passes_the_portal_validator(self):
		model = alist(self.model)
		model["zones"] = lst(list(model["zones"])[:2])
		self.model = to_alist(model)
		issues = self.lisp.call("il-check", self.model, self.catalog, "2026-11-25")
		package = to_python_json(
			self.lisp.call("il-package", self.model, self.catalog, issues, "AutoCAD 2025")
		)
		with load_service(ROOT + ".system_design.ilq_schema") as (module, _frappe):
			self.assertEqual(module.validate_package(package), [])
		decoder = next(item for item in package["controls"] if item["id"] == "DEC-01")
		self.assertEqual(decoder["dmx"], {"universe": 1, "start_address": 1})
		self.assertEqual(decoder["control_from"], "CTL-01")
		self.assertEqual(
			next(item for item in package["controls"] if item["id"] == "DEC-02")["dmx"]["start_address"],
			"auto",
		)
		self.assertEqual(
			package["zones"][0],
			{
				"id": "ZN-1",
				"name": "Kitchen",
				"method": "DMX512",
				"control": {"id": "CTL-01", "port": "DMX512"},
				"runs": ["L1-01", "L1-02"],
			},
		)

	def test_receipt_controls(self):
		receipt = from_python_json({"schema": "ilq-receipt/1", "runs": [], "controls": {"DEC-01": "LK9"}})
		self.assertEqual(plain(self.lisp.call("il-receipt-controls", receipt)), {"DEC-01": "LK9"})


class LinearStyleCommand(unittest.TestCase):
	"""ILSTYLE's linear fixture flow, run through the toolkit's own prompts with scripted answers."""

	def test_the_prompts_cascade_and_build_the_style(self):
		lisp = mini_lisp.Interpreter()
		lisp.run(
			package_bundle.joined_lisp().replace(
				'(princ (strcat "\\nilLumenate CAD toolkit " *il-version* " loaded. Type ILHELP."))', ""
			)
		)
		# Template (one), package 1, environment default, CCT (only one: no prompt), lens 2 (White),
		# output 2 (350 lm/ft), mounting, finish and feed type defaults, direction 2 (End), default name.
		answers = [None, 1, None, 2, 2, None, None, None, 2]
		lisp.set("initget", lambda *args: None)
		lisp.set("getint", lambda prompt: answers.pop(0))
		lisp.set("getstring", lambda *args: "")
		catalog = lisp.call("il-catalog-read", str(FIXTURES / "catalog.sample.json"))
		style = to_python_json(lisp.call("il-new-linear-style", catalog))
		self.assertEqual(answers, [])
		self.assertEqual(style["label"], "ILL-RA01-SW 2700K 350lm White")
		self.assertEqual(style["family"], "Linear Fixture")
		self.assertEqual(style["selections"]["lens_appearance_code"], "White")
		self.assertEqual(style["selections"]["delivered_output_value"], 350)
		self.assertEqual(style["selections"]["finish_code"], "BK")
		self.assertEqual(style["selections"]["mounting_method_code"], "Surface")
		self.assertEqual(style["segments"][0]["start_feed_direction"], "End")


class KitStyles(unittest.TestCase):
	"""Extrusion kit + tape styles from the catalog's kit choices (CAD catalog plan WP3)."""

	@classmethod
	def setUpClass(cls):
		cls.lisp = interpreter()
		cls.catalog = cls.lisp.call("il-catalog-read", str(FIXTURES / "catalog.sample.json"))

	def template(self, code="KIT-AZ01"):
		return self.lisp.call("il-cat-template", self.catalog, "Extrusion Kit", code)

	def values(self, entries):
		return [to_python_json(entry)["value"] for entry in entries or []]

	def test_kit_choices_and_entries(self):
		template = self.template()
		self.assertEqual(self.values(self.lisp.call("il-kit-choices", template, "finishes")), ["Anodized Silver", "Black"])
		self.assertEqual(self.values(self.lisp.call("il-kit-choices", template, "mountings")), ["Drywall Mud-In", "Mounting Clip"])
		finish = self.lisp.call("il-kit-entry", template, "finishes", "Black")
		self.assertEqual(to_python_json(self.lisp.call("il-kit-finish-entry", finish))["label"], "Black  [CH-AZ01-BK]")
		drywall = self.lisp.call("il-kit-entry", template, "mountings", "Drywall Mud-In")
		self.assertEqual(to_python_json(self.lisp.call("il-kit-mounting-entry", drywall))["label"], "Drywall Mud-In (no accessory)")
		self.assertIsNone(self.lisp.call("il-kit-entry", template, "finishes", "White"))
		self.assertIsNone(self.lisp.call("il-kit-choices", self.template("KIT-NO01"), "finishes"))

	def test_kit_tapes_are_the_compatible_list_else_every_led_and_cob_template(self):
		codes = lambda items: [to_python_json(item)["code"] for item in items or []]  # noqa: E731
		self.assertEqual(codes(self.lisp.call("il-kit-tapes", self.catalog, self.template())), ["led-hd-sw", "cob-fc-sw"])
		unverified = from_python_json({**to_python_json(self.template()), "kit": {"tapes_verified": False}})
		self.assertEqual(codes(self.lisp.call("il-kit-tapes", self.catalog, unverified)), ["cob-fc-sw", "led-hd-sw"])

	def test_tape_status_and_gone_options(self):
		template = self.template()
		status = lambda family, code: self.lisp.call(  # noqa: E731
			"il-kit-tape-status", template, from_python_json({"family": family, "template": code})
		)
		self.assertEqual(status("LED Tape", "led-hd-sw"), "listed")
		self.assertEqual(status("LED Neon", "non-pnc-sw"), "not_listed")
		self.assertIsNone(self.lisp.call("il-kit-tape-status", self.template("KIT-NO01"), from_python_json({})))
		gone = self.lisp.call(
			"il-kit-gone", template, from_python_json({"finish": "White", "lens_appearance": "White", "mounting_method": "Magnet Mount"})
		)
		self.assertEqual(gone, ["finish White", "mounting Magnet Mount"])
		self.assertIsNone(self.lisp.call("il-kit-gone", template, from_python_json({"finish": "Black"})))

	def test_a_kit_style_imports_as_a_kit_and_its_tape(self):
		template = self.template()
		choices = to_alist({"finish": "Black", "lens_appearance": "White", "mounting_method": "Mounting Clip"})
		tape = from_python_json(
			{"family": "LED Tape", "template": "led-hd-sw", "selections": {"environment_rating": "Dry", "cct": "2700K", "output_level": "300 lm/ft"}}
		)
		name = self.lisp.call("il-kit-style-name", template, choices, tape)
		self.assertEqual(name, "KIT-AZ01 Black White + led-hd-sw 2700K 300 lm/ft")
		style = to_python_json(self.lisp.call("il-kit-style", template, choices, tape, "Cove kit"))
		self.assertEqual(
			style,
			{
				"id": "kit:Cove kit",
				"label": "Cove kit",
				"family": "Extrusion Kit",
				"template": "KIT-AZ01",
				"selections": {"finish": "Black", "lens_appearance": "White", "mounting_method": "Mounting Clip"},
				"tape": {
					"family": "LED Tape",
					"template": "led-hd-sw",
					"selections": {"environment_rating": "Dry", "cct": "2700K", "output_level": "300 lm/ft"},
				},
			},
		)
		run = {
			"id": "K1-01",
			"handle": "1F0",
			"fixture_type": "K1",
			"style": style,
			"segments": [{"path_length_in": 240.0, "end_type": "ENDCAP"}],
		}
		with load_service(ROOT + ".portal.drawing_import") as (module, _frappe):
			parts = dict(module.requests_for(run))
		self.assertEqual(parts["kit"]["selections"], {"kit_template": "KIT-AZ01", **style["selections"]})
		self.assertEqual(parts["tape"]["template"], "led-hd-sw")
		self.assertEqual(parts["tape"]["segments"][0]["tape_length_value"], 240.0)

	def test_the_profile_is_the_chosen_finish(self):
		style = from_python_json({"family": "Extrusion Kit", "template": "KIT-AZ01", "selections": {"finish": "Black"}})
		self.assertEqual(to_python_json(self.lisp.call("il-style-profile", self.catalog, style))["code"], "CH-AZ01-BK")
		style = from_python_json({"family": "Extrusion Kit", "template": "KIT-AZ01", "selections": {}})
		self.assertEqual(to_python_json(self.lisp.call("il-style-profile", self.catalog, style))["code"], "CH-AZ01-SV")

	def test_kits_per_run(self):
		style = from_python_json({"family": "Extrusion Kit", "template": "KIT-AZ01"})
		self.assertEqual(self.lisp.call("il-style-kits", self.catalog, style, 240.0), 4)
		self.assertEqual(self.lisp.call("il-kits-text", 4), ", 4 kits")
		self.assertEqual(self.lisp.call("il-kits-text", 1), ", 1 kit")
		self.assertEqual(self.lisp.call("il-kits-text", None), "")
		tape = from_python_json({"family": "LED Tape", "template": "led-hd-sw"})
		self.assertIsNone(self.lisp.call("il-style-kits", self.catalog, tape, 240.0))


class ToolkitDrawing(unittest.TestCase):
	"""The joined toolkit on a fake drawing, with settings and styles in a store and queued prompt answers."""

	def setUp(self):
		self.lisp = mini_lisp.Interpreter()
		self.drawing = FakeDrawing(self.lisp)
		self.lisp.run(
			package_bundle.joined_lisp().replace(
				'(princ (strcat "\\nilLumenate CAD toolkit " *il-version* " loaded. Type ILHELP."))', ""
			)
		)
		self.store = {
			"SETTINGS": json.dumps({"symbol_scale": 48}),
			"STYLES": json.dumps([{"id": "preset:P1", "label": "HD 27K", "family": "LED Tape", "template": "led-hd-sw", "selections": {}}]),
		}
		self.answers = {"getkword": [], "il-choose": [], "getstring": []}
		for name, function in {
			"il-fetch": lambda key: self.store.get(key),
			"il-store": lambda key, text: self.store.__setitem__(key, text) or text,
			"command": lambda *a: None,
			"setvar": lambda *a: None,
			"initget": lambda *a: None,
			"getenv": lambda *a: None,
			"getkword": lambda *a: self.next("getkword"),
			"il-choose": lambda *a: self.next("il-choose"),
			"getstring": lambda *a: self.next("getstring") or "",
		}.items():
			self.lisp.set(name, function)

	def next(self, prompt):
		return self.answers[prompt].pop(0) if self.answers[prompt] else None

	def views(self, **settings):
		self.store["SETTINGS"] = json.dumps({"symbol_scale": 48, **settings})
		self.lisp.set("*il-json-cache*", None)  # a new command reads the settings again

	def settings(self):
		return json.loads(self.store["SETTINGS"])

	def make_run(self, handle="1A", run_id="L1-01", fixture_type="L1", **extra):
		return self.drawing.polyline(
			handle,
			[(0, 0), (96, 0)],
			{"kind": "RUN", "id": run_id, "type": fixture_type, "style": "preset:P1", "part_number": "TAPE-1", **extra},
			closed=False,
		)


class TagViews(ToolkitDrawing):
	"""ILTAGS (0.11.0): what each plan tag shows, through the toolkit's tag code on the fake drawing."""

	def tag_of(self, owner):
		d = self.drawing
		tags = [e for e in d.order if d.value(e, 0) == "INSERT" and d.value(e, 2) == "IL-RUNTAG" and d.xdata.get(e, {}).get("owner") == owner.handle]
		return tags[0] if tags else None

	def lines(self, tag):
		d = self.drawing
		return {name: (d.value(d.attribute(tag, name), 1), d.value(d.attribute(tag, name), 70)) for name in ("TAG", "STYLE", "LENGTH", "PART")}

	def test_standard_tags_are_unchanged(self):
		owner = self.make_run()
		self.lisp.call("il-tag-run", owner)
		lines = self.lines(self.tag_of(owner))
		self.assertEqual(lines["TAG"], ("L1-01", 0))
		self.assertEqual(lines["STYLE"], ("HD 27K", 0))
		self.assertEqual(lines["PART"], ("TAPE-1", 1), "the part number stays a hidden attribute")

	def test_a_type_only_default_and_a_type_rule_and_an_override_win_in_order(self):
		first, second = self.make_run(), self.make_run("1B", "L2-01", "L2")
		third = self.make_run("1C", "L1-02", "L1", tags="full")
		self.views(tag_views={"RUN": "type"}, tag_types={"L2": "type,length"})
		for owner in (first, second, third):
			self.lisp.call("il-tag-run", owner)
		self.assertEqual(self.lines(self.tag_of(first)), {"TAG": ("L1", 0), "STYLE": ("", 1), "LENGTH": ("", 1), "PART": ("", 1)})
		lines = self.lines(self.tag_of(second))
		self.assertEqual((lines["TAG"][0], lines["STYLE"][1], lines["LENGTH"]), ("L2", 0, ("", 1)))
		self.assertTrue(lines["STYLE"][0].endswith(" in"), lines["STYLE"])
		full = self.lines(self.tag_of(third))
		self.assertEqual((full["TAG"], full["STYLE"], full["PART"]), (("L1-02  L1", 0), ("HD 27K", 0), ("TAPE-1", 0)))

	def test_none_leaves_the_run_tag_out_but_keeps_the_run(self):
		owner = self.make_run(tags="none")
		self.lisp.call("il-tag-run", owner)
		self.assertIsNone(self.tag_of(owner))
		self.assertIn(owner, self.drawing.order)

	def test_a_wire_tag_switches_views_in_place_and_back(self):
		d = self.drawing
		wire = d.polyline("2A", [(0, 0), (120, 0)], {"kind": "WIRE", "id": "W-01", "self": "2A"}, closed=False)
		self.lisp.call("il-tag-wire", wire)
		tag = next(e for e in d.order if d.value(e, 2) == "IL-WIRETAG")
		self.views(tag_views={"WIRE": "length"})
		self.lisp.call("il-tag-wire", wire)
		self.assertEqual((d.value(d.attribute(tag, "TAG"), 1), d.value(d.attribute(tag, "LENGTH"), 70)), ("10'", 1))
		self.views()
		self.lisp.call("il-tag-wire", wire)
		self.assertEqual([d.value(d.attribute(tag, name), 1) for name in ("TAG", "LENGTH")], ["W-01", "10'"])
		self.assertEqual(d.value(d.attribute(tag, "LENGTH"), 70), 0, "Standard shows the length again")
		self.views(tag_views={"WIRE": "none"})
		self.lisp.call("il-tag-wire", wire)
		self.assertNotIn(tag, d.order)

	def test_iltags_defaults_types_select_and_clear(self):
		first, second = self.make_run(), self.make_run("1B", "L2-01", "L2")
		# Defaults: runs show Type only.
		self.answers.update(getkword=["Defaults"], **{"il-choose": ["Runs", "Type only"]})
		self.lisp.call("c:ILTAGS")
		self.assertEqual(self.settings()["tag_views"], {"RUN": "type"})
		self.assertEqual(self.lines(self.tag_of(first))["TAG"], ("L1", 0))
		# Types: L2 shows Full; then L2 back to the drawing default.
		self.answers.update(getkword=["Types"], getstring=["l2"], **{"il-choose": ["Full"]})
		self.lisp.call("c:ILTAGS")
		self.assertEqual(self.settings()["tag_types"], {"L2": "full"})
		self.assertEqual(self.lines(self.tag_of(second))["TAG"], ("L2-01  L2", 0))
		self.answers.update(getkword=["Types"], getstring=["L2"], **{"il-choose": ["Drawing default"]})
		self.lisp.call("c:ILTAGS")
		self.assertEqual(self.settings()["tag_types"], {})
		self.assertEqual(self.lines(self.tag_of(second))["TAG"], ("L2", 0))
		# Select: the first run (picked by its tag) gets a custom view; Clear puts it back.
		self.drawing.selection = [self.tag_of(first)]
		self.answers.update(getkword=["Select"], **{"il-choose": ["Custom", "Style", "Done"]})
		self.lisp.call("c:ILTAGS")
		self.assertEqual(self.drawing.xdata[first]["tags"], "style")
		self.assertEqual(self.lines(self.tag_of(first))["TAG"], ("HD 27K", 0))
		self.drawing.selection = [first]
		self.answers.update(getkword=["Clear"])
		self.lisp.call("c:ILTAGS")
		self.assertEqual(self.drawing.xdata[first].get("tags", ""), "")
		self.assertEqual(self.lines(self.tag_of(first))["TAG"], ("L1", 0))
		self.assertEqual(self.answers, {"getkword": [], "il-choose": [], "getstring": []})

	def test_iltags_list(self):
		self.make_run(tags="type")
		self.views(tag_views={"CABINET": "none"}, tag_types={"L1": "type,length"})
		printed = []
		self.lisp.set("princ", lambda text=None: printed.append(text) or text)
		self.lisp.call("c:ILTAGS")
		text = "".join(str(item) for item in printed if item)
		self.assertIn("Runs: Standard", text)
		self.assertIn("Cabinets: None", text)
		self.assertIn("Type L1: Type and length", text)
		self.assertIn("1 objects with their own view", text)


class GroupSplit(ToolkitDrawing):
	"""ILGROUP (0.11.0): a group holds at most 12 runs; bigger selections and groups split evenly."""

	def sizes(self, weights, limit=12):
		return plain(self.lisp.call("il-split-sizes", lst(weights), limit))

	def test_even_sizes(self):
		self.assertEqual(self.sizes([1] * 12), [12])
		self.assertEqual(self.sizes([1] * 13), [7, 6])
		self.assertEqual(self.sizes([1] * 16), [8, 8])
		self.assertEqual(self.sizes([1] * 26), [9, 9, 8])
		self.assertEqual(self.sizes([4, 4, 4, 4]), [2, 2], "stacked copies count, and a run is never cut")
		self.assertEqual(self.sizes([12, 1, 1]), [1, 2])
		self.assertEqual(self.sizes([5, 5, 5]), [1, 2])
		self.assertIsNone(self.sizes([13]))
		self.assertEqual(plain(self.lisp.call("il-cut", lst([1, 2, 3, 4, 5]), lst([2, 3]))), [[1, 2], [3, 4, 5]])

	def test_run_ids_in_natural_order(self):
		self.assertTrue(self.lisp.call("il-id-less", "N2-9", "N2-10"))
		self.assertFalse(self.lisp.call("il-id-less", "N2-10", "N2-9"))
		self.assertTrue(self.lisp.call("il-id-less", "A-10", "B-2"))

	def runs(self, first, last, prefix="N2-"):
		return [
			self.make_run(f"{index:X}0", f"{prefix}{index}", "N2") for index in range(first, last + 1)
		]

	def groups(self):
		d = self.drawing
		return {
			d.xdata[e]["id"]: d.xdata[e]["runs"].split(",")
			for e in d.order
			if d.xdata.get(e, {}).get("kind") == "GROUP"
		}

	def test_split_divides_every_group_over_12_runs(self):
		self.runs(11, 26)
		self.runs(30, 33)
		big = ",".join(f"N2-{n}" for n in range(11, 27))
		self.drawing.insert(
			"7F0", "IL-GROUPTAG", (0.0, 0.0, 0.0), 48.0,
			{"kind": "GROUP", "id": "G-01", "type": "N2", "runs": big, "include": "1", "allocation": "grouped", "self": "7F0"},
			[("TAG", "G-01", (0.0, 0.0, 0.0), 4.5), ("RUNS", "", (0.0, -6.0, 0.0), 4.5), ("PART", "", (0.0, -12.0, 0.0), 4.5)],
		)
		self.drawing.insert(
			"7F1", "IL-GROUPTAG", (0.0, 50.0, 0.0), 48.0,
			{"kind": "GROUP", "id": "G-05", "type": "N2", "runs": "N2-30,N2-31,N2-32,N2-33", "include": "0", "allocation": "per_run", "self": "7F1"},
			[("TAG", "G-05", (0.0, 50.0, 0.0), 4.5), ("RUNS", "", (0.0, 44.0, 0.0), 4.5), ("PART", "", (0.0, 38.0, 0.0), 4.5)],
		)
		self.answers.update(getkword=["Split", "Yes"])
		self.lisp.call("c:ILGROUP")
		groups = self.groups()
		self.assertEqual(groups["G-01"], [f"N2-{n}" for n in range(11, 19)])
		self.assertEqual(groups["G-02"], [f"N2-{n}" for n in range(19, 27)])
		self.assertEqual(groups["G-05"], ["N2-30", "N2-31", "N2-32", "N2-33"], "a group that fits is left alone")
		new = next(e for e in self.drawing.order if self.drawing.xdata.get(e, {}).get("id") == "G-02")
		self.assertEqual(
			{key: self.drawing.xdata[new][key] for key in ("type", "include", "allocation")},
			{"type": "N2", "include": "1", "allocation": "grouped"},
		)
		self.assertEqual(self.answers["getkword"], [])
		# Nothing over the limit now: Split says so and changes nothing.
		self.answers.update(getkword=["Split"])
		self.lisp.call("c:ILGROUP")
		self.assertEqual(self.groups(), groups)

	def test_new_with_more_than_12_runs_makes_even_groups(self):
		self.drawing.selection = self.runs(11, 36)
		self.lisp.set("getpoint", lambda *a: lst([0.0, -100.0, 0.0]))
		# New, then Yes to the split, the tag id and Type (Enter), supplies Yes, Shared.
		self.answers.update(getkword=["New", "Yes", "Yes", "Shared"], getstring=["", ""])
		self.lisp.call("c:ILGROUP")
		groups = self.groups()
		self.assertEqual(sorted(groups), ["G-01", "G-02", "G-03"])
		self.assertEqual([len(groups[g]) for g in ("G-01", "G-02", "G-03")], [9, 9, 8])
		self.assertEqual(groups["G-01"][:2], ["N2-11", "N2-12"])
		self.assertEqual(groups["G-03"][-1], "N2-36")
		# No keeps the runs as they were.
		self.answers.update(getkword=["New", "No"])
		self.drawing.selection = self.runs(40, 53, "N3-")
		self.lisp.call("c:ILGROUP")
		self.assertEqual(sorted(self.groups()), ["G-01", "G-02", "G-03"])


class TagIds(ToolkitDrawing):
	"""Typed cabinet, PSU, control and group tags (0.13.2): cleaned to a valid CAD id when typed, and
	repaired by ILUPDATE in drawings older toolkits made, with every reference following."""

	def setUp(self):
		super().setUp()
		self.printed = []
		self.lisp.set("princ", lambda text=None: self.printed.append(text) or text)

	def said(self):
		return "".join(str(item) for item in self.printed if item)

	def ask(self, kind, typed, prefix):
		self.printed.clear()
		self.answers["getstring"] = [typed]
		return self.lisp.call("il-ask-id", kind, "Tag", prefix)

	def entity(self, kind):
		d = self.drawing
		return [e for e in d.order if d.xdata.get(e, {}).get("kind") == kind]

	def test_a_typed_tag_becomes_a_valid_id_and_says_so(self):
		from illumenate_lighting.illumenate_lighting.system_design import ilq_schema

		self.assertEqual(self.ask("CABINET", "CAB 1", "CAB-"), "CAB-1")
		self.assertIn("CAB 1 is CAB-1.", self.said())
		self.assertEqual(self.ask("GROUP", "  Joe's  G#2 ", "G-"), "Joes--G-2")
		self.assertEqual(self.ask("CONTROL", "CTL_2.a", "CTL-"), "CTL_2.a")
		self.assertEqual(self.said(), "", "a valid tag is taken as typed, without a word")
		self.assertEqual(self.ask("CONTROL", "", "CTL-"), "CTL-01", "Enter takes the next free tag")
		self.assertEqual(self.ask("CONTROL", "!!!", "DEC-"), "DEC-01")
		self.assertIn("!!! has no letters or digits for a tag; using DEC-01.", self.said())
		self.drawing.insert("50", "IL-PSUTAG", (0.0, 0.0, 0.0), 48.0, {"kind": "PSU", "id": "PS-1"})
		self.assertEqual(self.ask("PSU", "PS 1", "PS-"), "PS-01", "the cleaned tag is still checked for a clash")
		self.assertIn("PS-1 is taken; using PS-01.", self.said())
		for typed in ("CAB 1", "  Joe's  G#2 ", "A" * 50, "-lead"):
			with self.subTest(typed):
				cleaned = self.lisp.call("il-id-clean", typed.strip())
				self.assertEqual(cleaned, ilq_schema.clean_id(typed.strip()))
				self.assertRegex(cleaned, ilq_schema.CAD_ID)

	def test_ilpsu_and_ilgroup_take_a_typed_tag_as_a_valid_id(self):
		self.lisp.set("getpoint", lambda *a: lst([0.0, -100.0, 0.0]))
		self.answers.update(getstring=["PS 1"], **{"il-choose": ["Choose in the System Designer"]})
		self.lisp.call("c:ILPSU")
		psu = self.entity("PSU")[0]
		self.assertEqual(self.drawing.xdata[psu]["id"], "PS-1")
		self.assertEqual(self.drawing.value(self.drawing.attribute(psu, "TAG"), 1), "PS-1")
		self.drawing.selection = [self.make_run(), self.make_run("1B", "L1-02")]
		self.answers.update(getkword=["New", "Yes", "Shared"], getstring=["G 1", ""])
		self.lisp.call("c:ILGROUP")
		group = self.entity("GROUP")[0]
		self.assertEqual(self.drawing.xdata[group]["id"], "G-1")
		self.assertEqual(self.drawing.value(self.drawing.attribute(group, "TAG"), 1), "G-1")

	def old_drawing(self):
		"""A drawing from a toolkit before 0.13.2: typed tags with spaces and an apostrophe, referenced
		everywhere a cabinet, PSU, control or group id can be."""
		d = self.drawing
		outline = d.polyline(
			"C0", [(0, 0), (24, 0), (24, 18), (0, 18)], {"kind": "CABINET", "id": "CAB 1", "rating": "Dry", "access": "", "self": "C0"}
		)
		block = d.insert(
			"C1", "IL-CABINET", (200.0, 0.0, 0.0), 48.0, {"kind": "CABINET", "id": "Joe's cab", "rating": "Damp", "self": "C1"},
			[("TAG", "Joe's cab", (200.0, 18.0, 0.0), 6.0)],
		)
		run = self.make_run(cabinet="CAB 1")
		self.make_run("1B", "L1-02")
		taken = d.insert("50", "IL-PSUTAG", (0.0, 50.0, 0.0), 48.0, {"kind": "PSU", "id": "PS-1", "self": "50"}, [("TAG", "PS-1", (0.0, 50.0, 0.0), 4.5)])
		psu = d.insert(
			"51", "IL-PSUTAG", (6.0, 9.0, 0.0), 48.0, {"kind": "PSU", "id": "PS 1", "cabinet": "CAB 1", "runs": "L1-01", "self": "51"},
			[("TAG", "PS 1", (6.0, 9.0, 0.0), 4.5)],
		)
		control = d.insert(
			"60", "IL-CONTROLLER", (12.0, 9.0, 0.0), 19.2,
			{"kind": "CONTROL", "id": "CTL 1", "item_code": "DMXC-TW-BK-WALL", "cabinet": "CAB 1", "start": "auto", "self": "60"},
			[("TAG", "CTL 1", (12.0, 9.0, 0.0), 4.5)],
		)
		decoder = d.insert(
			"61", "IL-DECODER", (18.0, 9.0, 0.0), 19.2,
			{"kind": "CONTROL", "id": "DEC 1", "item_code": "DMXD-PWM-5C-SF", "cabinet": "Joe's cab", "universe": "1", "start": "auto",
			 "control_from": "CTL 1", "self": "61"},
			[("TAG", "DEC 1", (18.0, 9.0, 0.0), 4.5)],
		)
		group = d.insert(
			"70", "IL-GROUPTAG", (0.0, -20.0, 0.0), 48.0,
			{"kind": "GROUP", "id": "G 1", "type": "L1", "runs": "L1-02", "include": "1", "allocation": "grouped", "self": "70"},
			[("TAG", "G 1", (0.0, -20.0, 0.0), 4.5), ("RUNS", "", (0.0, -26.0, 0.0), 4.5), ("PART", "", (0.0, -32.0, 0.0), 4.5)],
		)
		lv = d.polyline("80", [(6, 9), (0, -20)], {"kind": "WIRE", "id": "W-01", "from": "PS 1", "to": "G 1", "wire": "lv", "self": "80"}, closed=False)
		data = d.polyline("81", [(12, 9), (18, 9)], {"kind": "WIRE", "id": "W-02", "from": "CTL 1", "to": "DEC 1", "wire": "data", "self": "81"}, closed=False)
		self.store["ZONES"] = json.dumps([{"id": "ZN-1", "name": "Cove", "method": "DMX512", "control": "DEC 1", "port": "1", "runs": ["L1-01"]}])
		self.store["OVERRIDES"] = json.dumps([{"code": "PSU_NOT_IN_CABINET", "ref": "Joe's cab", "note": "Fed from the panel"}])
		return locals()

	def package(self):
		self.lisp.set("getvar", lambda name: "job.dwg" if name == "DWGNAME" else None)
		model = alist(self.lisp.call("il-model"))
		model["drawing"] = to_alist({**alist(model["drawing"]), "hash": "sha256:" + "c" * 64, "rev": 1})
		model = to_alist(model)
		catalog = self.lisp.call("il-catalog-read", str(FIXTURES / "catalog.sample.json"))
		issues = self.lisp.call("il-check", model, catalog, "2026-12-16")
		return to_python_json(self.lisp.call("il-package", model, catalog, issues, "AutoCAD 2025"))

	def test_ilupdate_repairs_typed_tags_and_every_reference(self):
		d = self.drawing
		old = self.old_drawing()
		before = self.package()
		self.lisp.call("il-update-all", mini_lisp.T)
		xdata = {name: d.xdata[old[name]] for name in ("outline", "block", "run", "psu", "control", "decoder", "group", "lv", "data")}
		self.assertEqual(
			{name: x["id"] for name, x in xdata.items() if name not in ("run", "lv", "data")},
			{"outline": "CAB-1", "block": "Joes-cab", "psu": "PS-1-2", "control": "CTL-1", "decoder": "DEC-1", "group": "G-1"},
		)
		self.assertEqual(d.xdata[old["taken"]]["id"], "PS-1", "a valid id is left alone; the new one steps round it")
		self.assertEqual((xdata["run"]["cabinet"], xdata["psu"]["cabinet"], xdata["control"]["cabinet"]), ("CAB-1", "CAB-1", "CAB-1"))
		self.assertEqual((xdata["decoder"]["cabinet"], xdata["decoder"]["control_from"]), ("Joes-cab", "CTL-1"))
		self.assertEqual((xdata["lv"]["from"], xdata["lv"]["to"], xdata["data"]["from"], xdata["data"]["to"]), ("PS-1-2", "G-1", "CTL-1", "DEC-1"))
		self.assertEqual(json.loads(self.store["ZONES"])[0]["control"], "DEC-1")
		self.assertEqual(json.loads(self.store["OVERRIDES"])[0]["ref"], "Joes-cab")
		for name, tag in (("block", "Joes-cab"), ("psu", "PS-1-2"), ("control", "CTL-1"), ("decoder", "DEC-1"), ("group", "G-1")):
			self.assertEqual(d.value(d.attribute(old[name], "TAG"), 1), tag, name)
		label = next(e for e in d.order if d.value(e, 2) == "IL-CABTAG" and d.xdata[e].get("owner") == "C0")
		self.assertEqual(d.value(d.attribute(label, "TAG"), 1), "CAB-1")
		self.assertIn("Cabinet CAB 1 is now CAB-1.", self.said())
		self.assertIn("PSU PS 1 is now PS-1-2.", self.said())
		# The package validates, and the portal gives a package from the old drawing the same ids.
		package = self.package()
		with load_service(ROOT + ".system_design.ilq_schema") as (module, _frappe):
			self.assertEqual(module.validate_package(package), [])
			self.assertNotEqual(module.validate_package(json.loads(json.dumps(before))), [])
			repaired = module.parse_package(json.dumps(before))
		for section in ("cabinets", "psus", "controls", "groups", "wire_paths", "zones"):
			self.assertEqual(repaired[section], module.with_defaults(package)[section], section)
		self.assertEqual(repaired["check"]["overrides"], package["check"]["overrides"])
		# A second pass has nothing left to do.
		snapshot = {e: dict(d.xdata[e]) for e in d.order}
		self.assertEqual(self.lisp.call("il-repair-tag-ids", None), 0)
		self.assertEqual(snapshot, {e: dict(d.xdata[e]) for e in d.order})


class TemplateDetails(unittest.TestCase):
	"""What the toolkit does with the catalog's template details (CAD catalog plan WP6)."""

	@classmethod
	def setUpClass(cls):
		cls.lisp = interpreter()
		cls.catalog = cls.lisp.call("il-catalog-read", str(FIXTURES / "catalog.sample.json"))

	def tape(self, template="led-hd-sw", family="LED Tape"):
		return from_python_json({"family": family, "template": template, "selections": {}})

	def test_summary_and_templates_changed_since_the_last_catalog(self):
		self.assertEqual(
			self.lisp.call("il-catalog-summary", self.catalog),
			"3 tape and neon templates, 1 linear templates, 2 extrusion kits (1 ready to configure), 1 run styles",
		)
		self.assertEqual(self.lisp.call("il-catalog-updated", self.catalog, "2026-11-01 08:00:00"), ["led-hd-sw", "ILL-RA01-SW", "KIT-AZ01"])
		self.assertEqual(self.lisp.call("il-catalog-updated", self.catalog, "2026-11-25"), None)
		self.assertIsNone(self.lisp.call("il-catalog-updated", self.catalog, ""))
		self.assertEqual(self.lisp.call("il-first-n", ["a", "b", "c"], 2), ["a", "b"])

	def test_feed_lengths_come_from_the_style_or_its_kit_tape(self):
		feet = lambda style: [to_python_json(entry)["ft"] for entry in self.lisp.call("il-style-feed-lengths", self.catalog, style) or []]  # noqa: E731
		self.assertEqual(feet(self.tape()), [2.0, 10.0])
		kit = from_python_json({"family": "Extrusion Kit", "template": "KIT-AZ01", "tape": {"family": "LED Tape", "template": "led-hd-sw"}})
		self.assertEqual(feet(kit), [2.0, 10.0])
		linear = from_python_json({"family": "Linear Fixture", "template": "ILL-RA01-SW"})
		self.assertEqual(feet(linear), [], "a lead with no length in feet is not offered")
		custom = from_python_json({"family": "Custom", "template": "COVE", "custom": {}})
		self.assertEqual(feet(custom), [])

	def test_drivers_the_style_lists_come_first(self):
		catalog = to_python_json(self.catalog)
		catalog["drivers"] = [{"code": "PS-OTHER"}, {"code": "PS-24V-60W"}, {"code": "PS-X"}, {"code": "PS-24V-96W"}]
		catalog = from_python_json(catalog)
		codes = lambda style: [to_python_json(d)["code"] for d in self.lisp.call("il-drivers-for-style", catalog, style)]  # noqa: E731
		self.assertEqual(codes(self.tape()), ["PS-24V-60W", "PS-24V-96W", "PS-OTHER", "PS-X"])
		self.assertEqual(codes(None), ["PS-OTHER", "PS-24V-60W", "PS-X", "PS-24V-96W"])

	def test_spec_sheet_rows_list_each_template_once(self):
		styles = [
			self.tape(),
			from_python_json({"family": "Extrusion Kit", "template": "KIT-AZ01", "tape": {"family": "LED Tape", "template": "led-hd-sw"}}),
			self.tape("non-pnc-sw", "LED Neon"),
		]
		self.assertEqual(
			self.lisp.call("il-spec-sheet-rows", self.catalog, styles),
			[
				["TEMPLATE", "SPEC SHEET"],
				["led-hd-sw", "https://example.test/spec-sheets/led-hd-sw.pdf"],
				["KIT-AZ01", "https://example.test/spec-sheets/kit-az01.pdf"],
			],
		)
		self.assertIsNone(self.lisp.call("il-spec-sheet-rows", self.catalog, [self.tape("non-pnc-sw", "LED Neon")]))


class SavedStyles(unittest.TestCase):
	"""A drawn style the import saved as a preset: ILRECEIPT marks it, and the package names the preset."""

	@classmethod
	def setUpClass(cls):
		cls.lisp = interpreter()

	def test_receipt_styles_by_run_and_the_marked_style(self):
		receipt = from_python_json(
			{
				"schema": "ilq-receipt/1",
				"styles": [{"runs": ["K1-01", "K1-02"], "preset": "PRE-9", "label": "Cove kit", "cad_code": "COVE", "scope": "company"}],
			}
		)
		pairs = self.lisp.call("il-receipt-styles", receipt)
		self.assertEqual([pair.car if hasattr(pair, "car") else pair[0] for pair in pairs], ["K1-01", "K1-02"])
		self.assertIsNone(self.lisp.call("il-receipt-styles", from_python_json({"schema": "other", "styles": []})))
		style = from_python_json({"id": "kit:KIT-AZ01 Black", "label": "KIT-AZ01 Black", "family": "Extrusion Kit", "template": "KIT-AZ01", "selections": {}})
		entry = from_python_json({"preset": "PRE-9", "label": "Cove kit", "cad_code": "COVE"})
		marked = to_python_json(self.lisp.call("il-style-with-preset", style, entry))
		self.assertEqual((marked["id"], marked["preset_name"], marked["label"], marked["code"]), ("kit:KIT-AZ01 Black", "PRE-9", "Cove kit", "COVE"))
		written = to_python_json(self.lisp.call("il-package-style", self.lisp.call("il-style-with-preset", style, entry)))
		self.assertEqual(written["preset"], "Cove kit")
		self.assertNotIn("preset", to_python_json(self.lisp.call("il-package-style", style)))


class KitStyleCommand(unittest.TestCase):
	"""ILSTYLE's extrusion kit flow, run through the toolkit's own prompts with scripted answers."""

	def setUp(self):
		self.lisp = mini_lisp.Interpreter()
		self.lisp.run(
			package_bundle.joined_lisp().replace(
				'(princ (strcat "\\nilLumenate CAD toolkit " *il-version* " loaded. Type ILHELP."))', ""
			)
		)
		self.lisp.set("initget", lambda *args: None)
		self.lisp.set("il-styles", lambda: None)
		self.catalog = self.lisp.call("il-catalog-read", str(FIXTURES / "catalog.sample.json"))

	def run_flow(self, answers, typed=""):
		answers = list(answers)
		self.lisp.set("getint", lambda prompt: answers.pop(0))
		self.lisp.set("getstring", lambda *args: typed)
		style = to_python_json(self.lisp.call("il-new-kit-style", self.catalog))
		self.assertEqual(answers, [])
		return style

	def test_defaults_build_the_kit_with_its_default_tape(self):
		# Kit template (KIT-AZ01: the only one with choices), finish default, lens (one: no prompt), mounting
		# default, tape source (compatible template), tape template 1 (led-hd-sw, the default), then its
		# options: environment, CCT, output, feed type and direction defaults; default name.
		style = self.run_flow([None] * 10)
		self.assertEqual(style["template"], "KIT-AZ01")
		self.assertEqual(style["selections"], {"finish": "Black", "lens_appearance": "White", "mounting_method": "Mounting Clip"})
		self.assertEqual(style["tape"]["template"], "led-hd-sw")
		self.assertEqual(style["tape"]["selections"]["cct"], "3000K")
		self.assertEqual(style["label"], "KIT-AZ01 Black White + led-hd-sw 3000K 300 lm/ft")
		self.assertEqual(style["id"], "kit:" + style["label"])

	def test_choices_and_a_typed_name(self):
		# Template, finish 1 (Anodized Silver), mounting 1 (Drywall), tape source, tape 2 (cob-fc-sw: no options).
		style = self.run_flow([None, 1, 1, None, 2], typed="Shelf kit")
		self.assertEqual(style["selections"]["finish"], "Anodized Silver")
		self.assertEqual(style["selections"]["mounting_method"], "Drywall Mud-In")
		self.assertEqual((style["tape"]["family"], style["tape"]["template"]), ("COB Tape", "cob-fc-sw"))
		self.assertEqual(style["label"], "Shelf kit")

	def old_kit(self, **values):
		return from_python_json(
			{
				"id": "kit:Cove kit",
				"label": "Cove kit",
				"family": "Extrusion Kit",
				"template": "KIT-AZ01",
				"selections": {"finish": "Anodized Silver", "lens_appearance": "White", "mounting_method": "Drywall Mud-In"},
				"tape": {"family": "LED Tape", "template": "led-hd-sw", "selections": {"cct": "2700K"}},
				"preset_name": "PRE-9",
				**values,
			}
		)

	def edit(self, old, answers, typed=""):
		answers = list(answers)
		self.lisp.set("getint", lambda prompt: answers.pop(0))
		self.lisp.set("getstring", lambda *args: typed)
		style = to_python_json(self.lisp.call("il-edit-kit-style", self.catalog, old))
		self.assertEqual(answers, [])
		return style

	def test_editing_a_kit_style_keeps_its_id_and_defaults_to_its_choices(self):
		# Finish and mounting default to the style's own (Silver, Drywall), lens has one choice, keep the tape, keep the name.
		style = self.edit(self.old_kit(), [None, None, None])
		self.assertEqual((style["id"], style["label"]), ("kit:Cove kit", "Cove kit"))
		self.assertEqual(style["selections"], {"finish": "Anodized Silver", "lens_appearance": "White", "mounting_method": "Drywall Mud-In"})
		self.assertEqual(style["tape"]["selections"], {"cct": "2700K"})
		self.assertNotIn("preset_name", style, "an edited style is no longer the saved preset")

	def test_editing_changes_the_finish_and_the_tape(self):
		# Finish 2 (Black), mounting default, choose another tape, compatible template, cob-fc-sw (no options), new name.
		style = self.edit(self.old_kit(), [2, None, 2, None, 2], typed="Black cove")
		self.assertEqual(style["selections"]["finish"], "Black")
		self.assertEqual((style["tape"]["template"], style["label"], style["id"]), ("cob-fc-sw", "Black cove", "kit:Cove kit"))

	def test_a_gone_option_falls_back_to_the_kit_default_and_presets_are_not_edited_here(self):
		old = self.old_kit(selections={"finish": "White", "lens_appearance": "White", "mounting_method": "Magnet Mount"})
		style = self.edit(old, [None, None, None])
		self.assertEqual((style["selections"]["finish"], style["selections"]["mounting_method"]), ("Black", "Mounting Clip"))
		self.assertTrue(self.lisp.call("il-kit-editable-p", self.old_kit()))
		self.assertFalse(self.lisp.call("il-kit-editable-p", self.old_kit(id="preset:PRE-9")))
		self.assertFalse(self.lisp.call("il-kit-editable-p", from_python_json({"id": "tape:x", "family": "LED Tape"})))

	def test_a_catalog_without_kit_choices_says_to_download_again(self):
		catalog = to_python_json(self.catalog)
		for kit in catalog["kit_templates"]:
			kit.pop("kit", None)
		catalog.pop("features")
		printed = []
		self.lisp.set("princ", lambda text=None: printed.append(text) or text)
		with self.assertRaises(Exception):
			self.lisp.call("il-new-kit-style", from_python_json(catalog))
		self.assertTrue(any("Download the current catalog" in str(text) for text in printed))


RESTYLE_HD = {
	"id": "tape:led-hd-sw:27",
	"label": "HD 2700K",
	"family": "LED Tape",
	"template": "led-hd-sw",
	"selections": {"environment_rating": "Dry", "cct": "2700K", "output_level": "300 lm/ft"},
}
RESTYLE_COB = {"id": "tape:cob-fc-sw", "label": "COB", "family": "COB Tape", "template": "cob-fc-sw", "selections": {}}
RESTYLE_KIT = {
	"id": "kit:KIT-AZ01+led-hd-sw",
	"label": "Cove kit",
	"family": "Extrusion Kit",
	"template": "KIT-AZ01",
	"selections": {},
	"tape": {"family": "LED Tape", "template": "led-hd-sw", "selections": RESTYLE_HD["selections"]},
}


class RestyleCommand(unittest.TestCase):
	"""ILRESTYLE (0.10.3): runs already drawn take another style and keep their id, feed and schedule line."""

	def setUp(self):
		self.lisp = mini_lisp.Interpreter()
		self.drawing = FakeDrawing(self.lisp)
		self.lisp.run(package_bundle.joined_lisp().replace(LOADED, ""))
		self.store = {
			"SETTINGS": json.dumps({"symbol_scale": 48, "current_style": RESTYLE_COB["id"]}),
			"STYLES": json.dumps([RESTYLE_HD, RESTYLE_COB, RESTYLE_KIT]),
		}
		self.catalog = self.lisp.call("il-catalog-read", str(FIXTURES / "catalog.sample.json"))
		self.stub(
			il_fetch=lambda key: self.store.get(key),
			il_store=lambda key, text: self.store.__setitem__(key, text) or text,
			command=lambda *a: None,
			setvar=lambda *a: None,
			initget=lambda *a: None,
			getenv=lambda *a: None,
			il_catalog=lambda: self.catalog,
			il_require_catalog=lambda: self.catalog,
		)
		self.lisp.set("*il-style*", None)
		d = self.drawing
		self.runs = [
			d.polyline(handle, [(0, y), (48, y)], self.run_xdata(run_id, handle), closed=False)
			for run_id, handle, y in (("L1-01", "A1", 0), ("L1-02", "A2", 100), ("L1-03", "A3", 200))
		]
		self.group = d.insert(
			"G1", "IL-GROUPTAG", (0.0, 300.0, 0.0), 48.0, {"kind": "GROUP", "id": "G-01", "type": "G1", "runs": "L1-02,L1-03", "self": "G1"}
		)
		self.answer()

	def run_xdata(self, run_id, handle):
		return {
			"kind": "RUN",
			"id": run_id,
			"type": "L1",
			"style": RESTYLE_HD["id"],
			"feed": "double-end",
			"start_feed": "Left",
			"lead_in": "36",
			"line_key": f"key-{run_id}",
			"part_number": "IL-HD-27-48",
			"configured_name": "ILL-CFG-0001",
			"config_hash": "abc",
			"server_in": "48",
			"self": handle,
		}

	def stub(self, **functions):
		for name, function in functions.items():
			self.lisp.set(name.replace("_", "-"), function)

	def answer(self, words=(), choices=()):
		words, choices = iter(words), iter(choices)

		def choose(title, items, default):
			value = next(choices, None)
			return value if value is not None else items[default - 1]

		self.stub(getkword=lambda *a: next(words, None), il_choose=choose)

	def restyle(self, runs, words=(), choices=()):
		self.drawing.selection = list(runs)
		self.answer(words, choices)
		self.lisp.call("c:ILRESTYLE")

	def x(self, ename):
		return self.drawing.xdata[ename]

	def test_a_run_takes_the_current_style_and_keeps_its_id_feed_and_line(self):
		run = self.runs[0]
		self.restyle([run])
		x = self.x(run)
		self.assertEqual(x["style"], RESTYLE_COB["id"])
		self.assertEqual(
			(x["id"], x["type"], x["feed"], x["start_feed"], x["lead_in"], x["line_key"]),
			("L1-01", "L1", "double-end", "Left", "36", "key-L1-01"),
		)
		for stale in ("part_number", "configured_name", "config_hash", "server_in"):
			self.assertNotIn(stale, x)
		self.assertEqual(self.drawing.value(run, 8), "E-LITE-TAPE")
		self.assertEqual(self.x(self.runs[1])["style"], RESTYLE_HD["id"], "an unselected run is left alone")

	def test_choose_picks_another_style_and_a_kit_moves_to_the_extrusion_layer(self):
		run = self.runs[0]
		self.restyle([run], words=["Choose"], choices=["Recent style in this drawing", "Cove kit  [Extrusion Kit]"])
		self.assertEqual(self.x(run)["style"], RESTYLE_KIT["id"])
		self.assertEqual(self.drawing.value(run, 8), "E-LITE-EXTR")

	def test_a_grouped_run_brings_its_group_mates_unless_declined(self):
		self.restyle([self.runs[1]])
		self.assertEqual([self.x(r)["style"] for r in self.runs[1:]], [RESTYLE_COB["id"]] * 2)
		self.setUp()
		self.restyle([self.runs[1]], words=["No"])
		self.assertEqual([self.x(r)["style"] for r in self.runs[1:]], [RESTYLE_COB["id"], RESTYLE_HD["id"]])

	def test_a_style_a_group_cannot_hold_leaves_grouped_runs_alone(self):
		self.restyle(self.runs, words=["Choose"], choices=["Recent style in this drawing", "Cove kit  [Extrusion Kit]"])
		self.assertEqual([self.x(r)["style"] for r in self.runs], [RESTYLE_KIT["id"], RESTYLE_HD["id"], RESTYLE_HD["id"]])

	def test_nothing_selected_changes_nothing(self):
		with self.assertRaises(mini_lisp.Exit):
			self.restyle([])
		self.assertEqual([self.x(r)["style"] for r in self.runs], [RESTYLE_HD["id"]] * 3)

	def extrude(self, runs):
		self.drawing.selection = list(runs)
		self.answer()
		self.lisp.call("c:ILEXTR")

	def saved_styles(self):
		return {style["id"]: style for style in json.loads(self.store["STYLES"])}

	def test_ilextr_puts_a_tape_run_in_a_kit_and_keeps_its_tape_id_feed_and_line(self):
		run = self.runs[0]
		self.extrude([run])
		x = self.x(run)
		kit = self.saved_styles()[x["style"]]
		self.assertEqual(kit["family"], "Extrusion Kit")
		self.assertEqual(kit["template"], "KIT-AZ01")
		self.assertEqual(kit["selections"], {"finish": "Black", "lens_appearance": "White", "mounting_method": "Mounting Clip"})
		self.assertEqual((kit["tape"]["template"], kit["tape"]["selections"]), ("led-hd-sw", RESTYLE_HD["selections"]))
		self.assertEqual((x["id"], x["feed"], x["lead_in"], x["line_key"]), ("L1-01", "double-end", "36", "key-L1-01"))
		self.assertNotIn("part_number", x)
		self.assertEqual(self.drawing.value(run, 8), "E-LITE-EXTR")
		self.assertEqual(self.x(self.runs[1])["style"], RESTYLE_HD["id"], "an unselected run is left alone")

	def test_ilextr_gives_runs_on_different_tapes_one_kit_style_each_and_reuses_a_kit(self):
		self.drawing.xdata[self.group]["runs"] = "L1-03"  # run 2 leaves the group
		self.x(self.runs[1])["style"] = RESTYLE_COB["id"]
		self.extrude([self.runs[0], self.runs[1]])
		styles = self.saved_styles()
		a, b = self.x(self.runs[0])["style"], self.x(self.runs[1])["style"]
		self.assertNotEqual(a, b)
		self.assertEqual(styles[a]["tape"]["template"], "led-hd-sw")
		self.assertEqual(styles[b]["tape"]["template"], "cob-fc-sw")
		self.extrude([self.runs[0]])
		self.assertEqual(self.x(self.runs[0])["style"], a, "the same kit and tape is the same style")

	def test_ilextr_leaves_grouped_runs_and_runs_that_are_not_tape_alone(self):
		self.x(self.runs[0])["style"] = "kit:not-a-tape"
		with self.assertRaises(mini_lisp.Exit):
			self.extrude(self.runs)
		self.assertEqual([self.x(r)["style"] for r in self.runs], ["kit:not-a-tape", RESTYLE_HD["id"], RESTYLE_HD["id"]])

	def test_ilextr_takes_the_tape_of_a_run_already_in_a_kit(self):
		self.x(self.runs[0])["style"] = RESTYLE_KIT["id"]
		self.extrude([self.runs[0]])
		kit = self.saved_styles()[self.x(self.runs[0])["style"]]
		self.assertEqual(kit["tape"]["template"], "led-hd-sw")
		self.assertEqual(self.drawing.value(self.runs[0], 8), "E-LITE-EXTR")

	def test_ilextr_with_nothing_selected_changes_nothing(self):
		with self.assertRaises(mini_lisp.Exit):
			self.extrude([])
		self.assertEqual([self.x(r)["style"] for r in self.runs], [RESTYLE_HD["id"]] * 3)

	def test_ilstyle_still_sets_the_current_style_and_ilhelp_lists_ilrestyle(self):
		self.answer(choices=["Recent style in this drawing", "HD 2700K  [LED Tape]"])
		self.lisp.call("c:ILSTYLE")
		self.assertEqual(json.loads(self.store["SETTINGS"])["current_style"], RESTYLE_HD["id"])
		help_text = (REPO / "tools/cad_toolkit/lisp/il-commands.lsp").read_text(encoding="ascii").split("(defun c:ILHELP", 1)[1]
		self.assertIn("ILRESTYLE", help_text)
		self.assertIn("ILEXTR", help_text)


class AccoreconsoleRunner(unittest.TestCase):
	"""The runner AutoCAD runs (plan 3.10) passes here too, so a red AutoCAD report means AutoCAD differs."""

	def test_runner_passes_every_golden_case(self):
		lisp = interpreter()
		lisp.load(REPO / "tools/cad_toolkit/test/il-tests.lsp")
		with tempfile.TemporaryDirectory() as folder:
			report = Path(folder) / "report.txt"
			passed, failed = lisp.call("il-run-golden", str(FIXTURES / "lisp-subset.json"), str(report))
			self.assertEqual(failed, 0, report.read_text())
			self.assertEqual(
				passed,
				sum(
					len(CASES[group])
					for group in ("cut_snap", "run_split", "psu_load", "path_length", "kit_quantity", "linear_lit")
				),
			)

	def test_runner_reports_a_wrong_case(self):
		lisp = interpreter()
		lisp.load(REPO / "tools/cad_toolkit/test/il-tests.lsp")
		cases = json.loads(json.dumps(CASES))
		cases["cut_snap"][0]["expected"]["mfg_in"] = 1.0
		with tempfile.TemporaryDirectory() as folder:
			path = Path(folder) / "cases.json"
			path.write_text(json.dumps(cases))
			_passed, failed = lisp.call("il-run-golden", str(path), str(Path(folder) / "report.txt"))
			self.assertEqual(failed, 1)
			self.assertIn("FAIL cut_snap 1", (Path(folder) / "report.txt").read_text())


class Sha256(unittest.TestCase):
	def test_matches_hashlib(self):
		import hashlib

		lisp = interpreter()
		for text in ("", "abc", "a" * 55, "a" * 56, "a" * 64, '{"runs":[{"id":"L1-01"}]}' * 7):
			with self.subTest(len(text)):
				self.assertEqual(lisp.call("il-sha256", text), hashlib.sha256(text.encode()).hexdigest())


LOADED = '(princ (strcat "\\nilLumenate CAD toolkit " *il-version* " loaded. Type ILHELP."))'
FIXTURE_CODES = {"TYPE_MISSING_FIELDS", "TYPE_DEALER_DATA", "TYPE_NO_LOAD_DATA", "FIXTURE_NO_ROOM"}
CHECK_CASES = json.loads((FIXTURES / "check-cases.json").read_text(encoding="utf-8"))["cases"]


def fixture_model(package, **extra):
	"""A LISP model from a package's rooms, fixture types and fixtures (the shape il-check reads)."""
	return to_alist(
		{
			"drawing": to_alist(
				{"file": "case.dwg", "rev": 0, "hash": "sha256:" + "a" * 64, "scale_verified": mini_lisp.T}
			),
			"rooms": lst(to_alist(room) for room in package.get("rooms") or []),
			"fixture_types": lst(from_python_json(kind) for kind in package.get("fixture_types") or []),
			"fixtures": lst(to_alist(fixture) for fixture in package.get("fixtures") or []),
			**extra,
		}
	)


class FixtureTypeRules(unittest.TestCase):
	"""ILCHECK's fixture type rules and the package's fixture_types and fixtures, in pure LISP."""

	@classmethod
	def setUpClass(cls):
		cls.lisp = interpreter()
		cls.catalog = cls.lisp.call("il-catalog-read", str(FIXTURES / "catalog.sample.json"))

	def issues(self, model, codes=None):
		found = [
			plain(issue) for issue in self.lisp.call("il-check", model, self.catalog, "2026-11-25") or []
		]
		return [issue for issue in found if codes is None or issue["code"] in codes]

	def test_ported_check_cases_agree_with_the_server_fixtures(self):
		cases = [case for case in CHECK_CASES if set(case["rules"]) == FIXTURE_CODES]
		self.assertEqual(
			{case["name"] for case in cases},
			{
				"fixture-types-clean",
				"fixture-type-missing-model",
				"fixture-type-dealer-data",
				"fixture-no-room",
			},
		)
		for case in cases:
			with self.subTest(case["name"]):
				issues = self.issues(fixture_model(case["package"]), FIXTURE_CODES)
				self.assertEqual(
					sorted((i["code"], i["ref"], i["severity"]) for i in issues),
					sorted((e["code"], e["ref"], e["severity"]) for e in case["expected"]),
				)
				for expected in case["expected"]:
					if "text" in expected:
						self.assertIn(
							expected["text"],
							[
								i["text"]
								for i in issues
								if (i["code"], i["ref"]) == (expected["code"], expected["ref"])
							],
						)

	def test_texts_the_server_must_match(self):
		kind = {"code": "D1", "manufacturer_name": " ", "watts_each": 2500, "input_voltage_v": 24}
		kind.update(voltage_class="Line Voltage", third_party_drive="CC", third_party_ma=0)
		package = {
			"fixture_types": [kind],
			"fixtures": [{"id": "FX-0001", "type": "D1", "handle": "1", "at": [0, 0]}],
		}
		issues = self.issues(fixture_model(package))
		self.assertEqual(
			[i["text"] for i in issues if i["code"] == "TYPE_MISSING_FIELDS"],
			["Fixture type D1 has no manufacturer", "Fixture type D1 has no model number"],
		)
		texts = {i["code"]: i["text"] for i in issues}
		self.assertEqual(
			texts["TYPE_DEALER_DATA"],
			"Fixture type D1: Watts each must be more than 0 and at most 2000; 24 V is Low Voltage, not Line Voltage; "
			"Constant-current fixtures need a drive current in mA",
		)
		package["fixture_types"][0] = {"code": "D1", "manufacturer_name": "DMF", "fixture_model_number": "X"}
		texts = {i["code"]: i["text"] for i in self.issues(fixture_model(package))}
		self.assertEqual(
			texts["TYPE_NO_LOAD_DATA"],
			"Fixture type D1 has no watts or input voltage; the System Designer leaves it out of loads",
		)

	def test_toolkit_only_rules(self):
		package = {
			"rooms": [{"id": "R-1", "name": "Kitchen"}],
			"fixture_types": [
				{
					"code": "L1",
					"manufacturer_name": "DMF",
					"fixture_model_number": "A",
					"watts_each": 5,
					"input_voltage_v": 120,
				},
				{"code": "D2", "manufacturer_name": "DMF", "fixture_model_number": "B", "stamped": 3},
				{"code": "D9", "manufacturer_name": "DMF", "fixture_model_number": "C"},
			],
			"fixtures": [
				{"id": "FX-0001", "type": "L1", "handle": "1", "at": [0, 0], "room": "R-1"},
				{"id": "FX-0002", "type": "D2", "handle": "2", "at": [0, 0], "room": "R-1"},
				{"id": "FX-0003", "type": "Q7", "handle": "3", "at": [0, 0], "room": "R-1"},
			],
		}
		model = fixture_model(
			package,
			runs=lst([run("L1-01", [[0, 0, 0], [12, 0, 0]], "x")]),
			type_conflicts=lst(["D2"]),
			nested_fixtures=lst(
				[to_alist({"block": "BAY", "type": "D2"}), to_alist({"block": "BAY", "type": "D2"})]
			),
		)
		found = {(i["code"], i["ref"], i["severity"]) for i in self.issues(model)}
		for expected in (
			("TYPE_CODE_CLASH", "L1", "error"),
			("TYPE_CONFLICT", "D2", "error"),
			("FIXTURE_COUNT_DROPPED", "D2", "warning"),
			("TYPE_UNUSED", "D9", "warning"),
			("FIXTURE_UNKNOWN_TYPE", "FX-0003", "error"),
			("FIXTURE_NESTED", "D2", "info"),
		):
			self.assertIn(expected, found)
		self.assertEqual(sum(1 for item in found if item[0] == "FIXTURE_NESTED"), 1)
		# An unused type is not checked for fields; it only warns.
		self.assertNotIn(("TYPE_NO_LOAD_DATA", "D9", "info"), found)

	def test_codes_and_ids(self):
		for code, ok in (
			("D1", True),
			("F12-EM-2700", True),
			("-D1", False),
			("d1", False),
			("", False),
			("A" * 21, False),
		):
			self.assertEqual(self.lisp.call("il-type-code-p", code) is not None, ok, code)
		self.assertEqual(self.lisp.call("il-fixture-id", 7), "FX-0007")
		self.assertEqual(self.lisp.call("il-next-fixture-number", lst(["FX-0001", "FX-0003"]), 1), 2)
		model = to_alist({"runs": lst([run("D1-01", [[0, 0, 0], [1, 0, 0]], "x", fixture_type="d1")])})
		self.assertEqual(plain(self.lisp.call("il-code-holders", model, "D1 ")), ["a run"])
		self.assertEqual(self.lisp.call("il-suggest-code", model, "D"), "D2")
		self.assertEqual(self.lisp.call("il-variant-code", model, "D1"), "D1-EM")
		self.assertEqual(
			self.lisp.call("il-variant-code", model, "F12345678901234567-X"), "F12345678901234567-2"
		)

	def test_package_validates_and_old_drawings_keep_their_hash(self):
		valid = json.loads((FIXTURES / "packages/valid/fixture-types.json").read_text(encoding="utf-8"))
		types = [
			{**{k: v for k, v in kind.items() if k != "trim_info"}, "cleared": ["trim_info"]}
			if kind["code"] == "D1"
			else kind
			for kind in valid["fixture_types"]
		]
		types.append({"code": "Z9", "manufacturer_name": "Nobody", "base": "D1"})  # no fixtures: left out
		fixtures = [
			dict(fixture, layout="Level 2") if fixture["id"] == "FX-0007" else fixture
			for fixture in valid["fixtures"]
		]
		model = fixture_model(
			{**valid, "fixture_types": types, "fixtures": fixtures},
			others=lst(from_python_json(line) for line in valid["other_lines"]),
		)
		issues = self.lisp.call("il-check", model, self.catalog, "2026-11-25")
		package = to_python_json(self.lisp.call("il-package", model, self.catalog, issues, "AutoCAD 2025"))
		with load_service(ROOT + ".system_design.ilq_schema") as (module, _frappe):
			self.assertEqual(module.validate_package(package), [])
		self.assertEqual([kind["code"] for kind in package["fixture_types"]], ["D1", "D1-EM", "P1"])
		d1 = package["fixture_types"][0]
		self.assertIsNone(d1["trim_info"])  # cleared since the last receipt: null clears it on import
		self.assertNotIn("cleared", d1)
		self.assertEqual(d1["symbol"], valid["fixture_types"][0]["symbol"])
		self.assertEqual(package["fixture_types"][1]["base"], "D1")
		self.assertEqual(package["fixture_types"][2]["library"], {"id": "FT-0001", "version": 2})
		self.assertEqual([f["id"] for f in package["fixtures"]], [f"FX-000{n}" for n in range(1, 8)])
		self.assertEqual({sheet["id"] for sheet in package["sheets"]}, {"Model", "Level-2"})
		self.assertEqual(package["fixtures"][6]["sheet"], "Level-2")
		self.assertEqual(package["fixtures"][0]["mount"], "9 ft AFF")
		self.assertNotIn("qty", json.dumps(package["fixtures"]))
		content = to_python_json(self.lisp.call("il-package-content", from_python_json(package)))
		self.assertNotIn("sheet", content["fixtures"][6])
		# A drawing without fixtures writes neither array, so its content hash is the 0.8 one.
		empty = fixture_model({"fixture_types": types[:1]})
		written = to_python_json(self.lisp.call("il-package", empty, self.catalog, None, "AutoCAD 2025"))
		self.assertNotIn("fixture_types", written)
		self.assertNotIn("fixtures", written)

	def test_receipt_types_and_schedule_rows(self):
		receipt = from_python_json({"schema": "ilq-receipt/1", "fixture_types": {"D1": "LK-1", "X": None}})
		self.assertEqual(plain(self.lisp.call("il-receipt-types", receipt)), {"D1": "LK-1"})
		stamped = to_python_json(
			self.lisp.call(
				"il-type-with-receipt", from_python_json({"code": "D1", "cleared": ["notes"]}), "LK-1", 3
			)
		)
		self.assertEqual(stamped, {"code": "D1", "line_key": "LK-1", "stamped": 3})
		model = fixture_model(
			{
				"fixture_types": [
					{
						"code": "D1",
						"manufacturer_name": "DMF",
						"fixture_model_number": "M",
						"description": "Down",
					}
				],
				"fixtures": [{"id": "FX-0001", "type": "D1", "handle": "1", "at": [0, 0]}] * 2,
			}
		)
		self.assertEqual(
			self.lisp.call("il-type-schedule-rows", model),
			[["TYPE", "MANUFACTURER", "MODEL", "DESCRIPTION", "COUNT"], ["D1", "DMF", "M", "Down", "2"]],
		)

	def test_carrier_chunks_round_trip(self):
		lisp = mini_lisp.Interpreter()
		FakeDrawing(lisp)
		lisp.run(package_bundle.joined_lisp().replace(LOADED, ""))
		kind = {"code": "D1", "manufacturer_name": "DMF", "notes": "x" * 1000, "symbol": {"entities": []}}
		xdata = lisp.call("il-type-xdata", from_python_json(kind))
		values = [item.cdr for item in xdata[1][1:]]
		pairs = dict(zip(values[::2], values[1::2], strict=True))
		self.assertEqual((pairs["kind"], pairs["code"], pairs["n"]), ("TYPE", "D1", "5"))
		self.assertTrue(all(len(value) <= 250 for value in values))
		back = lisp.call("il-type-from-xdata", to_alist(pairs))
		self.assertEqual(to_python_json(back), {key: value for key, value in kind.items() if key != "symbol"})


class FixtureTypeCommands(unittest.TestCase):
	"""ILTYPE, ILAMEND, ILOTHER, ILRECEIPT and ILOUT on fixture types, through the AutoCAD-side code."""

	def setUp(self):
		self.lisp = mini_lisp.Interpreter()
		self.drawing = FakeDrawing(self.lisp)
		self.lisp.run(package_bundle.joined_lisp().replace(LOADED, ""))
		self.store = {"SETTINGS": json.dumps({"symbol_scale": 48})}
		self.env, self.commands, self.catalog = {}, [], None
		self.stub(
			il_fetch=lambda key: self.store.get(key),
			il_store=lambda key, text: self.store.__setitem__(key, text) or text,
			command=lambda *a: self.commands.append(a),
			setvar=lambda *a: None,
			initget=lambda *a: None,
			getenv=lambda name: self.env.get(name),
			setenv=lambda name, value: self.env.__setitem__(name, value) or value,
			il_catalog=lambda: self.catalog,
			getvar=lambda name: "job.dwg" if name == "DWGNAME" else None,
		)
		self.answer()

	def stub(self, **functions):
		for name, function in functions.items():
			self.lisp.set(name.replace("_", "-"), function)

	def answer(self, points=(), words=(), strings=(), picks=(), angles=(), ints=(), choices=()):
		"""Queue the answers to each kind of prompt; a missing answer is Enter (nil, or "" for getstring)."""
		queues = {name: iter(values) for name, values in locals().items() if name != "self"}

		def point(value):
			return lst([float(value[0]), float(value[1]), 0.0]) if isinstance(value, tuple) else value

		def pick(value):
			return lst([value, lst([0.0, 0.0, 0.0])]) if isinstance(value, Ename) else value

		def choose(title, items, default):
			value = next(queues["choices"], None)
			if isinstance(value, int):
				return items[value]
			if callable(value):
				return value(items)
			return value

		self.stub(
			getpoint=lambda *a: point(next(queues["points"], None)),
			getkword=lambda *a: next(queues["words"], None),
			getstring=lambda *a: next(queues["strings"], ""),
			entsel=lambda *a: pick(next(queues["picks"], None)),
			getangle=lambda *a: next(queues["angles"], None),
			getint=lambda *a: next(queues["ints"], None),
			il_choose=choose,
		)

	def symbol(self):
		d = self.drawing
		return [
			d.add("LINE", "1A", [(8, "A-SYM"), (10, (8.0, 20.0, 0.0)), (11, (12.0, 20.0, 0.0))]),
			d.add("CIRCLE", "1B", [(8, "A-SYM"), (10, (10.0, 20.0, 0.0)), (40, 2.0)]),
			d.add("ARC", "1C", [(8, "0"), (10, (10.0, 20.0, 0.0)), (40, 3.0), (50, 0.0), (51, math.pi / 2)]),
			d.add(
				"LWPOLYLINE",
				"1D",
				[(8, "0"), (90, 3), (70, 1), (10, (7.0, 17.0)), (10, (13.0, 17.0)), (10, (13.0, 23.0))],
			),
			d.add("TEXT", "1E", [(8, "0"), (10, (10.0, 25.0, 0.0)), (40, 1.5), (1, "D"), (50, 0.0)]),
			d.add("HATCH", "1F", [(8, "0"), (10, (0.0, 0.0, 0.0)), (71, 1), (97, 1), (330, "1B")]),
		]

	D1 = (
		"d1",
		"4 in downlight",
		"DMF",
		"DRD2M10D1027",
		"Round open",
		"",
		"",
		"",
		"",
		"0-10V",
		"120",
		"10.5",
		"i",
		"https://example.com/d.pdf",
		"",
	)

	def new_d1(self, words=("New", None, "Yes", None), strings=None, selection=None):
		self.drawing.selection = selection or self.symbol()
		self.answer(points=[(10, 20)], words=words, strings=self.D1 if strings is None else strings)
		self.lisp.call("c:ILTYPE")
		return self.fixtures()

	def fixtures(self, block=None):
		d = self.drawing
		return [
			e
			for e in d.order
			if d.value(e, 0) == "INSERT"
			and d.xdata[e].get("kind") == "FIXTURE"
			and block in (None, d.value(e, 2))
		]

	def definition(self, code):
		return to_python_json(self.lisp.call("il-type-def", code))

	def carrier(self, block):
		d = self.drawing
		return next(e for e in d.block_entities(block) if d.value(e, 0) == "POINT")

	def room(self):
		return self.drawing.polyline(
			"30",
			[(0, 0), (400, 0), (400, 400), (0, 400)],
			{"kind": "ROOM", "id": "Z-Kitchen", "name": "Kitchen", "self": "30"},
		)

	def test_new_from_drawn_geometry(self):
		d = self.drawing
		self.room()
		originals = self.symbol()
		[fixture] = self.new_d1(selection=originals)
		self.assertTrue(all(e not in d.order for e in originals))
		kinds = [d.value(e, 0) for e in d.block_entities("ILX-D1")]
		self.assertEqual(kinds, ["LINE", "CIRCLE", "ARC", "LWPOLYLINE", "TEXT", "HATCH", "ATTDEF", "POINT"])
		self.assertEqual(d.value(d.blocks["ILX-D1"]["header"], 10), (10.0, 20.0, 0.0))  # the base point
		for e in d.block_entities("ILX-D1")[:6]:
			self.assertEqual(d.value(e, 8), "0")
			self.assertIsNone(d.value(e, 330))
		hatch = d.block_entities("ILX-D1")[5]
		self.assertEqual((d.value(hatch, 71), d.value(hatch, 97)), (0, 0))
		tag = d.block_entities("ILX-D1")[6]
		self.assertEqual((d.value(tag, 2), d.value(tag, 1), d.value(tag, 70)), ("TYPE", "D1", 2))
		carrier = self.carrier("ILX-D1")
		self.assertEqual(
			(d.value(carrier, 60), d.xdata[carrier]["kind"], d.xdata[carrier]["code"]), (1, "TYPE", "D1")
		)
		self.assertEqual(
			self.definition("D1"),
			{
				"code": "D1",
				"size_rule": "symbol",
				"unit_scale": 48,
				"description": "4 in downlight",
				"manufacturer_name": "DMF",
				"fixture_model_number": "DRD2M10D1027",
				"trim_info": "Round open",
				"dimming_protocol": "0-10V",
				"input_voltage": "120",
				"input_voltage_v": 120,
				"voltage_class": "Line Voltage",
				"watts_each": 10.5,
				"third_party_drive": "Integral Driver",
				"spec_sheet_url": "https://example.com/d.pdf",
				"show_tag": True,
			},
		)
		self.assertEqual(
			(d.value(fixture, 2), d.value(fixture, 8), d.value(fixture, 10)),
			("ILX-D1", "E-LITE-FIXT", (10.0, 20.0, 0.0)),
		)
		self.assertEqual(d.value(fixture, 41), 1.0)  # drawn at the symbol scale: placed at 48/48
		x = d.xdata[fixture]
		self.assertEqual(
			(x["id"], x["type"], x["self"], x["room"]), ("FX-0001", "D1", fixture.handle, "Z-Kitchen")
		)
		self.assertEqual(json.loads(self.store["TYPES"])["D1"]["manufacturer_name"], "DMF")
		self.assertEqual(self.env["ILLUMENATE_MAKERS"], "DMF")

	def test_new_refuses_what_a_symbol_cannot_hold_and_taken_codes(self):
		d = self.drawing
		door = d.insert("2A", "DOOR", (0.0, 0.0, 0.0), 1.0)
		line = d.add("LINE", "2B", [(8, "0"), (10, (0.0, 0.0, 0.0)), (11, (1.0, 0.0, 0.0))])
		d.selection = [door, line]
		self.answer(words=["New"])
		self.lisp.call("c:ILTYPE")
		self.assertEqual(d.blocks, {})
		self.assertIn(line, d.order)
		d.polyline("3A", [(0, 0), (9, 0)], {"kind": "RUN", "id": "D1-01", "type": "D1"}, closed=False)
		self.store["OTHERS"] = json.dumps([{"fixture_type": "X1", "qty": 1, "manufacturer_name": "Lutron"}])
		d.selection = [line]
		self.answer(points=[(0, 0)], words=["New"], strings=["d1", "x1", "bad code!", "", "", "Acme", "M-1"])
		self.lisp.call("c:ILTYPE")
		self.assertEqual(list(d.blocks), ["ILX-F1"])  # D1 is a run's Type, X1 an other line's

	def test_copies_get_new_ids_and_a_bare_insert_is_adopted(self):
		d = self.drawing
		[original] = self.new_d1()
		copy = d.insert("C1", "ILX-D1", (50.0, 20.0, 0.0), 1.0, dict(d.xdata[original]))
		bare = d.insert("C2", "ILX-D1", (80.0, 20.0, 0.0), 1.0)
		d.groups[bare].append((8, "0"))
		self.lisp.call("il-update-all", None)
		self.assertEqual(d.xdata[original]["id"], "FX-0001")
		self.assertEqual((d.xdata[copy]["id"], d.xdata[copy]["self"]), ("FX-0002", "C1"))
		self.assertEqual(
			(d.xdata[bare]["kind"], d.xdata[bare]["id"], d.xdata[bare]["type"]), ("FIXTURE", "FX-0003", "D1")
		)
		self.assertEqual(d.value(bare, 8), "E-LITE-FIXT")
		before = {e: dict(d.xdata[e]) for e in self.fixtures()}
		self.lisp.call("il-update-all", None)
		self.assertEqual(before, {e: dict(d.xdata[e]) for e in self.fixtures()})

	def test_edit_keeps_answers_and_dash_clears(self):
		[fixture] = self.new_d1()
		carrier = self.carrier("ILX-D1")
		# Enter keeps; "-" clears the trim, watts and drive; a CC drive asks its current.
		self.answer(
			words=["Edit"],
			picks=[fixture],
			strings=["", "", "", "-", "", "", "", "", "", "", "-", "-", "", "Spare"],
		)
		self.lisp.call("c:ILTYPE")
		edited = self.definition("D1")
		self.assertNotIn("trim_info", edited)
		self.assertNotIn("watts_each", edited)
		self.assertNotIn("third_party_drive", edited)
		self.assertEqual(edited["cleared"], ["trim_info", "watts_each", "third_party_drive"])
		self.assertEqual((edited["notes"], edited["manufacturer_name"]), ("Spare", "DMF"))
		self.assertIs(self.carrier("ILX-D1"), carrier)  # the carrier was rewritten in place
		self.answer(
			words=["Edit"],
			picks=[fixture],
			strings=["", "", "", "", "", "", "", "", "", "", "", "cc", "abc", "700"],
		)
		self.lisp.call("c:ILTYPE")
		edited = self.definition("D1")
		self.assertEqual((edited["third_party_drive"], edited["third_party_ma"]), ("CC", 700))
		self.assertEqual(edited["cleared"], ["trim_info", "watts_each"])

	def test_variant_copies_the_symbol_and_moves_the_selected_fixtures(self):
		d = self.drawing
		[first] = self.new_d1()
		second = d.insert("C1", "ILX-D1", (50.0, 20.0, 0.0), 1.0)
		self.lisp.call("il-update-fixtures", None)
		d.selection = [second]
		self.answer(
			words=["Variant"], picks=[first], choices=[2, 10, None], strings=["", "DRD2M10D1027-EM", "12"]
		)
		self.lisp.call("c:ILTYPE")
		variant = self.definition("D1-EM")
		self.assertEqual(
			(variant["base"], variant["fixture_model_number"], variant["watts_each"]),
			("D1", "DRD2M10D1027-EM", 12),
		)
		self.assertEqual(variant["manufacturer_name"], "DMF")
		kinds = [d.value(e, 0) for e in d.block_entities("ILX-D1-EM")]
		self.assertEqual(kinds, ["LINE", "CIRCLE", "ARC", "LWPOLYLINE", "TEXT", "HATCH", "ATTDEF", "POINT"])
		self.assertEqual(d.value(d.block_entities("ILX-D1-EM")[6], 1), "D1-EM")
		self.assertEqual((d.value(second, 2), d.xdata[second]["type"]), ("ILX-D1-EM", "D1-EM"))
		self.assertEqual(d.xdata[first]["type"], "D1")

	def test_amend_placement_type_and_clear(self):
		d = self.drawing
		[first] = self.new_d1()
		second = d.insert("C1", "ILX-D1", (50.0, 20.0, 0.0), 1.0)
		self.lisp.call("il-update-fixtures", None)
		d.xdata[second]["mount"] = "8 ft AFF"
		d.implied = [first, second]
		self.answer(strings=["Over island", "", "", "-", "Z1", ""])
		self.lisp.call("c:ILAMEND")
		for e in (first, second):
			self.assertEqual((d.xdata[e]["label"], d.xdata[e]["zone"]), ("Over island", "Z1"))
			self.assertNotIn("circuit", d.xdata[e])
		self.assertEqual(d.xdata[second]["mount"], "8 ft AFF")  # Enter kept each one's own
		self.assertNotIn("mount", d.xdata[first])
		d.implied = None
		self.answer(words=["Type", "Clear"], picks=[first])
		self.lisp.call("c:ILAMEND")
		for e in (first, second):
			self.assertFalse({"label", "mount", "zone"} & set(d.xdata[e]))

	def test_delete_moves_or_erases_and_retires_the_carrier(self):
		d = self.drawing
		[fixture] = self.new_d1()
		self.lisp.call(
			"il-type-define",
			"ILX-D2",
			lst([0.0, 0.0, 0.0]),
			lst(self.lisp.call("il-default-datas", None)),
			from_python_json({"code": "D2", "size_rule": "real", "manufacturer_name": "DMF"}),
		)
		self.answer(words=["Delete", "Move"], picks=[fixture], choices=[0])
		self.lisp.call("c:ILTYPE")
		self.assertEqual((d.value(fixture, 2), d.xdata[fixture]["type"]), ("ILX-D2", "D2"))
		self.assertEqual(d.value(fixture, 41), 1.0)
		self.assertEqual(d.xdata[self.carrier("ILX-D1")]["kind"], "RETIRED")
		self.assertIn(("_.-PURGE", "_Blocks", "ILX-D1", "_No"), self.commands)
		self.assertEqual([to_python_json(k)["code"] for k in self.lisp.call("il-fixture-types")], ["D2"])
		self.lisp.call("il-update-fixtures", None)  # the index does not bring a deleted type back
		self.assertEqual(list(json.loads(self.store["TYPES"])), ["D2"])
		self.answer(words=["Delete", "Erase"], picks=[fixture])
		self.lisp.call("c:ILTYPE")
		self.assertNotIn(fixture, d.order)
		self.assertIsNone(self.lisp.call("il-fixture-types"))

	def test_a_block_that_lost_its_carrier_gets_it_back_from_the_index(self):
		d = self.drawing
		self.new_d1()
		carrier = self.carrier("ILX-D1")
		d.blocks["ILX-D1"]["entities"].remove(carrier)  # BEDIT dropped it
		self.lisp.set("*il-types-cache*", None)
		self.lisp.call("il-update-fixtures", None)
		self.assertEqual(self.definition("D1")["manufacturer_name"], "DMF")
		self.assertEqual([d.value(e, 0) for e in d.block_entities("ILX-D1")].count("POINT"), 1)

	def test_adopt_an_existing_block_and_its_inserts(self):
		d = self.drawing
		d.define_block(
			"Downlight 6in",
			(1.0, 2.0, 0.0),
			[
				("CIRCLE", [(8, "LIGHTS"), (10, (1.0, 2.0, 0.0)), (40, 3.0)]),
				("ATTDEF", [(8, "0"), (10, (1.0, 2.0, 0.0)), (40, 1.0), (1, ""), (2, "TAG"), (70, 0)]),
				("LINE", [(8, "LIGHTS"), (10, (-2.0, 2.0, 0.0)), (11, (4.0, 2.0, 0.0))]),
			],
		)
		first = d.insert("5A", "Downlight 6in", (100.0, 100.0, 0.0), 1.0)
		d.groups[first].append((50, 0.5))
		second = d.insert("5B", "Downlight 6in", (200.0, 100.0, 0.0), 1.0)
		self.answer(words=["Adopt", None, None], picks=[first], strings=["", "", "Halo", "H6"])
		self.lisp.call("c:ILTYPE")
		kinds = [(d.value(e, 0), d.value(e, 8)) for e in d.block_entities("ILX-DOWNLIGHT-6IN")]
		self.assertEqual(kinds, [("CIRCLE", "LIGHTS"), ("LINE", "LIGHTS"), ("POINT", "0")])
		self.assertEqual(d.value(d.blocks["ILX-DOWNLIGHT-6IN"]["header"], 10), (1.0, 2.0, 0.0))
		self.assertEqual(self.definition("DOWNLIGHT-6IN")["size_rule"], "real")
		self.assertTrue(first not in d.order and second not in d.order)
		made = self.fixtures("ILX-DOWNLIGHT-6IN")
		self.assertEqual([d.value(e, 10) for e in made], [(100.0, 100.0, 0.0), (200.0, 100.0, 0.0)])
		self.assertEqual(d.value(made[0], 50), 0.5)
		self.assertEqual([d.xdata[e]["id"] for e in made], ["FX-0001", "FX-0002"])

	def library_catalog(self):
		return from_python_json(
			{
				"schema": "cad-catalog/1",
				"dimming_protocols": ["0-10V", "DALI"],
				"library_types": [
					{
						"id": "FT-0001",
						"version": 2,
						"code": "P1",
						"description": "Pendant",
						"size_rule": "real",
						"symbol": {
							"entities": [
								{
									"kind": "pline",
									"points": [[-24, -2], [24, -2], [24, 2], [-24, 2]],
									"closed": True,
								},
								{"kind": "text", "at": [0, 4], "height": 3, "text": "P1"},
								{"kind": "arc", "c": [0, 0], "r": 1, "start": 0, "end": 90},
							]
						},
						"manufacturer_name": "Visual Comfort",
						"fixture_model_number": "KW 5021",
						"third_party_drive": "CC",
						"third_party_ma": 700,
					},
					{
						"id": "FT-0002",
						"version": 1,
						"code": "W1",
						"size_rule": "symbol",
						"symbol": None,
						"manufacturer_name": "DMF",
						"fixture_model_number": "W",
					},
				],
			}
		)

	def test_library_types_from_the_catalog(self):
		d = self.drawing
		catalog = self.library_catalog()
		self.catalog = catalog
		self.lisp.set("*il-catalog*", catalog)
		self.answer(words=["Library"], choices=[0], strings=[""], points=[(100, 100)], angles=[math.pi / 2])
		self.lisp.call("c:ILTYPE")
		p1 = self.definition("P1")
		self.assertEqual(
			(p1["library"], p1["size_rule"], p1["third_party_ma"]),
			({"id": "FT-0001", "version": 2}, "real", 700),
		)
		self.assertEqual(
			[d.value(e, 0) for e in d.block_entities("ILX-P1")], ["LWPOLYLINE", "TEXT", "ARC", "POINT"]
		)
		[pendant] = self.fixtures("ILX-P1")
		self.assertEqual((d.value(pendant, 41), d.value(pendant, 50)), (1.0, math.pi / 2))
		shape = to_python_json(self.lisp.call("il-type-symbol", self.lisp.call("il-type-def", "P1")))
		self.assertEqual(shape["entities"][0]["points"], [[-24, -2], [24, -2], [24, 2], [-24, 2]])
		self.assertEqual(shape["entities"][2], {"kind": "arc", "c": [0, 0], "r": 1, "start": 0, "end": 90})
		self.answer(words=["Library"], choices=[1], strings=[""], points=[(0, 0)])
		self.lisp.call("c:ILTYPE")
		self.assertEqual(
			[d.value(e, 0) for e in d.block_entities("ILX-W1")], ["CIRCLE", "LINE", "LINE", "POINT"]
		)
		self.assertEqual(d.value(self.fixtures("ILX-W1")[0], 41), 48.0)  # a library symbol is in paper inches
		# The dimming protocol is picked from the catalog's list, which is the portal's third-party list too.
		self.answer(words=["Edit"], picks=[self.fixtures("ILX-W1")[0]], choices=[1])
		self.lisp.call("c:ILTYPE")
		w1 = self.definition("W1")
		self.assertEqual((w1["dimming_protocol"], w1["third_party_dimming"]), ("DALI", "DALI"))

	def test_package_from_the_drawing_validates(self):
		d = self.drawing
		self.room()
		[first] = self.new_d1()
		d.insert("C1", "ILX-D1", (50.0, 20.0, 0.0), 1.0)
		self.lisp.call("il-update-all", None)
		model = self.lisp.call("il-model")
		catalog = self.lisp.call("il-catalog-read", str(FIXTURES / "catalog.sample.json"))
		values = alist(model)
		values["drawing"] = to_alist({**alist(values["drawing"]), "hash": "sha256:" + "c" * 64, "rev": 1})
		model = to_alist(values)
		issues = self.lisp.call("il-check", model, catalog, "2026-11-25")
		package = to_python_json(self.lisp.call("il-package", model, catalog, issues, "AutoCAD 2025"))
		with load_service(ROOT + ".system_design.ilq_schema") as (module, _frappe):
			self.assertEqual(module.validate_package(package), [])
		[kind] = package["fixture_types"]
		self.assertNotIn("unit_scale", kind)
		self.assertEqual(
			[entity["kind"] for entity in kind["symbol"]["entities"]],
			["line", "circle", "arc", "pline", "text"],
		)
		self.assertEqual(kind["symbol"]["entities"][1], {"kind": "circle", "c": [0, 0], "r": 0.0417})
		self.assertEqual(kind["symbol"]["entities"][2]["end"], 90)
		self.assertEqual(
			[(f["id"], f["room"], f["at"], f["rotation"]) for f in package["fixtures"]],
			[("FX-0001", "Z-Kitchen", [10, 20], 0), ("FX-0002", "Z-Kitchen", [50, 20], 0)],
		)
		self.assertEqual(d.xdata[first]["id"], "FX-0001")

	def test_receipt_stamps_types_and_a_dropped_count_warns(self):
		d = self.drawing
		[first] = self.new_d1()
		d.insert("C1", "ILX-D1", (50.0, 20.0, 0.0), 1.0)
		self.answer(words=["Edit"], picks=[first], strings=["", "", "", "-"])  # clear the trim
		self.lisp.call("c:ILTYPE")
		self.assertEqual(self.definition("D1")["cleared"], ["trim_info"])
		with tempfile.TemporaryDirectory() as folder:
			path = Path(folder) / "receipt.json"
			path.write_text(
				json.dumps({"schema": "ilq-receipt/1", "import": "IMP-1", "fixture_types": {"D1": "LK-9"}})
			)
			self.stub(getfiled=lambda *a: str(path))
			self.lisp.call("c:ILRECEIPT")
		stamped = self.definition("D1")
		self.assertEqual((stamped["line_key"], stamped["stamped"]), ("LK-9", 2))
		self.assertNotIn("cleared", stamped)
		d.entdel(first)
		catalog = self.lisp.call("il-catalog-read", str(FIXTURES / "catalog.sample.json"))
		issues = [
			plain(i) for i in self.lisp.call("il-check", self.lisp.call("il-model"), catalog, "2026-11-25")
		]
		[dropped] = [i for i in issues if i["code"] == "FIXTURE_COUNT_DROPPED"]
		self.assertEqual((dropped["ref"], dropped["severity"]), ("D1", "warning"))

	def test_ilout_draws_the_type_schedule_without_a_receipt(self):
		d = self.drawing
		self.new_d1()
		d.insert("C1", "ILX-D1", (50.0, 20.0, 0.0), 1.0)
		self.answer(points=[(0, 0)])
		self.lisp.call("c:ILOUT")
		texts = [d.value(e, 1) for e in d.order if d.value(e, 0) == "TEXT"]
		self.assertEqual(
			texts,
			[
				"TYPE",
				"MANUFACTURER",
				"MODEL",
				"DESCRIPTION",
				"COUNT",
				"D1",
				"DMF",
				"DRD2M10D1027",
				"4 in downlight",
				"2",
			],
		)
		self.assertTrue(all(d.value(e, 8) == "E-ANNO-SCHD" for e in d.order if d.value(e, 0) == "TEXT"))

	def test_rescale_resizes_symbol_types_only(self):
		d = self.drawing
		[fixture] = self.new_d1()
		self.lisp.call(
			"il-type-define",
			"ILX-R1",
			lst([0.0, 0.0, 0.0]),
			lst(self.lisp.call("il-default-datas", mini_lisp.T)),
			from_python_json({"code": "R1", "size_rule": "real", "manufacturer_name": "DMF"}),
		)
		real = d.insert("C1", "ILX-R1", (50.0, 20.0, 0.0), 1.0)
		mirrored = d.insert("C2", "ILX-D1", (80.0, 20.0, 0.0), 1.0)
		d.groups[mirrored] = [(c, -1.0 if c == 41 else v) for c, v in d.groups[mirrored]]
		self.assertEqual(self.lisp.call("il-rescale-symbols", 0.5), 2)
		self.assertEqual([d.value(fixture, c) for c in (41, 42, 43)], [0.5, 0.5, 0.5])
		self.assertEqual((d.value(mirrored, 41), d.value(mirrored, 42)), (-0.5, 0.5))
		self.assertEqual(d.value(real, 41), 1.0)
		# A new symbol for D1 drawn at the current scale: fixtures take its scale, mirror kept.
		self.store["SETTINGS"] = json.dumps({"symbol_scale": 96})
		d.selection = [d.add("CIRCLE", "9A", [(8, "0"), (10, (0.0, 0.0, 0.0)), (40, 4.0)])]
		self.answer(words=["Symbol"], picks=[fixture], points=[(0, 0)])
		self.lisp.call("c:ILTYPE")
		self.assertEqual(self.definition("D1")["unit_scale"], 96)
		self.assertEqual((d.value(fixture, 41), d.value(mirrored, 41)), (1.0, -1.0))
		self.assertEqual([d.value(e, 0) for e in d.block_entities("ILX-D1")], ["CIRCLE", "ATTDEF", "POINT"])

	def test_ilother_shares_the_prompts_and_the_code_space(self):
		self.new_d1()
		self.store["OTHERS"] = json.dumps(
			[{"fixture_type": "X1", "qty": 2, "manufacturer_name": "Lutron", "trim_info": "Old"}]
		)
		self.answer(strings=["d1"])
		self.lisp.call("c:ILOTHER")
		self.assertEqual(len(json.loads(self.store["OTHERS"])), 1)  # D1 is a fixture type's code
		# Replace X1: Enter keeps the quantity; the manufacturer is required; "-" clears the trim (null).
		self.answer(
			strings=["X1", "", "HQR-3LD", "-", "", "", "", "", "", "277", "", "cv", "Remote dimmer"],
			words=["Replace"],
		)
		self.lisp.call("c:ILOTHER")
		[line] = json.loads(self.store["OTHERS"])
		self.assertEqual(
			line,
			{
				"fixture_type": "X1",
				"qty": 2,
				"manufacturer_name": "Lutron",
				"fixture_model_number": "HQR-3LD",
				"trim_info": None,
				"input_voltage": "277",
				"input_voltage_v": 277,
				"voltage_class": "Line Voltage",
				"third_party_drive": "CV",
				"notes": "Remote dimmer",
			},
		)
		self.answer(strings=["X2", "", "Acme", ""], ints=[3])  # Enter at a blank manufacturer asks again
		self.lisp.call("c:ILOTHER")
		self.assertEqual(json.loads(self.store["OTHERS"])[1]["manufacturer_name"], "Acme")

	def test_list_counts_by_sheet_and_room_and_ilcheck_marks_unknown_fixtures(self):
		d = self.drawing
		printed = []
		self.stub(princ=lambda *a: printed.append(a[0] if a else "") or (a[0] if a else None))
		self.room()
		self.new_d1()
		d.insert("C1", "ILX-D1", (500.0, 20.0, 0.0), 1.0)
		upstairs = d.insert("C2", "ILX-D1", (50.0, 20.0, 0.0), 1.0)
		d.groups[upstairs].append((410, "Level 2"))
		printed.clear()
		self.answer(words=["List"])
		self.lisp.call("c:ILTYPE")
		self.assertEqual(
			"".join(map(str, printed)).splitlines()[1:],
			[
				"D1  DMF DRD2M10D1027  [symbol]  3 fixtures",
				"    Model: 2 (Z-Kitchen 1, no room 1)",
				"    Level 2: 1 (Z-Kitchen 1)",
			],
		)
		gone = d.insert(
			"C3", "ILX-GONE", (30.0, 30.0, 0.0), 1.0, {"kind": "FIXTURE", "id": "FX-0009", "type": "GONE"}
		)
		catalog = self.lisp.call("il-catalog-read", str(FIXTURES / "catalog.sample.json"))
		self.lisp.set("*il-catalog*", catalog)
		self.catalog = catalog
		self.stub(il_today=lambda: "2026-11-25")
		self.lisp.call("c:ILCHECK")
		markers = [d.value(e, 10) for e in d.order if d.value(e, 2) == "IL-ISSUE"]
		self.assertEqual(markers, [d.value(gone, 10)])
		self.assertIn("FIXTURE_UNKNOWN_TYPE", "".join(map(str, printed)))

	def test_nested_fixtures_are_found(self):
		self.new_d1()
		self.drawing.define_block(
			"BAY", (0.0, 0.0, 0.0), [("INSERT", [(8, "0"), (2, "ILX-D1"), (10, (0.0, 0.0, 0.0))])]
		)
		self.assertEqual(plain(self.lisp.call("il-nested-fixtures")), [{"block": "BAY", "type": "D1"}])


# AutoLISP functions the toolkit may call (core AutoLISP plus non-ActiveX vl- functions available on
# full AutoCAD, LT 2024+ and Mac). A call to anything else is a typo or a platform risk.
AUTOLISP = set(
	"""
	+ - * / = /= < > <= >= 1+ 1- ~ abs and append apply ascii assoc atan atof atoi boole boundp car cdr caar cadr cdar cddr
	caddr cadddr cddddr chr close command cond cons cos defun dictadd dictremove dictsearch distance entdel entget entlast
	entmake entmakex entmod entnext entsel entupd equal eq exit expt findfile fix float foreach getcorner getdist getenv getfiled
	getint getkword getpoint getreal getstring getvar if initget itoa lambda last length list listp logand logior lsh
	mapcar max member min minusp namedobjdict not nth null numberp open or princ progn quote read-line regapp rem repeat
	reverse rtos setenv setq setvar sin sqrt ssget sslength ssname strcase strcat strlen subst substr tblsearch type
	vl-catch-all-apply vl-catch-all-error-message vl-catch-all-error-p vl-filename-base vl-position vl-princ-to-string
	vl-remove vl-remove-if vl-remove-if-not vl-some vl-sort vl-string-right-trim vl-string-search vl-string-trim while
	write-line zerop function handent tblnext tblobjname getangle setenv
	""".split()
)
SPECIAL = {
	"quote",
	"function",
	"setq",
	"if",
	"cond",
	"while",
	"repeat",
	"foreach",
	"progn",
	"and",
	"or",
	"defun",
	"lambda",
}


def calls_and_locals(forms):
	defined, calls, bindings = set(), set(), []

	def walk(form, quoted=False):
		if not isinstance(form, list) or quoted:
			return
		head = form[0]
		if isinstance(head, Sym):
			name = head.name.lower()
			if name == "quote":
				return
			if name == "defun":
				defined.add(form[1].name.lower())
				bindings.extend(item.name.lower() for item in (form[2] or []) if item is not Sym("/"))
				for item in form[3:]:
					walk(item)
				return
			if name == "lambda":
				bindings.extend(item.name.lower() for item in (form[1] or []) if item is not Sym("/"))
				for item in form[2:]:
					walk(item)
				return
			if name == "cond":
				for clause in form[1:]:
					for item in clause or []:
						walk(item)
				return
			if name == "foreach":
				bindings.append(form[1].name.lower())
				for item in form[2:]:
					walk(item)
				return
			if name not in ("t",):
				calls.add(name)
		for item in form[1:] if isinstance(head, Sym) else form:
			walk(item)

	for form in forms:
		walk(form)
	return defined, calls, bindings


class Sources(unittest.TestCase):
	def test_calls_are_defined_or_autolisp_and_locals_never_shadow_functions(self):
		forms = []
		for path in [*sorted(LISP.glob("*.lsp")), REPO / "tools/cad_toolkit/test/il-tests.lsp"]:
			forms.extend(mini_lisp.read_all(path.read_text(encoding="utf-8")))
		defined, calls, bindings = calls_and_locals(forms)
		unknown = sorted(calls - defined - AUTOLISP - SPECIAL)
		self.assertEqual(
			unknown, [], "calls to functions that are neither AutoLISP nor defined in the toolkit"
		)
		shadowing = sorted(set(bindings) & (AUTOLISP | defined | {"angle", "set", "read", "load", "type"}))
		self.assertEqual(shadowing, [], "AutoLISP variables share the function namespace")

	def test_every_toolkit_file_parses_and_avoids_activex_in_the_core(self):
		spike = REPO / "tools/cad_toolkit/spike/il-spike.lsp"
		mini_lisp.read_all(spike.read_text(encoding="utf-8"))
		for path in sorted(LISP.glob("*.lsp")):
			with self.subTest(path.name):
				text = path.read_text(encoding="utf-8")
				mini_lisp.read_all(text)
				self.assertTrue(all(ord(char) < 128 for char in text), "LISP files are ASCII")
				code = "\n".join(line.split(";", 1)[0] for line in text.lower().splitlines())
				if path.name != "il-extras.lsp":
					for word in ("(vlax-", "(vla-", "(vlr-"):
						self.assertNotIn(word, code, f"{word} is not available on LT 2024 or Mac")


if __name__ == "__main__":
	unittest.main()
