# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""A minimal PDF 1.4 writer for line drawings and plain text, with no dependency.

Used for the lighting symbol sheet (``tools/cad_toolkit/symbols/symbols_pdf.py``) and the Bluebeam
kit's ``README.pdf`` (:mod:`.bluebeam_kit`). Content streams are written by hand: moveto / lineto,
arcs as cubic Beziers, closepath, fill, stroke, and Helvetica text through the standard Type1 font
objects (no embedded fonts). Output is deterministic: no dates, no random ids, fixed number formats.

Coordinates are PDF points (1/72 in) with the origin at the page's bottom left, y up.
"""

import math
import zlib

LETTER = (612.0, 792.0)
LETTER_LANDSCAPE = (792.0, 612.0)
FONTS = {"regular": ("F1", "Helvetica"), "bold": ("F2", "Helvetica-Bold")}
# Helvetica cap height, as a fraction of the font size (the AFM's CapHeight 718).
CAP_HEIGHT = 0.718

# Advance widths (1/1000 em) of printable ASCII, from the standard Helvetica AFMs.
_REGULAR = (
	"278 278 355 556 556 889 667 191 333 333 389 584 278 333 278 278 556 556 556 556 556 556 556 556 556 556 "
	"278 278 584 584 584 556 1015 667 667 722 722 667 611 778 722 278 500 667 556 833 722 778 667 778 722 "
	"667 611 722 667 944 667 667 611 278 278 278 469 556 333 556 556 500 556 556 278 556 556 222 222 500 222 "
	"833 556 556 556 556 333 500 278 556 500 722 500 500 500 334 260 334 584"
)
_BOLD = (
	"278 333 474 556 556 889 722 238 333 333 389 584 278 333 278 278 556 556 556 556 556 556 556 556 556 556 "
	"333 333 584 584 584 611 975 722 722 722 722 667 611 778 722 278 556 722 611 833 722 778 667 778 722 667 "
	"611 722 667 944 667 667 611 333 278 333 584 556 333 556 611 556 611 556 333 611 611 278 278 556 278 889 "
	"611 611 611 611 389 556 333 611 556 778 556 556 500 389 280 389 584"
)
WIDTHS = {
	"regular": {chr(32 + i): int(w) for i, w in enumerate(_REGULAR.split())},
	"bold": {chr(32 + i): int(w) for i, w in enumerate(_BOLD.split())},
}


def num(value):
	"""A number as PDF writes it: at most 3 decimals, no trailing zeros, never ``-0``."""
	text = f"{value:.3f}".rstrip("0").rstrip(".")
	return "0" if text in ("-0", "") else text


def encode_text(value):
	"""``value`` as a PDF literal string body in WinAnsiEncoding (cp1252), escaped."""
	data = str(value).encode("cp1252", errors="replace")
	return data.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def text_width(value, size, font="regular"):
	"""Width of ``value`` in points at ``size`` (unknown characters count as a digit)."""
	widths = WIDTHS[font]
	return sum(widths.get(char, 556) for char in str(value)) * size / 1000.0


def wrap(value, size, width, font="regular"):
	"""``value`` broken into lines no wider than ``width`` (a word longer than a line stays whole)."""
	lines = []
	for paragraph in str(value).split("\n"):
		line = ""
		for word in paragraph.split(" "):
			candidate = f"{line} {word}" if line else word
			if line and text_width(candidate, size, font) > width:
				lines.append(line)
				line = word
			else:
				line = candidate
		lines.append(line)
	return lines


def arc_segments(cx, cy, r, start, end):
	"""Cubic Bezier segments ``[(p1, p2, p3)]`` for a counter-clockwise arc from START to END degrees,
	plus its start point. Each segment spans at most 90 degrees."""
	sweep = (end - start) % 360.0 or 360.0
	count = max(1, math.ceil(sweep / 90.0 - 1e-9))
	step = math.radians(sweep / count)
	k = 4.0 / 3.0 * math.tan(step / 4.0)
	angle = math.radians(start)
	first = (cx + r * math.cos(angle), cy + r * math.sin(angle))
	segments = []
	for _ in range(count):
		a0, a1 = angle, angle + step
		p0 = (cx + r * math.cos(a0), cy + r * math.sin(a0))
		p3 = (cx + r * math.cos(a1), cy + r * math.sin(a1))
		p1 = (p0[0] - k * r * math.sin(a0), p0[1] + k * r * math.cos(a0))
		p2 = (p3[0] + k * r * math.sin(a1), p3[1] - k * r * math.cos(a1))
		segments.append((p1, p2, p3))
		angle = a1
	return first, segments


class Page:
	"""One page's content stream."""

	def __init__(self, width, height):
		self.width, self.height = float(width), float(height)
		self.ops = []

	def _op(self, *parts):
		self.ops.append(" ".join(parts).encode("ascii"))

	# --- State ---------------------------------------------------------------------------------
	def line_width(self, width):
		self._op(num(width), "w")

	def gray(self, stroke=0.0, fill=None):
		"""Stroke (and fill) gray level, 0 black to 1 white."""
		self._op(num(stroke), "G")
		self._op(num(stroke if fill is None else fill), "g")

	def save(self):
		self._op("q")

	def restore(self):
		self._op("Q")

	# --- Paths ---------------------------------------------------------------------------------
	def move_to(self, x, y):
		self._op(num(x), num(y), "m")

	def line_to(self, x, y):
		self._op(num(x), num(y), "l")

	def curve_to(self, p1, p2, p3):
		self._op(num(p1[0]), num(p1[1]), num(p2[0]), num(p2[1]), num(p3[0]), num(p3[1]), "c")

	def close(self):
		self._op("h")

	def stroke(self):
		self._op("S")

	def fill(self):
		self._op("f")

	def rect_path(self, x, y, w, h):
		self._op(num(x), num(y), num(w), num(h), "re")

	def arc_path(self, cx, cy, r, start, end, move=True):
		first, segments = arc_segments(cx, cy, r, start, end)
		if move:
			self.move_to(*first)
		else:
			self.line_to(*first)
		for p1, p2, p3 in segments:
			self.curve_to(p1, p2, p3)

	# --- Shapes (stroked) ----------------------------------------------------------------------
	def line(self, a, b):
		self.move_to(*a)
		self.line_to(*b)
		self.stroke()

	def circle(self, c, r):
		self.arc_path(c[0], c[1], r, 0.0, 360.0)
		self.close()
		self.stroke()

	def arc(self, c, r, start, end):
		self.arc_path(c[0], c[1], r, start, end)
		self.stroke()

	def polyline(self, points, closed=False):
		if not points:
			return
		self.move_to(*points[0])
		for point in points[1:]:
			self.line_to(*point)
		if closed:
			self.close()
		self.stroke()

	def polygon_fill(self, points):
		if not points:
			return
		self.move_to(*points[0])
		for point in points[1:]:
			self.line_to(*point)
		self.close()
		self.fill()

	def rect(self, x, y, w, h, fill=False):
		self.rect_path(x, y, w, h)
		self._op("f" if fill else "S")

	# --- Text ----------------------------------------------------------------------------------
	def text(self, x, y, value, size, font="regular", align="left"):
		"""One line of text with its baseline at Y; ALIGN left, center or right of X."""
		if align == "center":
			x -= text_width(value, size, font) / 2
		elif align == "right":
			x -= text_width(value, size, font)
		name = FONTS[font][0]
		self.ops.append(
			f"BT /{name} {num(size)} Tf {num(x)} {num(y)} Td (".encode("ascii")
			+ encode_text(value)
			+ b") Tj ET"
		)

	def content(self):
		"""The content stream bytes."""
		return b"\n".join(self.ops) + b"\n"


class Document:
	"""Pages in order; :meth:`to_bytes` writes the file."""

	def __init__(self, title=None):
		self.title = title
		self.pages = []

	def add_page(self, size=LETTER):
		page = Page(*size)
		self.pages.append(page)
		return page

	def to_bytes(self):
		objects = []  # object bodies; object n is objects[n - 1]

		def add(body):
			objects.append(body)
			return len(objects)

		catalog = add(None)
		pages = add(None)
		fonts = {
			key: add(
				f"<< /Type /Font /Subtype /Type1 /BaseFont /{base} /Encoding /WinAnsiEncoding >>".encode(
					"ascii"
				)
			)
			for key, (_name, base) in FONTS.items()
		}
		resources = " ".join(f"/{FONTS[key][0]} {ref} 0 R" for key, ref in fonts.items())
		kids = []
		for page in self.pages:
			data = zlib.compress(page.content(), 9)
			stream = add(
				f"<< /Length {len(data)} /Filter /FlateDecode >>\nstream\n".encode("ascii")
				+ data
				+ b"\nendstream"
			)
			kids.append(
				add(
					(
						f"<< /Type /Page /Parent {pages} 0 R /MediaBox [0 0 {num(page.width)} {num(page.height)}] "
						f"/Resources << /Font << {resources} >> >> /Contents {stream} 0 R >>"
					).encode("ascii")
				)
			)
		objects[catalog - 1] = f"<< /Type /Catalog /Pages {pages} 0 R >>".encode("ascii")
		objects[pages - 1] = (
			f"<< /Type /Pages /Kids [{' '.join(f'{kid} 0 R' for kid in kids)}] /Count {len(kids)} >>"
		).encode("ascii")
		info_parts = [b"/Producer (ilLumenate simple_pdf)"]
		if self.title:
			info_parts.append(b"/Title (" + encode_text(self.title) + b")")
		info = add(b"<< " + b" ".join(info_parts) + b" >>")

		out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
		offsets = []
		for index, body in enumerate(objects, start=1):
			offsets.append(len(out))
			out += f"{index} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
		xref = len(out)
		out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii")
		for offset in offsets:
			out += f"{offset:010d} 00000 n \n".encode("ascii")
		out += (
			f"trailer\n<< /Size {len(objects) + 1} /Root {catalog} 0 R /Info {info} 0 R >>\n"
			f"startxref\n{xref}\n%%EOF\n"
		).encode("ascii")
		return bytes(out)


class Flow:
	"""Text that flows down pages: headings, paragraphs, bullets and simple rows, with page numbers."""

	def __init__(self, document, size=LETTER, margin=54.0, footer=None):
		self.document, self.size, self.margin, self.footer = document, size, margin, footer
		self.width = size[0] - 2 * margin
		self.page = None
		self.y = 0.0
		self._new_page()

	def _new_page(self):
		self.page = self.document.add_page(self.size)
		self.page.gray(0.0)
		self.y = self.size[1] - self.margin

	def _room(self, height):
		if self.y - height < self.margin + 18:
			self._new_page()

	def keep(self, height):
		"""Start a new page unless ``height`` points still fit (keeps a heading with what follows)."""
		self._room(height)

	def space(self, height):
		self.y -= height

	def lines(self, lines, size, font="regular", indent=0.0, leading=1.3, first_prefix=None):
		for index, line in enumerate(lines):
			self._room(size * leading)
			self.y -= size * leading
			if first_prefix and index == 0:
				self.page.text(self.margin + indent - 10, self.y, first_prefix, size, font)
			self.page.text(self.margin + indent, self.y, line, size, font)

	def heading(self, value, size=14.0):
		self._room(size * 3)
		self.space(size * 0.6)
		self.lines(wrap(value, size, self.width, "bold"), size, "bold")
		self.space(size * 0.2)

	def paragraph(self, value, size=9.5, indent=0.0, font="regular"):
		self.lines(wrap(value, size, self.width - indent, font), size, font, indent)
		self.space(size * 0.35)

	def bullet(self, value, size=9.5, indent=14.0):
		self.lines(
			wrap(value, size, self.width - indent, "regular"), size, "regular", indent, first_prefix="-"
		)
		self.space(size * 0.15)

	def row(self, cells, widths, size=8.0, font="regular"):
		"""One table row: CELLS at column WIDTHS (points), each cell wrapped within its column."""
		wrapped = [wrap(cell, size, width - 6) for cell, width in zip(cells, widths, strict=True)]
		height = max(len(lines) for lines in wrapped) * size * 1.25
		self._room(height)
		x = self.margin
		for lines, width in zip(wrapped, widths, strict=True):
			y = self.y
			for line in lines:
				y -= size * 1.25
				self.page.text(x, y, line, size, font)
			x += width
		self.y -= height + size * 0.25

	def finish(self):
		"""Write the footer (``footer.format(page=, pages=)``) on every page; returns the document."""
		if self.footer:
			total = len(self.document.pages)
			for number, page in enumerate(self.document.pages, start=1):
				page.text(
					page.width / 2,
					self.margin / 2,
					self.footer.format(page=number, pages=total),
					7.5,
					align="center",
				)
		return self.document
