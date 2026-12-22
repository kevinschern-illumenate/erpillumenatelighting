// Configured spec sheet highlights for Linear Fixtures (owner, 2026-11-24).
// The n8n Format node (n8n_workflows/lib/ill_format_data_to_inject.js) tags spec sheet
// elements with data-highlight="<step>:<code>"; a tag "<a>+<b>" needs both selections. The
// product page script (webflow_scripts/configured-spec-sheet.html) draws a box over each tag
// the visitor's selections satisfy. Data: ILL-SH01-SW on staging.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { JSDOM } = require("jsdom");

const ROOT = path.join(__dirname, "../..");
const FORMAT = fs.readFileSync(
  path.join(ROOT, "n8n_workflows/lib/ill_format_data_to_inject.js"),
  "utf8"
);
const PAGE_SCRIPT = fs
  .readFileSync(
    path.join(ROOT, "webflow_scripts/configured-spec-sheet.html"),
    "utf8"
  )
  .replace(/^\s*<script>/, "")
  .replace(/<\/script>\s*$/, "");

const values = (list) =>
  JSON.stringify(list.map(([code, label]) => ({ code, label, value: label })));
const PRODUCT = {
  product_name: "St. Helens [SF] Static White",
  product_slug: "ill-sh01-sw",
  product_type: "Fixture Template",
  fixture_template: "ILL-SH01-SW",
  specifications: [
    {
      spec_label: "Light Color (CCT)",
      spec_value: "2700K, 3000K, 3500K, 4000K",
      display_order: 40,
    },
    {
      spec_label: "Color Rendering (CRI)",
      spec_value: "95+",
      display_order: 50,
    },
    {
      spec_label: "Lens Options",
      spec_value: "Black, Clear, Frosted, White",
      display_order: 60,
    },
    {
      spec_label: "Mounting Options",
      spec_value: "Mounting Clip, Pivot Clip",
      display_order: 70,
    },
    {
      spec_label: "Finish Options",
      spec_value: "Anodized Silver, Black, White",
      display_order: 80,
    },
  ],
  configurator_options: [
    {
      option_step: 1,
      option_type: "Environment Rating",
      option_label: "Dry/Wet",
      allowed_values_json: values([
        ["20", "Dry"],
        ["54", "Damp"],
        ["67", "Wet"],
      ]),
    },
    {
      option_step: 2,
      option_type: "CCT",
      option_label: "CCT",
      allowed_values_json: values([
        ["27K", "2700K"],
        ["30K", "3000K"],
        ["35K", "3500K"],
        ["40K", "4000K"],
      ]),
    },
    {
      option_step: 3,
      option_type: "Lens Appearance",
      option_label: "Lens",
      allowed_values_json: values([
        ["WH", "White"],
        ["FR", "Frosted"],
        ["CL", "Clear"],
        ["BK", "Black"],
      ]),
    },
    {
      option_step: 4,
      option_type: "Output Level",
      option_label: "Output",
      allowed_values_json: JSON.stringify({
        lensMap: {
          BK: [
            { code: "50", label: "50 lm/ft" },
            { code: "250", label: "250 lm/ft" },
          ],
          WH: [
            { code: "50", label: "50 lm/ft" },
            { code: "100", label: "100 lm/ft" },
          ],
          FR: [{ code: "100", label: "100 lm/ft" }],
          CL: [{ code: "100", label: "100 lm/ft" }],
        },
      }),
    },
    {
      option_step: 5,
      option_type: "Mounting Method",
      option_label: "Mounting",
      allowed_values_json: values([
        ["MC", "Mounting Clip"],
        ["PV", "Pivot Clip"],
      ]),
    },
    {
      option_step: 6,
      option_type: "Finish",
      option_label: "Finish",
      allowed_values_json: values([
        ["SV", "Anodized Silver"],
        ["BK", "Black"],
        ["WH", "White"],
      ]),
    },
  ],
  certifications: [
    "24V DC|24vdc",
    "Dry Rated|DryRated",
    "Damp Rated|DampRated",
    "Wet Rated|WetRated",
  ].map((pair) => {
    const [certification, code] = pair.split("|");
    return {
      certification,
      certification_details: {
        certification_code: code,
        badge_image: `https://erp.test/${code}.svg`,
      },
    };
  }),
  spec_gallery: [
    {
      section: "Accessories Dimensions",
      title: "Mounting Clip",
      image: "https://erp.test/mc.jpg",
    },
    {
      section: "Accessories Dimensions",
      title: "Pivot Clip",
      image: "https://erp.test/pv.jpg",
    },
  ],
  output_options: {
    columns: ["50", "100", "250"],
    rows: [
      { label: "Fixture Wattage (White Lens)", values: ["0.8W", "1.7W", "—"] },
      {
        label: "Fixture Wattage (Black Lens)",
        values: ["1.7W", "2.5W", "6.4W"],
      },
      { label: "Fixture Wattage (Other Lenses)", values: ["—", "0.8W", "—"] },
    ],
  },
  delivered_lumens: {
    lenses: [
      { key: "white", label: "White" },
      { key: "frosted", label: "Frosted" },
      { key: "clear", label: "Clear" },
      { key: "black", label: "Black" },
    ],
    rows: [
      {
        output: "50 lm/ft",
        values: { white: "56", frosted: "—", clear: "—", black: "64" },
      },
      {
        output: "100 lm/ft",
        values: { white: "112", frosted: "98", clear: "99", black: "96" },
      },
    ],
  },
};

// The parts of the linear-fixtures spec sheet page the highlights touch (ids and classes as on
// illumenate.lighting/spec-sheet-templates/linear-fixtures).
const TEMPLATE = `<html><head></head><body>
<div class="cert-wrapper"><img class="cert-icon" src="placeholder.svg"></div>
<div id="specifications"><div id="output-options">
  <div class="table-title-wrapper"><div class="table-title">Output Options (lm/ft)</div><div id="output" class="table-title">#output</div></div>
  <div class="table-data-wrapper"><div class="table-item-wrapper"><div class="table-title">#t</div><div id="output-data" class="table-item">#d</div></div></div>
</div>
<div id="spec-data-item" class="spec-data-item"><div id="spec-data-title">#t</div><div id="spec-data-value">#v</div></div></div>
<div id="stock-lengths-section" class="section-wrapper stock-lengths">
  <div class="table-title-wrapper"><div class="spec-h2 no margin">Stock Lengths</div><div id="stock-length" class="spec-h2 wattage">#stock-length</div></div>
  <div id="stock-length-row" class="spec-data-item"><div id="stock-length-label" class="spec-h3">#stock-length-label</div><div id="stock-length-data" class="spec-body power">#stock-length-data</div></div>
  <div id="stock-length-row" class="spec-data-item last-row"><div id="stock-length-label" class="spec-h3">#stock-length-label</div><div id="stock-length-data" class="spec-body power">#stock-length-data</div></div>
</div>
<div id="delivered-lumens"><div class="table-title-wrapper"><div class="table-title">Output</div>
  <div id="lumen-table-lens" class="table-title">#l</div><div id="lumen-table-lens" class="table-title">#l</div>
  <div id="lumen-table-lens" class="table-title">#l</div><div id="lumen-table-lens" class="table-title">#l</div></div>
  <div class="table-data-wrapper"><div class="table-item-wrapper"><div id="output-item">#o</div>
  <div id="output-c1">#</div><div id="output-c2">#</div><div id="output-c3">#</div><div id="output-c4">#</div></div></div></div>
<div id="acc-dimensions"><div id="accdimension-item"><div id="accdimension-title">#t</div><img id="accdim-img"></div></div>
</body></html>`;

function render(product = PRODUCT) {
  // n8n hands the node fresh data on every run; the node adds fields to the product it reads.
  const inputs = {
    "(ilL) Fetch Webflow Template": { data: TEMPLATE },
    "Get Product Info": { message: { products: [structuredClone(product)] } },
  };
  const $ = (name) => ({ first: () => ({ json: inputs[name] }) });
  const html = vm.runInNewContext(`(function() {${FORMAT}\n})()`, { $ }).json
    .injected_html;
  const dom = new JSDOM(html, {
    runScripts: "dangerously",
    // jsdom has no innerText; the page script sets text with it, as browsers allow.
    beforeParse(window) {
      Object.defineProperty(window.HTMLElement.prototype, "innerText", {
        get() {
          return this.textContent;
        },
        set(value) {
          this.textContent = value;
        },
      });
    },
  });
  return dom.window.document;
}

// A cell's tag sits on the cell or on the span around its text.
const tagOf = (el) =>
  (el &&
    (el.getAttribute("data-highlight") ||
      el.querySelector("[data-highlight]")?.getAttribute("data-highlight"))) ||
  "";
const byText = (doc, selector, text) =>
  Array.from(doc.querySelectorAll(selector)).find(
    (el) => el.textContent.trim() === text
  );
const specValue = (doc, label, part) => {
  const row = Array.from(doc.querySelectorAll(".spec-data-item")).find((el) =>
    el.textContent.includes(label)
  );
  return byText(row, "[data-highlight], span", part);
};

test("specification rows tag CCT, Lens, Mounting and Finish values with their step", () => {
  const doc = render();
  assert.equal(tagOf(specValue(doc, "Light Color (CCT)", "3000K")), "2:30K");
  assert.equal(tagOf(specValue(doc, "Lens Options", "Black")), "3:BK");
  assert.equal(tagOf(specValue(doc, "Mounting Options", "Pivot Clip")), "5:PV");
  assert.equal(tagOf(specValue(doc, "Finish Options", "Black")), "6:BK");
  // Rows without a rule stay untagged.
  const cri = Array.from(doc.querySelectorAll(".spec-data-item")).find((el) =>
    el.textContent.includes("Color Rendering")
  );
  assert.equal(cri.querySelector("[data-highlight]"), null);
});

test("only the Dry/Wet certification icon of each rating is tagged", () => {
  const doc = render();
  const icons = Array.from(doc.querySelectorAll("img.cert-icon")).filter(
    (el) => el.style.display !== "none"
  );
  const tags = Object.fromEntries(
    icons.map((el) => [el.getAttribute("src").split("/").pop(), tagOf(el)])
  );
  assert.deepEqual(tags, {
    "24vdc.svg": "",
    "DryRated.svg": "1:20",
    "DampRated.svg": "1:54",
    "WetRated.svg": "1:67",
  });
});

test("Output Options: the output header, and the cells of the chosen lens rows need both", () => {
  const doc = render();
  const head = Array.from(
    doc.querySelectorAll("#output-options .table-title-wrapper .table-title")
  ).slice(1);
  assert.deepEqual(head.map(tagOf), ["4:50", "4:100", "4:250"]);
  const rows = Array.from(
    doc.querySelectorAll(
      "#output-options .table-data-wrapper .table-item-wrapper"
    )
  );
  const cells = rows.map((row) => Array.from(row.children).slice(1).map(tagOf));
  assert.deepEqual(cells[0], ["4:50+3:WH", "4:100+3:WH", "4:250+3:WH"]);
  assert.deepEqual(cells[1], ["4:50+3:BK", "4:100+3:BK", "4:250+3:BK"]);
  // Other Lenses: Frosted or Clear.
  assert.deepEqual(cells[2], [
    "4:50+3:FR 4:50+3:CL",
    "4:100+3:FR 4:100+3:CL",
    "4:250+3:FR 4:250+3:CL",
  ]);
  // Row labels are not tagged.
  assert.ok(rows.every((row) => tagOf(row.children[0]) === ""));
});

test("Delivered Lumens: output row label, lens header, and the value where they cross", () => {
  const doc = render();
  const head = Array.from(
    doc.querySelectorAll("#delivered-lumens .table-title-wrapper .table-title")
  );
  assert.deepEqual(head.map(tagOf), ["", "3:WH", "3:FR", "3:CL", "3:BK"]);
  const first = doc.querySelector(
    "#delivered-lumens .table-data-wrapper .table-item-wrapper"
  );
  const cells = Array.from(first.children);
  assert.equal(cells[0].textContent.trim(), "50 lm/ft");
  assert.equal(tagOf(cells[0]), "4:50");
  assert.equal(cells[4].textContent.trim(), "64");
  assert.equal(tagOf(cells[4]), "4:50+3:BK");
});

test("table and title tags sit on a span around the text, so the box fits the text", () => {
  const doc = render();
  const tagged = Array.from(
    doc.querySelectorAll(
      "#output-options [data-highlight], #delivered-lumens [data-highlight], #acc-dimensions [data-highlight]"
    )
  );
  assert.ok(tagged.length > 0);
  for (const el of tagged) {
    assert.equal(el.tagName, "SPAN", el.textContent);
    assert.equal(el.style.display, "inline-block", el.textContent);
  }
  const sixtyFour = byText(doc, "#delivered-lumens span", "64");
  assert.equal(sixtyFour.getAttribute("data-highlight"), "4:50+3:BK");
});

test("Accessories Dimensions titles take the Mounting step", () => {
  const doc = render();
  assert.equal(
    tagOf(byText(doc, "#acc-dimensions div > div", "Mounting Clip")),
    "5:MC"
  );
  assert.equal(
    tagOf(byText(doc, "#acc-dimensions div > div", "Pivot Clip")),
    "5:PV"
  );
});

test("Extrusion Kit Accessories Dimensions titles take the Mounting step too", () => {
  const doc = render({ ...PRODUCT, product_type: "Extrusion Kit" });
  assert.equal(
    tagOf(byText(doc, "#acc-dimensions div > div", "Mounting Clip")),
    "5:MC"
  );
  assert.equal(
    tagOf(byText(doc, "#acc-dimensions div > div", "Pivot Clip")),
    "5:PV"
  );
  // The kit gets none of the fixture-only tags.
  assert.equal(
    doc.querySelectorAll(
      "#output-options [data-highlight], #delivered-lumens [data-highlight]"
    ).length,
    0
  );
});

test("other product types get none of the fixture tags", () => {
  const doc = render({ ...PRODUCT, product_type: "LED Sheet" });
  assert.equal(
    doc.querySelectorAll(
      "#output-options [data-highlight], #delivered-lumens [data-highlight], img.cert-icon[data-highlight], #acc-dimensions [data-highlight]"
    ).length,
    0
  );
});

test("the product page highlights a tag when any of its alternatives has every part selected", () => {
  const dom = new JSDOM("<html><body></body></html>", {
    runScripts: "outside-only",
  });
  dom.window.eval(PAGE_SCRIPT);
  const match = dom.window.__illHighlightMatch;
  assert.equal(typeof match, "function");
  const picked = new Set(["3:bk", "4:50", "5:mc"]);
  assert.equal(match("4:50+3:BK", picked), true);
  assert.equal(match("4:50+3:WH", picked), false);
  assert.equal(match("4:100+3:FR 4:50+3:BK", picked), true);
  assert.equal(match("5:MC", picked), true);
  assert.equal(match("1:20", picked), false);
  assert.equal(match("", picked), false);
});

// Louvered lenses (owner, 2026-11-25): "White Lens / Linear Louver" and "White Lens / Hex Louver"
// are the White lens with a louver, so the Output Options "(White Lens)" row and the Delivered
// Lumens "White" column (the louvers have no row or column of their own) answer to all three.
test("louvered lenses count as their lens in Output Options and Delivered Lumens", () => {
  const product = structuredClone(PRODUCT);
  product.configurator_options.find(
    (o) => o.option_type === "Lens Appearance"
  ).allowed_values_json = values([
    ["WH", "White"],
    ["WX", "White Lens / Hex Louver"],
    ["WL", "White Lens / Linear Louver"],
  ]);
  product.configurator_options.find(
    (o) => o.option_type === "Output Level"
  ).allowed_values_json = JSON.stringify({
    lensMap: Object.fromEntries(
      ["WH", "WX", "WL"].map((lens) => [
        lens,
        [
          { code: "50", label: "50 lm/ft" },
          { code: "200", label: "200 lm/ft" },
        ],
      ])
    ),
  });
  product.specifications.find(
    (s) => s.spec_label === "Lens Options"
  ).spec_value = "White, White Lens / Hex Louver, White Lens / Linear Louver";
  product.output_options = {
    columns: ["50", "200"],
    rows: [{ label: "Fixture Wattage (White Lens)", values: ["0.8W", "3.6W"] }],
  };
  product.delivered_lumens = {
    lenses: [{ key: "white", label: "White" }],
    rows: [{ output: "200 lm/ft", values: { white: "224" } }],
  };
  const doc = render(product);
  const white = "3:WH 3:WX 3:WL";
  const cells = Array.from(
    doc.querySelectorAll(
      "#output-options .table-data-wrapper .table-item-wrapper"
    )
  ).map((row) => Array.from(row.children).slice(1).map(tagOf));
  assert.deepEqual(cells[0], [
    "4:50+3:WH 4:50+3:WX 4:50+3:WL",
    "4:200+3:WH 4:200+3:WX 4:200+3:WL",
  ]);
  const lensHead = Array.from(
    doc.querySelectorAll("#delivered-lumens .table-title-wrapper .table-title")
  ).slice(1);
  assert.deepEqual(lensHead.map(tagOf), [white]);
  const value = doc.querySelector(
    "#delivered-lumens .table-data-wrapper .table-item-wrapper"
  );
  assert.equal(tagOf(value.children[1]), "4:200+3:WH 4:200+3:WX 4:200+3:WL");
  // The Lens Options row keeps one tag per option.
  assert.equal(
    tagOf(specValue(doc, "Lens Options", "White Lens / Linear Louver")),
    "3:WL"
  );
});

// One Delivered Lumens column per lens (owner, 2026-12-22): a louvered lens with its own column or
// row takes its own tag, and the page's four lens cells are no limit.
test("each lens has its own Delivered Lumens column, however many there are", () => {
  const product = structuredClone(PRODUCT);
  const lenses = [
    ["WH", "White"],
    ["WX", "White Lens / Hex Louver"],
    ["WL", "White Lens / Linear Louver"],
    ["OX", "Clear Optical Lens / Hex Louver"],
    ["AM", "Amber"],
  ];
  product.configurator_options.find(
    (o) => o.option_type === "Lens Appearance"
  ).allowed_values_json = values(lenses);
  product.output_options = {
    columns: ["50"],
    rows: [
      { label: "Fixture Wattage (White Lens)", values: ["0.8W"] },
      { label: "Fixture Wattage (White Lens / Hex Louver)", values: ["1.7W"] },
      { label: "Fixture Wattage (Other Lenses)", values: ["2.5W"] },
    ],
  };
  product.delivered_lumens = {
    lenses: lenses.map(([, label]) => ({ key: label, label })),
    rows: [
      {
        output: "50 lm/ft",
        values: Object.fromEntries(lenses.map(([, label], i) => [label, String(50 + i)])),
      },
    ],
  };
  const doc = render(product);
  const head = Array.from(
    doc.querySelectorAll("#delivered-lumens .table-title-wrapper .table-title")
  ).slice(1);
  assert.deepEqual(head.map((el) => el.textContent), lenses.map(([, label]) => label));
  assert.deepEqual(head.map(tagOf), lenses.map(([code]) => `3:${code}`));
  const cells = Array.from(
    doc.querySelector("#delivered-lumens .table-data-wrapper .table-item-wrapper").children
  ).slice(1);
  assert.deepEqual(cells.map((el) => el.textContent), ["50", "51", "52", "53", "54"]);
  assert.deepEqual(cells.map(tagOf), lenses.map(([code]) => `4:50+3:${code}`));
  const options = Array.from(
    doc.querySelectorAll("#output-options .table-data-wrapper .table-item-wrapper")
  ).map((row) => tagOf(row.children[1]));
  assert.deepEqual(options, [
    "4:50+3:WH 4:50+3:WL",
    "4:50+3:WX",
    "4:50+3:OX 4:50+3:AM",
  ]);
});

// LED and COB Tape (owner, 2026-12-02; data: led-hd-sw). The IP Rating step ties to the
// Dry/Damp/Wet Rated badges through the environment ratings of the allowed tape specs.
const TAPE = {
  product_name: "Static White LED Tape",
  product_slug: "led-hd-sw",
  product_type: "LED Tape",
  tape_neon_template: "led-hd-sw",
  environment_ratings: { Dry: "20", Damp: "54", Wet: "67" },
  specifications: [
    { spec_label: "Light Color (CCT)", spec_value: "2700K, 3000K", display_order: 40 },
    { spec_label: "Mounting Options", spec_value: "3M Adhesive Backing", display_order: 80 },
    { spec_label: "Finish Options", spec_value: "White PCB", display_order: 90 },
    { spec_label: "Watts per Foot", spec_value: "0.8, 1.7, 2.5", display_order: 20 },
  ],
  configurator_options: [
    { option_step: 1, option_type: "IP Rating", option_label: "IP Rating", allowed_values_json: values([["20", "IP20"], ["54", "IP54"], ["67", "IP67"]]) },
    { option_step: 2, option_type: "CCT", option_label: "CCT", allowed_values_json: values([["27K", "2700K"], ["30K", "3000K"]]) },
    { option_step: 3, option_type: "Output Level", option_label: "Output", allowed_values_json: values([["100", "100 lm/ft"], ["200", "200 lm/ft"], ["300", "300 lm/ft"]]) },
    { option_step: 4, option_type: "PCB Mounting", option_label: "Mounting", allowed_values_json: values([["3M", "3M Adhesive Backing"]]) },
    { option_step: 5, option_type: "PCB Finish", option_label: "Finish", allowed_values_json: values([["WH", "White"]]) },
  ],
  certifications: PRODUCT.certifications,
  output_options: {
    columns: ["100", "200", "300"],
    rows: [{ label: "Watts per Foot", values: ["0.8W", "1.7W", "2.5W"] }],
  },
};

test("tape: CCT, Mounting and Finish rows take their step; the output table its Output step", () => {
  const doc = render(TAPE);
  assert.equal(tagOf(specValue(doc, "Light Color (CCT)", "3000K")), "2:30K");
  assert.equal(tagOf(specValue(doc, "Mounting Options", "3M Adhesive Backing")), "4:3M");
  assert.equal(tagOf(specValue(doc, "Finish Options", "White PCB")), "5:WH");
  const head = Array.from(doc.querySelectorAll("#output-options .table-title-wrapper .table-title")).slice(1);
  assert.deepEqual(head.map(tagOf), ["3:100", "3:200", "3:300"]);
  const row = doc.querySelector("#output-options .table-data-wrapper .table-item-wrapper");
  assert.equal(row.children[0].textContent, "Watts per Foot");
  assert.deepEqual(Array.from(row.children).slice(1).map(tagOf), ["3:100", "3:200", "3:300"]);
});

test("tape: the Dry/Damp/Wet Rated badges take the IP Rating option of their environment rating", () => {
  const doc = render(TAPE);
  const icons = Array.from(doc.querySelectorAll("img.cert-icon")).filter((el) => el.style.display !== "none");
  const tags = Object.fromEntries(icons.map((el) => [el.getAttribute("src").split("/").pop(), tagOf(el)]));
  assert.deepEqual(tags, { "24vdc.svg": "", "DryRated.svg": "1:20", "DampRated.svg": "1:54", "WetRated.svg": "1:67" });
});

test("tape without an Output Options table: Watts per Foot values take the output in the same place", () => {
  const doc = render({ ...TAPE, output_options: { columns: [], rows: [] } });
  assert.equal(tagOf(specValue(doc, "Watts per Foot", "1.7")), "3:200");
  assert.equal(tagOf(specValue(doc, "Watts per Foot", "0.8")), "3:100");
});

// LED Neon as tape (owner, 2026-12-09; data: non-dgl-tw), with its Mounting Method and Finish steps.
const NEON = {
  ...TAPE,
  product_name: "Glacier: Douglas [TB] Tunable White",
  product_slug: "non-dgl-tw",
  product_type: "LED Neon",
  tape_neon_template: "non-dgl-tw",
  environment_ratings: { Damp: "54" },
  specifications: [
    { spec_label: "Light Color (CCT)", spec_value: "1800K-4000K", display_order: 50 },
    { spec_label: "Mounting Options", spec_value: "3M Adhesive Backing", display_order: 80 },
    { spec_label: "Finish Options", spec_value: "Black, White", display_order: 90 },
  ],
  configurator_options: [
    { option_step: 1, option_type: "IP Rating", option_label: "IP Rating", allowed_values_json: values([["54", "IP54"]]) },
    { option_step: 2, option_type: "CCT", option_label: "CCT", allowed_values_json: values([["1840K", "1800K-4000K"]]) },
    { option_step: 3, option_type: "Output Level", option_label: "Output", allowed_values_json: values([["100", "100 lm/ft"]]) },
    { option_step: 4, option_type: "Mounting Method", option_label: "Mounting", allowed_values_json: values([["3M", "3M Adhesive Backing"]]) },
    { option_step: 5, option_type: "Finish", option_label: "Finish", allowed_values_json: values([["WH", "White"], ["BK", "Black"]]) },
  ],
  output_options: { columns: ["100"], rows: [{ label: "Watts per Foot", values: ["2.7W"] }] },
};

test("LED Neon: CCT, Mounting and Finish rows, the output table and the Damp badge take their step", () => {
  const doc = render(NEON);
  assert.equal(tagOf(specValue(doc, "Light Color (CCT)", "1800K-4000K")), "2:1840K");
  assert.equal(tagOf(specValue(doc, "Mounting Options", "3M Adhesive Backing")), "4:3M");
  assert.equal(tagOf(specValue(doc, "Finish Options", "Black")), "5:BK");
  assert.equal(tagOf(specValue(doc, "Finish Options", "White")), "5:WH");
  const row = doc.querySelector("#output-options .table-data-wrapper .table-item-wrapper");
  assert.deepEqual(Array.from(row.children).slice(1).map(tagOf), ["3:100"]);
  const damp = Array.from(doc.querySelectorAll("img.cert-icon")).find((el) => el.getAttribute("src").endsWith("DampRated.svg"));
  assert.equal(tagOf(damp), "1:54");
});

// Pre-Assembled fixtures (G1, owner 2026-12-19): the template's Stock Lengths table (wattage_table)
// fills #stock-lengths-section, one column per stock length, and hides Output Options. The picked
// length's column is tagged with its Length option.
const STOCK = {
  ...PRODUCT,
  configurator_options: [
    ...PRODUCT.configurator_options,
    {
      option_step: 7,
      option_type: "Length",
      option_label: "Length",
      allowed_values_json: values([
        ["2", "2 ft"],
        ["4", "4 ft"],
        ["8", "8 ft"],
      ]),
    },
  ],
  wattage_table: {
    columns: ["2 ft", "4 ft", "8 ft"],
    sections: {
      specifications: [
        { label: "Wattage (410 lm/ft)", values: ["8W", "16W", "32W"] },
        { label: "Delivered Lumens (410 lm/ft)", values: ["780 lm", "1640 lm", "3360 lm"] },
        { label: "Max Run (410 lm/ft)", values: ["20 pcs", "10 pcs", "5 pcs"] },
      ],
      input: [],
      output: [],
      dimming: [],
    },
  },
};

test("Pre-Assembled: Stock Lengths shows one column per length and hides Output Options", () => {
  const doc = render(STOCK);
  const section = doc.getElementById("stock-lengths-section");
  assert.ok(!section.classList.contains("stock-lengths"), "hiding class removed");
  assert.equal(doc.getElementById("output-options").style.display, "none");
  // Output Options is only hidden: its columns still drive the Output step.
  assert.equal(doc.querySelectorAll("#output-options .table-title-wrapper .table-title").length, 4);
  const headers = Array.from(section.querySelectorAll(".spec-h2.wattage")).map((el) => el.textContent);
  assert.deepEqual(headers, ["2 ft", "4 ft", "8 ft"]);
  const rows = Array.from(section.querySelectorAll(".spec-data-item"));
  assert.deepEqual(
    rows.map((row) => row.querySelector(".spec-h3").textContent),
    ["Wattage (410 lm/ft)", "Delivered Lumens (410 lm/ft)", "Max Run (410 lm/ft)"]
  );
  assert.deepEqual(
    Array.from(rows[1].querySelectorAll(".spec-body")).map((el) => el.textContent),
    ["780 lm", "1640 lm", "3360 lm"]
  );
  assert.deepEqual(rows.map((row) => row.classList.contains("last-row")), [false, false, true]);
  assert.equal(section.querySelectorAll("[id]").length, 0, "pattern ids removed");
  assert.ok(!section.textContent.includes("#stock-length"), "no placeholders left");
});

test("Pre-Assembled: each Stock Lengths value takes its column's Length option", () => {
  const doc = render(STOCK);
  const row = doc.querySelectorAll("#stock-lengths-section .spec-data-item")[0];
  assert.deepEqual(
    Array.from(row.querySelectorAll(".spec-body")).map(tagOf),
    ["7:2", "7:4", "7:8"]
  );
  // Headers stay untagged, as on the power supply sheet.
  assert.equal(doc.querySelector("#stock-lengths-section .spec-h2.wattage[data-highlight]"), null);
});

test("a fixture without stock lengths keeps Stock Lengths hidden and Output Options shown", () => {
  for (const product of [PRODUCT, { ...PRODUCT, wattage_table: { columns: [], sections: { specifications: [] } } }]) {
    const doc = render(product);
    assert.ok(doc.getElementById("stock-lengths-section").classList.contains("stock-lengths"));
    assert.notEqual(doc.getElementById("output-options").style.display, "none");
    assert.ok(doc.getElementById("stock-length-row"), "pattern left untouched");
  }
});
