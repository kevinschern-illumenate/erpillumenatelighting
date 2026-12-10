# Fixture Schedule Spec Submittals on Reigine's Generated Spec Sheets: PDR and Implementation Plan

2026-12-10 · branch `claude/cool-goodall-aj9u3y` · read at HEAD `0ea18eb` · status: **WP0 to WP4 and WP7 built (see 0. As implemented); WP5 deferred (D5); WP6 waits for a release of soak**

Audience: the engineer (or chat) who implements this, and Kevin for the decisions in section 9. Paths are
repo-relative. `api/`, `portal/` and `doctype/` mean `illumenate_lighting/illumenate_lighting/api/` and so
on. "Reigine's generator" is `github.com/reigine-illuminate/erpnext-pdf-generator`
(`erpnext-pdf-generator.vercel.app/api`, Puppeteer), fed by the n8n workflow `Spec Gen & Webflow Sync`.

**How this was investigated.** Read: both spec-sheet plans, the n8n page script
(`n8n_workflows/lib/ill_format_data_to_inject.js`), the product-page script
(`webflow_scripts/configured-spec-sheet.html`), `api/spec_sheet_steps.py`, `api/spec_sheet_fill.py`,
`portal/packets.py`, the schedule line and configured-build doctype fields, and the existing tests. Ran
`tests/portal_unit/test_spec_sheet_*.py` and `test_packets.py`: all pass except two unrelated
`test_spec_sheet_job` tests (`test_a_successful_run_registers_the_file`, `Bulk` and `Job`,
`'NoneType' object has no attribute 'spec_sheet_generated'`), which already fail at this HEAD.
**Not done:** the generator repo is not attached to this session (`list_repos` returned nothing), so the
sheet contract in section 4 is inferred from this repo's code, its tests and the plan docs, not from
the generator's source. No live site, no real generated PDF, no staging was touched. Every claim marked
**(verify)** needs one of those.

---

## 0. As implemented (2026-12-10)

Built on the recommended decisions: D1 (on by default, `generated_spec_submittals = 0` is the kill
switch), D2 (the build wins), D3 (packets flatten), D4 (206 Lighting stays on the old path), D5 (Webflow
download and public LED sheet not moved), D7 (fall back to the unfilled generated sheet), D8 (the
optional `configured_part_number` and `quantity` fields are filled once the generator adds them).

**The sheet contract was checked on real sheets.** Generator-made sheets for ILL-SH01-SW, led-hd-sw,
non-cow-sw and KIT-RA01 were read from staging (GET only) and the real `part_no_configurator` rows of
nine templates. The "(verify)" items in sections 3 and 4 are settled in
`docs/SPEC_SHEET_FORM_CONTRACT.md`. What the code assumed and was wrong about:

- **A free Length has no `step_N` radio**, only `display_step_N`; the old fill reported it "missing" and
  never wrote the length.
- **A fixture's Output Level options are a `{"lensMap": {...}}` object**, not a list; the old resolver read
  no codes for that step, so the fixture output was never selected.
- **Rows with no options are left off the sheet** (`led-hd-sw` steps 4 and 5, `cob-sd-sw` step 7).
- **Single-option steps come preselected with their box filled**; flattening dropped those boxes' text.
- **A blank feed length is the radio option `Endcap`** (`None (Endcap)` on sheets from 2026-12-07).
- **A CCT code can contain `+`** (`RGB+1840K`), so a compound tag splits only on `+<step>:`. The page
  script's `highlightMatch` splits on every `+`, so the website popup misses CCT highlights for such
  codes. It is not changed here (`webflow_scripts/` is out of scope); the server does it right and a test
  pins the difference (`test_spec_sheet_contract.PageScriptParity`).

| WP | Built | Where |
|---|---|---|
| WP0 | Real sheets reduced to their form (`tools/spec_sheets/strip_generated_sheet.py`) and real template rows as fixtures; the contract doc; a contract test that also fills each real sheet end to end and compares every St. Helens highlight with the page script under node | `tests/fixtures/spec_sheets/`, `docs/SPEC_SHEET_FORM_CONTRACT.md`, `tests/portal_unit/test_spec_sheet_contract.py`, `tools/spec_sheets/tests/test_strip_generated_sheet.py` |
| WP1 | `selections()`: the build's choices first (fixture, tape/neon, LED sheet `sku_*` codes and option names; kit, power supply and controller selections), each reserving its own part number token; the part number for the rest, length (`36.0`, `120`, LED sheet `48X48`) and feeds (end feed last; a tape's bare leader `10`; a blank length when the feed has none); disagreements warned; per-step `sources` | `api/spec_sheet_steps.py`; `test_spec_sheet_steps.py` (`Selections`, `ResolveFamilies`) |
| WP2 | Compound tags, blank options, display-only steps, pre-filled boxes kept, `sheet_version` (a `/Keywords` `ill-sheet:<v>` token or `/IllSheetVersion`, else `inferred:<style>`), `highlight_tags` per tag | `api/spec_sheet_fill.py`; `test_spec_sheet_fill.py` |
| WP3 | Default on; tiers 1 filled, 2 unfilled generated sheet, 3 older submittal; tier kept in provenance for pinned retries; provenance adds `sources`, `config_hash`, `sheet_version`, `highlight_tags`, `part_number`; the Issue Log opens with the count per tier | `portal/packets.py`; `test_packets.GeneratedGather`, `test_driver_submittal` |
| WP4 | `readiness` lists Active, Active + Live and Internal Only templates (it missed Active + Live), with `stale_steps`, `sheet_version` and `reasons`; `regenerate_stale` (System Manager, dry run first) queues the bulk Generate Spec job; `preflight(schedule)` for staff; a "Generated spec sheets" section on the Spec Submittal Readiness page | `api/spec_sheet_steps.py`, `page/submittal_readiness/submittal_readiness.js`; `test_spec_sheet_steps.Readiness`, `Preflight` |
| WP7 | This section; the redesign plan 4.21; `docs/PRINT_FORMATS.md`; training module 03 and the Day 4 session | docs |

**Choices made while building (review these):**

1. **Tier 2 also makes the packet INCOMPLETE.** Section 5.3 said tier 3 only; the acceptance table in
   section 8 expects a stale-sheet fallback to be INCOMPLETE. Both tiers mean the dealer's selections are
   missing from that line, so both keep the packet in the staff queue.
2. **A jointed fixture keeps its length.** The `J(...)` part number writes the overall ordered length, which
   is what the Length box means; only its feeds are skipped (they are per segment).
3. **Groups read the group part number**, not each member's: `api/group_part_number.py` builds it from the
   runs' shared prefix, so every option step is there. Length and feeds are per run and left blank.
4. **Tokens no step took are warned only when a step is unresolved** (a tape's `12MM` width is not a step).
5. **A leader length the sheet does not offer is warned, not selected** (a St. Helens part number's `E1`:
   the sheet offers 2 ft and up).
6. **`readiness` is readable by the page's readers** (catalog, engineering, design review), not only System
   Managers; `regenerate_stale` stays System Manager only, like the bulk job it queues.

**Found on staging, to act on:** the St. Helens sheet (`_4D9880`, 2026-11-24) lacks Output `550`, which
the template now offers on the white lens; `readiness` reports it stale. Regenerate it, then any other
template `readiness` lists as stale (the tape and neon sheets also predate their highlight rules).

**Not done:** WP5 (D5), WP6 (after a release with the flag on), the generator asks in section 6 (sent to
Reigine as `docs/SPEC_SHEET_FORM_CONTRACT.md`), and a staging packet run (section 8 acceptance), which
needs the branch deployed.

---

## 1. Summary

The ask: schedule spec submittals should be Reigine's generated spec sheets, with the dealer's choices
from configuration already filled into the sheet's form fields (the Part Number Builder radios and code
boxes, the project footer fields) and the matching spec values highlighted.

**Most of the plumbing already exists.** It was built on 2026-11-23 behind the site-config switch
`generated_spec_submittals` (default off) and was specified in `docs/erpnext_spec_sheet_redesign_plan.md`
section 4.21. With the switch on, `portal/packets.py::_generated_sheet` resolves each line's template
sheet, reads the part number into the builder steps (`api/spec_sheet_steps.py`), fills and flattens the
sheet (`api/spec_sheet_fill.py`), and assembles a packet of: fixture schedule print format, contents
page, one filled sheet per line. So this is **a hardening and cut-over project, not a greenfield build.**

The work, in priority order:

1. **Read the dealer's selections from the configured build, not by parsing the part number.** Today the
   part number is the source and the build is only cross-checked, with warnings.
2. **Close the highlight gap.** The server fill cannot match the compound `a+b` tags that fixture sheets
   have carried since 2026-11-24, so fixture output, lens and rating highlights never appear in packets.
3. **Make the generated path the default** with a real fallback policy, instead of an opt-in flag whose
   failures quietly drop back to the old fillable PDFs.
4. **Settle the contract with Reigine** (a missing `line_summary` field, a sheet version marker, label
   conventions) and pin it with a real generated sheet in the tests.
5. **Retire the fillable-PDF path** in phases once the generated path has soaked.

---

## 2. Goals and non-goals

**Goals**

- G1. A dealer's schedule packet contains, per ilLumenate line, the template's current generated spec sheet
  with that line's configuration pre-selected and highlighted, and the project, fixture type and
  location filled in.
- G2. The filled values come from the build the dealer configured, so they cannot drift from what was
  priced and ordered. Where build and part number disagree, the packet still issues and staff see why.
- G3. One spec PDF per template (the generated sheet), as decided in the redesign plan 4.21. Retire
  `spec_submittal_template`, the three mapping doctypes and the fill code in `api/spec_submittal.py`.
- G4. Server output matches what the visitor gets from the website's Configure Spec Sheet popup for the
  same selections (same `<step>:<code>` token semantics).

**Non-goals (this project)**

- Changing the generator's layout, the n8n page script or the sheet design. Those are Reigine's and the
  owner's. Section 6 lists the few additions we ask for.
- 206 Lighting. It stays on the old path (owner, 2026-11-23).
- Commercial content. A sheet carries no price, cost or customer data. The fill adds only project text.
- Other-manufacturer lines (`manufacturer_type = OTHER`) and approved Item literature. Unchanged.

---

## 3. Current state (verified at HEAD)

### 3.1 The data path

| Step | Code | What it does |
|---|---|---|
| Entry | `api/spec_submittal.py::generate_spec_submittal_packet` (line 1128) | Whitelisted. Calls `portal/packet_jobs.request`, which runs `portal/packets.generate` as a job. |
| Switch | `portal/packets.py::generated_enabled` | Site config `generated_spec_submittals`, default **off**. When on, `generate` sets `include_cover = False`, uses `print_schedule_pdf` and `print_contents_html`, and skips `full_literature` (FULL is then the same as standard). |
| Per line | `packets.gather(..., generated=True)` | For `ILLUMENATE` and `ACCESSORY` lines calls `_generated_sheet`; on any exception it records an Issue Log warning and **falls through to the old path**. |
| Resolve | `api/spec_sheet_steps.resolve(schedule, line)` | Returns template, sheet URL, part number, `steps` `{step: code}`, footer `text`, `warnings`. Returns None (old path) for OTHER lines, 206 templates, templates with no `spec_sheet`. |
| Fill | `api/spec_sheet_fill.fill(...)` | pypdf only. Sets footer text fields, selects `step_N` radios by `/Opt` code (widget state = index), fills `display_step_N`, draws highlight boxes from the PDF Subject, flattens, checks page count. |
| Save | `packets._generated_sheet` | Saves under the export job, `source_kind = "generated_sheet"`, provenance holds template, source sha256, steps, unmatched, highlight count. |

Steps come from `part_no_configurator` rows on the template (`ilL-Child-Webflow-Configurator-Option`:
`option_step`, `option_type`, `option_label`, `allowed_values_json`, ...). Steps 90 and up are lookups and
are excluded.

### 3.2 What a build stores (the data a better resolver can use)

| Line type | Where the dealer's choices live |
|---|---|
| Linear fixture | `ilL-Configured-Fixture`: `sku_environment_code`, `sku_cct_code`, `sku_lens_code`, `sku_fixture_output_code`, `sku_mounting_code`, `sku_finish_code`, `sku_feed_direction_start_code`, `sku_feed_direction_end_code`, `sku_endcap_*`, lengths (`requested_overall_length_mm`, `manufacturable_overall_length_mm`), `display_part_number`, `build_snapshot_json` |
| LED tape / COB / neon | `ilL-Configured-Tape-Neon`: `sku_cct_code`, `sku_output_code`, `sku_environment_code`, `sku_pcb_mounting_code`, `sku_pcb_finish_code`, `sku_feed_type_code`, `environment_rating`, `pcb_mounting`, `pcb_finish`, `mounting_method`, `finish`, `feed_direction`, `lead_length_inches`, `part_number` |
| LED sheet | `ilL-Configured-LED-Sheet`: `sku_*` codes, `selected_*`, `part_number` |
| Group | `ilL-Configured-Group` (`family`, `template`, `build_snapshot_json`) and the line's `group_part_number` |
| Extrusion kit | **No build doc.** The line holds `variant_selections` JSON (`selections`, `resolved_items`, `part_number`, ...) and `ill_item_code`. Reader: `api/spec_submittal.kit_configuration`. |
| Power supply / controller | The line's `variant_selections` (`product_category = "Driver"`), read by `portal/driver_configuration.py::driver_configuration` |

### 3.3 The sheet contract as this repo assumes it **(verify against the generator)**

- Text fields `project_name`, `fixture_type`, `project_location` with a widget on every page. `line_summary`
  is expected but the generator does not produce it yet (redesign plan 4.21, "still to do").
- A radio group `step_<option_step>` per Part Number Builder step. `/Opt` lists the option codes in
  order; widget states are the **indexes** (`/0`, `/1`), not the codes. The series step is `step_0`,
  or `step_S` when a template already uses step 0 (LED Neon's IP Rating).
- `display_step_<N>` text boxes above each step. The fixture Length is a free text field (`data-input-step`).
- The PDF Subject: a JSON list `{code, pageIndex, x, y, width, height, isRow}`. `code` is space-separated
  `<step>:<code>` tags. A tag `<a>+<b>` means both selections are needed (fixture Output x Lens cells).
- A blank-code option (a feed length's "None (Endcap)", "Endcap" on sheets made before 2026-12-07) is
  labelled, not coded. The product-page script matches it by label (`BLANK_OPTIONS`).

Highlight rules per category live in the n8n node (`HIGHLIGHT_RULES`, `TAPE_RULES`, plus the page-script
tagging E2 to E5 from `fixture_tokens` and `tape_tokens`): Extrusion Kit, Fixture Template, LED Tape,
COB Tape, LED Neon. **LED Sheet, Driver and Controller have no highlight rules**; they get only the
radio/code fill.

---

## 4. Findings: gaps between the built path and the goal

| # | Finding | Evidence | Impact |
|---|---|---|---|
| F1 | **Compound `a+b` highlight tags are never drawn on the server.** `_draw_highlights` builds `tags = set(box.code.split())` and tests `tags & tokens`, so a tag like `5:500+3:WH` can never match. The browser script handles it (`highlightMatch`: each alternative's `+` parts must all be selected). | `api/spec_sheet_fill.py:204-205` vs `webflow_scripts/configured-spec-sheet.html:29-30`. The fixture tagging shipped 2026-11-24/25, after the server fill (2026-11-23). | Fixture packets lose the Output Options table, delivered-lumens cells and any other cell tagged with `+`. Single-token rows (CCT, lens, mounting, finish lists) still work. The two outputs differ for the same selections. |
| F2 | **The part number is the source of truth for the steps; the build is only a cross-check.** `steps_from_part_number` walks tokens and takes "the first unused token that fits"; `compare_with_build` only warns. | `api/spec_sheet_steps.py:127-226, 400` | Same code in two steps (WH lens, WH finish) is assigned by token order, which the module's own docstring says does not always follow step order. A wrong radio is silent unless the SKU field disagrees. Kits have no build, so nothing cross-checks them. |
| F3 | **The cross-check map is incomplete.** `_SKU_FIELDS` has no Length, feed directions or feed lengths for fixtures, no IP Rating, PCB Mounting, PCB Finish or feed steps for tape/neon (it maps `Environment Rating`, but the tape templates use `IP Rating`), nothing for kits, drivers or controllers. The builds do store these (`sku_pcb_mounting_code`, `sku_pcb_finish_code`, `environment_rating`, `sku_feed_direction_*_code`). | `api/spec_sheet_steps.py:43-64`; option types seen in `doctype/ill_webflow_product/ill_webflow_product.py:872-876,1927-1930` | Disagreements on the newest, most-edited steps go unreported. **(verify)** the exact `option_type` strings on a live tape and neon template. |
| F4 | **Off by default, and failures fall back silently.** `generated_spec_submittals` is opt-in per site; any exception in `_generated_sheet` yields a warning and the old fillable-PDF submittal. A mapping or template problem on either path hides as the other path working. | `portal/packets.py:150-229, 272-278` | Dealers on a site without the flag still get fillable-PDF submittals. With the flag, regressions are warnings in a staff-only log. |
| F5 | **No sheet version marker; staleness is inferred.** The fill reports `highlight_style` `rows` vs `steps` and `unmatched` codes after the fact. A sheet generated before a template option changed still fills, minus the new option. | `api/spec_sheet_fill.py:80-84`; `api/spec_sheet_steps.readiness` | Packets can carry a stale sheet and only a note says so. Regenerating sheets is a manual n8n step per template per site. |
| F6 | **`line_summary` does nothing yet.** The resolver computes qty, built length, runs, watts and the supplies that power the line; the fill skips the field because the sheet lacks it. | plan 4.21; `api/spec_sheet_steps.py:285-315, 402` | Dealer and installer-facing facts the old submittal printed are missing from the sheet. |
| F7 | **The old path still has many consumers.** Webflow "Download Spec Sheet" (`api/spec_sheet_generator.py`), public LED sheet (`api/public_sheet.py`), `portal/build_documents.generate_group`, the Submittal Readiness page (`api/submittal_readiness.py`, `page/submittal_readiness`), product readiness ("Attach a fillable PDF template"), the `spec_submittal` link on the configured builds, the mapping doctypes and their generators in `tools/fixture_builder`. | plan 4.21 table; `grep generate_filled_` | Retirement (G3) is wider than the packet. |
| F8 | **Unit tests use synthetic PDFs only.** `tests/portal_unit/test_spec_sheet_fill.py::generated_sheet` hand-builds a PDF "shaped like the generator's output". | test file header | A generator change (field naming, Subject shape, widget states) would pass CI and break packets. F1 is the kind of drift this misses. |
| F9 | **Packet size with filled sheets is unmeasured.** The merge already stores identical objects once (`_merge_pdfs` calls `_shrink_losslessly`; test `PacketCompression`, which uses repeated identical copies). Filled copies are rewritten by `fill` (`PdfWriter(clone_from=...)`, appended content streams, widgets removed), so fonts and images may or may not still be byte-identical across lines. | `api/spec_submittal.py::_merge_pdfs`; `tests/portal_unit/test_packets.py::PacketCompression` | Large schedules may produce large PDFs. **(verify)** with a 30-line schedule on staging; add a test that merges several filled copies of one real sheet and asserts the size is well under N times one sheet. |
| F10 | **Driver and controller lines depend on their templates' new step radios.** Their sheet pages shipped 2026-12-02 and 2026-12-08, with no highlight rules and no SKU cross-check. | `git log` for `1d1af3f`, `1a65fd7`; `spec_sheet_steps._template_for` | **(verify)** that driver and controller sheets expose `step_N` and that the variant selections fill them. |

---

## 5. Target design

### 5.1 Selection resolver: build first, part number second

Replace "parse the part number" with a small, family-aware resolver that returns
`{step: code}` plus a `source` per step (`build`, `part_number`, `default`) and warnings.

```
selections_for_line(schedule, line, template_rows) -> {steps, display, sources, warnings}
```

- **Per-family adapters** read the build into option types:

  | Family | Reads | Option types it can set |
  |---|---|---|
  | Linear fixture | `ilL-Configured-Fixture` sku and feed fields, lengths | Environment Rating, CCT, Lens Appearance, Output Level, Mounting Method, Finish, Length, Start/End Feed Direction, Start/End Feed Length |
  | Tape / neon | `ilL-Configured-Tape-Neon` sku fields and option links | CCT, Output Level, IP Rating, PCB Mounting, PCB Finish, Mounting Method, Finish, Start/End Feed Direction and Length |
  | LED sheet | `ilL-Configured-LED-Sheet` sku and `selected_*` | Environment Rating, CCT, Output Level, Mounting Method, Finish |
  | Group | `ilL-Configured-Group.build_snapshot_json` for the family template; the group part number for the rest | as the family |
  | Kit | `variant_selections.selections` (keys `finish`, `lens_appearance`, `mounting_method`, `endcap_*`, ...) | Lens Appearance, Mounting Method, Finish, Length (stock) |
  | Power supply / controller | `variant_selections` via `driver_configuration`, step names from `driver_controller_configurator.DRIVER_STEPS` | the driver or controller steps |

- **Mapping option type to the build field is data, not code in three places.** Keep it in one table next
  to the resolver. Extend the existing `_SKU_FIELDS` and `_SUMMARY_FIELDS` instead of adding a parallel table.
- **Part number as fallback and cross-check.** A step the build cannot supply (a free length with no stored
  value, a step with no adapter yet) is read from the part number as today. A step both can supply must
  agree; on disagreement **the build wins**, because it is what was priced and ordered, and the Issue Log
  says so.
- **Parity test, per family.** For every fixture the tests build, assert that rebuilding the part number from
  `steps` matches the line's part number. This is the guard that keeps the resolver, the part number
  builders (`ilL-Configured-Fixture._generate_part_number`, `_build_tape_part_number`,
  `_build_neon_part_number`, `_build_kit_part_number`, `driver_controller_configurator._build_part_number`,
  `fixture_group_order._part_number`) and the sheet in step.
- The structured `ill_configurator_request` (a Long Text on the line) and `finder_session` could also
  carry the dealer's raw picks. They are not the source: the validated build is. **(verify)** whether
  either holds anything the build lacks.

### 5.2 Fill engine

Changes to `api/spec_sheet_fill.py`, keeping its pypdf-only, no-Frappe design:

1. **Compound tags (F1).** Port `highlightMatch`: split a box's `code` on whitespace into alternatives,
   split each on `+`, and highlight when every part is in the selected token set. Case-insensitive, as now.
   Add golden tests from a real fixture sheet's Subject.
2. **Blank options.** Mirror the page script's `optionFor`: a blank selection matches the option labelled
   `None (Endcap)`, `Endcap` or `blank`. Today the server drops blank selections (`value not in (None, "")`),
   so a feed length of "none" leaves the radio unselected.
3. **Sheet version.** Read a version marker from the PDF (see 6.2). Fall back to inferring from the
   Subject, as now, when absent.
4. **Result detail.** Return which highlight boxes were drawn per tag, so provenance can prove "the Output
   cell for 500 lm/ft on the white lens was highlighted".
5. **Keep flattening for packets.** Copies merged into one packet must not share field values. If an
   editable single-line download is wanted later, it is a second mode (`flatten=False`), not the packet
   behaviour. See decision D3.

### 5.3 Packet integration

- **Make generated the default.** Invert the switch: `generated_spec_submittals` defaults **on**; setting it
  to `0` is a kill switch for one release (D1). Staging first, then production.
- **Fallback policy (F4).** Three tiers per line, each noted in the Issue Log and the manifest:
  1. filled generated sheet (`source_kind = generated_sheet`);
  2. the template's **unfilled** generated sheet (`template_spec_sheet`, the existing fallback type), with
     a note naming the reason;
  3. the legacy fillable submittal, only while the legacy path still exists (before WP6).
  Show staff, per packet, how many lines were on each tier. A packet with any tier 3 line is `INCOMPLETE`
  (the existing status for packets with notes).
- **Provenance** keeps the existing fields and adds: per-step `source`, the sheet version, the build's
  `config_hash`, and the list of drawn highlight tags. The manifest and pinning (`pinned`, `expected_sha256`)
  already handle retries; keep them.
- **Dealer-facing text.** `portal/staff.py` and the portal copy must not expose the Issue Log (it is
  staff-only today). Keep that.
- **Size (F9).** De-duplication already runs at merge. Measure a packet of filled copies first; only if
  `fill` output defeats it (for example, per-copy font subsets), make `fill` reuse the source's font and
  image objects.

### 5.4 Per-family coverage matrix (target)

| Family | Sheet | Steps | Footer text | Highlights | Cross-check |
|---|---|---|---|---|---|
| Linear fixture | `ilL-Fixture-Template.spec_sheet` | build, all steps incl. length and feeds | yes | CCT, lens, mounting, finish, rating icons, Output Options, delivered lumens, accessory titles (needs F1 fix) | full |
| Tape (LED, COB) | `ilL-Tape-Neon-Template.spec_sheet` | build | yes | CCT, PCB mounting, PCB finish, watts, run, footage by output, Output Options, rating badges | full |
| LED neon | same | build | yes | CCT, mounting, finish, outputs | full |
| LED sheet | `ilL-LED-Sheet-Template.spec_sheet` | build | yes | none today; add only if Reigine/owner asks | sku fields |
| Group | family template | group snapshot + group part number | yes | as the family | by group |
| Extrusion kit | `ilL-Extrusion-Kit-Template.spec_sheet` | `variant_selections` | yes | lens, mounting, finish, stock length | vs part number |
| Power supply / controller | driver / controller template | `variant_selections` | yes | none today | vs part number |

---

## 6. What we need from Reigine's generator **(verify with Reigine)**

The generator is a separate repo this project cannot change, so these are requests:

1. **`line_summary` text field** on every page (F6), sized for one or two lines. The server already
   computes the text. Also ask whether a full `configured_part_number` field ("Your part number") and a
   `quantity` field would be welcome; both are optional and cheap for us to fill.
2. **A sheet version marker** readable without parsing the Subject: for example a PDF custom metadata
   entry or `/Keywords` token `ill-sheet:<contract version>`, bumped when field names, state encoding,
   Subject shape or tag grammar change.
3. **Written contract**: field names, the radio state encoding (index, not code), the series step id
   (`0` or `S`), the tag grammar including `+` alternatives, the blank-option labels, and the free-text
   length field. A short markdown file in this repo (`docs/SPEC_SHEET_FORM_CONTRACT.md`) that Reigine
   reviews is enough.
4. **Stable field names across regenerations**, or a notice before a rename.
5. **Confirm** that driver and controller sheets expose `step_N` radios (F10) and whether they need
   highlight tags.
6. **Sample sheets** from staging for the fixtures in section 8 (one linear fixture with feeds and a
   free length, one tape, one neon, one kit, one driver), committed as test fixtures (F8).

---

## 7. Work packages

Sizes: S is days, M is 1 to 2 weeks. Each WP lists files, acceptance criteria and tests. Run tests as CI does:
`python -B -m unittest discover -s tests/portal_unit` (`.github/workflows/b2b-contracts.yml`); lint with
`ruff check .`.

### WP0. Contract and real fixtures (S) **[blocks WP2 to WP4]**
- Get sample generated sheets from staging for the families in section 8 and commit them under
  `tests/fixtures/spec_sheets/generated/` with a note of their template and generation date.
- Write `docs/SPEC_SHEET_FORM_CONTRACT.md` from section 3.3 and send it to Reigine with the asks in
  section 6.
- **Accept:** a unit test loads each sample with `spec_sheet_fill.inspect` and asserts the field, step and
  highlight-style expectations; the contract doc is agreed by Reigine.

### WP1. Selection resolver, build first (M)
- `api/spec_sheet_steps.py`: add `selections_for_line` with the per-family adapters (5.1), extend
  `_SKU_FIELDS`, keep `steps_from_part_number` as the fallback. `resolve` calls the new function.
- Confirm the tape and neon `option_type` strings and the fixture feed-length source before coding the
  adapters **(verify)**.
- **Accept:** for each family a line resolves the same `steps` as the part number on clean data; a build
  that disagrees with the part number yields the build's code and one warning; a kit resolves from
  `variant_selections`; the same code in two steps resolves correctly regardless of token order.
- **Tests:** extend `tests/portal_unit/test_spec_sheet_steps.py`: collisions (WH lens vs WH finish,
  tokens swapped), feeds with a blank length, free length, kit, group, tape with PCB steps, and the
  part-number parity test.

### WP2. Fill engine (S to M)
- `api/spec_sheet_fill.py`: compound tags, blank options, version marker, per-tag highlight report (5.2).
- **Accept:** on the real fixture sheet, every highlight the product-page script would draw for the same
  selections is drawn by the server, box for box.
- **Tests:** extend `tests/portal_unit/test_spec_sheet_fill.py` with `a+b` alternatives (one missing part
  means no highlight), mixed single and compound tags on one box, blank option selection, and a parity
  test that runs the JS `highlightMatch` logic and the Python port over the same Subject and tokens.

### WP3. Packet integration and fallback tiers (M)
- `portal/packets.py`: default on with kill switch, three-tier fallback, richer provenance, tier counts in
  the Issue Log and `INCOMPLETE` rule (5.3). Keep `pinned` retries working.
- `portal/packet_pages.py` (`print_contents_html`): show the source kind per line only to staff, as the
  contents page does today **(verify)**.
- **Accept:** a staging schedule with one line of each family produces a packet whose pages all come from
  the generated sheets (or the noted fallback); retry reuses pinned bytes; the packet's page count matches
  its manifest (the existing check).
- **Tests:** extend `tests/portal_unit/test_packets.py` (class `GeneratedGather`): flag default, kill
  switch, each fallback tier, `INCOMPLETE` status, pinned retry.

### WP4. Readiness and operations (S)
- Upgrade `api/spec_sheet_steps.readiness` and the Submittal Readiness page: per template show sheet
  version, has-form, step count, highlight style, and **whether the sheet's step codes match the
  template's current options** (catches stale sheets, F5). Add a schedule-level pre-flight for staff:
  "this packet will use generated sheets for N of M lines; these lines will fall back and why".
- Add a staff action "Regenerate sheets that are out of date" that queues the existing Generate Spec job
  (`spec_sheet_job.py`) per template, so site rollout needs no hand work.
- **Accept:** the report on staging lists every active ilLumenate template with a clear ready or not-ready
  reason.

### WP5. Other consumers of the old path (M) **[decision D5]**
- Webflow "Download Spec Sheet" (`api/spec_sheet_generator.py`) and public LED sheet (`api/public_sheet.py`)
  build a preview configured record and use the fillable PDF. Moving them to the same
  resolver and fill is natural (the website popup already does this in the browser). Keep out of the first
  release unless D5 says otherwise.
- `portal/build_documents.generate_group` stays until WP6.

### WP6. Retire the fillable-PDF path (M, after at least one release of soak)
In the order the redesign plan gives (4.21 item 4): verify, switch the readers, remove the readers, remove
the field, patch data (archive the attached PDFs), regenerate the schema and Catalog Builder bundle.
Removal list, from the plan's table: `generate_filled_*` and mapping code in `api/spec_submittal.py`,
`portal/pdf_mapping.py`, the doctypes `ilL-Spec-Submittal-Mapping`, `ilL-Neon-Submittal-Mapping`,
`ilL-LED-Sheet-Submittal-Mapping`, `ilL-Kit-Submittal-Mapping`, `ilL-Driver-Submittal-Mapping`,
`ilL-Controller-Submittal-Mapping`, the mapping generators in
`tools/fixture_builder/generators/`, `spec_submittal_template` on the six template doctypes and
`web_listing_schema.PLACED_FIELDS`, the "Attach a fillable PDF template" readiness issue in
`api/product_readiness.py`, the Webflow Product "Spec Submittal" document row (`ill_webflow_product.py`
about line 1791), `public/catalog_builder/catalog-builder.js`, and `tools/check_pdf_fidelity.py`. Export
the mapping data before deleting the doctypes.

### WP7. Docs and training (S)
- Update `docs/erpnext_spec_sheet_redesign_plan.md` 4.21 as the status record; `docs/PRINT_FORMATS.md`
  (line 121); `docs/training/` module 03 and the Day 4 session (Reigine's segment).

---

## 8. Test and acceptance plan

**Unit (CI).** Sections WP1 to WP3. Add the real-sheet fixtures from WP0. Keep the no-Frappe style the
existing tests use (`tests/portal_unit/test_services.py::load_service`).

**Staging acceptance (owner and Reigine).** One schedule containing:

| Line | Checks |
|---|---|
| Linear fixture with start/end feeds and a free length | every builder radio and the length box match the configured part number; Output Options and delivered-lumens cells highlight for the chosen output and lens |
| A fixture whose lens and finish share a code (e.g. WH) | each radio selects its own step |
| LED tape and a neon | IP Rating, PCB Mounting/Finish and feed steps selected; watts, run, footage highlighted for the chosen output |
| Extrusion kit | lens, mounting, finish, stock length highlighted |
| LED sheet and a multi-run group | sheet fills; group uses the family template and group part number |
| A power supply and a controller | steps filled; footer shows the fixture type(s) it feeds |
| A line with a deliberately stale sheet | falls back to the unfilled sheet with an Issue Log note, packet `INCOMPLETE` |
| An OTHER-manufacturer line | unchanged |

For each: open the packet, compare against the website popup for the same selections, confirm the
Issue Log lists only expected notes, confirm page count and file size.

**Rollout.** Staging flag on, acceptance, production flag on, one release soak, then WP6. Rollback is the
kill switch until WP6 and a revert after.

---

## 9. Decisions needed (recommendation first)

| ID | Question | Recommendation |
|---|---|---|
| D1 | Flip `generated_spec_submittals` to default on, with a kill switch? | Yes. Opt-in per site is why most dealers still get fillable PDFs. |
| D2 | When the build and the part number disagree, which wins? | The build. It is what was priced and ordered. Note the difference in the Issue Log. |
| D3 | Should dealers ever get an editable (unflattened) sheet? | Not in this project. Packets must flatten. If wanted, add a separate single-line download later. |
| D4 | 206 Lighting stays on the old path? | Yes (owner decision 2026-11-23); revisit after ilLumenate soak. |
| D5 | Move Webflow "Download Spec Sheet" and the public LED sheet in the same project? | No. Separate follow-up; they use a preview build, not a saved one. |
| D6 | Highlight rules for LED sheet, driver, controller? | Ask Reigine and the owner; none until agreed. |
| D7 | On failure, drop to the unfilled generated sheet or to the legacy fillable submittal? | The unfilled generated sheet. Legacy only until WP6. |
| D8 | Ask Reigine for `configured_part_number` and `quantity` fields as well as `line_summary`? | Yes, optional. |

---

## 10. Risks

| Risk | Mitigation |
|---|---|
| The generator changes field names or encoding | Contract doc, version marker, real-sheet fixtures in CI (F8) |
| Sheets on a site are stale or have no form | WP4 readiness and bulk regenerate; fallback tier 2 with a note |
| A wrong radio is selected without anyone noticing | Build-first resolver, parity tests, cross-check warnings, staging side-by-side with the website popup |
| Packet size grows with line count | Merge already de-duplicates; measure filled copies on staging (F9) |
| Highlight boxes drift when a sheet is regenerated | Boxes come from the same sheet as the radios; a regenerated sheet carries new boxes |
| Retiring the old path breaks something unlisted | Phase WP6 after a release of soak; export the mapping data; keep the kill switch until then |
| This PDR describes the generator from this repo only | Section 6 asks Reigine to confirm, and WP0 captures real sheets |

---

## 11. Handoff prompt (for the next chat)

> Read `docs/GENERATED_SPEC_SUBMITTALS_PDR_2026_12.md` and implement WP0 to WP4 in order, on a new
> `claude/` branch from main. The generated-sheet packet path already exists behind
> `generated_spec_submittals` (`portal/packets.py`, `api/spec_sheet_steps.py`, `api/spec_sheet_fill.py`);
> do not rebuild it. Start with WP1 and WP2 together, because they need no generator change: the
> build-first selection resolver, and server-side compound `a+b` highlight tags. Everything marked
> **(verify)** needs a real generated sheet from staging or Reigine's confirmation first; ask for it
> rather than guessing. Do not touch the generator, the n8n workflow, 206 Lighting or the Webflow
> download paths. Run `python -B -m unittest discover -s tests/portal_unit` and `ruff check .` before
> each commit. Two `test_spec_sheet_job` tests already fail at HEAD `0ea18eb`; do not fix them in this work.

## Appendix: key files

| Area | Files |
|---|---|
| Packet assembly | `portal/packets.py`, `portal/packet_jobs.py`, `portal/packet_manifest.py`, `portal/packet_pages.py`, `portal/build_documents.py` |
| Resolve and fill | `api/spec_sheet_steps.py`, `api/spec_sheet_fill.py` |
| Sheet production | `spec_sheet_job.py`, `spec_sheet_data.py`, `spec_sheet_route.py`, `spec_sheet_check.py`, `n8n_workflows/lib/ill_format_data_to_inject.js`, `n8n_workflows/SPEC_SYNC.md` |
| Browser equivalent | `webflow_scripts/configured-spec-sheet.html` |
| Build part number builders | `doctype/ill_configured_fixture` (`_generate_part_number`), `api/tape_neon_configurator.py` (`_build_tape_part_number`, `_build_neon_part_number`), `api/extrusion_kit_configurator.py` (`_build_kit_part_number`), `api/driver_controller_configurator.py` (`_build_part_number`), `api/fixture_group_order.py` (`_part_number`) |
| Legacy path | `api/spec_submittal.py`, `portal/pdf_mapping.py`, `api/submittal_readiness.py`, `api/spec_sheet_generator.py`, `api/public_sheet.py`, mapping doctypes |
| Tests | `tests/portal_unit/test_spec_sheet_fill.py`, `test_spec_sheet_steps.py`, `test_packets.py` |
| Earlier plans | `docs/erpnext_spec_sheet_redesign_plan.md` (4.20, 4.21), `docs/GENERATED_SPEC_SHEETS_PLAN.md` (the older in-ERPNext renderer plan; superseded for this purpose) |
