/*
 * Case study layout (docs/WEBFLOW_GALLERY_SYNC.md, section 5.3).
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
 * A block is a standalone element, { kind: 'item', type, ... }, or a group (a grid),
 *   { kind: 'group', columns, rows, widths: [n, ...], items: [{ type, col, row, colspan?, rowspan?, ... }] }.
 * An element's type is heading (`heading`), text (`text`, already cleaned HTML), quote (`quote`, `attribution`)
 * or image (`images`: [index]). An image: { url, alt }, and `images` are positions in the images list.
 */
(function (root, factory) {
	var api = factory();
	if (typeof module !== "undefined" && module.exports) module.exports = api;
	else root.IllCaseStudy = api;
})(typeof window !== "undefined" ? window : this, function () {
	"use strict";

	// The look. Colours, sizes and spacing are variables on .ill-cs so a page can restyle them; fonts are inherited.
	// Spacing sits on each element (a heading keeps a small gap, everything else --cs-item-gap), so a heading stays
	// close to what follows it, whichever row or column that is in.
	var css = [
		".ill-cs{--cs-gap:56px;--cs-col-gap:40px;--cs-item-gap:1.5rem;--cs-text:inherit;--cs-heading-size:1.75rem;--cs-quote-size:var(--h6,1.5rem);--cs-muted:#6b6b6b;--cs-quote-color:inherit;--cs-quote-bar:currentColor;--cs-radius:0;font-family:inherit;color:var(--cs-text);box-sizing:border-box;container-type:inline-size}",
		".ill-cs *,.ill-cs *::before,.ill-cs *::after{box-sizing:inherit}",
		".ill-cs-block{margin:0 0 var(--cs-gap)}",
		".ill-cs-block:last-child{margin-bottom:0}",
		".ill-cs-block.ill-cs-block-heading{margin-bottom:.6em}",
		".ill-cs-block.ill-cs-block-heading:last-child{margin-bottom:0}",
		".ill-cs-heading{margin:0;font-size:var(--cs-heading-size);line-height:1.2;font-weight:600}",
		".ill-cs-richtext p{margin:0 0 1em}",
		".ill-cs-richtext p:last-child{margin-bottom:0}",
		".ill-cs-richtext ul,.ill-cs-richtext ol{margin:0 0 1em;padding-left:1.25em}",
		".ill-cs-richtext a{text-decoration:underline}",
		".ill-cs-media{margin:0}",
		".ill-cs-media img{display:block;width:100%;height:auto;border-radius:var(--cs-radius)}",
		/* A quote is one bar down the left, with the quote and its attribution beside it. The bar follows the quote colour. */
		".ill-cs-quote{margin:0;padding:0 0 0 1.5rem;border:0;border-left:3px solid var(--cs-quote-bar);color:var(--cs-quote-color)}",
		".ill-cs-quote p{margin:0;font-size:var(--cs-quote-size);line-height:1.35;font-style:italic}",
		/* :where keeps these defaults weaker than the site's own .pd-quote-by style, so that wins on the page. */
		":where(.ill-cs-quote cite){display:block;margin-top:.9em;font-size:.95rem;font-style:normal;color:var(--cs-muted)}",
		".ill-cs-solo-heading,.ill-cs-solo-text,.ill-cs-solo-quote{max-width:48rem}",
		/* A group is a grid. Every row is as tall as its content except the last, which takes the rest, so a tall
		   picture spanning rows never opens a gap under a heading. */
		".ill-cs-group{display:grid;grid-template-columns:var(--cs-cols);grid-template-rows:var(--cs-rows);column-gap:var(--cs-col-gap);row-gap:0;align-items:start}",
		".ill-cs-cell{grid-column:var(--gc) / span var(--gcs);grid-row:var(--gr) / span var(--grs);min-width:0}",
		".ill-cs-cell>.ill-cs-el{margin-bottom:var(--cs-item-gap)}",
		".ill-cs-cell>.ill-cs-heading{margin-bottom:.6em}",
		".ill-cs-cell-last>.ill-cs-el:last-child{margin-bottom:0}",
		/* Stack when the case study column is narrow: a phone, or the phone view of the ERP preview. Headings
		   come first, then text and quotes, then pictures. */
		"@container (max-width:700px){",
		".ill-cs-block{margin-bottom:40px}",
		".ill-cs-block.ill-cs-block-heading{margin-bottom:.6em}",
		".ill-cs-group{grid-template-columns:minmax(0,1fr);grid-template-rows:none}",
		".ill-cs-cell{grid-column:auto;grid-row:auto;order:var(--go)}",
		".ill-cs-cell-last>.ill-cs-el:last-child{margin-bottom:var(--cs-item-gap)}",
		".ill-cs-cell-last>.ill-cs-heading:last-child{margin-bottom:.6em}",
		".ill-cs-cell.ill-cs-cell-end>.ill-cs-el:last-child{margin-bottom:0}",
		"}",
	].join("\n");

	function esc(value) {
		return String(value == null ? "" : value)
			.replace(/&/g, "&amp;")
			.replace(/</g, "&lt;")
			.replace(/>/g, "&gt;")
			.replace(/"/g, "&quot;");
	}

	function whole(value, fallback) {
		var n = Math.round(Number(value));
		return n >= 1 ? n : fallback;
	}

	// Headings first, then text and quotes, then pictures when a group stacks on a phone.
	var ORDER = { heading: 0, text: 1, quote: 1, image: 2 };

	// One element as HTML ("" when it has nothing to show). The text is already cleaned by the ERP (a short list
	// of tags); it is placed as it comes.
	function element(item, images) {
		if (item.type === "heading") {
			return item.heading
				? '<h3 class="ill-cs-el ill-cs-heading">' + esc(item.heading) + "</h3>"
				: "";
		}
		if (item.type === "text") {
			return item.text
				? '<div class="ill-cs-el ill-cs-richtext">' + item.text + "</div>"
				: "";
		}
		if (item.type === "quote") {
			if (!item.quote) return "";
			return (
				'<blockquote class="ill-cs-el ill-cs-quote"><p>' +
				esc(item.quote) +
				"</p>" +
				(item.attribution ? '<cite class="pd-quote-by">' + esc(item.attribution) + "</cite>" : "") +
				"</blockquote>"
			);
		}
		if (item.type === "image") {
			var image = images && images[(item.images || [])[0]];
			if (!image || !image.url) return "";
			return (
				'<figure class="ill-cs-el ill-cs-media"><img src="' +
				esc(image.url) +
				'" alt="' +
				esc(image.alt) +
				'" loading="lazy"></figure>'
			);
		}
		return "";
	}

	function solo(item, images) {
		var html = element(item, images);
		if (!html) return "";
		return (
			'<section class="ill-cs-block ill-cs-solo ill-cs-solo-' +
			item.type +
			(item.type === "heading" ? " ill-cs-block-heading" : "") +
			'">' +
			html +
			"</section>"
		);
	}

	function group(block, images) {
		var columns = block.columns === 3 ? 3 : 2;
		var rows = whole(block.rows, 1);
		var widths =
			Array.isArray(block.widths) && block.widths.length === columns ? block.widths : null;
		var cols = [];
		for (var c = 0; c < columns; c++)
			cols.push("minmax(0," + whole(widths && widths[c], 1) + "fr)");
		var track = [];
		for (var r = 1; r < rows; r++) track.push("auto");
		track.push("1fr");

		// Elements in the same cell stack in table order, so a heading sits close to the text under it.
		var cells = [];
		var byKey = {};
		(block.items || []).forEach(function (item) {
			var html = element(item, images);
			if (!html) return;
			var col = Math.min(whole(item.col, 1), columns);
			var row = Math.min(whole(item.row, 1), rows);
			var colspan = Math.min(whole(item.colspan, 1), columns - col + 1);
			var rowspan = Math.min(whole(item.rowspan, 1), rows - row + 1);
			var key = [col, row, colspan, rowspan].join(",");
			var cell = byKey[key];
			if (!cell) {
				cell = byKey[key] = {
					col: col,
					row: row,
					colspan: colspan,
					rowspan: rowspan,
					html: "",
					order: 9,
				};
				cells.push(cell);
			}
			cell.html += html;
			cell.order = Math.min(
				cell.order,
				ORDER[item.type] === undefined ? 1 : ORDER[item.type]
			);
		});
		if (!cells.length) return "";

		// The cell that ends up last on a phone: the highest order, and the latest in the table among those.
		var end = 0;
		cells.forEach(function (cell, index) {
			if (cell.order >= cells[end].order) end = index;
		});
		var inner = cells
			.map(function (cell, index) {
				var last = cell.row + cell.rowspan - 1 >= rows;
				return (
					'<div class="ill-cs-cell' +
					(last ? " ill-cs-cell-last" : "") +
					(index === end ? " ill-cs-cell-end" : "") +
					'" style="--gc:' +
					cell.col +
					";--gr:" +
					cell.row +
					";--gcs:" +
					cell.colspan +
					";--grs:" +
					cell.rowspan +
					";--go:" +
					cell.order +
					'">' +
					cell.html +
					"</div>"
				);
			})
			.join("");
		return (
			'<section class="ill-cs-block ill-cs-group" style="--cs-cols:' +
			cols.join(" ") +
			";--cs-rows:" +
			track.join(" ") +
			'">' +
			inner +
			"</section>"
		);
	}

	function render(blocks, images) {
		if (!Array.isArray(blocks)) return "";
		var html = blocks
			.map(function (block) {
				if (!block) return "";
				return block.kind === "group"
					? group(block, images || [])
					: solo(block, images || []);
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
