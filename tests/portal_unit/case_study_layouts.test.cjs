// Case study layout renderer: built-in node only, no DOM (run from the repo root:
//   node tests/portal_unit/case_study_layouts.test.cjs).
const assert = require('node:assert/strict');
const { render, mount, css } = require('../../illumenate_lighting/public/js/case_study_layouts.js');

const IMAGES = [
  { url: 'https://x.test/a.jpg', alt: 'A "one"' },
  { url: 'https://x.test/b.jpg', alt: 'B' },
  { url: 'https://x.test/c.jpg', alt: '' },
];

function test_empty_and_unknown_blocks_draw_nothing() {
  assert.equal(render([], IMAGES), '');
  assert.equal(render(null, IMAGES), '');
  assert.equal(render([{ layout: 'nope' }, null], IMAGES), '');
}

function test_text_heading_and_quote_blocks() {
  const html = render([
    { layout: 'text', text: '<p>Hello</p>', images: [] },
    { layout: 'heading', heading: 'A <b>title</b>', images: [] },
    { layout: 'quote', quote: 'Lovely & bright', attribution: 'Pat, Acme', images: [] },
  ], []);
  assert.ok(html.startsWith('<div class="ill-cs">') && html.endsWith('</div>'));
  assert.ok(html.includes('<div class="ill-cs-richtext"><p>Hello</p></div>'), 'text is placed as the ERP cleaned it');
  assert.ok(html.includes('<h3 class="ill-cs-heading">A &lt;b&gt;title&lt;/b&gt;</h3>'), 'heading is escaped');
  assert.ok(html.includes('<blockquote class="ill-cs-quote"><p>Lovely &amp; bright</p><cite>Pat, Acme</cite></blockquote>'));
  assert.ok(html.includes('ill-cs-quote-only'));
  assert.ok(!html.includes('<cite></cite>'));
}

function test_side_by_side_uses_the_width_and_the_side() {
  const left = render([{ layout: 'image-text', text: 'x', side: 'left', width: 65, images: [0] }], IMAGES);
  assert.ok(left.includes('ill-cs-split ill-cs-side-left'));
  assert.ok(left.includes('--cs-a:65fr;--cs-b:35fr'));
  assert.ok(left.indexOf('<figure') < left.indexOf('ill-cs-richtext'), 'the picture comes first in the markup');
  assert.ok(left.includes('alt="A &quot;one&quot;"') && left.includes('src="https://x.test/a.jpg"'));
  const right = render([{ layout: 'text-image', text: 'x', side: 'right', width: 50, images: [1] }], IMAGES);
  assert.ok(right.includes('ill-cs-side-right') && right.includes('--cs-a:50fr;--cs-b:50fr'));
}

function test_heading_text_and_quote_layouts_put_both_items_in_the_text_column() {
  const html = render([
    { layout: 'heading-text-image', heading: 'H', text: '<p>T</p>', side: 'right', width: 40, images: [0] },
    { layout: 'quote-image', quote: 'Q', attribution: 'A', side: 'left', width: 60, images: [1] },
  ], IMAGES);
  assert.ok(/<div><h3 class="ill-cs-heading">H<\/h3><div class="ill-cs-richtext"><p>T<\/p><\/div><\/div>/.test(html));
  assert.ok(html.includes('--cs-a:40fr;--cs-b:60fr') && html.includes('--cs-a:60fr;--cs-b:40fr'));
  assert.ok(html.includes('<blockquote class="ill-cs-quote"><p>Q</p><cite>A</cite></blockquote>'));
}

function test_a_full_width_image_stacks_above_its_text() {
  const html = render([{ layout: 'image-text', text: 'x', width: 100, images: [0] }], IMAGES);
  assert.ok(html.includes('ill-cs-stack') && !html.includes('ill-cs-split'));
  assert.ok(html.indexOf('<figure') < html.indexOf('ill-cs-richtext'));
}

function test_a_block_whose_picture_is_missing_keeps_its_text() {
  const html = render([{ layout: 'image-text', text: 'x', width: 65, images: [9] }], IMAGES);
  assert.ok(html.includes('ill-cs-stack') && html.includes('ill-cs-richtext') && !html.includes('<figure'));
  assert.equal(render([{ layout: 'wide-image', width: 100, images: [] }], IMAGES), '');
}

function test_wide_image_width_and_defaults() {
  assert.ok(render([{ layout: 'wide-image', width: 65, images: [2] }], IMAGES).includes('--cs-w:65%'));
  assert.ok(render([{ layout: 'wide-image', images: [2] }], IMAGES).includes('--cs-w:100%'));
  assert.ok(render([{ layout: 'wide-image', width: 'junk', images: [2] }], IMAGES).includes('--cs-w:100%'));
  assert.ok(render([{ layout: 'image-text', text: 'x', images: [0] }], IMAGES).includes('--cs-a:50fr;--cs-b:50fr'));
}

function test_image_text_image_is_three_columns_around_the_text_width() {
  const html = render([{ layout: 'image-text-image', text: 'T', width: 50, images: [0, 1] }], IMAGES);
  assert.ok(html.includes('ill-cs-trio') && html.includes('--cs-side:25fr;--cs-mid:50fr'));
  assert.equal((html.match(/<figure/g) || []).length, 2);
  assert.ok(html.indexOf('a.jpg') < html.indexOf('ill-cs-richtext') && html.indexOf('ill-cs-richtext') < html.indexOf('b.jpg'));
  assert.ok(render([{ layout: 'image-text-image', text: 'T', width: 100, images: [0, 1] }], IMAGES).includes('--cs-mid:50fr'));
}

function test_text_image_image_is_three_columns_with_the_text_first() {
  const html = render([{ layout: 'text-image-image', text: 'T', width: 40, images: [0, 1] }], IMAGES);
  assert.ok(html.includes('ill-cs-trio ill-cs-trio-first') && html.includes('--cs-side:30fr;--cs-mid:40fr'));
  assert.ok(html.indexOf('ill-cs-richtext') < html.indexOf('a.jpg') && html.indexOf('a.jpg') < html.indexOf('b.jpg'));
  assert.ok(render([{ layout: 'text-image-image', text: 'T', images: [0, 1] }], IMAGES).includes('--cs-mid:50fr'));
  assert.ok(/\.ill-cs-trio-first\{grid-template-columns:minmax\(0,var\(--cs-mid\)\) /.test(css));
}

function test_two_and_three_images_share_a_row_equally() {
  const two = render([{ layout: 'two-images', images: [0, 1] }], IMAGES);
  assert.ok(two.includes('ill-cs-row ill-cs-row-2') && (two.match(/<figure/g) || []).length === 2);
  assert.ok(two.indexOf('a.jpg') < two.indexOf('b.jpg'));
  const three = render([{ layout: 'three-images', images: [0, 1, 2] }], IMAGES);
  assert.ok(three.includes('ill-cs-row ill-cs-row-3') && (three.match(/<figure/g) || []).length === 3);
  // A missing picture is skipped, and a row with none draws nothing.
  assert.equal((render([{ layout: 'three-images', images: [0, 9, 2] }], IMAGES).match(/<figure/g) || []).length, 2);
  assert.equal(render([{ layout: 'two-images', images: [] }], IMAGES), '');
}

function test_text_lines_up_with_the_top_of_the_picture() {
  assert.ok(!css.includes('align-items:center'));
  assert.ok(/\.ill-cs-split\{[^}]*align-items:start/.test(css) && /\.ill-cs-trio\{[^}]*align-items:start/.test(css));
}

function test_the_stylesheet_stacks_on_phones_and_mount_adds_it_once() {
  assert.ok(/@container \(max-width:700px\)/.test(css));
  const calls = { styles: 0 };
  const doc = {
    getElementById: id => (calls.styles ? { id } : null),
    createElement: () => ({ set textContent(v) { calls.text = v; } }),
    head: { appendChild() { calls.styles += 1; } },
  };
  const root = { ownerDocument: doc, innerHTML: '' };
  mount(root, [{ layout: 'text', text: 'hi', images: [] }], []);
  mount(root, [{ layout: 'text', text: 'again', images: [] }], []);
  assert.equal(calls.styles, 1);
  assert.equal(calls.text, css);
  assert.ok(root.innerHTML.includes('again'));
}

const tests = [
  test_empty_and_unknown_blocks_draw_nothing, test_text_heading_and_quote_blocks,
  test_side_by_side_uses_the_width_and_the_side, test_heading_text_and_quote_layouts_put_both_items_in_the_text_column,
  test_a_full_width_image_stacks_above_its_text, test_a_block_whose_picture_is_missing_keeps_its_text,
  test_wide_image_width_and_defaults, test_image_text_image_is_three_columns_around_the_text_width,
  test_text_image_image_is_three_columns_with_the_text_first, test_two_and_three_images_share_a_row_equally, test_text_lines_up_with_the_top_of_the_picture,
  test_the_stylesheet_stacks_on_phones_and_mount_adds_it_once,
];
for (const run of tests) { run(); console.log('ok ' + run.name); }
console.log('Case study layouts: ' + tests.length + ' tests passed');
