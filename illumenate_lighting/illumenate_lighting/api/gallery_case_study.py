# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Pure case study blocks for a Webflow Gallery (docs/WEBFLOW_GALLERY_SYNC.md, section 5.3).

A case study is a table of blocks. Each block picks one layout and fills the slots that layout uses. ERP
holds the content; the layout itself is drawn by public/js/case_study_layouts.js, both in the ERP preview
and in the Webflow code embed. Takes plain dicts only, no Frappe.
"""

import json
import re
from html import escape, unescape
from html.parser import HTMLParser

# Select label -> (key, slots). Slots: which fields the layout uses and how the image sits.
#   images: how many pictures; side: "left" or "right" when the layout fixes it, "choose" when the row's Image
#   side applies (`default` is used when it is blank), None when there is no single image to place; width: the row's width applies (the image, or the text column for Image / Text / Image).
LAYOUTS = {
	"Text only": ("text", {"text": 1, "images": 0, "side": None, "width": False}),
	"Heading only": ("heading", {"heading": 1, "images": 0, "side": None, "width": False}),
	"Heading & Text + Image": (
		"heading-text-image",
		{"heading": 1, "text": 1, "images": 1, "side": "choose", "default": "left", "width": True},
	),
	"Image + Text": ("image-text", {"text": 1, "images": 1, "side": "left", "width": True}),
	"Text + Image": ("text-image", {"text": 1, "images": 1, "side": "right", "width": True}),
	"Full width image": ("wide-image", {"images": 1, "side": None, "width": True}),
	"Two images": ("two-images", {"images": 2, "side": None, "width": False}),
	"Three images": ("three-images", {"images": 3, "side": None, "width": False}),
	"Quote + Image": ("quote-image", {"quote": 1, "images": 1, "side": "choose", "default": "left", "width": True}),
	"Text + Image + Image": ("text-image-image", {"text": 1, "images": 2, "side": None, "width": True}),
	"Image / Text / Image": ("image-text-image", {"text": 1, "images": 2, "side": None, "width": True}),
	"Quote only": ("quote", {"quote": 1, "images": 0, "side": None, "width": False}),
}
LAYOUT_LABELS = tuple(LAYOUTS)
WIDTHS = (25, 33, 40, 50, 60, 65, 75, 100)
SIDES = ("Left", "Right")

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


def from_legacy_html(html) -> list[dict]:
	"""Block rows for an old single rich text case study: each run of text is a "Text only" block and each
	picture in it a "Full width image" block, in order. Used by the migration patch and the Webflow import."""
	html = html if isinstance(html, str) else ""
	rows, position = [], 0

	def add_text(chunk):
		if clean_html(chunk):
			rows.append({"layout": "Text only", "text": chunk.strip()})

	for match in _IMG_TAG.finditer(html):
		add_text(html[position : match.start()])
		source = _attribute(match.group(0), "src")
		if source:
			rows.append(
				{"layout": "Full width image", "image": source, "alt_text": _attribute(match.group(0), "alt")}
			)
		position = match.end()
	add_text(html[position:])
	return rows


def _text(value) -> str:
	return (value or "").strip() if isinstance(value, str) else ""


def _width(value, layout_key: str) -> int:
	try:
		width = int(str(value).strip().rstrip("%"))
	except (TypeError, ValueError):
		width = 0
	if width in WIDTHS:
		return width
	return 100 if layout_key == "wide-image" else 50


def build(rows, absolute):
	"""{"blocks": [...], "images": [{url, alt}]} for the case study rows, or None when there are none.

	Only the fields a layout uses are sent. A block lists its pictures as positions in `images`, which are
	the pictures of every block in order (the Webflow `case-study-images` field holds them, so Webflow
	imports them). `absolute` turns an ERP file path into the public address Webflow can fetch.
	"""
	blocks, images = [], []
	for row in rows or []:
		spec = LAYOUTS.get(row.get("layout"))
		if not spec:
			continue
		key, slots = spec
		block = {"layout": key}
		if slots.get("heading"):
			block["heading"] = _text(row.get("heading"))
		if slots.get("text"):
			block["text"] = clean_html(row.get("text"))
		if slots.get("quote"):
			block["quote"] = _text(row.get("quote"))
			block["attribution"] = _text(row.get("quote_attribution"))
		if slots["side"]:
			side = slots["side"]
			if side == "choose":
				chosen = _text(row.get("image_side"))
				side = chosen.lower() if chosen in SIDES else slots["default"]
			block["side"] = side
		if slots["width"]:
			block["width"] = _width(row.get("image_width"), key)
		block["images"] = []
		for image_field, alt_field in (
			("image", "alt_text"),
			("image_2", "alt_text_2"),
			("image_3", "alt_text_3"),
		)[: slots["images"]]:
			url = _text(row.get(image_field))
			if url:
				images.append({"url": absolute(url), "alt": _text(row.get(alt_field))})
				block["images"].append(len(images) - 1)
		blocks.append(block)
	return {"blocks": blocks, "images": images} if blocks else None


def to_json(case_study: dict | None) -> str:
	"""The `case-study-blocks` text: the blocks on one line, '' when there are none."""
	if not case_study:
		return ""
	return json.dumps(case_study["blocks"], ensure_ascii=False, separators=(",", ":"))


def linear_html(case_study: dict | None) -> str:
	"""The blocks as plain rich text (heading, text, quote, pictures in order), for a Webflow collection that
	has no `case-study-blocks` field yet."""
	if not case_study:
		return ""
	images = case_study["images"]
	parts = []
	for block in case_study["blocks"]:
		if block.get("heading"):
			parts.append(f"<h3>{escape(block['heading'])}</h3>")
		if block.get("text"):
			parts.append(block["text"])
		if block.get("quote"):
			cite = f"<p>— {escape(block['attribution'])}</p>" if block.get("attribution") else ""
			parts.append(f"<blockquote><p>{escape(block['quote'])}</p>{cite}</blockquote>")
		for index in block.get("images", []):
			image = images[index]
			parts.append(f'<figure><img src="{escape(image["url"])}" alt="{escape(image["alt"])}"></figure>')
	return "".join(parts)


def problems(rows, is_public_file, is_image_type):
	"""(errors, warnings) for the case study rows, as plain messages. The two predicates are the readiness
	rules for a public file and an image type."""
	errors, warnings = [], []
	for number, row in enumerate(rows or [], start=1):
		label = row.get("layout")
		spec = LAYOUTS.get(label)
		where = f"Case study block {number}"
		if not spec:
			errors.append(f"{where} has no layout.")
			continue
		_, slots = spec
		if slots.get("heading") and not _text(row.get("heading")):
			errors.append(f"{where} ({label}) needs a heading.")
		if slots.get("text") and not clean_html(row.get("text")):
			errors.append(f"{where} ({label}) needs text.")
		if slots.get("quote") and not _text(row.get("quote")):
			errors.append(f"{where} ({label}) needs a quote.")
		for index, field in enumerate(("image", "image_2", "image_3")[: slots["images"]], start=1):
			url = _text(row.get(field))
			name = "image" if slots["images"] == 1 else f"image {index}"
			if not url:
				errors.append(f"{where} ({label}) needs {'an' if name == 'image' else 'the'} {name}.")
			elif not is_public_file(url):
				errors.append(f"{where} {name} must be a public file, not a private one.")
			elif not is_image_type(url):
				errors.append(f"{where} {name} must be a jpg, jpeg, png, webp or gif file.")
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
