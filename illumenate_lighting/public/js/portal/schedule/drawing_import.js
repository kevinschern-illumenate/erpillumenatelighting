// Schedule detail page (draw-to-quote plan 2.7, implementation plan WP 1.3, 1.8, 1.10, 1.11): import a
// drawing package (ilq/2 from the AutoCAD toolkit, an ASCII DXF, or a PDF marked up in Bluebeam Revu,
// Bluebeam WP5/WP6). A PDF over 5 MB goes through the portal's upload pipeline first and only its file id
// travels; the preview lists its markups (counts by kind and page, ignored Subjects, reader issues) as
// text. The server plans every run through
// the configurators (dry run); runs that leave an option open get a choice here (one answer can fill a
// whole group of runs), DXF layers get a style and a schedule Type, lines whose runs left the drawing are
// removed only when the dealer ticks the box, and a locked or quoted schedule imports into a new version.
// The server plans again on import and saves everything in one transaction; afterwards the dialog offers
// the quote request. Every value from the package is shown as text only.
// Fixture types (other manufacturers' fixtures drawn as blocks) become one specification-only OTHER line
// each, quantity counted from the drawing; per type the dealer may keep the portal's values, save the type
// to the company library or upload a missing spec sheet. Those answers travel as options.type_options.
// Bluebeam phase 3: with a PDF the dealer may add the Markups Summary Revu exports (CSV or XML, sent
// inline) for the custom columns; every check or reader warning in the preview can be accepted with a
// reason (ILOVERRIDE), sent as options.overrides and kept with the import, so the next preview of the
// schedule starts from them; after the import the drawing schedule PDF (and, for a Bluebeam PDF, the
// checked PDF) can be downloaded. A Bluebeam import also gives a tagged PDF: plan tags beside the dealer's
// markups, showing what the Tags panel chooses per kind, per schedule Type and per tag
// (docs/CAD_TAG_VIEWS_PLAN.md; bluebeam_output.get_tag_views, save_tag_views, download_tagged_pdf).
var DrawingImport = (function () {
	var BASE = 'illumenate_lighting.illumenate_lighting.portal.drawing_import.';
	var PRESETS = 'illumenate_lighting.illumenate_lighting.portal.presets.list_presets';
	var MAX_BYTES = 5 * 1024 * 1024;
	var MAX_PDF_BYTES = 20 * 1024 * 1024;
	var MAX_SUMMARY_BYTES = 20 * 1024 * 1024;
	var OUTPUT_METHOD = 'illumenate_lighting.illumenate_lighting.portal.bluebeam_output.';
	var OUTPUT = '/api/method/' + OUTPUT_METHOD;
	// The tag view names the server sends (tag_views.py), as page strings.
	var TAG_TEXT = {
		'Runs': function () { return scheduleText("Runs"); },
		'Groups': function () { return scheduleText("Groups"); },
		'Cabinets': function () { return scheduleText("Cabinets"); },
		'Wires': function () { return scheduleText("Wires"); },
		'PSUs': function () { return scheduleText("Power supplies"); },
		'Standard': function () { return scheduleText("Standard"); },
		'Full': function () { return scheduleText("Full"); },
		'Type only': function () { return scheduleText("Type only"); },
		'Type and length': function () { return scheduleText("Type and length"); },
		'Tag only': function () { return scheduleText("Tag only"); },
		'None': function () { return scheduleText("None"); },
	};
	var STATUS = {
		ok: { label: function () { return scheduleText("Ready"); }, badge: 'badge-success' },
		needs_choice: { label: function () { return scheduleText("Needs a choice"); }, badge: 'badge-warning' },
		error: { label: function () { return scheduleText("Error"); }, badge: 'badge-danger' },
	};
	var ACTIONS = {
		add: function () { return scheduleText("Add"); },
		update: function () { return scheduleText("Update"); },
		unchanged: function () { return scheduleText("Unchanged"); },
		remove: function () { return scheduleText("Remove"); },
	};
	var SCALE = {
		verified: function () { return scheduleText("Calibrated"); },
		declared: function () { return scheduleText("Units only, not calibrated"); },
		unverified: function () { return scheduleText("Not verified"); },
	};
	var TYPE_STATUS = {
		ok: STATUS.ok,
		warning: { label: function () { return scheduleText("Warning"); }, badge: 'badge-warning' },
		error: STATUS.error,
	};
	// A row that imports with a note (a drawn supply under its load, a budget import's deferred power).
	STATUS.warning = TYPE_STATUS.warning;
	var SEVERITY = {
		error: STATUS.error,
		warning: TYPE_STATUS.warning,
		info: { label: function () { return scheduleText("Note"); }, badge: 'badge-info' },
	};
	var MARKUP_KINDS = {
		run: function () { return scheduleText("Runs"); },
		fixture: function () { return scheduleText("Fixtures"); },
		room: function () { return scheduleText("Rooms"); },
		cabinet: function () { return scheduleText("Cabinets"); },
		psu: function () { return scheduleText("Power supplies"); },
		control: function () { return scheduleText("Controls"); },
		wire: function () { return scheduleText("Wires"); },
		jumper: function () { return scheduleText("Jumpers"); },
		feed: function () { return scheduleText("Feed points"); },
		other: function () { return scheduleText("Other"); },
	};
	var SPEC_SHEET = {
		line: function () { return scheduleText("On the line"); },
		library: function () { return scheduleText("From the library"); },
		missing: function () { return scheduleText("Missing"); },
	};
	var state = { filename: null, content: null, file_id: null, preview: null, overrides: null };
	// The Markups Summary sent with a PDF: {filename, content (base64)}.
	var summary = null;
	var plan = null;
	var presets = null;
	// Spec sheets uploaded for fixture types in this preview: {type code: {file_id, file_name}}.
	var uploads = {};
	var uploading = 0;

	function format(text) {
		var values = Array.prototype.slice.call(arguments, 1);
		return text.replace(/\{(\d)\}/g, function (match, index) {
			return values[Number(index)] === undefined ? match : String(values[Number(index)]);
		});
	}

	// What a choice key reads as: kit options are namespaced "kit.<key>" so they never mix with the tape's.
	var CHOICE_LABELS = {
		'kit.finish': function () { return scheduleText("Kit finish"); },
		'kit.lens_appearance': function () { return scheduleText("Kit lens"); },
		'kit.mounting_method': function () { return scheduleText("Kit mounting"); },
		ip_rating: function () { return scheduleText("IP rating"); },
	};

	function choiceLabel(key) {
		return CHOICE_LABELS[key] ? CHOICE_LABELS[key]() : key;
	}

	function modified() {
		return typeof scheduleModified !== 'undefined' ? scheduleModified : scheduleContext.schedule_modified;
	}

	function fail(text) {
		$('#importDrawingError').text(text || '').prop('hidden', !text);
	}

	function reset() {
		state = { filename: null, content: null, file_id: null, preview: null, overrides: null };
		uploads = {};
		summary = null;
		$('#importDrawingSummary').val('');
		$('#importDrawingPreview, #importDrawingRemoveWrap, #importDrawingVersionWrap, #importDrawingWarnings, #importDrawingRefresh, #importDrawingSource, #importDrawingSheets, #importDrawingMarkups, #importDrawingIssues, #importDrawingLayers, #importDrawingCustom, #importDrawingStyles, #importDrawingGroups, #importDrawingTypes, #importDrawingDone, #importDrawingSummaryWrap, #importDrawingOutputs').prop('hidden', true);
		$('#importDrawingRows, #importDrawingWarnings, #importDrawingSheetRows, #importDrawingMarkupRows, #importDrawingMarkupIssues, #importDrawingIssueRows, #importDrawingLayerRows, #importDrawingCustomRows, #importDrawingStyleRows, #importDrawingGroupList, #importDrawingTypeRows, #importDrawingBlockers').empty();
		$('#importDrawingCounts, #importDrawingSource, #importDrawingTypeCounts, #importDrawingMarkupSummary').text('');
		$('#importDrawingRemove, #importDrawingVersion').prop('checked', false);
		fail('');
		updateConfirm();
	}

	// Values for the options a run's style leaves open: {run id: {selection key: value}}. A group answer
	// fills every run in its group; a value typed on the run itself wins.
	function choices() {
		var chosen = {};
		$('#importDrawingGroupList [data-group-key]').each(function () {
			var value = String(this.value || '').trim();
			if (!value) return;
			var key = this.getAttribute('data-group-key');
			JSON.parse(this.getAttribute('data-group-runs') || '[]').forEach(function (run) {
				chosen[run] = chosen[run] || {};
				chosen[run][key] = value;
			});
		});
		$('#importDrawingRows input[data-choice-run]').each(function () {
			var value = String(this.value || '').trim();
			if (!value) return;
			var run = this.getAttribute('data-choice-run');
			chosen[run] = chosen[run] || {};
			chosen[run][this.getAttribute('data-choice-key')] = value;
		});
		return chosen;
	}

	// DXF uploads: the style (saved preset) and schedule Type chosen per layer. Custom styles (made in
	// CAD without a template): the saved preset each one is built as, if any.
	function layerOptions() {
		var options = { presets: {}, types: {}, style_map: {} };
		var any = false;
		$('#importDrawingCustomRows [data-custom-code]').each(function () {
			if (this.value) { options.style_map[this.getAttribute('data-custom-code')] = this.value; any = true; }
		});
		$('#importDrawingLayerRows [data-layer-preset]').each(function () {
			if (this.value) { options.presets[this.getAttribute('data-layer-preset')] = this.value; any = true; }
		});
		$('#importDrawingLayerRows [data-layer-type]').each(function () {
			var value = String(this.value || '').trim();
			if (value) { options.types[this.getAttribute('data-layer-type')] = value; any = true; }
		});
		if (!Object.keys(options.style_map).length) delete options.style_map;
		var styles = styleOptions();
		if (styles.length) { options.save_styles = styles; any = true; }
		var types = typeOptions();
		if (Object.keys(types).length) { options.type_options = types; any = true; }
		return any ? options : null;
	}

	// Styles drawn in CAD the dealer keeps as presets: [{key, label, cad_code, shared, global}].
	function styleOptions() {
		var styles = [];
		$('#importDrawingStyleRows tr[data-style-key]').each(function () {
			var $row = $(this);
			if (!$row.find('input[data-style-save]').prop('checked')) return;
			var scope = String($row.find('select[data-style-scope]').val() || 'mine');
			styles.push({
				key: this.getAttribute('data-style-key'),
				label: String($row.find('input[data-style-label]').val() || '').trim(),
				cad_code: String($row.find('input[data-style-code]').val() || '').trim(),
				shared: scope === 'company',
				global: scope === 'global',
			});
		});
		return styles;
	}

	// Fixture types: {code: {keep_portal_values, save_to_library, spec_sheet_file_id, replace_spec_sheet}},
	// only for types with an answer, like style_map.
	function typeOptions() {
		var options = {};
		$('#importDrawingTypeRows tr[data-type-code]').each(function () {
			var code = this.getAttribute('data-type-code');
			var keep = !!$(this).find('input[data-type-keep]').prop('checked');
			var save = !!$(this).find('input[data-type-save]').prop('checked');
			var upload = uploads[code] || null;
			var replace = !!(upload && $(this).find('input[data-type-replace]').prop('checked'));
			if (!keep && !save && !upload) return;
			options[code] = {
				keep_portal_values: keep,
				save_to_library: save,
				spec_sheet_file_id: upload ? upload.file_id : null,
				replace_spec_sheet: replace,
			};
		});
		return options;
	}

	function cell(row, text) {
		var td = document.createElement('td');
		td.textContent = text === undefined || text === null ? '' : String(text);
		row.appendChild(td);
		return td;
	}

	function badge(td, status) {
		var span = document.createElement('span');
		span.className = 'badge ' + status.badge;
		span.textContent = status.label();
		td.appendChild(span);
	}

	function choiceInputs(td, entry, previous, remembered) {
		(entry.parts || []).forEach(function (part) {
			(part.missing || []).forEach(function (key) {
				var id = 'importDrawingChoice-' + entry.id + '-' + key;
				var label = document.createElement('label');
				label.className = 'sr-only';
				label.htmlFor = id;
				label.textContent = format(scheduleText("Choose {0}"), choiceLabel(key));
				var input = document.createElement('input');
				input.type = 'text';
				input.className = 'form-control form-control-sm mt-1';
				input.id = id;
				input.placeholder = format(scheduleText("Choose {0}"), choiceLabel(key));
				input.setAttribute('data-choice-run', entry.id);
				input.setAttribute('data-choice-key', key);
				input.value = ((previous[entry.id] || {})[key]) || ((remembered[entry.id] || {})[key]) || '';
				td.appendChild(label);
				td.appendChild(input);
			});
		});
	}

	function renderGroups(message, previousGroups) {
		var list = document.getElementById('importDrawingGroupList');
		if (!list) return;
		list.textContent = '';
		var groups = (message.choice_groups || []).filter(function (group) { return (group.runs || []).length > 1; });
		groups.forEach(function (group, index) {
			var box = document.createElement('div');
			box.className = 'form-row align-items-end mb-2';
			var title = document.createElement('div');
			title.className = 'col-12 small';
			title.textContent = format(scheduleText("{0}: {1} runs"), group.style || group.template, group.runs.length);
			box.appendChild(title);
			(group.keys || []).forEach(function (item) {
				var id = 'importDrawingGroup-' + index + '-' + item.key;
				var col = document.createElement('div');
				col.className = 'col-auto';
				var label = document.createElement('label');
				label.htmlFor = id;
				label.className = 'small mb-0';
				label.textContent = choiceLabel(item.key);
				var field;
				if ((item.values || []).length) {
					field = document.createElement('select');
					var blank = document.createElement('option');
					blank.value = '';
					blank.textContent = format(scheduleText("Choose {0}"), choiceLabel(item.key));
					field.appendChild(blank);
					item.values.forEach(function (value) {
						var option = document.createElement('option');
						option.value = String(value);
						option.textContent = String(value);
						field.appendChild(option);
					});
				} else {
					field = document.createElement('input');
					field.type = 'text';
					field.placeholder = format(scheduleText("Choose {0}"), choiceLabel(item.key));
				}
				field.className = 'form-control form-control-sm';
				field.id = id;
				field.setAttribute('data-group-key', item.key);
				field.setAttribute('data-group-runs', JSON.stringify(group.runs));
				field.value = previousGroups[id] || '';
				col.appendChild(label);
				col.appendChild(field);
				box.appendChild(col);
			});
			list.appendChild(box);
		});
		$('#importDrawingGroups').prop('hidden', !groups.length);
	}

	function presetOptions(select, layer) {
		var blank = document.createElement('option');
		blank.value = '';
		blank.textContent = layer.preset || layer.template || scheduleText("Choose a style");
		select.appendChild(blank);
		(presets || []).filter(function (preset) { return preset.available !== false; }).forEach(function (preset) {
			var option = document.createElement('option');
			option.value = preset.name;
			option.textContent = preset.label + (preset.cad_code ? ' (' + preset.cad_code + ')' : '');
			select.appendChild(option);
		});
	}

	function renderLayers(message, previous) {
		var body = document.getElementById('importDrawingLayerRows');
		if (!body) return;
		body.textContent = '';
		var layers = message.layers || [];
		layers.forEach(function (layer, index) {
			var tr = document.createElement('tr');
			cell(tr, layer.layer);
			cell(tr, layer.runs);
			var styleCell = cell(tr, '');
			var select = document.createElement('select');
			select.className = 'form-control form-control-sm';
			select.id = 'importDrawingLayerPreset-' + index;
			select.setAttribute('data-layer-preset', layer.layer);
			select.setAttribute('aria-label', format(scheduleText("Style for layer {0}"), layer.layer));
			presetOptions(select, layer);
			select.value = (previous.presets || {})[layer.layer] || '';
			styleCell.appendChild(select);
			if (layer.needs_preset) {
				var hint = document.createElement('small');
				hint.className = 'text-warning d-block';
				hint.textContent = scheduleText("Choose a style for this layer");
				styleCell.appendChild(hint);
			}
			var typeCell = cell(tr, '');
			var input = document.createElement('input');
			input.type = 'text';
			input.className = 'form-control form-control-sm';
			input.setAttribute('data-layer-type', layer.layer);
			input.setAttribute('aria-label', format(scheduleText("Type for layer {0}"), layer.layer));
			input.placeholder = layer.fixture_type || '';
			input.value = (previous.types || {})[layer.layer] || '';
			typeCell.appendChild(input);
			body.appendChild(tr);
		});
		$('#importDrawingLayers').prop('hidden', !layers.length);
		if (layers.length && presets === null) loadPresets(message, previous);
	}

	function loadPresets(message, previous) {
		presets = [];
		frappe.call({
			method: PRESETS,
			type: 'GET',
			args: { schedule_name: schedule_name },
			callback: function (r) {
				presets = ((r.message || {}).presets) || [];
				renderLayers(message, previous);
				renderCustom(message, previous);
			},
		});
	}

	function renderCustom(message, previous) {
		var body = document.getElementById('importDrawingCustomRows');
		if (!body) return;
		body.textContent = '';
		var styles = message.custom_styles || [];
		var remembered = message.previous_style_map || {};
		styles.forEach(function (style, index) {
			var tr = document.createElement('tr');
			cell(tr, style.label + ' (' + style.code + ')');
			cell(tr, style.runs);
			var pick = cell(tr, '');
			var select = document.createElement('select');
			select.className = 'form-control form-control-sm';
			select.id = 'importDrawingCustom-' + index;
			select.setAttribute('data-custom-code', style.code);
			select.setAttribute('aria-label', format(scheduleText("Build custom style {0} as"), style.label));
			var blank = document.createElement('option');
			blank.value = '';
			blank.textContent = scheduleText("Price as a custom line");
			select.appendChild(blank);
			(presets || []).filter(function (preset) { return preset.available !== false; }).forEach(function (preset) {
				var option = document.createElement('option');
				option.value = preset.name;
				option.textContent = preset.label + (preset.cad_code ? ' (' + preset.cad_code + ')' : '');
				select.appendChild(option);
			});
			var wanted = (previous.style_map || {})[style.code] || style.mapped_to || remembered[style.code] || '';
			if (wanted && !select.querySelector('option[value="' + String(wanted).replace(/"/g, '') + '"]')) {
				var kept = document.createElement('option');
				kept.value = wanted;
				kept.textContent = wanted;
				select.appendChild(kept);
			}
			select.value = wanted;
			pick.appendChild(select);
			body.appendChild(tr);
		});
		$('#importDrawingCustom').prop('hidden', !styles.length);
		if (styles.length && presets === null) loadPresets(message, previous);
	}

	// Styles built in AutoCAD without a preset: tick one to save it as a preset (CAD catalog plan WP5).
	function renderStyles(message, previous) {
		var body = document.getElementById('importDrawingStyleRows');
		if (!body) return;
		body.textContent = '';
		var before = {};
		(previous || []).forEach(function (item) { before[item.key] = item; });
		var styles = message.drawing_styles || [];
		styles.forEach(function (style, index) {
			var kept = before[style.key] || {};
			var tr = document.createElement('tr');
			tr.setAttribute('data-style-key', style.key);
			var tick = cell(tr, '');
			var name = cell(tr, style.style || style.template);
			cell(tr, (style.runs || []).length);
			if (style.saved_as) {
				note(name, format(scheduleText("Already saved as {0}"), style.saved_as));
				body.appendChild(tr);
				return;
			}
			var box = document.createElement('input');
			box.type = 'checkbox';
			box.id = 'importDrawingStyle-' + index;
			box.setAttribute('data-style-save', style.key);
			box.setAttribute('aria-label', format(scheduleText("Save {0} as a preset"), style.label));
			box.checked = !!before[style.key];
			tick.appendChild(box);
			var label = document.createElement('input');
			label.type = 'text';
			label.className = 'form-control form-control-sm';
			label.maxLength = 140;
			label.setAttribute('data-style-label', style.key);
			label.setAttribute('aria-label', scheduleText("Preset name"));
			label.value = kept.label || style.label || '';
			cell(tr, '').appendChild(label);
			var code = document.createElement('input');
			code.type = 'text';
			code.className = 'form-control form-control-sm';
			code.maxLength = 24;
			code.setAttribute('data-style-code', style.key);
			code.setAttribute('aria-label', scheduleText("Drawing code"));
			code.value = kept.cad_code !== undefined ? kept.cad_code : (style.cad_code || '');
			cell(tr, '').appendChild(code);
			var scope = document.createElement('select');
			scope.className = 'form-control form-control-sm';
			scope.setAttribute('data-style-scope', style.key);
			scope.setAttribute('aria-label', scheduleText("Who sees it"));
			[['mine', scheduleText("Only me")], ['company', scheduleText("My company")]]
				.concat(message.can_save_global ? [['global', scheduleText("Everyone (global)")]] : [])
				.forEach(function (pair) {
					var option = document.createElement('option');
					option.value = pair[0];
					option.textContent = pair[1];
					scope.appendChild(option);
				});
			scope.value = kept.global ? 'global' : kept.shared ? 'company' : 'mine';
			cell(tr, '').appendChild(scope);
			body.appendChild(tr);
		});
		$('#importDrawingStyles').prop('hidden', !styles.length);
	}

	function renderSheets(message) {
		var source = message.source || {};
		var line = source.tool ? format(scheduleText("Made with {0} {1}"), source.tool, source.version || '') : '';
		$('#importDrawingSource').text(line).prop('hidden', !line);
		var body = document.getElementById('importDrawingSheetRows');
		if (!body) return;
		body.textContent = '';
		var sheets = message.sheets || [];
		sheets.forEach(function (sheet) {
			var tr = document.createElement('tr');
			tr.setAttribute('data-scale-status', sheet.status);
			cell(tr, sheet.label || sheet.id);
			cell(tr, (SCALE[sheet.status] || SCALE.unverified)());
			cell(tr, sheet.used ? scheduleText("Yes") : scheduleText("No"));
			body.appendChild(tr);
		});
		$('#importDrawingSheets').prop('hidden', !sheets.length);
	}

	function kindCounts(counts) {
		return Object.keys(counts || {}).sort().map(function (kind) {
			return format(scheduleText("{0}: {1}"), MARKUP_KINDS[kind] ? MARKUP_KINDS[kind]() : kind, counts[kind]);
		}).join(' · ');
	}

	// A Bluebeam PDF's markups: what the reader found per page, the Subjects it ignored and its issues.
	function renderMarkups(message) {
		var box = document.getElementById('importDrawingMarkups');
		if (!box) return;
		var body = document.getElementById('importDrawingMarkupRows');
		var list = document.getElementById('importDrawingMarkupIssues');
		body.textContent = '';
		list.textContent = '';
		var markups = message.markups;
		if (!markups) {
			$(box).prop('hidden', true);
			return;
		}
		var line = format(scheduleText("Read with the Bluebeam kit {0}: {1}"), markups.kit_version || '', kindCounts(markups.counts));
		var read = markups.summary;
		if (read) line += ' ' + format(scheduleText("Markups Summary {0}: {1} of {2} rows matched, {3} not matched."), read.file || '', read.matched || 0, read.rows || 0, read.unmatched || 0);
		$('#importDrawingMarkupSummary').text(line);
		(markups.pages || []).forEach(function (page) {
			var tr = document.createElement('tr');
			tr.setAttribute('data-markup-page', page.page);
			cell(tr, page.label || format(scheduleText("Page {0}"), page.page));
			cell(tr, page.scale ? (SCALE[page.scale] || SCALE.unverified)() : '');
			cell(tr, kindCounts(page.counts));
			cell(tr, page.ignored || 0);
			body.appendChild(tr);
		});
		(markups.ignored || []).forEach(function (item) {
			var li = document.createElement('li');
			li.setAttribute('data-markup-ignored', '');
			li.textContent = format(scheduleText("Ignored on page {0}: {1} ({2})"), item.page, item.subject, item.count);
			list.appendChild(li);
		});
		(markups.issues || []).filter(function (issue) { return issue && issue.code !== 'BB_IGNORED_MARKUPS'; }).forEach(function (issue) {
			var li = document.createElement('li');
			li.setAttribute('data-markup-issue', issue.code || '');
			badge(li, SEVERITY[issue.severity] || SEVERITY.warning);
			li.appendChild(document.createTextNode(' ' + (issue.page ? format(scheduleText("Page {0}"), issue.page) + ': ' : '') + (issue.text || '')));
			list.appendChild(li);
		});
		$(box).prop('hidden', false);
	}

	// Checks and reader warnings the dealer may accept with a reason (ILOVERRIDE). The list sent is the
	// whole set (state.overrides), so taking an acceptance back is sending the list without it.
	function renderIssues(message) {
		var box = document.getElementById('importDrawingIssues');
		var list = document.getElementById('importDrawingIssueRows');
		if (!box || !list) return;
		list.textContent = '';
		var issues = (message.issues || []).filter(function (issue) { return issue && issue.code; });
		issues.forEach(function (issue, index) {
			var li = document.createElement('li');
			li.className = 'mb-1';
			li.setAttribute('data-issue-code', issue.code);
			li.setAttribute('data-issue-ref', issue.ref || '');
			badge(li, SEVERITY[issue.severity] || SEVERITY.warning);
			li.appendChild(document.createTextNode(' ' + format(scheduleText("{0} on {1}: {2}"), issue.code, issue.ref || '', issue.text || '') + ' '));
			var accepted = issue.accepted !== null && issue.accepted !== undefined;
			if (accepted) {
				var small = document.createElement('small');
				small.className = 'text-success';
				small.setAttribute('data-issue-accepted', '');
				small.textContent = format(scheduleText("Accepted: {0}"), issue.accepted || scheduleText("in the drawing"));
				li.appendChild(small);
				if (issue.accepted) li.appendChild(button(scheduleText("Undo"), 'data-override-remove', index));
			} else if (issue.can_accept) {
				li.appendChild(button(scheduleText("Accept"), 'data-override-accept', index));
			}
			list.appendChild(li);
		});
		$(box).prop('hidden', !issues.length);
	}

	function button(text, attribute, index) {
		var element = document.createElement('button');
		element.type = 'button';
		element.className = 'btn btn-link btn-sm p-0 ml-1';
		element.setAttribute(attribute, String(index));
		element.textContent = text;
		return element;
	}

	// Accept asks for the reason in the row itself: at least 3 characters, kept with the import.
	function askReason(index) {
		var issue = ((state.preview || {}).issues || [])[index];
		var li = $('#importDrawingIssueRows li').get(index);
		if (!issue || !li || li.querySelector('[data-override-note]')) return;
		var form = document.createElement('span');
		form.className = 'd-inline-flex align-items-center ml-2';
		var input = document.createElement('input');
		input.type = 'text';
		input.maxLength = 1000;
		input.className = 'form-control form-control-sm';
		input.setAttribute('data-override-note', String(index));
		input.setAttribute('aria-label', format(scheduleText("Why {0} is acceptable"), issue.code));
		input.placeholder = scheduleText("Reason (at least 3 characters)");
		form.appendChild(input);
		form.appendChild(button(scheduleText("Save"), 'data-override-save', index));
		var error = document.createElement('small');
		error.className = 'text-danger ml-1';
		error.setAttribute('data-override-error', '');
		error.hidden = true;
		form.appendChild(error);
		li.appendChild(form);
		input.focus();
	}

	function saveReason(index) {
		var issue = ((state.preview || {}).issues || [])[index];
		var input = document.querySelector('#importDrawingIssueRows [data-override-note="' + index + '"]');
		if (!issue || !input) return false;
		var reason = String(input.value || '').replace(/\s+/g, ' ').trim();
		if (reason.length < 3) {
			var error = input.parentNode.querySelector('[data-override-error]');
			error.textContent = scheduleText("Give a reason of at least 3 characters.");
			error.hidden = false;
			return false;
		}
		state.overrides = (state.overrides || []).filter(function (item) {
			return !(item.code === issue.code && item.ref === issue.ref);
		}).concat([{ code: issue.code, ref: issue.ref, note: reason }]);
		state.overridesTouched = true;
		preview();
		return true;
	}

	function removeOverride(index) {
		var issue = ((state.preview || {}).issues || [])[index];
		if (!issue) return;
		state.overrides = (state.overrides || []).filter(function (item) {
			return !(item.code === issue.code && item.ref === issue.ref);
		});
		state.overridesTouched = true;
		preview();
	}

	function note(td, text, className) {
		var small = document.createElement('small');
		small.className = className || 'd-block text-muted';
		small.textContent = text;
		td.appendChild(small);
		return small;
	}

	function check(td, id, attribute, code, label, checked) {
		var wrap = document.createElement('div');
		wrap.className = 'form-check mt-1';
		var input = document.createElement('input');
		input.type = 'checkbox';
		input.className = 'form-check-input';
		input.id = id;
		input.setAttribute(attribute, code);
		input.checked = !!checked;
		var text = document.createElement('label');
		text.className = 'form-check-label small';
		text.htmlFor = id;
		text.textContent = label;
		wrap.appendChild(input);
		wrap.appendChild(text);
		td.appendChild(wrap);
		return input;
	}

	// Count, with the rooms on hover and in a disclosure.
	function typeCount(td, type) {
		var rooms = (type.rooms || []).filter(function (room) { return room && room.count; });
		if (!rooms.length) { td.textContent = String(type.count === undefined || type.count === null ? '' : type.count); return; }
		var lines = rooms.map(function (room) { return format(scheduleText("{0}: {1}"), room.room || scheduleText("No room"), room.count); });
		var details = document.createElement('details');
		details.title = lines.join(' · ');
		var summary = document.createElement('summary');
		summary.textContent = String(type.count);
		details.appendChild(summary);
		var list = document.createElement('ul');
		list.className = 'list-unstyled small mb-0';
		lines.forEach(function (text) {
			var item = document.createElement('li');
			item.textContent = text;
			list.appendChild(item);
		});
		details.appendChild(list);
		td.appendChild(details);
	}

	function typeChanges(td, type, index, before) {
		var changes = type.changes || [];
		if (changes.length) {
			var list = document.createElement('ul');
			list.className = 'small mb-1 pl-3';
			changes.forEach(function (change) {
				var item = document.createElement('li');
				item.textContent = format(scheduleText("{0}: portal “{1}”, drawing “{2}”"), change.label || change.field,
					change.line === undefined || change.line === null ? '' : change.line,
					change.drawing === undefined || change.drawing === null ? '' : change.drawing);
				list.appendChild(item);
			});
			td.appendChild(list);
		}
		check(td, 'importDrawingTypeKeep-' + index, 'data-type-keep', type.code, scheduleText("Keep portal values"), before.keep_portal_values);
	}

	function typeSpecSheet(td, type, index, before) {
		var sheet = type.spec_sheet || {};
		var label = (SPEC_SHEET[sheet.state] || SPEC_SHEET.missing)();
		var status = document.createElement('span');
		status.className = sheet.state === 'missing' ? 'badge badge-warning' : 'badge badge-secondary';
		status.textContent = label;
		td.appendChild(status);
		if (sheet.file_name) note(td, sheet.file_name);
		if (sheet.state === 'library') return;
		var upload = uploads[type.code];
		var input = document.createElement('input');
		input.type = 'file';
		input.hidden = true;
		input.accept = '.pdf,.jpg,.jpeg,.png,.heic,.heif';
		input.setAttribute('data-type-upload', type.code);
		input.setAttribute('aria-label', format(scheduleText("Spec sheet for {0}"), type.code));
		var button = document.createElement('button');
		button.type = 'button';
		button.className = 'btn btn-sm btn-outline-secondary d-block mt-1';
		button.setAttribute('data-type-upload-button', type.code);
		button.textContent = upload ? scheduleText("Upload another") : scheduleText("Upload");
		button.disabled = uploading > 0;
		td.appendChild(input);
		td.appendChild(button);
		if (!upload) return;
		note(td, format(scheduleText("Uploaded {0}"), upload.file_name), 'd-block text-success');
		if (upload.had_line) {
			check(td, 'importDrawingTypeReplace-' + index, 'data-type-replace', type.code, scheduleText("Replace the line's spec sheet"), before.replace_spec_sheet);
		}
	}

	function typeLibrary(td, type, index, before) {
		var library = type.library;
		if (library) {
			td.appendChild(document.createTextNode(format(scheduleText("From library v{0}"), library.version)));
			if (library.code && library.code !== type.code) note(td, library.code);
			if (Number(library.latest_version) > Number(library.version)) {
				note(td, format(scheduleText("newer v{0} available"), library.latest_version), 'd-block text-warning');
			}
			return;
		}
		check(td, 'importDrawingTypeSave-' + index, 'data-type-save', type.code, scheduleText("Save to my library"), before.save_to_library);
	}

	// Other manufacturers' fixtures drawn as blocks: one OTHER line per type, quantity counted.
	function renderTypes(message, previous) {
		var body = document.getElementById('importDrawingTypeRows');
		if (!body) return;
		body.textContent = '';
		previous = previous || {};
		var types = (message.fixture_types || []).filter(function (type) { return type && type.code; });
		var fixtures = 0;
		types.forEach(function (type, index) {
			var before = previous[type.code] || {};
			fixtures += Number(type.count) || 0;
			var tr = document.createElement('tr');
			tr.setAttribute('data-type-code', type.code);
			tr.setAttribute('data-drawing-status', type.status || '');
			tr.setAttribute('data-drawing-action', type.action || '');
			var name = cell(tr, type.code);
			if (type.base) note(name, format(scheduleText("variant of {0}"), type.base));
			if (type.location) note(name, type.location);
			var product = cell(tr, type.summary || '');
			if (type.description) note(product, type.description);
			typeCount(cell(tr, ''), type);
			var action = cell(tr, type.action && ACTIONS[type.action] ? ACTIONS[type.action]() : '');
			if (type.action === 'update') typeChanges(action, type, index, before);
			var status = cell(tr, '');
			badge(status, TYPE_STATUS[type.status] || STATUS.error);
			(type.messages || []).filter(Boolean).forEach(function (text) { note(status, text); });
			typeSpecSheet(cell(tr, ''), type, index, before);
			typeLibrary(cell(tr, ''), type, index, before);
			body.appendChild(tr);
		});
		$('#importDrawingTypeCounts').text(types.length ? format(scheduleText("{0} fixture type(s), {1} fixture(s) counted. Each type becomes one specification-only line."), types.length, fixtures) : '');
		$('#importDrawingTypes').prop('hidden', !types.length);
	}

	// A spec sheet for a fixture type goes through the portal's upload pipeline; its id is sent with
	// the next preview and the import.
	function uploadSpecSheet(code, file) {
		if (!code || !file) return Promise.resolve(null);
		uploading += 1;
		fail('');
		$('#importDrawingTypeRows [data-type-upload-button]').prop('disabled', true);
		updateConfirm();
		var previous = typeOptions();
		// Replace is offered only when the line had its own spec sheet before this upload.
		var type = ((state.preview || {}).fixture_types || []).filter(function (row) { return row && row.code === code; })[0] || {};
		var hadLine = !!(uploads[code] && uploads[code].had_line) || (type.action !== 'add' && (type.spec_sheet || {}).state === 'line');
		return Promise.resolve().then(function () {
			return PortalUploads.upload(file, 'ilL-Project-Fixture-Schedule', schedule_name);
		}).then(function (receipt) {
			if (!receipt || !receipt.file_id) throw new Error(scheduleText("The spec sheet could not be uploaded."));
			uploads[code] = { file_id: receipt.file_id, file_name: file.name, had_line: hadLine };
			return receipt.file_id;
		}).catch(function (error) {
			fail((error && error.message) || scheduleText("The spec sheet could not be uploaded."));
			return null;
		}).then(function (id) {
			uploading -= 1;
			if (state.preview) renderTypes(state.preview, $.extend(previous, typeOptions()));
			updateConfirm();
			return id;
		});
	}

	function groupValues() {
		var values = {};
		$('#importDrawingGroupList [data-group-key]').each(function () { if (this.value) values[this.id] = this.value; });
		return values;
	}

	// A multi-run group is one schedule line; its runs (a stacked run once per copy) follow its row.
	function memberRows(body, entry) {
		(entry.members || []).forEach(function (member) {
			var tr = document.createElement('tr');
			tr.className = 'text-muted';
			tr.setAttribute('data-drawing-member', entry.id);
			cell(tr, '');
			cell(tr, member.label);
			cell(tr, member.run ? format(scheduleText("Drawn as {0}"), member.run) : '');
			cell(tr, member.drawn_length_in);
			cell(tr, member.server_length_in);
			cell(tr, '');
			cell(tr, '');
			cell(tr, format(scheduleText("{0} W on {1} circuit(s)"), member.watts, member.circuits));
			body.appendChild(tr);
		});
	}

	function renderRows(message) {
		var previous = choices();
		var remembered = message.previous_choices || {};
		var previousGroups = groupValues();
		var previousLayers = layerOptions() || {};
		var previousStyles = styleOptions();
		var body = document.getElementById('importDrawingRows');
		body.textContent = '';
		var rows = (message.rows || []).concat(message.other_lines || [], message.removals || []);
		rows.forEach(function (entry) {
			var tr = document.createElement('tr');
			tr.setAttribute('data-drawing-status', entry.status);
			tr.setAttribute('data-drawing-action', entry.action || '');
			cell(tr, entry.id);
			cell(tr, entry.fixture_type);
			cell(tr, entry.style || entry.summary || entry.family || '');
			cell(tr, entry.drawn_length_in);
			cell(tr, entry.server_length_in);
			cell(tr, entry.action && ACTIONS[entry.action] ? ACTIONS[entry.action]() : '');
			badge(cell(tr, ''), STATUS[entry.status] || STATUS.error);
			var notes = (entry.messages || []).filter(Boolean);
			// A run's watts as the configurator builds it (a group says its own in its note).
			if (entry.watts != null && entry.kind !== 'group') notes.unshift(format(scheduleText("{0} W"), entry.watts));
			var details = cell(tr, notes.join(' · '));
			if (entry.status === 'needs_choice') choiceInputs(details, entry, previous, remembered);
			if (entry.kind === 'group') tr.setAttribute('data-drawing-kind', 'group');
			body.appendChild(tr);
			if (entry.kind === 'group') memberRows(body, entry);
		});
		var counts = message.counts || {};
		$('#importDrawingCounts').text(format(
			scheduleText("{0} runs ready, {1} need a choice, {2} with errors; {3} to add, {4} to update, {5} unchanged."),
			counts.ok || 0, counts.needs_choice || 0, counts.error || 0, counts.add || 0, counts.update || 0, counts.unchanged || 0
		));
		var removals = (message.removals || []).length;
		$('#importDrawingRemoveLabel').text(format(scheduleText("Remove {0} line(s) whose runs are no longer in the drawing"), removals));
		$('#importDrawingRemoveWrap').prop('hidden', !removals);
		$('#importDrawingVersionWrap').prop('hidden', !message.new_version_required);
		var warnings = budgetNotes(message).concat(message.warnings || [], message.blocking || []);
		var $warnings = $('#importDrawingWarnings').empty().prop('hidden', !warnings.length);
		warnings.forEach(function (text) { $warnings.append($('<div>').text(text)); });
		renderSheets(message);
		renderMarkups(message);
		renderIssues(message);
		renderGroups(message, previousGroups);
		renderLayers(message, previousLayers);
		renderCustom(message, previousLayers);
		renderStyles(message, previousStyles);
		renderTypes(message, previousLayers.type_options);
		$('#importDrawingRefresh').prop('hidden', !counts.needs_choice && !(message.layers || []).length && !(message.custom_styles || []).length && !(message.fixture_types || []).length);
		$('#importDrawingPreview').prop('hidden', false);
		updateConfirm();
	}

	function budgetNotes(message) {
		if (!message.budget) return [];
		if (message.budget_runs) {
			return [format(scheduleText("Budget quote: {0} run(s) or group(s) quoted without power supplies. Design power before the final quote."), message.budget_runs)];
		}
		return [scheduleText("Budget quote: power and control problems are warnings.")];
	}

	function importable() {
		var message = state.preview;
		if (!message || !hasFile() || uploading) return false;
		var counts = message.counts || {};
		if (counts.error || counts.needs_choice || (message.blocking || []).length) return false;
		if ((message.fixture_types || []).some(function (type) { return type && type.status === 'error'; })) return false;
		if ((message.removals || []).length && !$('#importDrawingRemove').prop('checked')) return false;
		if (message.new_version_required && !$('#importDrawingVersion').prop('checked')) return false;
		return true;
	}

	function updateConfirm() {
		$('#importDrawingConfirm').prop('disabled', !importable()).text(scheduleText("Import the drawing"));
	}

	function hasFile() {
		return !!(state.content || state.file_id);
	}

	// A PDF over 5 MB is sent as its upload's file id; everything else travels inline (base64).
	function requestArgs(extra) {
		var args = { schedule: schedule_name, filename: state.filename, choices: JSON.stringify(choices()) };
		if (state.file_id) args.file_id = state.file_id;
		else args.content = state.content;
		var options = layerOptions() || {};
		// Once the dealer accepted or took back a check, the whole list travels with every request; until
		// then the server applies the schedule's last import's overrides itself.
		if (state.overrides && state.overridesTouched) options.overrides = state.overrides;
		// A budget import: power and controls are designed later, so they never stop the import.
		if ($('#importDrawingBudget').prop('checked')) options.budget = 1;
		if (Object.keys(options).length) args.options = JSON.stringify(options);
		if (summary && /\.pdf$/i.test(state.filename || '')) {
			args.summary_content = summary.content;
			args.summary_filename = summary.filename;
		}
		return $.extend(args, extra || {});
	}

	function preview() {
		fail('');
		$('#importDrawingCounts').text(scheduleText("Reading the drawing…"));
		frappe.call({
			method: BASE + 'preview_drawing_import',
			type: 'POST',
			args: requestArgs(),
			callback: function (r) {
				var message = r.message || {};
				if (!message.success) {
					$('#importDrawingCounts').text('');
					fail(message.error || scheduleText("Could not read this drawing package."));
					return;
				}
				state.preview = message;
				state.overrides = (message.overrides || []).slice();
				renderRows(message);
			},
			error: function () {
				$('#importDrawingCounts').text('');
				fail(scheduleText("Could not read this drawing package."));
			},
		});
	}

	function choose(file) {
		reset();
		if (!file) return;
		if (!/\.(json|ilq|dxf|pdf)$/i.test(file.name || '')) {
			fail(scheduleText("Upload the .ilq.json file from ILQUOTE, an ASCII DXF or a Bluebeam PDF."));
			return;
		}
		var pdf = /\.pdf$/i.test(file.name);
		$('#importDrawingSummaryWrap').prop('hidden', !pdf);
		if (pdf && file.size > MAX_PDF_BYTES) {
			fail(scheduleText("The PDF is larger than 20 MB."));
			return;
		}
		if (!pdf && file.size > (/\.dxf$/i.test(file.name) ? 4 * MAX_BYTES : MAX_BYTES)) {
			fail(scheduleText("The file is larger than 5 MB."));
			return;
		}
		if (pdf && file.size > MAX_BYTES) {
			uploadDrawing(file);
			return;
		}
		var reader = new FileReader();
		reader.onload = function () {
			var result = String(reader.result || '');
			state.filename = file.name;
			state.content = result.slice(result.indexOf(',') + 1);
			preview();
		};
		reader.onerror = function () { fail(scheduleText("Could not read this drawing package.")); };
		reader.readAsDataURL(file);
	}

	// A large marked-up PDF goes through the portal's private upload pipeline (not bound to the schedule,
	// so a locked schedule can still be imported into a new version); the server reads it by its id.
	function uploadDrawing(file) {
		var current = state;
		if (typeof PortalUploads === 'undefined' || !PortalUploads.upload) {
			fail(scheduleText("The PDF could not be uploaded."));
			return;
		}
		$('#importDrawingCounts').text(scheduleText("Uploading the PDF…"));
		Promise.resolve().then(function () {
			return PortalUploads.upload(file);
		}).then(function (receipt) {
			if (state !== current) return;
			if (!receipt || !receipt.file_id) throw new Error(scheduleText("The PDF could not be uploaded."));
			state.filename = file.name;
			state.file_id = receipt.file_id;
			preview();
		}).catch(function (error) {
			if (state !== current) return;
			$('#importDrawingCounts').text('');
			fail((error && error.message) || scheduleText("The PDF could not be uploaded."));
		});
	}

	// The optional Markups Summary exported from Revu (CSV or XML) goes with a PDF: inline, read again by
	// the server with the PDF, so the preview is refreshed when one is chosen.
	function chooseSummary(file) {
		summary = null;
		fail('');
		if (!file) { if (hasFile()) preview(); return Promise.resolve(null); }
		if (!/\.(csv|xml|txt)$/i.test(file.name || '') || file.size > MAX_SUMMARY_BYTES) {
			fail(scheduleText("Upload the Markups Summary as the CSV or XML file Revu exports, under 20 MB."));
			return Promise.resolve(null);
		}
		return new Promise(function (resolve) {
			var reader = new FileReader();
			reader.onload = function () {
				var result = String(reader.result || '');
				summary = { filename: file.name, content: result.slice(result.indexOf(',') + 1) };
				if (hasFile()) preview();
				resolve(summary);
			};
			reader.onerror = function () { fail(scheduleText("Could not read the Markups Summary.")); resolve(null); };
			reader.readAsDataURL(file);
		});
	}

	// The optional plotted plan travels with the import (draw-to-quote 4.6).
	function choosePlan(file) {
		plan = null;
		fail('');
		if (!file) return;
		if (!/\.pdf$/i.test(file.name || '') || file.size > 20 * 1024 * 1024) {
			fail(scheduleText("Upload the plan as a PDF under 20 MB."));
			return;
		}
		var reader = new FileReader();
		reader.onload = function () {
			var result = String(reader.result || '');
			plan = result.slice(result.indexOf(',') + 1);
		};
		reader.readAsDataURL(file);
	}

	function saveReceipt(receipt) {
		var name = 'illumenate_receipt_' + String(receipt.import || 'drawing') + '.json';
		DrawingImport.save(new Blob([JSON.stringify(receipt, null, 1)], { type: 'application/json' }), name);
	}

	function commit() {
		if (!importable()) return;
		$('#importDrawingConfirm').prop('disabled', true);
		frappe.call({
			method: BASE + 'commit_drawing_import',
			type: 'POST',
			args: requestArgs({
				expected_modified: modified(),
				confirm_removals: $('#importDrawingRemove').prop('checked') ? 1 : 0,
				new_version: $('#importDrawingVersion').prop('checked') ? 1 : 0,
				plan_pdf: plan || '',
			}),
			callback: function (r) {
				var message = r.message || {};
				if (message.success) {
					saveReceipt(message.receipt || {});
					DrawingImport.done(message);
					return;
				}
				if (message.rows) {
					state.preview = $.extend({}, state.preview, { rows: message.rows, counts: message.counts }, message.fixture_types ? { fixture_types: message.fixture_types } : {});
					renderRows(state.preview);
				}
				fail(message.error || scheduleText("Could not import the drawing."));
			},
			error: function () { fail(scheduleText("Could not import the drawing.")); },
			always: function () { updateConfirm(); },
		});
	}

	function receipt(event) {
		if (event) event.preventDefault();
		frappe.call({
			method: BASE + 'get_drawing_receipt',
			type: 'GET',
			args: { schedule: schedule_name },
			callback: function (r) {
				var message = r.message || {};
				if (message.success) saveReceipt(message.receipt || {});
				else fail(scheduleText("No drawing has been imported into this schedule yet."));
			},
			error: function () { fail(scheduleText("No drawing has been imported into this schedule yet.")); },
		});
	}

	// Earlier imports of this schedule, newest first (WP 1.10).
	function history() {
		var body = document.getElementById('importDrawingHistoryRows');
		if (!body) return;
		frappe.call({
			method: BASE + 'list_drawing_imports',
			type: 'GET',
			args: { schedule: schedule_name },
			callback: function (r) {
				var imports = ((r.message || {}).imports) || [];
				body.textContent = '';
				imports.forEach(function (item) {
					var tr = document.createElement('tr');
					cell(tr, item.name + (item.status === 'Superseded' ? ' ' + scheduleText("(superseded)") : '') + (item.budget ? ' ' + scheduleText("(budget)") : ''));
					cell(tr, item.drawing_file + (item.drawing_rev ? ' rev ' + item.drawing_rev : ''));
					cell(tr, [item.source_tool, item.source_version].filter(Boolean).join(' '));
					cell(tr, item.scale_status ? (SCALE[item.scale_status] || SCALE.unverified)() + (item.scale_confirmed_by ? ' ' + scheduleText("(confirmed)") : '') : '');
					cell(tr, item.runs_added);
					cell(tr, item.runs_updated);
					cell(tr, item.lines_removed);
					cell(tr, item.imported_on);
					// A Bluebeam import's tagged PDF can be redone from here (the Tags panel opens under the list).
					var td = document.createElement('td');
					if (item.source_tool === 'bluebeam') {
						var button = document.createElement('button');
						button.type = 'button';
						button.className = 'btn btn-link btn-sm p-0';
						button.setAttribute('data-tag-import', item.name);
						button.textContent = scheduleText("Tags");
						td.appendChild(button);
					}
					tr.appendChild(td);
					body.appendChild(tr);
				});
				$('#importDrawingHistory').prop('hidden', !imports.length);
			},
		});
	}

	// After an import: the summary and the quote request (WP 1.11). The server refuses a quote for an
	// unverified scale too; the reasons are shown here so the button is not a surprise.
	function finished(message) {
		var target = message.schedule && message.schedule !== schedule_name ? '/portal/schedules/' + encodeURIComponent(message.schedule) : null;
		if (!document.getElementById('importDrawingDone')) {
			if (target) window.location.assign(target);
			else window.location.reload();
			return;
		}
		$('#importDrawingPreview, #importDrawingRemoveWrap, #importDrawingVersionWrap, #importDrawingMarkups, #importDrawingIssues, #importDrawingLayers, #importDrawingStyles, #importDrawingGroups, #importDrawingTypes, #importDrawingRefresh, #importDrawingSummaryWrap').prop('hidden', true);
		$('#importDrawingConfirm').prop('disabled', true);
		var saved = (message.saved_styles || []).length;
		$('#importDrawingDoneText').text((target
			? format(scheduleText("Imported into the new schedule version {0}."), message.schedule)
			: format(scheduleText("Imported as {0}. The receipt was downloaded for ILRECEIPT."), message.import || '')) +
			(saved ? ' ' + format(scheduleText("{0} style(s) saved as presets; download the CAD catalog again to use them in other drawings."), saved) : ''));
		var styleWarnings = message.style_warnings || [];
		var $styleWarnings = $('#importDrawingWarnings').empty().prop('hidden', !styleWarnings.length);
		styleWarnings.forEach(function (text) { $styleWarnings.append($('<div>').text(text)); });
		outputs(message);
		$('#importDrawingDone').prop('hidden', false);
		$('#importDrawingFinish').off('click').on('click', function () {
			if (target) window.location.assign(target);
			else window.location.reload();
		});
		var $quote = $('#importDrawingQuote').prop('disabled', true);
		frappe.call({
			method: BASE + 'get_quote_blockers',
			type: 'GET',
			args: { schedule: message.schedule || schedule_name },
			callback: function (r) {
				var blockers = ((r.message || {}).blockers) || [];
				var $list = $('#importDrawingBlockers').empty().prop('hidden', !blockers.length);
				blockers.forEach(function (text) { $list.append($('<li>').text(text)); });
				$quote.prop('disabled', !!blockers.length || typeof PortalCommercial === 'undefined');
			},
		});
		$quote.off('click').on('click', function () {
			if (target) { window.location.assign(target); return; }
			PortalCommercial.quote(schedule_name, message.modified);
		});
	}

	// Downloads made from the import (portal/bluebeam_output.py): the drawing schedule PDF always, the
	// checked PDF (its issues drawn on the dealer's markups) only for a Bluebeam PDF.
	function outputs(message) {
		var box = document.getElementById('importDrawingOutputs');
		if (!box) return;
		var name = message.import ? String(message.import) : '';
		var query = '?cad_import=' + encodeURIComponent(name);
		$('#importDrawingCheckedPdf').attr('href', OUTPUT + 'download_checked_pdf' + query).prop('hidden', message.source_tool !== 'bluebeam');
		$('#importDrawingSchedulePdf').attr('href', OUTPUT + 'download_drawing_schedule_pdf' + query);
		$(box).prop('hidden', !name);
		$('#importDrawingTags').insertAfter('#importDrawingOutputs');
		tagPanel(message.source_tool === 'bluebeam' ? name : '');
	}

	function tagText(text) { return TAG_TEXT[text] ? TAG_TEXT[text]() : text; }

	// A select of the views a kind offers (or, with RULE, a Type's: "Drawing default" first and Standard and
	// Full kept as words so each kind reads them its own way); a stored custom view is kept as an option.
	function viewSelect(presets, current, rule) {
		var $select = $('<select class="custom-select custom-select-sm">');
		if (rule) $select.append($('<option>').val('').text(scheduleText("Drawing default")));
		presets.forEach(function (preset) {
			var value = rule && preset.label === 'Standard' ? 'standard' : rule && preset.label === 'Full' ? 'full' : preset.view;
			$select.append($('<option>').val(value).text(tagText(preset.label)));
		});
		current = current || '';
		if (!$select.find('option').filter(function () { return this.value === current; }).length) {
			$select.append($('<option>').val(current).text(scheduleText("Custom") + ': ' + current));
		}
		return $select.val(current);
	}

	// The Tags panel of a Bluebeam import (empty NAME hides it).
	function tagPanel(name) {
		var $panel = $('#importDrawingTags');
		if (!$panel.length) return;
		$panel.prop('hidden', true).attr('data-import', name);
		$('#importDrawingTagsError').prop('hidden', true).text('');
		if (!name) return;
		frappe.call({
			method: OUTPUT_METHOD + 'get_tag_views',
			type: 'GET',
			args: { cad_import: name },
			callback: function (r) {
				if ($panel.attr('data-import') !== name) return;
				renderTags(r.message || {});
				$panel.prop('hidden', false);
			},
		});
	}

	var lastTags = null;

	function renderTags(data) {
		lastTags = data;
		var views = data.views || {};
		var $kinds = $('#importDrawingTagKinds').empty();
		var runPresets = [];
		(data.kinds || []).forEach(function (kind) {
			if (kind.kind === 'RUN') runPresets = kind.presets || [];
			if (!(kind.ids || []).length) return;
			var id = 'importDrawingTagKind' + kind.kind;
			$kinds.append($('<div class="form-group col-sm-4 mb-2">').append(
				$('<label class="small mb-1">').attr('for', id).text(tagText(kind.label)),
				viewSelect(kind.presets || [], (views.kinds || {})[kind.kind], false).attr({ id: id, 'data-tag-kind': kind.kind })
			));
		});
		var $types = $('#importDrawingTagTypes').empty();
		(data.types || []).forEach(function (code, index) {
			var id = 'importDrawingTagType' + index;
			$types.append($('<div class="form-group col-sm-4 mb-2">').append(
				$('<label class="small mb-1">').attr('for', id).text(scheduleText("Type {0}").replace('{0}', code)),
				viewSelect(runPresets, (views.types || {})[code], true).attr({ id: id, 'data-tag-type': code })
			));
		});
		var objects = views.objects || {};
		$('#importDrawingTagObjects').val(Object.keys(objects).sort().map(function (key) { return key + ': ' + objects[key]; }).join('\n'));
	}

	// The panel's views: {kinds, types, objects}; objects from "id: view" lines.
	function tagViews() {
		var result = { kinds: {}, types: {}, objects: {} };
		$('#importDrawingTagKinds [data-tag-kind]').each(function () {
			if (this.value) result.kinds[this.getAttribute('data-tag-kind')] = this.value;
		});
		$('#importDrawingTagTypes [data-tag-type]').each(function () {
			if (this.value) result.types[this.getAttribute('data-tag-type')] = this.value;
		});
		String($('#importDrawingTagObjects').val() || '').split(/\r?\n/).forEach(function (line) {
			var at = line.indexOf(':');
			if (at < 1) return;
			var key = line.slice(0, at).trim();
			var view = line.slice(at + 1).split(',').map(function (part) { return part.trim().toLowerCase(); }).filter(Boolean).join(',');
			if (key && view) result.objects[key] = view;
		});
		return result;
	}

	function downloadTagged() {
		var name = $('#importDrawingTags').attr('data-import');
		if (!name) return;
		var $button = $('#importDrawingTagsDownload').prop('disabled', true);
		frappe.call({
			method: OUTPUT_METHOD + 'save_tag_views',
			type: 'POST',
			args: { cad_import: name, views: JSON.stringify(tagViews()) },
			callback: function (r) {
				$button.prop('disabled', false);
				if (r.message && lastTags) renderTags($.extend({}, lastTags, { views: r.message.views }));
				window.location.assign(OUTPUT + 'download_tagged_pdf?cad_import=' + encodeURIComponent(name));
			},
			error: function (r) {
				$button.prop('disabled', false);
				var text = window.PortalUI && PortalUI.serverMessage ? PortalUI.serverMessage(r) : '';
				$('#importDrawingTagsError').prop('hidden', false).text(text || scheduleText("Could not save the tags."));
			},
		});
	}

	if (scheduleContext.drawing_import) {
		$(document).on('change', '#importDrawingFile', function () { choose(this.files && this.files[0]); });
		$(document).on('change', '#importDrawingPlan', function () { choosePlan(this.files && this.files[0]); });
		$(document).on('change', '#importDrawingSummary', function () { chooseSummary(this.files && this.files[0]); });
		$(document).on('click', '#importDrawingIssueRows [data-override-accept]', function () { askReason(Number(this.getAttribute('data-override-accept'))); });
		$(document).on('click', '#importDrawingIssueRows [data-override-save]', function () { saveReason(Number(this.getAttribute('data-override-save'))); });
		$(document).on('keydown', '#importDrawingIssueRows [data-override-note]', function (event) {
			if (event.key === 'Enter') { event.preventDefault(); saveReason(Number(this.getAttribute('data-override-note'))); }
		});
		$(document).on('click', '#importDrawingIssueRows [data-override-remove]', function () { removeOverride(Number(this.getAttribute('data-override-remove'))); });
		$(document).on('click', '#importDrawingRefresh', function () { if (hasFile()) preview(); });
		$(document).on('change', '#importDrawingBudget', function () { if (hasFile()) preview(); });
		$(document).on('change', '#importDrawingRemove, #importDrawingVersion', updateConfirm);
		$(document).on('click', '#importDrawingConfirm', commit);
		$(document).on('click', '#importDrawingReceipt', receipt);
		$(document).on('click', '#importDrawingTagsDownload', downloadTagged);
		$(document).on('click', '#importDrawingHistoryRows [data-tag-import]', function () {
			$('#importDrawingTags').insertAfter('#importDrawingHistory');
			tagPanel(this.getAttribute('data-tag-import'));
		});
		$(document).on('click', '#importDrawingTypeRows [data-type-upload-button]', function () {
			$(this).siblings('input[data-type-upload]').trigger('click');
		});
		$(document).on('change', '#importDrawingTypeRows input[data-type-upload]', function () {
			uploadSpecSheet(this.getAttribute('data-type-upload'), this.files && this.files[0]);
		});
		$(document).on('show.bs.modal', '#importDrawingModal', function () {
			$('#importDrawingFile, #importDrawingPlan, #importDrawingSummary').val('');
			plan = null;
			reset();
			history();
		});
		// "New schedule from drawing" lands here with ?import=1 (WP 1.6).
		if (/[?&]import=1(&|$)/.test(window.location.search || '') && typeof $.fn.modal === 'function') {
			$(function () { $('#importDrawingModal').modal('show'); });
		}
	}

	return {
		choose: choose,
		choosePlan: choosePlan,
		chooseSummary: chooseSummary,
		renderIssues: renderIssues,
		overrides: function () { return state.overrides; },
		renderMarkups: renderMarkups,
		choices: choices,
		layerOptions: layerOptions,
		typeOptions: typeOptions,
		uploadSpecSheet: uploadSpecSheet,
		history: history,
		done: finished,
		tagPanel: tagPanel,
		tagViews: tagViews,
		save: function (blob, name) {
			var link = document.createElement('a');
			link.href = URL.createObjectURL(blob);
			link.download = name;
			document.body.appendChild(link);
			link.click();
			link.remove();
			setTimeout(function () { URL.revokeObjectURL(link.href); }, 0);
		},
	};
})();
