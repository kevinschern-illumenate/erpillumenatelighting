"""Case study blocks: layouts, safe text, the Webflow payload, readiness and the child doctype (no Frappe)."""

import json
import unittest
from pathlib import Path

from illumenate_lighting.illumenate_lighting.api import gallery_case_study as cs
from illumenate_lighting.illumenate_lighting.api.gallery_projection import build_payload
from illumenate_lighting.illumenate_lighting.api.gallery_readiness import evaluate

DOCTYPES = Path(__file__).resolve().parents[2] / "illumenate_lighting" / "illumenate_lighting" / "doctype"
BASE = "https://app.example.test"


def absolute(url):
	return BASE + url


def row(layout, **fields):
	return {"layout": layout, **fields}


class CleanHtmlTest(unittest.TestCase):
	def test_keeps_basic_formatting_and_safe_links(self):
		out = cs.clean_html('<p>Hi <b>there</b> <a href="https://a.example/x?y=1&z=2">go</a></p>')
		self.assertEqual(
			out,
			'<p>Hi <b>there</b> <a href="https://a.example/x?y=1&amp;z=2" target="_blank" rel="noopener">go</a></p>',
		)

	def test_drops_scripts_styles_unsafe_links_attributes_and_wrappers(self):
		out = cs.clean_html(
			'<div class="ql-editor" onclick="x()"><p style="color:red" onmouseover="y()">A'
			'<script>alert(1)</script><style>p{}</style><a href="javascript:alert(1)">bad</a>'
			'<img src="/files/a.jpg"><iframe src="https://evil"></iframe></p></div>'
		)
		self.assertEqual(out, "<p>A<a>bad</a></p>")

	def test_escapes_text_and_closes_open_tags(self):
		self.assertEqual(cs.clean_html("<p>1 < 2 & <b>3"), "<p>1 &lt; 2 &amp; <b>3</b></p>")

	def test_no_visible_text_is_empty(self):
		for empty in (None, "", "  ", '<div class="ql-editor"><p><br></p></div>', "<p>&nbsp;</p>", 5):
			self.assertEqual(cs.clean_html(empty), "", repr(empty))


class BuildTest(unittest.TestCase):
	def test_no_rows_means_no_case_study(self):
		self.assertIsNone(cs.build([], absolute))
		self.assertIsNone(cs.build(None, absolute))
		self.assertIsNone(cs.build([{"layout": "Not a layout"}], absolute))

	def test_every_layout_sends_only_the_slots_it_uses(self):
		full = {
			"heading": "H", "text": "<p>T</p>", "quote": "Q", "quote_attribution": "A, B", "image": "/files/1.jpg",
			"alt_text": "one", "image_2": "/files/2.jpg", "alt_text_2": "two", "image_side": "Right", "image_width": "65",
		}
		got = {label: cs.build([row(label, **full)], absolute)["blocks"][0] for label in cs.LAYOUT_LABELS}
		self.assertEqual(got["Text only"], {"layout": "text", "text": "<p>T</p>", "images": []})
		self.assertEqual(got["Heading only"], {"layout": "heading", "heading": "H", "images": []})
		self.assertEqual(
			got["Heading & Text + Image"],
			{"layout": "heading-text-image", "heading": "H", "text": "<p>T</p>", "side": "right", "width": 65, "images": [0]},
		)
		# The layout's name fixes the side of these two, whatever Image side says.
		self.assertEqual(got["Image + Text"]["side"], "left")
		self.assertEqual(got["Text + Image"]["side"], "right")
		self.assertEqual(
			got["Full width image"], {"layout": "wide-image", "width": 65, "images": [0]}
		)
		self.assertEqual(
			got["Quote + Image"],
			{"layout": "quote-image", "quote": "Q", "attribution": "A, B", "side": "right", "width": 65, "images": [0]},
		)
		self.assertEqual(
			got["Image / Text / Image"],
			{"layout": "image-text-image", "text": "<p>T</p>", "width": 65, "images": [0, 1]},
		)
		self.assertEqual(got["Quote only"], {"layout": "quote", "quote": "Q", "attribution": "A, B", "images": []})

	def test_text_image_image_has_text_then_two_pictures_and_a_text_width(self):
		block = cs.build(
			[row("Text + Image + Image", text="<p>t</p>", image="/files/1.jpg", image_2="/files/2.jpg", image_width="40", heading="x")],
			absolute,
		)["blocks"][0]
		self.assertEqual(block, {"layout": "text-image-image", "text": "<p>t</p>", "width": 40, "images": [0, 1]})
		errors, _ = ProblemsTest().run_problems([row("Text + Image + Image", text="t", image="/files/1.jpg")])
		self.assertEqual(errors, ["Case study block 1 (Text + Image + Image) needs the image 2."])

	def test_two_and_three_images_rows(self):
		built = cs.build(
			[
				row("Two images", image="/files/1.jpg", alt_text="one", image_2="/files/2.jpg", image_3="/files/x.jpg", text="ignored"),
				row("Three images", image="/files/3.jpg", image_2="/files/4.jpg", image_3="/files/5.jpg", alt_text_3="five", image_width="25"),
			],
			absolute,
		)
		self.assertEqual(built["blocks"], [
			{"layout": "two-images", "images": [0, 1]},
			{"layout": "three-images", "images": [2, 3, 4]},
		])
		self.assertEqual([i["url"] for i in built["images"]], [BASE + f"/files/{n}.jpg" for n in (1, 2, 3, 4, 5)])
		self.assertEqual((built["images"][0]["alt"], built["images"][4]["alt"]), ("one", "five"))

	def test_pictures_are_listed_once_in_block_order(self):
		built = cs.build(
			[
				row("Image + Text", text="a", image="/files/a b.jpg", alt_text="A"),
				row("Text only", text="b"),
				row("Image / Text / Image", text="c", image="/files/1.jpg", image_2="/files/2.jpg"),
			],
			absolute,
		)
		self.assertEqual(
			built["images"],
			[
				{"url": BASE + "/files/a b.jpg", "alt": "A"},
				{"url": BASE + "/files/1.jpg", "alt": ""},
				{"url": BASE + "/files/2.jpg", "alt": ""},
			],
		)
		self.assertEqual([b["images"] for b in built["blocks"]], [[0], [], [1, 2]])

	def test_width_and_side_defaults(self):
		blocks = cs.build(
			[
				row("Image + Text", text="a", image="/files/a.jpg"),
				row("Full width image", image="/files/b.jpg"),
				row("Full width image", image="/files/b.jpg", image_width="63"),
				row("Quote + Image", quote="q", image="/files/c.jpg"),
			],
			absolute,
		)["blocks"]
		self.assertEqual([b.get("width") for b in blocks], [50, 100, 100, 50])
		self.assertEqual(blocks[3]["side"], "left")

	def test_a_blank_image_side_uses_the_layouts_usual_side(self):
		usual = {"Heading & Text + Image": "left", "Quote + Image": "left"}
		for label, side in usual.items():
			block = cs.build([row(label, heading="h", text="t", quote="q", image="/files/a.jpg")], absolute)["blocks"][0]
			self.assertEqual(block["side"], side, label)
			picked = "Left" if side == "right" else "Right"
			block = cs.build([row(label, heading="h", text="t", quote="q", image="/files/a.jpg", image_side=picked)], absolute)["blocks"][0]
			self.assertEqual(block["side"], picked.lower(), label)
		# No side at all for the layouts with no single image to place.
		for label in ("Text only", "Heading only", "Full width image", "Two images", "Three images", "Image / Text / Image", "Quote only"):
			block = cs.build([row(label, heading="h", text="t", quote="q", image="/files/a.jpg", image_2="/files/b.jpg", image_side="Right")], absolute)["blocks"][0]
			self.assertNotIn("side", block, label)

	def test_json_is_one_compact_line_and_empty_is_blank(self):
		built = cs.build([row("Heading only", heading="Café")], absolute)
		self.assertEqual(cs.to_json(built), '[{"layout":"heading","heading":"Café","images":[]}]')
		self.assertEqual(cs.to_json(None), "")

	def test_flat_html_for_a_collection_without_blocks(self):
		built = cs.build(
			[
				row("Heading & Text + Image", heading="Lobby <1>", text="<p>Warm</p>", image="/files/a.jpg", alt_text='Say "hi"'),
				row("Quote only", quote="Lovely", quote_attribution="Pat, Acme"),
			],
			absolute,
		)
		self.assertEqual(
			cs.linear_html(built),
			"<h3>Lobby &lt;1&gt;</h3><p>Warm</p>"
			f'<figure><img src="{BASE}/files/a.jpg" alt="Say &quot;hi&quot;"></figure>'
			"<blockquote><p>Lovely</p><p>— Pat, Acme</p></blockquote>",
		)
		self.assertEqual(cs.linear_html(None), "")


class LegacyTest(unittest.TestCase):
	def test_text_and_pictures_become_blocks_in_order(self):
		html = (
			'<p>First</p><p><img src="/files/szZMkBw.jpg" alt="Lobby &amp; stairs"></p>'
			"<p>Second</p><img src='https://cdn.example.test/a.png'>"
		)
		self.assertEqual(
			cs.from_legacy_html(html),
			[
				{"layout": "Text only", "text": "<p>First</p><p>"},
				{"layout": "Full width image", "image": "/files/szZMkBw.jpg", "alt_text": "Lobby & stairs"},
				{"layout": "Text only", "text": "</p><p>Second</p>"},
				{"layout": "Full width image", "image": "https://cdn.example.test/a.png", "alt_text": ""},
			],
		)

	def test_plain_text_empty_and_pictureless_cases(self):
		self.assertEqual(cs.from_legacy_html("<p>Only text</p>"), [{"layout": "Text only", "text": "<p>Only text</p>"}])
		self.assertEqual(cs.from_legacy_html(""), [])
		self.assertEqual(cs.from_legacy_html(None), [])
		self.assertEqual(cs.from_legacy_html("<p><br></p>"), [])
		self.assertEqual(cs.from_legacy_html('<img alt="no source">'), [])

	def test_the_converted_blocks_build_into_a_valid_case_study(self):
		rows = cs.from_legacy_html('<p>Hi</p><img src="/files/a.jpg">')
		built = cs.build(rows, absolute)
		self.assertEqual([b["layout"] for b in built["blocks"]], ["text", "wide-image"])
		self.assertEqual(built["blocks"][0]["text"], "<p>Hi</p>")
		self.assertEqual(built["blocks"][1]["width"], 100)


class ProblemsTest(unittest.TestCase):
	def run_problems(self, rows):
		public = lambda url: url.startswith("/files/")  # noqa: E731
		image = lambda url: url.lower().endswith((".jpg", ".png", ".gif"))  # noqa: E731
		return cs.problems(rows, public, image)

	def test_a_complete_case_study_has_no_problems(self):
		rows = [
			row("Image / Text / Image", text="t", image="/files/a.jpg", image_2="/files/b.png"),
			row("Heading & Text + Image", heading="h", text="t", image="/files/c.gif"),
			row("Quote only", quote="q"),
			row("Text only", text="t"),
			row("Heading only", heading="h"),
		]
		self.assertEqual(self.run_problems(rows), ([], []))

	def test_each_missing_slot_is_named(self):
		errors, _ = self.run_problems(
			[
				row("Text only"),
				row("Heading only"),
				row("Quote only"),
				row("Full width image"),
				row("Image / Text / Image", text="t", image="/files/a.jpg"),
				row(None),
			]
		)
		self.assertEqual(
			errors,
			[
				"Case study block 1 (Text only) needs text.",
				"Case study block 2 (Heading only) needs a heading.",
				"Case study block 3 (Quote only) needs a quote.",
				"Case study block 4 (Full width image) needs an image.",
				"Case study block 5 (Image / Text / Image) needs the image 2.",
				"Case study block 6 has no layout.",
			],
		)

	def test_two_and_three_images_need_every_picture(self):
		errors, _ = self.run_problems(
			[row("Two images", image="/files/a.jpg"), row("Three images", image="/files/a.jpg", image_3="/files/c.jpg")]
		)
		self.assertEqual(
			errors,
			[
				"Case study block 1 (Two images) needs the image 2.",
				"Case study block 2 (Three images) needs the image 2.",
			],
		)

	def test_images_must_be_public_images(self):
		errors, _ = self.run_problems(
			[
				row("Full width image", image="/private/files/a.jpg"),
				row("Full width image", image="/files/a.pdf"),
			]
		)
		self.assertEqual(
			errors,
			[
				"Case study block 1 image must be a public file, not a private one.",
				"Case study block 2 image must be a jpg, jpeg, png, webp or gif file.",
			],
		)

	def test_a_very_long_or_picture_heavy_case_study_warns(self):
		long_text = "<p>" + "x" * 9500 + "</p>"
		_, warnings = self.run_problems([row("Text only", text=long_text)])
		self.assertEqual(len(warnings), 1)
		self.assertIn("10,000", warnings[0])
		many = [row("Full width image", image=f"/files/{n}.jpg") for n in range(26)]
		_, warnings = self.run_problems(many)
		self.assertTrue(any("26 pictures" in w for w in warnings))


class IntegrationTest(unittest.TestCase):
	def gallery(self, **extra):
		return {"slug": "g", "name": "g", "gallery_title": "G", "gallery_images": [{"image": "/files/h.jpg"}], **extra}

	def test_the_payload_carries_the_case_study_only_when_there_are_rows(self):
		without = build_payload(self.gallery(), base_url=BASE, product_refs={})
		self.assertNotIn("case_study", without)
		self.assertEqual(without["case_study_html"], "")
		rows = [row("Image + Text", text="<p>Hi</p>", image="/files/a b.jpg", image_width="65")]
		with_rows = build_payload(self.gallery(case_study_blocks=rows), base_url=BASE, product_refs={})
		self.assertEqual(with_rows["case_study"]["blocks"][0]["width"], 65)
		self.assertEqual(with_rows["case_study"]["images"], [{"url": BASE + "/files/a%20b.jpg", "alt": ""}])
		self.assertIn("<p>Hi</p>", with_rows["case_study_html"])
		self.assertIn(BASE + "/files/a%20b.jpg", with_rows["case_study_html"])

	def test_an_unmigrated_rich_text_case_study_still_goes_out(self):
		payload = build_payload(self.gallery(case_study="<p>Old</p>"), base_url=BASE, product_refs={})
		self.assertEqual(payload["case_study_html"], "<p>Old</p>")
		self.assertNotIn("case_study", payload)

	def test_readiness_reports_block_problems_in_the_case_study_field(self):
		config = {"is_active": 1, "sync_enabled": 1, "collections": {"Galleries": "c"}}
		result = evaluate(
			self.gallery(case_study_blocks=[row("Text only")]), config=config, product_refs={}, active_series=set()
		)
		hits = [i for i in result["issues"] if i["field"] == "case_study_blocks"]
		self.assertEqual([i["message"] for i in hits], ["Case study block 1 (Text only) needs text."])


class DoctypeTest(unittest.TestCase):
	def load(self, folder):
		return json.loads((DOCTYPES / folder / f"{folder}.json").read_text())

	def test_child_doctype_matches_the_layout_table(self):
		doc = self.load("ill_child_gallery_case_study_block")
		fields = {f["fieldname"]: f for f in doc["fields"]}
		self.assertEqual(doc["istable"], 1)
		self.assertEqual(fields["layout"]["options"].split("\n"), list(cs.LAYOUT_LABELS))
		self.assertEqual(fields["image_side"]["options"].split("\n"), [""] + list(cs.SIDES))
		self.assertNotIn("default", fields["image_side"])
		self.assertEqual(fields["image_width"]["options"].split("\n"), [""] + [str(w) for w in cs.WIDTHS])
		self.assertEqual(
			set(fields),
			{"layout", "heading", "text", "quote", "quote_attribution", "image_column", "image", "alt_text",
			 "image_2", "alt_text_2", "image_3", "alt_text_3", "image_side", "image_width"},
		)

	def test_each_slot_shows_only_for_the_layouts_that_use_it(self):
		fields = {f["fieldname"]: f for f in self.load("ill_child_gallery_case_study_block")["fields"]}

		def shown(field):
			condition = fields[field]["depends_on"]
			return {label for label in cs.LAYOUT_LABELS if f"'{label}'" in condition}

		by_slot = {
			"heading": lambda s: s.get("heading"),
			"text": lambda s: s.get("text"),
			"quote": lambda s: s.get("quote"),
			"quote_attribution": lambda s: s.get("quote"),
			"image": lambda s: s["images"] >= 1,
			"image_2": lambda s: s["images"] >= 2,
			"alt_text_2": lambda s: s["images"] >= 2,
			"image_3": lambda s: s["images"] >= 3,
			"alt_text_3": lambda s: s["images"] >= 3,
			"alt_text": lambda s: s["images"] >= 1,
			"image_side": lambda s: s["side"] == "choose",
			"image_width": lambda s: s["width"],
		}
		for field, uses in by_slot.items():
			expected = {label for label, (_, slots) in cs.LAYOUTS.items() if uses(slots)}
			self.assertEqual(shown(field), expected, field)

	def test_the_gallery_has_the_table_and_its_modified_date_moved(self):
		doc = self.load("ill_webflow_gallery")
		fields = {f["fieldname"]: f for f in doc["fields"]}
		self.assertEqual(fields["case_study_blocks"]["options"], "ilL-Child-Gallery-Case-Study-Block")
		self.assertNotIn("case_study", fields)
		self.assertGreaterEqual(doc["modified"], "2026-12-16")


if __name__ == "__main__":
	unittest.main()
