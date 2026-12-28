# Pre-Assembled (Vendor) Linear Fixtures: PDR and Implementation Plan

2026-12-18 · branch `claude/vibrant-goodall-6u92tf` · read at HEAD `63918e9` · status: **decisions D1 to D11
accepted (Kevin, 2026-12-18); G1 to G3 settled with Reigine (section 7); WP1 to WP7 built (section 0,
0.1); Phase 2 (WP8 to WP10) not started**

Audience: Kevin for the decisions, Reigine for section 7 (the generator asks), and the engineer (or chat) who
builds it. Paths are repo-relative. `api/`, `portal/` and `doctype/` mean `illumenate_lighting/illumenate_lighting/api/`
and so on. "Reigine's generator" is the n8n `Spec Gen & Webflow Sync` workflow plus the Vercel Puppeteer renderer
(see `docs/GENERATED_SPEC_SUBMITTALS_PDR_2026_12.md`).

**How this was investigated.** I read the fixture template doctype and controller and the listing refresh
(`template_listing.py`, `template_output_options.py`, `template_delivered_lumens.py`, `template_calculations.py`).
I also read `api/configurator_engine.py` and the configured-fixture build chain, plus the five other template
families and their dispatch points. On the generator side I read the spec-sheet chain (`spec_sheet_job.py`,
`spec_sheet_data.py`, `n8n_workflows/lib/spec_sheet_record.js`, `n8n_workflows/lib/ill_format_data_to_inject.js`)
and the generated-submittal resolver (`api/spec_sheet_steps.py`, `portal/packets.py`). For Catalog Studio I read
`catalog_studio/`, `catalog_authoring/`, the recipes format and the readiness worklist. Production was queried
read-only on 2026-12-18 and has **296 fixture templates** and **792 configured fixtures**.
**Not done:** I did not read the generator repo or the Webflow `spec-sheet-templates` pages. I did not open a vendor
data sheet or run anything on staging. Section 7 lists what Reigine needs to confirm.

---

## 0. As implemented: WP1 and WP2 (2026-12-18)

Built on the recommended decisions (all of section 10) and Reigine's answers to G1 to G3 (section 7).

| WP | Built | Where |
|---|---|---|
| WP1 | `build_type` (Built In-House by default, so every existing template keeps it), Power, Line Voltage / Input Voltage, Dimming, SKU Series Code, Lead Time Class, Housing Width and Height, and the Stock Variants table, above the Product Data tab. The in-house build sections (Defaults, Tape Strips, Pricing, Allowed Tape Offerings, Part Number Builder) hide on a Pre-Assembled template. A patch sets any empty Build Type to Built In-House | `doctype/ill_fixture_template/ill_fixture_template.json`, `doctype/ill_child_fixture_stock_variant/`, `patches/set_fixture_build_type.py` |
| WP1 | Validation: no tape offerings; Power required; Variant Codes unique; each active row has a length, Length Code, watts, output, CCT and a max run; one Length Code per nominal length; Finish, Lens, Mounting and Environment must be active Allowed Options; active rows differ in at least one axis; one default (the first active row when none); an Item is a purchase item and used once; a missing Item or MSRP blocks Active and Active + Live templates and warns otherwise; Vendor Part Number read from the Item Supplier row. A Built In-House template may not carry Stock Variants | `template_preassembled.validate`, called from the template's `validate()` |
| WP1 | Engine guard: `_validate_configuration` (every single-segment quote), `validate_and_quote_multisegment`, `get_cascading_options_for_template` and `auto_select_tape_for_configuration` refuse a Pre-Assembled template with one clear message | `api/configurator_engine.py` (`pre_assembled_refusal`) |
| WP2 | Output Options, Delivered Lumens, Stock Lengths (`wattage_specs`, the driver's long table, so `spec_sheet_record.js` already builds `wattage_table`), configurator steps 1 to 7 (no feed steps; Length as coded options) and the specification rows, from the active variants. All labels are managed labels | `template_preassembled.py`; one-line branches in `template_output_options.refresh`, `template_delivered_lumens.refresh`, `driver_wattage_table.refresh`, `TemplateCalculator.calculate_specifications` and `populate_configurator_options`; the Stock Lengths field via `web_listing_schema.py` |
| WP2 | Readiness: Product Readiness checks Stock Variants instead of tape offerings and build maps; the guardrail audit skips the build maps; Fixture Readiness lists Stock Variants as the input of the calculated tables; the spec sheet check needs an active variant and the Stock Lengths table; Catalog Studio maps the new gaps to their fields | `api/product_readiness.py`, `api/guardrail_audits.py`, `report/fixture_readiness/fixture_readiness.py`, `spec_sheet_check.py`, `catalog_studio/readiness.py` |

Delivered Lumens shows each output's **nominal** lm/ft: the average over its stock lengths of delivered
lumens ÷ length in feet, rounded half up to the nearest 10 (G2). Output Options shows the watts per foot (a
range when the lengths differ), the shortest max run and, for Remote fixtures only, the max footage on a 100W
supply.

**Tests:** `tests/portal_unit/test_template_preassembled.py` (44 tests): the schema, every calculation,
every validation rule, the engine guard and the readiness branches, plus a Built In-House template calculating
exactly what one without the field did. The template calculation parity fixture still passes unchanged. The
full suite runs 4,210 tests; the only failures are the 13 that already fail at `63918e9` (label rendering,
`test_parity_registry`, `test_mutation_hygiene`). No new ruff findings.

WP3 to WP7 followed; see 0.1.

---

## 0.1 As implemented: WP3 to WP7 (2026-12-20)

| WP | Built | Where |
|---|---|---|
| WP3 | Reigine's Stock Lengths block on the `linear-fixtures` page (G1): shown when `wattage_table` has columns, Output Options hidden, the picked length highlighted | PR #642 (`n8n_workflows/lib/ill_format_data_to_inject.js`) |
| WP4 | Catalog Studio recipe **N12 Pre-assembled linear family**: purchased Items (Item Group "Pre-Assembled Fixtures", Supplier row) and the Draft template with its Allowed Options and Stock Variants; staff paste the vendor's figures afterwards. The Item Group patch. Studio's Validate no longer asks a Pre-Assembled template for tape offerings (it asks for an active Stock Variant), and the authoring contract asks for Power instead of a profile, stock length and assembled length. "Rebuild part number builder" does nothing on these templates | `tools/catalog_recipes/library/n12-pre-assembled-linear.yaml`, `catalog_studio/builtin/library.json`, `patches/create_pre_assembled_item_group.py`, `catalog_authoring/catalog.py`, `api/authoring_contract.py` |
| WP5 | The stock fixture configurator API (init, cascading, validate: exact match on the active variants with enabled Items); the portal save; the schedule line kind; Add Line; the configure page, form and `IllConfigurator.StockFixture`; the schedule page (name, Pre-Assembled badge, our part number, Configure / Edit Config); reopen; the desk dialog's Pre-Assembled Fixture; the Webflow product page endpoints; the product catalog link | `api/stock_fixture_configurator.py`, `portal/stock_fixture_configuration.py`, `portal/stock_fixture_lines.py`, `portal/line_add.py`, `templates/pages/configure.{py,html}`, `templates/includes/configurator_stock_fixture_form.html`, `public/js/configurator/stock_fixture_steps.js`, `templates/pages/schedule.{py,html}`, `portal/configuration_reopen.py`, `api/desk_configurator.py`, `public/js/desk/dialog/state.js`, `api/webflow_configurator.py`, `api/product_projection.py`, `api/product_catalog.py` |
| WP6 | Generated submittals: a configured line resolves to its fixture template, every step from its Stock Variant row (the stored selections hold only the steps the dealer was asked), the variant code is not read as step codes, and the line summary gives the length, watts each and max run. Packets: our part number, the template backs itself, and the template's spec sheet when no generated sheet applies. CAD leaves the templates out; System Designer and labels treat the lines as accessories | `api/spec_sheet_steps.py`, `portal/packets.py`, `system_design/cad_catalog.py` |
| WP7 | This section; training module 11, lesson 11.7 | docs |

**Decisions taken while building (review these):**

1. **The line is an ACCESSORY line** (D3 said a new line kind). It carries `product_type = "Pre-Assembled
   Linear"`, `fixture_template`, `accessory_item` (the variant's Item) and `variant_selections`
   (`product_category`, selections, part number, variant row, length code and label, Item). Being an
   accessory line, it quotes, orders, prices and shows stock exactly like a configured power supply, and every
   Linear Fixture path skips it. A line counts as Pre-Assembled only while it also has `fixture_template` and
   no `driver_template`, because the other families' writers clear the former but keep `product_type`.
2. **Price.** Quotes price these lines from Standard Selling, like power supplies. Saving a Pre-Assembled
   template writes each active variant's MSRP there (`template_preassembled.sync_selling_prices`), so the
   configurator and the quote agree; customer pricing rules apply on top as usual.
3. **Items must be purchase items and sales items** (WP1 checked purchase only). Quote conversion refuses an
   Item that is not a sales item, so the template now refuses it on save.
4. **A stale configuration is ignored.** When a quote edit changes a line's Item (schedule sync), the stored
   configuration no longer names it, so the line is read as a plain accessory instead of the old variant.
5. **Add Line.** A Pre-Assembled template picked from the Linear Fixture picker becomes a pending
   Pre-Assembled line (Configure on the schedule). A Pre-Assembled Item picked from its Item Group becomes the
   configured line for its variant. Any Linear Fixture link to a Pre-Assembled template opens the stock
   fixture configurator; the linear configurator and the edit-fixture page no longer list these templates.
6. **Webflow product page.** The fixture endpoints answer a Pre-Assembled product with
   `configurator: "stock_fixture"` and the stock fixture endpoints to call; Download Spec Sheet returns the
   template's generated sheet named with the part number.
7. **No `PRODUCTS` entry** in `catalog_authoring/schema.py`: Pre-Assembled is a mode of the fixture template,
   and an entry would require a v2 catalog example and a rehearsal through a configurator.

**Still open:**

- **Rollout.** A site that lists `ill_portal_enabled_families` must add "Pre-Assembled Linear" before dealers
  can configure these fixtures; a site without the list offers them already.
- **The Webflow page script** (`webflow_scripts/`, Webflow side) does not yet switch to the stock fixture
  endpoints when told to; until it does, the website shows the spec sheet download only.
- The portal Add Line modal has no picker of its own for these fixtures (the Linear Fixture picker and the
  Item Group both work); the schedule summary counts them with accessories.
- The legacy Spec Submittal Readiness dry run looks for configured fixtures, so it cannot test these templates.
- Phase 2: WP8 run planner, WP9 System Designer and CAD, WP10 Product Finder facets.

**Tests:** `test_template_preassembled.py` (46), `test_stock_fixture_ordering.py` (23),
`test_stock_fixture_submittals.py` (11), `tests/portal_ui/stock_fixture.test.cjs` (3) and the N12 case in
`tools/catalog_studio_ui/tests/library.test.js`. The full Python suite fails only the 13 tests that already fail
on main; the Node UI suite, the workflow scripts, the template checks, the recipe tests and the Catalog Studio
tests all pass; no new ruff findings.

---

## 1. Summary

We want to sell **fully assembled linear fixtures that a vendor builds**. They come in set lengths, set wattages
and set maximum runs, with a short list of output, CCT and finish options. We still need everything an ilLumenate
linear fixture gets: a Webflow listing, a generated spec sheet from Reigine's generator, filled submittals in
schedule packets, Catalog Studio authoring, and dealer quoting and ordering.

**Recommendation: one template, two halves.**

> Reuse **`ilL-Fixture-Template`** for the product (listing, spec sheet, photometry, certifications, Webflow),
> with a new **`build_type = Pre-Assembled`** mode and a **Stock Variants** table. Each row of that table is
> one orderable vendor SKU: its length, output, CCT, finish, watts, lumens, max run, MSRP and purchased Item.
> On the **order** side, treat it like a driver or controller: the dealer's choices must match exactly one
> variant row, and that row's Item goes on the quote. It never enters the linear configurator engine, never
> becomes an `ilL-Configured-Fixture`, and never gets a BOM or Work Order.

Why this split:

| Half | What the code shows | So |
|---|---|---|
| **Product data** (spec sheet, Webflow, Studio, readiness) | Reigine's generator picks its page and logic by `product_type`, then reads the template's child tables (§3.3). A template with `product_type = Fixture Template` gets the `linear-fixtures` page, fixture tokens and highlight rules for free. Coded length options **already render** (`ill_format_data_to_inject.js:543-544`, "a kit's stock length is an ordinary step") | **Reuse the fixture template.** A new doctype would need a new Webflow spec page, n8n map entries, new Webflow CMS options and about 100 dispatch-site edits (§4, option B) |
| **Ordering** (configure, price, quote, build) | The linear engine is component assembly from end to end: tape offering, cut increment, profile/lens/endcap Items, leader cuts, BOM, Work Order (§3.2). The driver/controller pattern is already "exact match against a variant table, resolve to an existing Item, no configured record or BOM" (`api/driver_controller_configurator.py:1-25`, `api/desk_configurator.py:105-110`) | **Use the catalog-family pattern.** Don't branch the 5,697-line engine |

What the user asked, answered directly:

- **"Can we reuse our linear fixture template and bake this in?"** Yes, for everything except ordering. The
  vendor data goes into a new Stock Variants table on the same template. The tables that are calculated today
  (Output Options, Delivered Lumens, the CCT, Output and Length configurator steps, the managed spec rows) are
  **calculated from the variants** instead of from tape offerings. The spec sheet therefore keeps its single source.
- **"Or is another route more beneficial?"** Not for the product data. A separate doctype costs about as much as
  the LED Sheet family did (about 168 non-test files, 7 doctypes; §4) and puts most of the work on Reigine's side.
  For ordering, though, it *is* a different route: the driver variant pattern, not the linear engine.

---

## 2. Goals and non-goals

### Goals

1. Staff enter a vendor product **once**, mostly by **pasting the vendor's SKU sheet** into Catalog Studio, and
   get a listing, a generated spec sheet and orderable Items.
2. The generated spec sheet uses Reigine's existing `linear-fixtures` page, with at most one new optional block
   (a stock-lengths table).
3. Dealers can add, configure, quote and order these fixtures from the portal, desk configurator and Webflow
   product page. Price comes from the variant, with customer tier discounts applied as today.
4. Filled submittals in schedule packets work (tier 1 in `portal/packets.py`).
5. **No behaviour change for the 296 existing templates.** The new mode defaults off, and every branch is
   keyed on it.
6. Purchasing and stock use plain ERPNext: a purchased stock Item with Item Supplier (vendor part number),
   buying price and Finished Goods availability (`docs/COMPONENT_AVAILABILITY_PDR_2026_12.md`).

### Non-goals (this PDR)

- **Run planning**, meaning "I need 37 ft of cove; pick the stock lengths." That is Phase 2 (§8, WP8). In Phase 1
  the dealer orders SKUs by quantity.
- **System Designer run expansion, CAD symbols and Product Finder facets** for this mode. Phase 2. They should
  skip these lines cleanly in Phase 1 (§6.6).
- Any change to the linear configurator engine beyond one entry guard.
- Multi-segment and group (multi-run) builds for vendor fixtures.
- Labels or travelers. A purchased fixture is received, not built.

---

## 3. Current state (verified at HEAD)

### 3.1 The fixture template is two things in one doctype

`doctype/ill_fixture_template/ill_fixture_template.json` (autoname `field:template_code`; only `template_code`
and `template_name` are required):

| Kind | Fields | Fits a vendor fixture? |
|---|---|---|
| **Listing and spec** | identity and status, `series`, `target_brands`, `product_category`, `display_name`, images, `warranty_years`, `l70_life_hours`, operating temps, `specifications`, `certifications`, `spec_gallery`, `part_no_configurator`, `feed_lengths`, `output_options`, `delivered_lumens`, `photometry`, `photometric_*`, `colorimetry`, documents, `webflow_product`, `diagram_icon`, `exclude_from_cad` | **Yes, as is** |
| **In-house build** | `default_profile_family`, `default_profile_stock_len_mm`, `assembled_max_len_mm`, `leader_allowance_mm_per_fixture`, `tape_strip_*`, `pricing_length_basis`, `price_per_ft_msrp`, `allowed_tape_offerings`, Endcap Style and Power Feed rows of `allowed_options`, `default_profile_spec`, `kit_components`, bend diameters, and the relationship maps keyed on the template (endcap, mounting accessory, leader cable, profile lens) | **No.** Hide these in the new mode |

The validator does **not** require profile, tape or lens (`ill_fixture_template.py:31-36`), so a vendor template
already saves. What goes wrong is the **refresh on save**:

- `template_listing.refresh_template` (`template_listing.py:66-136`) rebuilds Output Options and Delivered Lumens
  from `allowed_tape_offerings` × lens transmission (`template_output_options.py:268-273`, `rows_for :150-175`;
  `template_delivered_lumens.py:81-126`). With no tape offerings they come out empty. **Anything typed by hand
  is wiped on the next save.**
- Spec rows whose label is in `MANAGED_LABELS` (Watts per Foot, Max Run Length, CCT, Dimensions, Output Options,
  Max Footage per 100W, Max Assembled Length, …) are always recalculated (`template_calculations.py:79-150, 560-566`).
- With `auto_populate_configurator` on, configurator steps 1-11 are rebuilt (`template_calculations.py:1773-1852`).
  CCT and Output values come only from tape offerings (`:2349-2355`). Length is always a free
  `__length_metadata__` step from 12 in to `assembled_max_len_mm` (`:2395-2414`). Feed lengths are a hard-coded
  `[2,4,6,8,10,15,20,25,30]` (`:2387-2393`).
- Readiness flags a template with no tape offerings, endcap maps or leader maps (`api/product_readiness.py:44-52,
  294-312`; `report/fixture_readiness/fixture_readiness.py:56-70`; `api/guardrail_audits.py:71,110`).

So **"just use the fixture template as is" does not work.** Every vendor number we care about lives in a table
the save overwrites. The fix is to change *where those tables are calculated from*, not to stop calculating them.

### 3.2 The linear configurator engine assumes component assembly

`api/configurator_engine.py`. Each item below would need a "fixed SKU" branch if we pushed vendor fixtures
through it:

1. `_validate_configuration` (2852-3058) requires finish, lens, mounting, both endcaps, power feed, environment,
   an allowed `tape_offering`, and a tape spec with a cut increment and W/ft (484-520).
2. `_compute_manufacturable_outputs` (3061-3387) and the multisegment twin (1786-2315) do length math:
   `L_tape_cut = floor(L_internal / cut_increment) × cut_increment`, then segments from profile stock length,
   runs from the 85 W cap and voltage drop, and assembly mode.
3. `_resolve_items` (3596-3906) hard-fails without profile, lens, endcap and leader maps.
4. `_select_driver_plan` uses the tape spec's voltage and protocol.
5. `_calculate_pricing` (3931-4182) is base plus $/ft × length.
6. `_create_or_update_configured_fixture` → `api/linear_build.finish` (250-327) builds a cable manifest (throws
   with no leader cuts, 176-181), BOM components, a fulfillment split and an immutable `ILL-CF-<hash>`.
7. `ilL-Configured-Fixture._generate_part_number` (321-458) is hard-coded to
   `ILL-{profile family}-{LED pkg}-{env}-{CCT}-{output}-{lens}-{mount}-{finish}-{length}-{feed}…`, all from the
   tape offering. The parser `portal/part_number.py:60-75` expects that shape.
8. On Sales Order submit, `manufacturing_generator` creates a configured Item, BOM and Work Order.
9. At least 86 files read `configured_fixture` downstream: labels, build points, availability, submittals,
   packets, System Designer, CAD, exports and more.

**Conclusion:** a vendor fixture must not become an `ilL-Configured-Fixture`. One guard at the engine entry
points refuses Pre-Assembled templates with a clear message. Nothing else in the engine changes.

### 3.3 Reigine's generator: what it reads and how it dispatches

1. `spec_sheet_job.generate_spec_sheet` (`:55`) accepts only `TEMPLATE_DOCTYPES` (`:60`) and posts
   `{template_doctype, template_id, brand}` to n8n.
2. n8n calls `spec_sheet_data.get_spec_sheet_data` (`:394`). That returns the payload v2: `context`, the
   template's full `as_dict`, Webflow Product fields and `legacy`.
3. `spec_sheet_record.js` flattens it. Most fields come from the **template's child tables**:
   - `specifications`, `part_no_configurator` (→ `configurator_options`), `certifications`, `spec_gallery`,
     `compatible_power_supplies`
   - `delivered_lumens` (`:99-107`), `output_options` (`:111-126`)
   - **`wattage_specs` → `wattage_table` (`:131-148`)**: a generic long-format table, today filled only by drivers
4. The Webflow page slug is chosen by `product_type` (`spec_sheet_check.py:40-49` `SHARED_PAGES`, and the same
   map in the n8n "Fetch Webflow Template" node). `ill_format_data_to_inject.js` branches on `product_type`
   about 8 times, including fixture tokens and highlight rules.
5. In the Part Number Builder (`ill_format_data_to_inject.js:409-620`):
   - A **free length** renders a text box.
   - **A coded Length step renders as ordinary radio options** (`:543-544`).
   - The Output step is replaced by the Output Options table's columns, labelled `"<code> lm/ft"` (`:535-540`).

So a fixture template whose **child tables are filled correctly** renders on the existing `linear-fixtures` page.
That holds even when the tables come from stock variants instead of tape offerings. The generator has no reason
to know where the data came from.

**Generated submittals** (`api/spec_sheet_steps.py`) resolve each schedule line to its template's
`part_no_configurator` steps, then to the selected codes. That works through `_BUILDS` (`:53`), `_SKU_FIELDS` and
`_VALUE_FIELDS` (`:68-123`), and `_template_for` (`:589-625`). Drivers already resolve from
`variant_selections` (`_DRIVER_SELECTIONS`). A Pre-Assembled line needs the same kind of entry (§6.5).

### 3.4 Catalog Studio

- Any `-Template`, `ilL-Spec-*`, `ilL-Rel-*`, Item or Webflow doctype is authorable automatically
  (`catalog_studio/meta.py:17-48`). **The new child table is editable in Studio with no registration**, including
  "edit a table across records" and the spreadsheet child-table editor (Speed PDR A1/A2).
- **You can paste TSV from Excel** into any grid or child-table grid (`grid-model.js:11`, `sheet-model.js:24`).
  "Generate rows" makes an axes × patterns cross product (PDR `:127`). Files must be YAML or JSON; there is no
  CSV file upload.
- Hard-coded lists that would see the new mode: `catalog_authoring/schema.py:16` `PRODUCTS`,
  `catalog_studio/recipes.py:38` `PRODUCT_LABELS`, `catalog_studio/readiness.py:82` `TEMPLATE_FAMILIES`,
  `catalog_studio/api.py:1385-1392` `TEMPLATE_KINDS`/`FOLLOW_UPS`, and
  `tools/catalog_studio_ui/src/type-rules.js:14-18`.
- No recipe exists for a vendor or pre-assembled product (the library is N1-N11).

### 3.5 The closest precedents

| Precedent | What it shows |
|---|---|
| **Driver / Controller template** (`doctype/ill_driver_template`, `ilL-Child-Driver-Template-Variant`) | A `variants` table where each row has the axes, `variant_code`, `msrp`, `item`, `is_default` and `is_active`. Unique axis tuples are enforced (`ill_driver_template.py:21-75`). Exact match resolves to one row (`driver_controller_configurator.py:258-335, 541-568`). The part number is `ILL-{sku_series_code}-{variant_code}` (`:571-597`). The price is the variant `msrp` (`:599-617`). A derived long table `wattage_specs` is rebuilt on save (`driver_wattage_table.py`) |
| **Extrusion Kit on a schedule** | An **ILLUMENATE** line with `product_type` + template link + `variant_selections` JSON and no configured record (`ill_project_fixture_schedule.py:66-78, 763-795`). It converts to quote rows for existing Items (`create_kit_so_lines`) |
| **COB Tape** | A new mode on an existing template, not a new doctype (`api/configuration_contract.py:28-33`). It still touched about 92 non-test files, because it went through the *configured* family plumbing |
| **LED Sheet** | A fixed-size purchased unit, but modelled as a configured family (bundle Item and BOM). It is the newest family and the most expensive one (§4) |

No `is_purchased`, OEM, pre-assembled, resale or fixed-length-SKU concept exists anywhere in fixture code, docs or
git history. `ilL-Fixture-Type` is unrelated: it is the *other-manufacturer* library for schedules and CAD, which
is spec-only and never priced.

---

## 4. Options considered

| | **A. Fixture Template + Pre-Assembled mode, catalog-style ordering** (recommended) | **B. New `ilL-Pre-Assembled-Fixture-Template` family** | **C. Webflow Product + Item only (no template)** | **D. Fixture template as is, hand-typed tables** |
|---|---|---|---|---|
| Generated spec sheet | Existing `linear-fixtures` page; at most one optional block (§7) | New Webflow spec page, `SHARED_PAGES` and n8n map, format-JS branches, Webflow CMS option (`ill_transform_to_webflow.js:124-135`) | **None.** Generate Spec requires a template (`spec_sheet_data.py:401`, `spec_sheet_job.py:60`) | Breaks: tables wiped on save |
| Filled submittal | One resolver entry | New `_BUILDS`/`_TEMPLATE_FIELDS` entries plus a page with `step_N` radios | Static literature only (`ilL-Item-Literature`) | Breaks |
| Webflow, driver eligibility, readiness, Studio recipes | Work, with branches on the mode | Every list in §3.4 and the roughly 100 dispatch sites the family survey found (web listing schema, hooks loops, desk JS template lists, product projection, Product Finder, CAD, System Designer, …) | Listing only | Readiness fails |
| Ordering | New small resolver (driver pattern) | Same resolver | ACCESSORY line with a plain Item | Engine refuses: no tape offering |
| Risk to the 296 existing templates | Low: default off, every branch keyed on the mode | None | None | None |
| Rough size | **M–L** (§8) | **XL**, much of it on Reigine and n8n | S, but no spec sheet or submittal | — |

**B** is the "clean" option. It would pay the full family cost (LED Sheet: 7 doctypes, about 168 non-test and 71
test files), duplicate about 40 listing fields and their refresh code, and wait on generator work to show any
sheet at all. **C** fails the first requirement. **D** is what staff would do by accident today, and it silently
loses data.

---

## 5. Product requirements

| # | Requirement |
|---|---|
| R1 | A fixture template has `build_type`: **Built In-House** (default; every existing record) or **Pre-Assembled** |
| R2 | In Pre-Assembled mode the form hides the in-house build fields (§3.1) and shows **Stock Variants**, **Vendor and Power**, and **Housing Dimensions** |
| R3 | Each Stock Variant row is one orderable SKU: length, output, CCT, finish (plus optional lens, mounting and environment axes), watts, delivered lumens, max run, MSRP, Item, active and default |
| R4 | Active variants have unique axis tuples, exactly one default, and an enabled Item. Axis values must exist as allowed options (the same rule as drivers) |
| R5 | On save, Output Options, Delivered Lumens, the configurator steps (Series, Output, CCT, Finish, Length, …), the managed spec rows and a stock-lengths `wattage_specs` table are **calculated from the active variants** |
| R6 | Generate Spec produces a correct sheet on the `linear-fixtures` page, and readiness reports Pre-Assembled problems instead of tape and map problems |
| R7 | Portal, desk and Webflow configurators offer only combinations that exist (cascading options), resolve to exactly one variant, and price at its MSRP with tier discount |
| R8 | A configured schedule line converts to one quote row with the variant's Item at the line quantity. No configured record, generated Item, BOM or Work Order is created |
| R9 | Schedule packets get a filled generated submittal (tier 1) for these lines |
| R10 | The configurator engine refuses Pre-Assembled templates with a clear error; no silent partial build |
| R11 | Catalog Studio has a recipe that creates the template, the purchased Items (with vendor part numbers and buying price) and the variant grid from a pasted vendor sheet |

---

## 6. Design

### 6.1 Template changes (`doctype/ill_fixture_template`)

New fields, all `depends_on: eval:doc.build_type=='Pre-Assembled'` except `build_type`:

| Field | Type | Notes |
|---|---|---|
| `build_type` | Select `Built In-House` / `Pre-Assembled` | Default `Built In-House`. Set once; changing it on a template with open quote or order lines warns, like `_validate_tape_strips` does |
| **Vendor and Power** section | | |
| `power_mode` | Select `Integral (Line Voltage)` / `Remote (Low Voltage)` | Drives the power supply steps and `compatible_power_supplies` (D7) |
| `input_voltage` | Link ilL-Attribute-Output Voltage | For Remote: the voltage the driver eligibility query uses |
| `dimming_protocol` | Link ilL-Attribute-Dimming Protocol | |
| `sku_series_code` | Data | Our part-number prefix (as on drivers) |
| `lead_time_class` | Link | Template-level default |
| **Housing Dimensions** section | | |
| `housing_width_mm`, `housing_height_mm` | Float | Feed the managed "Dimensions" spec row in place of `default_profile_spec` |
| **Stock Variants** section | | |
| `stock_variants` | Table `ilL-Child-Fixture-Stock-Variant` | See 6.2 |
| `wattage_specs` | Table `ilL-Child-Driver-Wattage-Spec`, read-only | **Reuses the driver's long-format child doctype**, so `spec_sheet_record.js:131-148` already flattens it into `wattage_table` |

`allowed_options` keeps its existing types for Finish, Lens Appearance, Mounting Method and Environment Rating. It
gains **no** CCT or Output rows. Those come from the variants, as they come from tape offerings today.

### 6.2 `ilL-Child-Fixture-Stock-Variant` (new child doctype)

One row = one orderable vendor SKU.

| Field | Type | Req | Notes |
|---|---|---|---|
| `is_active`, `is_default` | Check | | |
| `variant_code` | Data | ✓ | Our code; the part number is `{sku_series_code}-{variant_code}` (D6), for example `LIN-LNC-SW-20-30K-200-120V-SV-48` |
| `nominal_length_in` | Float | ✓ | The orderable length shown to dealers ("48") |
| `actual_length_mm` | Float | | Real overall length for drawings and run math |
| `length_code` | Data | ✓ | The Length step code on the sheet ("4" or "48") |
| `output_level` | Link ilL-Attribute-Output Level | ✓ | Express vendor outputs as lm/ft levels; the sheet labels them "lm/ft" (§7) |
| `cct` | Link ilL-Attribute-CCT | ✓ | |
| `cri` | Link ilL-Attribute-CRI | | |
| `finish` | Link ilL-Attribute-Finish | | Axis only if the template offers more than one |
| `lens_appearance`, `mounting_method`, `environment_rating` | Link | | Optional axes, same rule |
| `fixture_watts` | Float | ✓ | Watts for this fixture |
| `delivered_lumens` | Float | | Lumens for this fixture |
| `max_run_qty` | Int | | Fixtures per feed (daisy chain) |
| `max_run_ft` | Float | | When the vendor states feet. One of the two is required |
| `weight_kg` | Float | | |
| `msrp` | Currency | ✓ | List price, as on drivers |
| `item` | Link Item | ✓ | Purchased stock Item; vendor part number lives on its Item Supplier row |
| `supplier_part_no` | Data, read-only | | Fetched from the Item for display |

Validation (controller, modelled on `ill_driver_template.py:21-75`):

- Axis tuples are unique among active rows.
- There is exactly one default.
- Each axis value is an active allowed option, or for CCT/Output a valid attribute.
- The Item is enabled and `is_purchase_item`.
- `max_run_qty` or `max_run_ft` is set.

**Data lives on the row, not on a new `ilL-Spec-*`** (D5). A vendor SKU belongs to exactly one template, and one
grid is what staff paste into.

### 6.3 Calculated tables in Pre-Assembled mode

One branch at the top of each refresh: `if template.build_type == "Pre-Assembled": rows = preassembled.rows_for(...)`.
All the new logic goes in one module, `template_preassembled.py`, so the existing code paths are untouched.

| Table | Built In-House (today) | Pre-Assembled |
|---|---|---|
| `output_options` (`template_output_options.refresh`) | tape × lens | One column per output level. **Fixture Wattage** = the per-foot figure when watts/ft is constant across lengths (shown as "x.x W/ft"), else the range "10–40 W". **Max Run Length** = from `max_run_ft`, or `max_run_qty` × the longest length. **Max Footage per 100W** = blank for Integral, calculated for Remote |
| `delivered_lumens` (`template_delivered_lumens.refresh`) | tape × lens transmission | Nominal lm/ft per output level: lumens ÷ length for each stock length, averaged and rounded half up to the nearest 10 (G2), in the column of the variant's lens (else the template's one lens) |
| `part_no_configurator` steps (`template_calculations`) | steps 1-11, tape-driven | Series · Output · CCT · Finish · (Lens / Mounting / Environment if offered) · **Length as coded options** from the distinct `length_code`s · Power supply (Remote only). No feed-length steps unless D-later |
| Managed spec rows | tape / profile | Watts (range), Max Run, CCT list, Output list, Finish list, Dimensions from housing fields, Input Voltage, Dimming |
| `wattage_specs` (new on fixture) | — | Section `Specifications`, one column per length ("2 ft", "4 ft", …), with rows "Wattage (\<output\>)", "Lumens (\<output\>)" and "Max Run (\<output\>)" |
| `compatible_power_supplies` | driver eligibility from tape | Remote: driver eligibility with `input_voltage` (`ilL-Rel-Driver-Eligibility.template_type` already allows Fixture Template). Integral: empty, with the sheet showing "Integral driver" |

Each row keeps `is_calculated = 1`, so readiness and the "computed, never typed" rule stay true.

### 6.4 Ordering: resolver, line kind, conversion

**Resolver:** a new module, `api/stock_fixture_configurator.py`, modelled on `driver_controller_configurator.py`:

- `get_init`, `get_cascading_options` (only combinations that exist among active, enabled variants) and
  `validate_configuration`. Validation returns `{variant_code, item_code, part_number, msrp, tier_price,
  fixture_watts, max_run, selections}`.
- Pricing: variant `msrp`, then the customer tier through the existing `pricing_utils`.
- Stock: `item_availability` for the Item, as drivers use `_stock`.
- **Engine guard:** `configurator_engine.validate_and_quote*` and the cascading APIs throw
  `"<template> is a Pre-Assembled fixture: configure it by stock variant"` when `build_type == "Pre-Assembled"`.

**Schedule line kind (D3):** a new `product_type` option **`Pre-Assembled Linear`**, with `fixture_template` and
`variant_selections` (JSON, the shape kits and drivers use) and `accessory_item` (= the variant Item):

- `is_unconfigured` gains `if line.product_type == "Pre-Assembled Linear": return not line.get("variant_selections")`.
- The schedule → quote converter gains a branch before the Linear Fixture branch. It appends one row with
  `item_code = variant item`, `qty = line.qty`, rate = resolved tier price, and the description from the variant.
  Nothing is built.
- Because the line kind is separate, every existing `product_type == "Linear Fixture"` path skips these lines
  cleanly. Nobody reaches for a `configured_fixture` that isn't there.
- `portal/line_fields.py` `LINE_PRODUCT_FIELDS` and `api/configuration_contract.py` `FAMILY_ALIASES` gain the kind.
  `portal/rollout.py` gates it per site, so we can pilot on staging.

**Entry points:**

- Portal `configure.py` + a small `public/js/configurator/stock_fixture_steps.js`. The generic step renderer that
  drivers and controllers use (`driver_controller_steps.js`) is the starting point.
- The desk configurator adds the kind to `CATALOG_PRODUCT_TYPES` (`desk_configurator.py:107-115`, `state.js:77-81`).
- In `webflow_configurator.py:570-612`, a fixture template with `build_type == "Pre-Assembled"` dispatches to the
  new resolver instead of the engine.
- Portal Add Line: when the picked fixture template is Pre-Assembled, the line kind flips to `Pre-Assembled Linear`.

### 6.5 Submittals and packets

- `api/spec_sheet_steps.py`: add a `_STOCK_FIXTURE_SELECTIONS` map (option type → `variant_selections` key), in the
  same style as `_DRIVER_SELECTIONS`. `_template_for` resolves `fixture_template` for the new line kind.
  `selections()` reads the codes, including `length_code`, from the stored variant.
- `portal/packets.py`: add the line kind to `_TEMPLATE_FIELDS`, so tiers 1/2/3 apply unchanged.
- The packet Issue Log counts these lines like any other family.

### 6.6 Systems that skip the mode in Phase 1 (by design)

System Designer (`system_design/expansion.py` serializes only configured builds), CAD
(`system_design/cad_catalog.py` covers only Tape/Fixture/Kit templates, keyed on profile specs), Product Finder
(`portal/product_finder/facts.py`), labels, build points and groups. Two things must hold:

1. Each of these skips a `Pre-Assembled Linear` line or Pre-Assembled template **without an error**. WP6 adds one
   test per system for this.
2. CAD and System Designer support is WP9 (Phase 2).

### 6.7 ERPNext Items and purchasing

Catalog Studio creates one Item per variant at authoring time (D10), using the existing `item_rules.py` rules:

- `item_group` **Pre-Assembled Fixtures** (new, under Products). **Its name must not contain "linear fixture"**:
  `api/portal.py:663-665` routes Item Groups by that substring.
- `is_stock_item = 1`, `is_purchase_item = 1`, `is_sales_item = 1`, no BOM.
- An `Item Supplier` row (vendor and `supplier_part_no`), an `Item Price` on Standard Buying (vendor cost) and on
  Standard Selling (MSRP, mirrored from the variant).
- Purchasing, inbound shipments and Finished Goods availability need no change.

---

## 7. What we need from Reigine's generator

**Settled with Reigine, 2026-12-18:**

- **G1 accepted, with two additions.** The `linear-fixtures` page gets a Stock Lengths block, hidden by
  default; the page script shows it when `wattage_table` has columns, as the driver sheet does. Only
  Pre-Assembled templates fill `wattage_table`, so our own fixtures' sheets do not change. When it shows, the
  script hides the Output Options section (`#output-options`); the Part Number Builder still reads the Output
  Options columns for the Output step. Delivered Lumens stays (nominal lm/ft per output; Stock Lengths has the
  exact lumens per fixture). On a filled submittal the picked length's column is highlighted, which needs a
  Length highlight rule for fixtures and Length tags on the Stock Lengths columns. Work: the Webflow block and
  about a dozen lines in `ill_format_data_to_inject.js` (WP3).
- **G2 declined.** Vendor outputs are numeric lm/ft levels (D11). Each output's lm/ft is the average of its
  lengths' lm/ft rounded to the nearest 10 and shown as nominal (390, 410 and 420 average 407, shown as 410).
  The generator's four lm/ft assumptions (the Output step label, the Output Options headers and "(lm/ft)"
  title, the Delivered Lumens highlight) then hold unchanged. Open: where the sheet says "nominal" (WP3).
- **G3 confirmed from the code.** The fixture highlight rules and `fixture_tokens` read the CCT, Lens,
  Mounting, Finish, Environment and Output steps; a missing step gives no tags and no error. With no feed steps
  the builder adds no feed blocks. A coded Length step is an ordinary radio step with a `step_N` radio. On our
  side (WP6), `spec_sheet_steps.py` passes the variant's `length_code` as the Length selection, and the
  packet's `line_summary` box takes the length, watts and max run from the picked variant.

The original asks:

The design needs **no generator change to produce a usable sheet**. Three small asks make it a good one:

| # | Ask | Why | If declined |
|---|---|---|---|
| G1 | On the `linear-fixtures` page, render `wattage_table` (already in the record, `spec_sheet_record.js:131-148`) as a **"Stock Lengths"** block when it has columns | The per-length watts, lumens and max-run table is the core of a vendor fixture's sheet | Put the figures in `specifications` rows (they render today), but they read worse |
| G2 | In `ill_format_data_to_inject.js:535-540`, skip the `"<code> lm/ft"` relabel when the template is Pre-Assembled (add `build_type` to the record), or confirm our outputs will always be lm/ft levels | Vendor outputs may be named levels ("Standard", "High") | We express vendor outputs as lm/ft output levels (D11) |
| G3 | Confirm the fixture highlight rules and `fixture_tokens` (`:162-169`) cope with a step set with no feed or endcap steps and a coded Length step | Filled submittals select radios by step | Test on staging (WP3) and adjust the step set |

Everything else is ours: `get_spec_sheet_data` already sends the full template `as_dict`, which includes the new
fields.

---

## 8. Work packages

Sizes: S ≤ 1 day, M 2–4 days, L about a week. Order is as listed; WP1-WP3 are the critical path to "a vendor
product with a spec sheet".

### WP0. Pilot data and decisions (S) **[blocks all]**

Pick one real vendor product line. Get its SKU sheet (lengths, outputs, CCTs, finishes, watts, lumens, max run,
cost, vendor part numbers), its IES files and its certification files. Settle the decisions in section 10. Save the
SKU sheet under `tests/fixtures/preassembled/` as the shared test fixture.

### WP1. Template mode and Stock Variants (M)

- The doctype JSON changes (6.1), the new child doctype (6.2), and a patch that sets `build_type = Built In-House`
  on all existing templates.
- Controller validation (6.2), and `depends_on` to hide the in-house fields.
- The engine entry guard (R10).
- **Tests:** existing templates are unchanged (a snapshot of `output_options`, `delivered_lumens` and
  `part_no_configurator` for three real templates before and after), plus the variant validation rules.

### WP2. Calculated tables from variants (M)

- `template_preassembled.py` (6.3), with one-line branches in `template_output_options.refresh`,
  `template_delivered_lumens.refresh`, `template_calculations` (steps and managed specs) and
  `driver_wattage_table` (generalized, or a sibling for fixtures).
- Readiness branches: `product_readiness.py`, `fixture_readiness.py`, `guardrail_audits._audit_template`, and
  `catalog_studio/readiness.py`. Pre-Assembled templates are checked for variants, Items, photometry and
  housing dimensions instead of tape offerings and maps.
- **Tests:** rows from the WP0 fixture, plus a save → edit → save round trip that wipes nothing.

### WP3. Spec sheet end to end (S–M, with Reigine)

- Generate Spec for the pilot on staging. Read the PDF and confirm the steps, the coded Length radios, Output
  Options, Delivered Lumens, certifications and photometry.
- Raise G1-G3 with Reigine. Add a `tests/fixtures/spec_sheets/` real-sheet fixture and a contract-test case,
  as the generated-submittals WP0 did.

### WP4. Catalog Studio (M)

- Recipe **N12 "Pre-assembled linear family"** (Steps format 3, `tools/catalog_recipes/library/`). It asks for
  inputs (vendor, series, code, lengths, outputs, CCTs, finishes, power mode). It then creates the Items, the
  template and the variant grid with `for_each` over the axes, using `variant_code`/`item_code` patterns. Staff
  then **paste the vendor sheet's columns** (watts, lumens, max run, MSRP, cost, vendor part number) into the
  variant grid, and press Apply.
- Register the mode in `PRODUCTS` / `PRODUCT_LABELS` / `TEMPLATE_FAMILIES` / `FOLLOW_UPS` (calculations after
  apply) / `TYPE_RULES` (required variant columns), and add the `builtin/examples.json` example.
- Rerun the `catalog_studio_builtin_recipes` patch line.

### WP5. Ordering (L)

- The resolver API (6.4), the new schedule line kind, `is_unconfigured`, the converter branch, and `line_fields` /
  `FAMILY_ALIASES` / rollout gating.
- Portal steps module, desk configurator catalog kind, Webflow configurator dispatch.
- **Tests:** cascading options only offer existing combinations; exact match; a disabled Item drops its variant;
  tier pricing; schedule → quotation creates one Item row and no build records; the line kind round-trips through
  line edit, drafts and reopen.

### WP6. Submittals, packets and clean skips (M)

- The `spec_sheet_steps` entries and the `packets` template field (6.5), plus a tier-1 packet test.
- A "skips cleanly" test for each system in 6.6.

### WP7. Docs and training (S)

Fill in an "As implemented" section in this doc, a staff how-to ("add a vendor fixture in Catalog Studio"), and a
training module addendum.

### Phase 2 (separate PDRs when wanted)

- **WP8. Run planner:** requested run length → a mix of stock lengths within a tolerance, split into feeds by
  max run, with watts per feed → driver plan for Remote.
- **WP9. System Designer and CAD:** a `stock_fixture_build` serializer, and CAD symbols from housing dimensions.
- **WP10. Product Finder facets** for the mode.

### Rough size

Phase 1 (WP0-WP7) is about **3–4 weeks** for one engineer, plus Reigine's time for G1-G3. For comparison, option B
starts at the LED Sheet footprint and blocks on a new generator page.

---

## 9. Test and acceptance plan

| Scenario | Expected |
|---|---|
| Save any of the 296 existing templates after WP1 and WP2 | Byte-identical `output_options`, `delivered_lumens`, `part_no_configurator` and managed specs |
| Paste the pilot SKU sheet into the N12 recipe and apply | Template, N Items (with supplier part numbers and buying/selling prices) and N active variants; readiness clean |
| Edit one variant's watts and save | Output Options, the stock-lengths table and the spec rows update; nothing typed elsewhere is lost |
| Generate Spec for the pilot | `linear-fixtures` page; coded Length radios; correct Output, CCT and Finish options; stock-lengths block (with G1) |
| Configure in the portal: 4 ft, High, 3000K, Black | Exactly one variant; MSRP and tier price shown; stock shown |
| Pick a combination that doesn't exist | It is never offered (cascading); a direct API call fails with "no matching variant" |
| Call the linear engine with the pilot template | A clear refusal (R10) |
| Schedule with 3 Pre-Assembled lines → quotation | 3 Item rows at tier price; no `ilL-Configured-Fixture`, Item, BOM or Work Order created |
| Packet for that schedule | Tier-1 filled generated sheet for each line; correct radios highlighted |
| System Designer, CAD, labels and Product Finder on that schedule | No errors; the lines are listed as not supported yet where the system shows lines |

Commands: `python -B -m unittest discover -s tests/portal_unit` and `ruff check .` before each commit.

---

## 10. Decisions (all recommendations accepted, Kevin, 2026-12-18)

| ID | Question | Recommendation |
|---|---|---|
| D1 | Reuse `ilL-Fixture-Template` with a mode, or a new template doctype? | **Reuse with `build_type = Pre-Assembled`.** The spec sheet, Webflow, Studio, readiness and driver eligibility come for free; a new doctype costs a family's worth of plumbing plus generator work |
| D2 | Order vendor fixtures through the linear engine / `ilL-Configured-Fixture`, or the driver-style variant resolver? | **Variant resolver.** The engine and the build chain are component assembly from end to end, and v2 builds are immutable, engine-made records |
| D3 | Schedule line kind: reuse `Linear Fixture` or add `Pre-Assembled Linear`? | **Add `Pre-Assembled Linear`.** Existing `Linear Fixture` code assumes a `configured_fixture`; a separate kind makes each new branch explicit and every old one skip cleanly |
| D4 | One variant row per orderable vendor SKU, or a lengths × options matrix? | **One row per SKU.** That is what we buy and stock; Studio's "Generate rows" and TSV paste make the grid fast to fill |
| D5 | Vendor figures on the variant row, or a new `ilL-Spec-*` per SKU (driver style)? | **On the row.** A SKU belongs to one template; one grid to paste into |
| D6 | Part number shown to dealers: ours (`{sku_series_code}-{variant_code}`) or the vendor's? | **Ours**, with the vendor's on Item Supplier. It keeps the vendor private and the submittal codes stable. **Changed 2026-12-28 (owner):** it starts with `LIN-` (pre-made lengths, pre-assembled by a vendor), not `ILL-` (tape and extrusions we assemble as a custom fixture). SKU Series Code holds the whole prefix, `LIN-` included (`LIN-LNC-SW`), so the part number equals the Item code; readiness reports a code without it |
| D7 | Power: are the first vendor products integral (line voltage) or remote low voltage? | **Owner input needed.** The design supports both through `power_mode`; Remote uses the existing driver eligibility |
| D8 | Run planner in Phase 1? | **No.** Phase 1 orders SKUs by quantity; WP8 later |
| D9 | Ask Reigine for the stock-lengths block (G1)? | **Yes.** Decided with Reigine, 2026-12-18: yes, and the Output Options table is hidden when the block shows |
| D10 | Create Items at authoring time or on first order? | **At authoring**, because purchasing, stock and Item Price need them before anyone orders |
| D11 | Express vendor outputs as lm/ft output levels? | **Yes.** Decided with Reigine, 2026-12-18: G2 is declined. Each output's lm/ft is the average across lengths, rounded to the nearest 10 and shown as nominal. It keeps the sheet's Output step and the Output Options table consistent with our own fixtures |

**Business questions (WP0):** Which vendor and product line first, and how many SKUs? Does the vendor allow our
part numbers and branding on the sheet? Are lengths nominal or actual? Do we stock or drop-ship (this affects the
Finished Goods warehouse and lead time)? Does warranty pass through? Do we need CAD symbols before launch?

---

## 11. Risks

| Risk | Mitigation |
|---|---|
| A branch in the refresh path changes an existing template's tables | Every branch keyed on `build_type`; WP1 snapshot test over real templates |
| Some code path assumes every fixture template has tape offerings and crashes on a Pre-Assembled one | Engine guard; readiness branches; WP6 "skips cleanly" tests; per-site rollout gate |
| Item Group naming routes vendor Items into the fixture picker | Group named "Pre-Assembled Fixtures" (no "linear fixture" substring, `api/portal.py:663-665`), with a test |
| The vendor sheet's numbers drift from what ships | Variant rows are the single source; the Studio changeset is the audit trail; re-paste and Apply updates in place |
| Dealers expect to type a run length | Phase 1 UI shows the stock lengths and max run clearly; WP8 run planner |
| Generator page assumptions (lm/ft labels, step set) | G2/G3 with Reigine; WP3 real-sheet contract test |
| SKU count explodes (lengths × outputs × CCTs × finishes) | Only active SKUs are rows; inactive ones are kept but hidden; cascading options read only active rows |

---

## 12. Handoff prompt (for the next chat)

> Read `docs/PRE_ASSEMBLED_LINEAR_FIXTURES_PDR_2026_12.md`; sections 0 and 0.1 list what is built (WP1 to
> WP7) and what is still open. Phase 2 is next, each as its own PDR: WP8 run planner (a requested run length
> to stock lengths and feeds), WP9 System Designer and CAD, WP10 Product Finder facets. Pre-Assembled lines
> are ACCESSORY lines read through `portal/stock_fixture_lines.py`; never route them through
> `configurator_engine.py` or create `ilL-Configured-Fixture` records for them. Run
> `python -B -m unittest discover -s tests/portal_unit`, `node --test tests/portal_ui/*.test.cjs` (after
> `python -B tools/check_portal_templates.py`) and `ruff check .` before each commit.

## Appendix: key files

| Area | Files |
|---|---|
| Template | `doctype/ill_fixture_template/ill_fixture_template.{json,py}`, `template_listing.py`, `template_output_options.py`, `template_delivered_lumens.py`, `template_calculations.py`, `driver_wattage_table.py` |
| Engine (guard only) | `api/configurator_engine.py`, `api/linear_build.py`, `doctype/ill_configured_fixture/ill_configured_fixture.py` |
| Variant precedent | `doctype/ill_driver_template/ill_driver_template.py`, `api/driver_controller_configurator.py`, `public/js/configurator/driver_controller_steps.js` |
| Schedule and quote | `doctype/ill_child_fixture_schedule_line/*.json`, `doctype/ill_project_fixture_schedule/ill_project_fixture_schedule.py`, `portal/line_fields.py`, `portal/line_add.py`, `api/configuration_contract.py`, `portal/rollout.py`, `api/desk_configurator.py`, `api/webflow_configurator.py`, `templates/pages/configure.py` |
| Spec sheet | `spec_sheet_job.py`, `spec_sheet_data.py`, `spec_sheet_check.py`, `n8n_workflows/lib/spec_sheet_record.js`, `n8n_workflows/lib/ill_format_data_to_inject.js` |
| Submittals | `api/spec_sheet_steps.py`, `portal/packets.py`, `docs/SPEC_SHEET_FORM_CONTRACT.md` |
| Readiness | `api/product_readiness.py`, `report/fixture_readiness/fixture_readiness.py`, `api/guardrail_audits.py`, `catalog_studio/readiness.py` |
| Catalog Studio | `catalog_studio/{api,meta,recipes,readiness,item_rules}.py`, `catalog_authoring/schema.py`, `tools/catalog_studio_ui/src/type-rules.js`, `tools/catalog_recipes/library/`, `docs/CATALOG_STUDIO_RECIPES_FORMAT_3.md` |
