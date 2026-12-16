# Draw-to-Quote CAD Toolkit: Implementation Status

2026-11-20 · branch `claude/admiring-mayer-31nsbk` · plan: "Draw-to-Quote CAD Toolkit: PRD Review and
Implementation Plan" (same date).

The toolkit is a thin AutoCAD front end to the fixture schedule and the System Designer. AutoCAD draws
geometry; the portal's configurators build every run; the System Designer sizes supplies and wire; the
schedule becomes the quote. Everything ships behind `ill_cad_import` (default **off**).

## Decisions recorded (Phase 0.5)

| Question | Answer |
| --- | --- |
| 1. Product shape | Front end to the System Designer and schedule (decided in the plan). |
| 2. Who draws first | Applications engineering, then pilot dealers by customer. |
| 3. AutoCAD versions | Full AutoCAD on Windows plus LT 2024+ and Mac: the core uses no ActiveX, reactors or DCL. |
| 4. Run styles | A saved configuration preset, or a tape/neon template with options picked from the CAD catalog. No loose SKUs. |
| 5. Extrusion runs | Per style: a Linear Fixture style makes a linear build; an Extrusion Kit style makes a kit line plus a tape build. |
| 8. Distribution | Staff first; dealers through `ill_cad_pilot_customers` (or the designer's pilot list); `ill_cad_all_dealers` opens it to every catalog user. |
| 10. Branch | This work branch, for a PR to `main` (the designer lives there). |

| 6. Field wire | Pull the most commonly stocked wires and create the data: 33 sourced wires in `tools/seed_imports/field_wire_common.csv`. |
| 7. Controls in v1 | Yes: controllers, decoders and zones in CAD, the package, the import and the design seed; controller import with Pharos and Advatek data. |
| 9. Earlier dynamic blocks | Not reused; the generated blocks keep all their functions. |
| Pushes | Not now; future pushes go to `staging`. |

## What was built

### Phase 1 — ERP contracts

| # | Done | Where |
| --- | --- | --- |
| 1.1 | `min_bend_radius_mm` on `ilL-Spec-LED Tape`, `is_curve_capable` on `ilL-Spec-Profile` (doctype JSON); readiness note when the bend radius is missing (informational, guarded read). The CAD catalog falls back to half the template's `minimum_side_bend_diameter_mm`. | doctype JSON, `system_design/readiness.py` |
| 1.2 | `cad_run_id` on schedule lines. Versions keep it (same drawing); line copies drop it (a copy is not that run). | doctype JSON, `portal/line_copy.py` |
| 1.3 | `cad-catalog/1` projection: tape/neon templates with options and every (spec, offering) variant in inches, linear and kit templates, profiles with outlines, drivers/controllers/wire from the designer snapshot, the user's presets as run styles. `forbidden_keys` refuses price, MSRP, adders, cost and rank. | `system_design/cad_catalog.py` |
| 1.4 | `system_design.api.get_cad_catalog` (token or session) and `download_cad_catalog` (file download linked from the import dialog). Access: `system_design/cad_access.py`. | `system_design/api.py` |
| 1.5 | `ilq/2` in Zod with the exported JSON Schema (`public/system_designer/schema/ilq.schema.json`) and the Python validator with the same cross-reference rules. | `packages/core-schemas/src/ilq.ts`, `system_design/ilq_schema.py` |
| 1.6 | Plan layers (`E-LITE-TAPE`, `E-LITE-EXTR`, `E-LITE-FEED`, `E-LITE-DATA`, `E-POWR-CABN`, `E-POWR-WIRE-LINE`, `E-ANNO-ROOM`, `E-ANNO-ISSU` no-plot) as `planLayers` in `layers.json` (the riser output is unchanged); the DWT layer script. | `packages/data/src/layers.json`, `tools/cad_toolkit/build/layers.py` |
| 1.7 | Golden cases for cut snap, max run and equal split, PSU load and path length; the Python reference is tested against `whole_increments` and `_compute_run_split` themselves. | `tools/system_designer/fixtures/cad/lisp-subset.json`, `tools/cad_toolkit/reference/cad_subset.py` |

### Phase 2 — Portal drawing import

`portal/drawing_import.py`:

- **Preview** plans every run through `portal.configuration.calculate` (tape, neon, linear) or
  `validate_kit_configuration` (kits: one kit per profile stick covering the run, plus the tape build).
  Each run is `ok`, `needs_choice` (an option the style leaves open, answered in the dialog) or `error`
  (template no longer offered, configurator refusal). Drawn against built length, splits and watts are
  shown; prices are stripped on the way in and out.
- **Commit** plans again, refuses errors, open choices, toolkit ILCHECK errors and unconfirmed removals,
  then saves every build through `portal.configuration.save` / `portal.kit_configuration.save` (receipts
  make retries idempotent), other-manufacturer lines through `line_add.append_line`, all in one
  `atomic_build`. Lines carry `cad_run_id`; kits are `<run id>.K`; other lines `OTHER.<type>`.
- **Re-import** matches by `cad_run_id` (or the receipt's `erp.line_key`), skips unchanged runs, updates
  changed ones in place (line keys kept), and removes lines whose runs left the drawing only when confirmed.
- **Locked or quoted** schedules import into a new version on request (`create_new_version`, lines keep `line_key`).
- **Receipt** (`ilq-receipt/1`): per run line key, configured record, `config_hash`, part number, built
  length and cut list; downloadable again from the dialog for `ILRECEIPT`.
- **Record**: `ilL-CAD-Import` keeps the package, receipt, SHA-256, counts and the design site
  (`cad-site/1`); `ilL-Portal-Event` `system_design:cad_import`.
- **UI**: "Import Drawing" on the schedule page (portal) and a CAD › Import Drawing button on the Desk form.
- **System Designer**: `open_design` returns `cad_site`; a new design starts from the drawing's rooms
  (environment, level), cabinets (measured feed) and measured home runs (`homeRunProvenance: measured`).
  The designer still adds route slack and wire waste. (Deviation: the plan said the import creates the
  design; it seeds it instead, because a design needs the terms accepted by a person and the designer's
  own project model. An existing design is left untouched.)

### Phase 3 — AutoCAD toolkit (`tools/cad_toolkit`)

See `tools/cad_toolkit/README.md`. Commands: ILSETUP, ILCATALOG, ILSTYLE, ILTAPE, ILCONVERT, ILJUMPER,
ILFEED, ILSCALE, ILROOM, ILCAB, ILPSU, ILCONNECT, ILWIRE, ILOTHER, ILOVERRIDE, ILUPDATE, ILCHECK, ILQUOTE,
ILRECEIPT, ILOUT, ILRISER, ILSTRIP, ILVERSION, ILHELP. Blocks and layers are generated from the riser's
symbols, layer standard and title blocks (`npm run cad:export`). CI runs the pure LISP (JSON, hint math,
SHA-256, catalog, model, ILCHECK, `ilq/2` writer, receipt) through a small AutoLISP interpreter against
the golden cases and validates the written package with the portal's validator. `accoreconsole` runner,
bundle packager and the Phase 0.2 spike (`spike/il-spike.lsp`, command ILSPIKE) are included.

**0.5.0** (WP 1.1, 1.3, 1.4, 1.12): packages carry `source` (`autocad`, toolkit version, platform, `ilq`)
and `sheets` (one per layout with runs, CadId slug of the layout name, scale `verified` after ILSCALE else
`declared`); runs carry `sheet` and `identity: "xdata"`, rooms their `sheet`. The content hash ignores
source, sheets and layouts, so it matches 0.4.x for an unchanged drawing. A catalog's optional
`settings.min_toolkit_version` newer than the toolkit prints a download warning on load and adds the
ILCHECK warning `TOOLKIT_OUTDATED`. The bundle zip is reproducible and committed as
`public/cad_toolkit/ilLumenate-cad-toolkit-0.5.0.zip` (CI checks its name and version match `*il-version*`).

**0.8.0** (2026-12-01) combines everything released on `main` (multi-run groups in 0.6.0, linear fixture styles in 0.7.0) with the custom styles, custom max-run override and real-size cabinets built on a branch as 0.6.0 to 0.6.2 (never released). ILSTYLE offers saved preset, new tape or neon style, new linear fixture style and custom style (no template). A group's runs need catalog styles: a custom style in a group is an import error until it is mapped to a preset. Bundle `ilLumenate-cad-toolkit-0.8.0.zip`; set `ill_cad_min_versions` to `{"autocad": "0.8.0"}` once pilots have it. The two notes below describe the branch work under its old numbers.

**0.11.0** (2026-12-11, tag views, `docs/CAD_TAG_VIEWS_PLAN.md`): ILTAGS chooses what the plan tags show,
per kind (Defaults), per schedule Type for runs and groups (Types) and per object (Select, Clear), with
List to print the drawing's choices. Views are Standard (the tags as before, unchanged code path), Full,
Type only, Type and length, Tag only, None (runs, cabinets and wires) or custom fields; the fields fill the
block's attribute lines in order and the rest are hidden (`il-tag-lines`, `il-show-tag`). Stored in the
settings (`tag_views`, `tag_types`) and the object's XData (`tags`), so ILUPDATE and retags keep them. The
model is shared with the portal (`system_design/tag_views.py`), which uses it for the Bluebeam tagged PDF.
The same release splits groups over 12 runs: ILGROUP New and Add offer even groups (`il-split-sizes`,
`il-group-chunks`), ILGROUP Split divides groups already over the limit, and GROUP_TOO_MANY and the portal's
package error name the group and point to ILGROUP Split instead of listing every run id
(`ilq_schema.group_too_big`). Bundle `ilLumenate-cad-toolkit-0.11.0.zip`.

**0.10.4** (2026-12-09): ILEXTR assigns an extrusion to tape runs already drawn without choosing the tape
again. It asks the kit, finish, lens and mounting once (`il-pick-kit-template`, shared with ILSTYLE's new kit
style) and builds a kit style per distinct tape the selected runs carry (`il-run-kit-tape`, `il-extr-style`),
reusing an identical kit style or numbering a clashing name. Restyling reuses `il-restyle-run`, so ids, feed,
jumpers and schedule line keys are kept and build stamps cleared. Grouped runs and non-tape runs are left
alone. The same release makes the import honour a drawn PSU that names an Item: the runs it feeds are built
without supplies of their own and the PSU is one accessory line (see CAD_MULTI_RUN_GROUPS_PDR.md 5.6, "Drawn
supplies"); a toolkit change is not needed, the package already carries `psus[].item_code` and `runs`.
Bundle `ilLumenate-cad-toolkit-0.10.4.zip`.

**0.10.3** (2026-12-07): ILRESTYLE changes the style of runs already drawn. Select runs, then keep the
current style or choose one exactly as ILSTYLE offers (`il-choose-style`, now shared by both commands).
Each run keeps its id, Type, feed, lead, jumpers, room, PSU and schedule line key, so the next import
updates the same schedule line; the build stamps of the last import (part number, configured name,
config hash, server length) are cleared, the run moves to its new style's layer and is recoloured and
retagged, and runs now over the style's max run are counted. A run in a multi-run group brings its
group mates (a group has one style) unless declined; a style a group cannot hold (kit or custom) leaves
grouped runs as they are. Bundle `ilLumenate-cad-toolkit-0.10.3.zip`.

**0.10.2** (2026-12-07): valid room ids. A room's id was made from its name with only spaces and slashes
replaced, so "117 MEN'S RESTROOM" became `Z-117-MEN'S-RESTROOM`, which the `ilq/2` CadId refuses (the
whole package failed with "is not valid under any of the given schemas"). `il-room-slug` now uses
`il-id-clean` (letters, digits, `.`, `_` and `-` kept, apostrophes and quotes dropped, anything else `-`,
at most 40 characters), so a valid name keeps its id; ILUPDATE repairs the ids already in a drawing
(`il-repair-room-ids`, the room tag too) and reassigns everything in the room. The portal repairs
packages from older toolkits the same way before checking them (`ilq_schema.repair_room_ids`). Bundle
`ilLumenate-cad-toolkit-0.10.2.zip`.

**0.10.1** (2026-12-07): packages are plain ASCII. AutoCAD writes text files in the Windows code page, so
a degree sign or an accented letter in a room name, label or note was written as one Windows-1252 byte (0xB0
for a degree sign), which is not UTF-8, and the portal refused the upload ("The file could not be read").
The JSON writer now writes every other character as a `\u` escape (`il-jw-string`, with the Windows-1252
table for AutoCAD before 2021), and the reader turns escapes back into characters where this AutoCAD has
them (`il-jr-native`). The portal reads files from older toolkits too: `ilq_schema.decode_text` tries
UTF-8, then Windows-1252, then Latin-1, for drawing packages and ILSTYLEOUT style files. Bundle
`ilLumenate-cad-toolkit-0.10.1.zip`.

**0.10.0** (2026-12-01, CAD catalog template export, `docs/CAD_CATALOG_TEMPLATE_EXPORT_PLAN.md`): ILSTYLE builds
extrusion kit + tape styles from the catalog's kit choices (finish, lens, mounting, then a compatible tape);
ILCHECK adds `KIT_OPTION_GONE`, `KIT_TAPE_NOT_LISTED`, `KIT_TAPE_UNVERIFIED`, `PROFILE_OVER_WATTS`,
`RUN_UNDER_MIN_LENGTH` and `RUN_OVER_MAX_LENGTH` (ported to the server); ILCATALOG lists changed templates,
ILFEED offers standard leads, ILPSU the style's listed supplies, ILOUT spec sheet links; ILRECEIPT marks styles
the import saved as presets. Server side: the catalog exports kit choices, compatible tapes (new kit template
table, seeded by `tools/seed_imports/kit_compatible_tapes.py`), IP ratings, template details and `features`, and
leaves out templates marked Exclude from CAD catalog; LED Neon runs carry their IP rating onto every segment
(they failed import before); open kit options are import choices (`kit.<key>`); "Save styles from this drawing"
keeps drawn styles as presets (kit presets keep their tape; staff can make presets global); the CAD Catalog
Readiness report lists missing template data. Bundle `ilLumenate-cad-toolkit-0.10.0.zip`; set
`ill_cad_min_versions` to `{"autocad": "0.10.0"}` once pilots have it.

**0.6.0** (custom styles): ILSTYLE "Custom style (no template)" builds a style with no catalog template
(name, family, colour, W/ft, voltage, cut increment, max run, part number, option notes; code = unique
upper-case slug of the name), and "Recent style in this drawing" can edit one (code kept). Its numbers
drive the hints, cut snap, run split and PSU load (`il-custom-variant`); its runs draw in its colour when
ok or imported; ILCHECK skips template, bend, profile and tape-width rules for it and adds the info
`CUSTOM_STYLE` (ported to `drawing_checks.py`, parity cases in `check-cases.json`). The package writes
`family: "Custom"` with the `custom` definition; the import maps it to a preset or adds a custom line for
Sales to price. Older servers reject custom styles.

**0.6.2** (cabinets at real size): ILCAB draws a cabinet as a closed outline on `E-POWR-CABN` at true size
(two corners, Size = width and depth then a centre, or Point = the last size, kept in the drawing settings
as `cabinet_w_in`/`cabinet_d_in`, 24 x 18 in at first), so PSUs and controls are placed inside it; its
label is the owned block `IL-CABTAG` above the top edge, redrawn by ILUPDATE (stretched outlines are read
from their geometry). ILCAB Edit changes rating, access note and size and turns an old `IL-CABINET`
block into an outline (id, room, rating and note kept). A PSU or control inside an outline, and a wire end
picked in one, belongs to that cabinet. `IL-CABINET` lost its cross line for new drawings. The `ilq/2`
cabinet fields are unchanged.

### Phase 4 — Round trip and outputs

ILRISER attaches the designer's riser (saved from its DXF as DWG); ILOUT draws the run schedule and cut
list from the receipt (server values); ILSTRIP saves an architect copy without ilLumenate data; ILCHECK
warns when the drawing changed since its last import; the plotted plan PDF can travel with the import
and is added to the current design as a `Plan PDF` deliverable. PSU, wire and circuit schedules and the
BOM stay designer outputs; labels follow the Dymo label plan.

### Phase 5 — Pilot measurement

Report **CAD BOM Match**: per Sales Order from a schedule, order lines against Delivery Note lines by item
and quantity, with "only drawing imports" to compare toolkit jobs with the rest (target 98%).

### Phase 6 — DXF ingest

`portal/dxf_ingest.py`: an ASCII DXF on `ILM-TAPE-<template>` / `ILM-LINEAR-<template>` layers, rooms on
`ILM-ROOM-<name>`, cabinets as `ILM-CAB` blocks, `$INSUNITS` required, becomes an `ilq/2` package for the
same import (upload a `.dxf` in the dialog). Pure Python, no ezdxf. Dealer checklist:
`public/cad_toolkit/ilLumenate-DXF-drafting-checklist.pdf` (source `tools/cad_toolkit/build/dxf_checklist.md`).

### Field wire data (question 6)

`tools/seed_imports/field_wire_common.py` writes `field_wire_common.csv` for the existing Desk field wire
import (`system_design.wire_import.import_field_wire`, dry run first): CL3R and CL3P 18-12 AWG, 18/4,
16/4 and 18/5 (RGB, RGBW) and 18/3 (pixel) CL3R, landscape direct burial 16-8 AWG, NM-B 14/2 and 12/2,
THHN/THWN #14-#10 raceway sets, MC-AP 12/2, Belden 9841, 9842 and 82841 (DMX), Cat 6 CMR and CMP, 0-10 V
dimming (CL2 and plenum), 18/2 shielded control, and Lutron QS cable (plain and plenum). Every row cites
its manufacturer or distributor sheet; conflicting values use the conservative one; resistances are NEC
Chapter 9 Table 8 or the measured DCR. Rows import as unverified and without prices: each passes the
readiness rules except `item_price` (test `test_field_wire_common.py`). Cat 6 is 23 AWG; the spec form's
nearest size, 24 AWG, is recorded and noted.

### Controls in v1 (question 7)

- **AutoCAD**: `ILCTRL` places a controller or decoder from the catalog (tag, cabinet, room, DMX universe
  and start address or auto, the control that sends its signal); `ILZONE` groups runs under a control
  output in a protocol (DMX512, CRMX, 0-10 V, DALI-2, Lutron QS/EcoSystem, phase, none); `ILDMX` previews
  the DMX patch (fixed addresses kept, auto ones filled) and can draw it as a table; `ILWIRE` Data cables
  connect controls. ILCHECK adds `CONTROL_UNKNOWN`, `CONTROL_NO_SIGNAL`, `DMX_ADDRESS_OVERLAP`,
  `DMX_UNIVERSE_FULL`, `PROTOCOL_MISMATCH`, `ZONE_NO_CONTROL`, `RUN_IN_TWO_ZONES`, `DATA_TOO_LONG`
  (`lisp/il-controls.lsp`, tested in CI).
- **Package**: optional `controls` and `zones` sections in `ilq/2` (TypeScript, JSON Schema, Python,
  fixtures).
- **Import**: each control becomes an accessory line for its Item (checked against the active controller
  specs; updated in place on re-import, removed only when confirmed); a zone naming a port the control
  does not have is an error. The receipt returns each control's line key.
- **System Designer**: a new design gets the drawn controls tied to their schedule lines (so the power
  board's schedule sync keeps them), their DMX addresses and signal sources, and the zones with their runs.
  Power, outputs, links and the final DMX patch stay the designer's.
- **Controller data**: `system_design.controller_import.import_controllers` (Desk, dry run first) creates
  Items, `ilL-Spec-Controller` records with protocols and ports, and the sACN and Art-Net protocol records
  the site lacks. `tools/seed_imports/controls_common.csv`: Pharos LPC 1, LPC 2, LPC X 10, Advatek PixLite
  A4-S Mk3 and PixLite 16 Mk2, sourced; terminal sizes (and the PixLite 16 input range) are left for
  engineering, so readiness lists them.

### Phase 7 — Later (not built)

206 brand mode, metric (D11), optional online mode for full AutoCAD on Windows.

## Runs-to-Quote implementation plan, Phase 1 (2026-11-21)

From the PDR "Runs-to-Quote Drawing Tools (AutoCAD + Bluebeam)" and its implementation plan. Live check on
2026-11-21: production does not have this code yet (no `ilL-CAD-Import`, no `cad_run_id`); `main` and
`staging` do. Phase 0 (deploy, real installs, live data, dealer survey) is people work.

| WP | Built | Where |
| --- | --- | --- |
| 1.1 | `ilq/2` gains optional `source`, `sheets` (scale status per sheet), `counts`, `runs[].sheet`/`identity`, `rooms[].sheet`; Python derives `source` for older packages. The import records source tool, version, platform and input. | `core-schemas/src/ilq.ts`, `ilq_schema.py`, `drawing_import._store`, `ilL-CAD-Import` |
| 1.2 | Drawing styles: `cad_code`/`cad_enabled` on presets, `set_preset_cad`, `find_by_cad_code`, catalog style `code`, DXF layers `ILM-STYLE-<code>`, the "Drawing styles" panel, the starter-preset seed script; Desk saves validate codes too. | `portal/presets.py`, `cad_catalog.py`, `dxf_ingest.py`, `schedule/presets.js`, `tools/seed_imports/cad_starter_presets.py` |
| 1.3 | Scale status (`verified`, `declared`, `unverified`) per sheet and per import; preview warnings; an unverified scale blocks `quotes.request_quote` until an Applications Engineer confirms it (`confirm_drawing_scale`, button on the import record). DXF uploads are `declared`, no longer `scale_verified`. | `drawing_import.scale_summary`, `quote_blockers`, `quotes.py`, `ill_cad_import.js` |
| 1.4 | `ill_cad_min_versions` (site config, JSON object per tool) blocks older packages; the CAD catalog publishes `settings.min_toolkit_version`; toolkit 0.5.0 warns (`TOOLKIT_OUTDATED`). | `site_flags.cad_min_versions`, `drawing_import.version_check`, `cad_catalog.py`, `il-catalog.lsp` |
| 1.5 | Telemetry `cad_preview`, `cad_preview_failed`, richer `cad_import`; report **CAD Import Funnel**; CAD BOM Match has a "Drawing tool" filter and column. | `drawing_import.py`, `report/cad_import_funnel`, `report/cad_bom_match` |
| 1.6 | "New schedule from drawing" on the project page and the new-schedule form; the schedule opens Import Drawing (`?import=1`). | `project.html`, `schedule.html`, `schedule/new.js`, `schedule/drawing_import.js` |
| 1.7 | Desk dialog accepts DXF, answers choices, sends layer styles and Types and the plan PDF; imports by staff into a dealer's schedule are recorded `on_behalf`. | `desk_drawing_import.js`, `drawing_import.on_behalf_of` |
| 1.8 | Choice groups with allowed values (one answer fills every run), remembered answers (`choices_json`), DXF layer pickers (`options.presets`/`types`), layer report from DXF ingest. | `drawing_import.choice_groups`, `option_values`, `previous_choices`, `dxf_ingest.layer_report` |
| 1.9 | Server-side checks with the toolkit's codes (`BEND_RADIUS`, `PROFILE_NOT_CURVE_CAPABLE`, `TAPE_WIDER_THAN_PROFILE`, `TEMPLATE_DISCONTINUED`, `PSU_OVERLOAD`, DMX and control rules) run for every front end; overrides honoured; parity with `il-check` tested through `mini_lisp`. | `system_design/drawing_checks.py`, `drawing_import.server_issues`, `fixtures/cad/check-cases.json` |
| 1.10 | Previous imports listed in the dialog with tool and scale; `diff_drawing_imports`; staff `replay_drawing_import`; quote requests link the import (`ilL-Quote-Request.cad_import`). | `drawing_import.py`, `quotes.py`, `ill_cad_import.js` |
| 1.11 | After an import the dialog offers "Request a quote", disabled with the reasons from `get_quote_blockers`. | `schedule/drawing_import.js` |
| 1.12 | Toolkit 0.5.0 (`source`, `sheets`, version warning), reproducible bundle committed in `public/cad_toolkit/`, "Drawing tools" section on `/portal/resources`. | `tools/cad_toolkit`, `templates/pages/resources.*` |

Turning Phase 1 on, after the steps below: `bench migrate` runs `patches.backfill_cad_import_source`;
confirm `ill_portal_presets` is on (styles and `ILM-STYLE-` layers need it); set
`ill_cad_min_versions` to `{"autocad": "0.5.0"}` once pilots have 0.5.0.

Known cost: preview and commit build the user's CAD catalog once each for the server checks; watch the
preview time on large catalogs and cache by snapshot hash if needed.

## Drawn multi-run groups, toolkit 0.6.0 (2026-11-25)

From `docs/CAD_MULTI_RUN_GROUPS_PDR.md`. A plan-view line can stand for several runs (shelves stacked
above each other on one supply), and several drawn runs can be quoted as one line. Both import as the
portal's multi-run group (`ilL-Configured-Group`), built exactly as the portal group editor builds one.

| Part | Built | Where |
| --- | --- | --- |
| Package | `ilq/2`, additive: `groups[]` (id, handle, Type, room, sheet, location, runs, power `include_supplies`/`allocation`/`override_max_run_ft`, notes, erp) and a run's `copies` (1-12) and `label`. At most 12 members per group, copies included; a run is in one group; a stacked run must be in one; a wire may end at a group. | `core-schemas/src/ilq.ts`, `ilq.schema.json`, `ilq_schema.py`, fixtures `group-*.json` |
| Import | `Planner.plan_group`: model checks, the first run alone asks open options once for the group (choices keyed by group id), then `portal.configuration.calculate`/`save` with a `group_request`. The request mirrors the editor's: the style's shared options, its power keys as the group policy (the drawing's include/allocation win), other keys reported as "Not used by a group", `separate_supply_line` when supplies are included. Members are each drawn run, once per copy, in millimetres. Prices are never kept. The group line's `cad_run_id` is the group id; runs moved into a group are confirmed removals. | `portal/drawing_import.py` |
| Receipt and site | Grouped runs point at the group line and list their members; `groups[]` gives line key, part number, config hash, members and supplies. `cad-site/1` has one entry per group line (room, cabinet, feed, longest low-voltage path into the tag or any run; `groupRuns`); zones list a group's line once. | `receipt_for`, `site_seed` |
| Checks | `GROUP_UNKNOWN_RUN`, `GROUP_RUN_IN_TWO_GROUPS`, `GROUP_EMPTY`, `GROUP_TOO_MANY`, `GROUP_MIXED_STYLE`, `GROUP_FAMILY`, `GROUP_MIXED_TYPE`, `GROUP_MIXED_ROOM` (errors), `GROUP_MIXED_FEED` (warning), `COPIES_NOT_IN_GROUP`; `PSU_OVERLOAD` counts every copy. Same codes and texts in LISP and Python (golden cases); the import runs them itself, its server checks leave them out. | `il-model.lsp il-check-groups`, `drawing_checks.group_issues`, `check-cases.json` |
| Toolkit 0.6.0 | `ILSTACK`, `ILGROUP` (New/Add/Remove/Power/Delete), `IL-GROUPTAG` block, run tags show `x4`, ILUPDATE groups stacked runs that have none and keeps a group's room with its first run, copied group tags adopt the nearest copies of their runs (ARRAY of a bay), ILCHECK marks group issues on the tag, ILRECEIPT stamps groups, ILOUT lists members and shared supplies. Bundle `public/cad_toolkit/ilLumenate-cad-toolkit-0.6.0.zip`. | `tools/cad_toolkit` |
| UI | Portal and Desk import dialogs show each group's member runs under its row. | `public/js/portal/schedule/drawing_import.js`, `public/js/desk_drawing_import.js` |
| System Designer | No model change: group lines already expand to one design run per member circuit (`expansion.group_build`) and the configurator's supply allocation is placed as before; a test covers the cad-site entry of a group line. | `packages/engine/src/cadSite.test.ts` |

Not built (PDR later phases): DXF groups, pinning a drawn PSU model onto the plan, merging identical
groups into a quantity, per-member sites. ILCONNECT still takes runs, not a group tag (select every run
of a gathered group; a stack is one run).

Turning it on: deploy the server first (older servers refuse packages with groups), keep
`ill_portal_fixture_groups` on where drawings use groups, publish 0.6.0, then raise
`ill_cad_min_versions` to `{"autocad": "0.6.0"}` once pilots have it. Staging acceptance: the "Drawn
multi-run groups" row in `docs/B2B_CLOUD_ACCEPTANCE.md`.

## Linear fixture styles in ILSTYLE, toolkit 0.7.0 (2026-11-25)

ILSTYLE could only make tape and neon styles; linear fixtures needed a saved preset. "New linear
fixture style" now walks a linear template's options as the portal's linear configurator does.

| Part | Built | Where |
| --- | --- | --- |
| Catalog | `fixture_templates[].linear`: LED packages (from the template's allowed tape offerings, disabled tape Items left out), environments, CCTs, lenses with `transmission_pct`, mountings, finishes, feed types (active allowed options, all records when the template lists none), feed directions, defaults, and `combos` of (package, environment, CCT, lens) with their delivered outputs. CCTs and outputs follow `get_ccts_for_template` and `get_delivered_outputs_for_template`: a multi-CCT package's own CCT list, else its list met with the offerings' CCTs, active CCTs only; output = tape lm/ft x lens transmission, nearest fixture-level output. Only combinations that deliver an output are listed (the portal's "every output level" fallback builds no tape). A template with none has no `linear` and is not offered. | `system_design/cad_catalog.py` (`linear_options`, `load_linear`) |
| AutoCAD | ILSTYLE "New linear fixture style": template, LED package, environment, CCT, lens (shown with its transmission), delivered output, mounting, finish, feed type, feed direction, name. A choice with one value is taken without asking. | `il-catalog.lsp`, `il-commands.lsp` (`il-new-linear-style`) |
| Import | No change: the style's selections are the configurator's engine keys (`fixture_template_code`, `led_package_code`, `environment_rating_code`, `cct_code`, `lens_appearance_code`, `delivered_output_value`, `mounting_method_code`, `finish_code`); `_fixture_payload_from_engine_selections` picks the tape from the output, the endcap color comes from the finish, and the feed type and direction go on each run's segments. Linear styles also work in groups (the same keys are the group's shared options). | `portal/drawing_import.py requests_for` |

Bundle `public/cad_toolkit/ilLumenate-cad-toolkit-0.7.0.zip`. Download the catalog again after deploying:
older catalogs have no `linear` data, so the new option says there is nothing to configure.

## Valid typed tags, toolkit 0.13.2 (2026-12-16)

`il-ask-id` (ILCAB, ILPSU, ILCTRL, ILGROUP) kept a typed tag as typed and checked only that it was free,
so "CAB 1" went into the `ilq/2` package and the portal refused it: every id must match the CadId
`^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$`. This is the room id fix of 0.10.2 applied to typed tags.

| Part | Built | Where |
| --- | --- | --- |
| AutoCAD | `il-ask-id` cleans the typed tag with `il-id-clean` and says what it became ("CAB 1 is CAB-1"); the cleaned tag is still checked against the kind's ids, and a taken tag, or one with no letters or digits, gets the next free one | `il-core.lsp` |
| Repair | ILUPDATE (and so ILCHECK and ILQUOTE) runs `il-repair-tag-ids` after `il-repair-room-ids`: a cabinet, PSU, control or group whose id fails `il-cad-id-p` gets `il-id-clean` of it (`CAB`, `PS`, `CTL` or `G` when nothing is left), made unique among runs, cabinets, PSUs, controls and groups with `il-unique-id`. Run, PSU and control `cabinet`, control `control_from`, wire `from`/`to`, zone `control` (ZONES) and override `ref` (OVERRIDES) follow; a block's TAG attribute is set, and cabinet labels, PSU and group tags are redrawn by the rest of ILUPDATE | `il-commands.lsp` (`*il-typed-id-kinds*`, `il-rename-refs`) |
| Portal | `parse_package` runs `ilq_schema.repair_tag_ids` after `repair_room_ids`, before validation: the same ids for `cabinets`, `psus`, `controls` and `groups`, with `runs`/`psus`/`controls[].cabinet`, `controls[].control_from`, `zones[].control.id`, `wire_paths[].from`/`to` and `check.overrides[].ref` updated, so packages from older toolkits import | `system_design/ilq_schema.py` (`TAG_KINDS`) |
| Tests | `TagIds` in `test_cad_lisp.py` (typed tags, ILPSU and ILGROUP, an older drawing repaired by ILUPDATE whose package validates and matches the portal's repair); `test_typed_tag_ids_from_older_toolkits_are_repaired` in `test_cad_ilq_schema.py` | `tests/portal_unit/` |

Bundle `public/cad_toolkit/ilLumenate-cad-toolkit-0.13.2.zip`.

## Multi-strip linear fixtures, toolkit 0.13.0 (2026-12-15)

Linear templates can hold two to four tape strips per extrusion (`tape_strip_count`,
`tape_strip_feed_mode` on `ilL-Fixture-Template`; `api/tape_strips.py`). The CAD tools recompute watts and
run splits from the catalog, so the catalog now says how many strips there are.

| Part | Built | Where |
| --- | --- | --- |
| Catalog | Feature `tape_strips`. A multi-strip template carries `tape_strips` and `strip_feed_mode`; its delivered outputs are x strips, and each `combos[].tapes` entry has the fixture `w_per_ft` and `w_per_ft_circuit` (one strip in Separate Feeds, all in Single Feed). One-strip templates export exactly as before | `cad_catalog.fixture_template`, `linear_options`, `linear_tape` |
| AutoCAD | `il-run-hint` splits on `w_per_ft_circuit` when present; watts and the profile heat check use `w_per_ft` | `il-model.lsp`, `cad_subset.split_w_per_ft` |
| Bluebeam | ilL W-ft is the fixture's; ilL Max run caps the circuit W/ft | `bluebeam_kit.run_hints` |
| System Designer | Design runs stay one per circuit. A Single Feed row carries `strips` (2-4) on the build run, design run and load; tape feet (watts, channel amps, pixels, BOM tape) scale by it in the engine and the Python mirror. Golden case `two-strip-single-feed` | `expansion.py`, `core-schemas`, `loads.ts`, `bom.ts`, `calculate.ts`, `verify.py` |

Bundle `public/cad_toolkit/ilLumenate-cad-toolkit-0.13.0.zip`. Download the catalog again after deploying.

## Linear fixture watts, toolkit 0.12.0 (2026-12-11)

Linear styles showed no watts in AutoCAD: the hints read only tape variants. They now estimate them from
the tape the configurator would build.

| Part | Built | Where |
| --- | --- | --- |
| Catalog | `combos[].tapes`: per delivered output, the offering `auto_select_tape_for_configuration` picks (closest delivered output when several round to it), with W/ft and cut (offering override, else spec), free cut and voltage-drop run. `fixture_templates[].endcap_allowance_in`: the smallest allowance of the template's mapped endcap styles (5 mm when unmapped, as the engine defaults) | `cad_catalog.linear_tape`, `linear_options`, `load_linear`, `endcap_allowances` |
| AutoCAD | `il-style-variant` finds a linear style's tape (`il-linear-variant`); `il-run-hint` builds the lit tape with `il-linear-lit` (each piece less two endcaps, the first also the leader; whole cut increments). Readout, run tag, % of max, splits, TAPE_RUN_TOO_LONG and PSU_OVERLOAD now include linear runs | `il-catalog.lsp`, `il-math.lsp`, `il-model.lsp` |
| Parity | `cad_subset.linear_lit` with golden cases (`linear_lit` in `lisp-subset.json`, also run by accoreconsole), checked against the real `_compute_manufacturable_outputs` | `tests/portal_unit/test_cad_subset.py`, `test_cad_lisp.py` |
| Bluebeam | Linear preset and template tools carry ilL W-ft and max run (`linear_variant`; a template's tool uses its default environment and lens, lowest output). Revu's ilL Watts formula multiplies the drawn length, so it reads a little high for linear | `bluebeam_kit.py` |
| Import | Each run row carries the configurator's `watts` for its build, shown first in the portal and Desk preview details | `drawing_import.py`, the import JS |

Bundle `public/cad_toolkit/ilLumenate-cad-toolkit-0.12.0.zip`. Download the catalog again after deploying.

## Other-manufacturer fixture types, toolkit 0.9.0 (2026-12-01)

PDR: "AutoCAD Lighting Design: Other-Manufacturer Fixtures". Designers draw any symbol, make it a fixture
type carrying every field of the portal's other-manufacturer line, place and amend instances, and one
import makes one other-manufacturer line per type at the drawn count, beside the ilLumenate lines from
runs. Decision (2026-12-01): these lines stay specification only (never priced; quotes and orders keep
excluding them).

| Part | Built | Where |
| --- | --- | --- |
| Package | `fixture_types` (code, description, variant `base`, `library` {id, version}, `size_rule`, `line_key`, `spec_sheet_url`, every other-manufacturer field, optional `symbol.entities`) and `fixtures` (id, type, handle, sheet, room, point, rotation, label, mount, aim, circuit, zone, note). No quantity is sent; the server counts. One Type code space across runs, groups, `other_lines` and types. `other_lines` gains the same fields. Absent field = keep the line's value, `null` = clear it | `ilq.ts`, `ilq_schema.py`, fixtures in `tools/system_designer/fixtures/cad/packages` |
| AutoCAD | `ILTYPE` New, Place, Edit, Symbol, Variant, Library, Adopt, List, Delete; `ILAMEND` (placement details, variant, move to type); type data in a carrier inside block `ILX-<code>` so it travels with copy-paste, indexed in the `TYPES` record; instances on `E-LITE-FIXT`; ILCHECK fixture codes; ILRECEIPT stamps line keys; ILOUT fixture types table; ILOTHER uses the same field prompts | `tools/cad_toolkit/lisp`, README "Fixture types (0.9.0)" |
| Checks | Ported: `TYPE_MISSING_FIELDS`, `TYPE_DEALER_DATA` (the `dealer_data` rules), `TYPE_NO_LOAD_DATA`, `FIXTURE_NO_ROOM`; parity cases in `check-cases.json` | `system_design/drawing_checks.py` |
| Import | One line per type (`cad_run_id` `OTHER.<code>`), quantity counted, location from rooms, `cad_count_detail` (by sheet and room, placement summaries), dealer-data validation in the preview, field changes shown with Keep portal values, renames by stamped line_key, variants as their own lines, library spec sheets attached, Save to my library, receipt `fixture_types` | `portal/drawing_import.py` |
| Library | `ilL-Fixture-Type` (company types and Global ones ilLumenate publishes; versioned; symbol and spec sheet), portal page `/portal/fixture-types`, Add line From library, Save as library type, library types in the CAD catalog (`library_types`) | `portal/fixture_types.py`, `templates/pages/fixture_types.*` |
| DXF | INSERTs on `ILM-FIX-<code>` count against the user's library type of that code | `portal/dxf_ingest.py` |

After deploying: migrate (new doctype and line fields), re-sync the command center Server Scripts
(`cc_gateway.py` lists the new doctype), download the CAD catalog again, and publish toolkit 0.9.0;
raise `ill_cad_min_versions` to `{"autocad": "0.9.0"}` once pilots have it. Older servers refuse a
package that has fixture types (strict schema). Run the ILSPIKE block cases on LT and Mac before pilots
(capability matrix below). Not in this release (PDR phase 3): fixtures in ILZONE zones, System
Designer placement of each instance, Bluebeam Count markups.

## Bluebeam Revu front end (2026-12-09)

Plan: the "Bluebeam Draw-to-Quote Tool: Implementation Plan" doc. Decisions: Revu Core or higher; Bluebeam
on web allowed for runs and counts; the kit is per user only; no Studio integration for now.

| Part | Built | Where |
| --- | --- | --- |
| Contract | Markup Subjects (`IL Run <style>[ @<type>]`, `IL Fixture <type>`, `IL Room <name>`, `IL Cabinet[ @<tag>]`, `IL PSU <item>[ @<tag>]`, `IL Control <item>[ @<tag>]`, `IL Wire <class>`, `IL Jumper`, `IL Feed`) and the `ilL ...` custom columns | `tools/bluebeam/conventions.json` |
| Parity | A registry row for every toolkit command, ILCHECK code, package section, catalog key, column, Subject and reader check, with what AutoCAD, Bluebeam and DXF do; CI gates fail when one is missing or a supported row has no test | `tools/parity/features.json`, `tests/portal_unit/test_parity_registry.py` |
| Server checks | RUN_MISSING_TYPE, RUN_NO_ROOM, RUN_NO_STYLE, CUT_SNAP and TAPE_RUN_TOO_LONG ported with parity cases (the preview now shows RUN_NO_ROOM and TAPE_RUN_TOO_LONG warnings for every source) | `system_design/drawing_checks.py`, `check-cases.json` |
| Symbols | `symbols.json` is the one geometry: the DXF library and the new symbols PDF are both written from it | `tools/cad_toolkit/symbols/` |
| Kit | Per-user zip from the CAD catalog: README.pdf, tools.json and tools.csv (a tool per preset, template, library type, symbol, driver and controller, with W/ft and max-run hints), columns.md, Choice CSVs, the symbols PDF, conventions.json, kit.json. Resources page card; `download_bluebeam_kit` | `system_design/bluebeam_kit.py`, `system_design/simple_pdf.py` |
| Reader | Marked-up PDF to `ilq/2` from Subjects: runs (length from the page or viewport measure, curves give a radius, first vertex is the feed end), rooms, fixtures from the library, sheets and scale, PSUs, cabinets, controls, wires and feed points by position; ids stable by markup name; reader checks BB_*; same safety limits as the spike probe | `portal/bluebeam_ingest.py`, `system_design/pdf_markups.py` |
| Import | `.pdf` accepted (inline up to 20 MB, larger through the user's own private upload), parsed once per preview and commit (cached), `markup_map_json` on the import record so re-uploads keep ids and an unchanged one writes nothing, Markups report in the portal and Desk preview | `portal/drawing_import.py`, `ill_cad_import.json`, the import JS |
| Spike kit | Click-by-click Revu steps and an analyzer that decodes the exported .btx, columns XML, profile, Markups Summary and PDF and drafts the spike report | `tools/bluebeam_spike/SPIKE_STEPS.md`, `analyze_spike.py` |

Built since (2026-12-09, without the spike, so these parts are tested on synthetic files only):

| Part | Built | Where |
| --- | --- | --- |
| Custom columns | Read from any private key on a PDF annotation (a tolerant decoder; `/BSIColumnData` is the third-party name) and from a Markups Summary CSV or XML uploaded with the PDF (rows join by ID = `/NM`, then page, Subject and length). Every `ilL` column is mapped; the Subject wins what it fixes (BB_COLUMN_CONFLICT) | `portal/bluebeam_ingest.py`, `system_design/pdf_markups.py` |
| Groups, copies, zones, links | ilL Group, ilL Copies (a stack group as ILSTACK makes), ilL Zone, ilL PSU, ilL Cabinet, ilL Item, ilL Rating; feed and lead; room environment and level; fixture placement details | `portal/bluebeam_ingest.py` |
| Jumpers | `IL Jumper` Length markups join run B to the end of run A as a JUMPER segment | `portal/bluebeam_ingest.py` |
| Overrides | Accept a warning with a reason in the preview; stored on the import (`overrides_json`) and applied by the next preview, for every source tool | `portal/drawing_import.py`, the import JS |
| Tool Sets and columns XML | Generated from the user's exported seed (`tools/bluebeam/seed/ilLumenate-master.btx`, `columns.xml`): each tool a copy of the seed tool of its kind with its Subject and values changed, re-encoded exactly; anything not reproducible exactly ships the seed unchanged with the reason | `system_design/bluebeam_kit.py` |
| Output | Drawing schedule PDF (runs, cut list, fixture types, riser) for any import; checked Bluebeam PDF with an `IL Check <code>` square per issue on an "ilLumenate check" layer | `portal/bluebeam_output.py` |

Still to confirm with real Revu (`tools/bluebeam_spike/SPIKE_STEPS.md`, `docs/BLUEBEAM_SPIKE_REPORT.md`): where
Revu keeps column values and the Summary's headers and IDs, that generated Tool Sets and columns XML import, the
PDF subtypes Revu writes for Count and Area, `/NM` stability, snap tolerances, and that Revu shows the checked
PDF's layer (Gate C). Custom column names may not contain `/` (Revu refuses it), so watts per foot is `ilL W-ft`.
Set `ill_cad_min_versions` `{"bluebeam": "0.1.0"}` once pilots use the kit.

## Budget quote import (2026-12-11)

A quick quote for budgeting: the drawing is set up, scaled, drawn, grouped and put in rooms, and imported before
the system is designed. Decisions: supplies are still estimated, but power planning never blocks; the choice is
a "Budget quote" box on the import (portal and Desk), for AutoCAD, Bluebeam and DXF alike.

| Part | Built | Where |
| --- | --- | --- |
| Runs | A run whose build fails is planned again without its own supplies (`include_power_supply` false); kept with a "Budget: quoted without power supplies (reason)" note and `budget_power` when that works, the first error otherwise | `Planner.plan_run` |
| Groups | Same for a group's shared supplies (`power.include_supplies` false) | `Planner.plan_group` |
| Drawn PSUs | One whose Item cannot be ordered is set aside before coverage: a warning row, and its runs get estimated supplies | `Planner.unorderable_supplies`, `plan_supplies` |
| Checks | Zone rows and the server's control and wiring codes (`BUDGET_DEFERRED_CODES`) are warnings with a "Budget:" prefix | `Planner.plan`, `deferred_for_budget` |
| Record | `options.budget`; preview returns `budget` and `budget_runs`; the import's `budget` Check, the receipt's `budget`, the history's "(budget)"; the design review re-plans a stored budget import as one | `drawing_import.py`, `ill_cad_import.json`, the import JS |

## Phase 0 live data (read-only, 2026-11-20)

| Data | Live | Effect |
| --- | --- | --- |
| Tape specs with single and double feed max run | 333 of 334 | Ready; `LED-HD-SW` lacks W/ft and max runs. |
| Tape specs with voltage-drop run (what the configurator splits on) | 333 | Hints match the configurator. |
| Tape specs with tape width | 20 of 334 | "Tape wider than profile" check runs only where set. |
| Templates with a side-bend diameter | 10 of 26 active | Bend check limited until `min_bend_radius_mm` is entered. |
| Profiles | 140, all 2000 mm stock | Kit quantity per stick works. |
| Profiles with `cross_section_json` | 6 of 140 | Outlines only for those six. |
| Active tape offerings | 329 | Variant W/ft and cut overrides included. |
| Configuration presets | **0** | Linear and kit runs need presets: create the pilot's presets in the portal configurator. |
| Drivers / controllers / wire specs | 15 / 4 / 1 (`FML-2C-BK`, unverified) | Questions 6 and 7. |
| System Designer | `enabled = 0`, 0 designs, review gate off | Phase 0.3 E2E on staging still to do. |
| Fixture schedules | 156 | |

## Turning it on

1. Deploy and `bench migrate` (new fields, `ilL-CAD-Import`, the report).
2. Site config: `ill_cad_import: true`; pilot customers in `ill_cad_pilot_customers` (JSON list) or the
   designer's Settings pilot list; `ill_cad_all_dealers: true` later.
3. Create the pilot's run presets in the configurator (live has none).
4. Build the bundle (`python -m tools.cad_toolkit.package_bundle --out dist`) and publish it.
5. Fill the capability matrix with ILSPIKE results on full AutoCAD, LT 2025 and Mac (Phase 0.2) and run
   `tools/cad_toolkit/test/run_tests.bat` in `accoreconsole` (Phase 3.10).

## Needs people, not code

0.1 dealer version survey · 0.2 spike runs on real installs · 0.3 designer E2E on staging · 0.4 live data
fixes (`LED-HD-SW`, three drivers; run the field wire and controller imports, then add their prices and
have engineering verify them; read-only here) · 3.4 Kevin reviews
each block's look · 5.1–5.3 pilot jobs, tutorial, review gate on a DMX job.

## Capability matrix (fill from ILSPIKE)

| Capability | Full (Win) | LT 2024/25 | Mac |
| --- | --- | --- | --- |
| entmake/entmod, XData, dictionaries | | | |
| `command` PLINE with pause | | | |
| getfiled / file write | | | |
| vl- string and list functions | | | |
| logand/lsh/boole (SHA-256) | | | |
| `.bundle` autoload | | | |
| ActiveX, reactors, DCL (not used) | | | |
