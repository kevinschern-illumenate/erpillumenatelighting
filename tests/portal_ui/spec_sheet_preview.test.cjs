// Preview Spec Sheet (template_spec_preview.js): the page is filled by the spec workflow's own
// scripts, run in the browser with the inputs n8n would give them, then the page-break markers
// are added after the Format script's own.
const test = require("node:test");
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");

function previewPage() {
  const window = {};
  const context = {
    window,
    __: (text) => text,
    frappe: { ui: { form: { on() {} } }, utils: { escape_html: (text) => text } },
  };
  vm.runInNewContext(fs.readFileSync("illumenate_lighting/public/js/template_spec_preview.js", "utf8"), context);
  return window.illSpecPreviewPage;
}

const INPUTS = {
  data: {
    template: { name: "ILL-T1", display_name: "Test Fixture", template_code: "ILL-T1", specifications: [] },
    context: {
      brand: "illumenate",
      product_type: "Fixture Template",
      template_doctype: "ilL-Fixture-Template",
      template_id: "ILL-T1",
      base_url: "https://erp.example",
    },
    legacy: {},
  },
  html: '<html><head><title>t</title></head><body><div class="page-wrapper"></div></body></html>',
  scripts: {
    record: fs.readFileSync("n8n_workflows/lib/spec_sheet_record.js", "utf8"),
    format: fs.readFileSync("n8n_workflows/lib/ill_format_data_to_inject.js", "utf8"),
  },
};

test("the preview fills the page with the workflow's record and marks page breaks and notes last", () => {
  const html = previewPage()(INPUTS);
  assert.match(html, /window\.ERP_DATA/);
  assert.match(html, /"product_name":\s*"Test Fixture"/);
  const markers = html.indexOf("ill-preview-break");
  assert.ok(markers > html.lastIndexOf("paginate"), "markers run after the Format script paginates");
  assert.ok(markers < html.lastIndexOf("</body>"));
  // The notes on how the preview differs sit in the page, above page 1.
  assert.match(html, /Preview: how this differs from the real spec sheet/);
});
