"""Write ``ilLumenate-lighting-symbols.pdf`` from ``symbols.json``: one labelled cell per symbol.

The PDF is the symbol library for people without CAD (Bluebeam Revu users above all): the same
geometry as the DXF's blocks, grouped by category on letter landscape pages. Plan symbols (paper
inches) are enlarged by one factor for reading and each cell gives the true size on the printed sheet;
real-size blocks are scaled to fit their cell and each cell gives the real dimensions.

No dependency beyond the app's own minimal writer
(``illumenate_lighting.illumenate_lighting.system_design.simple_pdf``); the output has no timestamps, so
``tests/portal_unit/test_symbol_library.py`` compares the committed file with a fresh render.

Run: ``python3 -B -m tools.cad_toolkit.symbols.symbols_pdf`` (``build_symbol_library`` runs it too).
"""

import math
from pathlib import Path

from illumenate_lighting.illumenate_lighting.system_design import simple_pdf

REPO = Path(__file__).resolve().parents[3]
SYMBOLS_JSON = Path(__file__).resolve().parent / "symbols.json"
OUTPUT = REPO / "illumenate_lighting/public/cad_toolkit/ilLumenate-lighting-symbols.pdf"
TITLE = "ilLumenate lighting symbol library"
PAGE = simple_pdf.LETTER_LANDSCAPE
MARGIN = 36.0
COLUMNS = 5
CELL_W = (PAGE[0] - 2 * MARGIN) / COLUMNS
CELL_H = 140.0
BOX_W, BOX_H = CELL_W - 10, 84.0  # the drawing area at the top of a cell
POINTS_PER_IN = 72.0
MAX_ENLARGEMENT = 3.0
STROKE = 0.75
SECTIONS = (
	("symbol", "Plan symbols"),
	("real", "Real-size blocks"),
)


def _size(value):
	return f"{value:.2f}".rstrip("0").rstrip(".") if value < 10 else f"{value:.1f}".rstrip("0").rstrip(".")


def bounds(primitives):
	"""``(xmin, ymin, xmax, ymax)`` of a symbol's primitives in inches."""
	xs, ys = [], []

	def add(point):
		xs.append(point[0])
		ys.append(point[1])

	for primitive in primitives:
		kind = primitive["type"]
		if kind == "line":
			add(primitive["a"])
			add(primitive["b"])
		elif kind == "circle":
			(cx, cy), r = primitive["c"], primitive["r"]
			add((cx - r, cy - r))
			add((cx + r, cy + r))
		elif kind == "arc":
			(cx, cy), r = primitive["c"], primitive["r"]
			start, end = primitive["start"], primitive["end"]
			sweep = (end - start) % 360 or 360
			angles = [start, start + sweep]
			angles += [a for a in range(0, 720, 90) if start < a < start + sweep]
			for angle in angles:
				add((cx + r * math.cos(math.radians(angle)), cy + r * math.sin(math.radians(angle))))
		elif kind in ("polyline", "fill"):
			for point in primitive["points"]:
				add(point)
		elif kind == "text":
			size = primitive["height"] / simple_pdf.CAP_HEIGHT
			half = simple_pdf.text_width(primitive["text"], size) / 2
			x, y = primitive["at"]
			add((x - half, y - primitive["height"] / 2))
			add((x + half, y + primitive["height"] / 2))
	if not xs:
		return (0.0, 0.0, 0.0, 0.0)
	return (min(xs), min(ys), max(xs), max(ys))


def draw(page, primitives, origin, scale):
	"""Draw primitives on ``page`` with inch (0, 0) at ``origin`` and ``scale`` points per inch."""
	ox, oy = origin

	def at(point):
		return (ox + point[0] * scale, oy + point[1] * scale)

	for primitive in primitives:
		kind = primitive["type"]
		if kind == "line":
			page.line(at(primitive["a"]), at(primitive["b"]))
		elif kind == "circle":
			page.circle(at(primitive["c"]), primitive["r"] * scale)
		elif kind == "arc":
			page.arc(at(primitive["c"]), primitive["r"] * scale, primitive["start"], primitive["end"])
		elif kind == "polyline":
			page.polyline([at(point) for point in primitive["points"]], closed=primitive["closed"])
		elif kind == "fill":
			page.polygon_fill([at(point) for point in primitive["points"]])
		elif kind == "text":
			height = primitive["height"] * scale
			x, y = at(primitive["at"])
			page.text(x, y - height / 2, primitive["text"], height / simple_pdf.CAP_HEIGHT, align="center")
		else:
			raise ValueError(f"unknown primitive {kind!r}")


def plan_enlargement(symbols):
	"""One enlargement for every plan symbol: at most 3x, in half steps, so the largest fits its cell."""
	fit = MAX_ENLARGEMENT
	for symbol in symbols:
		if symbol["size_rule"] != "symbol":
			continue
		xmin, ymin, xmax, ymax = bounds(symbol["primitives"])
		w, h = (xmax - xmin) * POINTS_PER_IN, (ymax - ymin) * POINTS_PER_IN
		fit = min(fit, BOX_W / w if w else fit, BOX_H / h if h else fit)
	return max(0.5, math.floor(fit * 2) / 2)


class Sheet:
	def __init__(self, document):
		self.document = document
		self.page = None
		self.y = 0.0

	def new_page(self):
		self.page = self.document.add_page(PAGE)
		self.page.gray(0.0)
		self.page.line_width(STROKE)
		self.y = PAGE[1] - MARGIN

	def room(self, height):
		if self.page is None or self.y - height < MARGIN + 14:
			self.new_page()
			return True
		return False


def render(library):
	"""The symbol sheet as a :class:`simple_pdf.Document`."""
	symbols = library["symbols"]
	enlargement = plan_enlargement(symbols)
	document = simple_pdf.Document(title=TITLE)
	sheet = Sheet(document)
	sheet.new_page()
	page = sheet.page
	page.text(MARGIN, sheet.y - 18, TITLE, 18, "bold")
	sheet.y -= 30
	notes = [
		f"LTG-... plan symbols are drawn at plotted-sheet size (a downlight is 1/4 in across on the printed sheet). "
		f"Here they are enlarged {_size(enlargement)}x; each cell gives the true size on the sheet.",
		"LTG-...-R blocks are real size in inches (insert at scale 1); here each is scaled to fit its cell, with its "
		"real dimensions noted. A small cross marks each symbol's base point.",
		"The same geometry is in ilLumenate-lighting-symbols.dxf as blocks (layer 0, ByBlock) for AutoCAD and other "
		"CAD. In Bluebeam Revu, use these as the look of your IL Fixture Count tools (see the ilLumenate Bluebeam kit).",
	]
	for note in notes:
		for line in simple_pdf.wrap(note, 8, PAGE[0] - 2 * MARGIN):
			sheet.y -= 10.5
			page.text(MARGIN, sheet.y, line, 8)
	sheet.y -= 8
	for size_rule, section in SECTIONS:
		items = [symbol for symbol in symbols if symbol["size_rule"] == size_rule]
		if not items:
			continue
		heading = (
			f"{section} (enlarged {_size(enlargement)}x)"
			if size_rule == "symbol"
			else f"{section} (scaled to fit)"
		)
		sheet.room(26 + 20 + CELL_H)
		sheet.y -= 18
		sheet.page.text(MARGIN, sheet.y, heading, 13, "bold")
		sheet.y -= 8
		for category in dict.fromkeys(symbol["category"] for symbol in items):
			members = [symbol for symbol in items if symbol["category"] == category]
			sheet.room(20 + CELL_H)
			sheet.y -= 14
			sheet.page.text(MARGIN, sheet.y, category, 10, "bold")
			sheet.y -= 4
			for start in range(0, len(members), COLUMNS):
				if sheet.room(CELL_H):
					sheet.y -= 14
					sheet.page.text(MARGIN, sheet.y, f"{category} (continued)", 10, "bold")
					sheet.y -= 4
				for column, symbol in enumerate(members[start : start + COLUMNS]):
					cell(sheet.page, symbol, MARGIN + column * CELL_W, sheet.y, enlargement)
				sheet.y -= CELL_H
	total = len(document.pages)
	for number, each in enumerate(document.pages, start=1):
		each.text(
			PAGE[0] / 2,
			MARGIN / 2,
			f"{TITLE} - page {number} of {total} - drawn from symbols.json (ilsymbols/1)",
			7,
			align="center",
		)
	return document


def cell(page, symbol, left, top, enlargement):
	"""One symbol's cell: its drawing centred in the box, then name, description and size."""
	page.gray(0.82)
	page.line_width(0.4)
	page.rect(left + 2, top - CELL_H + 4, CELL_W - 4, CELL_H - 6)
	xmin, ymin, xmax, ymax = bounds(symbol["primitives"])
	w, h = xmax - xmin, ymax - ymin
	if symbol["size_rule"] == "symbol":
		scale = enlargement * POINTS_PER_IN
		if w * scale > BOX_W or h * scale > BOX_H:
			scale = min(BOX_W / w if w else scale, BOX_H / h if h else scale)
		size_note = f"On the sheet: {_size(w)} x {_size(h)} in"
	else:
		scale = min(BOX_W / w if w else 1.0, BOX_H / h if h else 1.0)
		size_note = f"Real size: {_size(w)} x {_size(h)} in (not to scale here)"
	box_cx, box_cy = left + CELL_W / 2, top - 8 - BOX_H / 2
	origin = (box_cx - (xmin + w / 2) * scale, box_cy - (ymin + h / 2) * scale)
	page.gray(0.6)
	page.line((origin[0] - 3, origin[1]), (origin[0] + 3, origin[1]))
	page.line((origin[0], origin[1] - 3), (origin[0], origin[1] + 3))
	page.gray(0.0)
	page.line_width(STROKE)
	draw(page, symbol["primitives"], origin, scale)
	y = top - 8 - BOX_H - 11
	page.text(left + CELL_W / 2, y, symbol["name"], 8, "bold", align="center")
	for line in simple_pdf.wrap(symbol["description"], 6.5, CELL_W - 12)[:2]:
		y -= 8.5
		page.text(left + CELL_W / 2, y, line, 6.5, align="center")
	page.gray(0.35)
	page.text(left + CELL_W / 2, top - CELL_H + 8, size_note, 6, align="center")
	page.gray(0.0)


def pdf_bytes(library):
	return render(library).to_bytes()


def write(library=None, path=OUTPUT):
	"""Write the PDF from ``library`` (``symbols.json`` when omitted); returns the path."""
	if library is None:
		from tools.cad_toolkit.symbols.build_symbol_library import load

		library = load(SYMBOLS_JSON)
	Path(path).write_bytes(pdf_bytes(library))
	return path


if __name__ == "__main__":
	print(write())
