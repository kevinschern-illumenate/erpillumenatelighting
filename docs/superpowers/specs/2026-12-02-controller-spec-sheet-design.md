# Controller spec sheet generation: design

Date: 2026-12-02. Status: draft for owner approval.

## Intent and why

"Generate Spec" must work for `ilL-Controller-Template` so a controller's spec sheet PDF comes out
the same way as Fixture, Tape-Neon and Extrusion Kit sheets, matching the hand-made reference
("ilLumenate Lighting_BLE : Bluetooth Mesh Decoder - 5 Channels_Spec Sheet.pdf", 2 pages, Letter).
The owner wants as much as possible calculated from records, not typed per template. First target:
BLED-PWM-5C-SF; the other 6 controller templates follow.

Already in place and not changed: the Generate Spec button and readiness check
(`spec_sheet_job.py`, `spec_sheet_check.py`, `SHARED_PAGES["Controller"] = "controller"`), the n8n
"Fetch Webflow Template" routing, and the PDF generator's generic header, specs table, dimensions,
Part Number Builder and footer fields.

## Goals

1. A controller template's Specifications are calculated from its linked `ilL-Spec-Controller`
   record, giving the reference sheet's 9 rows (table below).
2. A controller template's Part Number Builder is calculated from its Allowed Options and Series.
3. A "Product Overview" wiring-diagram section prints from the Spec Gallery.
4. BLED-PWM-5C-SF generates a sheet matching the reference; then the other 6 controllers.

## Non-goals / anti-goals

- No hand-typed rows needed for BLED-PWM-5C-SF. Anything the owner can only get by typing is a gap
  in the calculation, not an accepted workaround.
- No change to Fixture, Tape-Neon, Driver, LED Sheet or Kit calculations or sheets.
- No turning on Webflow auto push; templates are saved without queuing Webflow pushes.
- The Webflow Designer page `/spec-sheet-templates/controller` is the owner's work (built and
  published 2026-12-02). Page edits are not made here.

## Constraints

- `_enrich_controller_specs` (`api/webflow_export_v2.py`) is shared by the Webflow export and the
  template calculation (`template_calculations.linked_spec_rows`); changes to it reach both.
- Template calculations read only the template and records it links to (owner rule, 2026-11-05).
- The sheet's Part Number Builder steps are filled from the configured part number
  (`api/spec_sheet_steps.py`): each `part_no_configurator` step takes the first unused
  dash-separated token that matches one of its codes, else its only/default code. For
  `BLED-PWM-5C-SF` the tokens are `BLED`, `PWM`, `5C`, `SF`.
- n8n formatter changes must be made in the repo lib, the staging node and the production node,
  then both published (`tests/portal_unit/spec_sync_workflow.test.cjs` checks lib = staging node;
  production JSON comes from `tools/build_spec_sync_workflow.py --env production`).
- Production data changes go through the System Console (dry run with commit 0, then commit 1),
  saved with `doc.flags.skip_listing_push = True`.
- Production `webflow_sync_scope` (owner, 2026-12-02): brands `illumenate`; doctypes Fixture, Extrusion Kit, Tape-Neon and Controller templates. Controller is in scope.

## Approaches considered

1. **Replace the controller step order** with Series, Type, Output, Mounting.
2. **Keep the existing steps and add Series and Type in front.**
3. **(Picked, a variant of 1) Keep the existing step logic, add a Series step, and keep every
   existing option type working when present.** Steps are labelled with the Allowed Option's own
   option type name (Controller Type, Channels, Mounting Type), not the sheet's words
   (TYPE, OUTPUT, MOUNTING), "so it is less confusing" (owner). Zones, Input Protocol, Output
   Protocol and Wireless Protocol still produce steps when a template has those rows, because
   other controller products may use them.

Spec fields: new fields go on `ilL-Spec-Controller` (picked over the template, because they
describe the hardware and differ per controller; a template field would apply to every variant).

## Design

### Specifications (calculated from the linked spec record)

| Sheet row | Source |
|---|---|
| Input Voltage | as today, e.g. `12-24 VDC` (owner: keep) |
| Input Signal | `input_protocols` > protocol |
| Output Protocol (replaces "Output Type") | `output_protocols` > protocol |
| Output Voltage | `channels` x input range, e.g. `5 x (12-24 VDC)`. Assumes output = input voltage; there is no output voltage field (builder decides if a field is needed) |
| Output Power | `max_a_per_channel` x `channels`, `max_load_amps`: `3A x 5CH Max. 15A` |
| Dimming Range | new `ilL-Spec-Controller.dimming_range` (Data), e.g. `0 - 100%` |
| Protection | new `ilL-Spec-Controller.protection` (Small Text) |
| Dimensions | calculated, inches then mm: `3.58" (91mm) x 1.46" (37mm) x 0.83" (21mm)` (owner's format) |
| Operating Temperature | new `operating_temp_min_c` and `operating_temp_max_c` (numbers), formatted `-13°F (-25°C) to 131°F (55°C)` |

The existing "Dimming" and "Available Models" rows are reviewed against the reference; the
reference sheet shows neither, so they should not print on it (builder decides: drop or keep for
the web listing).

### Part Number Builder

Steps for BLED-PWM-5C-SF, read from the template:

| Step | Source | Value |
|---|---|---|
| Series | template `series` (`sku_series_code` if set) | `BLED` |
| Controller Type | Allowed Option, option_type Controller Type, attribute PWM | `PWM` |
| Channels | Allowed Option, option_type Channels, value 5 | code must be `5C` |
| Mounting Type | Allowed Option, option_type Mounting Type, attribute Surface Mount | `SF` |

- Correction (2026-12-02, while planning): Series is not a configurator step. The sheet's fixed SERIES block is filled by the formatter from the template code and name today; for controllers it will use the template's `series` link (code `BLED`, description `ilLumenate <series name>`). Other product types are unchanged.
- Channels code is entered as `5C` in the data (owner chose this over appending "C" in the
  calculation, and has already changed BLED-PWM-5C-SF). The other controllers get `NC` codes the
  same way.
- Only Series is typed on the template; Type comes from the Allowed Options (owner).
- The template has a blank 4th Allowed Option row (Controller Type, no value); it is ignored by
  the calculation and should be removed from the data.
- `auto_populate_configurator` stays on.

### Product Overview

The Spec Gallery's `section` select already has `Overview`. Add a
`gallerySection('product-overview', ..., 'Overview')` call in
`n8n_workflows/lib/ill_format_data_to_inject.js` next to Emission Angle (~line 725), mirror it in
the staging and production n8n nodes, and publish both. The published page (source reviewed 2026-12-02) has `#product-overview` holding one image and
no item pattern, so this is a custom block, not `gallerySection`: the first Overview row's image
fills the section's image; further rows are copies of it; no rows hides `#product-overview`.

**Page defect to fix in Designer (owner):** the overview image and the Dimensions image both have
id `spec-dims-img`. The formatter uses `getElementById`, which returns the first match, so
`dimensions_image` would land in Product overview and Dimensions would keep its placeholder. The
overview image needs its own id, e.g. `product-overview-img`; the formatter fills that id.

## Rollout

1. Controller is in `webflow_sync_scope` (done by owner).
2. Add the new spec fields; update the calculation, with tests; migrate.
3. Update the BLED-PWM-5C-SF data (fields, Channels code, certifications, images, an enabled Target
   Brand, Webflow Category, sublabel "5 CHANNEL BLE DECODER").
4. Formatter change, staging first, then production.
5. Owner publishes the Webflow Designer page; run Generate Spec on BLED-PWM-5C-SF and compare to
   the reference; repeat for the other 6.

## Settled after the builder check (builder's calls, marked as mine)

- **Values for BLED-PWM-5C-SF** come from the reference PDF (shared drive, Products/ ilLumenate
  Resources/Spec Sheets/Controls/), not the repo: Dimming Range `0 - 100%`; Protection
  `Short-circuit, over-temperature, over-current, and reverse polarity protection, with automatic
  recovery`; operating temperature -25 to 55 C; 91 x 37 x 21 mm; 3A per channel, 5 channels, 15A
  max. `width_mm`, `height_mm`, `depth_mm`, `max_a_per_channel`, `max_load_amps` and `channels`
  already exist on `ilL-Spec-Controller`; only dimming range, protection and the two temperature
  fields are new.
- **Webflow export (my call):** the shared `_enrich_controller_specs` changes for both. No
  controller is live on Webflow (auto push is off, spec pages 404), so nothing keyed on the old
  labels is in use. Tests cover the new rows, and the builder greps the repo and n8n lib for the
  old labels ("Output Type", "Dimming") before merging.
- **Output Voltage (my call):** output = input is accepted for now, since all 7 controllers are
  constant-voltage decoders; revisit when a controller differs.
- **The other 6 controllers:** the same generic calculation; their data (field values, option
  codes) is filled per controller afterwards and is not part of the BLED-PWM-5C-SF build.

## Left to the builder

- Exact label strings, spec display order and group names.
- Whether Output Voltage needs its own field.
- Which existing controller rows (Dimming, Available Models) stay for the web listing.
- Test layout, following the existing template_calculations tests.
