// Schedule detail page (fixture types). Other-manufacturer lines drawn from a CAD fixture type carry a
// "Drawn" badge with the count by sheet and room, and their quantity, maker and model say they came from
// the drawing. Any OTHER line can be saved to the company's fixture type library, and the Add line
// modal can start an OTHER line from a library type (the server fills the empty fields and attaches the
// type's spec sheet). These lines stay specification-only. Every value is written as text.
var ScheduleFixtureTypes = (function () {
	var API = 'illumenate_lighting.illumenate_lighting.portal.fixture_types.';
	var OTHER_FIELDS = [
		'manufacturer_name', 'fixture_model_number', 'trim_info', 'housing_model_number', 'driver_model_number',
		'lamp_info', 'dimming_protocol', 'input_voltage', 'other_finish',
		'watts_each', 'input_voltage_v', 'voltage_class', 'third_party_drive', 'third_party_ma', 'third_party_dimming',
	];
	var saving = false;
	var searchTimer = null;
	var searchSeq = 0;
	var found = [];

	function format(text) {
		var values = Array.prototype.slice.call(arguments, 1);
		return text.replace(/\{(\d)\}/g, function (match, index) {
			return values[Number(index)] === undefined ? match : String(values[Number(index)]);
		});
	}

	function lines() {
		return (typeof lineData !== 'undefined' && lineData) || scheduleContext.lines || [];
	}

	function drawn(line) {
		return !!line && line.manufacturer_type === 'OTHER' && String(line.cad_run_id || '').indexOf('OTHER.') === 0 &&
			!!(line.cad_count_detail || line.cad_type_code);
	}

	function hint(parent, before) {
		var small = document.createElement('small');
		small.className = 'text-muted ill-from-drawing';
		small.setAttribute('data-from-drawing', '');
		small.textContent = scheduleText("from drawing");
		if (before) parent.insertBefore(small, before);
		else parent.appendChild(small);
		return small;
	}

	// The "Drawn" badge, the count detail and the "from drawing" hints on lines drawn from a type.
	function decorate(root) {
		root = root || document;
		lines().forEach(function (line, index) {
			if (!drawn(line)) return;
			var row = root.querySelector('tr[data-line-idx="' + index + '"]');
			if (!row || row.querySelector('[data-drawn-badge]')) return;
			var detail = String(line.cad_count_detail || '').trim();
			var type = row.querySelector('.col-type');
			if (type) {
				var badge = document.createElement('span');
				badge.className = 'badge badge-info ml-1';
				badge.setAttribute('data-drawn-badge', '');
				badge.textContent = format(scheduleText("Drawn: {0}"), line.qty === undefined || line.qty === null ? '' : line.qty);
				badge.title = detail || format(scheduleText("Counted from the drawing as type {0}"), line.cad_type_code || line.line_id || '');
				type.appendChild(badge);
			}
			var qty = row.querySelector('.col-qty');
			if (qty) {
				var qtyHint = hint(qty);
				qtyHint.className += ' d-block';
			}
			var details = row.querySelector('.col-fixture-details .fixture-details');
			if (!details) return;
			var maker = details.querySelector(':scope > strong');
			if (maker) {
				var makerHint = hint(details, maker.nextSibling);
				makerHint.className += ' ml-1';
			}
			var model = details.querySelector(':scope > .small .fa-tag');
			if (model) {
				var modelHint = hint(model.parentNode);
				modelHint.className += ' ml-1';
			}
			if (!detail) return;
			var box = document.createElement('details');
			box.className = 'small mt-1';
			box.setAttribute('data-count-detail', '');
			var summary = document.createElement('summary');
			summary.textContent = scheduleText("Count by sheet and room");
			var text = document.createElement('div');
			text.className = 'text-muted ill-count-detail';
			text.textContent = detail;
			box.appendChild(summary);
			box.appendChild(text);
			details.appendChild(box);
		});
	}

	function toast(message, indicator) {
		if (window.PortalUI && PortalUI.toast) PortalUI.toast(message, indicator);
		else if (frappe.show_alert) frappe.show_alert({ message: frappe.utils.escape_html(message), indicator: indicator });
	}

	function errorText(r, fallback) {
		var message = r && r.message;
		if (message && message.error) return String(message.error);
		if (window.PortalUI && PortalUI.serverMessage) return PortalUI.serverMessage(r) || fallback;
		return fallback;
	}

	// "Save as library type" on an OTHER line.
	function saveLine(lineKey, button) {
		if (saving || !lineKey) return;
		saving = true;
		if (button) button.disabled = true;
		frappe.call({
			method: API + 'save_line_as_fixture_type',
			type: 'POST',
			args: { schedule: schedule_name, line_key: lineKey },
			callback: function (r) {
				var message = r.message || {};
				if (message.success === false || !(message.code || message.name)) {
					frappe.msgprint(frappe.utils.escape_html(errorText(r, scheduleText("Could not save this line to your library."))));
					return;
				}
				toast(format(scheduleText("Saved to your library as {0}."), message.code || message.name), 'green');
			},
			error: function (r) {
				frappe.msgprint(frappe.utils.escape_html(errorText(r, scheduleText("Could not save this line to your library."))));
			},
			always: function () {
				saving = false;
				if (button) button.disabled = false;
			},
		});
	}

	function typesOf(message) {
		if (Array.isArray(message)) return message;
		return (message && (message.fixture_types || message.types)) || [];
	}

	function product(type) {
		return [type.manufacturer_name, type.fixture_model_number].filter(Boolean).join(' ');
	}

	function renderResults(types) {
		var list = document.getElementById('addLineLibraryResults');
		if (!list) return;
		list.textContent = '';
		found = types.filter(function (type) { return type && type.name && type.active !== 0 && type.active !== false; });
		if (!found.length) {
			var none = document.createElement('div');
			none.className = 'small text-muted';
			none.textContent = scheduleText("No fixture types match.");
			list.appendChild(none);
			return;
		}
		found.slice(0, 20).forEach(function (type) {
			var item = document.createElement('button');
			item.type = 'button';
			item.className = 'list-group-item list-group-item-action py-1 small';
			item.setAttribute('data-library-type', type.name);
			var code = document.createElement('strong');
			code.textContent = type.code || type.name;
			item.appendChild(code);
			var what = [product(type), type.description].filter(Boolean).join(' · ');
			if (what) item.appendChild(document.createTextNode(' ' + what));
			var scope = document.createElement('span');
			scope.className = 'badge ml-1 ' + (type.scope === 'Global' ? 'badge-primary' : 'badge-secondary');
			scope.textContent = type.scope === 'Global' ? scheduleText("ilLumenate") : scheduleText("Your company");
			item.appendChild(scope);
			list.appendChild(item);
		});
	}

	function search(text) {
		var seq = ++searchSeq;
		var list = document.getElementById('addLineLibraryResults');
		if (list) {
			list.textContent = '';
			var loading = document.createElement('div');
			loading.className = 'small text-muted';
			loading.textContent = scheduleText("Searching the library…");
			list.appendChild(loading);
		}
		frappe.call({
			method: API + 'list_fixture_types',
			type: 'GET',
			args: { search: text || '' },
			callback: function (r) {
				if (seq !== searchSeq) return;
				renderResults(typesOf(r.message));
			},
			error: function () {
				if (seq !== searchSeq || !list) return;
				list.textContent = '';
				var failed = document.createElement('div');
				failed.className = 'small text-danger';
				failed.textContent = scheduleText("Could not load your fixture type library.");
				list.appendChild(failed);
			},
		});
	}

	function setField($form, field, value) {
		var $input = $form.find('[name="' + field + '"]');
		if (!$input.length) return;
		var text = value === undefined || value === null ? '' : String(value);
		if (field === 'input_voltage_v' && text) text = String(parseInt(text, 10));
		if ($input.is('select') && text && !$input.find('option').filter(function () { return this.value === text; }).length) {
			$input.append($('<option>').val(text).text(text));
		}
		$input.val(text);
	}

	// Choosing a library type fills every OTHER field, names the line after the type when it has no
	// name yet, and sends fixture_type_ref with the add-line call.
	function choose(type) {
		if (!type) return;
		var $form = $('#addLineForm');
		OTHER_FIELDS.forEach(function (field) { setField($form, field, type[field]); });
		var $lineId = $form.find('[name="line_id"]');
		if (!String($lineId.val() || '').trim() && type.code) $lineId.val(type.code);
		$form.find('[name="fixture_type_ref"]').val(type.name);
		$form.find('.dealer-drive').trigger('change');
		$('#addLineLibraryChosenText').text(type.spec_sheet
			? format(scheduleText("From library: {0}. The spec sheet comes from the library unless you upload another."), type.code || type.name)
			: format(scheduleText("From library: {0}. This type has no spec sheet; you can upload one."), type.code || type.name));
		$('#addLineLibraryChosen').prop('hidden', false);
		$('#addLineLibraryResults').empty();
	}

	function clear() {
		$('#addLineForm [name="fixture_type_ref"]').val('');
		$('#addLineLibraryChosen').prop('hidden', true);
		$('#addLineLibraryChosenText').text('');
	}

	document.addEventListener('click', function (event) {
		var save = event.target.closest && event.target.closest('[data-fixture-type-action="save"]');
		if (save) {
			saveLine(save.getAttribute('data-line-key'), save);
			return;
		}
		var pick = event.target.closest && event.target.closest('#addLineLibraryResults [data-library-type]');
		if (pick) {
			var name = pick.getAttribute('data-library-type');
			choose(found.filter(function (type) { return type.name === name; })[0]);
			return;
		}
		if (event.target.closest && event.target.closest('#addLineLibraryClear')) clear();
	});
	$(document).on('input', '#addLineLibrarySearch', function () {
		var text = String(this.value || '').trim();
		clearTimeout(searchTimer);
		searchTimer = setTimeout(function () { search(text); }, 250);
	});
	$(document).on('change', '#addLineForm [name="manufacturer_type"]', function () {
		if (this.value === 'OTHER' && document.getElementById('addLineLibrary') && !found.length) search('');
	});
	$(document).on('show.bs.modal', '#addLineModal', function () {
		clear();
		found = [];
		$('#addLineLibrarySearch').val('');
		$('#addLineLibraryResults').empty();
	});
	$(function () { decorate(); });

	return { decorate: decorate, saveLine: saveLine, search: search, choose: choose, clear: clear, drawn: drawn };
})();
