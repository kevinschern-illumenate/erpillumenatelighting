// Case study layout renderer: built-in node only, no DOM (run from the repo root:
//   node tests/portal_unit/case_study_layouts.test.cjs).
const assert = require('node:assert/strict');
const { render, mount, css } = require('../../illumenate_lighting/public/js/case_study_layouts.js');

const IMAGES = [
  { url: 'https://x.test/a.jpg', alt: 'A "one"' },
  { url: 'https://x.test/b.jpg', alt: 'B' },
  { url: 'https://x.test/c.jpg', alt: '' },
];

const count = (html, needle) => html.split(needle).length - 1;
const group = (items, extra) => ({ kind: 'group', columns: 2, rows: 1, widths: [50, 50], items, ...extra });

function test_empty_and_unknown_blocks_draw_nothing() {
  assert.equal(render([], IMAGES), '');
  assert.equal(render(null, IMAGES), '');
  assert.equal(render([{ kind: 'item', type: 'nope' }, null, { kind: 'item', type: 'text', text: '' }], IMAGES), '');
  assert.equal(render([group([])], IMAGES), '');
  assert.equal(render([group([{ type: 'image', images: [9] }])], IMAGES), '', 'a missing picture draws nothing');
}

function test_standalone_elements() {
  const html = render([
    { kind: 'item', type: 'text', text: '<p>Hello</p>' },
    { kind: 'item', type: 'heading', heading: 'A <b>title</b>' },
    { kind: 'item', type: 'quote', quote: 'Lovely & bright', attribution: 'Pat, Acme' },
    { kind: 'item', type: 'image', images: [0] },
  ], IMAGES);
  assert.ok(html.startsWith('<div class="ill-cs">') && html.endsWith('</div>'));
  assert.ok(html.includes('<div class="ill-cs-el ill-cs-richtext"><p>Hello</p></div>'), 'text is placed as the ERP cleaned it');
  assert.ok(html.includes('<h3 class="ill-cs-el ill-cs-heading">A &lt;b&gt;title&lt;/b&gt;</h3>'), 'heading is escaped');
  assert.ok(html.includes('<blockquote class="ill-cs-el ill-cs-quote"><p>Lovely &amp; bright</p><cite class="pd-quote-by">Pat, Acme</cite></blockquote>'));
  assert.ok(html.includes('alt="A &quot;one&quot;"') && html.includes('src="https://x.test/a.jpg"'));
  assert.equal(count(html, 'ill-cs-solo ill-cs-solo-'), 4);
  assert.ok(html.includes('ill-cs-solo-heading ill-cs-block-heading'), 'a standalone heading keeps a small gap under it');
  assert.ok(!render([{ kind: 'item', type: 'quote', quote: 'Q' }], []).includes('<cite'));
}

function test_a_quote_is_one_bar_with_the_attribution_under_the_quote() {
  const html = render([{ kind: 'item', type: 'quote', quote: 'Q', attribution: 'Pat' }], []);
  // The bar belongs to the blockquote, which holds both the quote and the attribution.
  assert.ok(/<blockquote[^>]*><p>Q<\/p><cite class="pd-quote-by">Pat<\/cite><\/blockquote>/.test(html));
  assert.ok(/\.ill-cs-quote\{[^}]*border-left:1px solid var\(--cs-quote-bar\)/.test(css));
  assert.ok(/\.ill-cs-quote p\{[^}]*font-style:italic/.test(css));
  assert.ok(/:where\(\.ill-cs-quote cite\)\{[^}]*font-size:\.95rem/.test(css));
  assert.ok(!css.includes('text-align:center'), 'quotes line up with the text, not centred');
}

function test_a_group_places_cells_on_a_grid() {
  const html = render([group([
    { type: 'heading', heading: 'H', col: 1, row: 1 },
    { type: 'text', text: '<p>T</p>', col: 1, row: 1 },
    { type: 'image', images: [0], col: 2, row: 1, rowspan: 2 },
  ], { rows: 2, widths: [40, 60] })], IMAGES);
  assert.ok(html.includes('--cs-cols:minmax(0,40fr) minmax(0,60fr);--cs-rows:auto 1fr'), 'columns by width, last row takes the rest');
  assert.equal(count(html, 'class="ill-cs-cell'), 2, 'the heading and the text share one cell');
  assert.ok(html.includes('--gc:1;--gr:1;--gcs:1;--grs:1;--go:0'), 'a heading cell sorts first on a phone');
  assert.ok(html.includes('--gc:2;--gr:1;--gcs:1;--grs:2;--go:2'), 'the picture spans two rows and sorts last');
  assert.ok(html.indexOf('ill-cs-heading') < html.indexOf('ill-cs-richtext'), 'cell members keep table order');
}

function test_spans_are_kept_inside_the_grid() {
  const html = render([group([{ type: 'text', text: 'x', col: 2, row: 1, colspan: 5, rowspan: 5 }], { rows: 2 })], IMAGES);
  assert.ok(html.includes('--gc:2;--gr:1;--gcs:1;--grs:2'));
  const three = render([group([
    { type: 'heading', heading: 'H', col: 1, row: 1, colspan: 3 },
    { type: 'image', images: [0], col: 1, row: 2 },
    { type: 'image', images: [1], col: 2, row: 2 },
    { type: 'image', images: [2], col: 3, row: 2 },
  ], { columns: 3, rows: 2, widths: [1, 1, 1] })], IMAGES);
  assert.ok(three.includes('--cs-cols:minmax(0,1fr) minmax(0,1fr) minmax(0,1fr)') && three.includes('--gcs:3'));
}

function test_the_last_row_and_the_phone_end_are_marked() {
  const html = render([group([
    { type: 'heading', heading: 'H', col: 1, row: 1 },
    { type: 'text', text: 'a', col: 1, row: 2 },
    { type: 'image', images: [0], col: 2, row: 1, rowspan: 2 },
  ], { rows: 2 })], IMAGES);
  assert.equal(count(html, 'ill-cs-cell-last'), 2, 'the text and the spanning picture end in the last row');
  assert.equal(count(html, 'ill-cs-cell-end'), 1);
  assert.ok(/ill-cs-cell ill-cs-cell-last ill-cs-cell-end" style="--gc:2/.test(html), 'the picture is last on a phone');
}

function test_the_stylesheet_stacks_on_phones_and_mount_adds_it_once() {
  assert.ok(css.includes('@container (max-width:700px)'));
  assert.ok(/\.ill-cs-group\{[^}]*align-items:start/.test(css), 'text lines up with the top');
  assert.ok(!css.includes('align-items:center'));
  assert.ok(/\.ill-cs-group\{[^}]*row-gap:0/.test(css), 'spacing sits on the elements, not the rows');
  const doc = {
    nodes: {},
    head: { appendChild(node) { doc.nodes[node.id] = node; } },
    getElementById(id) { return this.nodes[id] || null; },
    createElement() { return {}; },
  };
  const rootElement = { ownerDocument: doc };
  mount(rootElement, [{ kind: 'item', type: 'text', text: 'x' }], []);
  mount(rootElement, [{ kind: 'item', type: 'text', text: 'y' }], []);
  assert.equal(Object.keys(doc.nodes).length, 1);
  assert.ok(rootElement.innerHTML.includes('>y<'));
}

const tests = [
  test_empty_and_unknown_blocks_draw_nothing, test_standalone_elements, test_a_quote_is_one_bar_with_the_attribution_under_the_quote, test_a_group_places_cells_on_a_grid,
  test_spans_are_kept_inside_the_grid, test_the_last_row_and_the_phone_end_are_marked,
  test_the_stylesheet_stacks_on_phones_and_mount_adds_it_once,
];
for (const test of tests) {
  test();
  console.log('ok ' + test.name);
}
console.log('Case study layouts: ' + tests.length + ' tests passed');
