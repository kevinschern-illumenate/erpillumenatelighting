# Driver Spec Sheet Generation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** "Generate Spec" on an `ilL-Driver-Template` fills `/spec-sheet-templates/power-supply` with a per-wattage specification table, safety rows from the template, the Part Number Builder and wiring diagrams, matching the three reference sheets.

**Architecture:** Per-wattage values are new fields on each variant's `ilL-Spec-Driver`; product-wide safety values are new template fields. A pure module `driver_wattage_table.py` turns active variants into a long-format table stored on save in a read-only child table `wattage_specs`, and also feeds the template's Specifications. The n8n record builder pivots it to `{columns, sections}`; the formatter fills the page's four section blocks.

**Tech Stack:** Frappe (Python, `unittest` with doubles from `tests/portal_unit/test_services.py`), n8n Code nodes (JS, `node` tests), Webflow (owner).

**Spec:** `docs/superpowers/specs/2026-12-08-driver-spec-sheet-design.md`

## Global Constraints

- Columns: active variants whose spec has `outputs_count` ≤ 1, one per distinct `max_wattage`, ascending, header `f"{max_wattage:g}W"`.
- Same wattage, differing values: `"\n".join(f"{value} ({form code})")`, form code = the variant's Form (Allowed Option `option_code`, else `ilL-Attribute-Driver-Form.code`), else `variant_code`. Equal values print once.
- Empty cell `—` (`template_delivered_lumens.NOT_REACHED`); rows empty in every column and sections with no rows are left out.
- Section titles verbatim: `Specifications`, `Input`, `Output`, `Dimming`; page ids are the lowercase titles.
- Reuse `controller_dimensions_text` and `controller_temperature_text` (`api/webflow_export_v2.py`) unchanged.
- System Designer numeric fields on `ilL-Spec-Driver` keep names, types and meaning.
- Templates save with `doc.flags.skip_listing_push = True`; drivers stay out of `webflow_sync_scope`.
- Tests: `python -B -m unittest discover -s tests/portal_unit` and `node tests/portal_unit/spec_sync_workflow.test.cjs` (no node on the owner's Mac; CI runs it — say so when it could not run).
- n8n changes: repo lib, staging node, production build (`tools/build_spec_sync_workflow.py --env production`).

## Review Focus

1. Only multi-output variants (all `outputs_count` > 1): `wattage_specs` empty, save succeeds, the four table sections are hidden.
2. A variant with no `driver_spec` or inactive: skipped, no crash, no empty column.
3. Two forms at one wattage with identical values: one plain value, no `(JBOX)`.
4. Re-saving a template holding the old driver rows (`Dimming`, `TBD` rows): rebuilt, none kept as hand-typed, no duplicates.
5. Multi-line text (`0.99 @120V\n0.95 @ 277V`) survives to the sheet cell and the web row.

---

### Task 1: Sheet fields

**Files:**
- Modify: `illumenate_lighting/illumenate_lighting/doctype/ill_spec_driver/ill_spec_driver.json`
- Modify: `illumenate_lighting/illumenate_lighting/doctype/ill_child_driver_input_protocol/ill_child_driver_input_protocol.json`
- Modify: `illumenate_lighting/illumenate_lighting/web_listing_schema.py` (part `"driver_sheet": True` on `ilL-Driver-Template`; its fields go in the Product Data left column), then `python tools/stamp_web_listing_fields.py`
- Test: `tests/portal_unit/test_driver_wattage_table.py` (created here)

**Interfaces:**
- `ilL-Spec-Driver`, new section `sheet_section` "Spec Sheet" at the end: `input_frequency`, `start_up_time`, `minimum_load` (Data); `power_factor_text`, `thd_text`, `efficiency_text`, `inrush_text`, `max_input_current_text` (Small Text); `dim_current_draw_ma` (Float, "0-10V Current Draw (mA)").
- `ilL-Child-Driver-Input-Protocol`: `dimming_range` (Data, in list view).
- `ilL-Driver-Template`: `safety_certifications` (Small Text, "Certifications (Safety Compliance)"), `operating_temp_min_c`, `operating_temp_max_c` (Float, "Operating Temp Min (°C)" / "Max").

- [ ] **Step 1:** Write `test_sheet_fields_exist` (each field in the three doctype JSONs with its type) and run it. Expected: FAIL.
- [ ] **Step 2:** Add the fields; stamp; run the suite including the schema/JSON identity test. Expected: PASS.
- [ ] **Step 3:** Commit `feat(drivers): spec sheet fields on driver specs and templates`.

### Task 2: Form attribute and option-order configurator

**Files:**
- Create: doctype `ill_attribute_driver_form` (`ilL-Attribute-Driver-Form`, autoname `field:label`; `label`, `code`, `description` Data; `is_active` Check default 1; `sort_order` Int), permissions as `ill_attribute_mounting_type`
- Modify: `ill_child_driver_allowed_option.json` (option_type `Form`; attribute_doctype `ilL-Attribute-Driver-Form`)
- Modify: `ill_child_driver_template_variant.json` (`form` Link `ilL-Attribute-Driver-Form`, after `output_protocol`)
- Modify: `doctype/ill_driver_template/ill_driver_template.py` (`DRIVER_VARIANT_AXES["Form"] = "form"`)
- Modify: `api/driver_controller_configurator.py` (`DRIVER_STEPS` step 5 `{"name": "form", "option_type": "Form", "label": "Form"}`)
- Modify: `template_calculations.py` (`populate_driver_configurator_options`)
- Test: `tests/portal_unit/test_driver_configuration.py`, `tests/portal_unit/test_template_calculations.py`

**Interfaces:**
- `TemplateCalculator._allowed_option_order(template) -> list[str]`: option types in Allowed Options row order with active values. `populate_controller_configurator_options` refactored onto it (behavior unchanged); `populate_driver_configurator_options` numbers steps 1.. in that order, label = option type, no `depends_on`.

- [ ] **Step 1:** Write failing tests: `test_two_forms_at_one_wattage_are_distinct_variants` (JBOX vs IP66 pass `_validate_unique_variant_axes`; same form throws); `test_driver_steps_follow_allowed_option_order` (rows Input Protocol `UNIV`, Voltage Output `24V`, Wattage `30W`/`60W`, Form `JBOX`/`IP66` → labels `Input Protocol, Voltage Output, Wattage, Form`, codes as given); `test_portal_driver_selection_resolves_by_form` (`_matching_variants` with a `form` selection returns that form's row). Run. Expected: FAIL.
- [ ] **Step 2:** Implement; run the suite. Expected: PASS, controller step tests unchanged.
- [ ] **Step 3:** Commit `feat(drivers): Form attribute; steps follow allowed options`.

### Task 3: The wattage table

**Files:**
- Create: `illumenate_lighting/illumenate_lighting/driver_wattage_table.py`
- Create: doctype `ill_child_driver_wattage_spec` (istable; `section`, `spec_label`, `column_label` Data; `value` Small Text; all in list view)
- Modify: `web_listing_schema.py` (read-only Table `wattage_specs` in its own "Wattage Specifications" section, under part `driver_sheet`), stamp
- Modify: `template_listing.py` (call `driver_wattage_table.refresh(template)` in its own try/log block next to `template_output_options`)
- Test: `tests/portal_unit/test_driver_wattage_table.py`

**Interfaces:**
- `spec_cells(spec: dict, protocol_labels: dict[str, str], voltage_labels: dict[str, str]) -> list[tuple[str, str, str]]` — pure; `(section, label, value)` per the design's table, in order, rows without a value omitted. `spec["input_protocols"]`: `[{protocol, dimming_range}]`.
- `table(columns: list[tuple[str, list[tuple[str, list[tuple[str, str, str]]]]]]) -> list[dict]` — pure; input `[(column_label, [(form_label, cells), ...]), ...]`; output `{section, spec_label, column_label, value}` in section → first-seen label → column order, applying the form-line and `—` rules.
- `rows_for(template) -> list[dict]` — active variants → specs (skip missing or `outputs_count` > 1), protocol labels from `ilL-Attribute-Dimming Protocol.label`, `dc_voltage` (`24V` → `24V DC`), form codes.
- `web_rows(rows: list[dict]) -> list[tuple[str, str]]` — pure; one `(label, value)` per label: value once when all columns match, else `"\n".join(f"{column}: {value}")`; all `Dimming (…)` rows become one `Dimming` row, `"\n".join(f"{protocol}: {range}")`.
- `refresh(template)` — sets `wattage_specs` when the meta has the field.

- [ ] **Step 1:** Write failing tests using the Universal reference values: `test_spec_cells_universal_30w` (14 triples, incl. `("Specifications", "Voltage / Frequency", "120V - 277V AC @ 50/60Hz")`, `("Dimming", "Dimming (0-10V)", "0.1% - 100% LOG")`, `("Output", "Output Voltage", "24V DC")`, `("Output", "Maximum Output Current", "30W")`); `test_fallbacks_from_numeric_fields` (`max_input_a` 0.5 at 100 → `0.5A @ 100V AC`; `inrush_a` 20 → `20A`); `test_forms_that_differ_get_a_line_each` and `test_forms_that_match_print_once`; `test_multi_output_and_missing_specs_are_skipped` (via `rows_for` with a double); `test_empty_rows_and_sections_left_out`; `test_web_rows` (inner newline kept; dimming merged). Run. Expected: FAIL.
- [ ] **Step 2:** Implement; stamp; run the suite. Expected: PASS.
- [ ] **Step 3:** Commit `feat(drivers): per-wattage spec table on driver templates`.

### Task 4: Driver Specifications from the table

**Files:**
- Modify: `template_calculations.py` (the `elif self.product_type == "Driver":` branch, ~1529-1634; `MANAGED_LABELS`)
- Test: `tests/portal_unit/test_driver_wattage_table.py`

**Interfaces:**
- The Driver branch: `append_spec` for each `web_rows(rows_for(template_doc))` pair, `display_order` 10, 20, …, group = the section; then `Certifications` (`safety_certifications`) and `Operating Temperature` (`controller_temperature_text`) when set; then Warranty as today. No `TBD`.
- `MANAGED_LABELS` gains `Voltage / Frequency`, `Maximum Input Current`, `Maximum Output Current`, `0-10V Current Draw` and any other new label not present.

- [ ] **Step 1:** Write failing `test_driver_specifications_have_no_tbd_and_one_row_per_label` (30W + 60W specs: labels in order, no `TBD`, Power Factor `30W: …\n60W: …`, Certifications from the template). Run. Expected: FAIL.
- [ ] **Step 2:** Implement; run the suite (regenerate a Driver parity fixture if one changes, and say so in the commit). Expected: PASS.
- [ ] **Step 3:** Commit `feat(drivers): specifications from the wattage table`.

### Task 5: Sheet record, page slug, formatter

**Files:**
- Modify: `spec_sheet_check.py` (`SHARED_PAGES["Driver"] = "power-supply"`) and the "Fetch Webflow Template" URL map in `n8n_workflows/spec_sync_staging.json` / production build input
- Modify: `spec_sheet_data.py` (`template_section`: for `ilL-Driver-Template` add `series_details(...)` and `operating_temperature` = `controller_temperature_text(min, max) or ""`)
- Modify: `n8n_workflows/lib/spec_sheet_record.js`, `n8n_workflows/lib/ill_format_data_to_inject.js`
- Test: `tests/portal_unit/test_spec_sheet_data.py`, `tests/portal_unit/spec_sync_workflow.test.cjs`

**Interfaces:**
- Record: `record.wattage_table = {columns: string[], sections: {specifications|input|output|dimming: [{label, values: string[]}]}}` pivoted from `t.wattage_specs`; `record.safety = {certifications, operating_temperature}`.
- Formatter, `product_type === 'Driver'` only (skip block C for drivers):
  - Headers: in `#specifications .spec-title-wrapper`, the first `#power-wattage-title` is the pattern; all are removed and one clone per column added (id removed); one column → none.
  - Each section id `specifications|input|output|dimming`: the first `#spec-data-item` is the row pattern; all `#spec-data-item`s removed; per row a clone with its `#spec-data-value`s reduced to one pattern cloned per column (`innerText`, ids removed), `#spec-data-title` = label; `last-row` only on the last. No rows → section hidden. All lookups scoped to the section.
  - `#safety`: `#power-safety-cert`, `#power-oper-temp` set; each empty one hides its row; both empty hides `#safety`.
  - Series: `controllerSeries` true for `Controller` or `Driver`.

- [ ] **Step 1:** Write failing tests: Python `test_series_and_temperature_for_a_driver_template`, `test_driver_page_slug_is_power_supply`; node: record pivot; formatter against a minimal DOM copied from the page structure (3 columns → 3 headers and 3 cells per row; 1 column → no headers; empty Dimming hidden; safety rows; driver Series `PS`). Run. Expected: FAIL.
- [ ] **Step 2:** Implement; run both suites. Expected: new tests PASS; lib-equals-staging may fail until Task 6.
- [ ] **Step 3:** Commit `feat(drivers): power supply spec sheet page`.

### Task 6: Mirror to n8n

- [ ] **Step 1:** Paste the changed libs into the staging nodes (`n8n_workflows/SPEC_SYNC.md`); `python tools/build_spec_sync_workflow.py --env production`; run the node test. Expected: PASS.
- [ ] **Step 2:** Commit, push, open the PR. After merge and owner OK: `update_workflow` + byte compare + `publish_workflow` on staging `NW0NxiyqKyeVrkOJ` and production `j2Dkbi1jOGZS4bKb`.

### Task 7: Data and first sheet (owner approval before each write)

- [ ] **Step 1 (owner):** Remove `#for-use-msg` from the power-supply page; order Allowed Options Control, Voltage Output, Wattage, Form.
- [ ] **Step 2:** After deploy + `bench migrate`, via System Console (`commit 0` then `commit 1`, `skip_listing_push`): create Form records (JBOX, IP66, DIN, MINI); fill Universal 30W/60W/96W spec fields and input protocol dimming ranges from the reference; set variant `form`; template Series `PS`, safety certifications, -40 to 60 °C, Spec Gallery "Wiring Diagram" rows.
- [ ] **Step 3:** Save the template: `wattage_specs` with 14 labels × 3 columns; Specifications without `TBD`.
- [ ] **Step 4:** Generate Spec; compare with the reference. Then DIN Rail (one column, no headers) and Mini.
