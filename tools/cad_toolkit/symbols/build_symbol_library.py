"""Build the ilLumenate lighting symbol library DXF (``ilLumenate-lighting-symbols.dxf``).

One DXF holds a named block for each common lighting fixture, emergency fixture and control, plus a
library sheet that shows every block with its name and what it is. Designers bring the blocks into a
drawing (INSERT the file, DesignCenter, or copy a sample from the sheet) and make fixture types from them
with ``ILTYPE Adopt`` (toolkit 0.9.0+), or put them on ``ILM-FIX-<code>`` layers for a plain DXF upload.

Two kinds of block:

- ``LTG-...`` plan symbols are drawn at plotted-sheet size in paper inches (a downlight is 1/4 in), with
  the base point at the centre (wall symbols: on the wall line). Insert them at the drawing's symbol
  scale (48 for 1/4" = 1'-0"); ILTYPE Adopt reads that scale, so pick Size: Symbol and they follow ILSETUP.
- ``LTG-...-R`` real-size blocks are true inches (a 2x4 troffer is 24 x 48 in), base at the centre.
  Insert at scale 1 and pick Size: Real in ILTYPE Adopt.

Every entity is on layer 0 with colour and linetype ByBlock, so a block takes its insert's layer and
colour. Only lines, arcs, circles, polylines, solid hatches and text are used, which ILTYPE copies on
AutoCAD full, LT and Mac. No block name starts with ``IL-`` (the toolkit's own symbols).

The geometry lives in one place: every block's primitives (lines, circles, arcs, polylines, solid fills
and text) are recorded into ``symbols.json`` (schema ``ilsymbols/1``), and both the DXF (this script)
and the PDF sheet (``symbols_pdf.py``, for Bluebeam and anyone without CAD) are written from that JSON.

Run: ``python3 -B -m tools.cad_toolkit.symbols.build_symbol_library`` (needs ``pip install ezdxf``, a
dev-only dependency). It records ``symbols.json``, then writes the DXF and the PDF from it.
"""

import json
import math
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
OUTPUT = REPO / "illumenate_lighting/public/cad_toolkit/ilLumenate-lighting-symbols.dxf"
SYMBOLS_JSON = Path(__file__).resolve().parent / "symbols.json"
SCHEMA = "ilsymbols/1"
SYMBOL_SCALE = 48  # the library sheet shows plan symbols as on a 1/4" = 1'-0" plan
BYBLOCK = {"layer": "0", "color": 0, "linetype": "BYBLOCK"}


class Block:
	"""Records one block's primitives (paper or real inches, base point at 0,0) for ``symbols.json``.

	Primitives: ``line`` (a, b), ``circle`` (c, r), ``arc`` (c, r, start, end in degrees, counter-clockwise),
	``polyline`` (points, closed), ``fill`` (a solid closed polygon: points) and ``text`` (text, height,
	at, align ``middle_center``). Points are ``[x, y]``.
	"""

	def __init__(self):
		self.primitives = []

	def _add(self, kind, **values):
		self.primitives.append({"type": kind, **values})

	def line(self, a, b):
		self._add("line", a=list(a), b=list(b))

	def circle(self, r, c=(0, 0)):
		self._add("circle", c=list(c), r=r)

	def arc(self, r, start, end, c=(0, 0)):
		self._add("arc", c=list(c), r=r, start=start, end=end)

	def poly(self, points, closed=True):
		self._add("polyline", points=[list(point) for point in points], closed=closed)

	def rect(self, w, h, c=(0, 0)):
		x, y = c
		self.poly(
			[(x - w / 2, y - h / 2), (x + w / 2, y - h / 2), (x + w / 2, y + h / 2), (x - w / 2, y + h / 2)]
		)

	def fill(self, points):
		"""A solid fill over a closed polygon, outlined so it still reads on screens that hide fills."""
		self._add("fill", points=[list(point) for point in points])
		self.poly(points)

	def disc(self, r, c=(0, 0), start=0.0, end=360.0, steps=24):
		"""A solid disc, or a solid sector from START to END degrees (centre included)."""
		angles = [math.radians(start + (end - start) * i / steps) for i in range(steps + 1)]
		points = [(c[0] + r * math.cos(a), c[1] + r * math.sin(a)) for a in angles]
		if end - start < 360:
			points.append(c)
		self.fill(points[:-1] if end - start >= 360 else points)

	def text(self, value, height, at=(0, 0)):
		self._add("text", text=value, height=height, at=list(at), align="middle_center")

	def arrow(self, a, b, head):
		"""A line from A to B with a solid head at B."""
		self.line(a, b)
		angle = math.atan2(b[1] - a[1], b[0] - a[0])
		left = (b[0] - head * math.cos(angle - 0.45), b[1] - head * math.sin(angle - 0.45))
		right = (b[0] - head * math.cos(angle + 0.45), b[1] - head * math.sin(angle + 0.45))
		self.fill([b, left, right])


# --- Plan symbols (paper inches) ------------------------------------------------------------------
R = 0.125  # a downlight's radius: 1/4 in across on the sheet


def downlight(b):
	b.circle(R)


def downlight_square(b):
	b.rect(0.22, 0.22)


def pinhole(b):
	b.circle(0.08)
	b.disc(0.03)


def wall_wash(b):
	b.circle(R)
	b.arc(0.17, 35, 145)  # the wash faces the wall above the symbol


def adjustable(b):
	b.circle(R)
	b.arrow((0, 0), (0.2, 0.0), 0.05)


def wet_location(b):
	b.circle(R)
	b.text("W", 0.08)


def emergency_downlight(b):
	b.circle(R)
	b.disc(R, start=90, end=270)


def cylinder(b):
	b.circle(R)
	b.circle(0.085)


def pendant(b):
	b.circle(R)
	b.disc(0.035)


def chandelier(b):
	b.circle(0.16)
	b.circle(0.045)
	for i in range(6):
		a = math.radians(i * 60 + 90)
		b.line((0.045 * math.cos(a), 0.045 * math.sin(a)), (0.16 * math.cos(a), 0.16 * math.sin(a)))


def surface_ceiling(b):
	b.circle(R)
	b.line((-R, 0), (R, 0))
	b.line((0, -R), (0, R))


def fan_light(b):
	b.circle(0.05)
	for i in range(4):
		a = math.radians(i * 90 + 45)
		c, s = math.cos(a), math.sin(a)
		inner, outer, half = 0.06, 0.24, 0.025
		b.poly(
			[
				(inner * c - half * s, inner * s + half * c),
				(outer * c - half * s, outer * s + half * c),
				(outer * c + half * s, outer * s - half * c),
				(inner * c + half * s, inner * s - half * c),
			]
		)


def track_head(b):
	b.circle(0.05)
	b.fill([(0.05, 0.0), (0.18, 0.07), (0.18, -0.07)])


def accent(b):
	b.circle(0.08)
	b.arrow((0, 0), (0.18, 0.12), 0.05)


def sconce(b):
	b.line((-0.2, 0), (0.2, 0))  # the wall face; the base point is on it
	b.arc(0.12, 180, 360)
	b.line((-0.12, 0), (0.12, 0))


def sconce_up_down(b):
	sconce(b)
	b.text("UD", 0.035, at=(0, -0.055))


def step_light(b):
	b.line((-0.2, 0), (0.2, 0))
	b.rect(0.2, 0.08, c=(0, -0.04))
	for x in (-0.05, 0.0, 0.05):
		b.line((x, -0.015), (x, -0.065))


def vanity(b):
	b.line((-0.3, 0), (0.3, 0))
	b.rect(0.44, 0.07, c=(0, -0.035))
	for x in (-0.14, 0.0, 0.14):
		b.circle(0.022, c=(x, -0.035))


def exit_sign(b):
	b.rect(0.34, 0.16)
	b.text("EXIT", 0.06, at=(0, 0.025))
	b.arrow((-0.08, -0.045), (0.08, -0.045), 0.03)


def emergency_unit(b):
	b.line((-0.2, 0), (0.2, 0))
	b.rect(0.26, 0.1, c=(0, -0.05))
	b.circle(0.04, c=(-0.08, -0.14))
	b.circle(0.04, c=(0.08, -0.14))
	b.text("EM", 0.04, at=(0, -0.05))


def bollard(b):
	b.rect(0.2, 0.2)
	b.disc(0.06)


def in_grade(b):
	b.circle(0.11)
	b.poly([(0.0, 0.07), (0.065, -0.045), (-0.065, -0.045)])


def landscape_spot(b):
	b.circle(0.05)
	b.line((0.04, 0.03), (0.22, 0.12))
	b.line((0.04, -0.03), (0.22, -0.12))
	b.arc(0.25, -26, 26)


def path_light(b):
	b.circle(0.08)
	for i in range(8):
		a = math.radians(i * 45)
		b.line((0.1 * math.cos(a), 0.1 * math.sin(a)), (0.15 * math.cos(a), 0.15 * math.sin(a)))


def flood(b):
	b.rect(0.12, 0.12)
	b.poly([(0.06, 0.04), (0.24, 0.11), (0.24, -0.11), (0.06, -0.04)], closed=False)


def pole(b):
	b.circle(0.06)
	b.line((0.06, 0), (0.18, 0))
	b.rect(0.12, 0.12, c=(0.24, 0))


def post_top(b):
	b.circle(0.12)
	b.rect(0.11, 0.11)


def underwater(b):
	b.circle(0.11)
	b.poly([(-0.08 + 0.02 * i, 0.02 * (1 if i % 2 else -1)) for i in range(9)], closed=False)


def linear_symbol(b):
	b.rect(0.5, 0.08)
	b.line((-0.25, 0), (0.25, 0))


def linear_cove(b):
	b.rect(0.5, 0.05)
	b.line((-0.25, -0.06), (0.25, -0.06))


def switch(b):
	b.text("S", 0.1)


def dimmer(b):
	b.text("S", 0.1, at=(-0.02, 0.0))
	b.text("D", 0.05, at=(0.05, -0.04))


def three_way(b):
	b.text("S", 0.1, at=(-0.02, 0.0))
	b.text("3", 0.05, at=(0.05, -0.04))


def keypad(b):
	b.rect(0.14, 0.22)
	for y in (0.06, 0.0, -0.06):
		b.rect(0.08, 0.03, c=(0, y))


def occupancy(b):
	b.circle(0.11)
	b.text("OS", 0.06)


def photocell(b):
	b.circle(0.11)
	b.text("PC", 0.06)


def junction_box(b):
	b.circle(0.11)
	b.text("J", 0.08)


def remote_driver(b):
	b.rect(0.24, 0.12)
	b.text("DRV", 0.05)


# --- Real-size blocks (true inches) ---------------------------------------------------------------


def troffer(w, h):
	def draw(b):
		b.rect(w, h)
		b.rect(w - 3, h - 3)
		b.line((-(w - 3) / 2, -(h - 3) / 2), ((w - 3) / 2, (h - 3) / 2))

	return draw


def strip(length, width=4.5):
	def draw(b):
		b.rect(length, width)
		b.line((-length / 2, 0), (length / 2, 0))

	return draw


def wrap(length):
	def draw(b):
		b.rect(length, 10)
		b.rect(length - 2, 6)

	return draw


def linear_pendant(length):
	def draw(b):
		b.rect(length, 3)
		for x in (-length / 2 + 6, length / 2 - 6):
			b.circle(1.0, c=(x, 0))
			b.line((x - 1.5, 0), (x + 1.5, 0))

	return draw


def slot(length):
	def draw(b):
		b.rect(length, 2.5)
		b.rect(length - 1, 1)

	return draw


def undercabinet(length):
	def draw(b):
		b.rect(length, 1.5)

	return draw


def round_trim(trim_dia, aperture_dia):
	def draw(b):
		b.circle(trim_dia / 2)
		b.circle(aperture_dia / 2)

	return draw


def high_bay_round(b):
	b.circle(8)
	b.circle(5)
	b.disc(1.0)


def high_bay_linear(b):
	b.rect(13, 48)
	for x in (-3.25, 3.25):
		b.rect(4.5, 44, c=(x, 0))


def track(length, heads):
	def draw(b):
		b.rect(length, 1.5)
		for i in range(heads):
			x = -length / 2 + length * (i + 0.5) / heads
			b.circle(1.5, c=(x, -3))
			b.line((x, -0.75), (x, -1.5))

	return draw


# (category, block name, description, draw)
PLAN = [
	("Recessed", "LTG-DL", "Recessed downlight, round", downlight),
	("Recessed", "LTG-DL-SQ", "Recessed downlight, square", downlight_square),
	("Recessed", "LTG-DL-PIN", "Pinhole / small aperture downlight", pinhole),
	("Recessed", "LTG-DL-WW", "Wall wash downlight (arc toward wall)", wall_wash),
	("Recessed", "LTG-DL-ADJ", "Adjustable / gimbal downlight (aim arrow)", adjustable),
	("Recessed", "LTG-DL-WET", "Wet location / shower downlight", wet_location),
	("Recessed", "LTG-DL-EM", "Downlight on emergency battery (half shaded)", emergency_downlight),
	("Ceiling", "LTG-CYL", "Surface cylinder", cylinder),
	("Ceiling", "LTG-PEND", "Pendant", pendant),
	("Ceiling", "LTG-CHAND", "Chandelier / multi-light pendant", chandelier),
	("Ceiling", "LTG-CEIL", "Surface ceiling / flush mount", surface_ceiling),
	("Ceiling", "LTG-FAN", "Ceiling fan with light", fan_light),
	("Ceiling", "LTG-TRACK-HD", "Track head (beam shows aim)", track_head),
	("Ceiling", "LTG-ACCENT", "Monopoint / accent (aim arrow)", accent),
	("Wall", "LTG-SCONCE", "Wall sconce (base point on wall face)", sconce),
	("Wall", "LTG-SCONCE-UD", "Up / down wall sconce", sconce_up_down),
	("Wall", "LTG-STEP", "Step / stair light", step_light),
	("Wall", "LTG-VANITY", "Vanity / bath bar", vanity),
	("Emergency", "LTG-EXIT", "Exit sign (arrow shows direction)", exit_sign),
	("Emergency", "LTG-EM-UNIT", "Emergency battery unit, two heads", emergency_unit),
	("Exterior", "LTG-BOLLARD", "Bollard", bollard),
	("Exterior", "LTG-INGRADE", "In-grade / well uplight", in_grade),
	("Exterior", "LTG-SPOT", "Landscape spot / accent", landscape_spot),
	("Exterior", "LTG-PATH", "Path / area light", path_light),
	("Exterior", "LTG-FLOOD", "Flood light (beam shows aim)", flood),
	("Exterior", "LTG-POLE", "Pole / area light on arm", pole),
	("Exterior", "LTG-POSTTOP", "Post top", post_top),
	("Exterior", "LTG-POOL", "Pool / underwater light", underwater),
	("Linear", "LTG-LIN", "Linear fixture, symbolic (not to scale)", linear_symbol),
	("Linear", "LTG-COVE", "Cove / indirect linear, symbolic", linear_cove),
	("Controls", "LTG-SW", "Switch", switch),
	("Controls", "LTG-SW-DIM", "Dimmer", dimmer),
	("Controls", "LTG-SW-3W", "Three-way switch", three_way),
	("Controls", "LTG-KEYPAD", "Keypad / scene control", keypad),
	("Controls", "LTG-OCC", "Occupancy / vacancy sensor", occupancy),
	("Controls", "LTG-PHOTO", "Photocell", photocell),
	("Controls", "LTG-JBOX", "Junction box", junction_box),
	("Controls", "LTG-DRIVER", "Remote driver / transformer", remote_driver),
]
REAL = [
	("Real size: troffers and panels", "LTG-TROFFER-2X4-R", "2 x 4 ft troffer / panel", troffer(24, 48)),
	("Real size: troffers and panels", "LTG-TROFFER-2X2-R", "2 x 2 ft troffer / panel", troffer(24, 24)),
	("Real size: troffers and panels", "LTG-TROFFER-1X4-R", "1 x 4 ft troffer / panel", troffer(12, 48)),
	("Real size: linear", "LTG-STRIP-4-R", "4 ft strip", strip(48)),
	("Real size: linear", "LTG-STRIP-8-R", "8 ft strip", strip(96)),
	("Real size: linear", "LTG-WRAP-4-R", "4 ft wraparound", wrap(48)),
	("Real size: linear", "LTG-LINPEND-4-R", "4 ft linear pendant (two suspensions)", linear_pendant(48)),
	("Real size: linear", "LTG-LINPEND-8-R", "8 ft linear pendant (two suspensions)", linear_pendant(96)),
	("Real size: linear", "LTG-SLOT-4-R", "4 ft recessed slot", slot(48)),
	("Real size: linear", "LTG-UNDERCAB-24-R", "24 in under-cabinet", undercabinet(24)),
	("Real size: round", "LTG-DL4-R", "4 in downlight, 5.5 in trim", round_trim(5.5, 4)),
	("Real size: round", "LTG-DL6-R", "6 in downlight, 7.5 in trim", round_trim(7.5, 6)),
	("Real size: industrial and track", "LTG-HIGHBAY-R", "Round high bay, 16 in", high_bay_round),
	("Real size: industrial and track", "LTG-HIGHBAY-LIN-R", "Linear high bay, 13 x 48 in", high_bay_linear),
	("Real size: industrial and track", "LTG-TRACK-4-R", "4 ft track with 3 heads", track(48, 3)),
	("Real size: industrial and track", "LTG-TRACK-8-R", "8 ft track with 4 heads", track(96, 4)),
]


DOC = [
	"The ilLumenate lighting symbols: one record per block of ilLumenate-lighting-symbols.dxf, written by",
	"tools/cad_toolkit/symbols/build_symbol_library.py. The DXF and ilLumenate-lighting-symbols.pdf are drawn",
	"from these primitives. Units are inches with the base point at 0,0: paper inches for size_rule symbol",
	"(insert at the drawing's symbol scale), true inches for size_rule real (insert at scale 1). Angles are",
	"degrees, arcs counter-clockwise from start to end; text is centred on at, height is the cap height.",
]


def record():
	"""The ``ilsymbols/1`` document: every block's primitives, in sheet order."""
	symbols = []
	for size_rule, rows in (("symbol", PLAN), ("real", REAL)):
		for category, name, description, draw in rows:
			block = Block()
			draw(block)
			symbols.append(
				{
					"name": name,
					"category": category,
					"description": description,
					"size_rule": size_rule,
					"units": "in",
					"primitives": block.primitives,
				}
			)
	return {"schema": SCHEMA, "_doc": DOC, "units": "in", "symbol_scale": SYMBOL_SCALE, "symbols": symbols}


def dumps(library):
	"""``symbols.json`` text: tab-indented, one primitive per line (floats keep full precision)."""

	def one(value):
		return json.dumps(value, ensure_ascii=False)

	lines = ["{"]
	for key in ("schema", "_doc", "units", "symbol_scale"):
		if key == "_doc":
			lines.append('\t"_doc": [')
			lines.extend(f"\t\t{one(line)}," for line in library["_doc"][:-1])
			lines.append(f"\t\t{one(library['_doc'][-1])}")
			lines.append("\t],")
		else:
			lines.append(f"\t{one(key)}: {one(library[key])},")
	lines.append('\t"symbols": [')
	for index, symbol in enumerate(library["symbols"]):
		lines.append("\t\t{")
		for key in ("name", "category", "description", "size_rule", "units"):
			lines.append(f"\t\t\t{one(key)}: {one(symbol[key])},")
		lines.append('\t\t\t"primitives": [')
		primitives = symbol["primitives"]
		for position, primitive in enumerate(primitives):
			comma = "," if position < len(primitives) - 1 else ""
			lines.append(f"\t\t\t\t{one(primitive)}{comma}")
		lines.append("\t\t\t]")
		lines.append("\t\t}" + ("," if index < len(library["symbols"]) - 1 else ""))
	lines.append("\t]")
	lines.append("}")
	return "\n".join(lines) + "\n"


def load(path=SYMBOLS_JSON):
	library = json.loads(Path(path).read_text(encoding="utf-8"))
	if library.get("schema") != SCHEMA:
		raise ValueError(f"{path} is not {SCHEMA}")
	return library


def add_primitive(block, primitive):
	"""Draw one ``symbols.json`` primitive into an ezdxf block layout (layer 0, ByBlock)."""
	from ezdxf.enums import TextEntityAlignment

	kind = primitive["type"]
	if kind == "line":
		block.add_line(primitive["a"], primitive["b"], dxfattribs=BYBLOCK)
	elif kind == "circle":
		block.add_circle(primitive["c"], primitive["r"], dxfattribs=BYBLOCK)
	elif kind == "arc":
		block.add_arc(
			primitive["c"], primitive["r"], primitive["start"], primitive["end"], dxfattribs=BYBLOCK
		)
	elif kind == "polyline":
		block.add_lwpolyline(primitive["points"], close=primitive["closed"], dxfattribs=BYBLOCK)
	elif kind == "fill":
		hatch = block.add_hatch(dxfattribs=BYBLOCK)
		hatch.set_solid_fill(color=0)
		hatch.paths.add_polyline_path(primitive["points"], is_closed=True)
	elif kind == "text":
		if primitive.get("align", "middle_center") != "middle_center":
			raise ValueError(f"unsupported text alignment {primitive['align']!r}")
		block.add_text(
			primitive["text"], height=primitive["height"], dxfattribs={**BYBLOCK, "style": "Standard"}
		).set_placement(primitive["at"], align=TextEntityAlignment.MIDDLE_CENTER)
	else:
		raise ValueError(f"unknown primitive {kind!r}")


def build(path=OUTPUT, library=None):
	"""Write the DXF from ``library`` (``symbols.json`` when omitted): the blocks and the labelled sheet."""
	import ezdxf
	from ezdxf.enums import TextEntityAlignment

	library = library or load()
	symbols = library["symbols"]
	by_rule = {
		size_rule: [
			(symbol["category"], symbol["name"], symbol["description"])
			for symbol in symbols
			if symbol["size_rule"] == size_rule
		]
		for size_rule in ("symbol", "real")
	}
	doc = ezdxf.new("R2010", setup=True)
	doc.header["$INSUNITS"] = 1  # inches
	doc.header["$MEASUREMENT"] = 0
	doc.layers.add("E-LITE-FIXT", color=2)  # the toolkit's fixture layer
	doc.layers.add("LIB-ANNO", color=7)  # library sheet labels, not part of any block
	for symbol in symbols:
		block = doc.blocks.new(name=symbol["name"])
		for primitive in symbol["primitives"]:
			add_primitive(block, primitive)
	msp = doc.modelspace()
	label = {"layer": "LIB-ANNO", "style": "Standard"}

	def write(value, height, at, align=TextEntityAlignment.LEFT):
		msp.add_text(value, height=height, dxfattribs=label).set_placement(at, align=align)

	write("ilLumenate lighting symbol library", 24, (0, 0))
	notes = [
		"LTG-... plan symbols: paper size (1/4 in downlight), shown here at symbol scale 48 (1/4\" = 1'-0\"). Insert at your drawing's",
		"symbol scale. LTG-...-R blocks: true size in inches, insert at scale 1. All on layer 0 ByBlock: they take the insert's layer.",
		"ilLumenate toolkit: insert or paste one into your drawing, then ILTYPE Adopt (Size: Symbol for LTG-, Real for -R) to make it",
		"a fixture type with the manufacturer's data; ILTYPE Place, COPY or ARRAY place more. Plain DXF upload: put inserts of a block",
		"on layer ILM-FIX-<Type> (for example ILM-FIX-D1) matching a fixture type in your portal library.",
	]
	for i, note in enumerate(notes):
		write(note, 6, (0, -24 - 10 * i))

	y = -110.0
	for section, rows, scale, cell in (
		("Plan symbols", by_rule["symbol"], library.get("symbol_scale", SYMBOL_SCALE), 48.0),
		("Real-size blocks", by_rule["real"], 1, 132.0),
	):
		write(section, 16, (0, y))
		y -= 36
		categories = list(dict.fromkeys(row[0] for row in rows))
		for category in categories:
			write(category, 10, (0, y))
			y -= 24
			items = [row for row in rows if row[0] == category]
			columns = 6 if scale > 1 else 4
			height = max(_block_height(doc, name) * scale for _c, name, _d in items) + 34
			for index, (_category, name, description) in enumerate(items):
				x = (index % columns) * (cell * (3.0 if scale > 1 else 1.0)) + cell
				row_y = y - (index // columns) * height - height / 2 + 12
				msp.add_blockref(
					name, (x, row_y), dxfattribs={"layer": "E-LITE-FIXT", "xscale": scale, "yscale": scale}
				)
				bottom = row_y - _block_height(doc, name) * scale / 2 - 8
				write(name, 4.5, (x, bottom), TextEntityAlignment.TOP_CENTER)
				write(description, 3.2, (x, bottom - 7), TextEntityAlignment.TOP_CENTER)
			y -= height * math.ceil(len(items) / columns) + 12
		y -= 24
	doc.saveas(path)
	return path


def _block_height(doc, name):
	"""The height of a block's extents (paper or real inches)."""
	from ezdxf import bbox

	box = bbox.extents(doc.blocks.get(name), fast=True)
	return box.size.y if box.has_data else 1.0


def main():
	from tools.cad_toolkit.symbols import symbols_pdf

	SYMBOLS_JSON.write_text(dumps(record()), encoding="utf-8")
	library = load()
	print(SYMBOLS_JSON)
	print(build(OUTPUT, library))
	print(symbols_pdf.write(library))


if __name__ == "__main__":
	main()
