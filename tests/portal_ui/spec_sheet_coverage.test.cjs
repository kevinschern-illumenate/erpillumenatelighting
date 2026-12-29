// An LED Sheet's Coverage step (owner, 2026-12-29): the page's .part-no-coverage block, with a
// width box and a height box the PDF generator names by data-input-part.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { JSDOM } = require("jsdom");

const FORMAT = fs.readFileSync(path.join(__dirname, "../../n8n_workflows/lib/ill_format_data_to_inject.js"), "utf8");
const BLOCK = `<div class="part-no-coverage"><div class="part-no-title">Coverage</div><div class="part-no-coverage-row">
  <div id="part-no-width-input" class="part-no-code-input">w</div><div>X</div>
  <div id="part-no-height-input" class="part-no-code-input">h</div></div></div>`;
const page = (block) => `<html><head></head><body><div class="pdf-spec-container"><div class="page-wrapper"><div class="spec-main-wrapper">
<div id="part-no-builder" class="section-wrapper"><div id="part-no-ex"></div><div class="part-no-wrapper">
<div class="part-1-wrapper"></div><div class="part-no-dash">-</div>
<div class="part-no-section"><div id="part-no-title"></div><div id="part-no-code-input" class="part-no-code-input"></div>
<div class="part-no-options-wrapper"><div id="part-no-options"><div id="part-no-code"></div><div id="part-no-desc"></div></div></div></div>
${block}</div></div></div></div></div></body></html>`;

const step = (number, type, values) => ({
  option_step: number, option_type: type, option_label: type, is_required: 1, allowed_values_json: JSON.stringify(values),
});
const FINISH = step(1, "Finish", [{ code: "WH", label: "White", value: "White" }]);
const COVERAGE = step(2, "Coverage", [{ code: "", label: "Coverage", value: "__coverage_metadata__" }]);

function build(options, block = BLOCK) {
  const product = { product_name: "Snowfield", product_slug: "led-snf-sw", product_type: "LED Sheet", configurator_options: options };
  const inputs = { "(ilL) Fetch Webflow Template": { data: page(block) }, "Get Product Info": { message: { products: [product] } } };
  const $ = (name) => ({ first: () => ({ json: inputs[name] }) });
  const html = vm.runInNewContext(`(function() {${FORMAT}\n})()`, { $ }).json.injected_html;
  const dom = new JSDOM(html, {
    runScripts: "dangerously",
    // jsdom has no innerText; the page script sets text with it, as browsers allow.
    beforeParse(window) {
      Object.defineProperty(window.HTMLElement.prototype, "innerText", {
        get() { return this.textContent; },
        set(value) { this.textContent = value; },
      });
    },
  });
  return dom.window.document;
}

test("Coverage gets one block with an empty width and height box", () => {
  const doc = build([FINISH, COVERAGE]);
  const blocks = doc.querySelectorAll(".part-no-coverage");
  assert.equal(blocks.length, 1);
  assert.equal(blocks[0].getAttribute("data-input-step"), "2");
  assert.deepEqual(
    [...blocks[0].querySelectorAll(".part-no-code-input")].map((el) => [el.getAttribute("data-input-part"), el.innerHTML]),
    [["width", ""], ["height", ""]]
  );
  assert.equal(doc.getElementById("part-no-ex").innerText, "LED-SNF-SW-WH-36X48");
});

test("other products do not show the block", () => {
  const doc = build([FINISH]);
  assert.equal(doc.querySelectorAll(".part-no-coverage").length, 0);
});
