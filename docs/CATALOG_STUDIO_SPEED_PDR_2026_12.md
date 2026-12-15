# Catalog Studio: faster building, bulk editing and the recipe library (PDR)

Status: shipped, 2026-12-13 (S0 to S9 shipped). Follows `CATALOG_STUDIO_PDR_2026_12.md` (phases 0 to 4 shipped) and
`CATALOG_STUDIO_TABLET_PDR_2026_12.md` (shipped). Scope: Catalog Studio (`/catalog-studio`,
`tools/catalog_studio_ui`, `catalog_studio/`). It does not change DocType definitions, the
publication flow or how an Apply commits. Everything here is still a changeset that is reviewed and
applied as today.

Evidence was read from production on 2026-12-13 with GET requests only (Appendix A). Counts exclude
child-table rows unless a row says otherwise.

**Submittal mappings are legacy.** Spec submittals now come from Generate Spec and the configured
spec sheets, so the `*-Submittal-Mapping` DocTypes are no longer needed for new products (your note,
2026-12-13). Nothing in this PDR creates them. Section 5.L removes them from the recipes, the row
presets and the Explorer. They still appear in the counts below, because they show how much of the
past work was spent on them.

## 0. Summary

We build the same few things again and again, and most of what we type is repetition:

- **Five jobs make up the work.** Of the 123 imports run through the old builder (October to
  December), 54 were fixture packages, 39 extrusion kits, 25 tape or neon families, and 5 drivers or
  controllers. The single most common job, 31 imports, was **adding LED packages (SW, DW, TW, FS) to
  an existing profile**.
- **Relationship rows are the volume, and they barely vary.**
  - The 1,187 driver-eligibility rows are **2 driver lists**: Universal Dimming (5 drivers, 103
    templates) and Non-dimming (7 drivers, 95 templates). One template has a third list.
  - The 908 endcap-map rows follow **3 patterns**.
  - Mounting maps repeat one pattern per profile family.
- **Half of past builds was submittal mappings, which are now legacy.** 5,396 of the 9,601 records
  the old builder imported were submittal mappings (4,830 fixture and 566 neon). Generate Spec has
  replaced them, but five built-in starters and the minimal kit example still make 6 to 120 of them
  on every run. Two pieces of code still read them (§5.L).
- **Child tables are where the typing is.** One fixture template carries:
  - 72 allowed tape offerings;
  - 18 allowed options;
  - 15 specification rows;
  - 14 feed lengths;
  - 13 part-number steps.

  The Studio edits child tables in a plain table, with no paste, fill or copy from a sibling.
- **People still fix things one record at a time in Desk.** In the last 90 days there were:
  - 510 edits turning Items on or off;
  - 192 Item image edits;
  - 134 template activations;
  - 79 dimensions-image and 60 spec-sheet edits;
  - over 2,400 Webflow Product edits, mostly copy, images and statuses.
- **There are gaps to fill.** 94 of the 155 active fixture templates have no Webflow Product. Sibling
  templates disagree where they look like they shouldn't: for example, RA01-SW has 14 feed lengths
  and RA01-DW has none.
- **Today's recipes only rename.** They change a code, series and name. They don't ask for the CCTs,
  outputs, environments, finishes or driver list, so every recipe run is followed by manual editing.
  None of them makes a Webflow Product, and none can extend or maintain an existing family.

This PDR proposes four things:

1. **Recipes 2.** Recipes become guided forms with typed inputs, such as "which CCTs?" or "which
   driver list?". They can also extend or change existing records, not only create new ones. The
   plan comes with a library of **32 recipes** that covers the jobs above, and upgrades the 16
   existing ones to ask for their inputs (section 6).
2. **Standard sets.** Named sets of rows (the Universal Dimming driver list, the endcap pattern,
   the mounting set with its quantity rules) that are applied to many templates in one step. The
   Studio also flags templates that have drifted from their set.
3. **Bulk and quality-of-life editing:**
   - a spreadsheet editor for child tables;
   - editing one child table across many records at once;
   - compare and "make like" for siblings;
   - sorting, saved views, inserting and duplicating rows;
   - "open related" records;
   - lifecycle actions (retire or reactivate a family);
   - matching image files to records by name;
   - a command palette.
4. **Stop building submittal mappings** (§5.L): take them out of the recipes and row presets, move
   them to a Legacy group, and stop the Submittal Readiness report asking for them.

The rough result for the most common job, four LED packages for an existing profile:

| | Today | With this PDR |
|---|---|---|
| Approach | Run a recipe that makes 180 records, 120 of them submittal mappings no longer needed. Delete those, then edit the other 60 and their child tables | One recipe form (pick the profile, the packages, the driver list and the CCTs), then review: about 64 records, all needed |
| Cells typed or pasted | About 300 | About 15 |

## 1. How this was evaluated

- **Live data** (Appendix A), read with GET requests only:
  - record counts and creation dates for the 66 authorable catalog DocTypes;
  - the contents of all 373 `ilL-Catalog-Import` receipts;
  - the `Version` log of human edits on catalog DocTypes in the last 90 days;
  - the full documents of a profile family (Rainier RA01 SW/DW/TW/FS and RA02 SW);
  - grouping every template's relationship rows into distinct sets.
- **Code:**
  - `catalog_studio/recipes.py` and `builtin/` (9 starters and 7 minimal examples);
  - `generator-model.js` (row presets);
  - `Grid.jsx`, `Inspector.jsx` (`ChildTable`), `Power.jsx` (bulk set where) and `Tools.jsx`;
  - the template controllers, for the tables they calculate.
- **Studio use so far:** 2 changesets have been applied since the Studio shipped on 2026-12-12, both
  edits. The old builder's 123 imports are the best record of what gets built.

## 2. What we build: the evidence

### 2.1 Volume by DocType (production, 2026-12-13)

| DocType | Records | New in last 90 days | Notes |
|---|---:|---:|---|
| Item | 3,562 | 1,916 | 682 are configured fixtures made by the configurators, not authored |
| ilL-Spec-Submittal-Mapping | 4,830 | 4,830 | **Legacy.** 30 per fixture template, 2 distinct sets |
| ilL-Rel-Driver-Eligibility | 1,187 | 1,187 | 974 fixture rows, 213 tape or neon rows; 2 driver lists |
| ilL-Rel-Endcap-Map | 908 | 908 | 3 style × color patterns |
| ilL-Neon-Submittal-Mapping | 810 | 572 | **Legacy.** 4 sets across 34 templates |
| ilL-Rel-Leader-Cable-Map | 611 | 574 | Per tape spec × power feed type |
| ilL-Spec-LED Tape | 428 | 351 | |
| ilL-Rel-Tape Offering | 416 | 342 | Tape spec × CCT × output level |
| ilL-Spec-Accessory | 329 | 91 | Endcaps and mounting |
| ilL-Rel-Kit-Endcap-Map | 298 | 260 | |
| ilL-Fixture-Template | 293 | 163 | 130 are retired `zzz_` copies; 163 are real |
| ilL-Rel-Mounting-Accessory-Map | 160 | 158 | |
| ilL-Spec-Profile | 153 | 52 | |
| ilL-Rel-Kit-Profile-Map | 147 | 129 | |
| ilL-Rel-Profile Lens | 142 | 42 | |
| ilL-Webflow-Product | 140 | 32 | 108 Webflow Draft, 29 Published, 3 Archived |
| ilL-Rel-Kit-Lens-Map | 124 | 93 | |
| ilL-Spec-Lens | 87 | 41 | |
| ilL-Spec-Controller | 67 | 63 | |
| ilL-Extrusion-Kit-Template | 54 | 43 | |
| ilL-Tape-Neon-Template | 42 | 29 | 17 LED Neon, 13 LED Tape, 12 COB Tape |
| ilL-Rel-Kit-Mounting-Map | 43 | 29 | |
| ilL-Attribute-Series | 32 | 2 | |
| ilL-Spec-Driver | 21 | 21 | |
| ilL-Attribute-* (28 DocTypes) | 1 to 18 each | 1 to 5 each | New values are rare: 4 CCTs, 5 dimming protocols and 4 controller types in 90 days |
| ilL-Controller-Template, ilL-Driver-Template, ilL-LED-Sheet-Template | 7, 5, 2 | 3, 5, 0 | |

Item groups by size:

| Item group | Items |
|---|---:|
| Configured Fixtures (made by the configurators) | 682 |
| Endcaps | 461 |
| LED Tape | 331 |
| Profiles | 312 |
| Linear Fixtures | 189 |
| Lenses | 186 |
| COB Tape | 186 |
| Extrusion Kits | 133 |

Item codes follow a few prefixes: `ILL`, `LED`, `EC` (endcap), `CH` (profile channel), `COB`,
`OPT`, `LNS` (lens), `ACC` (accessory), `KIT` and `PS` (power supply).

### 2.2 The five jobs (123 imports through the old builder)

| Job | Imports | Typical contents |
|---|---:|---|
| **J1. LED packages for an existing profile** | 31 | 1 to 4 fixture templates; driver eligibility (about 6 per template); endcap maps (about 6); mounting maps (about 3); submittal mappings (30, now legacy) |
| **J2. Extrusion kit** | 26 + 3 with components | The kit template and its 4 kit maps (profile, lens, endcap, mounting); sometimes new profile, lens and accessory specs |
| **J3. Tape or neon family** | 10 + 7 partial | Tape specs, offerings and leader-cable maps per environment × CCT × output; the template; driver eligibility; neon submittal mappings (now legacy) |
| **J4. New profile family** (Items, specs, templates) | about 9 | Profile, lens, endcap and clip Items and specs, then J1 |
| **J5. Driver or controller** | 5 | Specs per wattage or model, and the template |

Other patterns in the receipts:

- 50 imports had no series name.
- Webflow Products appeared in only 18 imports (7 records); they are made separately, in Desk.
- No import ever **updated** a record (0 updated of 9,601): the builder couldn't. Every change to an
  existing record went through Desk.

### 2.3 Repetition inside a family

Rainier RA01, four packages compared field by field with RA02-SW:

| What | Same across the four packages | Different |
|---|---|---|
| Scalar fields | 21 set on SW; most are shared | Code, name, MSRP per ft, status, sublabel, hero, dimensions image, spec sheet, Webflow link |
| `allowed_options` | Mostly (finishes, lenses, mounting, feed, endcaps) | 18 / 15 / 17 / 17 rows: a few package-specific options |
| `allowed_tape_offerings` | — | 72 (SW), 16 (DW), 8 (TW) and 2 (FS) rows: CCT × output × environment |
| `part_no_configurator` | 13 steps in each | Step values |
| `specifications` | 15 rows in each; many are calculated (`is_calculated`) | Values |
| `compatible_power_supplies` | Copied from driver eligibility | 5 or 7, following the driver list |
| `feed_lengths` | — | 14 / 0 / 14 / 0: probably missed, not intended |
| `other_documents` | — | 1 / 0 / 0 / 0: probably missed |
| Relationship records | Endcap maps: identical pattern. Mounting: identical. (Submittal mappings: identical set, now legacy) | Driver list (Universal vs Non-dimming) |

### 2.4 What people edit by hand in Desk (Version log, last 90 days, people only)

| DocType | Edits | Most-edited fields |
|---|---:|---|
| ilL-Webflow-Product | 2,412 | sync and template status, features, short description, product name, badge, images, active |
| Item | 1,463 | **disabled (510)**, **image (192)**, item name (82), item group (39), CRM product code (32) |
| ilL-Fixture-Template | 1,438 | is_active (134), dimensions image (79), spec sheet (60), product status (32) |
| ilL-Tape-Neon-Template | 374 | spec sheet (96), submittal template (43), hero image (19) |
| ilL-Controller-Template, Kit Template, Driver Template | 379 | spec sheet, sublabel, hero image |

Some days one person changed 290 templates. Those are probably button-driven rebuilds of derived
tables: the specification and part-number tables change by tens of thousands of rows. They show the
tables the Studio should treat as **derived** (§5.J) rather than hand-edited.

### 2.5 Where builds failed (42 failed checks)

| Cause | Rows |
|---|---:|
| Cascade ("Depends on X, which failed"): one bad parent blocks its children | 248 |
| Item variant rules: "specify at least one attribute", "Attribute table is mandatory", variant UOM, duplicate variant | 36 |
| A required field missing on a product type (kit Hero Image, Webflow Sublabel) | 6 |
| Wrong product category for the template (tape spec category vs template) | 3 |
| An attribute value not valid for its attribute (Endcap Type) | 3 |

The Studio's tier-2 checks already catch most of these as you type. §5.I adds the remaining
product-type rules up front.

## 3. Findings: what slows a build down in the Studio today

| # | Finding | Evidence |
|---|---|---|
| F1 | Child tables are plain tables: no paste from Excel, fill, insert, duplicate or reorder, no "copy from another record", and no way to edit one table across many records | 72-row `allowed_tape_offerings`; `Inspector.jsx` `ChildTable` |
| F2 | Standard sets are typed per template. Nothing names "the Universal Dimming list" or "the standard endcap pattern", so nothing can apply them or notice drift | 1,187 driver rows from 2 lists; 908 endcap rows from 3 patterns |
| F3 | Recipes only rename a code, series and name. They have no inputs for CCTs, outputs, environments, finishes, packages or the driver list, so a run is followed by editing or deleting rows | `recipes.renamer`; the starters are fixed at 4 CCTs × 3 environments |
| F4 | Recipes only create. Extending a family (add a CCT, a finish, an output) or maintaining it (retire it, swap a driver, change prices) has no recipe | 0 updates in 9,601 builder rows; Desk edits in §2.4 |
| F5 | The recipe library misses common jobs: a Webflow Product for a template (94 missing), a kit from an existing fixture profile, an LED sheet starter, and new attribute values with their badges | §2.1, §2.2 |
| F6 | Siblings drift with no way to see it. Feed lengths, other documents and sublabels differ between packages of one profile | §2.3 |
| F7 | Lifecycle is per record. Retiring a family means touching the template, its Items, its Webflow Product and its maps one by one | 510 Item disabled edits, 134 is_active edits |
| F8 | Media is matched by hand, one record at a time. The manifest needs a typed table even when file names already carry the item code | 192 Item image edits; RA01 file names such as `RA01_LIT.jpg` and `Spec Dims_ILL-RA01_Hero.svg` |
| F9 | The grid has no sort, saved column views, insert or duplicate row, or "open the records these link to" | `Grid.jsx` |
| F10 | Long text (Webflow features, short description) is edited in a one-line cell or the Inspector textarea, and can't be copied between siblings | 206 edits to features and short description |
| F11 | Calculated tables (`is_calculated` specification rows, compatible power supplies from eligibility, the part-number builder) look editable, and must be rebuilt in Desk after an Apply | `ill_fixture_template.py`: `populate_part_number_builder`, `sync_environment_section` |
| F12 | Actions are spread across Tools, ⋯, the Inspector and dialogs. There is no quick way to run one by name | |
| F13 | Legacy submittal mappings are still built. Four built-in recipes (`fixture-family` and `fixture-packages`: 120 each; `tape-static-white` and `tape-tunable-white`: 25 each; `neon-static-white`: 24), the minimal kit example (6) and the **Copy mappings** row preset all make them, and the Explorer lists the four `*-Submittal-Mapping` DocTypes next to live ones | `builtin/starters.json`, `builtin/examples.json`, `generator-model.js` `copy-mappings`, `meta.py` `SUFFIXES` |

## 4. Goals and non-goals

**Goals:**

- G1. The five jobs are each one recipe form plus a review. Typing is limited to what is truly new:
  codes, names, prices and copy.
- G2. Repeated row sets are named, applied in one step, and checked for drift.
- G3. Child tables and long text are as fast to edit as the grid.
- G4. Maintenance (extend, retire, swap, reprice) is a recipe or a bulk action, not Desk work.
- G5. No new failure modes. Every recipe and bulk action produces ordinary changeset operations that
  the existing checks, review, conflict handling and Revert cover.

**Non-goals:**

- Changing DocType definitions or how calculated tables are computed.
- Webflow publishing itself (Readiness and Publication stays the only path).
- AI-written product copy. That can come later; §5.H makes copy fast to reuse, not generated.

## 5. Features

Priority: **P1** = biggest time saving, build first; **P2** = high value; **P3** = polish.

### A. Child tables (F1)

| ID | Feature | Pri |
|---|---|---|
| A1 | **Spreadsheet child-table editor.** The same keyboard, selection, paste (including from Excel), fill down, clear and undo as the main grid, using the same `grid-model`. Adds "Insert row above/below", "Duplicate row", drag to reorder (`idx`), and "Add N rows" | P1 |
| A2 | **Edit a table across records.** Select records in the grid, then **Edit table ▸ allowed_options**. Every row of that table from every selected record opens as one grid, with a pinned "Record" column. Edits go back to their own records. Add, remove and fill work across them | P1 |
| A3 | **Copy table from…** One record's table replaces or is appended to the same table on selected records. A diff shows first | P1 |
| A4 | **Pick rows from a filter** for link tables such as `allowed_tape_offerings`. Choose LED Tape spec, CCTs, outputs and environments, preview the matching offerings, and add them. This replaces typing 72 link rows | P1 |
| A5 | JSON-in-a-cell fields (`allowed_values_json`, `attribute_options_json`) open in a small structured editor (rows of code, label, value and default) instead of raw JSON | P2 |
| A6 | Child-table cells show in the main grid as a compact count with a hover or tap preview of the first rows, and **Edit** opens A1 in the Inspector | P3 |

### B. Standard sets (F2)

A **Set** is a named, saved list of rows for one relationship DocType or child table. It binds to a
target through one link field (for example "for each template"). Sets are stored as recipes of a new
kind, `Set` (see §7.1), so they are shared like recipes.

| ID | Feature | Pri |
|---|---|---|
| B1 | **Apply set to records.** Pick templates and a set (for example "Driver list: Universal Dimming 24V"); the Studio creates the rows for each template, skipping rows that already exist | P1 |
| B2 | **Save as set** from any record's rows (relationship records or a child table) | P1 |
| B3 | **Drift check.** Opening a template shows "Driver list: matches *Universal Dimming 24V*" or "differs by 2 rows (show)". **Bring in line** adds and deactivates the differences. A bulk version runs across a series | P2 |
| B4 | The first sets are seeded from production (§6.3): the most common existing set becomes the standard. Nobody has to retype them | P1 |

### C. Recipes 2 (F3, F4, F5)

| ID | Feature | Pri |
|---|---|---|
| C1 | **Inputs.** A recipe declares typed inputs: text, number, a pick from a DocType (one or many, optionally filtered), a pick of a set, a yes/no, a choice. The Recipes dialog shows them as a form with defaults read from the site (for example "CCTs: the CCTs this profile already offers") | P1 |
| C2 | **Steps.** A recipe is a list of steps run in order on the changeset: `create` (records with `{input}` patterns, expanded over input lists like Generate rows), `open` (existing records by filter), `set` (field values on opened records), `apply_set`, `copy_table`, `deactivate`. One recipe can therefore extend or maintain a family, not only create one | P1 |
| C3 | **Preview with counts** ("creates 4 templates, 24 driver-eligibility rows, 24 endcap maps; changes 3 Items"), then add to the changeset as usual. Nothing is saved to ERPNext before Review & apply | P1 |
| C4 | **Make a recipe from a family.** From an open template or Webflow Product, `graph.py` collects the family. The publisher marks which values become inputs (the code, series and CCT list are suggested), and the family is saved as a recipe | P2 |
| C5 | **Recipe after-steps.** A short checklist shown after Apply, such as "Generate Spec for each template" or "Upload the hero image", with links. It reuses Next steps | P2 |
| C6 | Recipes have a version and a "last used". The library groups them by job (New, Extend, Sets, Website, Components, Maintenance) and shows the most used first | P3 |
| C7 | Today's 16 built-in recipes stay. Each is upgraded to declare its inputs, so a run asks for the CCTs instead of always making 4 | P2 |

### D. Grid speed (F9)

| ID | Feature | Pri |
|---|---|---|
| D1 | **Sort** by any column, and **group by** a column (for example group endcap maps by template) | P1 |
| D2 | **Insert row**, **Duplicate row** (Ctrl/Cmd+Shift+D; new rows get a suggested name), **Add N rows** | P1 |
| D3 | **Open related.** For selected records, open the records that link to them or that they link to, by DocType. For example "the driver eligibility of these 4 templates" or "the Items of these specs". It uses `graph.py` edges | P1 |
| D4 | **Saved views per DocType:** column set and order, widths, sort and filter. Remembered per user, shareable as part of a recipe | P2 |
| D5 | **Pattern fill.** Type `={series} {cct}` or `=CH-{default_profile_family}-BK` into a column with rows selected; the pattern is expanded per row with the Generate rows token engine | P2 |
| D6 | **Set field across DocTypes.** "Bulk set where" today works on one DocType; extend it to a family, for example "is_active = 0 on everything in this family" (also used by LC1 in §5.F) | P2 |
| D7 | Freeze the name column and the first chosen column while scrolling sideways (the pinned column exists; make it user-choosable) | P3 |

### E. Compare and make like (F6)

| ID | Feature | Pri |
|---|---|---|
| CM1 | **Compare** 2 to 6 selected records side by side. Fields that differ are highlighted, and tables are compared by row. "Show only differences" is on by default | P1 |
| CM2 | **Make like.** From the comparison, tick fields or tables on the source record and copy them to the others. This produces ordinary update operations | P1 |
| CM3 | **Sibling hints.** When a template's table is empty but all its siblings (same profile family) have rows, the Inspector says so and offers **Copy from RA01-SW** | P2 |

### F. Lifecycle (F7)

| ID | Feature | Pri |
|---|---|---|
| LC1 | **Retire family.** One action on a template or Webflow Product deactivates it, its Items, its relationship rows and its Webflow Product. Optionally it renames them to the `zzz_` convention, which is already used on 130 templates. Impact preview shows quotes and orders that reference them, read-only | P1 |
| LC2 | **Reactivate family** (the inverse) | P2 |
| LC3 | **Status bulk set** with the DocType's own lifecycle fields (`product_status`, `is_active`, Webflow status) and their allowed transitions | P2 |

### G. Media (F8)

| ID | Feature | Pri |
|---|---|---|
| G1 | **Match by file name.** Drop a folder or ZIP; files are matched to records and fields by rules such as `<item_code>.jpg` → Item image, `<family>_LIT.*` → template hero, `Spec Dims_<template>*` → dimensions image, `*_Spec Sheet*.pdf` → spec sheet. Unmatched files are listed. The rules are editable and saved | P1 |
| G2 | **Reuse an existing file.** An Attach cell can pick from files already on the site (search by name), instead of uploading a copy | P2 |
| G3 | Image cells show thumbnails in the grid and Inspector | P3 |

### H. Website products and copy (F5, F10)

| ID | Feature | Pri |
|---|---|---|
| H1 | **Webflow Products for templates.** Pick templates without a product (the 94); the Studio creates a Draft Webflow Product for each from its template: name, slug, type, sublabel, category, attribute links and images. This is recipe W1 (§6.4) with a shortcut in Next steps | P1 |
| H2 | **Long-text editor.** Text and Text Editor fields open in a roomy editor with "Copy from…" a sibling and a character count | P2 |
| H3 | **Copy patterns.** Product name and short description can come from a pattern such as `{series} {sublabel} {package_name}`, applied to many products at once with D5 | P2 |

### I. Checks before you apply (§2.5)

| ID | Feature | Pri |
|---|---|---|
| I1 | **Product-type rules** in tier 1: required by type (kit Hero Image, Webflow Sublabel), and the template's product category must match its tape spec's | P1 |
| I2 | **Item variant guard:** a new Item marked as a variant must have its attributes and the template's UOM. This catches 36 of the failed rows (§2.5) before a check runs | P1 |
| I3 | **Cascade summary:** when one parent fails, the review lists it once, with the number of children it blocks, instead of 248 "depends on" rows | P2 |

### J. Calculated tables (F11)

| ID | Feature | Pri |
|---|---|---|
| J1 | Rows with `is_calculated` = 1, and tables filled by the template controller, are shown as **calculated**: read-only, greyed, with "rebuilt on save" | P2 |
| J2 | After Apply, Next steps offers **Rebuild part number builder** and **Refresh compatible power supplies** for the touched templates. These call the existing server functions, which the review lists as follow-ups | P2 |

### K. Small things (F12)

| ID | Feature | Pri |
|---|---|---|
| K1 | **Command palette** (Ctrl/Cmd+K, and a ⌘ button on touch): run any tool, recipe, set or action by name, and jump to any open record | P2 |
| K2 | **Recent and pinned DocTypes** at the top of the Explorer | P3 |
| K3 | **Keyboard shortcuts sheet** (`?`) | P3 |
| K4 | **Changeset title suggestions** from the recipe and inputs ("Rainier RA07: 4 LED packages") | P3 |

### L. Retire submittal mappings from the Studio (F13)

| ID | Feature | Pri |
|---|---|---|
| L1 | **Strip them from the built-in recipes.** Rebuild `starters.json` and `examples.json` without `ilL-Spec-`, `ilL-Neon-` and `ilL-Kit-Submittal-Mapping` records (`tools/catalog_recipes`). Re-run the `catalog_studio_builtin_recipes` patch. Saved user recipes that contain them get a notice and a **Remove legacy rows** button | P1 |
| L2 | **Remove the "Copy mappings from another template" preset** from Generate rows | P1 |
| L3 | **Hide them in the Explorer.** The four `*-Submittal-Mapping` DocTypes move to a collapsed **Legacy** group (still openable, for clean-up). Creating a new one asks "Submittal mappings are no longer used by Generate Spec. Create anyway?" | P1 |
| L4 | **Submittal Readiness stops asking for them.** `api/submittal_readiness.py` marks a template incomplete ("field_mappings") when it has no mapping rows. Once new templates stop getting them, every new template would show as incomplete. Drop that requirement, or make it apply only to templates that still use a fillable submittal PDF | P1 |
| L5 | **Clean-up of the existing 5,640 rows** is your call (SD8). Note that the code still has a fillable-PDF path: `spec_sheet_generator.py` calls `spec_submittal.generate_filled_submittal` and fills the template's `spec_submittal_template` PDF from these rows when either exists. If Generate Spec and the configured spec sheets have fully replaced that path, it and the `spec_submittal_template` fields can be retired together; otherwise deleting the rows changes what that path produces | — |

## 6. The recipe library

Each recipe below lists its inputs, what it makes or changes, and the evidence for it. "Template"
means the product's template DocType. Codes follow the site's conventions: `ILL-<family>-<package>`,
`CH-`, `LNS-`, `EC-`, `ACC-`, `LED-`, `COB-`, `KIT-` and `PS-`. Every recipe ends in the changeset;
nothing is written until Review & apply.

### 6.1 New products

| ID | Recipe | Inputs | Makes | Evidence | Pri |
|---|---|---|---|---|---|
| N1 | **New profile family (complete)** | Series, profile family code (RA07), mounting class ([SF], [RC], [SP]…), finishes, lens appearances, endcap styles and colors, mounting methods with qty rules, stock lengths, packages (SW / DW / TW / FS), driver list per package, CCTs, outputs and environments | Profile, lens, endcap and mounting Items and specs; profile-lens relationships; then N2 for the packages | J4; starter `fixture-family` (which is fixed and has no inputs) | P1 |
| N2 | **LED packages for an existing profile** | Profile family (pick), packages, MSRP per ft per package, driver list per package (set), CCTs × outputs × environments per package, include Webflow Products (yes/no) | Per package: the template (name `{series} {class} {package name}`, allowed options copied from the family's existing package or chosen), allowed tape offerings by filter (A4), driver eligibility (set), endcap maps (set or from allowed options), mounting maps (set); optionally W1. No submittal mappings | **J1: 31 imports, the top job**; starter `fixture-packages` | P1 |
| N3 | **Extrusion kit for an existing fixture profile** | Fixture profile family (pick), kit code, finishes, lenses, endcap styles and colors, mounting methods, stock lengths, hero image | The kit template with kit components and allowed options; the four kit maps, pointing at the existing profile, lens, endcap and mounting Items and specs; optionally W1 | J2: 26 imports, most reusing fixture components | P1 |
| N4 | **Extrusion kit with new components** | As N3 plus the new profile, lens and accessory details | N3 plus the component Items and specs | J2: 3 imports | P2 |
| N5 | **Static white tape family** | Series, tape code, product category (LED Tape or COB Tape), environments, CCTs, outputs (lm/ft with W/ft and max run), leader cable, driver list, feed lengths | Tape spec, offering and leader-cable map per environment × CCT × output, the template, driver eligibility; optionally W1 | J3; starter `tape-static-white` (fixed at 4 CCTs × 3 environments) | P1 |
| N6 | **Tunable white tape family** | As N5, with CCT range and channel count | As N5 with the multichannel driver set | starter `tape-tunable-white` | P2 |
| N7 | **Static white neon family** | Series, neon code, IP ratings, feed directions, finishes, CCTs, outputs, driver list | As N5 for neon: specs, offerings, leader cables, the template with IP, feed and finish options | J3; starter `neon-static-white` | P1 |
| N8 | **Dim-to-warm, RGB or tunable neon** | As N7 with the color type | As N7 | 17 neon templates exist across several color types | P3 |
| N9 | **Power supply family** | Series, input type (Universal Dimming, Non-dimming…), wattages, output voltage, IP, dimming protocols, certifications | One Item and driver spec per wattage, the driver template with wattage variants; optionally add the new drivers to a driver-list set (S3, S4) | J5; starter `driver-family` | P2 |
| N10 | **Controller** (DMX decoder, in-wall, Bluetooth Mesh) | Model code, controller type, channels or zones, protocols, ports, finish | Item, controller spec, controller template variant | J5; the 2 controller starters; 4 new controller types in 90 days | P2 |
| N11 | **LED sheet** | Series, sheet code, sizes, CCTs, PCB finish and mounting, driver list | Items, LED-sheet spec, template, driver eligibility, Webflow Product | No starter today, only a minimal example | P3 |

### 6.2 Extend an existing family

| ID | Recipe | Inputs | Makes or changes | Pri |
|---|---|---|---|---|
| E1 | **Add a CCT** to a tape or neon family | Family (pick), new CCTs | New specs, offerings and leader-cable maps for each environment × output at the new CCT; adds the CCT to allowed options and part-number steps on the templates that use them | P1 |
| E2 | **Add an output level** | Family, outputs (lm/ft, W/ft, max run) | Offerings per spec × CCT; output and delivered-lumens rows on fixture templates that use the tape | P1 |
| E3 | **Add an environment rating** (for example Wet) | Family, rating | Specs and offerings per CCT × output for the new rating; allowed options | P2 |
| E4 | **Add a finish** to a profile family | Profile family, finish, color code | Profile Item and spec (`CH-<family>-<code>`); allowed options on every package; kit profile map; the finish's endcap colors | P1 |
| E5 | **Add a lens appearance** | Profile family, lens appearance | Lens Item and spec; profile-lens relationship; allowed options and part-number step values; kit lens map | P2 |
| E6 | **Add a mounting method** | Profile family, method, quantity rule | Accessory Item and spec; mounting maps on every package; kit mounting map | P2 |
| E7 | **Add an endcap color or style** | Profile family, color and/or style | Endcap Items and specs; endcap maps on every package; kit endcap maps | P2 |
| E8 | **Add a profile to a series** (for example RA07 next to RA01–RA06) | Series, new family code, mounting class, "like" family (pick) | N1's components, with everything not typed copied from the "like" family (CM2 of §5), then N2 | P1 |
| E9 | **Add a package to a profile** (for example FS where only SW and TW exist) | Profile family, package | N2 for one package, with options copied from the family's closest package | P1 |

### 6.3 Standard sets (seeded from production)

S1, S2 and S9–S12 were the fixture and neon submittal-mapping sets. They are dropped because
submittal mappings are legacy (§5.L); the remaining numbers are kept so references stay stable.

| ID | Set | Rows | Seeded from | Used on |
|---|---|---:|---|---|
| S3 | Driver list: **Universal Dimming 24V** | 5 (PS-UNIV-24V 30W, 60W, 100W, 100W/2, 100W/3; IP66) | 103 templates | Dimmable packages |
| S4 | Driver list: **Non-dimming 24V** | 7 (PS-NON-24V 30W to 300W) | 95 templates | Non-dimming packages |
| S5 | Endcap pattern: **Feed Through + Solid × BK / GR / WH** | 6 | 146 templates | Fixture packages (with the family's item codes filled from a pattern) |
| S6, S7 | Endcap patterns 2 and 3 | — | 12 and 4 templates | |
| S8 | Mounting: **Magnet / Clip / Suspension** with qty rules (per 333.33 mm, per 500 mm, min 2, round up) | 3 | The RA family | Fixture packages |
| S13 | Certifications by environment (24V DC, Dry, Damp, Wet badges) | 3–4 | Templates' `certifications` | Every template |
| S14 | Feed lengths: **Standard** (2 ft, 5 ft, 10 ft …) | 14 | RA01-SW | Templates whose siblings have them (§2.3) |
| S15 | Allowed options per mounting class ([SF], [RC] …) | 15–18 | The most common set per class | N2, E9 |

### 6.4 Website

| ID | Recipe | Inputs | Makes or changes | Pri |
|---|---|---|---|---|
| W1 | **Webflow Product for templates** | Templates (pick, defaults to active templates without one), category, badge | A Draft product per template: name and slug from the template, type, sublabel, attribute links, featured and series images from the template's media, target brand, sync target. Nothing is published | P1 |
| W2 | **Website copy for a series** | Series, features list, short-description pattern | Features and short description on every product of the series, from one entry, with per-product overrides | P2 |
| W3 | **Move products to a category or badge** | Products, category, badge | Updates | P3 |

### 6.5 Components and attributes

| ID | Recipe | Inputs | Makes | Pri |
|---|---|---|---|---|
| CP1 | **New CCT / output level / certification value** | Value, code, label, badge image (certifications) | The attribute record; optionally E1 or E2 straight after | P2 |
| CP2 | **New accessory** (joiner, connector, clip) | Item code, type, profile family, quantity rule | Item, accessory spec, optional mounting map | P2 |
| CP3 | **New series** | Series name, code, category | The series attribute, ready for N1, N5 or N7 | P3 |

### 6.6 Maintenance

| ID | Recipe | Inputs | Changes | Pri |
|---|---|---|---|---|
| M1 | **Retire a family** | Template or product (pick), rename to `zzz_` (yes/no) | Deactivates the template, Items, relationship rows and Webflow Product (§5 LC1) | P1 |
| M2 | **Swap a driver** | Old driver, new driver, scope (all, series, set) | Replaces driver-eligibility rows and updates the driver-list sets | P1 |
| M3 | **Reprice a series** | Series, percent or new MSRP per ft per package | Updates `price_per_ft_msrp` (and Item Prices if chosen) | P2 |
| M4 | **Fill missing feed lengths / documents from siblings** | Series or family | CM2 (make like) for empty tables only | P2 |
| M5 | **Bring sets in line** | Series, sets | B3 across many templates | P2 |
| M6 | **Turn Items on or off by filter** | Item group, code pattern, on or off | Updates `disabled`; replaces the 510 Desk edits | P1 |

**32 recipes in total**: 11 new-product, 9 extend, 3 website, 3 component and 6 maintenance. The
16 built-in recipes are also upgraded to ask for their inputs (C7) and lose their submittal
mappings (L1). There are 9 standard sets besides (S3–S8, S13–S15).

### 6.7 What the top recipe looks like (N2, recipe format 3)

```yaml
schema_version: 3
kind: Records
label: LED packages for an existing profile
job: Extend
inputs:
  family:   {type: pick, doctype: ilL-Spec-Profile, field: family, label: Profile family}
  packages: {type: choice, many: true, options: [SW, DW, TW, FS], default: [SW, DW, TW, FS]}
  drivers:  {type: set, doctype: ilL-Rel-Driver-Eligibility, default: Universal Dimming 24V}
  ccts:     {type: pick, doctype: ilL-Attribute-CCT, many: true, default: from_family}
  outputs:  {type: pick, doctype: ilL-Attribute-Output Level, many: true, default: from_family}
  msrp:     {type: number, per: packages, label: MSRP per ft}
  website:  {type: yes_no, default: true, label: Also make Draft Webflow Products}
steps:
  - create:
      doctype: ilL-Fixture-Template
      for_each: packages
      values:
        template_code: ILL-{family}-{package}
        template_name: "{family.series} {family.class} {package.label}"
        default_profile_family: "{family}"
        price_per_ft_msrp: "{msrp[package]}"
        product_status: Draft
      copy_tables_from: {closest_sibling: true, tables: [allowed_options, feed_lengths, certifications]}
      pick_rows: {table: allowed_tape_offerings, doctype: ilL-Rel-Tape Offering,
                  where: {cct: "{ccts}", output_level: "{outputs}", package: "{package}"}}
  - apply_set: {set: "{drivers}", to: created.ilL-Fixture-Template}
  - apply_set: {set: Endcap pattern - Feed Through + Solid, to: created.ilL-Fixture-Template}
  - apply_set: {set: Mounting - Magnet / Clip / Suspension, to: created.ilL-Fixture-Template}
  - recipe: {id: W1, when: website, templates: created.ilL-Fixture-Template}
after: [Generate Spec, Rebuild part number builder, Upload hero and dimensions images]
```

## 7. Technical design

### 7.1 Recipes

- **Format 3** (above) adds `inputs`, `steps` and `after` to today's `Records` body. A recipe with
  no `steps` runs exactly as today: rename only. So the 16 built-ins and every saved recipe keep
  working.
- New `kind` values on `ilL-Catalog-Recipe`: `Set` and `Steps`. The `body` field holds the JSON,
  as today, so the DocType needs only two new Select options. That is a Migrate, but no new fields.
- **Where steps run:** in the browser, like Generate rows today:
  - `generator-model.js` already expands `{token}` patterns over axes;
  - steps that read the site (`open`, `pick_rows`, `from_family` defaults) use the existing
    `api.family`, list and lookup endpoints;
  - the server only adds `api.recipe_inputs(recipe)`, which reads defaults such as "the CCTs this
    family already offers" in one call.
- Steps produce ordinary operations (`create`, `update`, `deactivate`), so tier-1 and tier-2 checks,
  review, conflicts and Revert need no change.

### 7.2 Child tables

- `ChildTable` becomes a thin wrapper around the grid's cell, selection and paste model. It reuses
  `grid-model.js` and the memoized row component, so long tables keep typing fast.
- "Edit a table across records" (A2) is a grid whose rows are `{record, childIndex}` pairs. An edit
  maps back to `setValue(record, "<table>[i].<field>")`, the path format the checks already use.
- `pick_rows` (A4) is a filtered link search that returns names, so the 72-row case is one request.

### 7.3 Sets and drift

- A set's rows omit the binding field (for example `fixture_template`). Applying it adds the
  binding.
- Drift compares a record's rows with the set on the set's key fields (for example `pdf_field_name`,
  `source_doctype` and `source_field`), ignoring `name`, `idx` and audit fields.
- Seeding (B4) is a one-off server function. It groups production rows exactly as Appendix A did,
  and saves the top groups as built-in sets for a person to name.

### 7.4 Compare, open related, lifecycle

- **Compare** is client-only, over records already in the workspace (opened on demand).
- **Open related** uses `graph.py` edges, which already know every link between catalog DocTypes.
- **Retire family** is `graph.family` plus `deactivate` operations, with an optional `rename`
  (phase 3) to `zzz_`.

### 7.5 Media matching

`media.py` gains rules: a list of `{pattern, doctype, field, key}`, where `key` names the record
from the match (for example `<item_code>`). The manifest is filled from them. The existing upload,
stage and attach-on-Apply flow is unchanged.

### 7.6 Budget

The Studio bundle is 369.8 KB of 380 KB. The child-table grid reuses existing code. The structured
JSON editor, compare view and command palette are estimated at 25–35 KB together. Load the
dialog-sized pieces (Recipes 2 form, Compare, media rules, command palette) as separate chunks on
first use, and keep the main bundle under 380 KB (decision SD5).

## 8. Work packages

| WP | Contents | Size | Depends on |
|---|---|---|---|
| **S0. Retire submittal mappings** ✅ | L1, L2, L3, L4 | S | — |
| **S1. Child tables** ✅ | A1, A2, A3, A4; D2 (insert, duplicate, add N rows). Shipped: the build is now ES modules, so dialogs load on first use (SD5) | L | — |
| **S2. Standard sets** ✅ | B1, B2, B4 (seed S3–S8 and S13–S15), the `Set` kind. Shipped: `catalog_studio/sets.py`, patch `catalog_studio_seed_sets` (needs Migrate) | M | S1 for table sets |
| **S3. Recipes 2 engine** ✅ | C1, C2, C3; format 3; `api.recipe_inputs`. Shipped: kind `Steps`, `steps-model.js` (runs in the browser), `catalog_studio/steps.py` (validation, site defaults) | L | S2 for `apply_set` |
| **S4. Recipe library, wave 1 (P1)** ✅ | N1, N2, N3, N5, N7, E1, E2, E4, E8, E9, W1, M1, M2, M6 (14 recipes); C7 upgrades. Shipped: `tools/catalog_recipes/library/*.yaml`, built into `builtin/library.json` and loaded by the `catalog_studio_builtin_recipes` patch rerun (needs Migrate); format reference in `docs/CATALOG_STUDIO_RECIPES_FORMAT_3.md`. Each recipe's example runs in `tests/library.test.js` with zero tier-1 findings. The engine gained `find`, `add_rows`, `copy` + `replace`, `tables_from`, loops over earlier records, `|slug`, `unless`, and skips records already on the site. Differences from section 6: MSRP is one value for all packages (N2); W1's steps are inlined in N2 and N3 rather than called; M1 does not rename (Tools → Rename does, SD3); M2 leaves the driver-list sets to the publisher; C7 points each fixed starter to the recipe that asks for its values, and input declarations for the driver and controller starters move to S8 | L | S3 |
| **S5. Grid and compare** ✅ | D1, D3, CM1, CM2, CM3. Shipped: sort (↕ on each heading) and **Group by** in the grid; **Rows ▾ → Compare n rows…** with make like; **Rows ▾ → Open related…** backed by the new `api.related` (Links, child-table Links and Dynamic Links, 500 a DocType) and outbound links read from the loaded values; sibling hints in the Inspector for fixture templates of one `default_profile_family`. Pure logic in `compare-model.js` (`tests/compare.test.js`); the dialogs load on first use. Differences from section 5: D3 reads links from the live schema rather than `graph.py`'s edges, which follow only family ownership; the sort ranks rows when chosen, so a row being edited does not move | M | — |
| **S6. Checks and lifecycle** ✅ | I1, I2, I3, LC1 (retire), LC3. Shipped: tier-1 product-type rules in `type-rules.js` (a tape or neon template's specs must be of its category; kit Hero Image and website Sublabel as warnings, since both are optional in today's schema), the Item variant guard (item_rules.py's rules and words, against the workspace), the cascade summary in the review and the run results, **Retire family…** on templates and Webflow Products (template → Discontinued; linked rows and products deactivated; Items by code; zzz_ rename for System Managers; open quotations, sales orders and configured fixtures listed read-only by the new `api.retire_impact`) and **Rows ▾ → Change status…** (Product Status, Webflow Status, Active, with Active + Live needing a linked product and Archived moves left to the product form's approval). N2 and N3 gained a Sublabel input. Differences from section 5: retire finds the family through the records that link to the template (`api.related`), not `graph.py`, which also follows shared records | M | — |
| **S7. Media and copy** ✅ | G1, G2, H2, H3. Shipped: **Tools ▾ → Match files to records…** (files, a folder or ZIPs read in the browser; editable rules saved per browser in `match-model.js`; one upload per file, filling every field it matched; fields already set are skipped unless replace is ticked), ⌕ on Attach fields to reuse a public file found by the new `api.files`, ⤢ on text fields for the long-text editor with Copy from a sibling, and **Rows ▾ → Fill a column from a pattern…** (`fill-model.js`, the Generate rows token engine with `{name}`, `{family}` and links followed). Differences from section 5: the ZIP is read in the browser, not by the media manifest; file rules match the records open in the workspace, not the whole catalog | M | — |
| **S8. Recipe library, wave 2 (P2/P3)** ✅ | N4, N6, N8–N11, E3, E5–E7, W2, W3, CP1–CP3, M3–M5; C4, C5, C6; B3 drift. Shipped: 18 more recipes (32 in all), each example run in `tests/library.test.js` with zero tier-1 errors; the engine gained pipe arguments (`{x\|percent:by}`, `{x\|times:0.01}`), `{x\|fill}` for an input typed as a pattern, many-valued text and number inputs (one per line), `apply_set` `exact` and `copy_table` `mode: fill_empty`; every fixed starter now names the recipe that replaces it (C7). B3: the Inspector shows, for each kind of rows its sets fill, the closest set and "matches" or "n missing, n extra", with **Bring in line**; Apply a set has the same option for a whole series. C4: **Save family as a recipe…** on templates and Webflow Products (`api.save_recipe` with `family`, built on Clone family's planner: the records named with the family code are saved, shared ones stay links). C5: each recipe's after-steps show as a checklist in Next steps after Apply. C6 and SD6: recipes carry `version`, `use_count` and `last_used`; changesets keep `usage_json` (recipes and sets by name, bulk edits, cells typed) and applying one stamps its recipes; the library groups by job, most used first. Needs Migrate (new fields, the built-in recipes rerun). Differences from section 6: M5 is a recipe over chosen templates rather than a separate bulk screen; C4 saves a Records recipe (code and series renamed on each run), not a Steps recipe with marked inputs | L | S4 |
| **S9. Polish** ✅ | A5, A6, D4–D7, J1, J2, K1–K4, G3. Shipped: **Commands** (Ctrl/Cmd+K: actions, recipes, sets, DocTypes and open records; `palette-model.js`), pinned and recent DocTypes in the Explorer, the **?** shortcuts sheet, suggested changeset titles from a recipe's inputs (K4); **Views ▾** (columns shown, frozen column, sort, group, row filter per DocType, kept in the browser's layout prefs; `views-model.js`), any column as the frozen one, `={pattern}` + Enter in a cell opening the pattern fill for that column, **Set a field across DocTypes…**; **☰** on `_json` list cells editing them as rows (`cells-model.js`), table cells previewing their first rows on hover, image thumbnails in the grid, calculated rows (`is_calculated`) and controller-filled tables (`compatible_power_supplies`) read-only and greyed; and the new `api.follow_up` (catalog access, write permission on each template, at most 50, one savepoint each) behind **Refresh compatible power supplies and specs** and **Rebuild part number builder** in Next steps. Differences from section 5: views are kept per browser, not per user, and are not shared in recipes; they keep the schema's column order (no drag to reorder) and no column widths, since the grid has no resizing | M | — |

Suggested order: **S0** first (small, and it stops new legacy rows today), then **S1 → S2 → S3 → S4**, the path to "the top job is one form". S5 and S6 can run
alongside S1–S3. Then S7, S8 and S9. Each WP ships on its own. S0 (the patch re-run), S2 and S3 need a
Migrate (the recipe kinds and the seeded sets); the rest are Pull only.

Acceptance for each WP adds browser flows to `tests/studio-browser.mjs` and model tests, as before.
For S4, each recipe runs against the mock with its defaults and must pass tier-1 checks with zero
findings.

## 9. Success measures

| Measure | Today | Target |
|---|---|---|
| Cells typed or pasted for J1 (4 packages) | About 300 | 15 or fewer |
| Time for J1, from start to Review & apply | Not measured; estimate 45–60 min | Under 10 min |
| Relationship rows made per fixture template | About 45 (30 of them legacy submittal mappings) | About 15, all from sets, none typed |
| Failed Dry runs from Item variant and required-by-type rules | 42 of 246 checks (old builder) | Under 5% |
| Active templates without a Webflow Product | 94 | 0 (all Draft or better) |
| Desk edits to Item `disabled` per 90 days | 510 | Mostly through M6 and M1 |

The Studio can record per changeset how many operations came from recipes, sets and bulk actions
versus single-cell typing. That would measure this without guessing (decision SD6).

## 10. Decisions for you

| # | Question | Options | Recommendation |
|---|---|---|---|
| SD1 | Where recipe steps run | (a) in the browser, reusing the generator · (b) on the server | **(a)**: the generator, lookups and checks are already there; the server only supplies defaults |
| SD2 | Which sets become the standard | (a) seed from the most common production set and let you rename · (b) you define them first | **(a)**: 103 and 95 templates already agree on the two driver lists, and 146 of 162 on the endcap pattern; you review the names |
| SD3 | Retire family naming | (a) deactivate only · (b) deactivate and rename to `zzz_` as done on 130 templates | **(a)** by default with (b) as a tick-box: renames touch links and are slower |
| SD4 | Webflow Products from W1 | (a) Draft products, never published · (b) also queue for publishing | **(a)**: publishing stays in Readiness and Publication (non-goal) |
| SD5 | Bundle budget | (a) keep 380 KB and lazy-load dialogs · (b) raise to 420 KB | **(a)**: the iPad loads the main bundle on every visit; dialogs can wait |
| SD6 | Measure usage | (a) store per-changeset counts (recipe, set, bulk, typed) on the changeset · (b) don't | **(a)**: a JSON field on the changeset, no personal tracking beyond what the changeset already records |
| SD7 | First wave of recipes | (a) the 14 P1 recipes in S4 · (b) only N2, N3 and W1 first | **(a)** if you build families and maintenance in the same month; **(b)** if fixture packages dominate. The data says N2 alone is a quarter of all builds |
| SD8 | The 5,640 existing submittal-mapping rows and the fillable-PDF path that reads them | (a) leave both; hide the rows under Legacy · (b) retire the fillable-PDF path (`generate_filled_submittal`, `spec_submittal_template`), then export the rows to YAML and delete them · (c) delete the rows only | **(a)** now. **(b)** as its own small project once you confirm no spec submittal is still made from a fillable PDF. Not (c): it would silently change that path's output |

## 11. Risks

- **Recipes that guess wrong.** Defaults such as "the CCTs this family already offers" may not be
  what a new package needs. Mitigation: every default is shown in the form, the preview lists every
  record, and nothing is written before review.
- **Sets hide real differences.** Mitigation: drift shows the difference before **Bring in line**,
  and that action is never automatic.
- **Calculated tables edited by mistake.** J1 makes them read-only. Until it ships, recipes don't
  write calculated rows.
- **Large changesets.** N1 can make 250+ records. The background Apply (phase 3) already handles over
  150. The child-table grid must keep the row memoization from `47ac1e8`; the typing probe is re-run
  for S1.
- **Production-seeded sets include mistakes.** Seeding picks the majority set, and B4 asks a person
  to name and confirm each set before it is shared.

## Appendix A: evidence (read-only GETs, production, 2026-12-13)

- `frappe.client.get_count` for each of the 66 authorable catalog DocTypes: total, created after
  2025-12-13, created after 2026-09-14, modified after 2026-09-14.
- `ilL-Catalog-Import` (373 receipts):
  - mode and status counts;
  - for the 123 `Import` receipts, the DocType counts inside `catalog_json` and the DocType
    combinations per import;
  - for the 42 failed checks, the messages in `results_json`, grouped.
- `Version` where `ref_doctype` is a catalog DocType and `creation` is after 2026-09-14: 6,299
  versions, 6,250 by people. Counted by changed field and by child-table rows added, removed or
  changed. Same-day, same-person bursts were measured by distinct documents.
- `ilL-Spec-Submittal-Mapping`, `ilL-Rel-Driver-Eligibility`, `ilL-Rel-Endcap-Map` and
  `ilL-Neon-Submittal-Mapping`: all rows, grouped by template, and each template's rows reduced to a
  sorted tuple of key fields. The distinct tuples are the sets.
- Full documents of `ILL-RA01-SW`, `-DW`, `-TW`, `-FS` and `ILL-RA02-SW`, compared field by field
  and table by table.
- `ilL-Webflow-Product` by `product_type` and `webflow_status`, and active fixture templates (not
  `zzz_`) with no product linking to them.
