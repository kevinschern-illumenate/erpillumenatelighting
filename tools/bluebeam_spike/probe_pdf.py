"""Read-only probe of a Bluebeam Revu-marked-up PDF (draw-to-quote spike, WP 2.2-2.6).

Usage::

	python3 -m tools.bluebeam_spike.probe_pdf plan.pdf [--out report.json] [--lenient]

``probe(path_or_bytes)`` returns a JSON-safe dict: per page the MediaBox/CropBox, /UserUnit,
rotation, page label, the /VP viewports (BBox, Name, Measure) and every annotation with its standard
keys, its vertices, a computed length when a measure applies, and ``extra_keys`` (every key outside
the ISO 32000 annotation key set: candidates for Bluebeam private data such as custom columns).

The parsing lives in the app (``illumenate_lighting/illumenate_lighting/system_design/pdf_markups.py``),
shared with the portal's PDF ingest, so the spike measures exactly what the import reads. That
module documents the safety checks (strict parsing, encrypted files and document actions refused,
1-500 pages, 200 MB), the ISO 32000-1 §12.9 length formula and the viewport selection. It imports
nothing from Frappe, so this tool runs anywhere with Python 3.10+ and ``pypdf``.
"""

import argparse
import json
import sys
from pathlib import Path

if __package__ in (None, ""):
	# ``python3 tools/bluebeam_spike/probe_pdf.py``: make the repository root importable.
	sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from illumenate_lighting.illumenate_lighting.system_design import pdf_markups
from illumenate_lighting.illumenate_lighting.system_design.pdf_markups import (
	MAX_BYTES,
	MAX_PAGES,
	MEASURED_SUBTYPES,
	NON_MARKUP_SUBTYPES,
	STANDARD_ANNOT_KEYS,
	UNIT_TO_IN,
	PdfRefused,
	parse_length_text,
	path_length,
	polyline_length,
	scale,
	shoelace,
	summarise,
	to_json,
	unit_to_inches,
	viewport_for,
)

TOOL = "tools.bluebeam_spike.probe_pdf"


def probe(path_or_bytes, *, lenient=False):
	"""Probe a PDF and return a JSON-safe report. Raises ``PdfRefused`` if a safety check fails."""
	return pdf_markups.probe(path_or_bytes, lenient=lenient, tool=TOOL)


def main(argv=None):
	parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
	parser.add_argument("pdf", help="marked-up PDF to probe (never executed)")
	parser.add_argument("--out", help="write the JSON report here instead of stdout")
	parser.add_argument(
		"--lenient",
		action="store_true",
		help="if strict parsing fails, record why and retry non-strict (the portal would refuse it)",
	)
	args = parser.parse_args(argv)
	try:
		report = probe(args.pdf, lenient=args.lenient)
	except PdfRefused as exc:
		print(f"refused: {exc}", file=sys.stderr)
		return 2
	except OSError as exc:
		print(f"error: {exc}", file=sys.stderr)
		return 1
	payload = json.dumps(report, indent=2, ensure_ascii=False)
	if args.out:
		Path(args.out).write_text(payload + "\n", encoding="utf-8")
	else:
		print(payload)
	summary = report["summary"]
	print(
		f"{summary['pages']} page(s), {summary['annotations']} annotation(s), "
		f"{summary['measured_markups']} measured; viewports={summary['has_viewports']} "
		f"measures={summary['has_measures']} flattened_or_empty={summary['flattened_or_empty']} "
		f"errors={summary['errors']}",
		file=sys.stderr,
	)
	return 0


if __name__ == "__main__":
	sys.exit(main())
