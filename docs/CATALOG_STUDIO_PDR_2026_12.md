# Catalog Studio: PDR and Implementation Plan

2026-12-12 · branch `claude/kind-albattani-s7u4uq` · status: **approved 2026-12-12 (D1–D10 as recommended); Phases 0 and 1 built, see sections 0 and 0.1**
Tablet and iPad layout: `CATALOG_STUDIO_TABLET_PDR_2026_12.md` (implemented 2026-12-13).

Audience: Kevin, for the decisions in section 11. After that, the engineer or coding agent who builds it.
Claims about the code were read at HEAD `aae64b4`. File paths are relative to the repository root.
`api/`, `doctype/` and `catalog_authoring/` mean `illumenate_lighting/illumenate_lighting/api/` and so on.
Live data was read with GET requests only, from production (`illumenatelighting.v.frappe.cloud`) on
2026-12-12. Nothing was written to any site and no tests were run for this investigation.

"Catalog Studio" is the approved name (D1).

---

## 0. Status: Phase 0 as built (2026-12-12)

Phase 0 (WP 0.1–0.5) is on branch `claude/kind-albattani-s7u4uq`. It is backend only: nothing is
visible to users yet and the old builder is untouched. Deploying it is a **Migrate** (new DocType,
changed `ilL-Catalog-Import` JSON, `hooks.py`, a `patches.txt` rerun of the permissions patch).

| WP | What exists | Where |
|---|---|---|
| 0.1 | Static audit of the save paths (below). Not yet run on a bench | this section |
| 0.2 | Live schema from `frappe.get_meta`: custom fields, property setters, permlevel write access folded into `read_only` / `no_write_access`, dynamic defaults dropped | `catalog_studio/meta.py` |
| 0.3 | Operation model (`create` / `update` / `deactivate`), validation, dependency order, merge and conflicts; ERPNext Item variant rules run before any save | `catalog_studio/ops.py`, `catalog_studio/item_rules.py` |
| 0.4 | `ilL-Catalog-Changeset` (owner-private, shareable, revisioned) and the engine: Validate / Dry Run / Apply in one transaction | `doctype/ill_catalog_changeset/`, `catalog_studio/engine.py` |
| 0.5 | Endpoints: `doctypes`, `schema`, `search`, `omnisearch`, `load`, `changesets`, `changeset`, `create_changeset`, `save_changeset`, `discard_changeset`, `run`, `history` | `catalog_studio/api.py` |

**Tests.** 45 pure tests (`tests/portal_unit/test_catalog_studio_ops.py`, `test_catalog_studio_engine.py`)
pass, and they reproduce every Item error class from 2.2 as a finding before any insert. The bench suite
`catalog_studio/test_catalog_studio.py` (apply with receipt, re-run refused, Validate and Dry Run save
nothing, update before-images, conflict then stale-safe retry, owner privacy, discard) is in both CI
bench lists but has **not been run locally**: this container has no Frappe site.

**WP 0.1 findings (code read, not executed).** Saves on authorable DocTypes do only database work:
the template ↔ product mirror save, `refresh_templates`, nested savepoints and Error Log rows. They also
clear Redis caches (facts, system design, option cache), which is harmless if the transaction rolls back.
Webflow pushes are queued as `ilL-Webflow-Auto-Push` rows and sent by the minute tick, so they roll back
too. No save path makes an HTTP call or an immediate enqueue. `template_listing` commits only in
maintenance functions. Conclusion: updates are safe inside one transaction. Child rows are updated in
place by `name` (`engine._set_rows`), so the `doc.set(table, rows)` question is avoided rather than
answered. Still open: a timed `get_meta` run over all authorable DocTypes on a bench.

**Deviations from this PDR.**

1. Engineering checks (`authoring_contract.record_issues`) are **warnings**, not errors. Their own
   docstring says findings block channel approval, not editing, and treating them as errors blocked a
   bare `ilL-Spec-Driver` create.
2. No Studio meta cache: Frappe's own meta cache already clears on DocType, Custom Field and Property
   Setter changes. Only the DocType counts are cached (60 s).
3. Receipt modes are `Dry Run` and `Apply`, and the new receipt status is `Applied`. A third mode,
   `Validate`, runs the checks without saving or writing a receipt; the editor will call it on change.
4. Changeset statuses are Draft, Applied, Failed and Reverted. `Applying` waits for background apply
   (D10, phase 2); until then a site lock (`GET_LOCK`) stops two Applies at once.
5. `family` (open a template with its whole family) moves to WP 2.2 with the graph module.
6. Saves use a `revision` counter, not `modified`, to detect a stale editor. A stale save returns
   `{"stale": true}` instead of overwriting.

Phase 0 was deployed to production on 2026-12-12.

## 0.1 Status: Phase 1 as built (2026-12-12)

Phase 1 (WP 1.1–1.4) is the Studio itself, at `/catalog-studio`, for the same people as the builder
(ilL Catalog Publisher and System Manager, D5). Deploying it is a normal deploy: `hooks.py` gains a
route and the Desk bundle gains one script, so the site needs its assets built and a restart. There is
no schema change, so no migrate step is needed beyond what a deploy runs anyway.

| WP | What exists | Where |
|---|---|---|
| 1.1 | Page and staff guard (`?embed=1` for Command Center), explorer with record counts, omnibox (Ctrl+K), a tab per DocType, changes bar, autosave 2 s after the last edit (was 0.8 s; lengthened 2026-12-13 because the save interrupted typing), undo/redo (Ctrl+Z / Ctrl+Y), My changesets with recent runs and receipts | `templates/pages/catalog_studio.*`, `tools/catalog_studio_ui/src/App.jsx`, `Explorer.jsx` |
| 1.2 | Grid with New / Modified / Existing / Deactivating rows, changed cells tinted with "Was:", cell and record revert, paste from Excel (extra rows become new records), fill down, "Set field…" over ticked rows, column filter. Inspector with every field, child tables, Links to and Used by | `Grid.jsx`, `Inspector.jsx`, `FieldInput.jsx`, `changeset-model.js` |
| 1.3 | Tier 1 checks in the browser on every edit (required, numbers, options, length, duplicate names). Tier 2: the server's Validate runs 1.5 s after each save and its findings land on the cells. Review with before → after per record, Dry run, Apply, results with the receipt, conflict choice per field ("Use ERPNext's value" / "Keep mine") | `checks.js`, `findings-model.js`, `diff-model.js`, `Review.jsx` |
| 1.4 | "Edit in Catalog Studio" on the form of any authorable record, and in the list's Actions menu for up to 100 ticked records | `public/js/desk/catalog_studio_links.js` |

**Tests.** 17 model tests (`npm test`) and a browser run over the built bundle against an in-memory
ERPNext (`npm run test:browser`), covering:

- open records, bulk-set a field, paste from Excel and validate;
- create a bare `ilL-Spec-Driver` (flow B);
- reopen the changeset in a second browser;
- a conflict, resolved with "Keep mine";
- Used by;
- add a missing Item straight from a link error;
- apply 6 changes, keep working and open the applied changeset read-only.

There are also 4 jsdom tests for the Desk links, 6 page tests (guard, embed, render, route, bundle
size), plus `references` tests. CI checks that the committed bundle matches its source and runs the
browser flows. **Not yet tried against a live Desk or site:** the form button, the list action and the
acceptance runs on staging.

**Deviations from this PDR.**

1. The grid is new, not a port of `RecordGrid`. It reuses the builder's grid helpers (TSV paste,
   number parsing, ranges) but follows the changeset model, where a row is a record that is new,
   changed or unchanged.
2. A new endpoint, `references(doctype, name)`, feeds Used by. It counts Link fields that point at the
   record, including fields in child tables, up to 50 per DocType.
3. A missing-link error ("Could not find Item: X") carries an "+ Add Item X" button that adds the
   record to the same changeset, so one Apply creates both.
4. The Desk entry points ship in the Desk bundle (on form refresh and on route change) rather than as
   one `doctype_js` per DocType. That means one file and it covers custom DocTypes as they are added.
5. A changeset opened after it was applied is read-only. Editing from it starts a new changeset, with
   the same records reloaded from ERPNext.

**Next: Phase 2:** recipes, family graph and clone, grid power, media, next steps, YAML import and
Command Center embedding.

## 0.2 Status: Phase 2 as built (2026-12-12)

Phase 2 (WP 2.1–2.7) brings the Studio level with the Catalog Builder. **Deploying it needs a
Migrate**, because of:

- the new `ilL-Catalog-Recipe` DocType;
- a new `media_json` field on `ilL-Catalog-Changeset`;
- a re-run of the publisher permission patch, which now covers recipes;
- the patch `catalog_studio_builtin_recipes`, which loads the builder's starter library and minimal
  examples as built-in recipes.

The Studio bundle is 330 KB (budget 350 KB). The Command Center gateway Server Script is synced from
`ss/cc_gateway.py` as usual.

| WP | What exists | Where |
|---|---|---|
| 2.1 | `ilL-Catalog-Recipe` (Records or Rows). Built-in recipes are read-only and visible to every publisher. Your own are private until you share them, as with changesets (D8). **Recipes** dialog: pick a recipe, enter the new code, series and product name, preview the renamed records, name existing records for placeholders the site lacks, then add them. "Save this changeset as a recipe" stores the changeset's new records. | `catalog_studio/recipes.py`, `doctype/ill_catalog_recipe`, `api.recipe_*`, `Tools.jsx` |
| 2.2 | Family discovery on the server (`graph.py`). For an existing template or Webflow Product, the inspector shows **Open family** (opens every record of the family as editable) and **Clone family…**. Clone takes rename rules, match case and "also rename text"; a plan table lets you choose copy or link per record; the copies are added as new records. | `catalog_studio/graph.py`, `api.family`, `api.clone_plan` |
| 2.3 | **Generate rows** (axes × patterns, presets from the templates in the changeset, saved as Rows recipes; records the patterns read are loaded from ERPNext as needed). **Find & replace** over names of new records, or over every text field; renamed records keep their links, including records named from those links. Excel paste was in phase 1. | `generator-model.js`, `rename-model.js`, `Tools.jsx` |
| 2.4 | Attach and Attach Image fields upload in place. Files are staged as private Files on the changeset and made public on Apply, in the same transaction. **Product images**: the media manifest as a table (paste from a spreadsheet, upload files or a ZIP). Rows are saved with the changeset, checked by every Validate, and attached on Apply after the records. | `catalog_studio/media.py`, `engine.py`, `api.upload`, `media-model.js` |
| 2.5 | The review lists the website products the changeset touches, flagging published ones (R23). After Apply, **Next steps** links each template (Generate Spec, Readiness and Publication) and each product (portal preview, Desk). Run results show media rows. | `api.impact`, `Review.jsx` |
| 2.6 | **Export / import a file**: download the changeset as YAML, and import a Studio file or a Catalog Builder catalog (YAML or JSON) as a new changeset. A one-time **Import my browser drafts** offer brings the old builder's drafts in as a changeset, its saved starters as recipes and its row recipes as Rows recipes. | `file-model.js`, `Tools.jsx` |
| 2.7 | The Command Center's Catalog tab embeds `/catalog-studio?embed=1`: `applied` messages show a toast with the receipt, and Workbench wording says Catalog Studio. Recipes are listed read-only in the Workbench. | `command_center/page/src/55-catalog.js`, `70-workbench.js`, `ss/cc_gateway.py` |

**Tests.**

- 25 model tests (`npm test`).
- A browser run over the built bundle (`npm run test:browser`) covering phase 1, then phase 2:
  - old drafts;
  - recipe preview and add;
  - find & replace with a link following;
  - generate rows;
  - an upload into an Attach Image field;
  - a manifest row;
  - Clone family with one record switched to link, and Open family;
  - the published-product warning;
  - Apply with images and next steps.
- 18 pure tests for families, recipes and media helpers, plus engine tests for media-only Validate and
  Apply, rollback with file clean-up, and staged files published only on Apply.
- Two site tests: recipe privacy and sharing, and saving a changeset as a recipe with media rows
  checked by Validate.
- The Command Center smoke test and gateway sandbox pass with the Studio messages.

**Not yet tried against a live site:** clone and impact on real families, the built-in recipe load, and
uploads through Frappe's file handling.

**Deviations from this PDR.**

1. Built-in recipes are read at migrate time from `tools/yaml_builder_ui/src/catalog-starters.json` and
   `catalog-examples.json`. Phase 4 moves these files next to the module before the builder is retired.
2. The YAML library is `js-yaml`, not the builder's `yaml`, to keep the bundle under budget. Files use
   the YAML core schema, so dates and codes such as `0123` stay text.
3. Find & replace renames new records only. A link in an existing record that points at a renamed new
   record follows the rename. Renaming existing records stays in phase 3 (D6).
4. Clone family works on templates and Webflow Products, the roots the PDR describes. Copies start as
   drafts: templates get product status Draft, and products are inactive, without Webflow ids or sync state.
5. The media manifest is stored on the changeset (`media_json`) rather than as a separate upload. A
   changeset can hold images alone, with no record changes.

## 0.3 Status: Phase 3 as built (2026-12-12)

Phase 3 adds revert, background apply, renaming existing records, sharing and comments, and bulk "Set
field where…". **Deploying it needs a Migrate**, because `ilL-Catalog-Changeset` gains:

- the statuses Applying and Reverted;
- the fields `assigned_to`, `rename_count`, `bulk_count`, `reverts`, `reverted_by`, `reverted_on` and
  `revert_notes`.

**Background applies need a worker on the `long` queue.** Check that the bench runs one. If none is
running, a queued run stays at "Queued" and, after 30 minutes without progress, the Studio reports it as
stale.

| Req | What exists | Where |
|---|---|---|
| R18 | **Revert…** after an Apply, and from the Changesets list for Applied changesets. It builds a new Draft changeset holding the inverse of the apply receipt: new records are deactivated, updates are set back, deactivations are undone and renames are renamed back. The draft is reviewed and applied like any other changeset. Applying it marks the original Reverted, with `reverted_by` and `reverted_on`. Opening Revert twice reuses the open draft. Records that cannot be undone are listed in `revert_notes`, for example new records of a DocType with no Disabled or Active field. Receipts older than 90 days get a warning. | `catalog_studio/revert.py`, `api.revert`, `Power.jsx` (RevertDialog) |
| R20 | Dry Run and Apply run in the background when the changeset holds more than 150 operations, counting bulk changes by their matched records, or when "in the background" is ticked. The changeset is Applying while the job runs, and is locked against edits and deletion. The Review shows a progress bar polled every second, and the Studio picks the run up again if the page is reloaded. The 500-operation cap now applies only to runs in the request; background runs take up to 5,000. | `engine.queue`, `engine.run_job`, `api.run_status`, `Power.jsx` (Progress) |
| R19 / D6 | **Rename…** in the inspector of an existing record whose DocType allows renaming, offered to System Managers only and enforced on the server. Renames run first through `frappe.rename_doc` (no merge), so links in other records follow. An update to the same record in the same changeset applies to the new name. The grid marks the row ↦ OLD → NEW. | `ops.py` (`rename`), `engine._apply`, `Inspector.jsx` (Rename) |
| R21 | **Share**: share a changeset with another publisher (read, or edit), optionally assigning it to them. Shared changesets open read-only for viewers. Comments on the changeset are listed in the same dialog. **Also edited in**: a banner and per-record hint when another open changeset touches the same records. Titles of changesets you cannot open are hidden. | `api.share`, `api.unshare`, `api.sharing`, `api.comments`, `api.comment`, `api.overlaps`, `Power.jsx` |
| Bulk | **Tools → Set field where…**: pick a DocType, filters (field, operator, value) and fields to set. Preview lists the matching records with their current values. The change is stored as one `update_where` operation and expanded when the changeset is checked or applied. Records you also edit by hand keep your edit and are skipped by the bulk change, with a warning. If the match count differs from the count when the change was added, a warning says so. | `ops.py` (`update_where`), `engine._expand`, `api.where_preview`, `bulk-model.js`, `Power.jsx` (BulkDialog) |

**Tests.**

- 29 model tests (`npm test`).
- The browser run now also covers:
  - a bulk change applied in the background, with progress;
  - Revert of that apply;
  - Rename as a System Manager;
  - the "also edited in" hint;
  - share and comment.
- 27 pure Python tests: inverse building, `update_where` checks and expansion, rename validation and
  ordering, background sizing, and the API's sharing, revert and status rules.
- Two site tests: revert restores an update and marks the original Reverted; sharing, comments and
  "also edited in".

**Not yet tried against a live site:** `frappe.rename_doc` on real catalog records, background jobs on
the `long` worker, and bulk changes over thousands of records.

**Deviations from this PDR.**

1. The Studio bundle targets ES2022 so that it stays under the 350 KB budget (348.8 KB). Every
   supported browser runs ES2022.
2. Validate checks a bulk change on a sample of 25 matched records. Apply checks every record.
3. Renames have no conflict check: `frappe.rename_doc` refuses a name that exists, and the Studio checks
   that the new name is free and that nothing else in the changeset still links to the old name.
4. Revert does not undo product images. Files attached by the apply stay attached, and the revert notes
   say so.
5. "Also edited in" hides the titles of changesets you cannot open. It says only that another changeset
   touches the record.
6. The progress endpoint is named `run_status` rather than `apply_status`, because it also reports
   background Dry Runs and is read-only.


## 0.4 Status: Phase 4 as built (2026-12-12)

Phase 4 retires the old paths. Catalog Studio is now the only way to author catalog records
outside the Desk. **Deploying it needs a Migrate**, so the Desk workspace picks up its new
**Catalog Studio** shortcut. It has no new DocTypes or patches.

**One manual step:** delete the YAML builder's project in the Vercel dashboard. The repository no
longer builds it. The configurator's own Vercel project (`tools/configurator_ui`) is separate and stays.

| WP | What changed | Where |
|---|---|---|
| 4.1 | `/catalog-builder` redirects to `/catalog-studio` and keeps the query string, so `?embed=1` still embeds. It is a temporary (302) redirect while the old API remains, so browsers don't cache it past a rollback. The Desk workspace shortcut becomes **Catalog Studio**. The workspace merge renames a site's old "Catalog Builder" shortcut and its block rather than adding a second one. | `templates/pages/catalog_builder.{py,html}`, `portal_workspace.py` (`RENAMED_SHORTCUTS`), workspace JSON |
| 4.2 | The Studio no longer imports from the builder. Error-text helpers moved to `catalog_studio/errors.py`, and `api/catalog_builder.py` now imports them from there. The starter library and examples moved to `catalog_studio/builtin/{starters,examples}.json`, next to `recipes.py`, as deviation 1 of 0.2 planned. | `catalog_studio/errors.py`, `catalog_studio/builtin/` |
| 4.3 | Removed: `tools/yaml_builder_ui` (CatalogApp, the legacy `App.jsx` and `fixtures.jsx` editor, `vercel.json`, the 4.3 MB `erp-reference.json`, the 272 KB schema snapshot), the 1.07 MB `public/catalog_builder` bundle, and `tools/fixture_builder` (the CSV CLI, its generators, prompts, `erp_reference.py` and templates). `csv_data` went from `catalog_authoring/catalog.py`. The starter and example builders, and the tests of the shared catalog checks, now live in `tools/catalog_recipes`. `tools/catalog_expansion` reads the schema from `catalog_authoring` and writes starters there. CI, pre-commit, `.gitignore` and `check_b2b_changes.py` were updated to match. | `tools/catalog_recipes/`, `.github/workflows/b2b-contracts.yml` |
| 4.4 | Training module 11 (lesson 11.2 rewritten for the Studio), module 01 (the Catalog tab), `B2B_STAFF_OPERATIONS.md` (Catalog Studio operations), the root and tool READMEs, and retirement notes on the three Catalog Builder documents. | `docs/` |

**Kept for one release, then removed:**

- the `api/catalog_builder.py` endpoints, and their tests: `test_catalog_builder.py` (API part),
  `api/test_catalog_import.py`, `api/test_catalog_rehearsal.py`;
- `tools/catalog_expansion/submit.py`, which calls that API (import catalogs into the Studio instead);
- the `/catalog-builder` redirect page, which can stay longer at no cost.

Receipts from the builder (Mode Check or Import) stay in `ilL-Catalog-Import` beside Studio receipts.

**Tests.** `tools/catalog_recipes/tests` has 19 tests. They cover the starter library and examples,
which must be current with their JSON, and the shared catalog checks carried over from the CLI
tests: every field authorable, unresolved and dynamic links, ambiguous variants, the engineering
contract, circular links and batch ordering. New page tests cover the redirect, and new workspace
tests cover the shortcut rename. The Studio bundle is unchanged (348.8 KB).

**Deviations from this PDR.**

1. The PDR listed only the legacy editor, `vercel.json`, `erp-reference.json` and the bundled JSON for
   removal. Once `/catalog-builder` redirected, the rest of the builder UI and its bundle could no
   longer be reached, so they were removed too.
2. "The CSV writer in `tools/fixture_builder`" was the whole CLI, so the folder went. Its starter
   and example builders moved to `tools/catalog_recipes`.
3. D7 called for retirement after a month of Studio use. The owner asked for phase 4 on the day
   phase 3 was deployed. The old API stays for a release, and reverting the phase 4 commit restores
   the builder.

---

## 1. Summary

The Catalog Builder works: production has **123 imports that created 9,601 records** since 2026-10-05.
But it was built as a one-way **import tool**. You write a new product family as a YAML document in
browser storage, check it, and then insert it once. Three limits follow from that design:

1. **It can only insert.** If a record already exists, the builder reports an error: "already exists
   in ERPNext; remove this record and link to the existing one". Every change to an existing spec,
   template, map or Item goes back to Desk, one form at a time.
2. **Every draft has to be a product family.** The server rejects any catalog without a template
   (`At least one ilL-…-Template record is required`, `catalog_authoring/catalog.py`), so you can't
   create just one `ilL-Spec-*` record, attribute or map.
3. **Too many steps.** You pick a family, name the catalog, fill the grid, check, and import within
   30 minutes without editing in between. Then you attach media, generate the spec and publish in
   other screens. Production has 2.0 Check runs for each successful Import, and 17% of Checks fail.

**Catalog Studio** keeps the good engine and grid but changes the core idea:

> A **changeset** is a list of creates, updates and deactivations against **live ERPNext records**, for
> any mix of DocTypes. It is saved on the server and applied in one all-or-nothing step, with a
> diff preview, an audit receipt and a one-click revert.

The five biggest changes:

| # | Today | Catalog Studio |
|---|---|---|
| 1 | Insert-only | **Open any existing record** (or a whole family, or a filtered list) in the grid, edit it in place, and apply the changes as an update. Changed cells are highlighted, the original value shows on hover, and conflicting edits are detected |
| 2 | One product family per draft, and a template is required | **No family required.** Add any authorable DocType. A single new `ilL-Spec-Driver` is a valid changeset. Families become optional **recipes** |
| 3 | Check, then Import within 30 minutes by the same user, with the identical hash | **Live validation while you type, then one Apply button.** Apply validates and commits in the same transaction. Dry run stays available, but you don't have to run it first |
| 4 | Drafts live in browser `localStorage` | **Drafts are saved on the server** as `ilL-Catalog-Changeset`: autosaved, resumable on any device, shareable, with history |
| 5 | The schema is a snapshot of the repository DocType JSON. Item fields are hand-coded | **Live metadata** from `frappe.get_meta`, so custom fields, property setters and site-required fields are known before you apply |

---

## 2. Why: what is wrong today (evidence)

### 2.1 Your three complaints, traced to the code

| Complaint | Where it comes from |
|---|---|
| "No way to edit preexisting doctypes that will update ERPNext" | `prepare_catalog()` raises `"{name} already exists in ERPNext; remove this record and link to the existing one"` for any name that is already on the site. `api/catalog_builder.py::_insert_batches` only calls `doc.insert()`. The original plan scoped updates out explicitly: "Updating existing records: Out of scope. Insert-only" (`docs/CATALOG_BUILDER_IN_ERPNEXT_PLAN.md` §1, Appendix C). **Clone existing family → Import as-is** copies records under their current names, and each copy is reported as an error until you rename it, so it can't be used to edit either. |
| "Won't let me just create an ilL-Spec doctype without a template" | `prepare_catalog()`: `if product and not records.get(product["template"]): errors.append("At least one {template} record is required")`. `product_type` is also required (`Unsupported product_type`). DocTypes outside the seven families, such as `ilL-Spec-Wire`, `ilL-Spec-Colorimetry` and `ilL-Label-Template`, only appear under "Other DocTypes" inside a family draft. |
| "Too much work to get things built and added" | See 2.2 and 2.3. |

### 2.2 What the 369 production receipts say (`ilL-Catalog-Import`, 2026-10-05 → 2026-12-09)

| Measure | Value |
|---|---|
| Runs | 246 Checks (204 Passed, 42 Failed) and 123 Imports (all Imported) |
| Checks per successful Import | **2.0** |
| Failed Check rate | **17%** |
| Records per run | median 44, p90 176, max 327 (the cap is 500) |
| Server time | median 354 ms, p90 2.2 s, max 7.0 s |
| Runs with a blank catalog name | 140 of 369 (the name box is ceremony; nobody needs it) |
| Users | purchasing@ 216, kevins@ 131, Administrator 13, info@ 9 |

The most common row errors in failed Checks are all ERPNext **Item variant** rules or **site-specific
required fields** that the browser could not know about:

| Count | DocType | Error |
|---|---|---|
| 22 | Item | Please specify at least one attribute in the Attributes table |
| 6 | Item | Attribute table is mandatory |
| 4 | Item | Default Unit of Measure for Variant 'Meter' must be same as in Template 'Inch' |
| 4 | Item | Item variant … exists with same attributes |
| 3 | Item | Attribute Value Feed Through is not valid for the selected attribute Endcap Type |
| 4 | ilL-Extrusion-Kit-Template | Value missing: Hero Image |
| 2 | ilL-Webflow-Product | Value missing: Sublabel |
| 3 | ilL-Tape-Neon-Template | Tape Spec … has product category 'LED Tape' but this template is for 'LED Neon' |

The worked example in `docs/training/11_CATALOG_PRODUCTS_PUBLISHING.md` (Chimney kit, 28 Oct) needed
**four failed Checks** before the fifth passed. A grid that knew ERPNext's Item rules and the site's
real field metadata would have flagged every one of those as you typed.

### 2.3 Other friction found in the code

- **Schema drift.** The browser schema is `catalog-schema.json` (272 KB), built from the repository
  DocType JSON. `Item` is hand-coded with 17 fields (`catalog_authoring/schema.py::standard_doctypes`).
  Production has **191 custom fields on `ilL-*` DocTypes, 21 custom fields on Item** (all the
  `ill_reel_*` fields, for example) and 79 property setters. On 2026-12-07 the server started
  validating with its own field list ("validate with ERPNext's field list, not the bundled snapshot"),
  but the browser still edits from the snapshot.
- **Drafts are per browser.** `localStorage` keys `illumenate-product-catalog-v2`, `illumenate-erp-reference-pending`
  and saved starters. Clearing site data loses the work, nobody else can see or continue it, and the
  Command Center iframe shares the same storage. Moving a draft means **Save draft** as a YAML file,
  then **Open YAML**.
- **Three runtimes for one tool.** There is the ERPNext page, the Vercel static site (with a 4.3 MB
  committed `erp-reference.json` snapshot), and the CLI that writes Data Import CSVs. There are also
  two editors: `CatalogApp.jsx`, and the legacy "Family expansion editor" `App.jsx` (2,118 lines) plus
  `fixtures.jsx` (1,181 lines). The ERPNext bundle `public/catalog_builder/catalog-builder.js` is
  **1.07 MB**, because it carries the 464 KB starter library and 39 KB of examples.
- **Strict gate, site-wide lock.** Import needs a passing Check of the identical hash, by the same
  user, within 30 minutes. A one-cell fix means another Check. Every Check and Import holds one site-wide
  `GET_LOCK`, so two publishers can't even dry-run at the same time.
- **Media is a separate path.** Attachments are either uploaded by hand after the import, or sent
  through a media manifest (a CSV, optionally with an uploaded ZIP) pasted into a collapsible panel.
- **The work stops at "Imported".** Generate Spec, Readiness and Publication are separate screens,
  reached by hand (training lesson 11.2, step 7).
- **Circular links** (template ↔ Webflow Product) still need hand-wiring after the import in some cases
  (fixed for one case on 2026-12-09).
- **Nothing can be deactivated, renamed or deleted** from the tool.

---

## 3. What we keep (the good bones)

| Asset | Where | Plan |
|---|---|---|
| Transaction engine: per-record savepoints, dependency-ordered batches, "Depends on X, which failed" skipping, readable error extraction (`_error_text`, `_messages`), audit receipt written after the rollback or commit | `api/catalog_builder.py` | **Generalize.** Add update, deactivate and (later) rename operations. Keep savepoints, ordering, error text and receipts. |
| Record identity, defaults, type/required/select checks, link walking, topological sort, variant-axis checks | `catalog_authoring/catalog.py` (`identity`, `with_defaults`, `_record_errors`, `links`, `prepare_catalog`, `_variant_errors`) | **Keep and extend.** Split `prepare_catalog` into `validate_ops` + `order_ops` that accept updates. Remove the template rule and the `product_type` rule. |
| Engineering checks | `api/authoring_contract.py::record_issues` | Keep as is. Run them per changed record. |
| Permission-aware live listing (`get_list`, field-level read permissions) | `catalog_builder.py::live_reference`, `_full_record` | Keep the permission model. Replace the "list every record of 65 DocTypes" call with paged search and load. |
| Spreadsheet grid: selection, Excel paste, fill down, undo/redo, column widths, findings on cells, nested child tables | `RecordGrid.jsx`, `grid-model.js`, `RecordFields.jsx` | **Port.** Add dirty, new and deactivated row and cell states. |
| Renames keep links, find & replace | `rename-model.js`, `FindReplaceDialog.jsx` | Port unchanged. |
| Generate rows (combinations) | `generator-model.js`, `GenerateRowsDialog.jsx` | Port unchanged. |
| Clone family (as-is, or with find & replace while copying) | `clone-model.js`, `CloneFamilyDialog.jsx`; `api/product_clone.py` | Port. The family graph moves to the server (see `api/product_readiness.py::dependency_manifest`). |
| Starters / New product | `starter-model.js`, `NewProductDialog.jsx`, `catalog-starters.json` | Becomes **Recipes**, stored in a DocType instead of the bundle and `localStorage`. |
| Media plan/apply with rollback of new files | `api/media_manifest.py` | Keep for bulk use. Add inline upload. |
| Command Center embed protocol | `embed-bridge.js`, `command_center/page/src/55-catalog.js` | Keep the message protocol and point the tab at the Studio. |
| CSRF-aware API client that never retries POSTs | `erp-api.js` | Keep. |
| Capability gate | `portal/staff.py` `CAPABILITIES["catalog"]` | Keep (`ilL Catalog Publisher`, System Manager, Administrator). |
| Audit DocType | `ilL-Catalog-Import` | Keep it as the receipt of each Apply or Dry run. Add `changeset` and `before_json` fields. |

**Retire** once the Studio reaches parity (phase 4): the Vercel deployment, `erp-reference.json` and
`tools/fixture_builder/erp_reference.py`, the CSV/Data Import path of the CLI, the legacy `App.jsx` and
`fixtures.jsx` editor, `catalog-starters.json` and `catalog-examples.json` in the bundle, and the
browser `localStorage` drafts (after a one-time import into server drafts).

---

## 4. Goals and non-goals

### Goals

- G1. Edit existing catalog records (any authorable DocType) in bulk, from one grid, and push the
  changes to ERPNext safely.
- G2. Create any authorable record on its own: a spec, attribute, map, Item or template. No family is
  required.
- G3. Fewer steps. Most changes take **open → edit → Apply**. A new family takes **recipe → fill → Apply**.
- G4. Catch errors as you type, using the site's real metadata and ERPNext's Item rules, so that
  Apply almost always passes the first time.
- G5. Drafts are durable, server-side, shareable and auditable. Every applied change can be reverted.
- G6. One tool in one place. Retire the Vercel, CLI and legacy-editor paths.

### Non-goals (this PDR)

- Editing transactional documents (Quotations, Orders, BOMs, Stock). Studio is for catalog master data.
- Replacing Desk forms. Desk stays the place for one-off edits. Studio is for bulk and cross-record
  work, and both stay in sync because Studio writes through the same documents.
- Changing the publication flow. Readiness, approvals and Webflow publishing stay as they are. Studio
  links to them after an Apply and never bypasses an approval.
- Changing DocType definitions (adding fields). Studio edits records, not schema.
- Real-time co-editing of a single changeset by two people (sharing is turn-based).

---

## 5. Product requirements

Priority: **P0** = MVP (phases 0–1), **P1** = parity with today's builder (phase 2), **P2** = power
features (phase 3).

| ID | Requirement | Pri |
|---|---|---|
| R1 | Open existing records into the grid: by picking records, by a filter on any field (for example "all `ilL-Spec-LED Tape` with `input_voltage` = 24"), or from Desk with "Edit in Catalog Studio" on a form or list selection | P0 |
| R2 | Edit fields and child tables of existing records. Changed cells are marked, the original shows on hover, and a cell can be reverted on its own | P0 |
| R3 | Add new records of **any** authorable DocType with no family or template. The "authorable" set is today's schema selection plus Item, Item Attribute, Item Group, UOM, Brand and Item Price | P0 |
| R4 | Changesets are stored on the server, autosaved (debounced about 2 s), listed under "My changesets", reopen on any device, and have a title (auto-suggested from their contents) | P0 |
| R5 | Apply: one action that validates and commits every operation in one transaction (all-or-nothing). It shows a diff preview first: per record, the fields old → new, plus counts by DocType and operation | P0 |
| R6 | Conflict detection: each update carries the record's `modified` when it was loaded. If someone changed the record since, a field the changeset doesn't touch is merged automatically, and the same field changed on both sides blocks Apply with a three-way choice (mine / theirs / base) | P0 |
| R7 | The schema comes from live `frappe.get_meta`, including custom fields, property setters (`reqd`, `options`, `hidden`, `read_only`), `permlevel` and the user's field permissions | P0 |
| R8 | Validation tier 1 in the browser, instant: types, required, select options, number ranges, duplicate names, links to records in the changeset or to known existing names | P0 |
| R9 | Validation tier 2 on the server, debounced as you edit: only for changed records, it runs the engineering checks, **ERPNext Item variant rules** (see 7.6) and a savepoint dry-run save of each changed record, then attaches findings to cells | P0 |
| R10 | Link cells search the server as you type (`search_link`-style, paged). There is no full reference download. "+ New …" in a link cell creates that record inline in its own DocType tab | P0 |
| R11 | Audit: every Apply and Dry run writes an `ilL-Catalog-Import` receipt linked to its changeset, with before-images of updated fields | P0 |
| R12 | Deactivate instead of delete: uses `is_active` = 0, `disabled` = 1 or the DocType's own status field. Hard delete only per D4 | P1 |
| R13 | Recipes (former starters): New product family, New spec, New tape offering set and so on. They are stored in `ilL-Catalog-Recipe`, can be shared across the team, and "Save as recipe" works from any changeset | P1 |
| R14 | Clone family (as-is or with find & replace) produces **create** operations. "Open family" (the same graph) produces **editable existing** records | P1 |
| R15 | Generate rows, Find & replace, renames that keep links, Excel paste, fill down, undo/redo: all of today's grid power | P1 |
| R16 | Inline media: drop a file on an Attach / Attach Image cell. The file uploads as private and is attached and made public (per field) on Apply. The bulk media manifest stays available | P1 |
| R17 | After Apply: a results panel with Desk links, plus a **Next steps** panel for touched templates and products (Generate Spec, Readiness and Publication, Portal preview) | P1 |
| R18 | Revert an applied changeset: an inverse changeset is generated (restore the before-images, deactivate or delete the created records), shown as a diff, and applied like any other | P2 |
| R19 | Rename an existing record (`frappe.rename_doc`) as a changeset operation, per D6 | P2 |
| R20 | Large applies (more than 150 records, or on request) run in the background, with progress, and lift the 500-record cap | P2 |
| R21 | Shared changesets: assign or share with another publisher, comment on it, and see "also edited in changeset X by Y" when two open changesets touch the same record | P2 |
| R22 | YAML/JSON export and import of a changeset (replaces Save draft / Open YAML and the CLI input format) | P1 |
| R23 | Published-product awareness: the diff preview says which touched products are live on Webflow and will need re-publication or approval | P1 |

---

## 6. UX design

### 6.1 Concepts

- **Changeset**: the unit of work. It is a list of operations (create, update, deactivate, later
  rename and delete) plus the editor state. It is always saved on the server, and is one of
  *Draft → Applying → Applied | Failed → Reverted*.
- **Record states in the grid**: *Existing* (no change), *Modified* (amber edge, changed cells tinted),
  *New* (green edge), *Deactivating* (struck through), *Conflict* (red, needs a choice).
- **Recipe**: a saved, parameterized generator (product code, series, CCTs and so on) that adds
  operations to a changeset. Recipes are optional and replace "the draft must be a product family".

### 6.2 Layout

```
┌────────────────────────────────────────────────────────────────────────────────────────────┐
│ Catalog Studio   [Changeset: "CA03 kit + tape spec fixes" ▾]  Saved 12:04 · Draft        │
│ [+ Add records ▾] [Open… ] [Recipes ▾] [Clone family]   ⌕ Search any record…   [Apply (14)]│
├──────────────┬─────────────────────────────────────────────────────────────┬───────────────┤
│ EXPLORER     │ Tabs: [Spec-LED Tape •3] [Item +6] [Tape-Neon-Template •1]   │ INSPECTOR     │
│ ▸ In this    │ ┌──┬────────────┬────────────┬──────────┬────────────────┐  │ Spec-LED Tape │
│   changeset  │ │  │ item*      │ input_volt │ watts/ft │ cut_increment  │  │ TP-24-HO-27   │
│   Spec-LED…3 │ │ ●│ TP-24-HO-27│ 24         │ 4.4 ← 4.0│ 50             │  │ Used by:      │
│   Item 6     │ │ ●│ TP-24-HO-30│ 24         │ 4.4 ← 4.0│ 50             │  │  12 offerings │
│ ▸ Specs      │ │ +│ TP-24-HO-35│ 24         │ 4.4      │ 50             │  │  3 templates  │
│ ▸ Templates  │ └──┴────────────┴────────────┴──────────┴────────────────┘  │ Links to: …   │
│ ▸ Attributes │  + Add row   Generate rows   Find & replace   Columns        │ [Open in Desk]│
│ ▸ Maps       │                                                             │               │
│ ▸ Items      │                                                             │               │
│ ▸ Webflow    │                                                             │               │
├──────────────┴─────────────────────────────────────────────────────────────┴───────────────┤
│ CHANGES  ● 2 modified  + 7 new  − 0 deactivated   ✓ validated 12:04 · 0 errors · 1 warning │
└────────────────────────────────────────────────────────────────────────────────────────────┘
```

- **Explorer**: every authorable DocType, grouped (Specs, Templates, Attributes, Maps, Items, Webflow),
  with live counts. Clicking one opens a searchable, filterable list of existing records. Check records,
  or "Open all matching", to load them into the grid as editable.
- **Omnibox** ("Search any record…"): searches names and titles across all authorable DocTypes. Enter
  opens the record in the grid.
- **Tabs**: one per DocType in the changeset, with a badge for changes and errors.
- **Inspector**: the full form for the selected row, with field descriptions, plus **Used by** and
  **Links to** (from the dependency graph). "Open family" loads the whole family.
- **Changes bar**: always visible. It shows counts and validation state. Clicking it opens the diff
  review, which is also the Apply confirmation.

### 6.3 Key flows

**A. Fix a value on 30 existing specs (today: 30 Desk forms).**
Explorer → Specs → `ilL-Spec-LED Tape` → filter `input_voltage = 24` → Open all (30). Select the
`watts_per_foot` column → paste from Excel, or Set field. Tier-2 validation runs. Click **Apply** →
the diff shows 30 records, 1 field each, old → new → Confirm. A receipt is written. Total: under a minute.

**B. Create one new `ilL-Spec-Driver` (today: impossible without a driver template).**
**+ Add records → ilL-Spec-Driver**. A new row appears. Type `item`: the link search has no match, so
use **+ New Item "DRV-…"**, which adds an Item row in the Item tab with Item Group and UOM pre-filled from
the DocType's recipe defaults. Fill the required fields (marked `*`) → Apply. Two creates.

**C. New product family (today: pick a family, New product, many tabs, Check, Import).**
**Recipes → Linear fixture family** → enter product code `CA03`, series and name → the recipe adds
about 40 rows across about 15 DocTypes, named consistently → fill the highlighted required cells
(Hero Image can be dropped onto its cell) → Apply → **Next steps**: Generate Spec, Readiness.

**D. Edit a family end to end.**
Omnibox `ILL-CA01-SW` → Inspector → **Open family**. The template, specs, Items, maps, offerings,
submittal mappings and Webflow product load as existing, editable rows. Edit across tabs, Apply once.

**E. Clone a family as a new one.**
Today's Clone dialog, unchanged in spirit, but it emits *create* operations into the current changeset.
It can sit next to edits to other records.

**F. Undo a mistake.**
Changesets → the applied one → **Revert** → review the inverse diff → Apply.

### 6.4 Validation tiers

| Tier | Where | When | What |
|---|---|---|---|
| 1 | Browser | Each keystroke | Types, required (from live meta), select options, number format, duplicate names in the changeset, link targets in the changeset or already confirmed to exist |
| 2 | Server `validate` | 1.5 s after the last edit; changed records only | `with_defaults`, `_record_errors`, `record_issues`, `_variant_errors`, **Item variant rules (7.6)**, link existence, then a **savepoint dry run** of each changed record (`insert()` or `save()`), rolled back. It never takes the apply lock |
| 3 | Server `apply` | On Apply | The same as tier 2 for the whole changeset in dependency order, plus conflict checks, in one transaction. Commits only if every operation succeeds |

Apply is enabled when tier 2 is green for the current revision. If tier 2 is stale, Apply runs it
inline first. The 30-minute same-hash gate is removed (D3): tier 3 *is* the check, in the same
transaction that commits.

---

## 7. Technical design

### 7.1 Module layout

```
illumenate_lighting/illumenate_lighting/catalog_studio/
  __init__.py
  meta.py          live schema service (frappe.get_meta → authoring schema shape), cached per DocType
  ops.py           pure: operation model, normalize, validate_ops, order_ops (generalized prepare_catalog)
  item_rules.py    pure + DB: ERPNext Item template/variant preflight (7.6)
  graph.py         family/dependency graph (from product_readiness.dependency_manifest + clone-model rules)
  engine.py        run(changeset, mode) → per-op savepoints, conflict checks, receipts (from catalog_builder._run)
  revert.py        inverse changeset from a receipt's before-images
  api.py           whitelisted endpoints (7.5)
  media.py         staged uploads → attach on apply (wraps api/media_manifest.py)
doctype/ill_catalog_changeset/          the draft and changeset document (7.2)
doctype/ill_catalog_recipe/             recipes (former starters)
doctype/ill_catalog_import/             existing receipt; add `changeset`, `before_json`
templates/pages/catalog_studio.{py,html}   page /catalog-studio (same guard as catalog_builder.py)
tools/catalog_studio_ui/                React 18 + Vite IIFE bundle → public/catalog_studio/
tests/portal_unit/test_catalog_studio_*.py   pure tests (ops, ordering, item rules, revert)
```

`catalog_authoring/` stays and is imported by `ops.py`. The old `api/catalog_builder.py` endpoints stay
until phase 4.

### 7.2 `ilL-Catalog-Changeset` (new DocType)

| Field | Type | Notes |
|---|---|---|
| `title` | Data | Auto-suggested ("CA03 kit + 3 tape specs"); editable |
| `status` | Select | Draft, Applying, Applied, Failed, Reverted |
| `owner` / `assigned_to` | Link User | Sharing uses Frappe's DocShare (R21) |
| `revision` | Int | Increments on each save; the client sends `base_revision` so two tabs can't overwrite each other |
| `ops_json` | JSON | The operations (below) |
| `ui_json` | JSON | Editor state: open tabs, column choices, generator recipes (today's `builder` key) |
| `validation_json` | JSON | Last tier-2 result and the revision it ran on |
| `last_receipt` | Link ilL-Catalog-Import | |
| `applied_on`, `reverted_by` | Datetime / Link | |
| `op_count`, `create_count`, `update_count` | Int | For list views |

Permissions: the owner can read and write their own changesets. Sharing works through DocShare.
System Manager can read all. Changesets are never deleted on Apply; they are the record of what changed.

**Operation shape** (`ops_json`):

```json
{
  "version": 1,
  "ops": [
    {"id": "o1", "op": "update", "doctype": "ilL-Spec-LED Tape", "name": "TP-24-HO-27",
     "base_modified": "2026-12-01 10:22:31.512000",
     "base": {"watts_per_foot": 4.0},
     "set": {"watts_per_foot": 4.4},
     "tables": {}},
    {"id": "o2", "op": "update", "doctype": "ilL-Fixture-Template", "name": "ILL-CA01-SW",
     "base_modified": "…",
     "tables": {"allowed_tape_offerings": {
        "base": [{"name": "a1b2", "tape_offering": "X", "is_active": 1}],
        "rows": [{"name": "a1b2", "tape_offering": "X", "is_active": 0},
                 {"tape_offering": "Y", "is_active": 1}]}}},
    {"id": "o3", "op": "create", "doctype": "ilL-Spec-Driver",
     "values": {"item": "DRV-60-24", "outputs_count": 1, "max_wattage": 60}},
    {"id": "o4", "op": "deactivate", "doctype": "ilL-Rel-Tape Offering", "name": "…", "base_modified": "…"}
  ]
}
```

- `update` stores only the changed fields (`set`) and their loaded values (`base`), so unrelated
  edits made elsewhere merge cleanly (R6).
- A child table is sent as its full desired row list. Existing rows keep their `name`, and rows
  without a `name` are new. Frappe's `doc.set(table, rows)` plus `save()` then removes, keeps and adds
  rows accordingly. `base` is the loaded row list, used for conflict detection and revert.
- `create` is today's catalog record format, so `prepare_catalog`'s ordering and link logic apply
  unchanged.
- Legacy v2 YAML catalogs import as `create` operations (R22). Old drafts keep working.

### 7.3 Live schema (`meta.py`)

- `authoring_schema(doctypes=None)` returns today's shape (`{doctypes: {dt: {autoname, istable,
  fields: [...]}}}`) built from `frappe.get_meta(dt)`. That includes custom fields and property
  setters, and adds `permlevel`, `hidden`, `depends_on`/`mandatory_depends_on` (shown as hints, not
  evaluated) and `in_list_view`/`bold` (default columns).
- The authorable set is the same selection rule as `catalog_authoring/schema.py::build_schema`,
  applied to the live DocType list, plus the standard masters. The hand-coded `standard_doctypes()`
  goes away: Item gets all of its real fields, and the column picker hides the long tail by default.
- Cache: `frappe.cache` per DocType, keyed by the DocType's `modified` and the latest modified time
  of its Custom Fields and Property Setters. The browser fetches metadata per DocType when a tab
  opens, not all 121 DocTypes up front.
- Fields filtered by the user's permlevel are marked read-only, not hidden, so you can see why a value
  can't change.

### 7.4 Engine (`engine.py`): generalizing `_run`

```
run(changeset, mode)            mode ∈ {"DryRun", "Apply"}
  require("catalog"); load ops; refuse when status=Applying
  stage shape     → ops well-formed, ≤ cap (500 sync; unlimited via background job, R20)
  stage meta      → live schema for the DocTypes involved
  stage validate  → ops.validate_ops (tier-1 rules server-side + record_issues + item_rules)
  stage order     → ops.order_ops: creates topologically (prepare_catalog);
                     updates after any create they link to; deactivates last; renames first (P2)
  stage perms     → has_permission(dt, "create" | "write" | "delete") per op; field permlevels per field
  stage lock      → Apply only: GET_LOCK("ill_catalog_studio:<site>") (DryRun takes no lock)
  stage execute   → per op: savepoint;
                       create:     get_doc(values).insert()
                       update:     doc = get_doc(dt, name); conflict check (7.4.1);
                                   doc.update(set); doc.set(table, rows) for each table; doc.save()
                       deactivate: doc = get_doc(dt, name); set the active field (7.4.3); doc.save()
                                   (never db_set: validators and hooks must run)
                     failure → rollback to savepoint, mark dependants "skipped" (existing logic)
  DryRun or any failure → frappe.db.rollback()
  Apply and clean       → media attach (media.py) → frappe.db.commit()
  receipt (always): ilL-Catalog-Import {mode, status, changeset, results_json, before_json}
  changeset.status ← Applied | Failed; last_receipt ← receipt
```

**7.4.1 Conflicts.** For each update, read `modified` with `SELECT … FOR UPDATE` inside the
transaction. If it equals `base_modified`, apply. Otherwise compare the current values of the fields
in `set` (and the tables in `tables`) with `base`. If they are all unchanged, the other edit touched
different fields: apply, and report "merged". If any differ, return `conflict` for that op with
`{field: {base, theirs, mine}}` and apply nothing. The UI then asks for a choice and saves a new
`base`.

**7.4.2 Before-images.** For every update, `before_json` stores the full current values of the touched
fields and tables, and the new `modified`. For every create it stores the created name. Revert (R18)
builds its inverse operations from this.

**7.4.3 Deactivate field map.** This is explicit, not guessed: `is_active` on `ilL-*` templates, specs
and maps that have it, `disabled` on Item, and `is_active` plus `webflow_status = Archived` on Webflow
Product, which goes through its existing archive approval, never around it. DocTypes with no such field
can't be deactivated (D4 decides whether they may be deleted).

**7.4.4 Side effects of `save()`.** Inserts were proven safe in Session 3 (§2.10 of the old plan).
Updates fire more hooks. The phase-0 spike must list and test them:
`ilL-Webflow-Product.on_update` (compatibility sync, `_top_up_template`), template `on_update`/`validate`
(for example `ill_fixture_template.py`, `ill_tape_neon_template.py`), the attribute
`webflow_sync_events.on_attribute_update` hooks, and the publication-approval logic for published
products. Rule: Studio never sets `flags.ignore_*` on catalog records, and anything that enqueues
or calls HTTP must run after commit (`frappe.enqueue(..., enqueue_after_commit=True)`), or the spike
records it as a blocker.

### 7.5 API (`catalog_studio/api.py`; all require `catalog`)

| Method | Verb | Purpose |
|---|---|---|
| `meta(doctypes)` | GET | Live schema for the listed DocTypes (7.3) |
| `doctypes()` | GET | Authorable DocTypes with groups, counts and the user's create/write/delete permissions |
| `search(doctype, txt, filters, page)` | GET | Link search and explorer list (`get_list`, permission-aware, paged, `title_field` aware) |
| `omnisearch(txt)` | GET | Search across authorable DocTypes (name, title, item_name) |
| `load(doctype, names \| filters, limit)` | POST | Full readable records with `modified`, for opening as editable (generalizes `records`) |
| `family(doctype, name)` | GET | Dependency graph of a template or product: `[{doctype, name, role}]` |
| `changeset_list()`, `changeset_get(name)` | GET | Drafts |
| `changeset_save(name, ops, ui, base_revision)` | POST | Autosave. Refuses when `base_revision` is stale (another tab saved) |
| `validate(name)` | POST | Tier 2 on changed operations; stores `validation_json` |
| `apply(name, revision, mode)` | POST | Tier 3. `mode` is DryRun or Apply. Returns the receipt and per-op results |
| `run_status(name)` | GET | Progress for background applies (R20) |
| `revert(name)` | POST | Creates the inverse changeset as a new Draft and returns its name |
| `recipes()`, `recipe_run(name, params)` | GET/POST | Recipes → operations (`recipe_run` is pure and returns ops without saving) |
| `upload(doctype, field)` | POST | Staged private upload → File name (R16) |

POSTs are never retried automatically (today's rule, kept). A lost Apply response is resolved by
reading the changeset status, which is either Applied or not. That is cleaner than today's "check
history and refresh".

### 7.6 ERPNext Item rules (`item_rules.py`): the top failure source

Check these before the dry run, with friendly messages on the right cell:

1. `has_variants = 1` needs at least one row in `attributes`. A variant (`variant_of` set) needs one
   row per template attribute, and the attribute set must match the template's.
2. Each variant `attribute_value` is valid for its Item Attribute: listed in `item_attribute_values`,
   or inside the numeric range for numeric attributes. Values are read live or from the changeset.
3. A variant's `stock_uom` equals its template's.
4. No two variants of a template (in the changeset or on the site) have the same attribute
   combination.
5. Attribute values created in the same changeset count as valid. Order Item Attribute updates before
   the Items.

Mirror rules 1, 3 and 4 in the browser (tier 1) for instant feedback. Rules 2 and the
site-duplicate part of 4 need the server (tier 2).

### 7.7 Frontend (`tools/catalog_studio_ui`)

- React 18 + Vite IIFE bundle, committed to `public/catalog_studio/` with CI freshness checks. This is
  the same pattern as the Product Finder and today's builder (`vite.erp.config.js`).
- Port `RecordGrid.jsx`, `grid-model.js`, `RecordFields.jsx`, `rename-model.js`,
  `generator-model.js`, `clone-model.js`, `FindReplaceDialog.jsx`, `GenerateRowsDialog.jsx`,
  `CloneFamilyDialog.jsx`, `embed-bridge.js`, `erp-api.js` and `ConfirmDialog.jsx`, with their tests
  under `tools/yaml_builder_ui/tests`.
- New pure modules, all tested with `node:test`: `changeset-model.js` (operations from grid edits;
  dirty tracking against `base`), `diff-model.js` (review and Apply preview), `conflict-model.js`.
- The bundle loads **no snapshot data**: schema, records and recipes come over the API. Budget:
  **≤ 350 KB** minified JS (today 1.07 MB).
- Link cells use async search (debounced, `AbortController`) instead of `<datalist>` over the whole
  reference.
- Undo/redo is per changeset in memory. Every edit autosaves to the server, so a reload restores the
  changes but not the undo stack (as today).
- Route `/catalog-studio` (web page with the same guard as `templates/pages/catalog_builder.py`) and
  `?embed=1` for the Command Center tab (`55-catalog.js` switches `CAT_SRC`).
- Desk entry points: a "Edit in Catalog Studio" button on authorable DocType forms, and a list-view
  bulk action that opens `/catalog-studio?open=dt:name,...` (the existing `openParam` format). They
  ship as `doctype_js` / `doctype_list_js` in `hooks.py` (a Migrate deploy).

### 7.8 Permissions and safety

- Same capability gate. Every operation runs with the user's own permissions: `create` for creates,
  `write` for updates and deactivations, plus field `permlevel`. `ilL Catalog Publisher` already has
  `write` on all authoring DocTypes, Webflow Product and Category, Item, Item Attribute, Item Group,
  UOM, Brand and Item Price (`portal_staff_permissions.py`). It has **no `delete`**, and D4 decides
  whether that changes.
- No `ignore_permissions` on catalog records (only the receipt and the changeset bookkeeping).
- The diff preview flags **high-impact edits**: records linked by more than N others, published
  products, and changes to naming fields. A per-changeset "requires second approver" switch is
  optional (D9).
- Revert is always available for 90 days, or until a later changeset touches the same records, in
  which case revert produces conflicts.

### 7.9 Performance

- Tier-2 validation sends only changed operations. Today's median full Check is 354 ms for 44
  records, so per-edit validation of a few records should stay under 300 ms.
- No more "list every record of 65 DocTypes" on load (`live_reference`). Explorer counts come from
  `frappe.db.count` per DocType, cached for 60 s.
- Apply: synchronous up to 150 operations (p90 today is 176 records). Larger applies run in the
  background on the `long` queue, with `run_status` polled every second.

---

## 8. Implementation plan

Each work package is one branch and one PR, merged before the next. Deploy type follows
`docs/DEPLOYMENT_RECOVERY_PLAN_2026_09_29.md` §6: DocType JSON or `hooks.py` changes mean Migrate.

### Phase 0: foundation (backend only; the old builder is untouched)

| WP | Deliverable | Deploy | Acceptance |
|---|---|---|---|
| 0.1 Spike (½–1 day) | List and test every `on_update`/`validate` hook on authorable DocTypes under a rolled-back `save()`: Webflow Product compatibility sync, `_top_up_template`, template validators, attribute sync hooks, publication approvals. Confirm `doc.set(table, rows)` keeps child names on v16. Measure `get_meta` for 121 DocTypes | — | A written table: hook → side effect → safe in a transaction? Any blocker gets an owner decision |
| 0.2 `meta.py` | Live schema, cache and invalidation. Pure tests with fake meta and bench tests | Pull | The schema includes production's 21 Item custom fields and the `reqd` property setters (Hero Image, Sublabel) |
| 0.3 `ops.py` + `item_rules.py` | The operation model, `validate_ops` and `order_ops` (with updates), template and product_type rules removed, Item rules (7.6) | Pull | Unit tests reproduce **every** error class in 2.2's table as a tier-2 finding before any insert |
| 0.4 Changeset DocType + `engine.py` | `ilL-Catalog-Changeset`, receipt fields `changeset` and `before_json`, DryRun and Apply with update, deactivate and conflicts. Patch for permissions on the new DocType | **Migrate** | Bench tests: update merge, conflict, all-or-nothing, dependants skipped, receipt survives rollback, no lock on DryRun |
| 0.5 `api.py` | Endpoints from 7.5 except recipes, upload and revert. Added to the CI bench module list | Pull | Contract tests like `tests/portal_unit/test_catalog_builder.py` |

### Phase 1: Studio MVP (covers all three of your complaints)

| WP | Deliverable | Deploy | Acceptance |
|---|---|---|---|
| 1.1 UI shell | `tools/catalog_studio_ui` scaffold, `/catalog-studio` page and guard, explorer, omnibox, tabs, changes bar, autosave, My changesets | Migrate (route in hooks.py) | Open, edit and reload on another browser: the changes are there |
| 1.2 Grid port + states | RecordGrid with Existing/Modified/New states, cell revert, inspector with Used by / Links to | Pull | Flow A in under 60 s on staging data |
| 1.3 Validation and Apply | Tiers 1–2 wired to cells, the diff review, Apply, the results panel, conflict UI | Pull | Flows A and B pass. A deliberate parallel Desk edit to the same field produces a conflict, and to another field a merge |
| 1.4 Desk entry points | Form button and list bulk action → Studio | Migrate | Select 10 specs in the Desk list → Edit in Catalog Studio opens them |

**Exit criteria for phase 1:** you can edit existing records, create a standalone spec, and apply,
all on staging, with receipts. The old builder stays available.

### Phase 2: parity with today's builder

| WP | Deliverable | Deploy |
|---|---|---|
| 2.1 Recipes | `ilL-Catalog-Recipe` DocType. A migration patch loads `catalog-starters.json` and `catalog-examples.json` as built-in recipes. "Save as recipe" | Migrate |
| 2.2 Family graph + Clone | `graph.py` (server port of the clone-model family rules), Open family, Clone family emitting creates | Pull |
| 2.3 Grid power | Generate rows, Find & replace, renames that keep links, Excel paste: ported with their tests | Pull |
| 2.4 Media | Inline Attach uploads (staged, attached on Apply) and the media manifest panel moved over | Pull |
| 2.5 Next steps + publication awareness | Post-Apply panel (Generate Spec, Readiness, Portal preview), and published-product flags in the diff (R23) | Pull |
| 2.6 YAML in/out + draft import | Export and import a changeset. One-time "Import my browser drafts" reads the old `localStorage` keys on the same origin | Pull |
| 2.7 Command Center | The Catalog tab points at the Studio | Pull |

### Phase 3: power features

Revert (R18), background apply and progress beyond 500 (R20), rename an existing record (R19, per D6),
sharing and the "also edited in" hints (R21), bulk "Set field where…" across a filter without loading
rows into the grid (for 1,000+ Items).

### Phase 4: retire the old paths

- `/catalog-builder` redirects to `/catalog-studio`. The old `api/catalog_builder.py` endpoints stay for
  one release, then go.
- Remove the Vercel project and `vercel.json`, `erp-reference.json` (4.3 MB) and `erp_reference.py`,
  the legacy `App.jsx` and `fixtures.jsx` editor, the CSV writer in `tools/fixture_builder`, and the
  starters and examples JSON from the bundle.
- Update `docs/training/11_CATALOG_PRODUCTS_PUBLISHING.md`, `01_COMMAND_CENTER_ORIENTATION.md`,
  `B2B_STAFF_OPERATIONS.md` and the READMEs.

### Rough size

| Phase | Effort (focused sessions) |
|---|---|
| 0 | 4–5 |
| 1 | 4 |
| 2 | 5–6 |
| 3 | 3–4 |
| 4 | 1 |

---

## 9. Testing strategy

- **Pure Python** (`tests/portal_unit`, runs in the `b2b-contracts` CI): ops validation and ordering,
  Item rules, conflict merge logic, revert inversion, live-meta shaping with fake metas.
- **Bench** (`.github/workflows/ci.yml` module list): engine DryRun and Apply, savepoints, conflict
  under a concurrent update, hooks on update (from spike 0.1), permissions (Catalog Publisher can't
  touch what it can't write), receipts surviving rollback.
- **JS** (`node --test`): changeset, diff and conflict models, plus the ported grid, rename and generator tests.
- **Browser** (Playwright, like `tests/erp-browser.mjs`): flows A–D against a local bench.
- **Replay test:** feed the `catalog_json` of the 42 failed production Checks (read-only export) through
  tier 2. Every one should show its error as a finding before Apply. This is the regression suite
  for "Apply passes first time".

---

## 10. Success metrics

Baselines are from section 2.2.

| Metric | Today | Target |
|---|---|---|
| Runs per successful change (Checks + Imports ÷ Imports) | 3.0 | ≤ 1.3 |
| Apply attempts that fail | 17% of Checks | < 5% |
| Edit one field on N existing records | N Desk forms | 1 Apply |
| Create one standalone spec | Not possible | < 1 min |
| Drafts lost to browser storage | Unknown (no server copy) | 0 (all server-side) |
| ERP bundle size | 1.07 MB | ≤ 350 KB |
| Runtimes to maintain | ERP page, Vercel, CLI, legacy editor | 1 |

---

## 11. Decisions (approved 2026-12-12: every recommendation below was accepted)

| # | Decision | Recommendation |
|---|---|---|
| D1 | Name and URL | "Catalog Studio" at `/catalog-studio`; `/catalog-builder` redirects in phase 4 |
| D2 | Build new (`tools/catalog_studio_ui`) or refactor `yaml_builder_ui` in place | **New app folder, porting the pure modules.** The old builder keeps working while the Studio reaches parity, and there's no mode-flag tangle with Vercel/CLI |
| D3 | Drop the "passing Check within 30 min, same hash" gate before Import | **Yes.** Apply validates and commits in one transaction. Keep Dry run as an optional button, and keep the diff confirmation |
| D4 | Delete existing records? | **No hard delete in the MVP. Deactivate only.** Phase 3: allow delete only for records that the same user created through a Studio changeset and that nothing links to |
| D5 | Who gets access | The same as today: `ilL Catalog Publisher` + System Manager. Confirm whether anyone besides you, purchasing@ and Regina should have it |
| D6 | Rename existing records (`frappe.rename_doc` rewrites every link site-wide) | Phase 3, System Manager only |
| D7 | Retire Vercel and the CLI CSV path | Yes, in phase 4, after a month of Studio use |
| D8 | Changeset visibility | Private to the owner by default and shareable. System Managers see all |
| D9 | Second-approver option for high-impact changesets (published products, records linked by more than 50 others) | Optional per changeset, off by default. Publication approvals already protect live Webflow pages |
| D10 | Background apply threshold | 150 operations (just under today's p90 of 176) |

---

## 12. Risks

| Risk | Mitigation |
|---|---|
| Updates fire hooks that inserts didn't (Webflow compatibility sync, template top-up, approvals) | Spike 0.1 before any update code. Hooks that enqueue or call HTTP must run after commit |
| Bulk edits touch published products and trigger many approvals or syncs | Diff preview shows published products (R23). Approval flows are unchanged; Studio never bypasses them |
| Conflicts with simultaneous Desk edits | Field-level `base` / `base_modified` with automatic merge, and `FOR UPDATE` row reads inside the Apply transaction |
| Two tools during the transition confuse users | The Command Center tab switches at the end of phase 2. The old builder shows an "Open in Catalog Studio" banner. Training is updated in phase 4 |
| Live meta is slower than the snapshot | Per-DocType lazy fetch and a cache keyed by meta `modified` |
| Changesets pile up as stale drafts | List view filters, plus a nightly job that flags drafts untouched for 30 days (never deletes them) |
| Revert can't undo side effects outside the database (Webflow publishes, sent emails) | Revert restores ERPNext data only, and the dialog says so. Publication is a separate deliberate step today, and stays one |

---

## Appendix A: evidence queries (read-only, production, 2026-12-12)

- `GET /api/resource/ilL-Catalog-Import?fields=[mode,status,user,product_type,series_name,record_count,…]&limit_page_length=0`
  gave 369 receipts. Counts: Check/Passed 204, Check/Failed 42, Import/Imported 123. Created records: 9,601.
- `GET /api/resource/ilL-Catalog-Import?filters=[["status","=","Failed"]]&fields=[results_json]`
  gave the row-error table in 2.2.
- `GET /api/resource/Custom Field?filters=[["dt","like","ilL-%"]]` gave 191. With `dt = Item`: 21.
  `Property Setter` on `ilL-%`: 79.
- `frappe.client.get_count`: Item 3,562 · ilL-Fixture-Template 293 · ilL-Spec-LED Tape 428 ·
  ilL-Spec-Accessory 329 · ilL-Spec-Profile 153 · ilL-Webflow-Product 140 · ilL-Spec-Lens 87 ·
  ilL-Extrusion-Kit-Template 54 · ilL-Tape-Neon-Template 42 · ilL-Spec-Driver 21 · ilL-Driver-Template 5.

## Appendix B: file map of the current builder (retired in phase 4, see 0.4)

| Piece | Path |
|---|---|
| ERP page | `illumenate_lighting/templates/pages/catalog_builder.{py,html}` |
| Server API | `api/catalog_builder.py` (reference, authoring_schema, record(s), check, import_catalog, history, design_readiness) |
| Shared engine | `catalog_authoring/{catalog,schema,reference}.py`; `api/authoring_contract.py` |
| Media | `api/media_manifest.py` |
| Receipts | `doctype/ill_catalog_import/` |
| Permissions | `illumenate_lighting/portal_staff_permissions.py`; `patches/catalog_builder_permissions.py` |
| UI source | `tools/yaml_builder_ui/src/` (CatalogApp, RecordGrid, models, dialogs, legacy App/fixtures) |
| Built bundle | `illumenate_lighting/public/catalog_builder/catalog-builder.{js,css}` |
| CLI | `tools/fixture_builder/` (`__main__.py`, `catalog.py`, `erp_reference.py`, templates/starters) |
| Command Center tab | `illumenate_lighting/command_center/page/src/55-catalog.js` |
| Plans and docs | `docs/CATALOG_BUILDER_IN_ERPNEXT_PLAN.md`, `CATALOG_BUILDER_ACCELERATORS_PLAN.md`, `CATALOG_BUILDER_ROLLOUT.md`, `training/11_CATALOG_PRODUCTS_PUBLISHING.md` |
