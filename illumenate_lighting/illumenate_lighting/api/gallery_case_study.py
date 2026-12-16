# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Pure case study for a Webflow Gallery (docs/WEBFLOW_GALLERY_SYNC.md, section 5.3).

A case study is a table of rows. A row is either a Group (a grid: how many columns and rows, and the column
widths) or an Element (a heading, text, quote or image). An element names its group and the column and row it
sits in; one with no group stands alone, full width. ERP holds the content; the grid is drawn by
public/js/case_study_layouts.js, both in the ERP preview and in the Webflow code embed. Takes plain dicts
only, no Frappe.
"""

import json
import re
from html import escape, unescape
from html.parser import HTMLParser

KINDS = ("Group", "Element")
TYPES = {"Heading": "heading", "Text": "text", "Quote": "quote", "Image": "image"}
TYPE_LABELS = tuple(TYPES)
COLUMN_CHOICES = (2, 3)
# Column widths for a two column group; a three column group is always equal thirds.
WIDTHS = {"25/75": (25, 75), "40/60": (40, 60), "50/50": (50, 50), "60/40": (60, 40), "75/25": (75, 25)}
WIDTH_LABELS = tuple(WIDTHS)
SPANS = {"Rest of columns": (True, False), "Rest of rows": (False, True), "Both": (True, True)}
SPAN_LABELS = tuple(SPANS)
MAX_GROUPS = 20

# Webflow limits worth a warning (a plain-text field and a multi-image field).
JSON_WARN_LENGTH = 9000
IMAGE_WARN_COUNT = 25

ALLOWED_TAGS = {"p", "br", "strong", "b", "em", "i", "u", "a", "ul", "ol", "li", "h3", "h4"}
VOID_TAGS = {"br"}
DROP_CONTENT = {"script", "style", "iframe", "object", "embed", "template", "noscript"}
SAFE_SCHEMES = ("https://", "http://", "mailto:", "tel:")


class _Cleaner(HTMLParser):
	"""Keeps a small allowlist of tags and only a safe `href`; everything else is dropped, its text kept."""

	def __init__(self):
		super().__init__(convert_charrefs=True)
		self.out: list[str] = []
		self.open: list[str] = []
		self.skip = 0

	def handle_starttag(self, tag, attrs):
		if tag in DROP_CONTENT:
			self.skip += 1
			return
		if self.skip or tag not in ALLOWED_TAGS:
			return
		if tag in VOID_TAGS:
			self.out.append(f"<{tag}>")
			return
		extra = ""
		if tag == "a":
			href = (dict(attrs).get("href") or "").strip()
			if href.lower().startswith(SAFE_SCHEMES):
				extra = f' href="{escape(href)}" target="_blank" rel="noopener"'
		self.open.append(tag)
		self.out.append(f"<{tag}{extra}>")

	def handle_endtag(self, tag):
		if tag in DROP_CONTENT:
			self.skip = max(0, self.skip - 1)
			return
		if self.skip or tag not in ALLOWED_TAGS or tag in VOID_TAGS or tag not in self.open:
			return
		while self.open:
			last = self.open.pop()
			self.out.append(f"</{last}>")
			if last == tag:
				break

	def handle_data(self, data):
		if not self.skip:
			self.out.append(escape(data, quote=False))

	def result(self) -> str:
		while self.open:
			self.out.append(f"</{self.open.pop()}>")
		return "".join(self.out)


def clean_html(html) -> str:
	"""The text of a block as safe HTML; "" when it has no visible text."""
	if not isinstance(html, str) or not html.strip():
		return ""
	parser = _Cleaner()
	parser.feed(html)
	parser.close()
	cleaned = parser.result().strip()
	visible = unescape(_strip_tags(cleaned)).replace("\xa0", " ").strip()
	return cleaned if visible else ""


def _strip_tags(value: str) -> str:
	out, inside = [], False
	for char in value:
		if char == "<":
			inside = True
		elif char == ">":
			inside = False
		elif not inside:
			out.append(char)
	return "".join(out)


_IMG_TAG = re.compile(r"<img\b[^>]*>", re.IGNORECASE)


def _attribute(tag: str, name: str) -> str:
	found = re.search(rf"""\b{name}\s*=\s*(["'])(.*?)\1""", tag, re.IGNORECASE | re.DOTALL)
	return unescape(found.group(2)).strip() if found else ""


_IMG_TAG = re.compile(r"<img\b[^>]*>", re.IGNORECASE)


def _attribute(tag: str, name: str) -> str:
	found = re.search(rf"""\b{name}\s*=\s*(["'])(.*?)\1""", tag, re.IGNORECASE | re.DOTALL)
	return unescape(found.group(2)).strip() if found else ""


def from_legacy_html(html) -> list[dict]:
	"""Rows for an old single rich text case study: each run of text is a standalone Text element and each
	picture in it a standalone Image element, in order. Used by the migration patch and the Webflow import."""
	html = html if isinstance(html, str) else ""
	rows, position = [], 0

	def add_text(chunk):
		if clean_html(chunk):
			rows.append({"kind": "Element", "element_type": "Text", "text": chunk.strip()})

	for match in _IMG_TAG.finditer(html):
		add_text(html[position : match.start()])
		source = _attribute(match.group(0), "src")
		if source:
			rows.append(
				{
					"kind": "Element",
					"element_type": "Image",
					"image": source,
					"alt_text": _attribute(match.group(0), "alt"),
				}
			)
		position = match.end()
	add_text(html[position:])
	return rows


def _text(value) -> str:
	return (value or "").strip() if isinstance(value, str) else ""


def _int(value, default=0) -> int:
	try:
		return int(str(value).strip())
	except (TypeError, ValueError):
		return default


def _kind(row) -> str:
	"""A row is an Element unless it says Group (an old or blank row counts as an Element)."""
	return "Group" if _text(row.get("kind")) == "Group" else "Element"


def _group_setup(row, ordinal: int) -> dict:
	"""The settings of a Group row. Its number is the one stored on the row, else its place among the groups."""
	columns = _int(row.get("group_columns"), 2)
	columns = columns if columns in COLUMN_CHOICES else 2
	rows = max(1, _int(row.get("group_rows"), 1))
	if columns == 2:
		widths = WIDTHS.get(_text(row.get("column_widths")), WIDTHS["50/50"])
	else:
		widths = (1, 1, 1)
	return {
		"no": _int(row.get("group_no")) or ordinal,
		"columns": columns,
		"rows": rows,
		"widths": list(widths),
	}


def _span(row, column: int, grid_row: int, setup: dict) -> tuple[int, int]:
	"""(colspan, rowspan) of an element: 1 each unless it spans the rest of the columns and/or rows."""
	across, down = SPANS.get(_text(row.get("element_span")), (False, False))
	return (
		setup["columns"] - column + 1 if across else 1,
		setup["rows"] - grid_row + 1 if down else 1,
	)


def _content(row, absolute, images):
	"""The element's own fields, or None when it has nothing to show. Pictures are appended to `images`."""
	kind = TYPES.get(_text(row.get("element_type")))
	if kind == "heading":
		value = _text(row.get("heading"))
		return {"type": kind, "heading": value} if value else None
	if kind == "text":
		value = clean_html(row.get("text"))
		return {"type": kind, "text": value} if value else None
	if kind == "quote":
		value = _text(row.get("quote"))
		if not value:
			return None
		return {"type": kind, "quote": value, "attribution": _text(row.get("quote_attribution"))}
	if kind == "image":
		url = _text(row.get("image"))
		if not url:
			return None
		images.append({"url": absolute(url), "alt": _text(row.get("alt_text"))})
		return {"type": kind, "images": [len(images) - 1]}
	return None


def group_setups(rows) -> dict:
	"""{group number: settings} for the Group rows, the first row winning when a number is repeated."""
	setups, ordinal = {}, 0
	for row in rows:
		if _kind(row) == "Group":
			ordinal += 1
			setup = _group_setup(row, ordinal)
			setups.setdefault(setup["no"], setup)
	return setups


def build(rows, absolute):
	"""{"blocks": [...], "images": [{url, alt}]} for the case study rows, or None when there are none.

	A block is a standalone element ({"kind": "item", "type", ...}) or a group ({"kind": "group", "columns",
	"rows", "widths", "items": [{"type", "col", "row", "colspan"?, "rowspan"?, ...}]}), in table order; a group
	sits where its Group row is. An image item lists its picture as a position in `images`, which holds the
	pictures of every element in table order (the Webflow `case-study-images` field holds them, so Webflow
	imports them). `absolute` turns an ERP file path into the public address Webflow can fetch.
	"""
	rows = [row for row in rows or [] if hasattr(row, "get")]
	setups = group_setups(rows)
	groups = {
		number: {
			"kind": "group",
			"columns": setup["columns"],
			"rows": setup["rows"],
			"widths": setup["widths"],
			"items": [],
		}
		for number, setup in setups.items()
	}
	blocks, images, placed, ordinal = [], [], set(), 0
	for row in rows:
		if _kind(row) == "Group":
			ordinal += 1
			number = _group_setup(row, ordinal)["no"]
			if number in groups and number not in placed:
				placed.add(number)
				blocks.append(groups[number])
			continue
		number = _int(row.get("element_group"))
		if number and number not in groups:
			continue
		content = _content(row, absolute, images)
		if content is None:
			continue
		if not number:
			blocks.append({"kind": "item", **content})
			continue
		setup = setups[number]
		column = min(max(1, _int(row.get("element_column"), 1)), setup["columns"])
		grid_row = min(max(1, _int(row.get("element_row"), 1)), setup["rows"])
		colspan, rowspan = _span(row, column, grid_row, setup)
		item = {**content, "col": column, "row": grid_row}
		if colspan > 1:
			item["colspan"] = colspan
		if rowspan > 1:
			item["rowspan"] = rowspan
		groups[number]["items"].append(item)
	blocks = [block for block in blocks if block["kind"] == "item" or block["items"]]
	return {"blocks": blocks, "images": images} if blocks else None


def to_json(case_study: dict | None) -> str:
	"""The `case-study-blocks` text: the blocks on one line, '' when there are none."""
	if not case_study:
		return ""
	return json.dumps(case_study["blocks"], ensure_ascii=False, separators=(",", ":"))


def _item_html(item, images) -> str:
	kind = item["type"]
	if kind == "heading":
		return f"<h3>{escape(item['heading'])}</h3>"
	if kind == "text":
		return item["text"]
	if kind == "quote":
		cite = f"<p>— {escape(item['attribution'])}</p>" if item.get("attribution") else ""
		return f"<blockquote><p>{escape(item['quote'])}</p>{cite}</blockquote>"
	image = images[item["images"][0]]
	return f'<figure><img src="{escape(image["url"])}" alt="{escape(image["alt"])}"></figure>'


def linear_html(case_study: dict | None) -> str:
	"""The case study as plain rich text (elements in reading order: row by row, column by column), for a
	Webflow collection that has no `case-study-blocks` field yet."""
	if not case_study:
		return ""
	images = case_study["images"]
	parts = []
	for block in case_study["blocks"]:
		if block["kind"] == "item":
			parts.append(_item_html(block, images))
			continue
		for item in sorted(block["items"], key=lambda i: (i["row"], i["col"])):
			parts.append(_item_html(item, images))
	return "".join(parts)


def problems(rows, is_public_file, is_image_type):
	"""(errors, warnings) for the case study rows, as plain messages. The two predicates are the readiness
	rules for a public file and an image type."""
	errors, warnings = [], []
	rows = [row for row in rows or [] if hasattr(row, "get")]
	setups = group_setups(rows)
	seen, ordinal = {}, 0
	for number, row in enumerate(rows, start=1):
		where = f"Case study row {number}"
		if _kind(row) == "Group":
			ordinal += 1
			setup = _group_setup(row, ordinal)
			if setup["no"] in seen:
				errors.append(f"{where}: group {setup['no']} is already used by row {seen[setup['no']]}.")
			seen.setdefault(setup["no"], number)
			if _int(row.get("group_rows"), 1) < 1:
				errors.append(f"{where}: a group needs at least 1 row.")
			continue
		kind = _text(row.get("element_type"))
		label = f"{where} ({kind or 'Element'})"
		if kind not in TYPES:
			errors.append(f"{where} needs an element type.")
			continue
		if kind == "Heading" and not _text(row.get("heading")):
			errors.append(f"{label} needs a heading.")
		if kind == "Text" and not clean_html(row.get("text")):
			errors.append(f"{label} needs text.")
		if kind == "Quote" and not _text(row.get("quote")):
			errors.append(f"{label} needs a quote.")
		if kind == "Image":
			url = _text(row.get("image"))
			if not url:
				errors.append(f"{label} needs an image.")
			elif not is_public_file(url):
				errors.append(f"{label} must use a public file, not a private one.")
			elif not is_image_type(url):
				errors.append(f"{label} must be a jpg, jpeg, png, webp or gif file.")
	_placement_problems(rows, setups, errors, warnings)
	built = build(rows, lambda url: url)
	if built:
		length = len(to_json(built))
		if length > JSON_WARN_LENGTH:
			warnings.append(
				f"The case study is {length} characters long; Webflow's text field may stop at 10,000. Shorten it if the sync fails."
			)
		if len(built["images"]) > IMAGE_WARN_COUNT:
			warnings.append(
				f"The case study has {len(built['images'])} pictures; Webflow's image field may stop at {IMAGE_WARN_COUNT}."
			)
	return errors, warnings


def _placement_problems(rows, setups, errors, warnings):
	"""Group references, positions, overlaps and the three column rule."""
	used = {number: {} for number in setups}  # number -> {(row, column): (start, span)} of the cells taken
	headings = {number: 0 for number in setups}
	for number, row in enumerate(rows, start=1):
		if _kind(row) == "Group":
			continue
		group = _int(row.get("element_group"))
		if not group:
			continue
		where = f"Case study row {number} ({_text(row.get('element_type')) or 'Element'})"
		setup = setups.get(group)
		if setup is None:
			errors.append(f"{where} is in group {group}, which does not exist.")
			continue
		column, grid_row = _int(row.get("element_column"), 1), _int(row.get("element_row"), 1)
		if not 1 <= column <= setup["columns"]:
			errors.append(
				f"{where}: group {group} has {setup['columns']} columns, so column {column} does not exist."
			)
			continue
		if not 1 <= grid_row <= setup["rows"]:
			errors.append(
				f"{where}: group {group} has {setup['rows']} rows, so row {grid_row} does not exist."
			)
			continue
		colspan, rowspan = _span(row, column, grid_row, setup)
		kind = _text(row.get("element_type"))
		if setup["columns"] == 3:
			if kind not in ("Image", "Heading"):
				errors.append(
					f"{where}: a group with 3 columns holds only images, and one heading across the top."
				)
			if kind == "Heading":
				headings[group] += 1
				if column != 1 or colspan != 3:
					errors.append(
						f"{where}: the heading of a 3 column group must start in column 1 and span the rest of the columns."
					)
				if headings[group] > 1:
					errors.append(f"{where}: a group with 3 columns has room for one heading only.")
		signature = (column, grid_row, colspan, rowspan)
		taken = used[group]
		for r in range(grid_row, grid_row + rowspan):
			for c in range(column, column + colspan):
				other = taken.get((r, c))
				if other and other != signature:
					errors.append(f"{where} overlaps another element in group {group} (row {r}, column {c}).")
					break
				taken[(r, c)] = signature
			else:
				continue
			break
	for number in setups:
		if not any(_int(r.get("element_group")) == number for r in rows if _kind(r) == "Element"):
			warnings.append(f"Group {number} has no elements, so it shows nothing.")
