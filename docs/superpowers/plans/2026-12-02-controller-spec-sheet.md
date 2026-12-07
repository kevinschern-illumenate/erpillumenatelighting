# Controller Spec Sheet Generation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** "Generate Spec" on `ilL-Controller-Template` BLED-PWM-5C-SF produces the 2-page reference sheet, with the specs, Part Number Builder and Product overview calculated from records.

**Architecture:** The controller spec rows are rebuilt in the shared `_enrich_controller_specs` (`webflow_export_v2.py`), fed by 4 new fields on `ilL-Spec-Controller`. The controller Part Number Builder already comes from the template's Allowed Options (no calculation change, pinned by a test); the Series block and the Product overview image are filled by the n8n formatter, which is mirrored in the staging node and the production build.

**Tech Stack:** Frappe/ERPNext (Python, `unittest` with Frappe doubles), n8n Code nodes (JS, `node` tests), System Console for production data.

**Spec:** `docs/superpowers/specs/2026-12-02-controller-spec-sheet-design.md`

## Global Constraints

- Input Voltage format stays as today: `12-24 VDC`.
- Dimensions format: inches then mm, per dimension, joined by ` × `, using the existing `template_calculations.dimension_part` (`3.58” (91mm)`, curly inch mark). My call: the owner wrote a straight `"`; the existing helper's curly mark is the established convention (owner, 2026-11-12).
- Output Type is not used; the row is **Output Protocol** (`output_protocols` > protocol). Input Signal is `input_protocols` > protocol.
- Part Number Builder step labels are the Allowed Option's own option type names (Controller Type, Channels, Mounting Type, and Zones / Input Protocol / Output Protocol / Wireless Protocol when present).
- Channels option code is `5C` (entered in data, already done by the owner). Only Series is typed on the template.
- Production site config `webflow_sync_scope` already includes Controller.
- Templates save with `doc.flags.skip_listing_push = True`; no Webflow push is queued.
- Tests run as `python -B -m unittest discover -s tests/portal_unit` and `node tests/portal_unit/spec_sync_workflow.test.cjs` (`.github/workflows/b2b-contracts.yml`).
- Do not touch Fixture, Tape-Neon, Driver, LED Sheet or Kit output.

## Correction found while planning (design doc updated)

The design said "the Series step is new". It is not a configurator step: the sheet's SERIES block is fixed text the formatter fills from `data.product_slug` (the **template code**, `BLED-PWM-5C-SF`) with the description `"ilLumenate " + product_name`. For a controller it must show `BLED` (the template's `series` link) and `ilLumenate Bluetooth Mesh Decoder`. Task 4 does this, for controllers only.

## Review Focus

1. A controller spec record with some of the new fields empty (no temperature, no protection, `channels` 0): the row is omitted, never `None`, `0`, or a crash.
2. Re-saving a template that already holds the old calculated rows (`Dimming`, `Available Models`): no duplicates, no stale rows, exactly 9 rows for BLED-PWM-5C-SF.
3. A controller template with no `series`: the Series block falls back to the template code, as today.
4. Several Overview gallery rows, or none: all shown, or the section hidden.
5. A float such as `max_a_per_channel` 2.5 or 3.0 prints `2.5A` / `3A`, and an input protocol also listed as an output protocol is not dropped from the Output Protocol row.

---

### Task 1: New fields on `ilL-Spec-Controller`

**Files:**
- Modify: `illumenate_lighting/illumenate_lighting/doctype/ill_spec_controller/ill_spec_controller.json`
- Test: `tests/portal_unit/test_controller_spec_rows.py` (created here, extended by Task 2)

**Interfaces:**
- Produces: fields `dimming_range` (Data), `protection` (Small Text), `operating_temp_min_c` (Float), `operating_temp_max_c` (Float) on `ilL-Spec-Controller`, in a new "Specification Sheet" section after `physical_section`'s fields.

- [ ] **Step 1: Write the failing test** `test_new_fields_exist_in_doctype_json`: loads the doctype JSON and asserts the four fieldnames are in `field_order` and in `fields` with the types above.
- [ ] **Step 2: Run** `python -B -m unittest tests.portal_unit.test_controller_spec_rows -v` (from `tests/portal_unit` if imports need it, as other tests there do). Expected: FAIL.
- [ ] **Step 3: Add the four fields** (and a section break `sheet_section`, labelled "Spec Sheet") to `field_order` and `fields`, with labels "Dimming Range", "Protection", "Operating Temp Min (°C)", "Operating Temp Max (°C)". No patch is needed; `bench migrate` adds the columns.
- [ ] **Step 4: Run the test.** Expected: PASS.
- [ ] **Step 5: Commit** `git add -A && git commit -m "feat: add spec sheet fields to ilL-Spec-Controller"`.

### Task 2: Calculated controller specification rows

**Files:**
- Modify: `illumenate_lighting/illumenate_lighting/api/webflow_export_v2.py` (`_enrich_controller_specs`, ~line 1891; `_VARIANT_TEMPLATE_ENRICHMENT`, ~line 1994)
- Modify: `illumenate_lighting/illumenate_lighting/template_calculations.py` (`MANAGED_LABELS` ~line 74, `SKIPPED_LINKED_ROWS` ~line 118)
- Test: `tests/portal_unit/test_controller_spec_rows.py`

**Interfaces:**
- Consumes: Task 1's fields; `template_calculations.dimension_part(mm) -> str`.
- Produces, in `webflow_export_v2.py` (pure, no Frappe):
  - `controller_temperature_text(min_c, max_c) -> str | None`: `(-25, 55)` → `-13°F (-25°C) to 131°F (55°C)` (°F = `round(c * 9 / 5 + 32)`); `None` if either is missing.
  - `controller_power_text(max_a_per_channel, channels, max_load_amps) -> str | None`: `(3, 5, 15)` → `3A × 5CH Max. 15A`; `(2.5, 4, None)` → `2.5A × 4CH`; `None` when `max_a_per_channel` or `channels` is falsy. Numbers print with `:g`.
  - `controller_dimensions_text(width_mm, height_mm, depth_mm) -> str | None`: `(91, 37, 21)` → `3.58” (91mm) × 1.46” (37mm) × 0.83” (21mm)`; skips a missing dimension; `None` if all are missing. Import `dimension_part` inside the function (the modules import each other lazily).
- `_enrich_controller_specs` rows, in this order (`display_order`), each only when its value exists:

| label | order | value |
|---|---|---|
| Input Voltage | 15 | unchanged (`12-24 VDC`) |
| Input Signal | 20 | labels of `input_protocols` > protocol, `, `-joined, with the existing attribute-options payload |
| Output Voltage | 25 | `f"{channels} × ({input voltage text})"`; omitted without `channels` or input voltage |
| Output Protocol | 30 | labels of `output_protocols` > protocol (same payload shape; a protocol in the input list is still included) |
| Output Power | 35 | `controller_power_text(...)` |
| Dimming Range | 40 | `dimming_range` |
| Protection | 45 | `protection` |
| Dimensions | 75 | `controller_dimensions_text(width_mm, height_mm, depth_mm)`, `spec_unit` `""` |
| Operating Temperature | 80 | `controller_temperature_text(...)` |

  The old `Dimming` row is removed from the controller. Factor the repeated protocol lookup into `_controller_protocol_options(rows) -> list[dict]` (same dict shape as today's `protocol_options`).
- `MANAGED_LABELS` gains `Input Signal`, `Output Protocol`, `Output Power`, `Dimming Range`, `Protection`, `Available Models` (so an old calculated row is rebuilt, not kept as a "hand-typed" one). `SKIPPED_LINKED_ROWS["Controller"] = ("Available Models",)` (the reference sheet shows 9 rows; the web listing keeps it).

- [ ] **Step 1: Write failing tests** in `test_controller_spec_rows.py`: one per pure helper with the examples above plus the `None` cases (`controller_power_text(0, 5, 15)` is `None`; `controller_temperature_text(None, 55)` is `None`); and `test_bled_5c_rows_match_the_reference`, which runs `_enrich_controller_specs` against a Frappe double holding BLED-5C values (min 12, max 24, `VDC`, channels 5, max_a 3, max_load_amps 15, input protocol label `Bluetooth Mesh`, output protocol label `PWM`, 91 × 37 × 21 mm, -25 to 55 °C, `dimming_range` `0 - 100%`) and asserts the 9 `(spec_label, spec_value)` pairs in order. Use `load_service` and `Record` from `test_services.py` as `test_spec_sheet_steps.py` does; patch `frappe.get_doc` and `frappe.db.get_value`.
- [ ] **Step 2: Run the file.** Expected: FAIL (helpers undefined).
- [ ] **Step 3: Implement** the three helpers, the rewritten `_enrich_controller_specs`, the `MANAGED_LABELS` and `SKIPPED_LINKED_ROWS` changes. Also add `test_available_models_skipped_for_controllers` asserting `SKIPPED_LINKED_ROWS["Controller"]`.
- [ ] **Step 4: Run** `python -B -m unittest discover -s tests/portal_unit`. Expected: all pass, including the existing `test_template_calculations.py` parity cases. If a parity fixture for Controller changes because of the rows above, regenerate that fixture and say so in the commit message (these are intentional changes).
- [ ] **Step 5: Commit** `feat: calculate controller spec sheet rows`.

### Task 3: Pin the controller Part Number Builder

No calculation change: `populate_controller_configurator_options` already builds steps from Allowed Options with the option type names as labels and still reads Zones, Input/Output Protocol and Wireless Protocol when present.

**Files:**
- Test: `tests/portal_unit/test_template_calculations.py` (add), data in `tests/portal_unit/template_calculation_cases.py` (add a `controller_template` scenario)

- [ ] **Step 1: Write the test** `test_controller_steps_use_the_allowed_option_type_names`: a template with Controller Type (attribute `PWM`, code `PWM`), Channels (value `5`, code `5C`), Mounting Type (attribute `Surface Mount`, code `SF`) gives steps whose `option_label`s are `Controller Type`, `Channels`, `Mounting Type`, with codes `PWM`, `5C`, `SF`. A second case adds a Zones row and a Wireless Protocol row and asserts those steps appear too.
- [ ] **Step 2: Run it.** Expected: PASS already (it pins existing behavior). If it fails, the implementer fixes `populate_controller_configurator_options` minimally and reports why.
- [ ] **Step 3: Commit** `test: pin controller part number builder steps`.

### Task 4: Series block for controllers

**Files:**
- Modify: `illumenate_lighting/illumenate_lighting/spec_sheet_data.py` (add `series_details`, merge into the template section built by `build`)
- Modify: `n8n_workflows/lib/spec_sheet_record.js` (copy `series_code`, `series_name`)
- Modify: `n8n_workflows/lib/ill_format_data_to_inject.js` (~lines 262-265)
- Test: `tests/portal_unit/test_spec_sheet_data.py`, `tests/portal_unit/spec_sync_workflow.test.cjs`

**Interfaces:**
- Produces: `series_details(series: str | None) -> dict` returning `{"series_code": <ilL-Attribute-Series.code>, "series_name": <series_name>}`, or `{}` when `series` is empty or has no record. The template section of `get_spec_sheet_data` carries `series_code` and `series_name` for `ilL-Controller-Template` only.
- Formatter rule, only when `data.product_type === 'Controller'` and `data.series_code` is set: `#series-code` text is `data.series_code.toUpperCase()`, `#series-btn` `data-code` the same, and `#series-desc` is `"ilLumenate " + data.series_name`. Otherwise unchanged (`product_slug`, `"ilLumenate " + product_name`).

- [ ] **Step 1: Write failing tests:** `test_series_details_for_a_controller_template` (Python; double returns code `BLED`, name `Bluetooth Mesh Decoder`) and `test_series_details_empty_without_a_series`; a `node` test in `spec_sync_workflow.test.cjs` that runs the formatter's series block against a minimal DOM (follow how that file already exercises the formatter, if it does; otherwise assert the lib source contains the controller branch).
- [ ] **Step 2: Run both.** Expected: FAIL.
- [ ] **Step 3: Implement** `series_details`, the record fields, and the formatter branch.
- [ ] **Step 4: Run** the Python suite and `node tests/portal_unit/spec_sync_workflow.test.cjs` (the lib/staging equality check will fail until Task 6; expected at this point).
- [ ] **Step 5: Commit** `feat: controller series block from the template series`.

Note (not in scope): `api/spec_sheet_steps._strip_series` strips the template name from a schedule line's part number; for a template named `BLED-PWM-5C-SF` it strips the whole part number, so packet fills of a multi-value controller would fall back to defaults. Raise it with the owner after this ships.

### Task 5: Product overview image

**Files:**
- Modify: `n8n_workflows/lib/ill_format_data_to_inject.js` (after `gallerySection(...)` calls, ~line 726)
- Test: `tests/portal_unit/spec_sync_workflow.test.cjs`

**Interfaces:**
- Consumes: `data.spec_gallery` rows `{section, title, image}`; the page's `#product-overview` section holding one `img#product-overview-img` (owner fixed the id duplicate on 2026-12-02).
- Produces: a block that takes the rows with `section === 'Overview'` and an image; the first fills `#product-overview-img`; each further row is a copy inserted after it (id removed, `src` set, `srcset` and `loading` removed, as `gallerySection` does); no rows hides `#product-overview` (`style.display = 'none'`).

- [ ] **Step 1: Write the failing test:** with a minimal DOM, no rows hides the section; two rows give two images with the two URLs.
- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Implement** the block.
- [ ] **Step 4: Run the node test.** Expected: block test passes.
- [ ] **Step 5: Commit** `feat: product overview image on spec sheets`.

### Task 6: Mirror the formatter into staging and production

**Files:**
- Modify: `n8n_workflows/spec_sync_staging.json` (nodes `(ilL) Format Data to Inject` and `Get Product Info`), `n8n_workflows/spec_sync_production.json`

- [ ] **Step 1:** Paste the two changed lib files into their staging nodes' `jsCode` (procedure in `n8n_workflows/SPEC_SYNC.md`: keep `name`, `nodes`, `connections`, `settings`; nodes sorted by name).
- [ ] **Step 2:** `python tools/build_spec_sync_workflow.py --env production`.
- [ ] **Step 3:** `node tests/portal_unit/spec_sync_workflow.test.cjs`. Expected: PASS (lib equals staging node).
- [ ] **Step 4:** Commit and push. **Owner step:** import/publish the staging and production workflows in n8n (`j2Dkbi1jOGZS4bKb` production, `NW0NxiyqKyeVrkOJ` staging). The agent cannot publish from this session.

### Task 7: Fill and verify BLED-PWM-5C-SF on production (owner approval before each write)

Through System Console (`commit 0` dry run, then `commit 1`), one document per call, `doc.flags.skip_listing_push = True`.

- [ ] **Step 1:** After deploy and `bench migrate`, set on the variant's `ilL-Spec-Controller`: `dimming_range` `0 - 100%`; `protection` `Short-circuit, over-temperature, over-current, and reverse polarity protection, with automatic recovery`; `operating_temp_min_c` -25, `operating_temp_max_c` 55; confirm `channels` 5, `max_a_per_channel` 3, `max_load_amps` 15, 91 × 37 × 21 mm, input and output protocols.
- [ ] **Step 2:** On the template: Webflow Category, sublabel `5 CHANNEL BLE DECODER`, hero image, dimensions image, certifications (CE, FCC, RoHS, UL, WEEE), one Spec Gallery row (section `Overview`, the wiring diagram), an enabled Target Brand `illumenate`; remove the blank 4th Allowed Option row.
- [ ] **Step 3:** Save the template; expect exactly 9 specification rows and steps `PWM`, `5C`, `SF`.
- [ ] **Step 4:** Run Generate Spec; compare the PDF with the reference (title, sublabel, 9 rows, Product overview, Dimensions, SERIES `BLED` / TYPE `PWM` / OUTPUT `5C` / MOUNTING `SF`, footer fields). Fix differences; then repeat per controller with its own field values and `NC` channel codes.
