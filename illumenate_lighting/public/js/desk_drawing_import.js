// Draw-to-quote plan 2.8 and implementation plan WP 1.7: staff import a drawing (AutoCAD ilq/2 package,
// ASCII DXF, or a PDF marked up in Bluebeam Revu, Bluebeam WP5/WP6) from the schedule form, for design-services jobs and dealer jobs sent in by email. Same server
// path as the portal: a dry run with open choices, DXF layer styles and Types answered here, then an
// all-or-nothing import. An import into a dealer's schedule is recorded as made on the dealer's behalf.
// The server refuses users the CAD rollout does not include; values from the package are escaped.
// Fixture types (other manufacturers' fixtures drawn as blocks) are listed after the runs: one
// specification-only OTHER line each, quantity counted. Per type staff may keep the schedule's values,
// save the type to the dealer's library or upload a missing spec sheet (the portal upload pipeline);
// those answers travel as options.type_options. A PDF over 5 MB is uploaded first (the portal pipeline,
// not bound to the schedule) and sent as file_id; its markups report (counts by kind and page, ignored
// Subjects, reader issues) is shown escaped. Bluebeam phase 3: with a PDF staff may add Revu's Markups
// Summary (CSV or XML, sent inline) for the custom columns; checks and reader warnings can be accepted
// with a reason (ILOVERRIDE, options.overrides, kept with the import and applied again by the next
// preview); after the import the drawing schedule PDF and, for a Bluebeam PDF, the checked PDF are offered,
// with the tagged PDF and a Tags dialog choosing what its plan tags show (docs/CAD_TAG_VIEWS_PLAN.md).
(function () {
	var BASE = 'illumenate_lighting.illumenate_lighting.portal.drawing_import.';
	var UPLOAD = '/api/method/illumenate_lighting.illumenate_lighting.portal.files.upload';
	var INLINE_BYTES = 5 * 1024 * 1024;
	var MAX_PDF_BYTES = 20 * 1024 * 1024;
	var MAX_SUMMARY_BYTES = 20 * 1024 * 1024;
	var OUTPUT_METHOD = 'illumenate_lighting.illumenate_lighting.portal.bluebeam_output.';
	var OUTPUT = '/api/method/' + OUTPUT_METHOD;
	var SPEC_SHEET = {
		line: function () { return __('On the line'); },
		library: function () { return __('From the library'); },
		missing: function () { return __('Missing'); },
	};

	function esc(value) {
		return frappe.utils.escape_html(value === undefined || value === null ? '' : String(value));
	}

	// What a choice key reads as: kit options are namespaced "kit.<key>" so they never mix with the tape's.
	var CHOICE_LABELS = {
		'kit.finish': function () { return __('Kit finish'); },
		'kit.lens_appearance': function () { return __('Kit lens'); },
		'kit.mounting_method': function () { return __('Kit mounting'); },
		ip_rating: function () { return __('IP rating'); },
	};

	function choiceLabel(key) {
		return CHOICE_LABELS[key] ? CHOICE_LABELS[key]() : key;
	}

	function choiceInputs(row) {
		return (row.parts || []).map(function (part) {
			return (part.missing || []).map(function (key) {
				return '<input type="text" class="form-control input-xs mt-1" data-choice-run="' + esc(row.id) + '" data-choice-key="' +
					esc(key) + '" placeholder="' + esc(__('Choose {0}', [choiceLabel(key)])) + '">';
			}).join('');
		}).join('');
	}

	function groups(message) {
		return (message.choice_groups || []).filter(function (group) { return (group.runs || []).length > 1; }).map(function (group) {
			return '<div class="form-inline mb-2"><span class="mr-2">' + esc(__('{0}: {1} runs', [group.style || group.template, group.runs.length])) + '</span>' +
				(group.keys || []).map(function (item) {
					var runs = esc(JSON.stringify(group.runs));
					if ((item.values || []).length) {
						return '<select class="form-control input-xs mr-2" data-group-key="' + esc(item.key) + '" data-group-runs="' + runs + '"><option value="">' +
							esc(__('Choose {0}', [choiceLabel(item.key)])) + '</option>' + item.values.map(function (value) {
								return '<option value="' + esc(value) + '">' + esc(value) + '</option>';
							}).join('') + '</select>';
					}
					return '<input type="text" class="form-control input-xs mr-2" data-group-key="' + esc(item.key) + '" data-group-runs="' + runs +
						'" placeholder="' + esc(__('Choose {0}', [choiceLabel(item.key)])) + '">';
				}).join('') + '</div>';
		}).join('');
	}

	function layers(message) {
		var rows = (message.layers || []).map(function (layer) {
			return '<tr><td>' + esc(layer.layer) + '</td><td>' + esc(layer.runs) + '</td><td>' + esc(layer.preset || layer.template || '') +
				(layer.needs_preset ? ' <span class="text-warning">' + esc(__('needs a style')) + '</span>' : '') +
				'</td><td><input type="text" class="form-control input-xs" data-layer-preset="' + esc(layer.layer) + '" placeholder="' + esc(__('Preset name')) +
				'"></td><td><input type="text" class="form-control input-xs" data-layer-type="' + esc(layer.layer) + '" placeholder="' + esc(layer.fixture_type || '') +
				'"></td></tr>';
		}).join('');
		if (!rows) return '';
		return '<h6>' + esc(__('Layers and run styles')) + '</h6><table class="table table-sm table-bordered"><thead><tr><th>' +
			[__('Layer'), __('Runs'), __('Resolved style'), __('Preset'), __('Type')].map(esc).join('</th><th>') + '</th></tr></thead><tbody>' + rows + '</tbody></table>';
	}

	// Custom styles (made in CAD without a template): a preset name builds them; blank prices them as
	// custom lines for Sales.
	function customStyles(message) {
		var remembered = message.previous_style_map || {};
		var rows = (message.custom_styles || []).map(function (style) {
			return '<tr><td>' + esc(style.label) + ' (' + esc(style.code) + ')</td><td>' + esc(style.runs) +
				'</td><td><input type="text" class="form-control input-xs" data-custom-code="' + esc(style.code) + '" value="' +
				esc(style.mapped_to || remembered[style.code] || '') + '" placeholder="' + esc(__('Preset name, or blank for a custom line')) + '"></td></tr>';
		}).join('');
		if (!rows) return '';
		return '<h6>' + esc(__('Custom styles')) + '</h6><table class="table table-sm table-bordered"><thead><tr><th>' +
			[__('Custom style'), __('Runs'), __('Build as preset')].map(esc).join('</th><th>') + '</th></tr></thead><tbody>' + rows + '</tbody></table>';
	}

	// Styles built in AutoCAD without a preset: tick one to save it as a preset (CAD catalog plan WP5).
	function drawingStyles(message) {
		var rows = (message.drawing_styles || []).map(function (style) {
			if (style.saved_as) {
				return '<tr><td></td><td>' + esc(style.style || style.template) + '</td><td>' + esc((style.runs || []).length) + '</td><td colspan="3" class="text-muted">' +
					esc(__('Already saved as {0}', [style.saved_as])) + '</td></tr>';
			}
			var key = esc(style.key);
			return '<tr data-style-key="' + key + '"><td><input type="checkbox" data-style-save="' + key + '" aria-label="' + esc(__('Save {0} as a preset', [style.label])) +
				'"></td><td>' + esc(style.style || style.template) + '</td><td>' + esc((style.runs || []).length) +
				'</td><td><input type="text" maxlength="140" class="form-control input-xs" data-style-label="' + key + '" value="' + esc(style.label) +
				'"></td><td><input type="text" maxlength="24" class="form-control input-xs" data-style-code="' + key + '" value="' + esc(style.cad_code || '') +
				'"></td><td><select class="form-control input-xs" data-style-scope="' + key + '"><option value="mine">' + esc(__('Only me')) + '</option>' +
				(message.can_save_global ? '<option value="global">' + esc(__('Everyone (global)')) + '</option>' : '') + '</select></td></tr>';
		}).join('');
		if (!rows) return '';
		return '<h6>' + esc(__('Save styles from this drawing')) + '</h6><p class="text-muted small">' +
			esc(__('Styles built in AutoCAD from catalog templates. A ticked style is saved as a preset and comes with every CAD catalog downloaded from now on.')) +
			'</p><table class="table table-sm table-bordered"><thead><tr><th>' +
			[__('Save'), __('Style'), __('Runs'), __('Preset name'), __('Drawing code'), __('Who sees it')].map(esc).join('</th><th>') + '</th></tr></thead><tbody>' + rows + '</tbody></table>';
	}

	function sheets(message) {
		var source = message.source || {};
		var line = source.tool ? '<p class="text-muted">' + esc(__('Made with {0} {1}; scale: {2}', [source.tool, source.version || '', (message.scale || {}).status || ''])) + '</p>' : '';
		var rows = (message.sheets || []).map(function (sheet) {
			return '<tr><td>' + esc(sheet.label || sheet.id) + '</td><td>' + esc(sheet.status) + '</td><td>' + esc(sheet.used ? __('Yes') : __('No')) + '</td></tr>';
		}).join('');
		return line + (rows ? '<table class="table table-sm table-bordered"><thead><tr><th>' + [__('Sheet'), __('Scale'), __('Runs on it')].map(esc).join('</th><th>') +
			'</th></tr></thead><tbody>' + rows + '</tbody></table>' : '');
	}

	var KINDS = {
		run: function () { return __('Runs'); },
		fixture: function () { return __('Fixtures'); },
		room: function () { return __('Rooms'); },
		cabinet: function () { return __('Cabinets'); },
		psu: function () { return __('Power supplies'); },
		control: function () { return __('Controls'); },
		wire: function () { return __('Wires'); },
		jumper: function () { return __('Jumpers'); },
		feed: function () { return __('Feed points'); },
		other: function () { return __('Other'); },
	};

	function kindCounts(counts) {
		return Object.keys(counts || {}).sort().map(function (kind) {
			return __('{0}: {1}', [KINDS[kind] ? KINDS[kind]() : kind, counts[kind]]);
		}).join(' · ');
	}

	// A Bluebeam PDF's markups: per page what the reader found, the Subjects it ignored, its issues.
	function markups(message) {
		var report = message.markups;
		if (!report) return '';
		var rows = (report.pages || []).map(function (page) {
			return '<tr data-markup-page="' + esc(page.page) + '"><td>' + esc(page.label || __('Page {0}', [page.page])) + '</td><td>' + esc(page.scale || '') +
				'</td><td>' + esc(kindCounts(page.counts)) + '</td><td>' + esc(page.ignored || 0) + '</td></tr>';
		}).join('');
		var notes = (report.ignored || []).map(function (item) {
			return '<li data-markup-ignored>' + esc(__('Ignored on page {0}: {1} ({2})', [item.page, item.subject, item.count])) + '</li>';
		}).concat((report.issues || []).filter(function (issue) { return issue && issue.code !== 'BB_IGNORED_MARKUPS'; }).map(function (issue) {
			return '<li data-markup-issue="' + esc(issue.code) + '"><span class="indicator-pill ' + (issue.severity === 'error' ? 'red' : issue.severity === 'warning' ? 'orange' : 'blue') + '">' +
				esc(issue.severity) + '</span> ' + esc((issue.page ? __('Page {0}', [issue.page]) + ': ' : '') + (issue.text || '')) + '</li>';
		})).join('');
		var read = report.summary;
		var summaryLine = read ? ' ' + __('Markups Summary {0}: {1} of {2} rows matched, {3} not matched.', [read.file || '', read.matched || 0, read.rows || 0, read.unmatched || 0]) : '';
		return '<h6>' + esc(__('Markups')) + '</h6><p class="text-muted small">' + esc(__('Read with the Bluebeam kit {0}: {1}', [report.kit_version || '', kindCounts(report.counts)]) + summaryLine) +
			'</p><table class="table table-sm table-bordered"><thead><tr><th>' + [__('Page'), __('Scale'), __('ilLumenate markups'), __('Ignored')].map(esc).join('</th><th>') +
			'</th></tr></thead><tbody>' + rows + '</tbody></table>' + (notes ? '<ul class="small list-unstyled">' + notes + '</ul>' : '');
	}

	// Checks and reader warnings; Accept asks for a reason and the preview runs again with it.
	function issues(message) {
		var rows = (message.issues || []).map(function (issue, index) {
			if (!issue || !issue.code) return '';
			var accepted = issue.accepted !== null && issue.accepted !== undefined;
			var action = accepted
				? '<span class="text-success" data-issue-accepted>' + esc(__('Accepted: {0}', [issue.accepted || __('in the drawing')])) + '</span>' +
					(issue.accepted ? ' <button type="button" class="btn btn-link btn-xs" data-override-remove="' + index + '">' + esc(__('Undo')) + '</button>' : '')
				: issue.can_accept ? '<button type="button" class="btn btn-link btn-xs" data-override-accept="' + index + '">' + esc(__('Accept')) + '</button>' : '';
			return '<li data-issue-code="' + esc(issue.code) + '" data-issue-ref="' + esc(issue.ref || '') + '"><span class="indicator-pill ' +
				(issue.severity === 'error' ? 'red' : 'orange') + '">' + esc(issue.severity) + '</span> ' +
				esc(__('{0} on {1}: {2}', [issue.code, issue.ref || '', issue.text || ''])) + ' ' + action + '</li>';
		}).join('');
		if (!rows) return '';
		return '<h6>' + esc(__('Checks')) + '</h6><ul class="small list-unstyled">' + rows + '</ul>';
	}

	// The downloads made from an import (portal/bluebeam_output.py), as escaped links.
	function outputs(message) {
		if (!message || !message.import) return '';
		var query = '?cad_import=' + encodeURIComponent(String(message.import));
		var links = ['<a data-output="schedule" href="' + esc(OUTPUT + 'download_drawing_schedule_pdf' + query) + '">' + esc(__('Download the drawing schedule (PDF)')) + '</a>'];
		if (message.source_tool === 'bluebeam') {
			links.push('<a data-output="checked" href="' + esc(OUTPUT + 'download_checked_pdf' + query) + '">' + esc(__('Download the checked PDF')) + '</a>');
			links.push('<a data-output="tags" href="#" data-cad-import="' + esc(message.import) + '">' + esc(__('Tags on the PDF...')) + '</a>');
		}
		return links.join(' · ');
	}

	// The Tags dialog's fields for get_tag_views' DATA: a view per kind (kinds the drawing has), per
	// schedule Type ("Drawing default" first; Standard and Full kept as words) and single tags as text.
	function tagFields(data) {
		var views = data.views || {};
		var runPresets = [];
		function options(presets, current, rule) {
			var list = rule ? [{ label: __('Drawing default'), value: '' }] : [];
			presets.forEach(function (preset) {
				var value = rule && preset.label === 'Standard' ? 'standard' : rule && preset.label === 'Full' ? 'full' : preset.view;
				list.push({ label: __(preset.label), value: value });
			});
			current = current || '';
			if (!list.some(function (item) { return item.value === current; })) list.push({ label: __('Custom') + ': ' + current, value: current });
			return list;
		}
		var fields = [];
		(data.kinds || []).forEach(function (kind) {
			if (kind.kind === 'RUN') runPresets = kind.presets || [];
			if (!(kind.ids || []).length) return;
			var current = (views.kinds || {})[kind.kind] || '';
			fields.push({ fieldname: 'kind_' + kind.kind, fieldtype: 'Select', label: __(kind.label), options: options(kind.presets || [], current, false), default: current });
		});
		if ((data.types || []).length) fields.push({ fieldtype: 'Section Break', label: __('Schedule Types') });
		(data.types || []).forEach(function (code, index) {
			var current = (views.types || {})[code] || '';
			fields.push({ fieldname: 'type_' + index, fieldtype: 'Select', label: __('Type {0}', [code]), options: options(runPresets, current, true), default: current });
		});
		var objects = views.objects || {};
		fields.push({ fieldtype: 'Section Break' });
		fields.push({
			fieldname: 'objects', fieldtype: 'Small Text', label: __('Single tags'),
			description: __('One per line, for example L1-02: type, length. Fields: id, type, style, length, part, runs, rating, access, load, model; or full, none, standard.'),
			default: Object.keys(objects).sort().map(function (key) { return key + ': ' + objects[key]; }).join('\n'),
		});
		return fields;
	}

	// The views ({kinds, types, objects}) of the Tags dialog's VALUES.
	function tagViewsFrom(values, data) {
		var result = { kinds: {}, types: {}, objects: {} };
		(data.kinds || []).forEach(function (kind) {
			if (values['kind_' + kind.kind]) result.kinds[kind.kind] = values['kind_' + kind.kind];
		});
		(data.types || []).forEach(function (code, index) {
			if (values['type_' + index]) result.types[code] = values['type_' + index];
		});
		String(values.objects || '').split(/\r?\n/).forEach(function (line) {
			var at = line.indexOf(':');
			if (at < 1) return;
			var key = line.slice(0, at).trim();
			var view = line.slice(at + 1).split(',').map(function (part) { return part.trim().toLowerCase(); }).filter(Boolean).join(',');
			if (key && view) result.objects[key] = view;
		});
		return result;
	}

	function tagsDialog(name) {
		frappe.call({
			method: OUTPUT_METHOD + 'get_tag_views',
			type: 'GET',
			args: { cad_import: name },
			callback: function (r) {
				var data = r.message || {};
				var dialog = new frappe.ui.Dialog({
					title: __('Tags on the PDF ({0})', [name]),
					fields: tagFields(data),
					primary_action_label: __('Save and download the tagged PDF'),
					primary_action: function (values) {
						frappe.call({
							method: OUTPUT_METHOD + 'save_tag_views',
							type: 'POST',
							args: { cad_import: name, views: JSON.stringify(tagViewsFrom(values, data)) },
							callback: function () {
								dialog.hide();
								window.open(OUTPUT + 'download_tagged_pdf?cad_import=' + encodeURIComponent(name));
							},
						});
					},
				});
				dialog.show();
			},
		});
	}

	$(document).on('click', 'a[data-output="tags"]', function (event) {
		event.preventDefault();
		tagsDialog(this.getAttribute('data-cad-import'));
	});

	// Overrides with ISSUE accepted for NOTE (one per code and ref), or without it when NOTE is null.
	function withOverride(list, issue, note) {
		var kept = (list || []).filter(function (item) { return !(item.code === issue.code && item.ref === issue.ref); });
		return note === null ? kept : kept.concat([{ code: issue.code, ref: issue.ref, note: note }]);
	}

	function checkbox(attribute, code, label, checked) {
		return '<label class="small d-block mb-0"><input type="checkbox" ' + attribute + '="' + esc(code) + '"' + (checked ? ' checked' : '') + '> ' + esc(label) + '</label>';
	}

	function typeCount(type) {
		var rooms = (type.rooms || []).filter(function (room) { return room && room.count; }).map(function (room) {
			return __('{0}: {1}', [room.room || __('No room'), room.count]);
		});
		if (!rooms.length) return esc(type.count);
		return '<details title="' + esc(rooms.join(' · ')) + '"><summary>' + esc(type.count) + '</summary><ul class="list-unstyled small mb-0">' +
			rooms.map(function (text) { return '<li>' + esc(text) + '</li>'; }).join('') + '</ul></details>';
	}

	function typeChanges(type, before) {
		var changes = (type.changes || []).map(function (change) {
			return '<li>' + esc(__('{0}: schedule "{1}", drawing "{2}"', [change.label || change.field,
				change.line === undefined || change.line === null ? '' : change.line, change.drawing === undefined || change.drawing === null ? '' : change.drawing])) + '</li>';
		}).join('');
		return (changes ? '<ul class="small mb-1">' + changes + '</ul>' : '') + checkbox('data-type-keep', type.code, __('Keep schedule values'), before.keep_portal_values);
	}

	function typeSpecSheet(type, before, uploads) {
		var sheet = type.spec_sheet || {};
		var html = esc((SPEC_SHEET[sheet.state] || SPEC_SHEET.missing)()) + (sheet.file_name ? '<div class="text-muted small">' + esc(sheet.file_name) + '</div>' : '');
		if (sheet.state === 'library') return html;
		var upload = uploads[type.code];
		html += '<input type="file" class="form-control input-xs mt-1" accept=".pdf,.jpg,.jpeg,.png,.heic,.heif" data-type-upload="' + esc(type.code) +
			'" aria-label="' + esc(__('Spec sheet for {0}', [type.code])) + '">';
		if (upload) {
			html += '<div class="text-success small">' + esc(__('Uploaded {0}', [upload.file_name])) + '</div>';
			if (upload.had_line) html += checkbox('data-type-replace', type.code, __("Replace the line's spec sheet"), before.replace_spec_sheet);
		}
		return html;
	}

	function typeLibrary(type, before) {
		var library = type.library;
		if (!library) return checkbox('data-type-save', type.code, __("Save to the dealer's library"), before.save_to_library);
		return esc(__('From library v{0}', [library.version])) + (library.code && library.code !== type.code ? ' <span class="text-muted">' + esc(library.code) + '</span>' : '') +
			(Number(library.latest_version) > Number(library.version) ? '<div class="text-warning small">' + esc(__('newer v{0} available', [library.latest_version])) + '</div>' : '');
	}

	function types(message, previous, uploads) {
		var rows = (message.fixture_types || []).filter(function (type) { return type && type.code; }).map(function (type) {
			var before = (previous || {})[type.code] || {};
			return '<tr data-type-code="' + esc(type.code) + '"><td>' + esc(type.code) +
				(type.base ? '<div class="text-muted small">' + esc(__('variant of {0}', [type.base])) + '</div>' : '') +
				(type.location ? '<div class="text-muted small">' + esc(type.location) + '</div>' : '') +
				'</td><td>' + esc(type.summary || '') + (type.description ? '<div class="text-muted small">' + esc(type.description) + '</div>' : '') +
				'</td><td>' + typeCount(type) + '</td><td>' + esc(type.action || '') + (type.action === 'update' ? typeChanges(type, before) : '') +
				'</td><td>' + esc(type.status || '') + (type.messages || []).filter(Boolean).map(function (text) { return '<div class="small">' + esc(text) + '</div>'; }).join('') +
				'</td><td>' + typeSpecSheet(type, before, uploads || {}) + '</td><td>' + typeLibrary(type, before) + '</td></tr>';
		}).join('');
		if (!rows) return '';
		return '<h6>' + esc(__('Fixture types')) + '</h6><p class="text-muted small">' +
			esc(__('Other manufacturers\' fixtures drawn as blocks: one specification-only line per type, quantity counted from the drawing.')) +
			'</p><div class="table-responsive"><table class="table table-sm table-bordered"><thead><tr><th>' +
			[__('Type'), __('Product'), __('Count'), __('Change'), __('Status'), __('Spec sheet'), __('Library')].map(esc).join('</th><th>') +
			'</th></tr></thead><tbody>' + rows + '</tbody></table></div>';
	}

	function table(message, previous, uploads) {
		var rows = (message.rows || []).concat(message.other_lines || [], message.removals || []);
		var body = rows.map(function (row) {
			return '<tr><td>' + esc(row.id) + '</td><td>' + esc(row.fixture_type) + '</td><td>' + esc(row.style || row.summary || row.family) +
				'</td><td>' + esc(row.drawn_length_in) + '</td><td>' + esc(row.server_length_in) + '</td><td>' + esc(row.action) +
				'</td><td>' + esc(row.status) + '</td><td>' + esc(((row.watts != null && row.kind !== 'group') ? [__('{0} W', [row.watts])] : []).concat(row.messages || []).join(' · ')) + (row.status === 'needs_choice' ? choiceInputs(row) : '') + '</td></tr>' +
				// A multi-run group is one line; its runs (a stacked run once per copy) follow it.
				(row.members || []).map(function (member) {
					return '<tr class="text-muted"><td></td><td>' + esc(member.label) + '</td><td>' + esc(member.run || '') + '</td><td>' +
						esc(member.drawn_length_in) + '</td><td>' + esc(member.server_length_in) + '</td><td></td><td></td><td>' +
						esc(__('{0} W on {1} circuit(s)', [member.watts, member.circuits])) + '</td></tr>';
				}).join('');
		}).join('');
		var budget = !message.budget ? [] : [message.budget_runs
			? __('Budget quote: {0} run(s) or group(s) quoted without power supplies. Design power before the final quote.', [message.budget_runs])
			: __('Budget quote: power and control problems are warnings.')];
		var warnings = budget.concat(message.warnings || [], message.blocking || []).map(function (text) {
			return '<div class="alert alert-warning">' + esc(text) + '</div>';
		}).join('');
		var counts = message.counts || {};
		return warnings + sheets(message) + markups(message) + issues(message) + layers(message) + customStyles(message) + drawingStyles(message) + groups(message) + '<p>' + esc(__('{0} ready, {1} need a choice, {2} with errors; {3} to add, {4} to update, {5} unchanged, {6} to remove.',
			[counts.ok || 0, counts.needs_choice || 0, counts.error || 0, counts.add || 0, counts.update || 0, counts.unchanged || 0, counts.remove || 0])) +
			'</p><div class="table-responsive"><table class="table table-sm table-bordered"><thead><tr><th>' +
			[__('Run'), __('Type'), __('Style'), __('Drawn (in)'), __('Built (in)'), __('Change'), __('Status'), __('Details')].map(esc).join('</th><th>') +
			'</th></tr></thead><tbody>' + body + '</tbody></table></div>' + types(message, previous, uploads);
	}

	function typeOptions($wrapper, uploads) {
		var options = {};
		$wrapper.find('tr[data-type-code]').each(function () {
			var code = this.getAttribute('data-type-code');
			var keep = !!$(this).find('input[data-type-keep]').prop('checked');
			var save = !!$(this).find('input[data-type-save]').prop('checked');
			var upload = (uploads || {})[code] || null;
			var replace = !!(upload && $(this).find('input[data-type-replace]').prop('checked'));
			if (!keep && !save && !upload) return;
			options[code] = { keep_portal_values: keep, save_to_library: save, spec_sheet_file_id: upload ? upload.file_id : null, replace_spec_sheet: replace };
		});
		return options;
	}

	// The portal's upload pipeline, attached to the schedule; resolves with the file id.
	function uploadSpecSheet(file, schedule) {
		if (window.PortalUploads && window.PortalUploads.upload) {
			return window.PortalUploads.upload(file, 'ilL-Project-Fixture-Schedule', schedule).then(function (receipt) { return receipt.file_id; });
		}
		var body = new FormData();
		body.append('file', file);
		body.append('parent_type', 'ilL-Project-Fixture-Schedule');
		body.append('parent_name', schedule);
		return fetch(UPLOAD, { method: 'POST', credentials: 'same-origin', headers: { 'X-Frappe-CSRF-Token': frappe.csrf_token }, body: body })
			.then(function (response) { return response.json().catch(function () { return {}; }); })
			.then(function (result) {
				var message = result.message || {};
				if (!message.success || !message.file_id) throw new Error(__('The spec sheet could not be uploaded.'));
				return message.file_id;
			});
	}

	// A marked-up PDF too large to send inline: a private upload of the user's, not bound to the schedule.
	function uploadDrawing(file) {
		if (window.PortalUploads && window.PortalUploads.upload) {
			return window.PortalUploads.upload(file).then(function (receipt) { return receipt.file_id; });
		}
		var body = new FormData();
		body.append('file', file);
		return fetch(UPLOAD, { method: 'POST', credentials: 'same-origin', headers: { 'X-Frappe-CSRF-Token': frappe.csrf_token }, body: body })
			.then(function (response) { return response.json().catch(function () { return {}; }); })
			.then(function (result) {
				var message = result.message || {};
				if (!message.success || !message.file_id) throw new Error(__('The PDF could not be uploaded.'));
				return message.file_id;
			});
	}

	// The file as the server reads it: inline base64 content, or a large PDF's upload id.
	function fileArgs(state) {
		var args = state.file_id ? { file_id: state.file_id } : { content: state.content };
		if (state.summary && /\.pdf$/i.test(state.filename || '')) {
			args.summary_content = state.summary.content;
			args.summary_filename = state.summary.filename;
		}
		return args;
	}

	// The options a request carries: the dialog's answers and, once staff accepted or took back a check,
	// the whole override list (until then the server applies the last import's overrides itself).
	function requestOptions(options, state) {
		var result = Object.assign({}, options || {});
		if (state.overrides && state.overridesTouched) result.overrides = state.overrides;
		// A budget import: power and controls are designed later, so they never stop the import.
		if (state.budget) result.budget = 1;
		return result;
	}

	function collect($wrapper, uploads) {
		var chosen = {};
		$wrapper.find('[data-group-key]').each(function () {
			var value = String(this.value || '').trim();
			if (!value) return;
			var key = this.getAttribute('data-group-key');
			JSON.parse(this.getAttribute('data-group-runs') || '[]').forEach(function (run) {
				chosen[run] = chosen[run] || {};
				chosen[run][key] = value;
			});
		});
		$wrapper.find('input[data-choice-run]').each(function () {
			var value = String(this.value || '').trim();
			if (!value) return;
			var run = this.getAttribute('data-choice-run');
			chosen[run] = chosen[run] || {};
			chosen[run][this.getAttribute('data-choice-key')] = value;
		});
		var options = { presets: {}, types: {}, style_map: {} };
		$wrapper.find('[data-custom-code]').each(function () { if (this.value.trim()) options.style_map[this.getAttribute('data-custom-code')] = this.value.trim(); });
		$wrapper.find('[data-layer-preset]').each(function () { if (this.value.trim()) options.presets[this.getAttribute('data-layer-preset')] = this.value.trim(); });
		$wrapper.find('[data-layer-type]').each(function () { if (this.value.trim()) options.types[this.getAttribute('data-layer-type')] = this.value.trim(); });
		var typed = typeOptions($wrapper, uploads);
		if (Object.keys(typed).length) options.type_options = typed;
		var styles = [];
		$wrapper.find('tr[data-style-key]').each(function () {
			var $row = $(this);
			if (!$row.find('input[data-style-save]').prop('checked')) return;
			styles.push({
				key: this.getAttribute('data-style-key'),
				label: String($row.find('input[data-style-label]').val() || '').trim(),
				cad_code: String($row.find('input[data-style-code]').val() || '').trim(),
				shared: false,
				global: $row.find('select[data-style-scope]').val() === 'global',
			});
		});
		if (styles.length) options.save_styles = styles;
		return { choices: chosen, options: options };
	}

	function readFile(file, done) {
		var reader = new FileReader();
		reader.onload = function () {
			var text = String(reader.result || '');
			done(text.slice(text.indexOf(',') + 1));
		};
		reader.readAsDataURL(file);
	}

	function open(frm) {
		var state = { filename: null, content: null, file_id: null, preview: null, plan: '', uploads: {}, uploading: 0, summary: null, overrides: null };
		function show(previous) {
			dialog.fields_dict.preview.$wrapper.html(state.preview ? table(state.preview, previous, state.uploads) : '');
		}
		var dialog = new frappe.ui.Dialog({
			title: __('Import Drawing'),
			size: 'extra-large',
			fields: [
				{ fieldtype: 'HTML', fieldname: 'picker' },
				{
					fieldtype: 'Check',
					fieldname: 'budget',
					label: __('Budget quote (power and controls designed later)'),
					description: __('Supplies are still estimated, but a run or group whose supplies cannot be planned yet is quoted without them, and power and control problems are warnings. Import again without this once the system is designed.'),
					onchange: function () {
						state.budget = !!dialog.get_value('budget');
						if (state.content || state.file_id) preview();
					},
				},
				{ fieldtype: 'Check', fieldname: 'confirm_removals', label: __('Remove lines whose runs are no longer in the drawing') },
				{ fieldtype: 'Check', fieldname: 'new_version', label: __('Import into a new version (locked or quoted schedule)') },
				{ fieldtype: 'HTML', fieldname: 'preview' },
			],
			primary_action_label: __('Import'),
			primary_action: function (values) {
				if (!state.preview) return;
				if (state.uploading) { frappe.msgprint(esc(__('Wait for the spec sheet upload to finish.'))); return; }
				var answers = collect(dialog.fields_dict.preview.$wrapper, state.uploads);
				frappe.call({
					method: BASE + 'commit_drawing_import',
					args: Object.assign({
						schedule: frm.doc.name,
						filename: state.filename,
						expected_modified: frm.doc.modified,
						choices: JSON.stringify(answers.choices),
						options: JSON.stringify(requestOptions(answers.options, state)),
						plan_pdf: state.plan,
						confirm_removals: values.confirm_removals ? 1 : 0,
						new_version: values.new_version ? 1 : 0,
					}, fileArgs(state)),
					freeze: true,
					callback: function (r) {
						var message = r.message || {};
						if (!message.success) {
							if (message.rows) {
								state.preview = Object.assign({}, state.preview, { rows: message.rows, counts: message.counts }, message.fixture_types ? { fixture_types: message.fixture_types } : {});
								show(answers.options.type_options);
							}
							frappe.msgprint(esc(message.error || __('Could not import the drawing.')));
							return;
						}
						dialog.hide();
						frappe.show_alert({ message: __('Drawing imported ({0})', [message.import]), indicator: 'green' });
						if ((message.saved_styles || []).length) {
							frappe.show_alert({ message: __('{0} style(s) saved as presets', [message.saved_styles.length]), indicator: 'blue' });
						}
						if ((message.style_warnings || []).length) frappe.msgprint(message.style_warnings.map(esc).join('<br>'));
						frappe.msgprint({ title: __('Drawing imported ({0})', [message.import]), message: outputs(message) });
						if (message.schedule && message.schedule !== frm.doc.name) frappe.set_route('Form', frm.doctype, message.schedule);
						else frm.reload_doc();
					},
				});
			},
			secondary_action_label: __('Update preview'),
			secondary_action: function () { if (state.content || state.file_id) preview(); },
		});

		function preview() {
			var answers = state.preview ? collect(dialog.fields_dict.preview.$wrapper, state.uploads) : { choices: {}, options: {} };
			frappe.call({
				method: BASE + 'preview_drawing_import',
				args: Object.assign({
					schedule: frm.doc.name,
					filename: state.filename,
					choices: JSON.stringify(answers.choices),
					options: JSON.stringify(requestOptions(answers.options, state)),
				}, fileArgs(state)),
				freeze: true,
				callback: function (r) {
					state.preview = r.message || null;
					if (state.preview) state.overrides = (state.preview.overrides || []).slice();
					show(answers.options.type_options);
				},
			});
		}

		dialog.fields_dict.preview.$wrapper.on('change', 'input[data-type-upload]', function () {
			var code = this.getAttribute('data-type-upload');
			var file = this.files && this.files[0];
			if (!file) return;
			var previous = collect(dialog.fields_dict.preview.$wrapper, state.uploads).options.type_options;
			// Replace is offered only when the line had its own spec sheet before this upload.
			var type = ((state.preview || {}).fixture_types || []).filter(function (row) { return row && row.code === code; })[0] || {};
			var hadLine = !!(state.uploads[code] && state.uploads[code].had_line) || (type.action !== 'add' && (type.spec_sheet || {}).state === 'line');
			state.uploading += 1;
			uploadSpecSheet(file, frm.doc.name).then(function (id) {
				state.uploads[code] = { file_id: id, file_name: file.name, had_line: hadLine };
			}, function (error) {
				frappe.msgprint(esc((error && error.message) || __('The spec sheet could not be uploaded.')));
			}).then(function () {
				state.uploading -= 1;
				show(Object.assign({}, previous, collect(dialog.fields_dict.preview.$wrapper, state.uploads).options.type_options));
			});
		});

		dialog.fields_dict.preview.$wrapper.on('click', '[data-override-accept]', function () {
			var issue = ((state.preview || {}).issues || [])[Number(this.getAttribute('data-override-accept'))];
			if (!issue) return;
			frappe.prompt(
				{ fieldname: 'note', fieldtype: 'Small Text', label: __('Why {0} is acceptable', [issue.code]), reqd: 1 },
				function (values) {
					var note = String(values.note || '').replace(/\s+/g, ' ').trim();
					if (note.length < 3) { frappe.msgprint(esc(__('Give a reason of at least 3 characters.'))); return; }
					state.overrides = withOverride(state.overrides, issue, note);
					state.overridesTouched = true;
					preview();
				},
				__('Accept {0}', [issue.code])
			);
		});
		dialog.fields_dict.preview.$wrapper.on('click', '[data-override-remove]', function () {
			var issue = ((state.preview || {}).issues || [])[Number(this.getAttribute('data-override-remove'))];
			if (!issue) return;
			state.overrides = withOverride(state.overrides, issue, null);
			state.overridesTouched = true;
			preview();
		});

		var input = $('<input type="file" accept=".json,.ilq,.dxf,.pdf,application/json,application/pdf" class="form-control">');
		var summary = $('<input type="file" accept=".csv,.xml,.txt,text/csv,application/xml,text/xml" class="form-control">');
		var summaryWrap = $('<div class="mt-2" hidden>').append($('<label>').text(__('Markups Summary (CSV or XML) — optional')), summary);
		var plan = $('<input type="file" accept=".pdf,application/pdf" class="form-control mt-2">');
		dialog.fields_dict.picker.$wrapper.empty().append(
			$('<label>').text(__('Drawing package (.ilq.json), ASCII DXF or Bluebeam PDF')), input, summaryWrap,
			$('<label class="mt-2">').text(__('Plotted plan (PDF, optional)')), plan
		);
		summary.on('change', function () {
			var file = this.files && this.files[0];
			state.summary = null;
			if (!file) { if (state.content || state.file_id) preview(); return; }
			if (!/\.(csv|xml|txt)$/i.test(file.name) || file.size > MAX_SUMMARY_BYTES) {
				frappe.msgprint(esc(__('Upload the Markups Summary as the CSV or XML file Revu exports, under 20 MB.')));
				return;
			}
			readFile(file, function (content) {
				state.summary = { filename: file.name, content: content };
				if (state.content || state.file_id) preview();
			});
		});
		input.on('change', function () {
			var file = this.files && this.files[0];
			if (!file) return;
			state.preview = null;
			state.uploads = {};
			state.content = null;
			state.file_id = null;
			state.overrides = null;
			state.overridesTouched = false;
			summaryWrap.prop('hidden', !/\.pdf$/i.test(file.name));
			if (/\.pdf$/i.test(file.name) && file.size > INLINE_BYTES) {
				if (file.size > MAX_PDF_BYTES) { frappe.msgprint(esc(__('The PDF is larger than 20 MB.'))); return; }
				uploadDrawing(file).then(function (id) {
					state.filename = file.name;
					state.file_id = id;
					preview();
				}, function (error) {
					frappe.msgprint(esc((error && error.message) || __('The PDF could not be uploaded.')));
				});
				return;
			}
			readFile(file, function (content) {
				state.filename = file.name;
				state.content = content;
				preview();
			});
		});
		plan.on('change', function () {
			var file = this.files && this.files[0];
			state.plan = '';
			if (file) readFile(file, function (content) { state.plan = content; });
		});
		dialog.show();
	}

	window.DeskDrawingImport = {
		table: table,
		collect: collect,
		markups: markups,
		issues: issues,
		outputs: outputs,
		tagFields: tagFields,
		tagViewsFrom: tagViewsFrom,
		withOverride: withOverride,
		requestOptions: requestOptions,
		fileArgs: fileArgs,
	};

	frappe.ui.form.on('ilL-Project-Fixture-Schedule', {
		refresh: function (frm) {
			if (frm.is_new() || !frappe.user.has_role('System Manager') && !frappe.user.has_role('ilL Applications Engineer') && !frappe.user.has_role('Sales User')) return;
			frm.add_custom_button(__('Import Drawing'), function () { open(frm); }, __('CAD'));
		},
	});
})();
