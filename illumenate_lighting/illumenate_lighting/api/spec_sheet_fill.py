"""Fill a generated spec sheet for one schedule line, on the server.

The generated spec sheets (n8n plus the PDF generator; plan 4.20) carry form fields:

- ``project_name``, ``fixture_type``, ``project_location`` (and, once the generator adds them,
  ``line_summary``, ``configured_part_number``, ``quantity``): one text field each with a widget
  on every page;
- ``step_N``: a radio group per Part Number Builder step. Its ``/Opt`` lists the option codes
  in order, and the widget states are their indexes (``/0``, ``/1``, ...), not the codes. A
  blank code is listed under its label (``None (Endcap)``, or ``Endcap`` on older sheets);
- ``display_step_N``: the code box above each step. A free Length has only this box;
- ``display_step_N_width`` and ``display_step_N_height``: an LED sheet's Coverage has these two
  boxes instead, with an X printed between them;
- the PDF Subject: a JSON list of highlight boxes ``{code, pageIndex, x, y, width, height,
  isRow}``, where ``code`` holds space-separated alternatives, each one ``<step>:<code>`` tag
  or several joined by ``+`` (all of them must be selected).

The full contract is ``docs/SPEC_SHEET_FORM_CONTRACT.md``.

``fill`` does on the server what ``webflow_scripts/configured-spec-sheet.html`` does in the
visitor's browser, then flattens the sheet so copies merged into one packet cannot share
field values. It needs only pypdf and has no Frappe lookups.
"""

import io
import json
import re

from illumenate_lighting.illumenate_lighting.api import pdf_scripts

TEXT_FIELDS = (
	"project_name",
	"fixture_type",
	"project_location",
	"line_summary",
	"configured_part_number",
	"quantity",
)
STEP_PREFIX = "step_"
DISPLAY_PREFIX = "display_step_"
# An LED sheet's Coverage (``36X48``) is typed into two boxes, in this order.
COVERAGE_PARTS = ("_width", "_height")
HIGHLIGHT_RGB = (1, 0.92, 0.25)
HIGHLIGHT_OPACITY = 0.3
# A blank selection's radio is named by its label (as the page script's optionFor).
BLANK_OPTIONS = ("", "none (endcap)", "endcap", "blank")
# "+" joins two tags only before "<step>:", so a code with a "+" (RGB+1840K) stays one tag.
_TAG_JOIN = re.compile(r"\+(?=[0-9a-z]+:)", re.IGNORECASE)
_VERSION_KEYWORD = re.compile(r"(?:^|[\s,;])ill-sheet:(\S+?)(?=$|[\s,;])")


def _writer(source):
	from pypdf import PdfWriter

	return PdfWriter(clone_from=io.BytesIO(source))


def _fields(writer):
	form = writer._root_object.get("/AcroForm")
	if not form:
		return {}
	form = form.get_object()
	fields = {}

	def walk(refs, prefix=""):
		for ref in refs or []:
			field = ref.get_object()
			name = field.get("/T")
			full = f"{prefix}.{name}" if prefix and name else (name or prefix)
			kids = field.get("/Kids") or []
			# A kid with its own /T is a child field; without it, a widget of this field.
			if any("/T" in kid.get_object() for kid in kids):
				walk(kids, full)
			elif full:
				fields[str(full)] = field

	walk(form.get("/Fields"))
	return fields


def _field_type(field):
	value = field.get("/FT")
	parent = field.get("/Parent")
	while value is None and parent is not None:
		parent = parent.get_object()
		value = parent.get("/FT")
		parent = parent.get("/Parent")
	return str(value or "")


def _options(field):
	return [str(option) for option in field.get("/Opt") or []]


def _subject_boxes(writer_or_reader):
	try:
		metadata = writer_or_reader.metadata or {}
		boxes = json.loads(metadata.get("/Subject") or "[]")
	except (ValueError, TypeError, AttributeError):
		return []
	return [box for box in boxes if isinstance(box, dict)] if isinstance(boxes, list) else []


def _highlight_style(boxes):
	if not boxes:
		return "none"
	tagged = any(":" in str(box.get("code") or "") for box in boxes)
	return "steps" if tagged else "rows"


def sheet_version(writer_or_reader, boxes=None):
	"""The sheet's contract version: a ``/Keywords`` token ``ill-sheet:<version>`` or a
	``/IllSheetVersion`` entry when the generator sets one, else ``inferred:<highlight style>``."""
	try:
		metadata = writer_or_reader.metadata or {}
	except (AttributeError, TypeError, ValueError):
		metadata = {}
	explicit = str(metadata.get("/IllSheetVersion") or "").strip()
	if explicit:
		return explicit
	found = _VERSION_KEYWORD.search(str(metadata.get("/Keywords") or ""))
	if found:
		return found.group(1)
	if boxes is None:
		boxes = _subject_boxes(writer_or_reader)
	return f"inferred:{_highlight_style(boxes)}"


def highlight_match(code, tokens):
	"""The first alternative of a box's ``code`` whose every tag is in ``tokens``, or None.

	``tokens``: lower-cased ``<step>:<code>`` tags. Ported from the page script's
	``highlightMatch``, except that a ``+`` inside a code (``2:RGB+1840K``) does not split it.
	"""
	for alternative in str(code or "").lower().split():
		if all(tag in tokens for tag in _TAG_JOIN.split(alternative)):
			return alternative
	return None


def option_index(options, code):
	"""The index of ``code`` among a radio's options (case-insensitive); a blank code picks the
	blank option (``None (Endcap)``, ``Endcap``). None when the sheet does not offer it."""
	code = str(code or "").strip().lower()
	for index, option in enumerate(options):
		text = str(option).strip().lower()
		if (code and text == code) or (not code and text in BLANK_OPTIONS):
			return index
	return None


def inspect(source):
	"""What a sheet offers the fill: its text fields, its steps and their codes, its highlight style."""
	from pypdf import PdfReader

	reader = PdfReader(io.BytesIO(source))
	info = {
		"has_form": False,
		"pages": len(reader.pages),
		"text_fields": [],
		"steps": {},
		"display_steps": [],
		"highlight_style": _highlight_style(_subject_boxes(reader)),
		"sheet_version": sheet_version(reader),
	}
	form = reader.trailer["/Root"].get("/AcroForm")
	if not form:
		return info
	fields = reader.get_fields() or {}
	info["has_form"] = bool(fields)
	for name, field in fields.items():
		kind = str(field.get("/FT") or "")
		if name.startswith(STEP_PREFIX):
			step = name[len(STEP_PREFIX) :]
			if kind == "/Btn":
				info["steps"][step] = _options(field)
			elif kind == "/Tx":
				info["steps"][step] = []
		elif name.startswith(DISPLAY_PREFIX):
			step = name[len(DISPLAY_PREFIX) :]
			for part in COVERAGE_PARTS:
				step = step.removesuffix(part)
			if step not in info["display_steps"]:
				info["display_steps"].append(step)
		elif kind == "/Tx":
			info["text_fields"].append(name)
	return info


def _widgets(field):
	return [kid.get_object() for kid in field.get("/Kids") or []] or [field]


def _page_of(writer, widget):
	for page in writer.pages:
		for annot in page.get("/Annots") or []:
			if annot.get_object() is widget:
				return page
	return None


def _append_content(writer, page, data):
	"""Draw ``data`` over the page. The page's own content is wrapped in q/Q once, so its graphics
	state cannot leak into what is drawn here."""
	from pypdf.generic import ArrayObject, DecodedStreamObject, NameObject

	def stream(raw):
		item = DecodedStreamObject()
		item.set_data(raw)
		return writer._add_object(item)

	contents = page.get("/Contents")
	if contents is None:
		existing = ArrayObject()
	else:
		resolved = contents.get_object()
		existing = ArrayObject(resolved) if isinstance(resolved, ArrayObject) else ArrayObject([contents])
	if not page.get("/IllWrapped"):
		existing = ArrayObject([stream(b"q\n"), *existing, stream(b"\nQ\n")])
		page[NameObject("/IllWrapped")] = NameObject("/true")
	page[NameObject("/Contents")] = ArrayObject([*existing, stream(data)])


def _resources(page, kind):
	from pypdf.generic import DictionaryObject, NameObject

	resources = page.get("/Resources")
	resources = resources.get_object() if resources is not None else DictionaryObject()
	page[NameObject("/Resources")] = resources
	entry = resources.get(kind)
	entry = entry.get_object() if entry is not None else DictionaryObject()
	resources[NameObject(kind)] = entry
	return entry


def _stamp_appearance(writer, page, widget, state, counter):
	"""Draw a widget's appearance for ``state`` into the page, where the widget sits.

	pypdf's own flattening draws radio groups with several options wrongly (only one-option
	groups showed as selected), so selected radios are drawn here before widgets are removed.
	"""
	from pypdf.generic import NameObject

	appearance = (widget.get("/AP") or {}).get("/N")
	appearance = appearance.get_object() if appearance is not None else None
	if appearance is None or state not in appearance:
		return False
	stream = appearance[state]
	stream_object = stream.get_object()
	x1, y1, x2, y2 = (float(value) for value in widget["/Rect"])
	bbox = [float(value) for value in stream_object.get("/BBox") or (0, 0, x2 - x1, y2 - y1)]
	scale_x = (x2 - x1) / ((bbox[2] - bbox[0]) or 1)
	scale_y = (y2 - y1) / ((bbox[3] - bbox[1]) or 1)
	name = f"/IllFill{counter}"
	reference = stream if hasattr(stream, "idnum") else writer._add_object(stream_object)
	_resources(page, "/XObject")[NameObject(name)] = reference
	offset_x = x1 - bbox[0] * scale_x
	offset_y = y1 - bbox[1] * scale_y
	_append_content(
		writer,
		page,
		f"q {scale_x:.6f} 0 0 {scale_y:.6f} {offset_x:.4f} {offset_y:.4f} cm {name} Do Q\n".encode(),
	)
	return True


def _draw_highlights(writer, boxes, tokens):
	"""Draw every box whose code matches ``tokens``: ``(boxes drawn, {matched alternative: count})``."""
	from pypdf.generic import DictionaryObject, FloatObject, NameObject

	drawn = 0
	tags = {}
	pages = list(writer.pages)
	by_page = {}
	for box in boxes:
		matched = highlight_match(box.get("code"), tokens)
		if matched is None:
			continue
		try:
			index = int(box.get("pageIndex") or 0)
			x, y = float(box["x"]), float(box["y"])
			width, height = float(box["width"]), float(box["height"])
		except (KeyError, TypeError, ValueError):
			continue
		page = pages[index] if 0 <= index < len(pages) else pages[0]
		tags[matched] = tags.get(matched, 0) + 1
		pad_x, pad_y = (0, 0.5) if box.get("isRow") else (2, 1.5)
		by_page.setdefault(id(page), (page, []))[1].append(
			(x - pad_x, y - pad_y, width + pad_x * 2, height + pad_y * 2)
		)
	red, green, blue = HIGHLIGHT_RGB
	for page, rects in by_page.values():
		state = DictionaryObject(
			{
				NameObject("/Type"): NameObject("/ExtGState"),
				NameObject("/ca"): FloatObject(HIGHLIGHT_OPACITY),
				NameObject("/CA"): FloatObject(HIGHLIGHT_OPACITY),
			}
		)
		_resources(page, "/ExtGState")[NameObject("/IllHighlight")] = writer._add_object(state)
		ops = [f"q /IllHighlight gs {red} {green} {blue} rg"]
		ops += [f"{x:.3f} {y:.3f} {w:.3f} {h:.3f} re f" for x, y, w, h in rects]
		ops.append("Q\n")
		_append_content(writer, page, "\n".join(ops).encode())
		drawn += len(rects)
	return drawn, dict(sorted(tags.items()))


def _remove_widgets(writer):
	from pypdf.generic import ArrayObject, NameObject

	for page in writer.pages:
		annots = page.get("/Annots")
		if annots is None:
			continue
		kept = ArrayObject(
			annot for annot in annots.get_object() if annot.get_object().get("/Subtype") != "/Widget"
		)
		if kept:
			page[NameObject("/Annots")] = kept
		else:
			del page[NameObject("/Annots")]
	root = writer._root_object
	if "/AcroForm" in root:
		del root[NameObject("/AcroForm")]


def fill(source, *, text=None, steps=None, display=None, title=None):
	"""Fill and flatten one generated spec sheet.

	``text``: values for the footer fields (and ``line_summary``); a field the sheet lacks is skipped.
	``steps``: ``{"1": "WL", "7": "216.0", "10": "", ...}``: a step's code, ``""`` for its blank
	option, or the free value of a step with no radio (a Length, or a Coverage ``36X48``).
	``display``: values for ``display_step_N`` boxes; by default each step's value upper-cased.

	Returns ``{pdf, has_form, selected, unmatched, missing_steps, highlights, highlight_tags,
	highlight_style, sheet_version}``. ``selected`` holds each step's code as the sheet has it
	(``""`` for a blank option); ``highlight_tags`` counts the boxes drawn per matched tag.
	A sheet without form fields comes back unchanged with ``has_form`` False.
	"""
	from pypdf import PdfReader
	from pypdf.generic import NameObject, TextStringObject

	text = {key: value for key, value in (text or {}).items() if value not in (None, "")}
	steps = {str(key): str(value).strip() for key, value in (steps or {}).items() if value is not None}
	pages_before = len(PdfReader(io.BytesIO(source)).pages)
	writer = _writer(source)
	fields = _fields(writer)
	boxes = _subject_boxes(writer)
	result = {
		"pdf": source,
		"has_form": bool(fields),
		"selected": {},
		"unmatched": {},
		"missing_steps": [],
		"highlights": 0,
		"highlight_tags": {},
		"highlight_style": _highlight_style(boxes),
		"sheet_version": sheet_version(writer, boxes),
	}
	if not fields:
		return result

	values = {}
	for name in TEXT_FIELDS:
		if name in text and name in fields:
			values[name] = str(text[name])

	shown = dict(display or {})
	stamps = 0
	for step, code in steps.items():
		field = fields.get(STEP_PREFIX + step)
		box = DISPLAY_PREFIX + step
		if field is None:
			# A free Length has no radio, only its box (the page script fills the box alone too).
			if box in fields and code:
				values[box] = str(shown.get(step, code)).upper()
				result["selected"][step] = code
			elif code and all(box + part in fields for part in COVERAGE_PARTS):
				sizes = str(shown.get(step, code)).upper().split("X")
				if len(sizes) == len(COVERAGE_PARTS):
					for part, size in zip(COVERAGE_PARTS, sizes, strict=True):
						values[box + part] = size
					result["selected"][step] = code
				else:
					result["unmatched"][step] = code
			elif code:
				result["missing_steps"].append(step)
			continue
		if _field_type(field) == "/Tx":
			if code:
				values[STEP_PREFIX + step] = code
			result["selected"][step] = code
		else:
			options = _options(field)
			index = option_index(options, code)
			if index is None:
				result["unmatched"][step] = code
				continue
			state = NameObject(f"/{index}")
			field[NameObject("/V")] = state
			for widget in _widgets(field):
				states = (widget.get("/AP") or {}).get("/N") or {}
				widget[NameObject("/AS")] = state if state in states else NameObject("/Off")
			result["selected"][step] = options[index] if code else ""
		if box in fields and code:
			values[box] = str(shown.get(step, result["selected"][step])).upper()

	# Draw every selected radio (including the series step the generator preselects).
	for name, field in fields.items():
		if not name.startswith(STEP_PREFIX) or _field_type(field) != "/Btn":
			continue
		state = field.get("/V")
		if not state or str(state) == "/Off":
			continue
		for widget in _widgets(field):
			if str(widget.get("/AS") or "") != str(state):
				continue
			page = _page_of(writer, widget)
			if page is not None:
				stamps += 1
				_stamp_appearance(writer, page, widget, state, stamps)

	# Keep what the generator already wrote (a preselected step's display box): flattening
	# removes every widget, so a value not drawn here would disappear.
	for name, field in fields.items():
		if name in values or _field_type(field) != "/Tx":
			continue
		current = field.get("/V")
		if current not in (None, ""):
			values[name] = str(current)

	if values:
		for page in writer.pages:
			if page.get("/Annots"):
				writer.update_page_form_field_values(page, values, auto_regenerate=False, flatten=True)

	# As the page script: every requested selection is a tag, a blank one as "<step>:".
	tokens = {f"{step}:{code}".lower() for step, code in steps.items()}
	if tokens and boxes:
		result["highlights"], result["highlight_tags"] = _draw_highlights(writer, boxes, tokens)

	_remove_widgets(writer)
	for page in writer.pages:
		if "/IllWrapped" in page:
			del page[NameObject("/IllWrapped")]
	writer.add_metadata({"/Subject": TextStringObject("")})
	if title:
		writer.add_metadata({"/Title": TextStringObject(title)})
	output = io.BytesIO()
	writer.write(output)
	# The generator's document JavaScript would make Frappe refuse to store the filled sheet.
	pdf = pdf_scripts.strip_javascript(output.getvalue())
	if len(PdfReader(io.BytesIO(pdf)).pages) != pages_before:
		raise ValueError("Filling the spec sheet changed its page count")
	result["pdf"] = pdf
	return result
