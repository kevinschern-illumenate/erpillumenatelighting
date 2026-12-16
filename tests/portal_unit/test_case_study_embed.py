"""The Webflow case study embed is generated from the one layout file; it must never drift from it."""

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def load_builder():
	spec = importlib.util.spec_from_file_location("build_case_study_embed", ROOT / "tools" / "build_case_study_embed.py")
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


class CaseStudyEmbedTest(unittest.TestCase):
	def test_the_checked_in_embed_matches_the_layout_file(self):
		builder = load_builder()
		self.assertEqual(
			builder.OUT.read_text(),
			builder.build(),
			"docs/webflow/gallery_case_study_embed.html is out of date: run python tools/build_case_study_embed.py",
		)

	def test_the_embed_is_one_paste_with_a_single_script(self):
		text = load_builder().build()
		self.assertEqual(text.count("<script>"), 1)
		self.assertEqual(text.count("</script>"), 1)
		for needle in ('class="cs-root"', ".cs-blocks", ".cs-imgs img", "IllCaseStudy.mount", "cs-section"):
			self.assertIn(needle, text)
		self.assertNotIn("frappe", text)

	def test_an_empty_case_study_hides_its_section_without_waiting_for_the_script(self):
		text = load_builder().build()
		self.assertIn(".cs-section:has(.cs-blocks:empty)", text)
		# The script still hides it too, for a browser without :has or a field holding only spaces.
		self.assertIn("section.style.display = 'none'", text)

	def test_phones_get_a_read_more_button_for_a_tall_case_study(self):
		text = load_builder().build()
		for needle in ("function readMore", "READ_MORE_HEIGHT", "(max-width: 767px)", "pd-readmore", "ill-cs-collapsed", "aria-expanded"):
			self.assertIn(needle, text)
		# Nothing is cut on a desktop, and nothing is drawn for an empty case study.
		self.assertIn("phone.matches && root.offsetHeight", text)
		self.assertIn("if (root.firstChild) readMore", text)

	def test_it_waits_for_the_data_elements_that_sit_below_it(self):
		# On the Webflow page the embed is above the case-study text and image list. Run at once, it finds neither
		# and hides the section (the live Holodeck Wall bug), so it must wait for the document to finish loading.
		text = load_builder().build()
		self.assertIn("DOMContentLoaded", text)
		self.assertIn("document.readyState", text)


if __name__ == "__main__":
	unittest.main()
