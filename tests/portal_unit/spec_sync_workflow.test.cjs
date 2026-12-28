// The spec generator & Webflow sync workflow (W1 spec sheet, W2 product sync).
// n8n_workflows/spec_sync_staging.json is the live staging workflow, exported;
// n8n_workflows/spec_sync_production.json is built from it by tools/build_spec_sync_workflow.py
// (docs/superpowers/plans/2026-11-23-spec-sync-production-linear-fixtures.md).
const assert = require("assert");
const fs = require("fs");

const staging = JSON.parse(
  fs.readFileSync("n8n_workflows/spec_sync_staging.json", "utf8")
);

// The repo's paste-in copies of the large Code nodes.
const LIB_NODES = {
  "n8n_workflows/lib/spec_sheet_record.js": "Get Product Info",
  "n8n_workflows/lib/ill_format_data_to_inject.js":
    "(ilL) Format Data to Inject",
  "n8n_workflows/lib/ill_transform_to_webflow.js":
    "(ilL) Transform to Webflow Format",
};

const node = (flow, name) => {
  const found = flow.nodes.find((item) => item.name === name);
  assert.ok(found, `node ${name}`);
  return found;
};

function nodeRefs(flow) {
  const refs = [];
  const walk = (value) => {
    if (typeof value === "string") {
      for (const match of value.matchAll(/\$\(\s*['"]([^'"]+)['"]\s*\)/g))
        refs.push(match[1]);
    } else if (value && typeof value === "object") {
      Object.values(value).forEach(walk);
    }
  };
  flow.nodes.forEach((item) => walk(item.parameters));
  return refs;
}

// A leading run of // comment lines (the repo files' "paste into the node" header) is not code.
const body = (code) =>
  code
    .trim()
    .replace(/^(\/\/[^\n]*\n)+/, "")
    .trim();

function test_lib_snippets_match_live_nodes() {
  for (const [file, name] of Object.entries(LIB_NODES)) {
    assert.equal(
      body(fs.readFileSync(file, "utf8")),
      body(node(staging, name).parameters.jsCode),
      `${file} drifted from ${name}`
    );
  }
}

function test_staging_error_path_has_no_missing_node_refs() {
  const names = new Set(staging.nodes.map((item) => item.name));
  const missing = nodeRefs(staging).filter((name) => !names.has(name));
  assert.deepEqual(
    [...new Set(missing)],
    [],
    "expressions name nodes that do not exist"
  );
}

// --- (ilL) Format Data to Inject ------------------------------------------------------------

// Runs the node's code the way n8n does: $('<node>').first().json, and the code's own return.
function runFormat(templateHtml, product) {
  const code = fs.readFileSync(
    "n8n_workflows/lib/ill_format_data_to_inject.js",
    "utf8"
  );
  const inputs = {
    "(ilL) Fetch Webflow Template": { data: templateHtml },
    "Get Product Info": { message: { products: [product] } },
  };
  const $ = (name) => ({ first: () => ({ json: inputs[name] }) });
  return require("vm").runInNewContext(`(function() {${code}\n})()`, { $ })
    .json;
}

// Runs the Format node and draws its page in Chromium (render_spec_page.cjs); null, with a note,
// where Playwright is not installed.
function renderPage(templateHtml, product) {
  const out = runFormat(templateHtml, product);
  const run = require("child_process").spawnSync(
    process.execPath,
    ["tests/portal_unit/render_spec_page.cjs"],
    { input: out.injected_html, encoding: "utf8" }
  );
  if (run.status === 3) {
    console.log("  (skipped: Playwright is not installed)");
    return null;
  }
  assert.equal(run.status, 0, run.stderr);
  return run.stdout;
}

const textOf = (html, id) => {
  const found = [...html.matchAll(new RegExp(`id="${id}"[^>]*>([^<]*)<`, "g"))];
  return found.map((match) => match[1].trim());
};

const CONTROLLER_BUILDER_PAGE =
  '<html><head></head><body><div id="part-no-builder"><div class="part-no-wrapper">' +
  '<div class="part-1-wrapper"><div id="series-code" class="part-no-code-input"></div>' +
  '<div id="series-options"><div id="series-btn"></div><div id="series-code" class="part-no-code"></div>' +
  '<div id="series-desc"></div></div></div><div class="part-no-dash">-</div>' +
  '<div class="part-no-section"><div id="part-no-title"></div><div id="part-no-code-input"></div>' +
  '<div id="part-no-options"><div id="part-no-btn"></div><div id="part-no-code"></div><div id="part-no-desc"></div></div></div>' +
  "</div></div></body></html>";

const controllerRecord = (extra) => ({
  product_slug: "bled-pwm-5c-sf",
  product_name: "Bluetooth Mesh Decoder - 5 Channels",
  product_type: "Controller",
  controller_template: "BLED-PWM-5C-SF",
  configurator_options: [
    {
      option_step: 1,
      option_type: "Controller Type",
      option_label: "Controller Type",
      allowed_values_json: JSON.stringify([{ code: "PWM", label: "PWM", is_default: true }]),
    },
  ],
  ...extra,
});

function test_controller_series_block_uses_the_template_series() {
  const html = renderPage(
    CONTROLLER_BUILDER_PAGE,
    controllerRecord({ series_code: "BLED", series_name: "Bluetooth Mesh Decoder" })
  );
  if (!html) return;
  assert.deepEqual(textOf(html, "series-code"), ["BLED", "BLED"]);
  assert.deepEqual(textOf(html, "series-desc"), ["ilLumenate Bluetooth Mesh Decoder"]);
}

function test_controller_without_a_series_keeps_the_template_code() {
  const html = renderPage(CONTROLLER_BUILDER_PAGE, controllerRecord({}));
  if (!html) return;
  assert.deepEqual(textOf(html, "series-code"), ["BLED-PWM-5C-SF", "BLED-PWM-5C-SF"]);
  assert.deepEqual(textOf(html, "series-desc"), [
    "ilLumenate Bluetooth Mesh Decoder - 5 Channels",
  ]);
}

function test_series_fields_do_not_change_other_product_types() {
  const html = renderPage(
    CONTROLLER_BUILDER_PAGE,
    controllerRecord({ product_type: "LED Neon", series_code: "BLED", series_name: "Other" })
  );
  if (!html) return;
  assert.deepEqual(textOf(html, "series-code"), ["BLED-PWM-5C-SF", "BLED-PWM-5C-SF"]);
}

function test_pre_assembled_fixture_series_block_is_its_sku_series_code() {
  const template = { name: "ILL-LNC-SW", template_code: "ILL-LNC-SW", template_name: "Lance", series_code: "LIN-LNC-SW" };
  const context = { template_doctype: "ilL-Fixture-Template", template_id: "ILL-LNC-SW", product_type: "Fixture Template" };
  const { configurator_options } = controllerRecord({});
  const sheet = (values) =>
    renderPage(CONTROLLER_BUILDER_PAGE, { ...runRecord({ ...template, ...values }, context), configurator_options });
  const html = sheet({});
  if (!html) return;
  assert.deepEqual(textOf(html, "series-code"), ["LIN-LNC-SW", "LIN-LNC-SW"]);
  assert.deepEqual(textOf(html, "series-desc"), ["ilLumenate Lance"]);
  // ERPNext sends no series_code for a Built In-House fixture: it keeps the template code.
  assert.deepEqual(textOf(sheet({ series_code: "" }), "series-code"), ["ILL-LNC-SW", "ILL-LNC-SW"]);
}

// --- Power supply (Driver) spec sheet: /spec-sheet-templates/power-supply ----------------------

// Runs "Get Product Info" (spec_sheet_record.js) on a get_spec_sheet_data reply; plain objects out.
function runRecord(template, context) {
  const code = fs.readFileSync("n8n_workflows/lib/spec_sheet_record.js", "utf8");
  const input = { message: { template, context: context || {} } };
  const $input = { first: () => ({ json: input }) };
  const out = require("vm").runInNewContext(`(function() {${code}\n})()`, { $input });
  return JSON.parse(JSON.stringify(out[0].json.message.products[0]));
}

function test_driver_record_pivots_the_wattage_table() {
  const cell = (section, spec_label, column_label, value) => ({ section, spec_label, column_label, value });
  const record = runRecord(
    {
      name: "ILL-PS-24V",
      wattage_specs: [
        cell("Specifications", "Dimensions", "30W", "4 x 2 x 1 in"),
        cell("Specifications", "Dimensions", "60W", "5 x 2 x 1 in"),
        cell("Specifications", "Dimensions", "96W", "6 x 2 x 1 in"),
        cell("Input", "Input Voltage", "30W", "120-277V"),
        cell("Input", "Input Voltage", "60W", "120-277V"),
        cell("Input", "Input Voltage", "96W", "—"),
        cell("Output", "Output Voltage", "30W", "24V"),
        cell("Output", "Output Voltage", "60W", "24V"),
        cell("Output", "Output Voltage", "96W", "24V\n12V (12)"),
        cell("Output", "Max Output Current", "30W", "1.25A"),
        cell("Output", "Max Output Current", "60W", "2.5A"),
        cell("Output", "Max Output Current", "96W", "4A"),
      ],
      safety_certifications: "UL Listed, Class 2",
      operating_temperature: "-4°F (-20°C) to 122°F (50°C)",
    },
    { template_doctype: "ilL-Driver-Template", template_id: "ILL-PS-24V", product_type: "Driver" }
  );
  assert.deepEqual(record.wattage_table, {
    columns: ["30W", "60W", "96W"],
    sections: {
      specifications: [{ label: "Dimensions", values: ["4 x 2 x 1 in", "5 x 2 x 1 in", "6 x 2 x 1 in"] }],
      input: [{ label: "Input Voltage", values: ["120-277V", "120-277V", "—"] }],
      output: [
        { label: "Output Voltage", values: ["24V", "24V", "24V\n12V (12)"] },
        { label: "Max Output Current", values: ["1.25A", "2.5A", "4A"] },
      ],
      dimming: [],
    },
  });
  assert.deepEqual(record.safety, {
    certifications: "UL Listed, Class 2",
    operating_temperature: "-4°F (-20°C) to 122°F (50°C)",
  });
  assert.equal(record.driver_template, "ILL-PS-24V");
  // Other templates get an empty table and empty safety facts.
  const other = runRecord({ name: "ILL-SH01-SW" }, { template_doctype: "ilL-Fixture-Template" });
  assert.deepEqual(other.wattage_table, {
    columns: [],
    sections: { specifications: [], input: [], output: [], dimming: [] },
  });
  assert.deepEqual(other.safety, { certifications: "", operating_temperature: "" });
}

// The live page's structure (source saved 2026-12-08): ids repeat across the sections.
const PS_VALUE = '<div id="wattage-specs" class="spec-body power">#wattage-specs</div>';
const psRow = (last) =>
  `<div id="spec-data-item" class="spec-data-item${last ? " last-row" : ""}">` +
  '<div id="spec-data-title" class="spec-h3">#spec-data-title</div>' +
  PS_VALUE.repeat(3) +
  "</div>";
const psSection = (id, title, headers) =>
  `<div id="${id}" class="section-wrapper"><div class="${headers ? "table" : "spec"}-title-wrapper"><div class="spec-h2">${title}</div>` +
  (headers || "") +
  "</div>" +
  psRow(false) +
  psRow(true) +
  "</div>";
const POWER_SUPPLY_PAGE =
  '<html><head></head><body><div class="spec-main-wrapper">' +
  psSection(
    "wattage-section",
    "Specifications",
    '<div id="wattage" class="spec-h2 wattage">#wattage</div>'.repeat(3)
  ) +
  psSection("input", "input") +
  psSection("output", "output") +
  psSection("dimming", "dimming") +
  '<div id="safety" class="section-wrapper"><div class="spec-title-wrapper"><div class="spec-h2">safety compliance</div></div>' +
  '<div id="spec-data-item" class="spec-data-item"><div class="spec-h3">Certifications</div>' +
  '<div id="power-safety-cert" class="spec-body power">#power-safety-cert</div></div>' +
  '<div id="spec-data-item" class="spec-data-item last-row"><div class="spec-h3">Operating Temperature</div>' +
  '<div id="power-oper-temp" class="spec-body power">#power-oper-temp</div></div></div>' +
  CONTROLLER_BUILDER_PAGE.slice(
    CONTROLLER_BUILDER_PAGE.indexOf('<div id="part-no-builder">'),
    CONTROLLER_BUILDER_PAGE.lastIndexOf("</body>")
  ) +
  "</div></body></html>";

const driverRecord = (extra) => ({
  product_slug: "ill-ps-24v",
  product_name: "Power Supply 24V",
  product_type: "Driver",
  driver_template: "ILL-PS-24V",
  configurator_options: controllerRecord({}).configurator_options,
  specifications: [{ spec_label: "Generic Row", spec_value: "generic value", display_order: 1 }],
  wattage_table: {
    columns: ["30W", "60W", "96W"],
    sections: {
      specifications: [
        { label: "Dimensions", values: ["4 x 2", "5 x 2", "6 x 2"] },
        { label: "Weight", values: ["1 lb", "2 lb", "—"] },
      ],
      input: [{ label: "Input Voltage", values: ["120-277V", "120-277V", "120-277V"] }],
      output: [{ label: "Output Voltage", values: ["24V", "24V", "24V"] }],
      dimming: [],
    },
  },
  safety: { certifications: "UL Listed, Class 2", operating_temperature: "-4°F (-20°C) to 122°F (50°C)" },
  ...extra,
});

// One section of the drawn page, from its id to the next section (or the builder).
const sectionOf = (html, id) => {
  const start = html.indexOf(`id="${id}"`);
  const from = html.indexOf(">", start);
  const ends = ['class="section-wrapper', 'id="part-no-builder"']
    .map((marker) => html.indexOf(marker, from))
    .filter((index) => index !== -1);
  return html.slice(start, ends.length ? Math.min(...ends) : undefined);
};
const textsOf = (html, pattern) =>
  [...html.matchAll(new RegExp(`${pattern}[^>]*>([^<]*)<`, "g"))].map((match) => match[1].trim());

function test_driver_sheet_fills_one_column_per_wattage() {
  const html = renderPage(POWER_SUPPLY_PAGE, driverRecord({}));
  if (!html) return;
  const specs = sectionOf(html, "wattage-section");
  assert.deepEqual(textsOf(specs, 'class="spec-h2 wattage"'), ["30W", "60W", "96W"]);
  assert.ok(!html.includes('id="wattage"'), "header ids removed");
  assert.deepEqual(textsOf(specs, 'id="spec-data-title"'), ["Dimensions", "Weight"]);
  assert.deepEqual(textsOf(specs, 'class="spec-body power"'), ["4 x 2", "5 x 2", "6 x 2", "1 lb", "2 lb", "—"]);
  assert.deepEqual(
    [...specs.matchAll(/class="(spec-data-item[^"]*)"/g)].map((match) => match[1]),
    ["spec-data-item", "spec-data-item last-row"]
  );
  const input = sectionOf(html, "input");
  assert.deepEqual(textsOf(input, 'id="spec-data-title"'), ["Input Voltage"]);
  assert.deepEqual(textsOf(input, 'class="spec-body power"'), ["120-277V", "120-277V", "120-277V"]);
  assert.deepEqual(
    [...input.matchAll(/class="(spec-data-item[^"]*)"/g)].map((match) => match[1]),
    ["spec-data-item last-row"]
  );
  assert.deepEqual(textsOf(sectionOf(html, "output"), 'class="spec-body power"'), ["24V", "24V", "24V"]);
  // The filled sections only: an empty section is hidden, not emptied.
  for (const id of ["wattage-section", "input", "output"]) {
    const section = sectionOf(html, id);
    assert.ok(!section.includes('id="wattage-specs"'), `${id}: cell ids removed`);
    assert.ok(!section.includes("#wattage-specs"), `${id}: no placeholder cells left`);
  }
  // No Dimming rows: the section is hidden.
  assert.ok(/id="dimming"[^>]*display: none/.test(html), "empty Dimming hidden");
  assert.ok(!/id="wattage-section"[^>]*display: none/.test(html));
  // The generic specifications block is skipped for drivers.
  assert.ok(!html.includes("Generic Row"), "generic specifications not drawn");
  // Safety compliance.
  const safety = sectionOf(html, "safety");
  assert.deepEqual(textsOf(safety, 'id="power-safety-cert"'), ["UL Listed, Class 2"]);
  assert.deepEqual(textsOf(safety, 'id="power-oper-temp"'), ["-4°F (-20°C) to 122°F (50°C)"]);
  assert.ok(!safety.includes("display: none"), "both safety rows shown");
}

// The picked wattage's column is highlighted (owner, 2026-12-10): every cell of a wattage column
// in Specifications, Input, Output and Dimming takes its Wattage option's tag; Safety takes none.
function test_driver_sheet_tags_each_wattage_column() {
  const html = renderPage(
    POWER_SUPPLY_PAGE,
    driverRecord({
      configurator_options: [
        {
          option_step: 1,
          option_type: "Wattage",
          option_label: "Wattage",
          allowed_values_json: JSON.stringify([
            { value: "30", label: "30W", code: "30" },
            { value: "60", label: "60W", code: "60" },
            { value: "96", label: "96W", code: "96" },
          ]),
        },
      ],
    })
  );
  if (!html) return;
  const tagsOf = (section) => [...section.matchAll(/data-highlight="([^"]*)"[^>]*>([^<]*)</g)].map((m) => [m[1], m[2]]);
  assert.deepEqual(tagsOf(sectionOf(html, "wattage-section")), [
    ["1:30", "4 x 2"], ["1:60", "5 x 2"], ["1:96", "6 x 2"],
    ["1:30", "1 lb"], ["1:60", "2 lb"], ["1:96", "—"],
  ]);
  assert.deepEqual(tagsOf(sectionOf(html, "input")), [["1:30", "120-277V"], ["1:60", "120-277V"], ["1:96", "120-277V"]]);
  assert.deepEqual(tagsOf(sectionOf(html, "output")).map((t) => t[0]), ["1:30", "1:60", "1:96"]);
  assert.ok(!sectionOf(html, "safety").includes("data-highlight"), "safety not tagged");
  assert.ok(!sectionOf(html, "wattage-section").match(/class="spec-h2 wattage"[^>]*data-highlight/), "headers not tagged");
}

function test_driver_sheet_with_one_column_has_no_headers() {
  const html = renderPage(
    POWER_SUPPLY_PAGE,
    driverRecord({
      wattage_table: {
        columns: ["60W"],
        sections: { specifications: [{ label: "Dimensions", values: ["5 x 2"] }], input: [], output: [], dimming: [] },
      },
    })
  );
  if (!html) return;
  const specs = sectionOf(html, "wattage-section");
  assert.deepEqual(textsOf(specs, 'class="spec-h2 wattage"'), []);
  assert.deepEqual(textsOf(specs, 'class="spec-body power"'), ["5 x 2"]);
  for (const id of ["input", "output", "dimming"])
    assert.ok(new RegExp(`id="${id}"[^>]*display: none`).test(html), `${id} hidden`);
}

function test_driver_safety_rows_hide_when_empty() {
  const one = renderPage(
    POWER_SUPPLY_PAGE,
    driverRecord({ safety: { certifications: "UL Listed", operating_temperature: "" } })
  );
  if (!one) return;
  const safety = sectionOf(one, "safety");
  assert.deepEqual(textsOf(safety, 'id="power-safety-cert"'), ["UL Listed"]);
  assert.ok(
    /style="display: none;"><div class="spec-h3">Operating Temperature/.test(safety),
    "empty temperature row hidden"
  );
  assert.ok(!/style="display: none;"><div class="spec-h3">Certifications/.test(safety));
  assert.ok(!/id="safety"[^>]*display: none/.test(one));
  const none = renderPage(
    POWER_SUPPLY_PAGE,
    driverRecord({ safety: { certifications: "", operating_temperature: "" } })
  );
  if (!none) return;
  assert.ok(/id="safety"[^>]*display: none/.test(none), "no safety facts: section hidden");
}

function test_driver_series_block_uses_the_template_series() {
  const html = renderPage(
    POWER_SUPPLY_PAGE,
    driverRecord({ series_code: "PS", series_name: "AC to DC Constant Voltage Power Supply" })
  );
  if (!html) return;
  assert.deepEqual(textOf(html, "series-code"), ["PS", "PS"]);
  assert.deepEqual(textOf(html, "series-desc"), ["ilLumenate AC to DC Constant Voltage Power Supply"]);
}

const OVERVIEW_PAGE =
  '<html><head></head><body><div id="product-overview" class="section-wrapper"><div class="spec-h2">Product overview</div>' +
  '<img src="placeholder.svg" id="product-overview-img" class="overview-dims-img"/></div>' +
  '<div id="dimensions" class="section-wrapper"><img src="placeholder.svg" id="spec-dims-img"/></div></body></html>';

const overviewSection = (html) =>
  html.slice(html.indexOf('id="product-overview"'), html.indexOf('id="dimensions"'));

function test_overview_rows_fill_the_overview_image() {
  const html = renderPage(
    OVERVIEW_PAGE,
    controllerRecord({
      dimensions_image_dark: "https://x/dims.png",
      spec_gallery: [
        { section: "Overview", image: "https://x/one.png", title: "" },
        { section: "Overview", image: "https://x/two.png", title: "" },
        { section: "Dimensions", image: "https://x/other.png", title: "" },
      ],
    })
  );
  if (!html) return;
  const section = overviewSection(html);
  assert.deepEqual(
    [...section.matchAll(/<img[^>]*src="([^"]+)"/g)].map((match) => match[1]),
    ["https://x/one.png", "https://x/two.png"]
  );
  // The first image keeps the id so the template's #product-overview-img styles apply.
  assert.equal((section.match(/id="product-overview-img"/g) || []).length, 1);
  assert.ok(/<img[^>]*id="product-overview-img"[^>]*src="https:\/\/x\/one.png"|<img[^>]*src="https:\/\/x\/one.png"[^>]*id="product-overview-img"/.test(section));
  assert.ok(html.includes('src="https://x/dims.png"'), "dimensions image lands under Dimensions");
}

function test_no_overview_rows_hide_the_section() {
  const html = renderPage(OVERVIEW_PAGE, controllerRecord({ spec_gallery: [] }));
  if (!html) return;
  assert.ok(/id="product-overview"[^>]*display: none/.test(html));
}

function test_footer_star_is_drawn_without_a_font() {
  // The PDF renderer has no font with U+2726, so the footer showed empty boxes (owner, 2026-11-24).
  const footer =
    '<html><head></head><body><div class="spec-footer">PO BOX 297 <span class="spec-footer-star">✦</span> +1 (425)' +
    ' <span class="spec-footer-star">✦</span> info</div>' +
    '<div class="spec-footer">Subject to change <span class="text-span-3">✦</span> <span id="generated-date">x</span></div></body></html>';
  const out = runFormat(footer, {
    product_slug: "ill-sh01-sw",
    short_description: "Keeps ✦ in data",
  });
  const page =
    out.injected_html.split("window.ERP_DATA")[0] +
    out.injected_html.split("</script>").slice(-1)[0];
  assert.equal(
    (out.injected_html.match(/class="ill-star"/g) || []).length,
    3,
    "three stars drawn as SVG"
  );
  assert.ok(
    !/<span class="(spec-footer-star|text-span-3)">✦<\/span>/.test(
      out.injected_html
    ),
    "no ✦ glyph left in the footer"
  );
  assert.ok(
    out.injected_html.includes("Keeps ✦ in data"),
    "product data is not rewritten"
  );
  assert.ok(page.length > 0);
}

// --- The production build --------------------------------------------------------------------

const PRODUCTION_FILE = "n8n_workflows/spec_sync_production.json";
const production = () => JSON.parse(fs.readFileSync(PRODUCTION_FILE, "utf8"));

function targets(flow, name) {
  return ((flow.connections[name] || {}).main || []).map((outs) =>
    (outs || []).map((out) => out.node)
  );
}

// Every node a path from `start` can reach (all outputs).
function reachable(flow, start) {
  const seen = new Set([start]);
  const queue = [start];
  while (queue.length) {
    for (const outs of targets(flow, queue.shift())) {
      for (const next of outs)
        if (!seen.has(next)) {
          seen.add(next);
          queue.push(next);
        }
    }
  }
  return seen;
}

function test_production_has_no_staging_values() {
  const text = JSON.stringify(production());
  for (const value of [
    "stagingillumenate",
    "6aeb4d313e25a078e9393924",
    "6aeb4d313e25a078e9393a2a",
    "staging-",
    "STAGING",
    "[staging]",
    "7UiZ55CCUG84sD4m",
    "YXwJzXT13Mw9XMma",
    "NDwBLpkiXEGmKznf",
    "Staging Guard",
  ]) {
    assert.ok(
      !text.includes(value),
      `production build still contains ${value}`
    );
  }
  assert.ok(
    text.includes("https://app.illumenate.lighting/api/method/"),
    "ERP calls use the production origin"
  );
}

function test_production_webhooks_and_settings() {
  const flow = production();
  const hooks = Object.fromEntries(
    flow.nodes
      .filter((item) => item.type === "n8n-nodes-base.webhook")
      .map((item) => [item.name, item.parameters.path])
  );
  assert.deepEqual(hooks, {
    Webhook: "ill-generate-spec-sheet",
    "Webhook (ilL-Publish-Job)": "ill-product-sync",
  });
  const ids = flow.nodes
    .filter((item) => item.type === "n8n-nodes-base.webhook")
    .map((item) => item.webhookId);
  for (const id of ids)
    assert.ok(
      !staging.nodes.some((item) => item.webhookId === id),
      "webhook ids are new"
    );
  assert.equal(flow.active, false);
  assert.equal(flow.name, "[PROD] Spec Gen & Webflow Sync");
  assert.equal(flow.settings.saveDataSuccessExecution, "none");
  assert.equal(flow.settings.saveManualExecutions, false);
  // n8n stores webhook headers, the shared secret included, with a run's data: failed runs too.
  assert.equal(flow.settings.saveDataErrorExecution, "none");
  // The webhook secret credential is bound by hand after import (rotated, plan B4).
  for (const name of Object.keys(hooks))
    assert.ok(!node(flow, name).credentials, `${name} stays unbound`);
  const erp = flow.nodes
    .filter((item) => item.credentials && item.credentials.erpNextApi)
    .map((item) => item.credentials.erpNextApi.id);
  assert.ok(erp.length > 0 && erp.every((id) => id === "q5FbtRYh73x4yYeZ"));
}

function test_guard_removal_keeps_publish_path() {
  const flow = production();
  const names = new Set(flow.nodes.map((item) => item.name));
  for (const [from, value] of Object.entries(flow.connections)) {
    assert.ok(names.has(from), `connection from missing node ${from}`);
    for (const outs of value.main || [])
      for (const out of outs || [])
        assert.ok(names.has(out.node), `${from} -> missing ${out.node}`);
  }
  assert.deepEqual(targets(flow, "Should Publish? (Update)")[0], [
    "Brand: Publish (Update)",
  ]);
  assert.deepEqual(targets(flow, "Should Publish? (New)")[0], [
    "Brand: Publish (New)",
  ]);
  assert.ok(
    reachable(flow, "Should Publish? (Update)").has(
      "(ilL) Publish Webflow Item (Update)"
    )
  );
  assert.ok(
    reachable(flow, "Should Publish? (New)").has(
      "(ilL) Publish Webflow Item (New)"
    )
  );
  assert.ok(
    reachable(flow, "Webhook (ilL-Publish-Job)").has(
      "(ilL) Webflow: Update Product"
    )
  );
  assert.ok(reachable(flow, "Webhook").has("Respond to Webhook: Success (W1)"));
  // The callback after each write is still wired.
  assert.ok(
    reachable(flow, "(ilL) Webflow: Update Product").has(
      "(Update) Respond to ilL-Publication-Job"
    )
  );
}

function test_206_routes_to_brand_not_enabled() {
  const flow = production();
  for (const name of [
    "Switch",
    "Split by Brand",
    "Brand: Update Product",
    "Brand: New Product",
    "Brand: Publish (Update)",
    "Brand: Publish (New)",
  ]) {
    assert.deepEqual(
      targets(flow, name)[1],
      ["Brand not enabled"],
      `${name} 206 output`
    );
  }
  assert.ok(
    !flow.nodes.some((item) => item.name.startsWith("(206)")),
    "no 206 nodes"
  );
  const refusal = node(flow, "Brand not enabled");
  assert.equal(refusal.type, "n8n-nodes-base.respondToWebhook");
  assert.equal(refusal.parameters.options.responseCode, 409);
}

function test_production_has_no_missing_node_refs() {
  const flow = production();
  const names = new Set(flow.nodes.map((item) => item.name));
  const missing = nodeRefs(flow).filter((name) => !names.has(name));
  assert.deepEqual([...new Set(missing)], [], "expressions name removed nodes");
}

function test_transform_fails_closed_and_knows_published() {
  const code = node(production(), "(ilL) Transform to Webflow Format")
    .parameters.jsCode;
  assert.ok(/case\s+["']Published["']/.test(code), "Published case");
  assert.ok(/default:/.test(code), "fail-closed default");
}

// Every ERPNext product type is sent as a Webflow product-type option ID; a Webflow Draft is
// published (not a Webflow draft) and hidden (owner, 2026-12-01).
function test_transform_product_type_and_draft() {
  const code = fs.readFileSync("n8n_workflows/lib/ill_transform_to_webflow.js", "utf8");
  const run = (product) => {
    const input = { payload: { webflow_state: { effective_status: "Webflow Draft" } }, enriched_product: product };
    const $ = () => ({ first: () => ({ json: input }) });
    return new Function("$", code)($).json.webflowData;
  };
  const doctype = JSON.parse(
    fs.readFileSync(
      "illumenate_lighting/illumenate_lighting/doctype/ill_webflow_product/ill_webflow_product.json",
      "utf8"
    )
  );
  const types = doctype.fields.find((f) => f.fieldname === "product_type").options.split("\n").filter(Boolean);
  for (const type of types) {
    assert.match(run({ product_type: type }).fieldData["product-type"] || "", /^[0-9a-f]{32}$/, type);
  }
  const draft = run({ product_type: "LED Neon" });
  assert.equal(draft.isDraft, false);
  assert.equal(draft.fieldData["hidden-from-public"], true);
  // Old feed-length rows on the item are cleared, so they can't override the configurator.
  assert.equal(draft.fieldData["feed-lengths-json"], "");
}

// A controller's configurator JSON leads with a Series step whose code is the template's
// Series code, not the product slug (owner, 2026-12-04); other products and series-less
// controllers send none.
function test_transform_controller_series_step() {
  const code = fs.readFileSync("n8n_workflows/lib/ill_transform_to_webflow.js", "utf8");
  const run = (tpl) => {
    const input = { payload: { template: tpl }, enriched_product: { product_type: "Controller", product_slug: "dmxd-pwm-5c-sf" } };
    const $ = () => ({ first: () => ({ json: input }) });
    const json = new Function("$", code)($).json.webflowData.fieldData["configurator-options-json"];
    return json ? JSON.parse(json) : [];
  };
  const step = { option_step: 1, option_type: "Controller Type" };
  const withSeries = run({ doctype: "ilL-Controller-Template", series_code: "DMXD", display_name: "DMX512 Decoder", configurator: [step] });
  assert.equal(withSeries.length, 2);
  assert.equal(withSeries[0].option_step, 0);
  assert.equal(withSeries[0].option_type, "Series");
  assert.equal(JSON.parse(withSeries[0].allowed_values_json)[0].code, "DMXD");
  assert.deepEqual(withSeries[1], step);
  assert.deepEqual(run({ doctype: "ilL-Controller-Template", configurator: [step] }), [step]);
  assert.deepEqual(run({ doctype: "ilL-Driver-Template", series_code: "DMXD", configurator: [step] }), [step]);
}

// Not Fully Launched sets the Webflow switch both ways; a payload without the field leaves it
// alone (owner, 2026-12-17).
function test_transform_not_fully_launched() {
  const code = fs.readFileSync("n8n_workflows/lib/ill_transform_to_webflow.js", "utf8");
  const run = (product) => {
    const input = { payload: {}, enriched_product: product };
    const $ = () => ({ first: () => ({ json: input }) });
    return new Function("$", code)($).json.webflowData.fieldData;
  };
  assert.equal(run({ not_fully_launched: 1 })["fully-launched"], true);
  assert.equal(run({ not_fully_launched: 0 })["fully-launched"], false);
  assert.ok(!("fully-launched" in run({})));
}

function test_template_fetch_reads_main_site() {
  const url = node(production(), "(ilL) Fetch Webflow Template").parameters.url;
  assert.ok(
    url.startsWith("=https://illumenate.lighting/spec-sheet-templates/"),
    url
  );
}

function test_build_is_reproducible() {
  const before = fs.readFileSync(PRODUCTION_FILE, "utf8");
  require("child_process").execFileSync("python3", [
    "-I",
    "tools/build_spec_sync_workflow.py",
    "--env",
    "production",
  ]);
  assert.equal(
    fs.readFileSync(PRODUCTION_FILE, "utf8"),
    before,
    "the committed build is stale; rebuild it"
  );
}

const tests = [
  test_overview_rows_fill_the_overview_image,
  test_no_overview_rows_hide_the_section,
  test_controller_series_block_uses_the_template_series,
  test_controller_without_a_series_keeps_the_template_code,
  test_series_fields_do_not_change_other_product_types,
  test_pre_assembled_fixture_series_block_is_its_sku_series_code,
  test_driver_record_pivots_the_wattage_table,
  test_driver_sheet_fills_one_column_per_wattage,
  test_driver_sheet_tags_each_wattage_column,
  test_driver_sheet_with_one_column_has_no_headers,
  test_driver_safety_rows_hide_when_empty,
  test_driver_series_block_uses_the_template_series,
  test_lib_snippets_match_live_nodes,
  test_staging_error_path_has_no_missing_node_refs,
  test_footer_star_is_drawn_without_a_font,
  test_production_has_no_staging_values,
  test_production_webhooks_and_settings,
  test_guard_removal_keeps_publish_path,
  test_206_routes_to_brand_not_enabled,
  test_production_has_no_missing_node_refs,
  test_transform_fails_closed_and_knows_published,
  test_transform_product_type_and_draft,
  test_transform_controller_series_step,
  test_transform_not_fully_launched,
  test_template_fetch_reads_main_site,
  test_build_is_reproducible,
];

let failed = 0;
for (const test of tests) {
  try {
    test();
    console.log(`ok ${test.name}`);
  } catch (error) {
    failed += 1;
    console.log(
      `not ok ${test.name}\n  ${error.message
        .split("\n")
        .slice(0, 6)
        .join("\n  ")}`
    );
  }
}
if (failed) {
  console.log(`${failed} of ${tests.length} failed`);
  process.exit(1);
}
console.log(`${tests.length} passed`);
