/*
 * Case study layouts (docs/WEBFLOW_GALLERY_SYNC.md, section 5.3).
 *
 * ONE file draws a case study, in two places: the preview on the ERP gallery form, and the Webflow gallery page
 * (docs/webflow/gallery_case_study_embed.html is generated from this file by tools/build_case_study_embed.py;
 * never edit that copy by hand). It takes the blocks the ERP sends (api/gallery_case_study.py) and the pictures,
 * and returns plain HTML. No framework, no dependencies.
 *
 *   IllCaseStudy.render(blocks, images) -> HTML string
 *   IllCaseStudy.mount(root, blocks, images) -> draws into `root` (adds the stylesheet once)
 *   IllCaseStudy.css -> the stylesheet text
 *
 * A block: { layout, heading?, text?, quote?, attribution?, side?: 'left'|'right', width?: number, images: [index] }
 * An image: { url, alt }. A block's `images` are positions in the images list.
 */
(function (root, factory) {
	var api = factory();
	if (typeof module !== "undefined" && module.exports) module.exports = api;
	else root.IllCaseStudy = api;
})(typeof window !== "undefined" ? window : this, function () {
	"use strict";

	// The look. Colours, sizes and spacing are variables on .ill-cs so a page can restyle them; fonts are inherited.
	var css = [
		".ill-cs{--cs-gap:56px;--cs-col-gap:40px;--cs-text:inherit;--cs-heading-size:1.75rem;--cs-quote-size:1.5rem;--cs-muted:#6b6b6b;--cs-radius:0;font-family:inherit;color:var(--cs-text);box-sizing:border-box;container-type:inline-size}",
		".ill-cs *,.ill-cs *::before,.ill-cs *::after{box-sizing:inherit}",
		".ill-cs-block{margin:0 0 var(--cs-gap)}",
		".ill-cs-block:last-child{margin-bottom:0}",
		".ill-cs-heading{margin:0 0 .6em;font-size:var(--cs-heading-size);line-height:1.2;font-weight:600}",
		".ill-cs-richtext p{margin:0 0 1em}",
		".ill-cs-richtext p:last-child{margin-bottom:0}",
		".ill-cs-richtext ul,.ill-cs-richtext ol{margin:0 0 1em;padding-left:1.25em}",
		".ill-cs-richtext a{text-decoration:underline}",
		".ill-cs-media{margin:0}",
		".ill-cs-media img{display:block;width:100%;height:auto;border-radius:var(--cs-radius)}",
		".ill-cs-quote{margin:0;padding:0;border:0}",
		".ill-cs-quote p{margin:0;font-size:var(--cs-quote-size);line-height:1.35;font-style:italic}",
		".ill-cs-quote cite{display:block;margin-top:.9em;font-size:.95rem;font-style:normal;color:var(--cs-muted)}",
		".ill-cs-quote-only{max-width:48rem;margin-left:auto;margin-right:auto;text-align:center}",
		/* Side by side: the image takes --cs-a parts and the text --cs-b parts of the row. */
		".ill-cs-split{display:grid;grid-template-columns:minmax(0,var(--cs-a)) minmax(0,var(--cs-b));gap:var(--cs-col-gap);align-items:start}",
		".ill-cs-side-right.ill-cs-split{grid-template-columns:minmax(0,var(--cs-b)) minmax(0,var(--cs-a))}",
		".ill-cs-side-right.ill-cs-split .ill-cs-media{order:2}",
		".ill-cs-trio{display:grid;grid-template-columns:minmax(0,var(--cs-side)) minmax(0,var(--cs-mid)) minmax(0,var(--cs-side));gap:var(--cs-col-gap);align-items:start}",
		".ill-cs-trio-first{grid-template-columns:minmax(0,var(--cs-mid)) minmax(0,var(--cs-side)) minmax(0,var(--cs-side))}",
		".ill-cs-row{display:grid;gap:var(--cs-col-gap);align-items:start}",
		".ill-cs-row-2{grid-template-columns:repeat(2,minmax(0,1fr))}",
		".ill-cs-row-3{grid-template-columns:repeat(3,minmax(0,1fr))}",
		".ill-cs-wide .ill-cs-media{width:var(--cs-w);max-width:100%;margin-left:auto;margin-right:auto}",
		".ill-cs-stack .ill-cs-media{margin-bottom:1.5rem}",
		".ill-cs-text-block,.ill-cs-heading-block{max-width:48rem}",
		/* Stack when the case study column is narrow: a phone, or the phone view of the ERP preview. */
		"@container (max-width:700px){",
		".ill-cs-block{margin-bottom:40px}",
		".ill-cs-split,.ill-cs-trio,.ill-cs-row{gap:24px}",
		".ill-cs-split,.ill-cs-side-right.ill-cs-split,.ill-cs-trio,.ill-cs-trio-first,.ill-cs-row-2,.ill-cs-row-3{grid-template-columns:minmax(0,1fr)}",
		".ill-cs-side-right.ill-cs-split .ill-cs-media{order:0}",
		".ill-cs-wide .ill-cs-media{width:100%}",
		"}",
	].join("\n");

	function esc(value) {
		return String(value == null ? "" : value)
			.replace(/&/g, "&amp;")
			.replace(/</g, "&lt;")
			.replace(/>/g, "&gt;")
			.replace(/"/g, "&quot;");
	}

	function pct(value, fallback) {
		var n = Math.round(Number(value));
		return n >= 1 && n <= 100 ? n : fallback;
	}

	function media(images, index) {
		var image = images && images[index];
		if (!image || !image.url) return "";
		return (
			'<figure class="ill-cs-media"><img src="' +
			esc(image.url) +
			'" alt="' +
			esc(image.alt) +
			'" loading="lazy"></figure>'
		);
	}

	function heading(block) {
		return block.heading ? '<h3 class="ill-cs-heading">' + esc(block.heading) + "</h3>" : "";
	}

	// The text is already cleaned by the ERP (a short list of tags); it is placed as it comes.
	function copy(block) {
		return block.text ? '<div class="ill-cs-richtext">' + block.text + "</div>" : "";
	}

	function quote(block) {
		if (!block.quote) return "";
		return (
			'<blockquote class="ill-cs-quote"><p>' +
			esc(block.quote) +
			"</p>" +
			(block.attribution ? "<cite>" + esc(block.attribution) + "</cite>" : "") +
			"</blockquote>"
		);
	}

	function wrap(layout, extra, style, inner) {
		return (
			'<section class="ill-cs-block ill-cs-' +
			layout +
			(extra ? " " + extra : "") +
			'"' +
			(style ? ' style="' + style + '"' : "") +
			">" +
			inner +
			"</section>"
		);
	}

	// Image and text side by side; a full-width image (100) stacks instead, with the text below it.
	function split(block, images, layout, body) {
		var picture = media(images, (block.images || [])[0]);
		var width = pct(block.width, 50);
		var side = block.side === "right" ? "right" : "left";
		if (!picture) return wrap(layout, "ill-cs-stack", "", body);
		if (width >= 100) return wrap(layout, "ill-cs-stack", "", picture + body);
		return wrap(
			layout,
			"ill-cs-split ill-cs-side-" + side,
			"--cs-a:" + width + "fr;--cs-b:" + (100 - width) + "fr",
			picture + "<div>" + body + "</div>"
		);
	}

	// Two or three pictures of equal width in one row (they stack on a narrow column). Missing pictures are skipped.
	function row(block, images, count) {
		var pictures = (block.images || [])
			.slice(0, count)
			.map(function (index) {
				return media(images, index);
			})
			.join("");
		return pictures ? wrap(count + "-images", "ill-cs-row ill-cs-row-" + count, "", pictures) : "";
	}

	// Three columns: the text takes the row's width setting and the two images share the rest equally.
	function trio(block, layout, extra, inner) {
		var middle = pct(block.width, 50);
		if (middle >= 100) middle = 50;
		return wrap(layout, extra, "--cs-side:" + (100 - middle) / 2 + "fr;--cs-mid:" + middle + "fr", inner);
	}

	var BLOCKS = {
		text: function (b) {
			return wrap("text-block", "", "", copy(b));
		},
		heading: function (b) {
			return wrap("heading-block", "", "", heading(b));
		},
		"heading-text-image": function (b, images) {
			return split(b, images, "heading-text-image", heading(b) + copy(b));
		},
		"image-text": function (b, images) {
			return split(b, images, "image-text", copy(b));
		},
		"text-image": function (b, images) {
			return split(b, images, "text-image", copy(b));
		},
		"quote-image": function (b, images) {
			return split(b, images, "quote-image", quote(b));
		},
		"wide-image": function (b, images) {
			var picture = media(images, (b.images || [])[0]);
			return picture ? wrap("wide", "", "--cs-w:" + pct(b.width, 100) + "%", picture) : "";
		},
		"two-images": function (b, images) {
			return row(b, images, 2);
		},
		"three-images": function (b, images) {
			return row(b, images, 3);
		},
		"image-text-image": function (b, images) {
			var ids = b.images || [];
			return trio(b, "image-text-image", "ill-cs-trio", media(images, ids[0]) + "<div>" + copy(b) + "</div>" + media(images, ids[1]));
		},
		"text-image-image": function (b, images) {
			var ids = b.images || [];
			return trio(b, "text-image-image", "ill-cs-trio ill-cs-trio-first", "<div>" + copy(b) + "</div>" + media(images, ids[0]) + media(images, ids[1]));
		},
		quote: function (b) {
			return wrap("quote-only", "", "", quote(b));
		},
	};

	function render(blocks, images) {
		if (!Array.isArray(blocks)) return "";
		var html = blocks
			.map(function (block) {
				var draw = block && BLOCKS[block.layout];
				return draw ? draw(block, images || []) : "";
			})
			.join("");
		return html ? '<div class="ill-cs">' + html + "</div>" : "";
	}

	function mount(rootElement, blocks, images) {
		var doc = rootElement.ownerDocument;
		if (!doc.getElementById("ill-cs-style")) {
			var style = doc.createElement("style");
			style.id = "ill-cs-style";
			style.textContent = css;
			(doc.head || doc.documentElement).appendChild(style);
		}
		rootElement.innerHTML = render(blocks, images);
	}

	return { render: render, mount: mount, css: css };
});
