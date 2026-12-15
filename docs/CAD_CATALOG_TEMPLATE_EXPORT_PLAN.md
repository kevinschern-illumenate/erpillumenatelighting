# CAD Catalog: Full Template Export and On-the-Fly Kit + Tape Styles — Investigation and Implementation Plan

Status: **implemented** (2026-12-01, branch `claude/funny-meitner-5126gs`, toolkit 0.10.0). The plan below is
kept as written; "As built" says where the build differs and what is left for a person to do.

## As built

| WP | Commit | Notes |
| --- | --- | --- |
| WP0 | Give LED Neon runs from CAD their IP rating | Confirmed: the shared test drawing's neon run had no IP rating and now asks for one; the fixture `job-20-runs.json` gained `ip_rating`. |
| WP1, WP6 (server) | Export kit options, template details and an opt-out | `kit_options`/`load_kits`, `template_meta`, `features`, `exclude_from_cad` (O3) on the three template doctypes. |
| WP2 | List the tape templates that fit each extrusion kit | `ilL-Child-Kit-Compatible-Tape`, `compatible_tapes` on kit templates, `tools/seed_imports/kit_compatible_tapes.py`. A read-only run of its derivation on the live data matched 38 of 53 kits; the other 15 have no linear template on their profile family and are listed for entry by hand. The import warning (step 5) is the ported `KIT_TAPE_NOT_LISTED` check, which the import's server checks already turn into a row message. |
| WP3 | Build extrusion kit + tape styles in AutoCAD; Edit a kit style from Recent style | `KIT_IN_GROUP` was not added: `GROUP_FAMILY` already refuses kits in a group. Kit styles built in CAD can be edited from "Recent style in this drawing" (id kept, runs retagged). |
| WP4 | Ask for open kit options on drawing import | Kit choices are `kit.<key>`; the dialogs show them as Kit finish, Kit lens, Kit mounting. |
| WP5 | Save styles built in AutoCAD as presets | The package carries no style ids or labels, so the server derives each style's key, suggested name and code, and the receipt lists saved presets by their runs (`styles: [{runs, preset, label, cad_code, scope}]`); no `ilq/2` change. Step 5 is built as `ILSTYLEOUT` (a style file, `ilstyles/1`) and "Save styles from AutoCAD" on the Resources page (`portal.style_file`, the same save path as the import). |
| WP7 | Add the CAD Catalog Readiness report; Resources banner | Desk report, and a banner on the Resources page for the report's roles (counts cached ten minutes, linking the report). |
| WP6 (toolkit), WP8, WP9 | Toolkit 0.10.0 commit | Length-limit checks, ILCATALOG summary and changed templates, ILFEED standard leads, ILPSU listed supplies first, ILOUT spec sheet table, CI size budget per template, bundle `ilLumenate-cad-toolkit-0.10.0.zip`. |

Left for a person (not possible from CI):

1. Migrate the site (new fields: `exclude_from_cad` on three template doctypes, `compatible_tapes` and its child
   doctype, `is_global` on `ilL-Configuration-Preset`; new report).
2. Run `tools/seed_imports/kit_compatible_tapes.py --site SITE --csv report.csv` (dry run), review, then `--commit`.
3. Open **CAD Catalog Readiness** and fill the gaps it lists (kit maps, tape widths, bend radii, profile outlines).
4. Time ILCATALOG on the new catalog with `accoreconsole` on a staff Windows machine (WP8 step 1) and record it
   here; the live catalog was 706 KB before this work. Run `tools\cad_toolkit\test\run_tests.bat` and commit
   `test/report.txt`.
5. The Resources page already offers the newest committed bundle (0.10.0) after deploy; set
   `ill_cad_min_versions` to `{"autocad": "0.10.0"}` once pilots have it.

Owner request, in their words: *"I want the AutoCAD catalog export to pull the fixture templates we have for
tape and extrusion linear fixtures but also allow me to create custom LED tape and extrusion kit
combinations on the fly based on those templates, and I want those imported in with catalog. Overall I
feel like I have a lot of template data and not enough of it is properly being exported and utilized in my
catalog. Maybe we do a single export of all the template data in one catalog file, and moving forward only
the templates I build for these linear fixtures or whatever would be the way to go."*

---

## 1. Summary

The CAD catalog (`cad-catalog/1`, `system_design/cad_catalog.py`) is already **one file** with every
active tape/COB/neon template, every linear fixture template (with its full configurator cascade), every
extrusion kit template, all profiles, drivers, controllers and the user's presets. Tape and linear
fixture templates can already be turned into run styles in AutoCAD on the fly (ILSTYLE "New tape or neon
style", "New linear fixture style"). What is missing:

1. **Extrusion kits cannot be drawn from templates at all.** Kit templates are exported with only a
   default profile and stock length: no finish, lens or mounting options, no lens, no tape compatibility.
   ILSTYLE has no "New extrusion kit style"; a kit style can only come from a *saved preset*, and the live
   site has **0 presets**. So today no kit can be drawn from the catalog, and no "kit + tape" combination
   can be built in CAD.
2. **Combinations made in CAD don't come back as catalog styles.** The import builds them into schedule
   lines, but nothing saves them as reusable styles, so the next catalog download doesn't include them.
   Staff presets are private to the staff user who made them; there is no company-wide or global
   "standard style" that every drafter gets.
3. **A lot of template data is dropped or empty:** IP Rating options are not exported (and LED Neon runs
   from CAD probably fail import because of it, see WP0). Feed lead lengths, length limits, spec sheet URLs,
   series and compatible power supplies are not exported. On the data side, 90% of tape variants have no
   tape width, 88% have no bend radius, no linear template has a bend radius, and 50 of the 52 profiles used
   by linear fixtures and kits have no cross-section outline. The checks that depend on these
   (TAPE_WIDER_THAN_PROFILE, BEND_RADIUS) are effectively switched off.

The plan keeps **one catalog file** (same `cad-catalog/1` schema, additive fields only, so 0.7–0.9
toolkits keep working), makes it **template-driven** (every template you build and activate appears in
CAD with everything needed to configure it, kits included), adds **kit + tape styles built on the fly**
in AutoCAD, saves the combinations you build back as **presets that ride along in the next catalog**,
and adds a **CAD Catalog Readiness report** so missing template data stops silently disabling features.

---

## 2. Investigation findings (evidence)

### 2.1 How the pieces fit today

| Piece | File | What it does |
| --- | --- | --- |
| Catalog builder | `illumenate_lighting/illumenate_lighting/system_design/cad_catalog.py` | `load_data()` reads templates, specs, offerings, profiles, presets; pure `build_payload()` projects them; `forbidden_keys()` refuses any price/cost/rank key (D6). |
| Catalog endpoints | `system_design/api.py` → `get_cad_catalog`, `download_cad_catalog` | Per-user file (`illumenate_catalog_<hash8>.json`), `indent=1` so the LISP reader reads it line by line. Linked from `templates/pages/resources.py`. |
| Toolkit catalog code | `tools/cad_toolkit/lisp/il-catalog.lsp` | Lookups (`il-cat-template`, `il-cat-variant`, `il-style-variant`, `il-style-profile`), linear cascade helpers, custom styles. Pure; CI runs it through `tools/cad_toolkit/test/mini_lisp.py`. |
| Toolkit commands | `tools/cad_toolkit/lisp/il-commands.lsp` | `c:ILCATALOG`, `c:ILSTYLE` (`il-new-tape-style`, `il-new-linear-style`, custom styles, kit → "Tape for the kit" prompt at ~line 332). |
| ILCHECK rules / ilq writer | `tools/cad_toolkit/lisp/il-model.lsp` (~line 250–300 for style rules) | TEMPLATE_DISCONTINUED, BEND_RADIUS, PROFILE_NOT_CURVE_CAPABLE, TAPE_WIDER_THAN_PROFILE. Server mirror: `system_design/drawing_checks.py`, parity cases `tools/system_designer/fixtures/cad/check-cases.json`. |
| Package schema | `tools/system_designer/packages/core-schemas/src/ilq.ts` (Zod), `public/system_designer/schema/ilq.schema.json`, `system_design/ilq_schema.py` | `IlqStyleSchema` already supports `family: "Extrusion Kit"` with `tape: {family, template, selections}`. **No schema change is needed for kit + tape styles.** |
| Drawing import | `illumenate_lighting/illumenate_lighting/portal/drawing_import.py` | `requests_for()` turns a kit style into a kit request (`validate_kit_configuration`, qty = whole profile sticks via `kit_quantity`) plus a tape build; tape/linear go through `portal.configuration.calculate`. |
| Kit configurator | `api/extrusion_kit_configurator.py` | `KIT_SELECTION_KEYS = (kit_template, finish, lens_appearance, mounting_method)`. Finish → `ilL-Rel-Kit-Profile-Map`; lens → `ilL-Rel-Kit-Lens-Map`; mounting → `ilL-Rel-Kit-Mounting-Map` (or none for "no accessory" methods, `api/mounting_accessory.py`); endcaps follow the finish (`ilL-Rel-Finish Endcap Color` → `ilL-Rel-Kit-Endcap-Map`, Solid + Feed-Through). |
| Presets (run styles) | `portal/presets.py`, doctype `ilL-Configuration-Preset` | `{family, template, selections[, segments]}` saved per user, optionally shared with the user's company; `cad_code`, `cad_enabled`. `cad_catalog.load_styles()` exports them as `styles`. Staff see only their own. Seed script: `tools/seed_imports/cad_starter_presets.py`. |

### 2.2 The live catalog (read from the production site on 2026-12-01, staff token)

Size **706 KB**. Section sizes:

| Section | Count | Bytes | Notes |
| --- | ---: | ---: | --- |
| `templates` (tape/COB/neon) | 36 | 165 KB | 321 variants. `non-tdr-sw` and `non-ucl-sw` have **0 variants** (undrawable). |
| `fixture_templates` (linear) | 161 | 503 KB | Every one has `linear`. 71% of the file; `combos` alone 290 KB; option lists (feed directions, finishes, mountings, lenses...) are repeated in full in every template. |
| `kit_templates` | 51 | 8.5 KB | Only `code, name, status, profile, stock_length_in`. **No options.** |
| `profiles` | 153 | 53 KB | **6** have an outline; 10 have no width. Of the 52 profiles linear/kit templates use, **2** have an outline. |
| `controllers` | 67 | 38 KB | 62 flagged incomplete. |
| `styles` | 0 | — | `ilL-Configuration-Preset` count on the site: **0**. |
| `library_types` | 0 | — | |

Tape variant data completeness (321 variants): `width_in` missing **288**, `min_bend_radius_in` missing
**282**, `cut_in` missing 46 (free-cut ones are expected), `environment_rating` missing 17. Linear
templates: `min_bend_radius_in` missing on **161/161**.

Data that exists on the site but is not exported:

- Kit templates (53 on site, 51 exported): allowed options per type (e.g. `KIT-RA01`: finishes Black /
  Anodized Silver / White; lenses White, White Lens / Linear Louver, White Lens / Hex Louver; mountings
  Mounting Clip, Magnet Mount, Suspension Cable), 147 profile maps, 124 lens maps, 43 mounting maps,
  298 endcap maps, lens stock length, per-kit endcap/accessory quantities, `default_lens_spec`, `series`,
  `default_profile_family`, spec sheet URL.
- Tape templates (41): **IP Rating** option rows on 16 templates (`TAPE_OPTIONS` in `cad_catalog.py` has
  no IP Rating), `feed_lengths` on 29, `compatible_power_supplies` on 16, `production_interval_mm` on 24,
  top bend diameter on 12.
- Linear fixture templates: `feed_lengths`, `min/max_length_mm`, `length_increment_mm`,
  `leader_allowance_mm_per_fixture`, `minimum_top_bend_diameter_mm`, `compatible_power_supplies`,
  `output_options`/`delivered_lumens`, spec sheet URL, series.
- LED Sheet (2), Driver (5) and Controller (7) templates are not in the catalog (drivers/controllers come
  from the System Designer snapshot instead, which is correct for CAD).
- There is **no tape ↔ kit compatibility data anywhere** in the codebase. It can be derived: a linear
  fixture template on the same profile family (e.g. `ILL-RA01-SW`, profile family `RA01`) lists 72 allowed
  tape offerings, whose tape specs belong to tape templates (`led-hd-sw`). That is the seed for WP2.

### 2.3 Probable bug found: LED Neon runs from CAD fail to import

`validate_neon_configuration` (`api/tape_neon_configurator.py` ~line 1238) requires `ip_rating` on **every
segment** (`seg_required = ["ip_rating"]`). The CAD import builds neon segments with `tape_segments()`
(`portal/drawing_import.py`), whose `TAPE_SEGMENT_KEYS` do not include `ip_rating`, and the CAD catalog
never offers IP Rating. So, as far as the code shows, every neon run imports as an **error** ("Segment 1:
Missing fields: ip_rating"), not as `needs_choice`. Existing tests mock the configurator, so CI does not
catch it. Confirm with the test in WP0 before fixing.

### 2.4 Baseline

`python3 -B -m unittest discover -s tests/portal_unit -p "test_cad_catalog.py"` (23 OK) and
`-p "test_drawing_import.py"` (81 OK) pass on `main` at `3dec08a`. Toolkit version `0.9.0`
(`*il-version*` in `tools/cad_toolkit/lisp/il-util.lsp`).

---

## 3. Target design

### 3.1 Principles (keep these)

- **One catalog file, additive changes.** Stay on `cad-catalog/1` and only add fields/sections. The
  toolkit refuses any other schema string (`il-catalog-read`), so a bump would break every installed
  toolkit. New toolkit features check for the new fields and degrade gracefully when they are absent.
- **Template-driven.** Anything a configurator can build from an active, visible template must be
  buildable from the catalog without a preset. Presets become *saved combinations*, not a prerequisite.
- **The configurator stays the authority.** The catalog precomputes only what the portal configurator
  would allow (same rules, same tables), and the import re-plans every run on the server. The LISP side
  only does hints.
- **D6 still holds.** No price, MSRP, adder, cost or rank anywhere (`forbidden_keys` walks the payload;
  kit `allowed_options` rows carry `msrp_adder`: never copy them wholesale).
- **AutoLISP constraints** (from `tools/cad_toolkit/README.md`): no `vlax-/vla-/vlr-`, no DCL; command-line
  prompts only; no local variable named after a function; every call must be AutoLISP or defined in the
  toolkit (CI checks these). Pure logic goes in `il-catalog.lsp` / `il-model.lsp` so CI can run it.

### 3.2 What "a single export of all the template data" becomes

The existing per-user download stays the single file, and gains:

```
cad-catalog/1 (additive)
├── templates[]            tape/COB/neon   + ip_rating option, feed_lengths, length limits, series,
│                                            spec_sheet_url, compatible_psus, updated_on
├── fixture_templates[]    linear          + feed_lengths, length limits, top bend, series, spec_sheet_url,
│                                            compatible_psus, updated_on
├── kit_templates[]        extrusion kits  + kit {finishes, lenses, mountings, defaults, per_kit, tapes},
│                                            lens_stock_length_in, series, spec_sheet_url, updated_on
├── profiles[]                             + max_w_per_ft, environments
├── styles[]               presets         + tape (kit presets), scope ("mine" | "company" | "global")
└── features[]             NEW: ["kit_options", "kit_tapes", "ip_rating", ...] so the toolkit can tell
                                 what this server sends
```

"Moving forward only the templates I build": no separate export step. When a template is built and set to
an offered status (Active / Active + Live; staff also Internal Only), it is in the next download, with its
kit/tape/linear options. The Readiness report (WP7) tells you what that template is still missing before
CAD can use all of it. A per-template opt-out, **Exclude from CAD catalog** (`exclude_from_cad`, default
off), keeps a template you don't want drafters to see out of the file (O3, WP1 step 4).

### 3.3 The kit + tape style, end to end

```
AutoCAD ILSTYLE "New extrusion kit style"
  kit template (KIT-RA01 Rainier [SF])                       ← kit_templates[].kit
  finish (Black → profile CH-RA01-BK)                        ← kit.finishes[] (only finishes with profile
                                                               + endcap maps that resolve)
  lens (White 56% / Linear Louver / Hex Louver)              ← kit.lenses[]
  mounting (Clip / Magnet / Suspension; "no accessory" noted) ← kit.mountings[]
  tape: compatible tape templates first (led-hd-sw ...)      ← kit.tapes[] (WP2), else any LED/COB tape
        → that template's options (existing il-new-tape-style prompts, IP rating included)
  name: "RA01 Black White + HD-SW 3000K 300lm"
  ⇒ style {id "kit:<name>", family "Extrusion Kit", template "KIT-RA01",
           selections {finish, lens_appearance, mounting_method},
           tape {family "LED Tape", template "led-hd-sw", selections {...}}}
Draw runs (ILTAPE) → hints use the tape variant, the finish's profile, kits per run
ILQUOTE → ilq/2 (unchanged schema) → portal Import Drawing
  preview: kit line (validate_kit_configuration, qty = profile sticks) + tape build
  NEW: "Save styles from this drawing as presets" (label, CAD code, share with company / global)
commit → schedule lines; chosen styles saved as ilL-Configuration-Preset (kit presets keep their tape)
Next catalog download → styles[] carries them → ILSTYLE "Saved preset" offers them in every drawing
```

---

## 4. Data shapes (contract for the implementer)

### 4.1 `kit_templates[]` (additions)

```json
{
  "family": "Extrusion Kit",
  "code": "KIT-RA01",
  "name": "Rainier [SF]-6.5ft Extrusion Kit",
  "status": "Active + Live",
  "profile": "CH-RA01-BK",
  "stock_length_in": 78.7402,
  "lens_stock_length_in": 78.7402,
  "series": "Rainier",
  "profile_family": "RA01",
  "spec_sheet_url": "https://app.illumenate.lighting/spec-sheets/illumenate-lighting_kit-ra01.pdf",
  "updated_on": "2026-11-25",
  "kit": {
    "finishes":  [{"value": "Black", "label": "Black", "profile": "CH-RA01-BK", "endcap_color": "BK"}],
    "lenses":    [{"value": "White", "label": "White", "transmission_pct": 56.0, "lens_spec": "LNS-RAXX-WH-WH"}],
    "mountings": [{"value": "Mounting Clip", "label": "Mounting Clip", "no_accessory": false}],
    "defaults":  {"finish": "Black", "lens_appearance": "White", "mounting_method": "Mounting Clip"},
    "per_kit":   {"profiles": 1, "lenses": 1, "solid_endcaps": 2, "feed_endcaps": 2, "mounting_accessories": 6},
    "tapes":     [{"family": "LED Tape", "template": "led-hd-sw", "default": true}],
    "tapes_verified": true
  }
}
```

Rules (mirror `extrusion_kit_configurator`, not re-invent):

- Candidate values per type = the template's active allowed options of that type (`template.get_allowed_values`
  semantics), else all active records of the attribute doctype (`_build_init_response` fallback).
- A **finish** is listed only if `ilL-Rel-Kit-Profile-Map(kit_template, finish, is_active)` has a row whose
  `profile_item` is enabled (`item_availability.enabled_rows`) **and** `_resolve_kit_endcaps(kit, finish)`
  would succeed (finish → `ilL-Rel-Finish Endcap Color` → Solid and Feed-Through rows in
  `ilL-Rel-Kit-Endcap-Map` with enabled items). `profile` = that map's `profile_spec`.
- A **lens** is listed only if `ilL-Rel-Kit-Lens-Map(kit_template, lens_appearance, is_active)` has an
  enabled `lens_item` (same as `get_kit_cascading_options`). `transmission_pct` uses
  `tape_selection.transmission_fraction` on the lens appearance's `transmission`, as `linear_options` does.
- A **mounting** is listed if `mounting_accessory.needs_accessory(method)` is false (`no_accessory: true`)
  or an active `ilL-Rel-Kit-Mounting-Map` row has an enabled `accessory_item`.
- `defaults`: each type's `is_default` row if it survived the filters, else omit (ILSTYLE then defaults
  to the first entry).
- `per_kit` = `_kit_quantities` / template quantity fields (counts only, never items' prices).
- `kit` is `null` (omitted) when any of the three lists is empty; the template is still listed (so
  TEMPLATE_DISCONTINUED keeps working for old drawings) and the Readiness report says why.
- Precompute with **batched queries** (one `get_all` per map doctype filtered by the exported kit names,
  one for `ilL-Rel-Finish Endcap Color`, one `enabled_rows` pass per item field), in a new
  `load_kits(template_names)` beside `load_linear`, and a **pure** `kit_options(template, data)` beside
  `linear_options`. Do not call `validate_kit_configuration` per combination (N+1, and it is
  `template_scoped`/`price_scoped`). Add a parity test (WP1) that the pure function agrees with the
  configurator on fixture rows.

### 4.2 `templates[]` (tape/COB/neon) additions

- `TAPE_OPTIONS["IP Rating"] = ("ip_rating", "ip_rating", "IP rating")`, placed after Environment
  Rating in `OPTION_ORDER`. Only active rows; default as for the other options.
- `feed_lengths`: `[{"label", "code", "step"}]` from `feed_lengths` (same keys `product_projection.py`
  uses).
- `min_length_in`, `max_length_in`, `length_increment_in` (when set; 0 means unset), `top_bend_radius_in`
  (half of `minimum_top_bend_diameter_mm`), `series`, `spec_sheet_url` (`spec_sheet_public_url`),
  `compatible_psus`: item codes from `compatible_power_supplies` (codes only), `updated_on` (date of
  `modified`).
- Do **not** add `production_interval_mm` until there is a CAD use for it (O6).

### 4.3 `fixture_templates[]` additions

Same metadata as 4.2: `feed_lengths`, length limits, `leader_allowance_in`, `top_bend_radius_in`,
`series`, `spec_sheet_url`, `compatible_psus`, `updated_on`. The `linear` cascade is unchanged.

Multi-strip templates (feature `tape_strips`, toolkit 0.13.0): a template with more than one tape strip
per extrusion carries `tape_strips` and `strip_feed_mode` (absent for one strip). Its delivered outputs
are the fixture's (tape lm/ft x transmission x strips) and each `combos[].tapes` entry gives `w_per_ft`
for the whole fixture (every strip) and `w_per_ft_circuit`, what one leader carries (one strip in
Separate Feeds, every strip in Single Feed). The toolkit's run split and Bluebeam's max run use
`w_per_ft_circuit`; watts and the profile heat check use `w_per_ft`.

### 4.4 `profiles[]` additions

`max_w_per_ft` (thermal limit, already on `ilL-Spec-Profile`) and `environments` (from
`supported_environment_ratings`). Used by the new kit checks (WP3).

### 4.5 `styles[]` additions

- `tape: {family, template, selections}` when the preset is an Extrusion Kit preset that saved its tape.
- `scope`: `"mine"`, `"company"` or `"global"` (WP5).

### 4.6 `features`

A top-level sorted array of strings naming the additive capabilities this server's catalog has, e.g.
`["ip_rating", "kit_options", "kit_tapes", "styles_scope", "template_meta"]`. Include it in the hash body.
The toolkit uses it only for friendlier messages ("download the current catalog to configure kits").

### 4.7 Hash and per-user keys

`styles` and `library_types` stay in `PER_USER_KEYS` (outside the hash). Everything above is per-snapshot
content, so it is inside the hash. Note: `updated_on` makes the hash change whenever a template is saved,
which is what the staleness check wants.

---

## 5. Work packages

Each WP lists files, the change, tests and acceptance. Test helpers and fixture conventions:
`tests/portal_unit/test_cad_catalog.py` (records in `tools/system_designer/fixtures/cad/catalog-records.json`
build the committed `catalog.sample.json`; regenerate it with the module-level `write()` helper in that test file),
`tests/portal_unit/test_cad_lisp.py` (runs the pure LISP), `tests/portal_unit/test_drawing_import.py`,
`tests/portal_unit/test_drawing_checks.py` with `check-cases.json`.

### WP0 — Neon IP rating (bug fix, ship first, server only)

1. **Confirm**: add a test in `test_drawing_import.py` that plans a neon run through `requests_for` and
   asserts every neon segment carries `ip_rating` (fails today). Optionally, on staging, preview a package
   with one `LED Neon` run to see the real error.
2. `cad_catalog.py`: add IP Rating to `TAPE_OPTIONS` / `OPTION_ORDER` (4.2). `load_data` already loads
   every field in `TAPE_OPTIONS`; add `ip_rating` to the allowed-option fields there.
3. `drawing_import.py`:
   - Add `"ip_rating"` to `TAPE_SEGMENT_KEYS` so a preset's segment value survives.
   - In `tape_segments(run, style)`, when `style["family"] == "LED Neon"`, set each segment's `ip_rating`
     from `style.selections.ip_rating` if the segment has none. (Tape and COB segments ignore it.)
   - When a neon run still has no IP rating, return `needs_choice` with `ip_rating` in `missing`, not an
     error: in `plan_run`, map the configurator's "Missing fields: ip_rating" result (or check before
     calling) to `entry["missing"] = ["ip_rating"]`. `option_values()` already builds choice lists from
     `cad_catalog.template_options`, so the dialog offers IP67/IP68 once step 2 is in.
   - `apply_choices` merges choices into `selections`; make sure the chosen `ip_rating` also lands on the
     neon segments (re-run the segment fill after `apply_choices`).
   - Groups: `group_member_segments` for neon must do the same.
4. `il-new-tape-style` needs no change: it already asks every option the template lists, so IP rating is
   asked once the catalog has it. Regenerate `catalog.sample.json` with an IP Rating row on the neon record.
5. Tests: catalog option order includes `ip_rating`; neon segment fill; neon without rating → `needs_choice`;
   choice → valid request; group neon members carry it.

Acceptance: a CAD package with an LED Neon run whose style has `ip_rating` previews `ok`; without it,
`needs_choice` offering the template's IP ratings.

### WP1 — Kit options in the catalog (server)

Files: `system_design/cad_catalog.py`, `tools/system_designer/fixtures/cad/catalog-records.json`,
`catalog.sample.json`, `tests/portal_unit/test_cad_catalog.py`.

1. `load_kits(template_names)` (DB): batch-load `ilL-Child-Kit-Allowed-Option` rows (via `_children`, fields
   `option_type, finish, lens_appearance, mounting_method, is_default, is_active`; never `msrp_adder`), the
   three kit maps, the endcap maps, `ilL-Rel-Finish Endcap Color` (active, `is_default DESC, modified DESC`),
   lens appearance `transmission` (`_attribute_rows` already loads lenses), the "no accessory" methods
   (`mounting_accessory.methods_without_accessory`), and the enabled items (`item_availability.enabled_rows(rows, field)` already batches one
   query per list: call it once per map list, not per row).
2. Pure `kit_options(template, data)` returning the `kit` object of 4.1, and `kit_template(template, kits=None)`
   extended with the metadata fields. Keep output ordering stable (label order, as the configurator sorts).
3. `load_data`: extend the kit `get_all` fields (`template_code`, `series`, `default_profile_family`,
   `lens_stock_length_mm`, `solid_endcap_qty`, `feed_through_endcap_qty`, `mounting_accessory_qty`,
   `default_lens_spec`, `spec_sheet_public_url`, `modified`) and pass `kits=load_kits(...)` through to
   `build_payload` (`data.get("kits")`, so old records without it still build).
4. **Exclude from CAD catalog (O3).** Add a Check field `exclude_from_cad` ("Exclude from CAD catalog",
   default 0, description "Leave this template out of the AutoCAD catalog download; the portal still offers
   it") to `ilL-Tape-Neon-Template`, `ilL-Fixture-Template` and `ilL-Extrusion-Kit-Template`, next to
   `product_status`. Which templates are in the catalog is otherwise unchanged (O1: active templates in an
   offered status; dealers Active and Active + Live, staff also Internal Only, via
   `portal_listing.template_filters`). In `load_data`, add `exclude_from_cad != 1` to the three template
   queries, guarded with `frappe.db.has_column` so an unmigrated site still builds the catalog. Excluded
   tape templates also drop out of `kit.tapes` (WP2 already keeps only exported tape templates). A drawing
   that already uses an excluded template gets `TEMPLATE_DISCONTINUED` in ILCHECK and on import, the same as
   a discontinued template. The field description says so, and the Readiness report (WP7) lists excluded
   templates. Test: an excluded template of each family is missing from the payload and from
   `template_index`, and a site without the column still builds.
5. Tests:
   - kit with three finishes where one has no endcap map → two finishes; lens without active map dropped;
     "no accessory" mounting listed with `no_accessory: true`; disabled item → value dropped.
   - kit with no lens map → `kit` omitted, template still listed.
   - fallback to all attribute records when the template lists no options of a type.
   - **parity**: for fixture rows, every (finish, lens, mounting) the catalog lists passes a stubbed
     `validate_kit_configuration` built from the same rows, and every listed-out value fails it. Model this
     on `test_loader_rows_build_the_same_cascade`.
   - `forbidden_keys` finds nothing (add `msrp_adder` to a kit option record to prove it is not copied).
   - Regenerate `catalog.sample.json`; `test_committed_sample_matches_the_mapping` must pass.

Acceptance: the live catalog's `KIT-RA01` shows 3 finishes, 3 lenses, 3 mountings with the right profiles.
Size grows by roughly 51 × 1–1.5 KB.

### WP2 — Kit ↔ tape compatibility

Files: new child doctype, `ilL-Extrusion-Kit-Template` JSON, seed script, `cad_catalog.py`, import warnings.

1. New child doctype **`ilL-Child-Kit-Compatible-Tape`** (`istable`): `tape_template` (Link
   `ilL-Tape-Neon-Template`, required), `is_default` (Check), `notes` (Small Text). Add table field
   `compatible_tapes` to `ilL-Extrusion-Kit-Template` in a new section "Compatible tape (CAD and
   configurator)". Follow the existing child doctype folder layout (`ill_child_kit_allowed_option` is a
   good model) and check `api/test_migration_assets.py` for any doctype registration lists.
2. Validation on the kit template (`ill_extrusion_kit_template.py`): only `LED Tape` and `COB Tape`
   templates; no duplicates; at most one default.
3. Seed script `tools/seed_imports/kit_compatible_tapes.py` (pattern: `cad_starter_presets.py`, dry run by
   default, CSV report, `--apply` to write):
   - For each kit template, find linear fixture templates on the same profile family (match
     `ilL-Spec-Profile.family` of the kit's `default_profile_spec`, or the template's
     `default_profile_family`).
   - Collect their `allowed_tape_offerings` → `ilL-Rel-Tape Offering.tape_spec`.
   - Tape templates whose `allowed_tape_specs` (or `default_tape_spec`) contain any of those specs are
     compatible; the one matching the most offerings is the default.
   - Write `compatible_tapes` rows only where the kit has none (never overwrite hand edits). Print kits with
     no derivable match for manual entry.
   - Unit test with in-memory records (see `test_cad_starter_presets.py` for the harness style).
4. Catalog: `kit.tapes` from `compatible_tapes`, keeping only tape templates that are themselves exported
   to this user (visible, active, at least one variant). `tapes_verified: true` when the list came from
   the table; when the table is empty, omit `tapes` and set `tapes_verified: false` (toolkit offers every
   LED/COB tape template and ILCHECK adds an info).
5. Import (`drawing_import.plan_run`, kit branch): if the kit template has `compatible_tapes` and the
   style's tape template is not in it, add a **warning** message ("led-sd-px is not listed as compatible
   with KIT-RA01"), not an error (O2). The drafter can proceed.
6. Optional, same WP: show the compatible tapes in the portal kit configurator as a suggestion. Not
   required for CAD.

Acceptance: after the seed runs, `KIT-RA01` lists `led-hd-sw` (and the other tape templates sharing
specs with the RA01 linear templates) with one default.

### WP3 — AutoCAD: "New extrusion kit style", hints and checks (toolkit 0.10.0)

Files: `tools/cad_toolkit/lisp/il-catalog.lsp`, `il-commands.lsp`, `il-model.lsp`, `il-util.lsp`
(version), `tools/cad_toolkit/README.md`, `test_cad_lisp.py`, `check-cases.json`, `drawing_checks.py`.

1. Pure helpers in `il-catalog.lsp`:
   - `il-kit-choices (template key)` → the `{value,label}` entries of `kit.finishes|lenses|mountings`.
   - `il-kit-tapes (catalog template)` → the tape template objects to offer: `kit.tapes` resolved through
     `il-cat-template`, default first; when `tapes_verified` is false or absent, every `LED Tape`/`COB Tape`
     template.
   - `il-kit-style (template choices tape label)` → the style object of §3.3, id `kit:<label>` made unique
     the way custom style codes are (`il-custom-new-code` logic) so it never replaces another style.
   - `il-kit-style-name (template choices tape)` → default name, e.g. `KIT-RA01 Black White + led-hd-sw 3000K`.
   - `il-kit-quantity (length-in stock-in)` → `ceil(length / stock)` with the same `1e-9` tolerance as
     `drawing_import.kit_quantity`; add golden cases to `tools/system_designer/fixtures/cad/lisp-subset.json`
     and the Python reference `tools/cad_toolkit/reference/cad_subset.py`.
2. `il-style-profile`: for an Extrusion Kit style, use the profile of the chosen finish
   (`kit.finishes[value = selections.finish].profile`) when present, else the template default (today's
   behaviour).
3. `il-commands.lsp`:
   - Refactor `il-new-tape-style` so the template list can be passed in (`il-new-tape-style-from catalog
     family templates`), keeping the current function as a wrapper. Neon must not be offered for kits.
   - New `il-new-kit-style (catalog)`: pick kit template (only those with `kit`; message to download the
     current catalog when none have it, using `features`), then finish (show `label  [profile]`), lens (show
     transmission %, reuse `il-linear-lens-entry` style), mounting (append "(no accessory)"), then "Tape for
     the kit": offer **compatible tape templates** → existing option prompts, or **"Use a tape style in this
     drawing / preset"** (today's path); then the name.
   - `c:ILSTYLE`: add **"New extrusion kit style"** to the source list. The existing block that asks for a
     kit's tape when a preset has none stays (for old kit presets).
   - "Recent style in this drawing" → for a kit style offer `Use` / `Edit` (re-ask with current answers as
     defaults, keep the id, retag runs with `il-refresh-style-runs`). Nice to have; can follow in 0.10.1.
   - Run tag / ILOUT: show "N kits" for kit runs from `il-kit-quantity` (hint only).
4. ILCHECK (`il-model.lsp`), each with a parity case in `check-cases.json` and the Python port in
   `drawing_checks.py`:
   - `KIT_OPTION_GONE` (error): the style's finish, lens or mounting is no longer in the catalog's `kit`
     lists (only when the catalog has `kit` for that template).
   - `KIT_TAPE_NOT_LISTED` (warning): `tapes_verified` and the tape template is not in `kit.tapes`.
   - `KIT_TAPE_UNVERIFIED` (info): the kit has no compatibility list.
   - `PROFILE_OVER_WATTS` (warning): tape variant `w_per_ft` > the profile's `max_w_per_ft` (needs 4.4).
   - `KIT_IN_GROUP` (error) if a kit run is in an ILGROUP/ILSTACK group: groups are built by the group
     configurator, which does not take kits (`GROUP_FAMILIES` in `drawing_import.py`). Check whether the
     server already rejects this; if it does, still add the toolkit check so it is caught before upload.
   - Existing `TAPE_WIDER_THAN_PROFILE` and `BEND_RADIUS` start working once WP7 data is filled.
5. Bump `*il-version*` to `0.10.0`; README "Extrusion kit styles (0.10.0)" section and `ILHELP` text.
   Rebuild and commit the bundle (`python -m tools.cad_toolkit.package_bundle --out dist --publish`);
   `test_cad_bundle.py` checks the committed zip name matches `*il-version*`.
6. Tests in `test_cad_lisp.py`: kit choices from `catalog.sample.json`; kit style shape equals what
   `drawing_import.requests_for` expects (round-trip: write a package with a kit run through the toolkit's
   ilq writer, validate with `ilq_schema.py`, plan it with the import's pure helpers); id uniqueness;
   default name; `il-kit-quantity` golden cases; profile-from-finish; each new ILCHECK rule.

Acceptance (manual, staff AutoCAD): ILCATALOG on a fresh catalog → ILSTYLE → New extrusion kit style →
KIT-RA01 / Black / White / Mounting Clip → led-hd-sw options → draw a 20 ft run → ILCHECK clean → ILQUOTE
→ portal import previews a kit line (4 kits of KIT-RA01 for 240 in) plus a tape build.

### WP4 — Import side for on-the-fly kit styles

Files: `portal/drawing_import.py`, `public/js/portal/schedule/drawing_import.js`,
`public/js/desk_drawing_import.js`, `test_drawing_import.py`.

The import already builds kit + tape styles (`requests_for`). Add:

1. Kit `needs_choice`: if a kit style lacks `finish`, `lens_appearance` or `mounting_method`, report
   `needs_choice` with the missing keys (today `validate_kit_configuration` returns an error), and extend
   `option_values()` to supply kit choices (reuse `cad_catalog.kit_options` on loaded rows). `apply_choices`
   currently skips the kit part (`if part != "kit"`): apply choices to the kit request too, keyed so tape
   and kit choices don't collide (e.g. the dialog namespaces kit keys as `kit.finish`).
2. Kit tape segments: `requests_for` calls `tape_segments(run, {})`, so a kit tape gets no feed defaults
   and (after WP0) no IP rating. Pass the tape's own selections so the WP0 fill and any default feed apply.
3. The WP2 warning, and the server-side ports of the WP3 checks (`server_issues` runs `drawing_checks`).
4. Preview row text: show the kit's finish/lens/mounting and the tape template in the style column for
   kit rows (today `style` shows only the preset label or template).

### WP5 — Save CAD-built styles back as presets ("imported in with catalog")

Files: `portal/presets.py`, `ilL-Configuration-Preset` doctype JSON (+ patch), `cad_catalog.load_styles` /
`style_row`, `portal/drawing_import.py` (commit), the two drawing import JS dialogs, `il-commands.lsp`
(ILRECEIPT), tests `test_presets.py`, `test_drawing_import.py`, `test_cad_catalog.py`.

1. **Kit presets keep their tape.** `presets.REQUEST_KEYS` gains `"tape"`; `_request` validates it (object
   with `family` in LED Tape/COB Tape, `template`, `selections` object; price-stripped); `revalidate` also
   checks `template_problem(tape.family, tape.template)` and reports it. `style_row` exports `tape`;
   `map_custom_styles` copies `request["tape"]` into the run style. Kit presets without `tape` keep working
   (the toolkit asks for the tape, as today).
2. **Global (company-standard) styles.** New Check `is_global` on `ilL-Configuration-Preset` (staff only
   may set it; enforce in `prepare`). `load_styles` adds global presets for every actor; `list_presets`
   lists them read-only to non-staff. Visibility is still re-checked per user by `revalidate` (a global
   preset on an Internal Only template must not reach dealers: test this). `style_row` adds `scope`.
   `cad_code` uniqueness: add a global scope to `_code_scope` so a global code cannot collide with a
   company code. Precedence (O4): for a company's users, the company's own code wins in
   `find_by_cad_code` and in `load_styles` (a global preset whose code a company already uses is exported
   to that company's users without its `code`). When staff save a global preset whose code a company
   already uses, the save succeeds and returns a warning naming the clash.
   Migration: new column only, default 0; `load_styles` already guards missing columns with `_present`.
3. **Import dialog: "Save styles from this drawing".** Preview returns `drawing_styles`: each distinct
   non-preset, non-custom style the package uses (tape, linear, kit+tape), with run count, a suggested label
   (the CAD style label) and a suggested `cad_code` (slug of the label, `presets.normalize_cad_code`), and
   whether an identical preset already exists for this user (compare canonical requests). The dialog shows
   a checkbox per style plus label, CAD code, "share with my company" and, for staff, "global". Commit
   receives `save_styles: [{style_key, label, cad_code, shared, global}]` and, after the schedule lines are
   saved, calls `presets.save` for each, inside the same `atomic_build`. Errors (duplicate code, too many
   presets) are reported per style as warnings in the import result and receipt; the import itself
   succeeds (O5).
   Custom styles keep the existing "map to a preset" picker and are not offered for saving.
4. **Receipt → drawing.** Add `styles: {<CAD style id>: {preset, label, cad_code}}` to the `ilq-receipt/1`
   payload; ILRECEIPT stores `preset`/`cad_code` on the drawing's style so later packages say which preset
   a run used. Additive receipt field; older toolkits ignore it.
5. Optional (same WP or later): ILSTYLE **Export** writes the drawing's styles to a `.json` the portal
   Presets page can upload without importing a drawing (`presets.import_styles`, staff and dealers, same
   validation). Useful for building a style library before any job.

Acceptance: build a kit+tape style in CAD, import with "save" ticked as global → the preset exists with
`tape`, `is_global` and the code → a dealer's next catalog download lists it in `styles` with `scope:
"global"` → ILSTYLE "Saved preset" uses it with no tape prompt.

### WP6 — Export the rest of the useful template data

Files: `cad_catalog.py` (4.2, 4.3, 4.4), sample/records, tests; toolkit uses below.

1. Catalog fields per §4.2–4.4 plus `features` (§4.6). Batch-load the child tables (`feed_lengths`,
   `compatible_power_supplies`) with `_children`. Guard new columns with `_present`.
2. Toolkit uses (0.10.0 or a follow-up 0.10.x):
   - **ILCATALOG "what's new"**: store the previous catalog's `generated_at` in the drawing settings;
     list templates whose `updated_on` is newer (count + first few codes). Also print kit counts:
     "N tape and neon templates, N linear templates, N kits (N configurable), N styles".
   - **ILFEED**: offer the template's `feed_lengths` labels as lead length choices (fallback: typed value,
     as today).
   - **ILPSU**: when a run's template lists `compatible_psus`, list those drivers first.
   - **Length limits**: hint warning `RUN_UNDER_MIN_LENGTH` / `RUN_OVER_MAX_LENGTH` from `min_length_in` /
     `max_length_in` (warnings; the configurator decides). Parity case required.
   - **ILOUT**: add a "Spec sheet" column from `spec_sheet_url` (URL text) to the run schedule.
3. Leave `production_interval_mm`, photometry and colorimetry out until there is a CAD use (O6).

### WP7 — CAD Catalog Readiness report (makes the data gaps visible)

Files: new Script Report `illumenate_lighting/illumenate_lighting/report/cad_catalog_readiness/`
(`.json`, `.py`, `.js`; pattern: `report/cad_import_funnel/`), a pure checker in
`system_design/cad_readiness.py`, tests `tests/portal_unit/test_cad_readiness.py`.

1. Pure `catalog_readiness(payload, data)` that walks the built catalog (staff view, all offered statuses)
   and returns rows `{doctype, template, severity, field, problem, fix}`:
   - Tape template with 0 variants (`non-tdr-sw`, `non-ucl-sw` today) → error ("no allowed tape spec with an
     active offering").
   - Variant missing `width_in` (→ `ilL-Spec-LED Tape.tape_width_mm`), `min_bend_radius_in`
     (→ `min_bend_radius_mm` or the template's side bend diameter), `cut_in` when not free-cut.
   - Linear template without `linear` cascade; without bend radius (→ `minimum_side_bend_diameter_mm`).
   - Kit template with `kit` omitted (which list is empty, and why: no profile map for finish X, no endcap
     color for finish Y, ...), no compatible tapes.
   - Profile used by a linear/kit template without width, without outline (`cross_section_json`), without
     `max_w_per_ft`.
   - Controllers flagged incomplete (count + missing fields; this is the designer's data).
   - Templates marked **Exclude from CAD catalog** (info), so an excluded template is never a surprise.
2. Report columns: Template (Dynamic Link), Family, Severity, Field, Problem, Fix; filters by family and
   severity; summary counts per family. Roles: System Manager and the CAD staff role used by
   `cad_access.is_cad_staff`.
3. Optional: show the same summary as a staff-only banner on the portal Resources page next to "Download
   CAD catalog".

Acceptance: on production the report lists the 288 variants without width, 282 without bend radius, 161
linear templates without bend radius, the 2 empty neon templates, kit gaps, and 50 profiles without
outlines. Filling them turns on TAPE_WIDER_THAN_PROFILE and BEND_RADIUS in CAD without code changes.

### WP8 — Size and load-time budget

The LISP JSON reader (`il-json.lsp`) parses character by character with `substr`; the catalog is
706 KB today and WP1/WP6 add roughly 80–150 KB.

1. Before WP1 merges, time `ILCATALOG` on the current live catalog in `accoreconsole` on a staff Windows
   machine (add a timing line to `test/il-tests.lsp` or a one-off script) and record it in this doc. Repeat
   with the new catalog. Budget (O7): under 10 s on a typical drafting PC. Between 5 and 10 s, note it here
   and keep going; over 10 s, do step 2.
2. If over budget, compact **additively**: add a top-level `lists` dictionary (`{"feed_directions/default":
   [...], "finishes/<hash>": [...]}`) and let linear templates reference it (`"finishes_ref": "..."`), with
   the full lists still emitted for old toolkits behind a server flag that is switched off once
   `min_toolkit_version` ≥ 0.10.0. Combos could also become arrays (`[pkg, env, cct, lens, [outputs]]`) under
   a new key. Only do this if the measurement asks for it.
3. Add a CI guard in `test_cad_catalog.py`: the sample catalog's size per template stays under a set
   number of bytes, so a future field doesn't double the file silently.

### WP9 — Release and docs

1. Toolkit `0.10.0` bundle committed; Resources page links it (`templates/pages/resources.py`).
2. Update `tools/cad_toolkit/README.md` (kit styles, new checks, WP6 behaviours),
   `docs/CAD_TOOLKIT_IMPLEMENTATION.md` (a 0.10.0 section), and this document's status.
3. After pilots have 0.10.0, set `ill_cad_min_versions` to `{"autocad": "0.10.0"}` (site flag read by
   `site_flags.cad_min_versions`) so ILCATALOG and ILCHECK tell older toolkits to upgrade.
4. Run the seed script (WP2) on staging, review the CSV, then production.
5. Optional: seed a starter set of **global** kit+tape and linear styles (WP5) with
   `tools/seed_imports/cad_starter_presets.py` (extend its CSV with `tape_json` and `is_global` columns).

---

## 6. Sequencing and PR breakdown

| PR | Contents | Depends on | Ships |
| --- | --- | --- | --- |
| 1 | WP0 neon IP rating (catalog option + import fill + needs_choice) | — | server only; works with 0.9.0 toolkits (they ask IP rating once the catalog lists it) |
| 2 | WP1 kit options + `exclude_from_cad` fields + WP6 catalog metadata + `features` + WP8 measurement | — | server + doctype migration; additive, old toolkits ignore new keys |
| 3 | WP2 compatible tapes doctype, validation, seed script, catalog `kit.tapes`, import warning | PR 2 | server + data |
| 4 | WP7 readiness report | PR 2 (uses the built payload) | server only; can run in parallel with PR 3 |
| 5 | WP3 toolkit 0.10.0 (kit styles, checks, profile-from-finish, kit counts, WP6 toolkit uses) + server check ports | PR 2, 3 | toolkit bundle + server checks |
| 6 | WP4 import kit choices / tape segments / preview text | PR 1, 3 | server + portal JS |
| 7 | WP5 presets with tape, global presets, "save styles from this drawing", receipt styles | PR 6 | server + portal JS + toolkit 0.10.x (ILRECEIPT) |
| 8 | WP9 release, docs, min version | all | — |

Work on a branch per PR, off `main`. Follow the repo's commit style (imperative subject, body explains why).

---

## 7. Owner decisions (settled 2026-12-01)

The owner accepted every recommended default. They are numbered O1–O8 so they don't clash with "D6" (no
prices in CAD) from the original toolkit plan.

| # | Question | Decision | Where it is built |
| --- | --- | --- | --- |
| O1 | Which templates go in the catalog? | Same as today: active templates in an offered status (dealers: Active, Active + Live; staff also Internal Only). No opt-in checkbox. | unchanged `template_filters` |
| O2 | A tape not listed as compatible with a kit | Warning in ILCHECK (`KIT_TAPE_NOT_LISTED`) and in the import. The drafter can proceed. | WP2 step 5, WP3 step 4 |
| O3 | Per-template opt-out from CAD | Add `exclude_from_cad` (Check, default 0) to the tape/neon, linear fixture and extrusion kit templates. | WP1 step 4, WP7 |
| O4 | Global vs company CAD code clash | The company's own code wins for that company's users; staff get a warning when they save the clashing global preset. | WP5 step 2 |
| O5 | Saving styles during import fails (duplicate code, preset limit) | Warn per style; the import itself succeeds. | WP5 step 3 |
| O6 | `production_interval_mm`, photometry, colorimetry in CAD | Leave them out until there is a CAD use. | §4.2, WP6 step 3 |
| O7 | Catalog load-time budget | Under 10 s on a typical drafting PC; compact (WP8 step 2) only if it is exceeded. | WP8 |
| O8 | LED Sheet templates in CAD (area-based product) | Out of scope here; a later "ILSHEET" (closed polygon → sheet count) can follow the same pattern. | §9 |

---

## 8. Commands

```bash
python3 -B -m unittest discover -s tests/portal_unit -p "test_cad_*.py"
```

```bash
python3 -B -m unittest discover -s tests/portal_unit -p "test_drawing_*.py"
```

```bash
python3 -B -m unittest discover -s tests/portal_unit -p "test_presets.py"
```

```bash
npm test --prefix tools/system_designer
```

```bash
python -m tools.cad_toolkit.package_bundle --out dist --publish
```

```bash
ruff check . && ruff format --check .
```

Real AutoCAD golden run (staff Windows machine): `tools\cad_toolkit\test\run_tests.bat "<path>\accoreconsole.exe"`;
commit `tools/cad_toolkit/test/report.txt`.

Regenerating `catalog.sample.json` after a deliberate catalog change: call `write()` in
`tests/portal_unit/test_cad_catalog.py` (it builds the sample from `catalog-records.json`). Every LISP test
reads that sample, so add kit options, compatible tapes and an IP rating to the records first.

---

## 9. Out of scope

- Pricing anything in CAD (D6 of the original toolkit plan).
- Multi-run groups of kits (the group configurator does not build kits; WP3 adds a check instead).
- Changing the `ilq/2` package schema (kit + tape styles already fit it).
- Bumping the catalog schema to `cad-catalog/2` (only if WP8 measurements force a breaking compaction).
- LED Sheet, driver and controller templates as CAD run styles.
