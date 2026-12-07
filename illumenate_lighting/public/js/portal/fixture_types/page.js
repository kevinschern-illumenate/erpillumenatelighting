// Fixture type library page (/portal/fixture-types). Lists the company's and ilLumenate's Global
// other-manufacturer fixture types with their CAD symbol, and adds, edits, retires and restores the ones
// the user may change. The form checks what the server checks for dealer design data (watts, volts,
// voltage class, constant-current mA) so mistakes show next to the field. Every value is set as text.
/* global PortalUI, PortalAPI, PortalUploads, FixtureTypeSymbol */
var FixtureTypesPage = (function () {
	var API = 'illumenate_lighting.illumenate_lighting.portal.fixture_types.';
	var context = JSON.parse((document.getElementById('fixture-types-context') || {}).textContent || '{}');
	var TEXT_FIELDS = [
		'code', 'description', 'manufacturer_name', 'fixture_model_number', 'trim_info', 'housing_model_number',
		'driver_model_number', 'lamp_info', 'dimming_protocol', 'input_voltage', 'other_finish',
		'voltage_class', 'third_party_drive', 'third_party_dimming', 'notes', 'size_rule',
	];
	var CODE = /^[A-Z0-9][A-Z0-9-]{0,19}$/;
	var NUMBER_FIELDS = ['watts_each', 'input_voltage_v', 'third_party_ma'];
	var VOLTAGES = [12, 24, 48, 120, 208, 240, 277];
	var MAX_WATTS = 2000;
	var MAX_MA = 10000;
	var LOW_VOLTAGE_MAX = 48;
	var types = [];
	var sequence = 0;
	var timer = null;
	var editing = null;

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

	function el(tag, className, text) {
		var node = document.createElement(tag);
		if (className) node.className = className;
		if (text !== undefined && text !== null) node.textContent = String(text);
		return node;
	}

	function blank(value) {
		return value === undefined || value === null || String(value).trim() === '';
	}

	function safeUrl(url) {
		var text = String(url || '').trim();
		return /^(\/(?!\/)|https?:\/\/)/i.test(text) ? text : '';
	}

	function form() { return document.getElementById('fixtureTypeForm'); }

	function listOf(message) {
		if (Array.isArray(message)) return message;
		return (message && (message.fixture_types || message.types)) || [];
	}

	function load() {
		var list = document.getElementById('fixtureTypeList');
		if (!list) return Promise.resolve([]);
		var current = ++sequence;
		PortalUI.skeleton(list, t("Loading the library…"), 3);
		var search = String($('#fixtureTypeSearch').val() || '').trim();
		var retired = $('#fixtureTypeRetired').prop('checked') ? 1 : 0;
		return PortalUI.call(API + 'list_fixture_types', { search: search, include_retired: retired }, { type: 'GET' }).then(function (message) {
			if (current !== sequence) return types;
			types = listOf(message);
			render(types, !!search);
			return types;
		}, function (error) {
			if (current !== sequence) return types;
			$('#fixtureTypeCount').text('');
			PortalUI.failed(list, (error && error.message) || t("Could not load the fixture type library."), load);
			return [];
		});
	}

	function symbolBox(type) {
		var drawing = window.FixtureTypeSymbol ? FixtureTypeSymbol.svg(type.symbol, { size: 64, label: format(t("Symbol of {0}"), type.code || type.name) }) : null;
		if (drawing) return drawing;
		return el('div', 'ill-fixture-type-symbol ill-fixture-type-symbol--empty', t("No symbol"));
	}

	function facts(type) {
		var parts = [];
		if (!blank(type.watts_each)) parts.push(format('{0} W', type.watts_each));
		if (!blank(type.input_voltage_v)) parts.push(format('{0} V', parseInt(type.input_voltage_v, 10)));
		if (type.voltage_class) parts.push(t(type.voltage_class));
		if (type.third_party_drive) parts.push(type.third_party_drive + (type.third_party_drive === 'CC' && !blank(type.third_party_ma) ? ' ' + type.third_party_ma + ' mA' : ''));
		if (type.third_party_dimming) parts.push(type.third_party_dimming);
		['trim_info', 'other_finish', 'lamp_info', 'dimming_protocol', 'input_voltage'].forEach(function (field) {
			if (type[field]) parts.push(type[field]);
		});
		return parts;
	}

	function retired(type) {
		return type.active === 0 || type.active === false || type.active === '0';
	}

	function row(type) {
		var item = el('li', 'list-group-item ill-fixture-type-row' + (retired(type) ? ' is-retired' : ''));
		item.setAttribute('data-fixture-type', type.name);
		item.appendChild(symbolBox(type));
		var main = el('div', 'ill-fixture-type-main');
		var head = el('div');
		head.appendChild(el('strong', 'mr-1', type.code || type.name));
		var scope = el('span', 'badge mr-1 ' + (type.scope === 'Global' ? 'badge-primary' : 'badge-secondary'), type.scope === 'Global' ? t("Global") : t("Company"));
		scope.setAttribute('data-scope', type.scope || 'Company');
		head.appendChild(scope);
		if (!blank(type.version)) head.appendChild(el('small', 'text-muted mr-1', format(t("v{0}"), type.version)));
		if (retired(type)) head.appendChild(el('span', 'badge badge-dark', t("Retired")));
		main.appendChild(head);
		var product = [type.manufacturer_name, type.fixture_model_number].filter(Boolean).join(' · ');
		if (product) main.appendChild(el('div', '', product));
		if (type.description) main.appendChild(el('div', 'small text-muted', type.description));
		var details = facts(type);
		if (details.length) main.appendChild(el('div', 'small text-muted', details.join(' · ')));
		if (type.size_rule === 'real') main.appendChild(el('div', 'small text-muted', t("Drawn at real size")));
		var sheet = safeUrl(type.spec_sheet);
		if (sheet) {
			var link = el('a', 'small', type.spec_sheet_name ? t("Spec sheet") + ': ' + type.spec_sheet_name : t("Spec sheet"));
			link.setAttribute('href', sheet);
			link.setAttribute('target', '_blank');
			link.setAttribute('rel', 'noopener');
			main.appendChild(link);
		}
		item.appendChild(main);
		if (type.editable) {
			var actions = el('div', 'ill-fixture-type-actions');
			var edit = el('button', 'btn btn-sm btn-outline-secondary', t("Edit"));
			edit.type = 'button';
			edit.setAttribute('data-type-action', 'edit');
			actions.appendChild(edit);
			var toggle = el('button', 'btn btn-sm ' + (retired(type) ? 'btn-outline-primary' : 'btn-outline-danger'), retired(type) ? t("Restore") : t("Retire"));
			toggle.type = 'button';
			toggle.setAttribute('data-type-action', retired(type) ? 'restore' : 'retire');
			actions.appendChild(toggle);
			item.appendChild(actions);
		}
		return item;
	}

	function render(list, searching) {
		var target = document.getElementById('fixtureTypeList');
		if (!target) return;
		target.setAttribute('aria-busy', 'false');
		if (!list.length) {
			$('#fixtureTypeCount').text('');
			if (searching) PortalUI.empty(target, { icon: 'search', title: t("No fixture types match.") });
			else PortalUI.empty(target, { icon: 'lightbulb-o', title: t("No fixture types yet"), text: t("Add one here, save one from an Other Manufacturer schedule line, or import a drawing that has fixture types.") });
			return;
		}
		target.textContent = '';
		list.forEach(function (type) { if (type && type.name) target.appendChild(row(type)); });
		$('#fixtureTypeCount').text(format(t("{0} fixture type(s)"), list.length));
	}

	function voltageClassFor(volts) {
		if (volts === null || volts === undefined || isNaN(volts)) return '';
		return volts <= LOW_VOLTAGE_MAX ? 'Low Voltage' : 'Line Voltage';
	}

	function toggleCurrent() {
		$('#ft_ma_group').prop('hidden', $('#ft_third_party_drive').val() !== 'CC');
	}

	// The form's values as save_fixture_type takes them: numbers as numbers, blanks as null.
	function values(target) {
		target = target || form();
		var out = {};
		TEXT_FIELDS.forEach(function (field) {
			var input = target.querySelector('[name="' + field + '"]');
			var value = input ? String(input.value || '').trim() : '';
			out[field] = value || null;
		});
		NUMBER_FIELDS.forEach(function (field) {
			var input = target.querySelector('[name="' + field + '"]');
			var value = input ? String(input.value || '').trim() : '';
			out[field] = value === '' ? null : Number(value);
		});
		if (out.third_party_drive !== 'CC') out.third_party_ma = null;
		if (out.code) out.code = out.code.toUpperCase();
		if (!out.voltage_class && out.input_voltage_v !== null) out.voltage_class = voltageClassFor(out.input_voltage_v) || null;
		var scope = target.querySelector('[name="scope"]');
		if (context.is_staff && scope) out.scope = scope.value || 'Company';
		return out;
	}

	// The checks dealer_data.clean makes, as {field: message}.
	function validate(data) {
		var errors = {};
		if (blank(data.code)) errors.code = t("Enter a code.");
		else if (!CODE.test(String(data.code).trim().toUpperCase())) errors.code = t("Use letters, digits and dashes, at most 20 characters.");
		if (blank(data.manufacturer_name)) errors.manufacturer_name = t("Enter the manufacturer.");
		if (data.watts_each !== null && (isNaN(data.watts_each) || !(data.watts_each > 0 && data.watts_each <= MAX_WATTS))) {
			errors.watts_each = t("Watts each must be more than 0 and at most 2000.");
		}
		if (data.input_voltage_v !== null && VOLTAGES.indexOf(data.input_voltage_v) < 0) {
			errors.input_voltage_v = t("Input voltage must be one of 12, 24, 48, 120, 208, 240, 277 V.");
		}
		var expected = voltageClassFor(data.input_voltage_v);
		if (data.voltage_class && expected && data.voltage_class !== expected && !errors.input_voltage_v) {
			errors.voltage_class = format(t("{0} V is {1}, not {2}."), data.input_voltage_v, t(expected), t(data.voltage_class));
		}
		if (data.third_party_drive === 'CC' && (data.third_party_ma === null || isNaN(data.third_party_ma) || !(data.third_party_ma > 0 && data.third_party_ma <= MAX_MA))) {
			errors.third_party_ma = t("Constant-current fixtures need a drive current in mA.");
		}
		return errors;
	}

	function setValue(target, field, value) {
		var input = target.querySelector('[name="' + field + '"]');
		if (!input) return;
		var text = blank(value) ? '' : String(value);
		if (field === 'input_voltage_v' && text) text = String(parseInt(text, 10));
		if (input.tagName === 'SELECT' && text && !Array.prototype.some.call(input.options, function (option) { return option.value === text; })) {
			var option = document.createElement('option');
			option.value = text;
			option.textContent = text;
			input.appendChild(option);
		}
		input.value = text;
	}

	function openEditor(type) {
		var target = form();
		if (!target) return;
		editing = type || null;
		target.reset();
		PortalUI.fieldErrors(target, {});
		TEXT_FIELDS.concat(NUMBER_FIELDS).forEach(function (field) { setValue(target, field, type ? type[field] : ''); });
		setValue(target, 'name', type ? type.name : '');
		setValue(target, 'scope', type ? (type.scope || 'Company') : 'Company');
		setValue(target, 'size_rule', type ? (type.size_rule || 'symbol') : 'symbol');
		var current = type && safeUrl(type.spec_sheet) ? format(t("Current: {0}. Upload a file to replace it."), type.spec_sheet_name || t("Spec sheet")) : '';
		$('#ft_spec_sheet_current').text(current);
		$('#fixtureTypeEditorTitle').text(type ? format(t("Edit fixture type {0}"), type.code || type.name) : t("Add fixture type"));
		toggleCurrent();
		$('#fixtureTypeEditor').prop('hidden', false);
		var first = document.getElementById('ft_code');
		if (first && first.focus) first.focus();
	}

	function closeEditor() {
		editing = null;
		$('#fixtureTypeEditor').prop('hidden', true);
		var target = form();
		if (target) { target.reset(); PortalUI.fieldErrors(target, {}); }
	}

	function upload() {
		var input = document.getElementById('ft_spec_sheet');
		var file = input && input.files && input.files[0];
		if (!file) return Promise.resolve(null);
		return PortalUploads.upload(file).then(function (receipt) { return (receipt && receipt.file_id) || null; });
	}

	function save(event) {
		if (event) event.preventDefault();
		var target = form();
		var data = values(target);
		var errors = validate(data);
		if (PortalUI.fieldErrors(target, errors)) return Promise.resolve(null);
		var button = document.getElementById('fixtureTypeSave');
		if (button) button.disabled = true;
		var name = editing ? editing.name : (String($('#ft_name').val() || '') || null);
		return upload().then(function (fileId) {
			if (fileId) data.spec_sheet_file_id = fileId;
			var args = { values: JSON.stringify(data) };
			if (name) args.name = name;
			return PortalAPI.call(API + 'save_fixture_type', args, { form: target });
		}).then(function (message) {
			var saved = (message && (message.code || message.name)) || data.code;
			PortalUI.toast(format(t("Saved {0}."), saved), 'green');
			closeEditor();
			load();
			return message;
		}, function (error) {
			if (error && !error.shown) PortalUI.toast(error.message, 'red');
			return null;
		}).then(function (result) {
			if (button) button.disabled = false;
			return result;
		});
	}

	function find(name) {
		return types.filter(function (type) { return type.name === name; })[0] || null;
	}

	function retire(name, button) {
		var type = find(name) || { name: name, code: name };
		return PortalUI.confirm({
			title: format(t("Retire {0}?"), type.code || name),
			body: t("Retired types stay on the lines that use them but are no longer offered."),
			confirmLabel: t("Retire"),
			tone: 'danger',
		}).then(function (yes) {
			if (!yes) return null;
			return PortalAPI.call(API + 'retire_fixture_type', { name: name }, { button: button }).then(function (message) {
				PortalUI.toast(format(t("Retired {0}."), type.code || name), 'green');
				load();
				return message;
			}, function () { return null; });
		});
	}

	function restore(name, button) {
		var type = find(name) || { name: name, code: name };
		return PortalAPI.call(API + 'restore_fixture_type', { name: name }, { button: button }).then(function (message) {
			PortalUI.toast(format(t("Restored {0}."), type.code || name), 'green');
			load();
			return message;
		}, function () { return null; });
	}

	$(document).on('click', '#fixtureTypeAdd', function () { openEditor(null); });
	$(document).on('click', '#fixtureTypeCancel', closeEditor);
	$(document).on('submit', '#fixtureTypeForm', save);
	$(document).on('change', '#ft_third_party_drive', toggleCurrent);
	$(document).on('change', '#ft_input_voltage_v', function () {
		var volts = this.value === '' ? null : Number(this.value);
		$('#ft_voltage_class').val(voltageClassFor(volts));
	});
	$(document).on('input', '#fixtureTypeSearch', function () {
		clearTimeout(timer);
		timer = setTimeout(load, 250);
	});
	$(document).on('change', '#fixtureTypeRetired', load);
	$(document).on('click', '#fixtureTypeList [data-type-action]', function () {
		var item = this.closest('[data-fixture-type]');
		var name = item && item.getAttribute('data-fixture-type');
		var action = this.getAttribute('data-type-action');
		if (action === 'edit') openEditor(find(name));
		else if (action === 'retire') retire(name, this);
		else if (action === 'restore') restore(name, this);
	});
	if (document.getElementById('fixtureTypeList')) $(load);

	return { load: load, render: render, values: values, validate: validate, openEditor: openEditor, closeEditor: closeEditor, save: save, retire: retire, restore: restore };
})();
