# Catalog Studio: Readiness worklist (plan)

2026-12-15 · status: **built** (D1 modal, D2 four reports on by default with Spec sheet and Website
listing on demand, D3 every record type plus a "Linear fixtures" filter) · for the engineer who maintains it.
Claims about the code were read at HEAD `682bba4`. Paths are relative to the repository root.
Nothing was run on a Frappe site (this container has none), so no load times are measured. See section 7.

Where the build differs from this plan:

- `excluded_templates` stays in the CAD report module: `test_resources_drawing_tools.py` stubs it there.
  `catalog_studio/readiness.py` imports it from the report, as `templates/pages/resources.py` does.
- The Spec sheet and listing labels map to fieldnames inside `readiness.py`, so "jump to field" works
  for them too. `spec_sheet_check` is unchanged.
- The cache is not cleared on the server after Apply. The Studio reads the reports it has open again
  with `refresh=1`.
- The CAD Catalog Readiness report has an "Open the worklist in Catalog Studio" button, shown to
  Catalog Publishers and System Managers. It opens `/catalog-studio?readiness=1`, not a long `?open=` URL.

## 1. What Kevin asked for

A button in the Studio toolbar that lists the records from **every** readiness report, not only the
AutoCAD one. Kevin sees what each record still needs, ticks the ones to work on, and they open in the
Studio grid and inspector. No trip to the Desk.

## 2. What exists today

The readiness reports are separate Desk screens, each with its own loader and row shape.

| Report | Where | What it lists | Row carries a record? | Row carries a field? |
|---|---|---|---|---|
| **CAD Catalog Readiness** (the AutoCAD one) | `report/cad_catalog_readiness/`, `system_design/cad_readiness.py` | Gaps per tape/neon, linear fixture and kit template, profile, control, excluded template | yes (`doctype`, `template`) | yes (`field`) plus `problem`, `fix`, `severity` |
| **Spec Sheet Readiness** | `report/spec_sheet_readiness/`, `spec_sheet_check.check` | Per template, six template types: what stops Generate Spec | yes | no: `missing` and `warnings` are label strings |
| **Fixture Readiness** (Webflow listing) | `report/fixture_readiness/` | Linear Fixture templates: fill in, copy from product, calculated on save | yes (templates only) | no: labels |
| **Spec Submittal Readiness** | `api/submittal_readiness.py` (`build_report`) | Active templates of six kinds missing spec sheet, fillable PDF, mappings | yes (`doctype`, `name`) | yes: `missing` holds fieldnames |
| **Design Readiness** (System Designer) | `system_design/readiness.py` (`build_report`) | Tape, driver, controller and wire specs the designer cannot use | yes (`doctype`, `name`) | yes: `missing` holds ERP fieldnames |
| **Product Readiness** (Webflow Products) | `api/readiness_dashboard.py` (`dashboard`) | Traffic lights per Webflow Product; cells name the record and field to fix | yes | yes |
| Catalog Configurability | `report/catalog_configurability/` | Why a product does not open its configurator | yes | no |

Not in scope: Gallery readiness (galleries are not Studio DocTypes), media warnings and the channel
preflight (`api/product_readiness.py`, per product, expensive; stays a Desk "Preflight").
Catalog Configurability can be added later as another adapter.

The Studio side already has most of what the worklist needs:

- `openRecords(doctype, names)` in `tools/catalog_studio_ui/src/App.jsx` loads records into the grid
  (chunks of 200, one tab per DocType).
- `OpenDialog` in `Explorer.jsx` is the pattern for a checkbox picker that opens selected records.
- `locate(key, field)` and the Inspector's `focus` prop already scroll to and highlight one field.
- `embed-bridge.js` accepts `?open=<doctype>:<name>` (repeatable), so deep links work.
- The toolbar (`top-actions`, App.jsx ~1160) has Changesets, Recipes, Tools ▾, and a `⋯` menu for
  narrower layouts. Dialogs are lazy chunks (`later(load, name)`).
- Every row above names a DocType Studio can edit: templates (`-Template` suffix), `ilL-Spec-*`,
  `ilL-Webflow-Product` and `Item` are all in `meta.authorable_doctypes()`.

## 3. Design

### 3.1 One row shape, one adapter per report

New backend module `illumenate_lighting/illumenate_lighting/catalog_studio/readiness.py`. Each adapter
calls the existing loader (no logic is copied) and returns rows in one shape:

```
{source, severity: error|warning|info, doctype, name, label, family, field, problem, fix}
```

| Source key | Calls | Severity mapping |
|---|---|---|
| `cad` | `cad_catalog.load_data(True, user)` → `build_payload` → `cad_readiness.readiness(payload, data, excluded)` | native |
| `spec_sheet` | `spec_sheet_check.check(doc)` for each template in `TEMPLATE_DOCTYPES` | missing → error, warnings → warning |
| `listing` | `fixture_readiness.readiness(template, listing)` | fill_in → warning, from_product → info ("can be copied"), calculated → info |
| `submittal` | `submittal_readiness.build_report()` incomplete rows | missing → error, notes → info |
| `designer` | `system_design.readiness.build_report()` incomplete rows | missing → error, notes → info |
| `products` | `readiness_dashboard.row_status` cells (loop the keyset pages, or share its batched queries) | fail → error, warn → warning |

Notes for the implementer:

- `excluded_templates()` lives in the CAD *report* module. Move it to `system_design/cad_readiness.py`
  (the report keeps calling it) so the adapter does not import from `report/`.
- The `spec_sheet` and `listing` reports overlap (Hero Image, Dimensions Image, Sublabel, ...). Dedupe
  on `(doctype, name, problem)` and keep the stronger severity, or fold `listing` into `spec_sheet`
  as "Website & spec sheet". Pick one in review; the plan assumes dedupe.
- Keep only rows whose `doctype` is authorable and readable (`frappe.has_permission(doctype, "read")`).
  Check existence with one batched query per DocType, so a stale name never reaches the grid. Rows for
  non-authorable records still show, with a Desk link and no checkbox.
- Verify on a site that every adapter's `name` is the real document name: CAD controls use
  `code or id` (an Item code, which is the Item name because Item autonames from `item_code`), and tape
  rows use `names.get(code, code)`.

### 3.2 Endpoints (in `catalog_studio/api.py`, `require("catalog")`, GET)

- `readiness_sources()` → `[{key, label, description}]`, so the dialog can render chips immediately.
- `readiness(source, refresh=0)` → `{source, rows, generated_at, took_ms, error}`.

One request per source, fired in parallel by the dialog. The list fills in as each returns, a slow or
failing report does not blank the others, and each source's error is shown on its chip. Cache each
source's result for 60–120 s in `frappe.cache()` (same pattern as `COUNTS_KEY`), per user, bypassed by
`refresh=1` (the "Re-check" button and automatically after Apply).

### 3.3 The UI

- **Toolbar button "Readiness"** beside Changesets and Recipes in `top-actions`. Also a
  `MenuItem` in the `⋯` menu (narrow/tablet), a command-palette entry (`paletteCommands`), and a
  `?readiness=1` URL start request. After the first load the button carries a badge with the
  error count.
- **Dialog `ReadinessDialog`** in a new lazy chunk (`ReadinessDialog.jsx`, loaded through
  `later()`), so the main chunk stays inside its 380 KB budget. Pure logic in `readiness-model.js`
  (grouping, filtering, selection), like the other `*-model.js` files, so it is unit-testable.
- **One row per record, not per problem.** A record that fails three reports is one line with a
  report badge per source (`AutoCAD 3`, `Spec sheet 5`, ...) coloured by worst severity. Expanding a
  line lists each problem as `field · problem → fix`. This is what makes "tick it and edit it" work:
  open the record once and see every fix.
- **Filters:** report (multi-select chips with counts, e.g. AutoCAD defaults on), severity, family or
  DocType, text search, "records in 2+ reports". Preset "Linear fixtures" for Kevin's wording.
- **Selection:** checkbox per record, select all visible, per-DocType select. The footer button is
  "Open N selected in Studio" (cap 200, the same `MAX_OPEN` as the rest of the Studio). Records already
  open in the grid show "open" instead of a checkbox.
- **Field jump:** clicking a problem's field opens that record and focuses the field. `openRecords`
  needs an optional `{field}` third argument that passes through to `setSelected({key, field, nonce})`.
  Rows from `spec_sheet` and `listing` have no fieldname yet (labels only), so they just open the record.
- **Staying in the tool:** the dialog closes when it opens records (existing `openRecords` behaviour).
  Selection, filters and loaded rows live in `App` state, so reopening is instant and still shows what is
  left. After a successful Apply, `afterApply` re-fetches with `refresh=1` so fixed records drop off.
  A docked panel instead of a modal is a larger change; see decision D1.
- **Optional:** a "Open in Catalog Studio" button on the Desk CAD Catalog Readiness report that builds
  `/catalog-studio?open=...` from the filtered rows. Works with no Studio change.

## 4. Files to change

| File | Change |
|---|---|
| `illumenate_lighting/illumenate_lighting/catalog_studio/readiness.py` | new: adapters, row shape, dedupe, authorable/exists filter |
| `illumenate_lighting/illumenate_lighting/catalog_studio/api.py` | `readiness_sources`, `readiness` endpoints; clear cache after a run |
| `illumenate_lighting/illumenate_lighting/system_design/cad_readiness.py` | receive `excluded_templates()` from the report module |
| `illumenate_lighting/illumenate_lighting/report/cad_catalog_readiness/cad_catalog_readiness.py` | import it from `cad_readiness` |
| `tools/catalog_studio_ui/src/api.js` | `readinessSources()`, `readiness(source, refresh)` |
| `tools/catalog_studio_ui/src/readiness-model.js` | new: group by record, filter, selection, caps |
| `tools/catalog_studio_ui/src/ReadinessDialog.jsx` | new lazy dialog |
| `tools/catalog_studio_ui/src/App.jsx` | toolbar button, `⋯` item, palette command, state, `openRecords(..., {field})`, refresh in `afterApply` |
| `tools/catalog_studio_ui/src/studio.css` | report badges, severity colours, expandable rows |
| `tools/catalog_studio_ui/src/embed-bridge.js` | optional `?readiness=1` |
| `illumenate_lighting/public/catalog_studio/*` | rebuilt output (see below) |

## 5. Tests

- Python, pure (`tests/portal_unit/test_catalog_studio_readiness.py`, `load_service` pattern): each
  adapter maps a fixture report to the shared shape; severity mapping; dedupe; non-authorable rows are
  kept without being openable; a failing adapter returns an error and not an exception.
- Bench (`catalog_studio/test_catalog_studio.py`): `readiness` requires catalog access and returns only
  records the user can read.
- JS (`tools/catalog_studio_ui/tests/readiness.test.js`, node `--test`): grouping, filters, 200 cap,
  already-open records, selection across filters.
- Browser (`tests/studio-browser.mjs` with `tests/mock-erp.mjs` gaining the two endpoints): open the
  dialog, tick two records, they open as grid tabs, a field click focuses the field.
- **Build:** `npm test`, then `npm run build --prefix tools/catalog_studio_ui`, and commit
  `illumenate_lighting/public/catalog_studio/`. CI (`b2b-contracts.yml`) fails if the committed bundle
  differs from a fresh build. Run `ruff check .` and `ruff format .` on the Python.
- Deploy is code only (no DocType change, no patch), so no Migrate is needed.

## 6. Build order

1. Backend adapters + endpoints + pure tests. CAD first, since that is Kevin's immediate use.
2. `readiness-model.js` + tests.
3. Dialog with the CAD source only, wired into the toolbar. Usable at this point.
4. Add the other adapters one at a time (`submittal`, `designer`, `products`, `spec_sheet`, `listing`).
5. Refresh after Apply, field jump, command palette, `?readiness=1`, browser test, rebuild the bundle.

## 7. Risks and decisions

- **Speed is unmeasured.** `spec_sheet` and `listing` call `frappe.get_doc` for every template;
  `cad` builds the whole payload; `products` queries per page. Time each source on production data
  before step 4. Mitigations are already in the design (per-source requests, 60–120 s cache, progressive
  render). If one is too slow, show it only when its chip is switched on.
- **Spec sheet and listing gaps are labels, not fieldnames**, so no field jump for them. A follow-up can
  make `spec_sheet_check.check` also return fieldnames; it is a small change to one module but touches
  the Generate Spec path, so it is kept out of this work.
- **D1: modal or docked panel.** Recommended: modal that keeps its state (matches every other Studio tool,
  smallest change). A side panel that stays visible next to the grid is nicer for working down a long list
  but needs layout work for the tablet and narrow modes.
- **D2: which reports in the first release.** Recommended: CAD, Submittal, Designer, Products first;
  Spec sheet and Listing after the timing check. Say if you want any left out or Catalog Configurability added.
- **D3: "fixtures".** Read as "every record" (fixtures, tape, kits, profiles, controls), with a
  "Linear fixtures" preset filter. Say if you meant fixtures only.
