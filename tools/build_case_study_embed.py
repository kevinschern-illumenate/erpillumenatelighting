"""Build the Webflow code embed that draws a gallery's case study.

The layouts live in ONE file, illumenate_lighting/public/js/case_study_layouts.js, which also draws the preview
on the ERP gallery form. This wraps that file with a few lines that read the page and writes
docs/webflow/gallery_case_study_embed.html: paste the whole file into a Code Embed on the Galleries detail page.

    python tools/build_case_study_embed.py            # rewrite the file
    python tools/build_case_study_embed.py --check    # exit 1 when the file is out of date
"""

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "illumenate_lighting" / "public" / "js" / "case_study_layouts.js"
OUT = ROOT / "docs" / "webflow" / "gallery_case_study_embed.html"

BOOTSTRAP = """(function () {
  function draw() {
    var root = document.querySelector('.cs-root');
    if (!root) return;
    var data = document.querySelector('.cs-blocks');
    var blocks = [];
    try { blocks = JSON.parse(((data && data.textContent) || '').trim() || '[]'); } catch (e) { blocks = []; }
    var images = Array.prototype.map.call(document.querySelectorAll('.cs-imgs img'), function (img) {
      return { url: img.getAttribute('src') || img.currentSrc || '', alt: img.getAttribute('alt') || '' };
    });
    IllCaseStudy.mount(root, blocks, images);
    // No case study: hide the whole section (give it the class cs-section in the Designer).
    var section = root.closest('.cs-section');
    if (section && !root.firstChild) section.style.display = 'none';
    if (root.firstChild) readMore(root, section || root);
  }
  // Phones: a case study taller than READ_MORE_HEIGHT pixels is cut off with a fade and a Read more button.
  function readMore(root, section) {
    // Change this to show more or less before the button.
    var READ_MORE_HEIGHT = 420;
    var phone = window.matchMedia('(max-width: 767px)');
    var open = false, queued = false;
    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'pd-readmore';
    root.parentNode.insertBefore(button, root.nextSibling);
    function fit() {
      root.classList.remove('ill-cs-collapsed');
      root.style.setProperty('--cs-collapsed-height', READ_MORE_HEIGHT + 'px');
      var tall = phone.matches && root.offsetHeight > READ_MORE_HEIGHT + 80;
      if (!tall) open = false;
      button.classList.toggle('on', tall);
      if (tall && !open) root.classList.add('ill-cs-collapsed');
      button.textContent = open ? 'Read less' : 'Read more';
      button.setAttribute('aria-expanded', open ? 'true' : 'false');
    }
    function later() {
      if (queued) return;
      queued = true;
      requestAnimationFrame(function () { queued = false; fit(); });
    }
    button.addEventListener('click', function () {
      open = !open;
      fit();
      if (!open) {
        var top = section.getBoundingClientRect().top;
        if (top < 0) window.scrollTo({ top: window.pageYOffset + top - 100, behavior: 'smooth' });
      }
    });
    if (phone.addEventListener) phone.addEventListener('change', fit); else if (phone.addListener) phone.addListener(fit);
    root.addEventListener('load', later, true);   // a picture finishing loading changes the height
    window.addEventListener('load', later);
    window.addEventListener('resize', later);
    fit();
  }
  // The embed sits above the data elements on the page, so wait until they exist.
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', draw);
  else draw();
})();"""


def slim(source: str) -> str:
	"""The renderer without its comments and indentation, so the embed stays well under Webflow's size limit
	for a Code Embed. Only whole-line comments and leading tabs go; no string or code is touched."""
	source = re.sub(r"\A\s*/\*.*?\*/\s*", "", source, count=1, flags=re.DOTALL)
	lines = []
	for line in source.split("\n"):
		stripped = line.strip()
		if not stripped or stripped.startswith("//") or (stripped.startswith("/*") and stripped.endswith("*/")):
			continue
		lines.append(stripped)
	return "\n".join(lines)


def build() -> str:
	renderer = slim(SOURCE.read_text())
	return (
		"<!-- Gallery case study. Generated from case_study_layouts.js by tools/build_case_study_embed.py: do not edit. -->\n"
		'<div class="cs-root"></div>\n'
		"<style>html.w-mod-js .cs-blocks, html.w-mod-js .cs-imgs { display: none; }\n"
		"html.w-mod-js .cs-section:has(.cs-blocks:empty) { display: none; }\n"
		".cs-root.ill-cs-collapsed { max-height: var(--cs-collapsed-height, 420px); overflow: hidden; -webkit-mask-image: linear-gradient(#000 65%, transparent); mask-image: linear-gradient(#000 65%, transparent); }\n"
		".pd-readmore { display: none; margin-top: 14px; padding: 0; background: none; border: 0; color: #f5c964; font: inherit; font-weight: 600; cursor: pointer; text-decoration: underline; text-underline-offset: 3px; }\n"
		".pd-readmore.on { display: inline-block; }</style>\n"
		"<script>\n" + renderer + "\n" + slim(BOOTSTRAP) + "\n</script>\n"
	)


if __name__ == "__main__":
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("--check", action="store_true")
	args = parser.parse_args()
	text = build()
	if args.check:
		sys.exit(0 if OUT.exists() and OUT.read_text() == text else 1)
	OUT.write_text(text)
	print(f"Wrote {OUT.relative_to(ROOT)} ({len(text)} characters)")
