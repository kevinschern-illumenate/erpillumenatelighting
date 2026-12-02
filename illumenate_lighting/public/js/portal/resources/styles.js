// Resources page: "Save styles from AutoCAD". A drafter runs ILSTYLEOUT, uploads the styles file here, ticks
// the styles to keep and saves them as presets (portal.style_file); they then come with every CAD catalog.
// Every value from the file is set as text.
/* global PortalAPI */
var StyleUpload = (function () {
	var API = 'illumenate_lighting.illumenate_lighting.portal.style_file.';
	var MAX_BYTES = 1024 * 1024;
	var context = JSON.parse((document.getElementById('resources-context') || {}).textContent || '{}');
	var state = { filename: null, content: null, preview: null };

	function t(text) {
		var strings = context.i18n || {};
		return Object.prototype.hasOwnProperty.call(strings, text) ? strings[text] : text;
	}

	function format(text) {
		var values = Array.prototype.slice.call(arguments, 1);
		return text.replace(/\{(\d)\}/g, function (match, index) {
			return values[Number(index)] === undefined ? match : String(values[Number(index)]);
		});
	}

	function byId(id) { return document.getElementById(id); }

	function el(tag, className, text) {
		var node = document.createElement(tag);
		if (className) node.className = className;
		if (text !== undefined && text !== null) node.textContent = String(text);
		return node;
	}

	function show(id, visible) { var node = byId(id); if (node) node.hidden = !visible; }

	function fail(text) {
		var box = byId('styleUploadError');
		if (!box) return;
		box.textContent = text || '';
		box.hidden = !text;
	}

	function reset() {
		state = { filename: null, content: null, preview: null };
		fail('');
		['styleUploadRows', 'styleUploadProblems'].forEach(function (id) { if (byId(id)) byId(id).textContent = ''; });
		['styleUploadPreview', 'styleUploadProblems', 'styleUploadDone'].forEach(function (id) { show(id, false); });
		updateSave();
	}

	// The ticked styles: [{key, label, cad_code, shared, global}], as the drawing import sends them.
	function chosen() {
		var styles = [];
		Array.prototype.forEach.call(document.querySelectorAll('#styleUploadRows tr[data-style-key]'), function (row) {
			var box = row.querySelector('input[data-style-save]');
			if (!box || !box.checked) return;
			var scope = (row.querySelector('select[data-style-scope]') || {}).value || 'mine';
			styles.push({
				key: row.getAttribute('data-style-key'),
				label: String((row.querySelector('input[data-style-label]') || {}).value || '').trim(),
				cad_code: String((row.querySelector('input[data-style-code]') || {}).value || '').trim(),
				shared: scope === 'company',
				global: scope === 'global',
			});
		});
		return styles;
	}

	function updateSave() {
		var button = byId('styleUploadSave');
		if (button) button.disabled = !state.content || !chosen().length;
	}

	function input(type, attribute, key, value, label, maxLength) {
		var node = el('input', 'form-control form-control-sm');
		node.type = type;
		node.setAttribute(attribute, key);
		node.setAttribute('aria-label', label);
		if (maxLength) node.maxLength = maxLength;
		node.value = value || '';
		return node;
	}

	function render(message) {
		var body = byId('styleUploadRows');
		body.textContent = '';
		var problems = byId('styleUploadProblems');
		problems.textContent = '';
		(message.problems || []).forEach(function (text) { problems.appendChild(el('li', null, text)); });
		problems.hidden = !(message.problems || []).length;
		var styles = message.styles || [];
		styles.forEach(function (style) {
			var row = el('tr');
			row.setAttribute('data-style-key', style.key);
			var tick = el('td');
			var name = el('td', null, style.style || style.template);
			row.appendChild(tick);
			row.appendChild(name);
			var note = style.problem || (style.saved_as ? format(t('Already saved as {0}'), style.saved_as) : '');
			if (note) {
				name.appendChild(el('small', 'd-block ' + (style.problem ? 'text-danger' : 'text-muted'), note));
				var rest = el('td');
				rest.colSpan = 3;
				row.appendChild(rest);
				body.appendChild(row);
				return;
			}
			var box = el('input');
			box.type = 'checkbox';
			box.setAttribute('data-style-save', style.key);
			box.setAttribute('aria-label', format(t('Save {0} as a preset'), style.label));
			box.checked = true;
			tick.appendChild(box);
			var labelCell = el('td');
			labelCell.appendChild(input('text', 'data-style-label', style.key, style.label, t('Preset name'), 140));
			row.appendChild(labelCell);
			var codeCell = el('td');
			codeCell.appendChild(input('text', 'data-style-code', style.key, style.cad_code, t('Drawing code'), 24));
			row.appendChild(codeCell);
			var scopeCell = el('td');
			var scope = el('select', 'form-control form-control-sm');
			scope.setAttribute('data-style-scope', style.key);
			scope.setAttribute('aria-label', t('Who sees it'));
			[['mine', t('Only me')], ['company', t('My company')]]
				.concat(message.can_save_global ? [['global', t('Everyone (global)')]] : [])
				.forEach(function (pair) {
					var option = el('option', null, pair[1]);
					option.value = pair[0];
					scope.appendChild(option);
				});
			scopeCell.appendChild(scope);
			row.appendChild(scopeCell);
			body.appendChild(row);
		});
		show('styleUploadPreview', styles.length > 0);
		if (!styles.length) fail(t('This file has no styles to save.'));
		updateSave();
	}

	function preview() {
		return PortalAPI.call(API + 'preview_style_file', { filename: state.filename, content: state.content }, { toast: false })
			.then(function (message) {
				state.preview = message;
				render(message || {});
			})
			.catch(function (error) { fail((error && error.message) || t('Could not read this styles file.')); });
	}

	function choose(file) {
		reset();
		if (!file) return Promise.resolve();
		if (!/\.json$/i.test(file.name || '')) { fail(t('Upload the styles file ILSTYLEOUT wrote.')); return Promise.resolve(); }
		if (file.size > MAX_BYTES) { fail(t('The file is larger than 1 MB.')); return Promise.resolve(); }
		return new Promise(function (resolve) {
			var reader = new FileReader();
			reader.onload = function () {
				var result = String(reader.result || '');
				state.filename = file.name;
				state.content = result.slice(result.indexOf(',') + 1);
				resolve(preview());
			};
			reader.onerror = function () { fail(t('Could not read this styles file.')); resolve(); };
			reader.readAsDataURL(file);
		});
	}

	function save() {
		var styles = chosen();
		if (!state.content || !styles.length) return Promise.resolve();
		fail('');
		var button = byId('styleUploadSave');
		return PortalAPI.call(API + 'import_style_file', {
			filename: state.filename,
			content: state.content,
			styles: JSON.stringify(styles),
		}, { button: button, toast: false }).then(function (message) {
			var saved = (message && message.saved) || [];
			var done = byId('styleUploadDone');
			done.textContent = '';
			done.appendChild(el('div', 'alert alert-success mb-1',
				format(t('{0} style(s) saved as presets. Download the CAD catalog again to use them in AutoCAD.'), saved.length)));
			((message && message.warnings) || []).forEach(function (text) { done.appendChild(el('div', 'alert alert-warning mb-1', text)); });
			done.hidden = false;
			show('styleUploadPreview', false);
		}).catch(function (error) { fail((error && error.message) || t('Could not save the styles.')); });
	}

	var file = byId('styleUploadFile');
	if (file) {
		file.addEventListener('change', function () { choose(this.files && this.files[0]); });
		byId('styleUploadSave').addEventListener('click', save);
		byId('styleUploadRows').addEventListener('change', updateSave);
	}

	return { choose: choose, chosen: chosen, save: save, render: render };
})();
