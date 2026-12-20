/**
 * LED Sheet Configurator (scoped IllConfigurator.LedSheet)
 *
 * Drives templates/includes/configurator_led_sheet_form.html on the portal
 * LED Sheet page and inside the desk Quotation / Sales Order dialog.
 *
 *   options    → template data embedded by the include (portal.get_led_sheet_templates)
 *   calculate  → led_sheet_configurator.validate_sheet_configuration
 *   save       → led_sheet_configurator.save_sheet_configuration (portal page,
 *                 + portal.add_schedule_line for a new line)
 *                 or context.saveHandler(payload) (desk dialog →
 *                 desk_configurator.build_configured_line)
 *
 * All DOM lookups use `this.$()` (scoped to the configurator root) so several
 * instances can coexist.
 *
 * context: templates (optional; else read from the embedded JSON), existing
 *          (ilL-Configured-LED-Sheet dict to pre-fill), schedule_name,
 *          project_name, line_idx, can_save, show_pricing, saveHandler
 */
(function (root) {
	'use strict';

	if (!root.IllConfigurator) {
		console.error('shared_configurator.js must load before led_sheet_steps.js');
		return;
	}

	var Base = root.IllConfigurator.Base;
	var escapeHtml = root.IllConfigurator.escapeHtml;
	var SHEET_API = 'illumenate_lighting.illumenate_lighting.api.led_sheet_configurator.';
	var PORTAL = 'illumenate_lighting.illumenate_lighting.api.portal.';

	// option_type on ilL-Child-LED-Sheet-Allowed-Option → field / select id.
	var OPTION_FIELDS = [
		{ type: 'CCT',                field: 'sheet_cct',         select: '#sheetCct',         label: __('CCT') },
		{ type: 'Output Level',       field: 'sheet_output',      select: '#sheetOutput',      label: __('Output Level') },
		{ type: 'Environment Rating', field: 'sheet_environment', select: '#sheetEnvironment', label: __('Environment') },
		{ type: 'Mounting',           field: 'sheet_mounting',    select: '#sheetMounting',    label: __('Mounting') },
		{ type: 'Finish',             field: 'sheet_finish',      select: '#sheetFinish',      label: __('Finish') }
	];
	// The panel spec is not a buyer step: it follows from CCT, output and environment.
	var STEPS = ['template', 'CCT', 'Output Level', 'Environment Rating', 'Mounting', 'Finish', 'coverage', 'spec'];

	function specTokens(spec) {
		return String(spec.item || spec.name || '').toUpperCase().split('-').filter(Boolean);
	}

	// Mirrors led_sheet_math.match_sheet_specs; the server derivation is authoritative.
	function matchSpecs(specs, options, choices) {
		var remaining = specs.slice();
		Object.keys(choices).forEach(function (type) {
			var choice = choices[type];
			if (!choice.value) return;
			var code = String(choice.code || '').trim().toUpperCase();
			if (type === 'CCT') {
				remaining = remaining.filter(function (s) { return !s.cct || s.cct === choice.value; });
			}
			var codes = options.filter(function (o) { return o.option_type === type; })
				.map(function (o) { return String(o.option_code || '').trim().toUpperCase(); })
				.filter(Boolean);
			var encoded = specs.some(function (s) {
				var tokens = specTokens(s);
				return codes.some(function (c) { return tokens.indexOf(c) >= 0; });
			});
			if (code && encoded) {
				remaining = remaining.filter(function (s) { return specTokens(s).indexOf(code) >= 0; });
			}
		});
		return remaining;
	}

	function money(v) { return '$' + Number(v || 0).toFixed(2); }
	function num(v, d) { return Number(v || 0).toFixed(d === undefined ? 2 : d); }

	function LedSheet(rootEl, context) {
		Base.call(this, rootEl, context);
		this.$root.addClass('ill-configurator ill-configurator-sheet');
		this.templates = (context && context.templates) || null;
		this.template = null;
		this.spec = null;
		this.lastResult = null;
		this.scheduleTarget = null;
		this.templatePicker = null;
	}
	LedSheet.prototype = Object.create(Base.prototype);
	LedSheet.prototype.constructor = LedSheet;

	// ────────────────────────────────────────────────────────────────
	// Lifecycle
	// ────────────────────────────────────────────────────────────────
	LedSheet.prototype.init = function () {
		var self = this;
		if (!this.templates) this.templates = this._readEmbeddedTemplates();
		this._bindEvents();

		var $select = this.$('#sheetTemplate');
		if (root.IllConfigurator.renderTemplateCards && this.$('#sheetTemplatePicker').length) {
			this.templatePicker = root.IllConfigurator.renderTemplateCards({
				$container: this.$('#sheetTemplatePicker'),
				$select: $select
			});
		}
		if (!this._usesSaveHandler()) {
			this.scheduleTarget = root.IllConfigurator.bindScheduleContext({
				instance: this,
				context: this.context,
				onChange: function () { self._updateButtons(); }
			});
		}

		var existing = this.context.existing || null;
		var request = this.context.initial_request;
		if (request) {
			var s = request.selections || {}, options = s.options || {};
			if (typeof options === 'string') options = JSON.parse(options);
			existing = Object.assign({}, existing || {}, { sheet_template: s.template || request.template, sheet_spec: s.spec, include_power_supply: s.include_power_supply });
			['CCT', 'Output Level', 'Environment Rating', 'Mounting', 'Finish'].forEach(function (type) {
				var field = {'CCT': 'selected_cct', 'Output Level': 'selected_output_level', 'Environment Rating': 'selected_environment_rating', 'Mounting': 'selected_mounting', 'Finish': 'selected_finish'}[type];
				existing[field] = options[type];
			});
		}
		if (existing && existing.sheet_template) {
			$select.val(existing.sheet_template);
			this._onTemplateSelected(existing.sheet_template, existing);
			if (this.templatePicker) this.templatePicker.refresh();
		} else if ($select.val()) {
			setTimeout(function () { $select.trigger('change'); }, 0);
		}
	};

	LedSheet.prototype.exportRequest = function () {
		var selections = this._gatherAllSelections();
		return {family: 'LED Sheet', template: selections.template, selections: selections};
	};
	LedSheet.prototype.restoreGeometry = function (geometry) {
		var self = this;
		['width', 'height'].forEach(function (axis) {
			var key = 'coverage_' + axis, prefix = axis === 'width' ? '#coverageWidth' : '#coverageHeight';
			self.$(prefix + 'Value').val(geometry[key + '_value'] == null ? geometry[key + '_ft'] : geometry[key + '_value']);
			self.$(prefix + 'Unit').val(geometry[key + '_unit'] || 'ft');
		});
		this._afterChange();
	};

	LedSheet.prototype._usesSaveHandler = function () {
		return typeof this.context.saveHandler === 'function';
	};

	LedSheet.prototype._readEmbeddedTemplates = function () {
		var $data = this.$('script.ill-sheet-templates').first();
		if ($data.length) {
			try { return JSON.parse($data.text() || '[]'); } catch (_) { /* fall through */ }
		}
		return root.ILL_LED_SHEET_TEMPLATES || [];
	};

	LedSheet.prototype._bindEvents = function () {
		var self = this;

		this.$('#sheetTemplate').on('change' + '.' + self.instanceId, function () {
			self._onTemplateSelected($(this).val());
		});

		this.$root.on('click' + '.' + self.instanceId, '.pill-selector .pill', function (e) {
			e.preventDefault();
			var $pill = $(this);
			var $selector = $pill.closest('.pill-selector');
			var $select = $pill.closest('.config-section').find('select[name="' + $selector.data('field') + '"]').first();
			$selector.find('.pill').removeClass('active');
			$pill.addClass('active');
			if ($select.length) $select.val(String($pill.attr('data-value'))).trigger('change');
		});
		this.$root.on('change' + '.' + self.instanceId, 'select.select-fallback', function () {
			var $select = $(this);
			var $selector = $select.closest('.config-section').find('.pill-selector[data-field="' + $select.attr('name') + '"]').first();
			$selector.find('.pill').removeClass('active');
			$selector.find('.pill[data-value="' + $select.val() + '"]').addClass('active');
		});

		OPTION_FIELDS.forEach(function (f) {
			self.$(f.select).on('change' + '.' + self.instanceId, function () { self._afterChange(); });
		});
		this.$('#coverageWidthValue, #coverageHeightValue').on('input' + '.' + self.instanceId + ' ' + 'change' + '.' + self.instanceId, this.debounce(function () { self._afterChange(); }, 200));
		this.$('#coverageWidthUnit, #coverageHeightUnit, #sheetIncludePowerSupply').on('change' + '.' + self.instanceId, function () { self._afterChange(); });

		this.$('[data-action="reset"]').on('click' + '.' + self.instanceId, function () { self.resetConfiguration(); });
		this.$('[data-action="validate"]').on('click' + '.' + self.instanceId, function () { self.validateConfiguration(); });
		this.$('[data-action="add-to-schedule"]').on('click' + '.' + self.instanceId, function () { self.addToSchedule(); });
	};

	LedSheet.prototype._afterChange = function () {
		this._deriveSpec();
		this._invalidateResult();
		this._updateEstimate();
		this._updateProgress();
		this._updateSummary();
		this._updateButtons();
	};

	// ────────────────────────────────────────────────────────────────
	// Template → specs / options
	// ────────────────────────────────────────────────────────────────
	LedSheet.prototype._templateByName = function (name) {
		return (this.templates || []).find(function (t) { return t.name === name; }) || null;
	};

	// The panel spec that the selected CCT, output level and environment rating
	// identify; kept in the hidden #sheetSpec select for the payload.
	LedSheet.prototype._deriveSpec = function () {
		var self = this;
		if (!this.template) { this.spec = null; this._updateSpecHint(); return; }
		var options = this.template.allowed_options || [];
		var choices = {};
		OPTION_FIELDS.forEach(function (f) {
			var value = self._optionValue(f.type);
			var row = options.find(function (o) { return o.option_type === f.type && o.attribute_link === value; });
			choices[f.type] = { value: value, code: row ? row.option_code : '' };
		});
		var matches = matchSpecs(this.template.allowed_specs || [], options, choices);
		this.spec = matches.length === 1 ? matches[0] : null;
		this.specMatchCount = matches.length;
		this.$('#sheetSpec').empty().append($('<option></option>').val(this.spec ? this.spec.name : '').text(this.spec ? (this.spec.item || this.spec.name) : ''));
		this.$('#sheetSpec').val(this.spec ? this.spec.name : '');
		this._updateSpecHint();
		this._confirmSpec(choices);
	};

	// Plan 6.4: the browser match above is instant feedback; the server answers
	// from live specs and wins. Off (site flag) leaves the browser match alone.
	LedSheet.prototype._serverOptionsEnabled = function () {
		if (this.context && this.context.server_options !== undefined) return !!this.context.server_options;
		return String(this.$('.ill-sheet-flags').first().attr('data-server-options') || '') === '1';
	};

	LedSheet.prototype._confirmSpec = function (choices) {
		if (!this.template || !this._serverOptionsEnabled()) return;
		var self = this, template = this.template, options = {};
		OPTION_FIELDS.forEach(function (f) { options[f.type] = (choices[f.type] || {}).value || ''; });
		var key = template.name + '|' + JSON.stringify(options);
		if (key === this._optionsKey) {
			// Unchanged options (a coverage edit): keep the server's answer over the browser's.
			if (this._serverAnswer && this._serverAnswer.key === key) this._applyServerOptions(this._serverAnswer.res);
			return;
		}
		this._optionsKey = key;
		this._serverAnswer = null;
		this.request({
			method: SHEET_API + 'get_sheet_cascading_options',
			args: { template: template.name, options: JSON.stringify(options) },
			isCurrent: function () { return self.template === template && self._optionsKey === key; },
			callback: function (r) {
				self._serverAnswer = { key: key, res: r && r.message };
				self._applyServerOptions(self._serverAnswer.res);
			},
			// A failed check keeps the browser match; validation is checked on the server anyway.
			error: function () { self._optionsKey = null; }
		});
	};

	LedSheet.prototype._applyServerOptions = function (res) {
		if (!res || !res.enabled || !this.template) return;
		var self = this;
		var available = res.available || {};
		OPTION_FIELDS.forEach(function (f) {
			var values = available[f.type];
			self.$(f.select).closest('.config-section').find('.pill-selector[data-field="' + f.field + '"] .pill').each(function () {
				var off = Array.isArray(values) && values.indexOf(String($(this).attr('data-value'))) < 0;
				$(this).toggleClass('is-unavailable', off).attr('title', off ? __('No panel matches this with your other choices') : null);
			});
		});
		var spec = null;
		if (res.spec) {
			spec = (this.template.allowed_specs || []).find(function (s) { return s.name === res.spec; }) || { name: res.spec };
		}
		this.spec = spec;
		this.specMatchCount = Number(res.match_count) || 0;
		this.$('#sheetSpec').empty().append($('<option></option>').val(spec ? spec.name : '').text(spec ? (spec.item || spec.name) : ''));
		this.$('#sheetSpec').val(spec ? spec.name : '');
		this._updateSpecHint();
		this._updateProgress();
		this._updateSummary();
		this._updateButtons();
	};

	LedSheet.prototype._onTemplateSelected = function (name, existing) {
		this._invalidateResult();
		this.template = this._templateByName(name);
		if (!this.template) {
			this.spec = null;
			this.$('#sheetOptions, #sheetActionButtons').hide();
			this._updateProgress();
			this._updateSummary();
			this._updateButtons();
			return;
		}

		var self = this;

		var byType = {};
		(this.template.allowed_options || []).forEach(function (o) {
			(byType[o.option_type] = byType[o.option_type] || []).push(o);
		});
		var existingKey = {
			'CCT': 'selected_cct', 'Output Level': 'selected_output_level',
			'Environment Rating': 'selected_environment_rating', 'Mounting': 'selected_mounting', 'Finish': 'selected_finish'
		};
		OPTION_FIELDS.forEach(function (f) {
			var rows = byType[f.type] || [];
			var items = rows.map(function (o) {
				var label = o.attribute_link || o.option_code;
				if (Number(o.msrp_adder) > 0) label += ' (+' + money(o.msrp_adder) + '/panel)';
				return { value: o.attribute_link, label: label, is_default: !!o.is_default };
			});
			self._populatePill(f.field, f.select, items, existing ? existing[existingKey[f.type]] : null);
			self.$(f.select).closest('.config-section').toggle(items.length > 0);
		});

		if (existing) {
			this.$('#coverageWidthValue').val(existing.coverage_width_ft || '');
			this.$('#coverageWidthUnit').val('ft');
			this.$('#coverageHeightValue').val(existing.coverage_height_ft || '');
			this.$('#coverageHeightUnit').val('ft');
			this.$('#sheetIncludePowerSupply').prop('checked', existing.include_power_supply == null ? true : [true, 1, '1', 'true'].indexOf(existing.include_power_supply) >= 0);
			var saved = (this.context.initial_request || {}).selections;
			if (saved) {
				this.restoreGeometry(saved);
				this.queueRestoreFields({'[name="dimming_protocol_code"]': saved.dimming_protocol_code || '',
					'[name="power_allocation"]': saved.power_allocation === 'per_run' ? 'per_run' : 'grouped'});
			}
		}

		this.loadPowerOptions('ilL-LED-Sheet-Template', name);
		this.$('#sheetOptions, #sheetActionButtons').show();
		this._afterChange();
	};

	LedSheet.prototype._populatePill = function (fieldName, selectSel, items, preselect) {
		var $section = this.$(selectSel).closest('.config-section');
		var $container = $section.find('.pill-selector[data-field="' + fieldName + '"]');
		var $select = this.$(selectSel);
		$container.empty();
		$select.empty().append('<option value="">' + __('Select...') + '</option>');
		if (!items.length) {
			$container.append('<span class="text-muted">' + __('No options available') + '</span>');
			return;
		}
		items.forEach(function (o) {
			$container.append($('<button type="button" class="pill"></button>').attr('data-value', o.value).text(o.label));
			$select.append($('<option></option>').val(o.value).text(o.label));
		});
		var chosen = null;
		if (preselect && items.some(function (o) { return o.value === preselect; })) chosen = preselect;
		else {
			var def = items.find(function (o) { return o.is_default; });
			chosen = def ? def.value : (items.length === 1 ? items[0].value : null);
		}
		if (chosen !== null) {
			$select.val(chosen);
			$container.find('.pill[data-value="' + chosen + '"]').addClass('active');
		}
	};

	LedSheet.prototype._updateSpecHint = function () {
		var s = this.spec;
		var $hint = this.$('#sheetSpecHint');
		this.$('#sheetSpecMatch').text(s ? (s.item || s.name) : '');
		if (!s) {
			var waiting = !this.template || OPTION_FIELDS.some(function (f) { return this._optionRequired(f.type) && !this._optionValue(f.type); }, this);
			$hint.text(waiting ? __('Choose the options above to identify the panel.')
				: (this.specMatchCount ? __('More than one panel matches these options; contact ilLumenate.')
					: __('No panel is available for this combination. Choose different options.')));
			return;
		}
		var parts = [];
		if (s.total_sheet_watts) parts.push(num(s.total_sheet_watts, 0) + ' W/panel');
		if (s.sheet_width_ft && s.sheet_height_ft) parts.push(num(s.sheet_width_ft, 1) + ' × ' + num(s.sheet_height_ft, 1) + ' ft');
		if (s.led_package) parts.push(__('LED package: {0}', [s.led_package]));
		if (s.watts_per_sqft) parts.push(num(s.watts_per_sqft, 1) + ' W/sqft');
		if (s.lumens_per_sqft) parts.push(num(s.lumens_per_sqft, 0) + ' lm/sqft');
		if (s.total_sheet_lumens) parts.push(num(s.total_sheet_lumens, 0) + ' lm/panel');
		$hint.text(parts.join(' · '));
	};

	// ────────────────────────────────────────────────────────────────
	// Coverage
	// ────────────────────────────────────────────────────────────────
	LedSheet.prototype._coverageFt = function () {
		var w = parseFloat(this.$('#coverageWidthValue').val()) || 0;
		var h = parseFloat(this.$('#coverageHeightValue').val()) || 0;
		if (this.$('#coverageWidthUnit').val() === 'in') w = w / 12;
		if (this.$('#coverageHeightUnit').val() === 'in') h = h / 12;
		return { width: w, height: h };
	};

	// Client-side preview only; the server layout is authoritative.
	LedSheet.prototype._updateEstimate = function () {
		var $est = this.$('#sheetPanelEstimate');
		var c = this._coverageFt();
		var s = this.spec;
		if (!s || c.width <= 0 || c.height <= 0 || !s.sheet_width_ft || !s.sheet_height_ft) { $est.text(''); return; }
		var wide = Math.ceil(c.width / s.sheet_width_ft);
		var tall = Math.ceil(c.height / s.sheet_height_ft);
		var panels = wide * tall;
		var watts = panels * (Number(s.total_sheet_watts) || 0);
		$est.text(__('≈ {0} panels ({1} wide × {2} tall) · {3} sq ft · ≈ {4} W — click Calculate to confirm',
			[panels, wide, tall, num(c.width * c.height, 1), num(watts, 0)]));
	};

	// ────────────────────────────────────────────────────────────────
	// Progress / summary / buttons
	// ────────────────────────────────────────────────────────────────
	LedSheet.prototype._optionValue = function (type) {
		var f = OPTION_FIELDS.find(function (x) { return x.type === type; });
		return f ? (this.$(f.select).val() || '') : '';
	};

	LedSheet.prototype._optionRequired = function (type) {
		var f = OPTION_FIELDS.find(function (x) { return x.type === type; });
		return !!(f && this.$(f.select).closest('.config-section').is(':visible') && this.$(f.select).find('option').length > 1);
	};

	LedSheet.prototype._isStepCompleted = function (step) {
		if (step === 'template') return !!this.template;
		if (step === 'spec') return !!this.spec;
		if (step === 'coverage') { var c = this._coverageFt(); return c.width > 0 && c.height > 0; }
		return !this._optionRequired(step) || !!this._optionValue(step);
	};

	LedSheet.prototype._updateProgress = function () {
		var self = this;
		var done = STEPS.filter(function (s) { return self._isStepCompleted(s); }).length;
		this.$('#sheetProgressBadge').text(Math.round((done / STEPS.length) * 100) + '%');
	};

	LedSheet.prototype._requiredComplete = function () {
		var self = this;
		return STEPS.every(function (s) { return self._isStepCompleted(s); });
	};

	LedSheet.prototype._updateSummary = function () {
		var self = this;
		var $list = this.$('#sheetSummaryList');
		var $placeholder = this.$('#sheetSummaryPlaceholder');
		var items = [];
		if (this.template) items.push({ label: __('Template'), value: this.template.template_name || this.template.name });
		if (this.spec) items.push({ label: __('Panel'), value: (this.spec.item || this.spec.name) + ' · ' + num(this.spec.sheet_width_ft, 1) + '×' + num(this.spec.sheet_height_ft, 1) + ' ft' });
		OPTION_FIELDS.forEach(function (f) {
			var v = self._optionValue(f.type);
			if (v) items.push({ label: f.label, value: v });
		});
		var c = this._coverageFt();
		if (c.width > 0 && c.height > 0) items.push({ label: __('Coverage'), value: num(c.width, 2) + ' × ' + num(c.height, 2) + ' ft (' + num(c.width * c.height, 1) + ' sq ft)' });
		if (!this.$('#sheetIncludePowerSupply').is(':checked')) items.push({ label: __('Power Supply'), value: __('Excluded') });

		if (!items.length) { $placeholder.show(); $list.hide().empty(); return; }
		$placeholder.hide();
		$list.empty().show();
		items.forEach(function (i) {
			$list.append('<li class="list-group-item d-flex justify-content-between py-1 px-0">'
				+ '<span class="text-muted mr-2">' + escapeHtml(i.label) + '</span>'
				+ '<strong class="text-right">' + escapeHtml(i.value) + '</strong></li>');
		});
	};

	LedSheet.prototype._hasScheduleTarget = function () {
		if (!this.scheduleTarget) return !!this.context.schedule_name;
		return this.scheduleTarget.hasTarget();
	};

	LedSheet.prototype._canSaveToSchedule = function () {
		return this.scheduleTarget ? this.scheduleTarget.canSave : !!this.context.can_save;
	};

	LedSheet.prototype._updateButtons = function () {
		var ready = this._requiredComplete();
		this.$('#calculateSheet').prop('disabled', !ready);
		var $status = this.$('#sheetValidationStatus');
		if (this.lastResult && this.lastResult.success) {
			$status.removeClass('badge-secondary badge-info badge-danger').addClass('badge-success').text(__('Valid'));
		} else if (ready) {
			$status.removeClass('badge-secondary badge-success badge-danger').addClass('badge-info').text(__('Ready'));
		} else {
			$status.removeClass('badge-info badge-success badge-danger').addClass('badge-secondary').text(__('Incomplete'));
		}
		var valid = !!(this.lastResult && this.lastResult.success);
		var canSave = valid && (this._usesSaveHandler() || (this._hasScheduleTarget() && this._canSaveToSchedule()));
		this.$('#saveSheet').prop('disabled', !canSave);
	};

	LedSheet.prototype._invalidateResult = function () {
		this.invalidateValidation();
		this.lastResult = null;
		this.$('#sheetResults').hide();
		this.$('#sheetValidationMessages').hide();
		this.$('#sheetMessagesList').empty();
	};

	// ────────────────────────────────────────────────────────────────
	// Payload / validate
	// ────────────────────────────────────────────────────────────────
	LedSheet.prototype._gatherAllSelections = function () {
		var self = this;
		var options = {};
		OPTION_FIELDS.forEach(function (f) { options[f.type] = self._optionValue(f.type); });
		return {
			template: this.$('#sheetTemplate').val(),
			// Derived on the server from the options; never a buyer choice.
			spec: null,
			options: options,
			coverage_width_value: this.$('#coverageWidthValue').val(),
			coverage_width_unit: this.$('#coverageWidthUnit').val(),
			coverage_height_value: this.$('#coverageHeightValue').val(),
			coverage_height_unit: this.$('#coverageHeightUnit').val(),
			include_power_supply: this.$('#sheetIncludePowerSupply').is(':checked') ? 1 : 0,
			// Included supplies are saved as their own schedule line under the sheet.
			power_supply_separate: this.$('#sheetIncludePowerSupply').is(':checked') ? 1 : 0,
			dimming_protocol_code: this.$name('dimming_protocol_code').val() || null,
			power_allocation: this.powerAllocation()
		};
	};

	LedSheet.prototype.validateConfiguration = function () {
		if (!this.canCalculateRestored()) return;
		this.invalidateValidation();
		var self = this;
		var $btn = this.$('#calculateSheet');
		var original = $btn.html();
		$btn.data('illCalculationLabel', original);
		$btn.prop('disabled', true).html('<i class="fa fa-spinner fa-spin"></i> ' + __('Calculating…'));
		self.request({
			method: SHEET_API + 'validate_sheet_configuration',
			isCurrent: this.validationGuard(),
			args: this._gatherAllSelections(),
			callback: function (r) {
				$btn.html(original);
				var msg = r.message || {};
				if (msg.success) {
					self.lastResult = msg;
					self._displayResults(msg);
				} else {
					self.lastResult = null;
					self._showError(msg.error || msg.message || __('Validation failed.'));
				}
				self._updateButtons();
			},
			error: function (e) {
				$btn.html(original);
				self.lastResult = null;
				self._showError(__('An error occurred while calculating. Please check your selections and try again.'));
				self._updateButtons();
				console.error('validate_sheet_configuration error:', e);
			}
		});
	};

	LedSheet.prototype._showError = function (text) {
		this.$('#sheetResults').hide();
		this.$('#sheetMessagesList').html('<div class="alert alert-danger py-2 mb-1 small">' + escapeHtml(text) + '</div>');
		this.$('#sheetValidationMessages').show();
		this.$('#sheetValidationStatus').removeClass('badge-secondary badge-info badge-success').addClass('badge-danger').text(__('Invalid'));
	};

	LedSheet.prototype._displayResults = function (r) {
		var showPricing = this.context.show_pricing !== false;
		var includePs = !!r.include_power_supply;
		this.$('#sheetValidationMessages').hide();
		this.$('#sheetMessagesList').empty();
		if (root.IllBuildPreview) root.IllBuildPreview.render(this.$('.ill-build-preview')[0], r, 'sheet');

		var groups = (r.groups || []).map(function (g) {
			return '<tr><td>' + escapeHtml(g.group_number) + '</td><td>' + escapeHtml(g.sheet_count) + '</td>'
				+ '<td>' + num(g.group_watts, 1) + '</td><td>' + escapeHtml(g.compatible_driver || '—') + '</td></tr>';
		}).join('');
		var psRows = (r.power_supplies || []).map(function (ps) {
			var supports = Number(ps.max_wattage) > 0 ? num(ps.max_wattage, 0) + ' W' : '—';
			if (Number(ps.outputs_count) > 1) supports += ' · ' + __('{0} outputs', [ps.outputs_count]);
			return '<tr><td>' + escapeHtml(ps.item_name || ps.driver_item) + '</td><td class="text-center">' + escapeHtml(ps.qty) + '</td>'
				+ '<td>' + escapeHtml(supports) + '</td>' + (showPricing ? '<td class="text-right">' + money(ps.line_total) + '</td>' : '') + '</tr>';
		}).join('');
		var p = r.pricing || {};

		var html = '<h6 class="mb-1">' + __('Part Number') + '</h6>'
			+ '<code class="d-block mb-3" style="font-size:.95rem;">' + escapeHtml(r.part_number || '—') + '</code>'
			+ '<h6>' + __('Layout') + '</h6>'
			+ '<table class="table table-sm mb-3">'
			+ '<tr><td>' + __('Requested area') + '</td><td class="text-right">' + num(r.total_coverage_sqft) + ' sq ft</td></tr>'
			+ '<tr><td>' + __('Normalized dimensions') + '</td><td class="text-right">' + num(r.coverage_width_ft) + ' × ' + num(r.coverage_height_ft) + ' ft</td></tr>'
			+ '<tr><td>' + __('Panel dimensions') + '</td><td class="text-right">' + num(r.sheet_width_ft) + ' × ' + num(r.sheet_height_ft) + ' ft</td></tr>'
			+ '<tr><td>' + __('Total panels') + '</td><td class="text-right"><strong>' + escapeHtml(r.panels_needed) + '</strong></td></tr>'
			+ '<tr><td>' + __('Panels wide / tall') + '</td><td class="text-right">' + escapeHtml(r.panels_wide) + ' / ' + escapeHtml(r.panels_tall) + '</td></tr>'
			+ '<tr><td>' + __('Driver groups') + '</td><td class="text-right">' + escapeHtml(r.total_groups) + '</td></tr>'
			+ '<tr><td>' + __('Panels per group') + '</td><td class="text-right">' + escapeHtml((r.panels_per_group || []).join(', ')) + '</td></tr>'
			+ '<tr><td>' + __('Jumper cables') + '</td><td class="text-right">' + escapeHtml(r.jumper_cable_qty) + '</td></tr>'
			+ '<tr><td>' + __('Leader cables') + '</td><td class="text-right">' + escapeHtml(r.leader_cable_qty) + '</td></tr>'
			+ '<tr><td>' + __('Total watts') + '</td><td class="text-right">' + num(r.total_system_watts, 1) + ' W</td></tr>'
			+ '</table>'
			+ '<h6>' + __('Groups') + '</h6>'
			+ '<table class="table table-sm table-bordered mb-3"><thead class="thead-light"><tr><th>' + __('Group') + '</th><th>' + __('Panels') + '</th><th>' + __('Watts') + '</th><th>' + __('Driver') + '</th></tr></thead><tbody>' + groups + '</tbody></table>';

		if (includePs) {
			html += '<h6>' + __('Power Supplies') + '</h6>'
				+ '<table class="table table-sm mb-3"><thead><tr><th>' + __('Item') + '</th><th class="text-center">' + __('Qty') + '</th><th>' + __('Supports') + '</th>' + (showPricing ? '<th class="text-right">' + __('MSRP') + '</th>' : '') + '</tr></thead>'
				+ '<tbody>' + (psRows || '<tr><td colspan="4" class="text-muted">' + __('None') + '</td></tr>') + '</tbody></table>';
		} else {
			html += '<div class="alert alert-info py-2 small"><i class="fa fa-info-circle mr-2"></i>' + __('Power supplies excluded (groups calculated for validation only).') + '</div>';
		}

		if (showPricing) {
			html += '<h6>' + __('Pricing (MSRP)') + '</h6><table class="table table-sm mb-0"><tbody>'
				+ '<tr><td>' + __('Panels') + '</td><td class="text-right">' + money(p.sheets_msrp) + '</td></tr>'
				+ (Number(p.option_msrp) ? '<tr><td>' + __('Option adders') + '</td><td class="text-right">' + money(p.option_msrp) + '</td></tr>' : '')
				+ '<tr><td>' + __('Jumpers') + '</td><td class="text-right">' + money(p.jumpers_msrp) + '</td></tr>'
				+ '<tr><td>' + __('Leaders') + '</td><td class="text-right">' + money(p.leaders_msrp) + '</td></tr>'
				+ '<tr class="font-weight-bold"><td>' + __('Sheet bundle MSRP') + '</td><td class="text-right">' + money(p.total_msrp != null ? p.total_msrp : r.total_msrp) + '</td></tr>'
				+ (includePs ? '<tr><td>' + __('Power supplies (own line)') + '</td><td class="text-right">' + money(p.power_supplies_msrp) + '</td></tr>' : '')
				+ '</tbody></table>'
				+ '<small class="text-muted d-block mt-1">' + (includePs
					? __('The sheet line includes all panels and cables; the selected power supplies are added as their own line directly under it, with the same Fixture Type and Location. Quantity counts complete bundles.')
					: __('One schedule line includes all panels and cables. Quantity counts complete bundles.')) + '</small>';
		}

		this.$('#sheetSummary').html(html);
		// Plan 3.8: the template's lead-time class, labelled as an estimate.
		if (root.IllConfigurator && root.IllConfigurator.renderEstimate) {
			root.IllConfigurator.renderEstimate(this.$('#sheetSummary'), {
				family: 'led_sheet',
				template: this.template ? this.template.name : null,
				schedule_name: this.context.config_schedule,
				show_pricing: showPricing
			});
		}
		this.$('#sheetResults').show();
	};

	// ────────────────────────────────────────────────────────────────
	// Save
	// ────────────────────────────────────────────────────────────────
	LedSheet.prototype.addToSchedule = function () {
		var self = this;
		if (!this.lastResult || !this.lastResult.success) {
			frappe.msgprint(__('Cannot save: click "Calculate & Validate" first.'));
			return;
		}
		var selections = this._gatherAllSelections();

		if (this._usesSaveHandler()) {
			this.context.saveHandler({
				product_type: 'LED Sheet',
				selections: selections,
				led_sheet_template: selections.template,
				validation: this.lastResult,
				instance: this
			});
			return;
		}

		var target = this.scheduleTarget;
		var scheduleName = target ? target.scheduleName() : this.context.schedule_name;
		var lineVal = target ? target.lineValue() : (this.context.line_idx != null ? String(this.context.line_idx) : '__new__');
		if (!scheduleName) { frappe.msgprint(__('Please select a schedule to save to')); return; }
		if (!lineVal) { frappe.msgprint(__('Please select a line or choose "New Line"')); return; }

        return this.saveScheduleConfiguration({
            family: 'LED Sheet', schedule_name: scheduleName,
            line_idx: lineVal === '__new__' ? null : Number(lineVal), selections: selections
        });
	};

	// ────────────────────────────────────────────────────────────────
	// Reset
	// ────────────────────────────────────────────────────────────────
	LedSheet.prototype.resetConfiguration = function () {
		var self = this;
		frappe.confirm(__('Are you sure you want to reset all selections?'), function () {
			self.template = null;
			self.spec = null;
			self.lastResult = null;
			self.$('#sheetOptions .pill-selector').empty();
			self.$('#sheetOptions select').val('');
			self.$('#coverageWidthValue, #coverageHeightValue').val('');
			self.$('#coverageWidthUnit, #coverageHeightUnit').val('ft');
			self.$('#sheetIncludePowerSupply').prop('checked', true);
			self.$('#sheetPanelEstimate, #sheetSpecHint').text('');
			self.$('#sheetOptions, #sheetActionButtons, #sheetResults, #sheetValidationMessages').hide();
			self.$('#sheetTemplate').val('').trigger('change');
		});
	};

	root.IllConfigurator.LedSheet = LedSheet;

	// Portal LED Sheet page entry point (mirrors initWebflowConfigurator).
	root.initLedSheetConfigurator = function (context) {
		var host = document.getElementById('portal-configurator') || document;
		var previous = $(host).data('illLedSheet');
		if (previous) previous.destroy();
		var inst = new LedSheet(host, context || {});
		$(host).data('illLedSheet', inst);
		inst.init();
		return inst;
	};

}(window));
