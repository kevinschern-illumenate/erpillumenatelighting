"""Text that always fits its box on the brand labels (templates/labels/box_label.html and friends).

wkhtmltopdf can't shrink text to fit, and a long value must never push a box or the label
out of shape. So every value is set here, before rendering: measured with the real advance
widths of the print fonts (label_metrics.json), sized down from ``max_pt`` until it fits,
wrapped onto at most ``lines`` lines, and cut with an ellipsis at ``min_pt`` when it still
doesn't. The layout then draws it in a box of fixed size with ``overflow: hidden`` and
``white-space: nowrap``, so even a wrong guess here can only clip, never grow.

No Frappe imports: the label tests use this as is.
"""

import json
import re
from functools import lru_cache
from pathlib import Path

from markupsafe import Markup, escape

MM_PER_PT = 25.4 / 72
# Measured widths are a hair under what WebKit lays out (no kerning, rounding): keep a margin.
SAFETY = 0.95
ELLIPSIS = "…"
METRICS = Path(__file__).with_name("label_metrics.json")
FONTS = Path(__file__).resolve().parents[2] / "public" / "fonts" / "print"

# Face names the layouts use (CSS class f-<face>) -> print font file (printing.PRINT_FONTS).
FACES = {
	"poppins": "Poppins-Regular.ttf",
	"poppins-medium": "Poppins-Medium.ttf",
	"poppins-semibold": "Poppins-SemiBold.ttf",
	"manrope": "Manrope-Bold.ttf",
	"manrope-semibold": "Manrope-SemiBold.ttf",
	"manrope-medium": "Manrope-Medium.ttf",
}


@lru_cache(maxsize=1)
def _metrics():
	return json.loads(METRICS.read_text())


def _face(face):
	faces = _metrics()
	return faces.get(face) or faces["poppins-medium"]


def width_mm(text, pt, face="poppins-medium", track=0.0):
	"""Width of ``text`` set in ``face`` at ``pt``, with ``track`` em of letter spacing."""
	text = str(text or "")
	if not text:
		return 0.0
	metrics = _face(face)
	widths, default = metrics["w"], metrics["default"]
	units = sum(widths.get(str(ord(ch)), default) for ch in text)
	return (units / 1000 + track * len(text)) * pt * MM_PER_PT


def _tokens(text):
	"""Words split after hyphens and slashes, so part numbers can wrap at their separators."""
	out = []
	for index, word in enumerate(text.split(" ")):
		pieces = re.findall(r"[^-/]+[-/]*|[-/]+", word) or [word]
		for p, piece in enumerate(pieces):
			out.append((" " if index and not p else "") + piece)
	return out


def _wrap(text, room, pt, face, track):
	lines, line = [], ""
	for token in _tokens(text):
		candidate = line + token
		if width_mm(candidate, pt, face, track) <= room:
			line = candidate
			continue
		if line:
			lines.append(line)
		line = token.lstrip()
		while width_mm(line, pt, face, track) > room and len(line) > 1:
			# One token wider than the box (a long code with no separators): break it anywhere.
			cut = len(line) - 1
			while cut > 1 and width_mm(line[:cut], pt, face, track) > room:
				cut -= 1
			lines.append(line[:cut])
			line = line[cut:]
	if line:
		lines.append(line)
	return lines


def clip(text, room, pt, face="poppins-medium", track=0.0):
	"""``text`` cut to ``room`` mm with an ellipsis, or as is when it fits."""
	text = str(text or "")
	if width_mm(text, pt, face, track) <= room:
		return text
	while text and width_mm(text.rstrip(" -/,") + ELLIPSIS, pt, face, track) > room:
		text = text[:-1]
	return text.rstrip(" -/,") + ELLIPSIS if text else ELLIPSIS


def fit_text(
	value,
	width,
	height,
	max_pt,
	min_pt=None,
	face="poppins-medium",
	lines=1,
	leading=1.2,
	track=0.0,
	valign="top",
	step=0.25,
):
	"""Set ``value`` in a box ``width`` x ``height`` mm: ``{pt, lh, top, lines, html, clipped}``.

	The largest size from ``max_pt`` down to ``min_pt`` (in ``step`` pt) at which the text fits
	in at most ``lines`` lines. Past ``min_pt`` the last line ends in an ellipsis. ``lh`` is the
	line height in mm and ``top`` the offset in mm that places the block per ``valign``
	(top, middle or bottom); the layout adds it to the box's top and takes it off its height.
	"""
	text = " ".join(str(value if value is not None else "").split())
	min_pt = max_pt if min_pt is None else min(min_pt, max_pt)
	# One line must fit the box's height too: no taller than the box, never below min_pt.
	max_pt = max(min_pt, min(max_pt, int(height / (leading * MM_PER_PT) / step) * step))
	room = width * SAFETY
	if not text:
		return {
			"pt": max_pt,
			"lh": round(max_pt * leading * MM_PER_PT, 3),
			"top": 0,
			"lines": [],
			"html": "",
			"clipped": False,
		}
	pt, chosen, clipped = max_pt, None, False
	while True:
		lh = pt * leading * MM_PER_PT
		allowed = max(1, min(int(lines), int(height / lh + 1e-6)))
		wrapped = _wrap(text, room, pt, face, track)
		if len(wrapped) <= allowed:
			chosen = wrapped
			break
		if pt - step < min_pt - 1e-6:
			kept, pos = wrapped[: allowed - 1], 0
			for line in kept:  # each line is a run of the text: find where the last one ends
				pos = text.index(line, pos) + len(line)
			# The last line holds the rest of the text, cut at the box's edge.
			chosen = [*kept, clip(text[pos:].strip(), room, pt, face, track)]
			clipped = True
			break
		pt -= step
	lh = pt * leading * MM_PER_PT
	block = lh * len(chosen)
	top = {"middle": (height - block) / 2, "bottom": height - block}.get(valign, 0)
	html = Markup("<br>").join(escape(line) for line in chosen)
	return {
		"pt": round(pt, 2),
		"lh": round(lh, 3),
		"top": round(max(top, 0), 3),
		"lines": chosen,
		"html": html,
		"clipped": clipped,
	}


def build_metrics(folder=FONTS, out=METRICS):
	"""Rewrite label_metrics.json from the print fonts (run by hand after a font changes; needs fontTools)."""
	from fontTools.ttLib import TTFont

	faces = {}
	for face, filename in FACES.items():
		font = TTFont(str(Path(folder) / filename))
		scale = 1000 / font["head"].unitsPerEm
		hmtx = font["hmtx"]
		widths = {
			str(code): round(hmtx[glyph][0] * scale)
			for code, glyph in font.getBestCmap().items()
			if 0x20 <= code <= 0xFFFF
		}
		lower = [widths[str(code)] for code in range(ord("a"), ord("z") + 1) if str(code) in widths]
		upper = [widths[str(code)] for code in range(ord("A"), ord("Z") + 1) if str(code) in widths]
		# Unknown characters fall back to another font: count them as a wide capital.
		faces[face] = {"default": max(upper or lower or [600]), "w": widths}
	Path(out).write_text(json.dumps(faces, separators=(",", ":"), sort_keys=True))
	return faces
