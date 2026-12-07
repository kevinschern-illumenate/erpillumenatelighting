// Resources page: "Save styles from AutoCAD" uploads an ILSTYLEOUT file and saves the ticked styles as presets,
// and staff with the readiness report's roles see the CAD catalog readiness banner.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { JSDOM } = require('jsdom');

const SCRIPT = fs.readFileSync(path.join(__dirname, '../../illumenate_lighting/public/js/portal/resources/styles.js'), 'utf8');
const TEMPLATE = fs.readFileSync(path.join(__dirname, '../../illumenate_lighting/templates/pages/resources.html'), 'utf8');
const API = 'illumenate_lighting.illumenate_lighting.portal.style_file.';

const PREVIEW = {
  success: true,
  styles: [
    { key: 'k1', family: 'Extrusion Kit', template: 'KIT-AZ01', style: '<b>KIT-AZ01</b> (Black) + led-hd-sw', label: 'Cove kit', cad_code: 'COVE', saved_as: null, problem: null },
    { key: 'k2', family: 'LED Tape', template: 'led-hd-sw', style: 'led-hd-sw', label: 'HD', cad_code: 'HD', saved_as: 'HD 27K', problem: null },
    { key: 'k3', family: 'LED Tape', template: 'led-old', style: 'led-old', label: 'Old', cad_code: 'OLD', saved_as: null, problem: 'led-old is no longer offered' },
  ],
  problems: ['Style 4 (<i>Toaster</i>): Toaster is not a family a preset can hold'],
  can_save_global: false,
};

function page(responses) {
  const dom = new JSDOM(
    `<body><div id="styleUpload"><input type="file" id="styleUploadFile">
      <div id="styleUploadError" hidden></div><ul id="styleUploadProblems" hidden></ul>
      <div id="styleUploadPreview" hidden><table><tbody id="styleUploadRows"></tbody></table>
      <button type="button" id="styleUploadSave" disabled></button></div><div id="styleUploadDone" hidden></div></div>
      <script type="application/json" id="resources-context">{"i18n": {}}</script></body>`,
    { runScripts: 'outside-only', url: 'https://portal.test/resources' },
  );
  const w = dom.window;
  const calls = [];
  w.PortalAPI = {
    call(method, args, options) {
      calls.push({ method, args, options });
      const answer = responses.shift();
      return answer instanceof Error ? Promise.reject(answer) : Promise.resolve(answer);
    },
  };
  w.eval(SCRIPT);
  return { w, doc: w.document, calls };
}

async function upload(w, text = '{"schema":"ilstyles/1"}', name = 'job-styles.json') {
  await w.StyleUpload.choose(new w.File([text], name, { type: 'application/json' }));
}

test('the template offers the upload and the banner, and loads the script with a version', () => {
  assert.match(TEMPLATE, /{% if drawing_tools\.style_upload %}\s*<div id="styleUpload"/);
  assert.match(TEMPLATE, /{% if drawing_tools\.readiness %}/);
  assert.match(TEMPLATE, /\/js\/portal\/resources\/styles\.js\?v={{ resources_js_version \| e }}/);
  assert.match(TEMPLATE, /id="resources-context">{{ {[\s\S]*} \| tojson }}<\/script>/);
});

test('a styles file is previewed as text, saved and refused styles cannot be ticked', async () => {
  const { w, doc, calls } = page([PREVIEW]);
  await upload(w);
  assert.equal(calls[0].method, API + 'preview_style_file');
  assert.equal(calls[0].args.filename, 'job-styles.json');
  assert.equal(Buffer.from(calls[0].args.content, 'base64').toString(), '{"schema":"ilstyles/1"}');
  assert.equal(doc.querySelectorAll('#styleUploadRows tr').length, 3);
  assert.equal(doc.querySelectorAll('#styleUploadRows b, #styleUploadProblems i').length, 0);
  assert.equal(doc.querySelectorAll('#styleUploadRows input[data-style-save]').length, 1);
  assert.match(doc.querySelector('tr[data-style-key="k2"]').textContent, /Already saved as HD 27K/);
  assert.match(doc.querySelector('tr[data-style-key="k3"]').textContent, /no longer offered/);
  assert.equal(doc.querySelectorAll('select[data-style-scope] option[value="global"]').length, 0);
  assert.equal(doc.getElementById('styleUploadProblems').hidden, false);
  assert.equal(doc.getElementById('styleUploadSave').disabled, false, 'new styles start ticked');
});

test('the ticked styles are saved with their name, code and audience', async () => {
  const { w, doc, calls } = page([{ ...PREVIEW, can_save_global: true }, { success: true, saved: [{ preset: 'P1' }], warnings: ['<b>Style X</b> was not saved'] }]);
  await upload(w);
  doc.querySelector('input[data-style-label="k1"]').value = 'Kitchen cove';
  doc.querySelector('select[data-style-scope="k1"]').value = 'global';
  await w.StyleUpload.save();
  const save = calls[1];
  assert.equal(save.method, API + 'import_style_file');
  assert.deepEqual(JSON.parse(save.args.styles), [{ key: 'k1', label: 'Kitchen cove', cad_code: 'COVE', shared: false, global: true }]);
  assert.equal(save.options.button, doc.getElementById('styleUploadSave'));
  const done = doc.getElementById('styleUploadDone');
  assert.equal(done.hidden, false);
  assert.match(done.textContent, /1 style\(s\) saved as presets/);
  assert.equal(done.querySelectorAll('b').length, 0);
});

test('unticking every style disables saving, and wrong files are refused before upload', async () => {
  const { w, doc, calls } = page([PREVIEW]);
  await upload(w);
  const box = doc.querySelector('input[data-style-save="k1"]');
  box.checked = false;
  box.dispatchEvent(new w.Event('change', { bubbles: true }));
  assert.equal(doc.getElementById('styleUploadSave').disabled, true);
  await upload(w, 'x', 'job.dwg');
  assert.equal(calls.length, 1);
  assert.match(doc.getElementById('styleUploadError').textContent, /ILSTYLEOUT/);
});

test('a server refusal is shown', async () => {
  const { w, doc } = page([new Error('This is not a styles file from the ilLumenate CAD toolkit (ILSTYLEOUT)')]);
  await upload(w);
  assert.equal(doc.getElementById('styleUploadError').hidden, false);
  assert.match(doc.getElementById('styleUploadError').textContent, /not a styles file/);
  assert.equal(doc.getElementById('styleUploadPreview').hidden, true);
});
