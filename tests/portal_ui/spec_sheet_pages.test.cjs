// Spec sheet page breaks (owner, 2026-11-25): the Part Number Builder starts its own page,
// except on Extrusion Kits, where it may follow Dimensions; on a kit, the first section shown
// after it starts a page and the rest follow on (owner, 2026-12-18). JSDOM has no layout (every height is 0), so only these own-page rules add pages.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { JSDOM } = require("jsdom");

const FORMAT = fs.readFileSync(
  path.join(__dirname, "../../n8n_workflows/lib/ill_format_data_to_inject.js"),
  "utf8"
);

const TEMPLATE = `<html><head></head><body>
<div class="pdf-spec-container"><div class="page-wrapper"><div class="spec-main-wrapper">
  <div id="dimensions" class="section-wrapper"><div class="spec-h2">Dimensions</div></div>
  <div id="part-no-builder" class="section-wrapper"><div class="spec-h2">Part Number Builder</div></div>
  <div id="acc-dimensions" class="section-wrapper"><div class="spec-h2">Accessories Dimensions</div>
    <div id="accdimension-item"><div id="accdimension-title">#t</div><img id="accdim-img"></div></div>
  <div id="components" class="section-wrapper"><div class="spec-h2">Components</div></div>
</div></div></div>
</body></html>`;

const ACC = [{ section: "Accessories Dimensions", title: "Mounting Clip", image: "https://erp.test/mc.svg" }];

async function pages(productType, gallery = []) {
  // A section with no data is hidden, so each gets one row.
  const product = {
    product_name: "Rainier",
    product_slug: "kit-ra01",
    product_type: productType,
    configurator_options: [
      { option_step: 1, option_type: "Lens", option_label: "Lens", is_required: 1, allowed_values_json: "[]" },
    ],
    kit_components: [{ component_type: "Profile", component_item: "P1", component_description: "Profile" }],
    spec_gallery: gallery,
  };
  const inputs = {
    "(ilL) Fetch Webflow Template": { data: TEMPLATE },
    "Get Product Info": { message: { products: [product] } },
  };
  const $ = (name) => ({ first: () => ({ json: inputs[name] }) });
  const html = vm.runInNewContext(`(function() {${FORMAT}\n})()`, { $ }).json.injected_html;
  const dom = new JSDOM(html, { runScripts: "dangerously" });
  await new Promise((resolve) => dom.window.addEventListener("load", resolve));
  await new Promise((resolve) => setTimeout(resolve, 0));
  return [...dom.window.document.querySelectorAll(".page-wrapper")].map((page) =>
    [...page.querySelectorAll(".spec-main-wrapper > .section-wrapper")]
      .filter((el) => el.style.display !== "none")
      .map((el) => el.id)
  );
}

test("an Extrusion Kit's part number follows Dimensions; Components start a page", async () => {
  assert.deepEqual(await pages("Extrusion Kit"), [
    ["dimensions", "part-no-builder"],
    ["components"],
  ]);
});

test("on a kit, Accessories Dimensions start the page and Components follow on", async () => {
  assert.deepEqual(await pages("Extrusion Kit", ACC), [
    ["dimensions", "part-no-builder"],
    ["acc-dimensions", "components"],
  ]);
});

test("other products start the Part Number Builder on its own page", async () => {
  assert.deepEqual(await pages("Fixture Template"), [
    ["dimensions"],
    ["part-no-builder", "components"],
  ]);
});

// A section that does not fit moves with its title and its table's column headers (owner,
// 2026-12-10): Compatible Power Supplies had left both behind with its rows on the next page.
// Heights are faked: a page measures the data-h of the elements in it.
test("a table moves to the next page with its title and column headers", async () => {
  const template = `<html><head></head><body>
<div class="pdf-spec-container"><div class="page-wrapper"><div class="spec-main-wrapper">
  <div id="specifications" class="section-wrapper"><div class="spec-h2" data-h="900">Specifications</div></div>
  <div id="power-supplies" class="section-wrapper"><div class="spec-h2" data-h="30">Compatible power supplies</div>
    <div class="table-title-wrapper" data-h="30"><div class="table-title left">Part Number</div></div>
    <div class="table-data-wrapper"><div class="table-item-wrapper" data-h="200"><div class="table-item left">x</div></div></div>
  </div>
</div></div></div>
</body></html>`;
  const product = {
    product_name: "St. Helens",
    product_slug: "ill-sh01-tw",
    product_type: "Fixture Template",
    custom_compatible_power_supplies: [{ part_number: "PS-NON-24V-30W-IP66" }],
  };
  const inputs = {
    "(ilL) Fetch Webflow Template": { data: template },
    "Get Product Info": { message: { products: [product] } },
  };
  const $ = (name) => ({ first: () => ({ json: inputs[name] }) });
  const html = vm.runInNewContext(`(function() {${FORMAT}\n})()`, { $ }).json.injected_html;
  const dom = new JSDOM(html, {
    runScripts: "dangerously",
    beforeParse(window) {
      Object.defineProperty(window.HTMLElement.prototype, "scrollHeight", {
        get() {
          return [...this.querySelectorAll("[data-h]")]
            .filter((el) => el.closest(".section-wrapper")?.style.display !== "none")
            .reduce((sum, el) => sum + Number(el.dataset.h), 0);
        },
      });
    },
  });
  await new Promise((resolve) => dom.window.addEventListener("load", resolve));
  await new Promise((resolve) => setTimeout(resolve, 0));
  const pageList = [...dom.window.document.querySelectorAll(".page-wrapper")];
  assert.equal(pageList.length, 2);
  const second = pageList[1].querySelector("#power-supplies");
  assert.ok(second, "the section is on page 2");
  assert.ok(second.querySelector(".spec-h2"), "its title moved with it");
  assert.ok(second.querySelector(".table-title-wrapper"), "its column headers moved with it");
  assert.ok(second.querySelector(".table-item-wrapper"), "its rows are there");
  assert.equal(pageList[0].querySelector("#power-supplies"), null, "nothing left on page 1");
});
