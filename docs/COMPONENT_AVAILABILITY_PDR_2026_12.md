# Component Availability ("Can We Build It?"): PDR and Implementation Plan

2026-12-03 · branch `claude/epic-meitner-llpaj3` · status: **WP 7.0–7.4 and the WP 7.6 schedule adapter
implemented** (decisions D1–D10 approved as recommended). WP 7.5 step 1 (Production Board and order
stages) is built behind a switch that defaults to the current rule, for the parallel run (section 14).
The purchasing and warehouse boards are still to do. See "Deviations from this plan" below and sections
11–14 "As implemented".

Audience: the engineer (or chat bot) who implements this, and Kevin for the decisions in section 10.
Claims about current code were read at HEAD `1a6fa62`; file paths are repo-relative and the `api/`,
`portal/`, `doctype/` prefixes mean `illumenate_lighting/illumenate_lighting/api/` and so on. Claims about
live data were read (GET only) from production and staging on 2026-12-03. ERPNext behaviour was read
from the `version-16` branch source, matching the sites (Frappe/ERPNext 16.61.0). No tests were run for
this investigation.

---

## Deviations from this plan (WP 7.0–7.6)

Sections 2–10 are the plan as approved. The build differs from it in these places; section 11 says what
was built.

### Spike results (WP 7.1)

| # | Question | Result |
|---|---|---|
| a | `reserved_stock` vs `reserved_qty` on v16 | `reserved_stock` (Stock Reservation Entries) is a subset of `reserved_qty`, so it is not subtracted again. Production has no Stock Reservation Entries today. |
| b | Native "Request for Raw Materials" and group bundles | `get_work_order_items(for_raw_material_request=1)` reads `packed_items`, so packed run Items are included. The MR rows carry `sales_order`. |
| c | Calling it from our own button | `frm.cscript.make_raw_material_request()` works from a custom button; no fallback builder needed. |
| d | Do quote rows carry `ill_bom`? | Yes for configured rows. One staging row (RA01) pins an RA04 BOM. The engine flags `pinned_bom_other_item` and uses the item's default BOM instead. |
| e | Production shape | The largest open Sales Order checked has 70 lines. No performance budget test yet (WP 7.5). |

### Design changes

1. **Settings shape.** One child table, `availability_warehouses` (`ilL-Child-Availability-Warehouse`:
   `warehouse` + `role` = Stock / Finished Goods), replaces the two Table MultiSelect fields. There is
   no `availability_company` field. Settings rows name warehouses directly. The company, from site
   config `ill_portal_stock_company` or "ilLumenate Lighting", is only used by the legacy `ilL-Stores`
   fallback. The fields live in the doctype JSON. Patch `seed_availability_warehouses` fills Stores →
   Stock and Finished Goods → Finished Goods when the table is empty.
2. **Patches.** Two patches replace the planned `add_availability_settings` /
   `add_availability_panel_fields`:
   - `seed_availability_warehouses`.
   - `add_availability_fields`: the panel, the kit fields and the 5.7 persisted fields, all in one.
3. **Placement.** The panel is an "Availability" **section** directly under the line power panel, not
   a Tab Break. It loads on form refresh rather than on tab show, cached per document version
   (`modified`), and has a Refresh button.
4. **Line statuses.**
   - There is no `partial` status. Every line instead carries `units_ready` ("N of M ready now"), and
     its status is that of its worst component.
   - New line statuses: `in_production` (covered by a started Work Order) and `untracked` (nothing on
     the line keeps stock).
   - A **plain stock line** covered by its own free stock is `in_stock`, not only lines covered by
     finished stock. A plain line that needs a sub-assembly made (e.g. black profile from silver)
     stays `buildable`.
5. **Work Orders.**
   - Structure does not swap the BOM path for Work Order Item rows.
   - For a composite node, started Work Orders (In Process, or with material transferred) for this
     order cover demand first (status `in_production`).
   - This order's **not-started** Work Orders' component reservations are added back as own
     reservations. A started Work Order keeps its parts, because it already covers its Item.
   - Open Work Orders (Not Started / In Process) for other orders are supply for their
     `production_item`.
6. **Sub-assemblies.** Every leaf with its own default BOM carries a `make_from` recipe, used only when
   the leaf is short. The result is the same as the planned lazy explosion. The depth cap is 4, not 3
   (group → run → profile → sub-assembly).
7. **Own reservations are scope-checked.** Only rows (and Work Order component source warehouses) in a
   Stock warehouse are added back. A line shipping from another warehouse can then never free stock
   that other orders hold in Stores.
8. **Pulled forward from WP 7.4.**
   - The 5.7 persisted fields, written whenever a submitted Sales Order's panel loads (in `desk.py`;
     there is no separate `persist.py`).
   - The "Request missing materials" button (native, submitted SO only).
9. **Deferred.**
   - To WP 7.5: the `production_board.incoming_purchases` adapter, the `free + supply ≈ projected_qty`
     reconciliation test and the `frappe.cache` BOM cache. Structure loads are batched per level
     today.
10. **Kit stamping.** Kit rows are stamped in two places, `create_kit_so_lines` and the desk catalog
    dialog (`desk_configurator._build_catalog_line`). Both use `structure.kit_stamp`. The key is the
    schedule line name or a random 10-hex string.
11. **Supply filters.**
    - MRs: status not Stopped/Cancelled, and only rows with `stock_qty − ordered_qty > 0`. This also
      drops Ordered/Received rows and rows whose `ordered_qty` is in a different UOM.
    - Work Orders: Not Started / In Process.
12. **Release audit.** `portal/release_audit.inventory()` reports `availability_scope` next to the
    legacy `ilL-Stores` check.
13. **Reservation add-back follows ERPNext exactly** (`stock_balance.get_reserved_qty`, v16):
    - On Hold and Closed orders reserve nothing, so nothing is added back for them.
    - Rows delivered by the supplier are skipped.
    - Packed items whose code equals their parent are skipped.
14. **The "after open orders" basis is called `queue`** and covers *every* open order, not only those
    due earlier.
    - Lines from all open orders are allocated together by line due date, so a target order's
      result is identical whether it comes from the panel or the 15-minute job.
    - Quotes, drafts and held orders go after every open order.
    - Each order claims the POs, MRs and Work Orders earmarked for it, and never another order's.
15. **Open Sales Orders default to the queue basis** in the panel, and only queue results are kept on
    the order. Quotations and drafts default to `free`. A switch in the panel changes basis. This way
    the kept status, the report, the dashboard indicator and the panel's first view always agree.
16. **Refresh triggers.** Beyond the planned ones, `Material Request` and `Stock Reconciliation`
    changes now queue `order_stage.refresh_all`. An availability failure is logged and never stops
    the stage sweep.
17. **The report shows no short-parts column.** It reads only the kept fields (one query); the parts
    are on the order's Availability panel.
18. **WP 7.6 went ahead of WP 7.5.**
    - The portal adapter is behind `availability_portal_enabled` (off by default), so it is safe to
      deploy.
    - The board convergence changes live numbers and needs the parallel run.
19. **Portal scope (WP 7.6).**
    - Only the schedule stock (`batch_stock_for_schedule_lines`, which also feeds compare) is
      annotated. It keeps its own component lists, free-stock numbers and existing keys, and the
      engine only adds which open supply covers the rest.
    - Not yet done: bundle recursion inside those component lists, kit lines joining the shared
      allocation, the "N business days" wording for ready lines, lead-time-class wording for short
      lines, and moving Webflow stock to the scope.
    - Short or requested lines say "we will confirm the lead time / date" instead.
20. **Schedules never count earmarked supply.** A PO or MR linked to any Sales Order is not offered
    to a schedule, because those parts are promised to that customer.
21. **Parallel run (WP 7.5).** The PDR proposed a debug flag. The build uses a setting, **Production
    Board Shortages** (`Current` / `Availability engine`, default `Current`), plus a **Production
    Board Comparison** report that computes both rules live, so the comparison needs no logging and
    can run in either mode.
    - The board and the order stages share one function (`production_board.shortages_for`), so they
      always use the same rule.
    - The engine side uses the queue basis (`document.evaluate_open_orders`), which allocates by line
      due date. The current rule ranks by estimated ship date.
22. **Tests.**
    - Scope tests are in `tests/portal_unit/test_availability_scope.py` rather than extending
      `test_portal_status_and_stock.py`.
    - `test_migration_assets` patches the settings to empty so its legacy cases stay valid on sites
      that have settings rows.

---

## 1. Summary

The quote and order screens answer the wrong question for most of what we sell. ERPNext checks whether
the **exact Item on the line** is on the shelf. Our lines are configured groups, tape runs, LED sheets,
ship-in-pieces bundles and extrusion kits. We almost never stock those finished; we build them from raw
materials the same week. So a group whose every profile, lens, endcap, inch of tape and inch of leader
cable is sitting in Stores still looks "not in stock".

This PDR adds one **component availability engine** built on ERPNext's own data. It uses Bins for stock,
BOMs and Product Bundles for structure, Purchase Orders and Material Requests for incoming supply, Work
Orders for committed builds, and ERPNext's native "Request for Raw Materials" for creating requests.
For every line it answers four questions:

1. **Can we ship it from stock?** (finished item on the shelf)
2. **If not, can we build it now?** (every raw component is free in stock)
3. **If not, what is missing, and when does it arrive?** (open PO with an ETA, a Material Request not
   yet ordered, or nothing at all)
4. **What do we do about it?** (one click to the native Material Request flow, linked to the order)

It shows the answers in a new **Availability** tab on Quotation and Sales Order. It does not change the
item-grid dots. The same engine is then put behind the dealer portal, so dealers see the same truth
without quantities, suppliers or PO numbers.

Investigation turned up one blocking defect. **Portal stock is switched off in production and staging
today.** The portal only counts a warehouse whose `warehouse_name` is `ilL-Stores`. Both sites only have
`Stores - ilL` (warehouse_name `Stores`), so every portal stock call returns `availability: unknown`
(verified live on both sites with `pricing_utils.get_bom_stock_for_items_api`). Phase 0 fixes this.

---

## 2. Goals and non-goals

### Goals

- **G1:** For every Quotation / Sales Order line, show a **buildability verdict** computed from raw
  materials: in stock, buildable now, buildable partially, waiting on incoming supply (with ETA),
  requested but not ordered, no supply, or unknown.
- **G2:** Drill down per line to the **component table**: need, on hand, free, short, and the covering
  supply documents (PO / MR / WO links, ETA, and whether that supply is earmarked for this order).
- **G3:** Cover every product shape: linear fixtures (assembled and ship-in-pieces), multi-run groups,
  tape/neon (incl. tape groups and bulk reel), LED sheets, extrusion kits (bundle-item kits and
  expanded-line kits), plain Product Bundles, plain BOM items, plain stock items.
- **G4:** **Reuse ERPNext, don't parallel it.**
  - Stock comes from `Bin` and reservations from ERPNext's own reservation columns.
  - Structure comes from the submitted, pinned BOM and from Product Bundles.
  - Supply comes from `Purchase Order Item`, `Material Request Item` and `Work Order`.
  - Requests go through ERPNext's "Request for Raw Materials", which already writes `sales_order` on
    each MR row; the POs made from those MRs carry the link forward.
  - We add no shadow stock tables and no second reservation system.
- **G5:** One engine that desk, the Command Center boards and the portal all call. The duplicated stock
  maths listed in 3.6 converge on it over time.
- **G6:** A framework the dealer portal can consume (Phase 4). It exposes statuses and dates, never
  quantities to unprivileged users, and never supplier or PO identities to dealers.

### Non-goals (this PDR)

- Cut planning per physical reel (choosing which reel to cut). The reel planner is unbuilt (`api/reels.py:12`). Phase 5
  only adds a "no single reel is long enough" warning when reels are enabled.
- Hard reservations of raw materials on quote/order save. ERPNext's Stock Reservation Entry exists
  (and in v16 supports Work Order and Production Plan vouchers), but turning it on changes picking
  behaviour. It is listed as a later option (9.3), not part of this build.
- MRP / auto-purchasing. The engine shows shortages and hands off to the existing native MR flow and
  purchasing board; it never creates POs by itself.
- Changing how BOMs, bundles or Work Orders are generated.

---

## 3. What exists today

### 3.1 The dots on the item grid (what they actually mean)

From ERPNext v16 source:

- **Sales Order** (`erpnext/selling/doctype/sales_order/sales_order.js:26-40`): the `item_code` dot is
  - **green** when the line's undelivered stock qty ≤ `actual_qty` of that **same Item** in the line's
    warehouse,
  - **orange** otherwise,
  - **yellow** for unit-price rows.

  It never looks at components. A group bundle or ship-in-pieces bundle Item is non-stock with no Bin,
  so its `actual_qty` is 0 and the dot is **always orange**, even when everything needed is on the shelf.
- **Quotation** (`erpnext/selling/doctype/quotation/quotation.js:48-50`): the only formatter is
  **yellow** for unit-price rows with no qty. Quotations have no stock dot.
- Nothing in this app overrides either formatter (no `set_indicator_formatter` anywhere in the repo).

Recommendation: leave ERPNext's dots alone in Phases 1-2. They mean "can we ship this exact Item", and
for plain stock lines (drivers, accessories) that is still the right signal. Show buildability in its
own place (section 6). Section 10 has an optional decision (D7) to add our status as the dot colour
later.

### 3.2 How each kind of line is structured (the explosion paths)

Every BOM this app creates is **single-level, submitted, `is_default=1`, `quantity=1`**
(`api/build_artifacts.py:121-163`). Work Orders use `use_multi_level_bom=0`. The only nesting is
**Product Bundle → Items that have their own BOM**.

| Kind | Item on the line | Structure | Explosion source in code |
|---|---|---|---|
| Configured linear fixture, assembled | Configured Item, stock, serial no, `custom_ill_configured_fixture`, `ill_build_id` | Pinned BOM (`ill_bom` on the line, `bom_no` on SO rows) | `material_planning.pinned_bom` (:14), BOM rows from `manufacturing_generator.build_fixture_bom_items` (:967-1067) |
| Configured linear fixture, ship-in-pieces (`fixture_fulfillment_split`) | Non-stock Product Bundle Item | Bundle = stock **kit** rows (sticks, endcaps, joiners, mounting) + one **light-engine** Item per run (stock, own BOM: tape + leader + jumpers) | `fixture_fulfillment.plan` (:258-332), `ensure_artifacts` (:419-450) |
| Multi-run group (linear or tape) ordered from schedule/desk | Non-stock Item with `ill_configured_group` | Product Bundle: one row per run Item (qty per group), plus drivers if included, plus kit/engine rows | `fixture_group_order.ensure_order_bundle` (:175-261), `bundle_members` (:264-287), `member_snapshot` (:37-44) |
| Legacy/portal-persisted group `ILL-GRP-<hash>` | Stock Item | One merged BOM | `fixture_group_bom` (:133-193) |
| Tape / neon (v2) | Configured Item, stock | BOM = snapshot components: tape (length UOM), leader (length UOM), jumpers, feeds, mounting, drivers | `tape_neon_build.physical_manifest` (:57-123), `tape_neon_bom` (:46-52) |
| Tape bulk reel (`-REEL`) | Configured Item | BOM = tape length (+ drivers) | `tape_reels.py:61-74` |
| Tape "raw components" mode | Plain lines for tape + leader | None (plain stock lines) | `tape_neon_configurator.py:1640-1729` |
| LED sheet (`led-sheet-2`) | Configured Item, stock | BOM: panels, 2×panels jumpers, leaders, drivers (all counts) | `led_sheet_bundle.resolve` (:184-191) |
| Extrusion kit, from schedule/desk | **No kit Item.** One plain line per component (profile, lens, endcaps, mounting, hardware) | None: the kit identity is lost on the document | `extrusion_kit_configurator.create_kit_so_lines` (:843-916) |
| Extrusion kit sold as `KIT-…` Item | Non-stock Item, some have a Product Bundle (38 bundles in prod, ~17 are kits) | Product Bundle | ERPNext |
| Plain Product Bundle / plain BOM item / plain stock item | As is | Bundle / default BOM / none | `pricing_utils._expand_product_bundles` (:394-425) |

Units: lengths are stored in the component's **stock UOM** (Inch for tape and leader in production),
converted by `configuration_contract.cable_stock_quantity` (:257-265). BOM `stock_qty` is therefore
directly comparable with `Bin.actual_qty`. The engine never converts units itself; it reads `stock_qty`.

### 3.3 Live data: a worked example (production, read 2026-12-03)

**Group `ILL-RA03-DW-20-1830K-100-WH-MC-BK-575.9-GRP(4D05)`** on `ilL-SAL-ORD-Theater Design
Company-00006`. Group Item: non-stock, no BOM, Product Bundle with 12 × run Item
`ILL-RA03-DW-20-1830K-100-WH-MC-BK-48.0-E1-C`. Run BOM (submitted, default):

| Component | Per run | × 12 | Free in Stores |
|---|---|---|---|
| CH-RA03-BK (profile; has its own BOM from CH-RA03-SV) | 1 Ea | 12 | 357 |
| LNS-RAXX-WH-WH | 1 Ea | 12 | 640 |
| EC-RA03-BK-HO / -NO | 2 + 2 Ea | 24 + 24 | 832 / 832 |
| ACC-RA03-MC | 4 Nos | 48 | 116 |
| LED-HD-DW-20-1830K-200-3M-WH-12MM (tape) | 47.24 in | 566.9 in | 6,974 in |
| FML-2C-BK (leader) | 12.01 in | 144.1 in | 25,297 in |

The line's SO dot is orange (`actual_qty` 0) but the line is **fully buildable now**. That gap is what
this PDR closes.

**Tape group `LED-HD-TW-20-1840K-100-3M-WH-12MM-375-GRP(FE85)`** on `ilL-SAL-ORD-Bain Custom
Integrations-00002`. It is a bundle of 2 run Items; each run BOM is 187.48 in of
`LED-HD-TW-20-1840K-100-3M-WH-12MM` plus 15 in of `FML-3C-GR`.

- The tape has **no Bin at all**. It has never been received, so it is short by 375 in, and the engine
  must say where it is coming from.
- The leader `FML-3C-GR` is **not a stock item** (`is_stock_item=0`). It can never show as available.
  The engine reports it as "not tracked" rather than short.

**Data hygiene counts (production Item groups, non-stock vs stock):**

| Item group | Non-stock | Stock |
|---|---|---|
| Leader Cables | 7 | 17 |
| Lenses | 10 | 174 |
| Endcaps | 19 | 435 |

These are raw materials, so the non-stock ones are almost certainly set up wrong. See R-a.

**Supply data available:**

- 68 POs exist. Open PO lines carry `schedule_date` and sometimes `sales_order`
  (e.g. `PUR-ORD-2026-00074` → Bain-00002). Custom ETAs `ill_eta` exist on PO and PO Item.
- One open PO (`PUR-ORD-2026-00067`) has a Required By date of 2026-11-27, which is already past.
- 16 Material Requests exist, mostly Purchase type, with statuses Pending, Ordered, Partially Ordered
  and so on.
- No open Work Orders right now. 252 exist, all completed or closed.
- `Stock Reservation Entry` count is 0, so ERPNext stock reservation is not in use.
- Warehouses in both sites: `Stores - ilL`, `Finished Goods - ilL`, `Work In Progress - ilL`,
  `Goods In Transit - ilL`. There is **no `ilL-Stores`**.

### 3.4 ERPNext pieces we will reuse

- **Bin columns (v16):**
  - `actual_qty`
  - `reserved_qty`: undelivered submitted SO lines and packed items
  - `reserved_qty_for_production`: submitted WO required − transferred
  - `reserved_qty_for_production_plan`
  - `reserved_qty_for_sub_contract`
  - `reserved_stock`: the Stock Reservation Entry total
  - `ordered_qty`: open PO
  - `indented_qty`: open MR
  - `planned_qty`: open WO output
  - `projected_qty`
- **Purchase Order Item:** `schedule_date`, `expected_delivery_date`, `material_request`,
  `material_request_item`, `sales_order`, `sales_order_item`, `sales_order_packed_item`.
- **Material Request Item:** `sales_order`, `sales_order_item`, `project`, `projected_qty`,
  `schedule_date`, `ordered_qty`.
- **Sales Order → Request for Raw Materials**
  (`sales_order.py:get_work_order_items(for_raw_material_request=1)` :2452 +
  `make_raw_material_request` :2234):
  - It already walks `so.items` **and `so.packed_items`**, so group bundles reach their run Items' BOMs.
  - It explodes via `get_items_for_material_requests`, nets against projected qty unless told
    otherwise, and creates and **submits** a Purchase MR with `sales_order` on every row.
  - Caveat: it uses the Item's **default** BOM. `material_planning.validate_material_request`
    (`hooks.py:487`) already blocks it when the default differs from the pinned BOM.
- **Packed Item** rows on SO (ERPNext explodes bundles one level on save). In production they hold
  `actual_qty` and `projected_qty` per child, which the engine can read for level 1.
- **BOM Stock Report** (`erpnext/manufacturing/report/bom_stock_report`) answers "how many can I build"
  for **one BOM**. It is useful as a staff cross-check, but it handles neither bundles nor documents,
  so it is not a substitute.

### 3.5 Existing app code to reuse (not rewrite)

| Need | Existing code | Notes |
|---|---|---|
| Stock scope (company + warehouse) | `pricing_utils._eligible_warehouses` (:234-248), `portal_stock_company` (:224), `StockScopeUnavailable` (:220), `unavailable_stock` (:229) | Hard-coded `ilL-Stores`; broken on both sites (3.3) |
| Free-stock SQL | `pricing_utils._available_qty_sql` (:263-275) | `actual − reserved_qty` only; ignores production reservations |
| Bundle one-level min/floor | `pricing_utils._resolve_bundle_stock` (:278-331) | Stops at level 1: a group bundle's run Items show FG stock (always 0) |
| Snapshot components per build | `portal/group_display.stock_components` (:87-107), `fixture_group_order.member_snapshot`, `tape_neon_build.snapshot`, `led_sheet_bundle.snapshot`, `pricing_utils.fixture_components` (:428-491) | Legacy path has leaders commented out (:481-484) |
| Line-order shared allocation | `pricing_utils.batch_stock_for_schedule_lines` (:674-743) | No incoming supply |
| Order-priority allocation with PO ETA | `production_board.allocate` (:180-217) | Pure function, good. ETA = latest covering PO date; `no_po` list |
| Open PO supply | `production_board.incoming_purchases` (:479-509) | Drops header `schedule_date` and lead-time fallback |
| ETA precedence | `purchasing_board.eta` (:256-270), `late_flags` (:273) | line `ill_eta` → PO `ill_eta` → line Required By → PO Required By → order date + lead |
| Lead times | `purchasing.LeadTimes` (:322-418) | PO line → PO → Supplier Quotation → Supplier default → Item → Item Group |
| Kit maths | `extrusion_kit_configurator._build_kit_stock_result` (:1052-1144) | min floor, limiting component, `lead_time_class` |
| Pinned BOM rule | `material_planning.pinned_bom` (:14), `bom_mismatches` (:25) | Authoritative BOM for a line |
| Desk panel pattern | `public/js/line_power.js` + `api/line_power.py` + `patches/add_line_power_fields.py` | IIFE guard, debounced call, `$wrapper.html`, `table-bordered table-sm` |
| Periodic order refresh | `order_stage.refresh_all` (`*/15`), `order_stage.queue_refresh` on PR / Stock Entry / WO change | Ideal trigger to refresh persisted SO status |

### 3.6 Duplicated stock logic today (to converge, not to add to)

1. Six stock bases:
   - Portal: scoped `actual − reserved`.
   - `production_board.stock_on_hand`: all warehouses, `actual`.
   - `warehouse_flow.shelf_stock`: excludes WIP.
   - `webflow_portal.get_stock_status` and `webflow_integration._get_stock_qty`: all warehouses, `actual`.
   - `item_list.js`: all warehouses, `actual`.
   - `purchasing_board.reorder_breaches`: `projected_qty`.
2. Two ETA precedences (`production_board.incoming_purchases` vs `purchasing_board.eta`).
3. Three allocators: `production_board.allocate`, `purchasing_board.shortages` and
   `pricing_utils.batch_stock_for_schedule_lines`.
4. `purchasing_board._demand` explodes `Item.default_bom`, while `material_planning` says the pinned BOM
   is authoritative.
5. Schedule kit lines (`schedule.py:1027-1107`) skip the shared allocation, so kit components never
   compete with other lines.

This PDR does not fix all of these at once. It creates the engine (Phases 1-2) and then moves the
callers onto it one by one (Phase 3). Each move is a small, separately testable change.

---

## 4. Product requirements

| # | Requirement |
|---|---|
| R1 | Quotation and Sales Order each get an **Availability** view listing every line with a verdict, a "build-from" summary and an ETA when not buildable now. |
| R2 | Each line expands to its **component table**: item, description, need (stock UOM), on hand, free, short, covering supply (doc link, qty, ETA, ETA source, earmarked-for-this-order flag), and a status pill. |
| R3 | A **document-wide shortage list**: components short across the whole document (shared demand netted once), with total short qty, best ETA and action links. |
| R4 | Explosion follows the most specific truth available. The order is: submitted Work Order items → pinned BOM (`ill_bom`/`bom_no`) → Item default BOM → configured snapshot → none. Product Bundles explode recursively, and so do sub-assemblies that have a BOM (depth cap 3). |
| R5 | **Finished first, then build.** If the line Item (or a bundle child) is a stock item with free finished stock, that stock covers demand first; only the remainder is exploded. |
| R6 | Free stock is computed from ERPNext Bins in the configured scope as `actual − reserved_qty − reserved_qty_for_production − reserved_qty_for_production_plan − reserved_qty_for_sub_contract`. The document's **own** reservations are added back, so a submitted order does not compete with itself. |
| R7 | Shared components across lines in one document are allocated once, in line order (Sales Order: by line delivery date, then idx). |
| R8 | Incoming supply counts open **PO** lines first, by ETA. It shows open **MR** lines (not yet ordered) as "requested" with their Required By date, and open **Work Orders** for sub-assemblies as "in production". Supply earmarked for this document (`sales_order` on the PO/MR row) is applied to it first and labelled. |
| R9 | ETA uses the single canonical precedence of `purchasing_board.eta`. Past-due ETAs are flagged **overdue**, and the line ETA is the latest covering date across its short components. |
| R10 | Non-stock components show as **not tracked** and do not block the verdict, but appear in a data-hygiene warning. Components with no Bin count as 0 on hand, not unknown. |
| R11 | Missing stock scope returns **unknown** with no numbers (keep the existing portal contract). |
| R12 | Action on a submitted Sales Order: **Request missing materials** opens ERPNext's own Request for Raw Materials flow, prefilled. Links to the Purchasing Board, the PO/MR docs and the Work Orders are shown. Nothing is created without a click. |
| R13 | Sales Order lines persist a compact status (`ill_avail_status`, `ill_avail_eta`, `ill_avail_checked_on`), and the header persists a summary. They refresh on demand and on the existing 15-minute order-stage cycle, so list views, reports and the portal can read them cheaply. Quotations are computed live and not persisted. |
| R14 | Extrusion kits expanded into component lines are grouped back into a **kit card** ("KIT-SH01 × 10: complete / 7 buildable / short lens"). This requires the kit identity to be stamped on the lines (5.6). |
| R15 | Performance: a 60-line Sales Order containing groups of 12 runs renders in < 1.5 s server time, with a fixed number of queries independent of line count. |
| R16 | The portal (Phase 4) reuses the same engine. Unprivileged viewers get statuses and dates only. Dealers never see supplier names, PO/MR names or exact on-hand counts unless `_is_privileged_user()` allows quantities today (existing rule, kept). |

---

## 5. Design

### 5.1 Module layout

A new package, `api/availability/`. Pure logic is kept separate from I/O so the core is unit-tested
without Frappe.

```
api/availability/
  __init__.py        public entry points (re-exports)
  scope.py           company + warehouses (moved from pricing_utils; pricing_utils re-imports)
  structure.py       explode(line) -> demand tree         [I/O: BOM, Bundle, WO, snapshots]
  supply.py          bins(), incoming(), requested(), in_production()   [I/O, batched]
  eta.py             canonical eta()/late_flags() (moved from purchasing_board; it re-imports)
  engine.py          pure: allocate + verdict over plain dicts           [no frappe]
  document.py        evaluate(doctype, name|doc) orchestration + caching
  desk.py            @whitelist endpoints for Quotation / Sales Order
  persist.py         write ill_avail_* on Sales Order rows; hook for order_stage refresh
```

When functions move (`_eligible_warehouses`, `eta`, `late_flags`), the old module keeps a re-export so
existing callers and tests keep working. This follows the house pattern of shims (e.g.
`quote_order_configurator.js` → `desk/dialog/state.js`).

### 5.2 Stock scope (Phase 0)

The scope moves from a constant to settings, keeping today's fallback.

New **Availability** section on `ilL-Production-Settings` (single doctype, already holds
`reels_default_warehouse`):

| Field | Type | Default | Meaning |
|---|---|---|---|
| `availability_company` | Link Company | `ilLumenate Lighting` | Company whose Bins count |
| `availability_warehouses` | Table MultiSelect → new child `ilL-Child-Availability-Warehouse` (`warehouse` Link) | `Stores - ilL` | Raw-material and finished stock that may be promised |
| `availability_fg_warehouses` | Table MultiSelect | `Finished Goods - ilL` | Where finished configured Items count for "ship from stock" (R5) |
| `availability_build_days` | Int | 3 | Business days added to "buildable now" for a ship estimate |
| `availability_portal_eta_buffer_days` | Int | 5 | Days added to any ETA shown to dealers |
| `availability_portal_enabled` | Check | 0 | Phase 4 gate |

`scope.warehouses()` resolves the scope in this order:

1. The settings above.
2. If they are empty, `frappe.conf.ill_portal_stock_company` + `warehouse_name in ("ilL-Stores")`,
   which is today's behaviour.
3. If nothing matches, raise `StockScopeUnavailable`, which still means "unknown".

`pricing_utils._eligible_warehouses` becomes a call to `scope.warehouses()`. **This alone switches portal
stock back on** once the settings are filled in with `Stores - ilL`. It needs no other code change.

WIP and Goods In Transit are never in scope:

- WIP stock is already committed to a build.
- Goods In Transit is supply. If a transit warehouse is ever used for inbound POs, it should be
  treated as supply with the PO's ETA, not as stock.

### 5.3 Structure: the demand tree (`structure.py`)

Input: one document line. Output: a tree of `Node`s.

```python
Node = {
  "item_code": str, "qty": float,            # stock UOM, for the whole line qty
  "uom": str, "kind": "line|bundle|build|component|subassembly",
  "source": "work_order|pinned_bom|default_bom|snapshot|bundle|plain|none",
  "source_ref": "BOM-…|WO-…|ilL-Configured-Group …",
  "is_stock_item": bool, "has_bom": bool,
  "children": [Node, ...],
  "label": "Run 3 of 12 · 48.0 in" | "Light engine 2" | "Kit: KIT-SH01",
}
```

Resolution per node (R4, R5):

1. **Line has submitted Work Orders** (SO only, `Work Order.sales_order_item = line`): use `Work Order
   Item.required_qty − transferred_qty` for each WO. Quantity covered by WOs is removed from the
   BOM path. A WO that is In Process / Completed contributes "in production" status instead of demand.
2. **Item is a Product Bundle** (`Product Bundle.new_item_code`, not disabled): children = bundle rows ×
   line qty. Recurse into each child. This covers group bundles, ship-in-pieces bundles, KIT bundles and
   plain bundles. For group bundles, `fixture_group_order.bundle_members` labels runs ("Run 3 of 12").
3. **Item has a BOM**: use the pinned BOM (`row.ill_bom or row.bom_no`, the rule in
   `material_planning.pinned_bom`), else `Item.default_bom`. Children = `BOM Item.stock_qty / BOM.quantity
   × qty`. Recurse into a child only when the child has its own default BOM **and** is short after
   allocation (lazy explosion, so `CH-RA03-BK` → `CH-RA03-SV` is only shown when black profile runs
   out). Depth cap 3, with cycle protection by a visited set.
4. **No BOM but a configured record** (draft quote rows configured before artifacts exist, legacy
   records): fall back to the snapshot components that already exist via
   `portal/group_display.stock_components` / `pricing_utils.fixture_components`. Mark
   `source="snapshot"` and show "estimated from configuration" in the UI.
5. **Plain stock item**: leaf.
6. **Non-stock leaf with no structure** (e.g. `FML-3C-GR`, services, fees): leaf with
   `is_stock_item=False` → status `untracked`.

**Batching.** `structure.explode_document(rows)` collects every item code, then makes one query each
for bundles, Item flags, BOM headers and BOM Items (for the distinct BOM set), plus the Work Orders.
Submitted BOMs are immutable, so exploded BOM rows are cached in `frappe.cache` keyed by **BOM name**
with no TTL. Bundles are cached keyed by `new_item_code` + `modified`.

### 5.4 Supply (`supply.py`)

All calls take the set of leaf item codes and return plain dicts. Each source is one query.

| Function | Source | Returns |
|---|---|---|
| `bins(items)` | `tabBin` in scope | `{item: {actual, reserved_so, reserved_prod, reserved_pp, reserved_sub, free}}` |
| `fg_bins(items)` | `tabBin` in FG scope | `{item: free}` for R5 |
| `incoming(items)` | submitted `Purchase Order Item`, PO not Closed/Completed/Cancelled/On Hold, open qty = `stock_qty × (qty − received_qty)/qty` | `{item: [{doc, row, qty, eta, eta_source, overdue, sales_order, supplier}]}` sorted by ETA |
| `requested(items)` | submitted `Material Request Item`, type Purchase, MR status not Stopped/Cancelled/Ordered/Received, open qty = `stock_qty − ordered_qty` | `{item: [{doc, qty, required_by, sales_order}]}` |
| `in_production(items)` | submitted `Work Order` (`production_item` in items), not Completed/Closed/Stopped | `{item: [{doc, qty_remaining, expected}]}` (sub-assemblies, light engines, run Items) |
| `own_reservations(doc)` | this SO's lines/packed items in `reserved_qty`; this SO's submitted WOs in `reserved_qty_for_production` | `{item: qty}` to add back (R6) |

`incoming` is the existing `production_board.incoming_purchases` with three changes:

- It uses the canonical `eta()` from `eta.py`, so the precedence is line `ill_eta` → PO `ill_eta` →
  line Required By → PO Required By → order date + `LeadTimes`.
- It keeps `sales_order` for earmarking.
- It returns rows, not tuples.

`production_board.incoming_purchases` is reimplemented as a thin adapter over it. This changes it in
one way: On Hold POs stay excluded, but POs with only a header Required By now count. That is the
purchasing-board behaviour, and production should agree with it (D4).

**Why not just use `projected_qty`?** `projected_qty` already nets ordered, indented and planned
quantities, but it hides *when* and *from whom*. The engine needs dated supply. It reads the same
documents that feed `projected_qty`, so the totals reconcile. A test asserts
`free + Σincoming + Σrequested + Σin_production ≈ projected_qty` for a synthetic item with no other
demand.

### 5.5 Engine: allocation and verdict (`engine.py`, pure)

Inputs: the demand trees, `bins`, `fg_bins`, `incoming`, `requested`, `in_production`, `own`, and
`today`.

**Step 1: available pool.**

- Start with `free[item] = max(0, actual − reserved_so − reserved_prod − reserved_pp − reserved_sub) +
  own[item]`.
- On the *quote* basis, `own` is 0.
- `reserved_stock` (Stock Reservation Entries) is a subset of `reserved_qty` for SO-based reservations,
  so it is not subtracted twice. The spike in WP 7.1 confirms this on v16.

**Step 2: allocate in priority order** (R7). Lines are processed in order:

- Quotation: by `idx`.
- Sales Order: by line `delivery_date`, then `idx`.

For each line, walk its tree depth-first:

1. **Finished first.** For a stock line Item or bundle child that has FG free stock, take
   `min(need, fg_free)`, then explode only the remainder (R5).
2. **Components.** For each leaf component, take from `free`, and record `short` for the rest.
3. **Lazy sub-assemblies.** If a short leaf has its own BOM, try to cover the short from the
   sub-assembly's children (lazy explosion). If that succeeds, mark it "can make from <child>".
4. **Covering supply.** For each remaining short, walk supply in this order:
   1. Earmarked POs (`sales_order` = this doc)
   2. Other POs by ETA, past what earlier lines already claimed. This is the same claim-walk as
      `production_board.allocate`, which this function generalises.
   3. In-production WOs
   4. Earmarked MRs
   5. Other MRs

   Record what covers it.

**Step 3: verdict per component and per line.**

| Component status | Rule |
|---|---|
| `available` | fully covered by free stock |
| `incoming` | short covered by PO(s); ETA = date of the PO that completes coverage; `overdue` flag if ETA < today |
| `in_production` | short covered by an open WO |
| `requested` | short covered only by MR(s) (not yet on a PO); date = MR Required By, labelled "requested, not ordered" |
| `short` | short not covered by anything |
| `untracked` | non-stock component (R10) |

| Line status | Rule | Desk label |
|---|---|---|
| `in_stock` | covered entirely by finished stock | **Ship from stock** |
| `buildable` | every tracked component `available` | **Ready to build** |
| `partial` | some units fully buildable now. `units_buildable = min over components of floor(free_alloc / qty_per_unit)` (the existing kit maths, generalised) | **Can build N of M now** |
| `incoming` | worst component is `incoming`/`in_production` | **Waiting on parts · ETA <date>** (overdue → red "PO overdue") |
| `requested` | worst component is `requested` | **Requested, not ordered** |
| `short` | any component `short` | **No supply for N parts** |
| `unknown` | scope missing, or no structure and no snapshot | **Unknown** |

The line ETA is the latest ETA over its short components. The "estimated ship" date is
`max(today, line ETA) + availability_build_days` (business days), shown for info. The ship date of
record stays `ill_estimated_ship_date` / `ill_likely_ship_date` from build points; the engine does not
overwrite them.

**Two bases.** `basis="free"` is the default and the only basis on Quotations. It answers "if we said
yes right now, could we build it from what isn't already committed in ERPNext?"

On Sales Orders, an optional `basis="after_open_orders"` (toggle in the panel, Phase 2) also counts
demand from **other open Sales Orders with earlier delivery dates** whose components are not yet
reserved by submitted Work Orders. Their demand comes from the same `structure` explosion (pinned BOMs,
fixing the `purchasing_board._demand` default-BOM mismatch, 3.6 #4). This matters because our Work
Orders are drafts until released, so ERPNext has not reserved their raw materials yet.

### 5.6 Kit identity on expanded kit lines (R14)

`create_kit_so_lines` (`extrusion_kit_configurator.py:843-916`) already knows the template and the per-kit
quantities. It will stamp three new fields on each line it creates:

| Field (Quotation Item + Sales Order Item) | Type | Value |
|---|---|---|
| `ill_kit_template` | Link `ilL-Extrusion-Kit-Template` | the template |
| `ill_kit_key` | Data | stable key per kit group (schedule line id, or a short hash) |
| `ill_kit_qty` | Float | number of kits |

The fields are added by patch (house rule: custom fields come from patches, not
`fixtures/custom_field.json`). They are `no_copy=0`, so the Quotation → Sales Order mapping keeps them,
and `read_only=1`.

The engine treats rows sharing `ill_kit_key` as one **virtual kit node** with
`qty_per_kit = row.qty / ill_kit_qty`. It reports kits buildable (min floor) and the limiting component,
reusing the `_build_kit_stock_result` maths. Older lines without the stamp show as plain lines.

### 5.7 Persisted status on Sales Order (R13)

| Doctype | Field | Type | Notes |
|---|---|---|---|
| Sales Order Item | `ill_avail_status` | Select (`in_stock`, `buildable`, `partial`, `incoming`, `requested`, `short`, `unknown`) | `allow_on_submit`, read-only, `no_copy`, `print_hide` |
| Sales Order Item | `ill_avail_eta` | Date | same flags |
| Sales Order | `ill_avail_summary` | Data | "10 lines · 8 ready · 2 waiting (ETA Dec 11)" |
| Sales Order | `ill_parts_eta` | Date | latest line ETA, or blank when all ready |
| Sales Order | `ill_avail_checked_on` | Datetime | |

These are written with `frappe.db.set_value(..., update_modified=False)`, the same way order-stage
fields are written, so no version churn. Writes are triggered by:

- **Hooks:**
  - The **Refresh** button in the panel.
  - `order_stage.refresh_all` (`*/15`): evaluate open SOs and add a `persist.refresh(names)` call.
    One batched evaluation per run reuses the bins/POs loaded once.
  - `queue_refresh` already fires on Purchase Receipt, Stock Entry and Work Order change. The
    availability refresh is added to the same queue job.
- **Docs:** on SO submit.

`order_stage` currently computes "Waiting for parts" from `production_board.allocate` over Work Order
needs only. In Phase 3 it reads `ill_avail_status`/`ill_parts_eta` instead, so the stage pill, the
production board and the Availability tab can never disagree.

### 5.8 Desk UI (Phase 1-2)

**Placement.**

- A new **Availability** tab on Quotation and Sales Order, holding one HTML field
  `ill_availability_panel` (`print_hide`, added by patch).
- Rendering is lazy: the server call happens the first time the tab is shown, and on **Refresh**.
  Opening a quote does not slow down.
- On Sales Order only, a one-line dashboard indicator shows the persisted summary, using the
  `frm.dashboard.add_indicator` pattern from `sales_order_labels.js:111`. Example: "Parts: 8/10 ready ·
  ETA Dec 11".

**Layout** (illustrative mock: quantities for lines 1–2 are the real production BOMs from 3.3, but the PO/MR names, dates and the kit line are placeholders; table markup in the house style of `line_power.js`: `table table-bordered table-sm`,
`indicator-pill`, `frappe.utils.escape_html`):

```
Availability                                   Basis: [Free stock ▾]   Scope: Stores - ilL   [Refresh]
As of 2026-12-03 10:42 · on hand minus ERPNext reservations

#  Line / Item                                   Qty  Status                       Build from          ETA
1  ILL-RA03-…-575.9-GRP(4D05)  Linear group (12)  1   ● Ready to build             12 runs · 7 parts   —
   ▸ components (click to expand)
2  LED-HD-TW-…-375-GRP(FE85)  Tape group (2)      1   ● Waiting on parts           2 runs · 2 parts    Dec 18
   ▾ Component                    Need      On hand   Free   Short   Covered by                         Status
     LED-HD-TW-20-1840K-…-12MM    374.95 in  0        0      374.95  PUR-ORD-XXXX · Dec 18 (line)       ● Incoming
     FML-3C-GR                    30 in      —        —      —       not a stock item                    ○ Not tracked
3  PS-UNIV-24V-100W/2-IP66                        1   ● Ship from stock            —                   —
4  Kit: KIT-SH01-FR-MC-BK × 10  (5 lines)              ● Can build 7 of 10          limiting LNS-SH01-FR Jan 4

Short across this order (shared demand netted once)
Item                     Short     Best cover                          Action
LED-HD-TW-20-1840K-…     374.95 in  PUR-ORD-XXXX Dec 18 (line)        Open PO
LNS-SH01-FR              3          MAT-MR-XXXX Jan 4 (requested, not ordered)  Open MR · Purchasing Board

⚠ Data: FML-3C-GR is not a stock item but is used in a BOM. Set "Maintain Stock" so it can be tracked.
[Request missing materials]   (Sales Order, submitted, permission: Material Request create)
```

- **Status colours** follow ERPNext indicator semantics:
  - green: ship / ready
  - blue: partial
  - orange: incoming / in production / requested
  - red: short / overdue
  - grey: unknown / not tracked
- **Links** are standard `/app/purchase-order/<name>`.
- **Earmarked supply** is labelled "for this order".
- ETA source text uses `purchasing_board` wording: "line", "PO", "required by", "lead time".

**Actions.**

- **Request missing materials** (submitted SO only) calls ERPNext's
  `erpnext.selling.doctype.sales_order.sales_order.get_work_order_items(so, for_raw_material_request=1)`
  and opens the **native** Request for Raw Materials dialog, the one under the SO's *Create* menu.
  Users get ERPNext's standard behaviour: projected-qty netting, a submitted Purchase MR with
  `sales_order` on each row, and the pinned-BOM guard from `material_planning`. We add no MR creation
  code of our own.
- If the WP 7.1 spike shows the native dialog cannot be opened programmatically, the button falls back
  to running the same item list through `make_raw_material_request`.
- When the native path cannot help (plain non-BOM stock lines, or quotes), the button offers
  "Open in Purchasing Board" filtered to the items. The Purchasing Board's existing
  `draft_material_request` (`purchasing_board.py:2140-2168`) creates the draft MR.
- On Quotation the actions are links only. A quote is not a commitment, and creating MRs from quotes is
  out of scope (D6).

**Client file.** `public/js/availability_panel.js`, registered for both doctypes in `hooks.py`
`doctype_js` with the append-to-list pattern. It follows `line_power.js` exactly: an IIFE with a
`window.illumenate_availability_loaded` guard, rendering into `frm.fields_dict.ill_availability_panel.$wrapper`.

**Server endpoint.**

```python
@frappe.whitelist()
def get_document_availability(doctype: str, name: str, basis: str = "free") -> dict
```

- Permission: `frappe.has_permission(doctype, "read", name)`.
- It works on the saved document. For an unsaved form the panel says "Save to check availability",
  which keeps the endpoint simple and permission-safe. A `doc_json` variant for unsaved quotes is a
  later option.

Response shape (stable; the portal adapter consumes the same thing):

```json
{
  "as_of": "2026-12-03 10:42:00", "basis": "free",
  "scope": {"company": "...", "warehouses": ["Stores - ilL"], "fg_warehouses": ["Finished Goods - ilL"]},
  "availability": "known|unknown",
  "summary": {"lines": 10, "in_stock": 1, "buildable": 7, "partial": 0, "incoming": 2,
              "requested": 0, "short": 0, "unknown": 0, "parts_eta": "2026-12-18", "est_ship": "2026-12-23"},
  "lines": [{
    "row": "<Sales Order Item name>", "idx": 1, "item_code": "...", "qty": 1,
    "kind": "group|fixture|tape|sheet|kit|bundle|bom|stock|other",
    "status": "buildable", "units_buildable": 1, "eta": null, "overdue": false,
    "build_from": {"runs": 12, "parts": 7, "source": "pinned_bom"},
    "components": [{
      "item_code": "...", "item_name": "...", "uom": "Inch", "need": 566.9, "on_hand": 6974.3,
      "free": 6974.3, "allocated": 566.9, "short": 0, "status": "available",
      "path": ["Run Item ...", "BOM-..."], "untracked": false,
      "cover": [{"doctype": "Purchase Order", "name": "...", "qty": 0, "eta": null,
                 "eta_source": "line", "for_this_order": false, "overdue": false}],
      "make_from": null
    }]
  }],
  "shortages": [{"item_code": "...", "short": 374.95, "uom": "Inch", "best_cover": {...}}],
  "warnings": [{"code": "untracked_component", "item_code": "FML-3C-GR", "message": "..."}]
}
```

### 5.9 Dealer portal (Phase 4)

The engine is built so the portal is an adapter, not a second implementation.

- `pricing_utils.get_bom_stock_availability`, `get_bom_stock_for_items`,
  `batch_stock_for_schedule_lines`, `batch_stock_for_fixtures` and
  `extrusion_kit_configurator.get_kit_component_stock` keep their **signatures and response keys**
  (existing tests and templates depend on them). Internally they call `engine` with `basis="free"`.
  This adds bundle recursion (group runs → BOM), sub-assemblies and leader cables, which were missing,
  and adds new keys:
  - `status`
  - `eta`, with the `availability_portal_eta_buffer_days` buffer added
  - `eta_label`, e.g. "Parts arriving week of Dec 21"
- **Schedule page** (`templates/pages/schedule.html:303-334, 438-545, 671-725`):
  - The existing badges map to the new statuses.
  - The "Short across the schedule" list gains "arriving ~week of …" for privileged users.
  - Kit lines join the shared allocation (fixes 3.6 #5).
- **Dealer vocabulary:**

  | Status | Dealer label |
  |---|---|
  | `in_stock` | In stock |
  | `buildable` | Ready to build: ships in ~N business days |
  | `partial` | N of M ready now |
  | `incoming` | Parts arriving ~week of <date> |
  | `requested` / `short` | Lead time ~X–Y weeks, from `portal/estimate.py` lead-time class |
  | `unknown` | (hidden) |

- **Privacy:**
  - Never show supplier, PO/MR names, earmarking, or other customers' demand.
  - Quantities stay behind `_is_privileged_user()`, as today.
  - The ETA is rounded to the week.
- **Gate:** `availability_portal_enabled` plus the existing `portal/site_flags.py` pattern.
- **Webflow** stock (`webflow_portal.get_stock_status`, `webflow_integration._get_stock_qty`, both
  all-warehouse `actual`) moves to `scope` + engine in the same phase for consistency, with guest
  caching unchanged.

### 5.10 Performance plan (R15)

- Query budget per document, independent of line count:
  - Bins: 2 (scope + FG)
  - Item flags: 1
  - Bundles: 1 per recursion level, ≤ 3
  - BOM headers + items: 2 (cached by BOM name)
  - WOs + WO items: 2
  - PO items: 1
  - MR items: 1
  - Lead times: 1 batch (`purchasing.LeadTimes`)

  That is about 15 queries.
- Explosion results are cached per BOM name (immutable once submitted).
- The `after_open_orders` basis loads all open SOs once per request. The 15-minute job evaluates all
  open SOs in one pass with shared supply maps.
- A target is asserted in a bench test using a fixture SO with 60 lines and 12-run groups:
  `frappe.db.sql` call count ≤ 25 and wall time < 1.5 s on CI.

---

## 6. Acceptance criteria (scenarios)

Using production-shaped fixtures (section 3.3):

1. **Linear group, all parts in stock.** Group `…GRP(4D05)` qty 1 shows **Ready to build**, 12 runs, 7
   parts. Every component is `available`, with the needs from the table in 3.3. The ERPNext dot is
   still orange; the panel explains this with the hover note "Group items are built to order".
2. **Tape group, tape never received, leader non-stock.** `…GRP(FE85)` shows **Waiting on parts**.
   - With a PO for the tape, the ETA is the PO's ETA and the ETA source is labelled.
   - Without one, the line is **No supply**, and "Request missing materials" offers the tape.
   - `FML-3C-GR` shows **Not tracked** with a data warning.
3. **Shared component across lines.** Two lines each need 100 in of tape with 150 in free. Line 1 shows
   ready; line 2 shows short 50 in, covered by the next PO. The order shortage list shows 50 in once.
4. **Finished stock first.** A configured Item with 2 finished units in FG and line qty 5 shows 2
   from stock and 3 exploded to components.
5. **Submitted Sales Order does not compete with itself.** After submit, packed items reserve the run
   Items and submitted WOs reserve the components. The status is unchanged from just before submit
   (own reservations added back).
6. **Overdue PO.** A component covered only by a PO whose ETA is before today shows a red **PO overdue
   since <date>**, and the line is `incoming` with `overdue=true`.
7. **Requested, not ordered.** A component covered only by a Pending MR shows **Requested, not
   ordered** with the MR link and Required By date.
8. **Sub-assembly.** `CH-RA03-BK` free 0 but `CH-RA03-SV` free 20 and the line needs 12 runs. The
   profile shows **Can make from CH-RA03-SV**; the line is buildable, with a note.
9. **Kit grouping.** A schedule kit converted to 5 lines × 10 kits renders as one kit card with kits
   buildable and the limiting component.
10. **Scope missing.** With settings cleared and no `ilL-Stores` warehouse, the response is
    `availability: unknown` with no numbers, and the panel says "Stock scope not configured" and links
    to the settings.
11. **Native request.** On a submitted SO with a group line short on tape, "Request missing materials"
    opens the native dialog listing the run Items. Submitting creates a Purchase MR whose rows carry
    `sales_order`. After refresh, the panel shows the tape as **Requested, not ordered (for this
    order)**. After a PO is made from that MR, it shows **Incoming (for this order)**.
12. **Portal.** After Phase 0 settings, the fixture schedule page shows real availability instead of
    "Stock availability unavailable". After Phase 4, a dealer sees "Parts arriving ~week of Dec 21"
    with no PO or supplier names.

---

## 7. Implementation plan (work packages)

### WP 7.0: Stock scope (Phase 0, small, ship first)

- **Patch** `patches/add_availability_settings.py`:
  - Settings fields (5.2) and the child doctype `ilL-Child-Availability-Warehouse` (module doctype JSON).
  - Defaults: `Stores - ilL` / `Finished Goods - ilL` if those warehouses exist.
- **Code:** `api/availability/scope.py`. `pricing_utils._eligible_warehouses` delegates to it, and
  `release_audit.py` uses it.
- **Tests:**
  - Extend `api/test_portal_status_and_stock.py` and the `tests/portal_unit` scope tests: settings win,
    fallback to `ilL-Stores`, missing → unknown.
  - `api/test_migration_assets.py` real-DB scope test: add a settings-driven case.
- **Docs:**
  - Update `docs/B2B_PORTAL_STOCK_REPAIR_2026_09_28.md` with a pointer.
  - Add a short "Availability settings" section to `docs/ERPNEXT_SETUP_GUIDE.md`.
- **Release check:** after deploy, `get_bom_stock_for_items_api` on prod returns `availability` ≠ unknown.

### WP 7.1: Spike (½ day, before WP 7.2)

Confirm on staging:

- (a) `reserved_stock` vs `reserved_qty` overlap in v16.
- (b) That `get_work_order_items(for_raw_material_request=1)` returns group bundle packed run Items.
- (c) Whether the native "Request for Raw Materials" dialog can be invoked from a custom button.
  Look at `erpnext.selling.SalesOrderController.make_raw_material_request` in `sales_order.js`.
- (d) Whether draft quote rows of each kind carry `ill_bom` (or only a snapshot) at quote time.
- (e) Production-shape row counts for the performance fixture.

Record the results under "Deviations" at the top of this file.

### WP 7.2: Engine core (Phase 1)

- Add `api/availability/{structure,supply,eta,engine,document}.py`.
- Move `eta`/`late_flags` from `purchasing_board.py` and keep re-exports.
- Add `production_board.incoming_purchases` as an adapter.
- Pure-function tests in `tests/portal_unit/test_availability_engine.py`:
  - allocation order
  - finished-first
  - lazy sub-assembly
  - claim-walk over POs (port the `production_board.allocate` cases)
  - earmark priority
  - overdue
  - untracked
  - partial units
  - kit virtual node
  - own-reservation add-back
- Structure tests with mocked Frappe in `tests/portal_unit/test_availability_structure.py`, one per row
  of the 3.2 table, plus cycle and depth-cap cases.
- Reconciliation test: free + supply ≈ `projected_qty`.

### WP 7.3: Desk panel (Phase 1)

- **Patch** `patches/add_availability_panel_fields.py`:
  - An **Availability** Tab Break plus HTML `ill_availability_panel` on Quotation and Sales Order.
  - Kit fields (5.6) on Quotation Item and Sales Order Item.
- `api/availability/desk.py` with `get_document_availability`.
- `public/js/availability_panel.js`, registered in `hooks.py` `doctype_js` for both doctypes.
- `extrusion_kit_configurator.create_kit_so_lines` stamps the kit fields.
- Tests:
  - `tests/portal_ui/availability_panel.test.cjs` (jsdom, following `desk_scripts.test.cjs`):
    rendering of each status, escaping, lazy load on tab show, unsaved doc message, unknown scope.
  - Hook-registration test, same as `tests/portal_unit/test_line_power.py:800`.
  - Bench test `api/test_availability_desk.py`: real BOM + bundle + Bin + PO fixtures replicating
    3.3. Add it to the `ci.yml` module list.

### WP 7.4: Actions, persistence, after-open-orders basis (Phase 2)

- "Request missing materials" (native first, Purchasing Board fallback, 5.8).
- `persist.py` and the patch for the 5.7 fields. Hook into `order_stage.refresh_all` / `queue_refresh`.
- SO dashboard indicator.
- `basis="after_open_orders"`, with open-SO demand from `structure`.
- A **Script Report** "Order Buildability" (desk): open SOs × lines with status, ETA, short parts, and
  filters by status/customer/ship date. It reads the persisted fields, so it costs one query. It links
  to each SO's Availability tab.
- Tests:
  - persist idempotence
  - `update_modified=False`
  - refresh triggered by PR submit (mocked queue)
  - report columns

### WP 7.5: Converge existing callers (Phase 3)

Each item below is its own PR-sized change with its existing tests kept green:

1. `order_stage.sales_order_stage` reads `ill_avail_status`/`ill_parts_eta` for "Waiting for parts".
   `production_board.build_board` reads `engine` for `short_items`/`eta`.
2. `purchasing_board._demand` explodes via `structure` (pinned BOM, bundle recursion). This fixes the
   default-BOM mismatch.
3. `warehouse_flow.shelf_stock` and `production_board.stock_on_hand` move to `supply.bins` (scope
   aware). The behaviour change: WIP/FG/transit are excluded from "on hand". Call this out in the
   release notes.
4. `item_list.js` badge: add a "free" figure next to on hand (optional).

### WP 7.6: Portal (Phase 4)

`pricing_utils` and `extrusion_kit_configurator` keep their adapters (5.9). The schedule page, compare
and the configurator panels get the new status vocabulary and ETA label. Webflow stock moves to scope.
The work sits behind `availability_portal_enabled`.

Tests: extend `api/test_portal_status_and_stock.py`, `api/test_bundle_stock.py` (group bundles now
recurse), `api/test_extrusion_kit_configurator.py`, plus the schedule DOM tests in `tests/portal_ui`.
Add a privacy test: unprivileged responses contain no `cover`, supplier, PO name or quantity keys.

### WP 7.7: Reels and docs (Phase 5)

- **Reels:** when `reels_enabled` and the tape Item is `ill_reel_tracked`, warn "no single reel ≥ <cut>
  in" if the longest cut in the line exceeds the longest `ilL-Reel.current_length_mm` in scope. This is
  a warning only; it does not change the verdict.
- **Docs:**
  - Add a user guide section to `docs/B2B_STAFF_OPERATIONS.md` ("Reading the Availability tab").
  - Add a dealer note to `docs/B2B_QUOTE_OPERATIONS.md`.
  - Add an "As implemented" section here.

**Suggested order:** 7.0 → 7.1 → 7.2 → 7.3 (stop here for desk testing with real quotes/orders) → 7.4 →
7.5 → 7.6 → 7.7.

**Rough size:**

| WP | Estimate |
|---|---|
| 7.0 | ½ day |
| 7.1 | ½ day |
| 7.2 | 2–3 days |
| 7.3 | 2 days |
| 7.4 | 2 days |
| 7.5 | 2 days (spread over separate PRs) |
| 7.6 | 2–3 days |
| 7.7 | 1 day |

---

## 8. Rollout and compatibility

- **Phase 0:**
  - Deploy the patch, then fill **ilLumenate Production Settings → Availability** with `Stores - ilL`.
    The patch pre-fills it when the warehouse exists.
  - Verify the portal schedule page shows stock.
  - No data migration.
- **Phases 1–2:**
  - The desk tab is additive.
  - Persisted fields start blank and fill on the first 15-minute cycle.
  - Nothing existing changes its numbers until Phase 3.
- **Phase 3 changes numbers on boards.** Production/purchasing boards move from all-warehouse
  `actual` to scoped free stock with pinned BOMs. Expect some items to show *more* shortage (WIP/FG no
  longer counted as raw stock) and some *less* (bundle recursion finds the right components). Run both
  in parallel for one week on staging by keeping the old function behind a debug flag, and compare.
- **Phase 4:** behind `availability_portal_enabled`. Dealer-facing response keys are only added, never
  removed.
- **Upgrade-rehearsal CI job** (`ci.yml` upgrade from production SHA) must pass with the new patches.

---

## 9. Risks, open questions, later phases

### 9.1 Risks

| # | Risk | Mitigation |
|---|---|---|
| R-a | **Raw items flagged non-stock** (7 leader cables, 10 lenses, 19 endcaps in prod) make "Not tracked" common and hide real shortages. | The warning lists them. A one-off staff cleanup list goes into the Phase 1 release notes. Do not auto-flip `is_stock_item` (it has accounting/valuation effects once transactions exist). |
| R-b | **Stock accuracy.** Buildability is only as true as Bins. Tape in inches drifts with scrap and remnants. | Show "as of" and scope; Phase 5 reel warning; recommend the existing reel count → Stock Reconciliation flow (`reels.make_stock_reconciliation`). |
| R-c | **Draft Work Orders don't reserve components**, so two orders can both look "ready" on the free basis. | Line-order allocation inside a doc; `after_open_orders` basis for SOs (WP 7.4); persisted statuses evaluated in delivery-date order across all open SOs in the 15-minute job. |
| R-d | **Default BOM ≠ pinned BOM** for some configured Items. | The engine always prefers pinned; native MR path is already guarded by `material_planning`; spike (d). |
| R-e | **Cut-length feasibility.** Tape total in Bin may be enough while no single reel is long enough. | Phase 5 warning; out of scope to plan cuts. |
| R-f | **Performance on large groups.** | Batched queries, BOM cache, lazy tab, budget test (5.10). |
| R-g | **Dealer over-promising.** | ETA buffer setting, week rounding, statuses not quantities, feature flag. |
| R-h | **Number changes on boards in Phase 3** confuse staff. | Parallel run + release note (section 8). |

### 9.2 Open questions (defaults proposed; see section 10 for decisions)

1. Which warehouses count as promise-able raw stock? Default: `Stores - ilL` only. Finished goods are
   counted separately, for "ship from stock" only.
2. Should a **quote** see stock already promised to open orders whose WOs are still drafts? Default:
   no. Quotes use the free basis and show a hint when the `after_open_orders` basis would differ.
3. Build lead days to add to "ready to build" for an estimated ship date: default 3 business days.
   Should this come from build points/hours (`ill_build_hours`) instead?
4. Dealer visibility: statuses + rounded ETA only (default) vs showing quantities to trusted dealers.
5. Should leader cables / lenses / endcaps flagged non-stock be converted to stock items?
6. Kit stamping (5.6): OK to add three read-only fields on Quotation Item / Sales Order Item?

### 9.3 Later phases (not in this PDR)

- **Native Stock Reservation for raw materials.** v16 SRE supports Work Order vouchers. Reserving
  components when a WO is submitted would make R-c disappear and lets the engine read reservations
  instead of allocating. This needs a decision on picking flow first.
- **Production Plan from SO** for multi-order purchasing (ERPNext-native MRP). It complements the
  Purchasing Board.
- A `doc_json` endpoint for unsaved quotes.
- Item-grid dot override (D7) once the persisted status is trusted.

### 9.4 Things not verified here

- ERPNext dialog internals for programmatic "Request for Raw Materials" (spike c).
- Exact v16 relation between `reserved_stock` and `reserved_qty` (spike a).
- Whether quote-time rows always have `ill_bom` (spike d).
- Line references to app code were read at HEAD; ERPNext line numbers are from `version-16` on
  2026-12-03 and may drift.

---

## 10. Decisions needed from Kevin

| # | Decision | Recommendation |
|---|---|---|
| D1 | Promise-able warehouses | `Stores - ilL`; FG only for ship-from-stock; never WIP or transit |
| D2 | Where availability lives on desk | New **Availability** tab (lazy) + SO dashboard indicator; leave ERPNext dots alone for now |
| D3 | Free-stock formula | `actual − all ERPNext reservations` + own reservations added back (stricter than today's portal `actual − reserved_qty`) |
| D4 | One ETA rule everywhere | Adopt `purchasing_board.eta` precedence for production board too |
| D5 | "Request missing materials" | Use ERPNext's native Request for Raw Materials (submitted SO only); Purchasing Board as fallback; no custom MR builder |
| D6 | Quotes creating MRs | No: links only on quotes |
| D7 | Item-grid dot | Later, optional: colour by `ill_avail_status` once persisted (Phase 2+) |
| D8 | Dealer exposure | Statuses + ETA rounded to week + buffer; quantities only where they're shown today |
| D9 | Non-stock raw items | Staff cleanup from the warning list; no automatic change |
| D10 | Phase 0 first | Yes: ship the scope fix ahead of everything else so the portal stock comes back on |

---

## 11. As implemented (WP 7.0–7.3)

**Code** (`api/availability/`):

| File | Role |
|---|---|
| `scope.py` | Warehouses from settings (Stock / Finished Goods), legacy `ilL-Stores` fallback, `StockScopeUnavailable`, shared `FREE_QTY_SQL`. `pricing_utils` delegates to it, so portal stock uses the same scope and free formula. |
| `eta.py` | `eta()` / `late_flags()` moved from `purchasing_board` (re-exported there). |
| `structure.py` | `Catalog` (batched Items, Product Bundles, submitted active BOMs), `explode(doc)` into line trees, snapshot fallback, kit grouping by `ill_kit_key`, `kit_stamp()`. |
| `supply.py` | `bins`, `free_stock`, `incoming` (POs), `requested` (MRs), `in_production` (WOs), `own_reservations`. |
| `engine.py` | Pure allocation: finished → free → make-from → started WOs → PO (earmarked first, by ETA) → WO → MR (earmarked first). Line verdict, `units_ready`, shortages, summary and estimated ship. |
| `document.py` | `evaluate(doc)`: Quotations use the free basis; submitted Sales Orders add back their own in-scope reservations and order lines by delivery date. |
| `desk.py` | Whitelisted `get_document_availability(doctype, name)` (read permission checked); persists the result on submitted Sales Orders without touching `modified`. |

**Schema.**

- Settings: `ilL-Production-Settings` → Availability section, with `availability_warehouses`,
  `availability_build_days` (3), `availability_portal_eta_buffer_days` (5) and
  `availability_portal_enabled` (0).
- New child doctype: `ilL-Child-Availability-Warehouse`.
- Custom fields from `add_availability_fields`:
  - Quotation and Sales Order: Availability section + HTML panel.
  - Sales Order: `ill_avail_summary`, `ill_parts_eta`, `ill_avail_checked_on`.
  - Quotation Item and Sales Order Item: `ill_kit_key`, `ill_kit_template`, `ill_kit_qty`.
  - Sales Order Item: `ill_avail_status`, `ill_avail_eta`.

**Desk.** `public/js/availability_panel.js` shows:

- A summary line.
- One row per line with status, units ready and ETA. Expanding a row shows its components: need, on
  hand, free, short, and the PO/MR/WO links that cover them ("for this order", "overdue").
- A document-wide shortage table.
- Warnings, such as non-stock components and pinned BOMs for another item.
- On submitted Sales Orders with uncovered shortages, a **Request missing materials** button that opens
  ERPNext's own Request for Raw Materials.

**Tests.**

- 62 unit tests in `tests/portal_unit/test_availability_*.py`.
- 8 jsdom tests in `tests/portal_ui/availability_panel.test.cjs`.
- Bench test `api/test_availability_desk.py` (real Items, BOMs, bundle, Bins, PO and MR), added to
  CI.
- Before and after this change, the full unit suite has the same 8 failures and the jsdom suite the
  same 94; none of them are in these files.

**Checked against production data (read-only, 2026-12-03).** The engine was run over six open Sales
Orders through the REST API, with settings `Stores - ilL` / `Finished Goods - ilL`:

- `…Theater Design Company-00006`: the RA03 group is "buildable" (every profile, lens, endcap, inch
  of tape and leader is free), and the power supply is "in stock".
- `…Progressive…-00002-1`: 172.8 of 288 ft of neon is free, and the rest is on Material Request
  `MAT-MR-2026-00031` (requested, not ordered).
- Non-stock leader `FML-3C-GR` and lens kit `LNS-KIT-CRXX-OL` show up as "untracked" warnings, as
  expected under R-a.

**After deploy (`bench migrate`).**

1. Open ilL-Production-Settings → Availability. Check that the table lists `Stores - ilL` (Stock) and
   `Finished Goods - ilL` (Finished Goods). The seed patch adds them when they exist.
2. Portal stock (fixture schedules, kits) now shows numbers again instead of "unavailable".
3. Open a few real quotes and orders and compare the Availability section with what the shelf says.
   Then go on to WP 7.4.

---

## 12. As implemented (WP 7.4)

**Queue basis** (`document.evaluate_many`, `document.evaluate(doc, basis="queue")`):

- Open orders: submitted Sales Orders not On Hold, Closed or Completed, and less than 100% delivered.
- All their lines and the target's share one catalog and one set of pools.
- Each order's own in-scope reservations are added back (`supply.own_reservations_for`, one Work
  Order query for all orders).
- Lines are allocated by line due date (then order, then row). Each line sets the pools' current
  order, so earmarked supply goes to its own order first and never to another
  (`engine.Pools.mine` / `foreign`).
- Every component also reports `free_then`, the free stock left when its turn came. The panel shows
  this and how much earlier orders took.
- The result lists the orders allocated `ahead` of the document.

**Kept status and refresh** (`desk.py`):

- `refresh_open_orders()` evaluates every open order once on the queue basis and keeps each result.
- `order_stage.refresh_all` calls it every 15 minutes and after any change that queues it: Sales
  Order, Work Order, Purchase Order, Purchase Receipt, Stock Entry, Delivery Note, Sales Invoice,
  Payment Entry, and now Material Request and Stock Reconciliation.
- Opening an open order's panel on the queue basis keeps the result too; the free basis is shown
  but not kept.

**Desk.**

- **Basis switch** on the panel: "This document only" or "After open orders". When the queue basis
  is shown, the panel lists the earlier orders, linked.
- **Sales Order dashboard indicator**: "Parts: 10 lines · 8 ready · 2 waiting on parts (parts ETA
  …)", coloured by the worst line (red no supply, orange waiting, green ready, grey unknown).

**Report: Order Buildability** (Script Report, ref Sales Order).

- One row per open, undelivered order line, showing the kept status, parts ETA, order summary and
  when it was checked.
- Filters: status, hide ready lines (on by default), customer, and ship-by range.
- Summary cards: Ready, Waiting on parts, No supply, Unknown / not checked.

**Tests.**

- 76 unit tests in `tests/portal_unit/test_availability_*.py` (queue basis, per-order earmarks,
  ERPNext reservation rules, endpoint basis and keeping, refresh, report).
- 2 new `test_order_stage` tests: the sweep includes availability, and a failure never breaks it.
- 10 jsdom tests: basis switch, queue "free" column, dashboard indicator.
- The bench test now also runs the open-order, Work Order reservation and report SQL on the real
  schema.

**Checked against production data (read-only, 2026-12-03).**

- The queue basis was run over all 10 open, undelivered orders.
- Today the queue and free bases agree on every order. Nearly all open demand is plain stock lines
  that ERPNext already reserves, so the free basis already nets them. The bases only diverge when
  orders compete for the components of configured items, which the unit tests cover.
- `…Progressive…-00002-1` now shows both lines waiting on parts (parts ETA 2027-01-04), the neon
  from `MAT-MR-2026-00031`, instead of short.

**After deploy.**

- Open **Order Buildability**. Lines fill in within 15 minutes of deploy, or straight away from any
  order's Availability panel.

---

## 13. As implemented (WP 7.6, schedule adapter)

`api/availability/portal.py`:

- **Gate.** It runs only when **ilL-Production-Settings → Availability → Show Build Availability on
  Portal** is ticked. `pricing_utils.batch_stock_for_schedule_lines` calls it last. Any failure is
  logged, and the schedule keeps its existing stock view.
- **Supply.** The existing result's free stock is reused. Open POs and MRs that are **not earmarked
  for any Sales Order** are claimed in line order, so a later line only gets what earlier lines left.
- **Keys added (and nothing else):**
  - On each line: `status`, `eta` (the Monday of the week) and `eta_label`.
  - On each short component and each schedule shortage: `status` and `eta_label`.
  - On the result: `parts_eta_label`, when every waiting line has a date.
- **Dates.** The ETA plus **Portal ETA Buffer (days)** (default 5), rounded down to its Monday, and
  never earlier than the current week. Labels:
  - "Parts expected week of Dec 14"
  - "Parts requested; we will confirm the date"
  - "Parts not yet on order; we will confirm the lead time"
- **Never shown:** supplier, PO/MR names, earmarks or quantities beyond what dealers already see.
  The privacy test walks the whole result for this.
- **Schedule page.** A "Parts expected week of …" badge next to the stock summary, the label under
  each line that is not fully in stock, and labels on short components and in the "Short across the
  schedule" strip.

**Tests.** 8 unit tests in `tests/portal_unit/test_availability_portal.py` cover:

- the gate;
- week rounding and the buffer;
- earmarked supply hidden;
- line order;
- overdue dates;
- privacy;
- the wiring (off leaves the result alone; a failure keeps the old view).

The full unit and jsdom suites keep their baseline failures (8 and 94), all in unrelated label and
print-format tests.

**To turn it on:** tick the setting, then open a schedule with a short line that has an open
(un-earmarked) PO.

---

## 14. As implemented (WP 7.5 step 1: Production Board, parallel run)

**Switch.** **ilL-Production-Settings → Availability → Production Board Shortages** decides what drives
"Waiting for parts", short items, "no PO" items and the parts ETA on the Production Board, and the
"Waiting for parts" order stage:

- **Current** (default): unchanged. Unissued parts of Draft / Not Started Work Orders are checked
  against on-hand stock in every warehouse, and POs by `incoming_purchases`.
- **Availability engine**: the queue result for every open order, mapped to the board's shape by
  `production_board.gap_from_availability`.
  - `short` lists every part short after free stock.
  - `no_po` lists parts that are uncovered or only on a Material Request.
  - The ETA is the latest PO / Work Order date, or none while any part has no PO.
  - If the stock scope is missing or the engine fails, it falls back to Current and logs the error,
    so the board always renders.

The board payload carries `shortage_rule` (the rule used).

**Status rule (approved 2026-12-07).** An order with **nothing left to build** (no Work Orders and
no build points, or every Work Order done) whose stock is short is now **Waiting for parts** instead
of Pend-Ship. Its stage reads "Waiting for parts" (waiting on Vendor) with the parts ETA, or "No PO
for short parts". The other rules stay the same:

- A build line with no Work Order is still Pend-Prod / **Needs Work Orders**, short or not (see the
  missing Work Order check below).
- Holds, Stopped Work Orders and Stage Override still win over short stock.
- Under **Current** the rule changes nothing, because that rule only checks Work Order parts. It
  takes effect with **Availability engine**.

**Production Board Comparison** (Script Report, Manufacturing roles). It shows each open order's
status, ETA, short parts and parts not on a PO under both rules, and a "What differs" column. It
lists only the differences by default and writes nothing.

**First comparison** (production, read-only, 2026-12-07, 12 open orders):

- The board **status is the same on all 12**.
- The ETA differs on 2, and short parts on 11.
- The current rule found no shortages at all, because no order has an unstarted Work Order still
  waiting for parts.
- The engine finds what the current rule cannot see: stock lines, kits and parts for orders with no
  Work Orders. For example, `…Olympic Home & Theater-00003` shows "Pend-Ship", but its 4 ×
  `KIT-BN03-FR-MC-SV` need 24 × `ACC-BN03-MC`, which has no stock and nothing on order. The order
  has no packed-item rows for that kit, so ERPNext reserves nothing for it either.

**Second comparison, with the status rule** (same day, same 12 orders, before the missing Work Order
check below): the **status now differs on 8**.
All 8 move from Pend-Ship to Waiting for parts:

- 6 orders with no Work Orders whose stock lines are short.
- `…Olympic Home & Theater-00003`: both builds are done and shipped, and the kits are still short.
- `…Technology Design Associates-00003-1`: three Work Orders are done and shipped. One undelivered
  group (`ILL-GRP-e8cd…`) has no Work Order, and its tape is on `PUR-ORD-2026-00063` for Dec 19.
  It showed Waiting for parts with an ETA of Dec 19. That group still needs a Work Order, which the
  board could not see. The missing Work Order check below fixes that.

The 3 Pend-Prod orders (builds with no Work Orders) and Myriad 00002 (nothing short) are unchanged.

**Parallel run.**

1. Deploy with the setting on **Current**.
2. Open **Production Board Comparison** daily for a week, on staging first, then production. Check
   each "status" or "ETA" difference against the floor.
3. Switch to **Availability engine** when the differences are the expected ones. Switching back is
   instant.

**Tests.**

- 13 unit tests in `tests/portal_unit/test_production_board_availability.py`: the mapping, the
  switch, both fallbacks, stage and board agreement, the setting's options, and the report.
- Existing board and stage tests are green. `test_production_board.test_status_rules` and
  `test_order_stage.test_production_stages_follow_the_board` gained the nothing-left-to-build cases.
- 5 unit tests in `tests/portal_unit/test_production_board_work_orders.py` cover the missing Work
  Order check: status priority, line coverage through the real Warehouse Flow rule, the stage note,
  and the board view. The Command Center smoke test checks the queue note.
- The bench test runs the comparison report and the engine rule on the real schema.

**Still to do in WP 7.5:** the purchasing board's demand (pinned BOMs via `structure`), warehouse
shelf stock, and the item-list "free" figure, each with its own comparison.

**Missing Work Order check (approved 2026-12-07, applies under both rules).** An order is no longer
judged only by the Work Orders it has.

- `production_board.missing_work_orders` lists every undelivered build line with no Work Order. It
  reuses the Warehouse Flow's rule (`warehouse_flow.needs_work_orders`): a build line has a BOM (its
  own `bom_no` or the Item's default), and Work Orders match by `sales_order_item`. Older Work Orders
  without a line link are shared over lines of the same item.
- Any such line makes the order **Pend-Prod**. Its stage is **Needs Work Orders**, with "N build
  line(s) without a Work Order" when other lines already have Work Orders. This applies whatever the
  other Work Orders are doing (done, running or at paint), as on the Warehouse Flow. Holds, Stopped
  Work Orders and overrides still come first.
- The board row carries `missing_work_orders` (item, name, qty). The Command Center queue shows
  "Needs a work order: …" under the status.
- The board, the order stages and the comparison report all use it. It does not depend on the
  Production Board Shortages setting, so it **changes the live board as soon as it is deployed**.

Live check (production, read-only, 2026-12-07):

- `…Technology Design Associates-00003-1` (3 Work Orders done, group `ILL-GRP-e8cd…` without one) and
  `…Smart PNW-00001-1` (5 black-channel lines with a BOM, no Work Order, and no black channel in
  stock) now show **Needs Work Orders** under both rules. Before, they showed Pend-Ship under Current,
  and Waiting for parts under the engine.
- The 3 orders already on Pend-Prod are unchanged (builds, no Work Orders).
- Engine vs Current: status now differs on **6** orders, all Pend-Ship → Waiting for parts.

Known limit, the same as the Warehouse Flow: a line whose Item has a default BOM counts as a build
line even if the finished item is on the shelf.
