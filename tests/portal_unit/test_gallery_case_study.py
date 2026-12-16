"""Case study: groups and elements, safe text, the Webflow payload, readiness and the child doctype (no Frappe)."""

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


def group(no, columns=2, rows=1, widths="", **fields):
	return {"kind": "Group", "group_no": no, "group_columns": str(columns), "group_rows": rows, "column_widths": widths, **fields}


def el(kind, group=0, column=1, row=1, span="", **fields):
	return {
		"kind": "Element",
		"element_type": kind,
		"element_group": str(group) if group else "",
		"element_column": str(column),
		"element_row": row,
		"element_span": span,
		**fields,
	}


def solo(kind, **fields):
	return el(kind, **fields)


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
		self.assertIsNone(cs.build([{"kind": "Element", "element_type": "Text", "text": ""}], absolute))
		self.assertIsNone(cs.build([group(1)], absolute))  # a group with nothing in it shows nothing

	def test_a_standalone_element_is_a_block_of_its_own(self):
		built = cs.build(
			[
				solo("Heading", heading=" Title "),
				solo("Text", text="<p>Hi</p>"),
				solo("Quote", quote="Q", quote_attribution="A, B"),
				solo("Image", image="/files/a b.jpg", alt_text="Lobby"),
			],
			absolute,
		)
		self.assertEqual(
			built["blocks"],
			[
				{"kind": "item", "type": "heading", "heading": "Title"},
				{"kind": "item", "type": "text", "text": "<p>Hi</p>"},
				{"kind": "item", "type": "quote", "quote": "Q", "attribution": "A, B"},
				{"kind": "item", "type": "image", "images": [0]},
			],
		)
		self.assertEqual(built["images"], [{"url": BASE + "/files/a b.jpg", "alt": "Lobby"}])

	def test_the_example_from_the_design(self):
		built = cs.build(
			[
				group(1, columns=2, rows=2),
				el("Heading", group=1, column=1, row=1, heading="Building the Holodeck Wall"),
				el("Text", group=1, column=1, row=1, text="<p>Washington Smart Home</p>"),
				el("Image", group=1, column=2, row=1, span="Rest of rows", image="/files/h.jpg"),
			],
			absolute,
		)
		self.assertEqual(
			built["blocks"],
			[
				{
					"kind": "group",
					"columns": 2,
					"rows": 2,
					"widths": [50, 50],
					"items": [
						{"type": "heading", "heading": "Building the Holodeck Wall", "col": 1, "row": 1},
						{"type": "text", "text": "<p>Washington Smart Home</p>", "col": 1, "row": 1},
						{"type": "image", "images": [0], "col": 2, "row": 1, "rowspan": 2},
					],
				}
			],
		)

	def test_column_widths_and_spans(self):
		built = cs.build(
			[
				group(1, columns=2, rows=3, widths="25/75"),
				group(2, columns=3, rows=1),
				el("Image", group=1, column=2, row=2, span="Both", image="/files/a.jpg"),
				el("Heading", group=2, column=1, row=1, span="Rest of columns", heading="H"),
				el("Image", group=2, column=3, row=1, span="Rest of rows", image="/files/b.jpg"),
			],
			absolute,
		)
		first, second = built["blocks"]
		self.assertEqual(first["widths"], [25, 75])
		self.assertEqual(first["items"][0], {"type": "image", "images": [0], "col": 2, "row": 2, "rowspan": 2})
		self.assertEqual(second["widths"], [1, 1, 1])
		self.assertEqual(second["items"][0]["colspan"], 3)
		self.assertNotIn("rowspan", second["items"][1])  # a one row group has nothing more to span
		# Both spans, from column 1 of a 2 column group, cover the whole grid.
		both = cs.build([group(1, rows=2), el("Image", group=1, span="Both", image="/files/a.jpg")], absolute)
		self.assertEqual((both["blocks"][0]["items"][0]["colspan"], both["blocks"][0]["items"][0]["rowspan"]), (2, 2))

	def test_a_group_sits_where_its_row_is_and_numbers_fall_back_to_the_order(self):
		built = cs.build(
			[
				solo("Text", text="<p>First</p>"),
				group(0, rows=1),  # no number stored: it is the first group
				el("Text", group=1, text="<p>In group</p>"),
				solo("Text", text="<p>Last</p>"),
			],
			absolute,
		)
		self.assertEqual([b["kind"] for b in built["blocks"]], ["item", "group", "item"])

	def test_elements_may_come_before_their_group_row(self):
		built = cs.build([el("Text", group=2, text="<p>Early</p>"), group(2)], absolute)
		self.assertEqual(built["blocks"][0]["items"][0]["text"], "<p>Early</p>")

	def test_positions_are_kept_inside_the_group(self):
		built = cs.build([group(1, rows=2), el("Text", group=1, column=3, row=9, text="<p>x</p>")], absolute)
		item = built["blocks"][0]["items"][0]
		self.assertEqual((item["col"], item["row"]), (2, 2))

	def test_an_element_of_a_missing_group_is_left_out(self):
		self.assertIsNone(cs.build([el("Text", group=7, text="<p>x</p>")], absolute))

	def test_pictures_are_listed_once_in_table_order_with_their_alt_text(self):
		built = cs.build(
			[
				group(1),
				solo("Image", image="/files/1.jpg", alt_text="one"),
				el("Image", group=1, image="/files/2.jpg"),
				solo("Image", image="/files/3.jpg", alt_text="three"),
			],
			absolute,
		)
		self.assertEqual([i["url"] for i in built["images"]], [BASE + f"/files/{n}.jpg" for n in (1, 2, 3)])
		group_block, first, second = built["blocks"]
		self.assertEqual(group_block["items"][0]["images"], [1])
		self.assertEqual((first["images"], second["images"]), ([0], [2]))

	def test_text_is_cleaned(self):
		built = cs.build([solo("Text", text='<p onclick="x()">Hi<script>1</script></p>')], absolute)
		self.assertEqual(built["blocks"][0]["text"], "<p>Hi</p>")

	def test_json_is_one_compact_line_and_empty_is_blank(self):
		self.assertEqual(cs.to_json(None), "")
		line = cs.to_json(cs.build([solo("Heading", heading="Á")], absolute))
		self.assertEqual(line, '[{"kind":"item","type":"heading","heading":"Á"}]')

	def test_flat_html_reads_row_by_row_for_a_collection_without_blocks(self):
		built = cs.build(
			[
				solo("Heading", heading="A & B"),
				group(1, rows=2),
				el("Image", group=1, column=2, row=1, image="/files/a.jpg", alt_text="x"),
				el("Text", group=1, column=1, row=2, text="<p>Second</p>"),
				el("Text", group=1, column=1, row=1, text="<p>First</p>"),
				solo("Quote", quote="Q", quote_attribution="Z"),
			],
			absolute,
		)
		html = cs.linear_html(built)
		self.assertEqual(
			html,
			"<h3>A &amp; B</h3><p>First</p>"
			f'<figure><img src="{BASE}/files/a.jpg" alt="x"></figure>'
			"<p>Second</p><blockquote><p>Q</p><p>— Z</p></blockquote>",
		)
		self.assertEqual(cs.linear_html(None), "")


class LegacyTest(unittest.TestCase):
	def test_text_and_pictures_become_elements_in_order(self):
		rows = cs.from_legacy_html(
			'<p>One</p><img src="/files/szZMkBw.jpg" alt="Lobby &amp; stairs"><p>Two</p>'
			'<img src="https://cdn.example.test/a.png">'
		)
		kinds = [(r["element_type"], r.get("image") or r.get("text")) for r in rows]
		self.assertEqual(
			kinds,
			[
				("Text", "<p>One</p>"),
				("Image", "/files/szZMkBw.jpg"),
				("Text", "<p>Two</p>"),
				("Image", "https://cdn.example.test/a.png"),
			],
		)
		self.assertEqual(rows[1]["alt_text"], "Lobby & stairs")
		self.assertTrue(all(r["kind"] == "Element" for r in rows))

	def test_plain_text_empty_and_pictureless_cases(self):
		self.assertEqual(cs.from_legacy_html(""), [])
		self.assertEqual(cs.from_legacy_html(None), [])
		self.assertEqual(cs.from_legacy_html("<p><br></p>"), [])
		self.assertEqual(
			cs.from_legacy_html("<p>Only</p>"), [{"kind": "Element", "element_type": "Text", "text": "<p>Only</p>"}]
		)
		self.assertEqual(cs.from_legacy_html('<img alt="no source">'), [])

	def test_the_converted_rows_build_into_a_valid_case_study(self):
		rows = cs.from_legacy_html('<p>Hi</p><img src="/files/a.jpg" alt="A">')
		built = cs.build(rows, absolute)
		self.assertEqual(
			built["blocks"],
			[{"kind": "item", "type": "text", "text": "<p>Hi</p>"}, {"kind": "item", "type": "image", "images": [0]}],
		)
		errors, _ = cs.problems(rows, lambda url: True, lambda url: True)
		self.assertEqual(errors, [])


class ProblemsTest(unittest.TestCase):
	def run_problems(self, rows, public=True, image=True):
		return cs.problems(rows, lambda url: public and "private" not in url, lambda url: image and url.endswith(".jpg"))

	def test_a_complete_case_study_has_no_problems(self):
		errors, warnings = self.run_problems(
			[
				solo("Heading", heading="H"),
				group(1, rows=2),
				el("Text", group=1, text="<p>t</p>"),
				el("Text", group=1, text="<p>again</p>"),  # stacking in a cell is fine
				el("Image", group=1, column=2, span="Rest of rows", image="/files/a.jpg"),
			]
		)
		self.assertEqual((errors, warnings), ([], []))

	def test_each_missing_piece_is_named(self):
		errors, _ = self.run_problems(
			[
				{"kind": "Element"},
				solo("Heading"),
				solo("Text", text="<p><br></p>"),
				solo("Quote"),
				solo("Image"),
			]
		)
		self.assertEqual(
			errors,
			[
				"Case study row 1 needs an element type.",
				"Case study row 2 (Heading) needs a heading.",
				"Case study row 3 (Text) needs text.",
				"Case study row 4 (Quote) needs a quote.",
				"Case study row 5 (Image) needs an image.",
			],
		)

	def test_images_must_be_public_images(self):
		errors, _ = self.run_problems([solo("Image", image="/private/files/a.jpg"), solo("Image", image="/files/a.pdf")])
		self.assertEqual(
			errors,
			[
				"Case study row 1 (Image) must use a public file, not a private one.",
				"Case study row 2 (Image) must be a jpg, jpeg, png, webp or gif file.",
			],
		)

	def test_group_references_and_positions_are_checked(self):
		errors, _ = self.run_problems(
			[
				group(1, columns=2, rows=1),
				el("Text", group=4, text="<p>x</p>"),
				el("Text", group=1, column=3, text="<p>x</p>"),
				el("Text", group=1, row=2, text="<p>x</p>"),
			]
		)
		self.assertEqual(
			errors,
			[
				"Case study row 2 (Text) is in group 4, which does not exist.",
				"Case study row 3 (Text): group 1 has 2 columns, so column 3 does not exist.",
				"Case study row 4 (Text): group 1 has 1 rows, so row 2 does not exist.",
			],
		)

	def test_overlaps_are_errors_but_the_same_cell_is_not(self):
		errors, _ = self.run_problems(
			[
				group(1, rows=2),
				el("Image", group=1, column=2, row=1, span="Rest of rows", image="/files/a.jpg"),
				el("Text", group=1, column=2, row=2, text="<p>under the picture</p>"),
				el("Text", group=1, column=1, row=1, text="<p>a</p>"),
				el("Heading", group=1, column=1, row=1, heading="same cell"),
			]
		)
		self.assertEqual(
			errors, ["Case study row 3 (Text) overlaps another element in group 1 (row 2, column 2)."]
		)

	def test_a_three_column_group_holds_images_and_one_heading_across_the_top(self):
		errors, _ = self.run_problems(
			[
				group(1, columns=3, rows=2),
				el("Heading", group=1, column=1, row=1, span="Rest of columns", heading="Row title"),
				el("Image", group=1, column=1, row=2, image="/files/a.jpg"),
				el("Image", group=1, column=2, row=2, image="/files/b.jpg"),
				el("Image", group=1, column=3, row=2, image="/files/c.jpg"),
			]
		)
		self.assertEqual(errors, [])
		errors, _ = self.run_problems(
			[
				group(1, columns=3, rows=3),
				el("Text", group=1, column=1, row=1, text="<p>no</p>"),
				el("Quote", group=1, column=2, row=1, quote="no"),
				el("Heading", group=1, column=2, row=2, heading="short"),
				el("Heading", group=1, column=1, row=3, span="Rest of columns", heading="two"),
			]
		)
		self.assertEqual(
			errors,
			[
				"Case study row 2 (Text): a group with 3 columns holds only images, and one heading across the top.",
				"Case study row 3 (Quote): a group with 3 columns holds only images, and one heading across the top.",
				"Case study row 4 (Heading): the heading of a 3 column group must start in column 1 and span the rest of the columns.",
				"Case study row 5 (Heading): a group with 3 columns has room for one heading only.",
			],
		)

	def test_repeated_group_numbers_and_empty_groups(self):
		errors, warnings = self.run_problems([group(1), group(1), group(2), el("Text", group=1, text="<p>x</p>")])
		self.assertEqual(errors, ["Case study row 2: group 1 is already used by row 1."])
		self.assertEqual(warnings, ["Group 2 has no elements, so it shows nothing."])

	def test_a_very_long_or_picture_heavy_case_study_warns(self):
		long_text = "<p>" + "x" * 9500 + "</p>"
		_, warnings = self.run_problems([solo("Text", text=long_text)])
		self.assertEqual(len(warnings), 1)
		self.assertIn("10,000", warnings[0])
		many = [solo("Image", image=f"/files/{n}.jpg") for n in range(26)]
		_, warnings = self.run_problems(many)
		self.assertTrue(any("26 pictures" in w for w in warnings))


class IntegrationTest(unittest.TestCase):
	def gallery(self, **extra):
		return {"slug": "g", "name": "g", "gallery_title": "G", "gallery_images": [{"image": "/files/h.jpg"}], **extra}

	def test_the_payload_carries_the_case_study_only_when_there_are_rows(self):
		without = build_payload(self.gallery(), base_url=BASE, product_refs={})
		self.assertNotIn("case_study", without)
		self.assertEqual(without["case_study_html"], "")
		rows = [group(1), el("Text", group=1, text="<p>Hi</p>"), el("Image", group=1, column=2, image="/files/a b.jpg")]
		with_rows = build_payload(self.gallery(case_study_blocks=rows), base_url=BASE, product_refs={})
		self.assertEqual(with_rows["case_study"]["blocks"][0]["kind"], "group")
		self.assertEqual(with_rows["case_study"]["images"], [{"url": BASE + "/files/a%20b.jpg", "alt": ""}])
		self.assertIn("<p>Hi</p>", with_rows["case_study_html"])
		self.assertIn(BASE + "/files/a%20b.jpg", with_rows["case_study_html"])

	def test_an_unmigrated_rich_text_case_study_still_goes_out(self):
		payload = build_payload(self.gallery(case_study="<p>Old</p>"), base_url=BASE, product_refs={})
		self.assertEqual(payload["case_study_html"], "<p>Old</p>")
		self.assertNotIn("case_study", payload)

	def test_readiness_reports_problems_in_the_case_study_field(self):
		config = {"is_active": 1, "sync_enabled": 1, "collections": {"Galleries": "c"}}
		result = evaluate(
			self.gallery(case_study_blocks=[solo("Text")]), config=config, product_refs={}, active_series=set()
		)
		hits = [i for i in result["issues"] if i["field"] == "case_study_blocks"]
		self.assertEqual([i["message"] for i in hits], ["Case study row 1 (Text) needs text."])


class DoctypeTest(unittest.TestCase):
	def load(self, folder):
		return json.loads((DOCTYPES / folder / f"{folder}.json").read_text())

	def fields(self):
		return {f["fieldname"]: f for f in self.load("ill_child_gallery_case_study_block")["fields"]}

	def test_child_doctype_matches_the_builder(self):
		doc = self.load("ill_child_gallery_case_study_block")
		fields = self.fields()
		self.assertEqual(doc["istable"], 1)
		self.assertEqual(fields["kind"]["options"].split("\n"), list(cs.KINDS))
		self.assertEqual(fields["element_type"]["options"].split("\n"), list(cs.TYPE_LABELS))
		self.assertEqual(fields["group_columns"]["options"].split("\n"), [str(n) for n in cs.COLUMN_CHOICES])
		self.assertEqual(fields["column_widths"]["options"].split("\n"), [""] + list(cs.WIDTH_LABELS))
		self.assertEqual(fields["element_span"]["options"].split("\n"), [""] + list(cs.SPAN_LABELS))
		self.assertEqual(
			fields["element_group"]["options"].split("\n"), [""] + [str(n) for n in range(1, cs.MAX_GROUPS + 1)]
		)
		self.assertEqual(fields["element_column"]["options"].split("\n"), ["1", "2", "3"])
		self.assertEqual(
			set(fields),
			{"kind", "group_no", "group_columns", "group_rows", "column_widths", "element_group", "element_type",
			 "position_column", "element_column", "element_row", "element_span", "content_section", "heading", "text",
			 "quote", "quote_attribution", "image", "alt_text"},
		)

	def test_each_field_shows_only_for_the_rows_that_use_it(self):
		fields = self.fields()
		group_only = ("group_no", "group_columns", "group_rows", "column_widths")
		for name in group_only:
			self.assertIn("doc.kind=='Group'", fields[name]["depends_on"], name)
		for name in ("element_group", "element_type", "heading", "text", "quote", "image"):
			self.assertIn("doc.kind!='Group'", fields[name]["depends_on"], name)
		for name, kind in (("heading", "Heading"), ("text", "Text"), ("quote", "Quote"), ("image", "Image"), ("alt_text", "Image")):
			self.assertIn(f"doc.element_type=='{kind}'", fields[name]["depends_on"], name)
		self.assertIn("group_columns!='3'", fields["column_widths"]["depends_on"])
		self.assertEqual(fields["group_no"]["read_only"], 1)

	def test_the_gallery_has_the_table_and_its_modified_date_moved(self):
		gallery = self.load("ill_webflow_gallery")
		fields = {f["fieldname"]: f for f in gallery["fields"]}
		self.assertEqual(fields["case_study_blocks"]["options"], "ilL-Child-Gallery-Case-Study-Block")
		self.assertNotIn("case_study", fields)
		self.assertGreaterEqual(gallery["modified"], "2026-12-16 17:00:00")


if __name__ == "__main__":
	unittest.main()
