# Linear fixtures: two (or more) tape strips per extrusion (investigation and implementation plan)

Status: **plan only, not implemented.** Section 11 lists the decisions needed before work starts; each has a
recommended default, so work can start on the recommendations.
Paths are relative to `illumenate_lighting/illumenate_lighting/` unless they start with `tests/`, `tools/`,
`public/` or `docs/`. CE = `api/configurator_engine.py`.

## 1. What is being asked

Some extrusions are wide enough (or built in a particular style) to hold **two parallel strips of LED tape**.
For a fixture template that says so:

1. **Wattage and tape quantity follow the strips.** Total watts, W per foot of fixture, tape length in every BOM,
   cut list, stock check and driver plan count every strip.
2. **Max run length does not change.** The strips run parallel, so the run length limit stays the tape's own limit.
   (One consequence needs your confirmation: section 4.3, decision D1.)
3. **Builds list the right leader cables.** If each strip needs its own lead, a run has **two leader cables**.
4. **The template records how the strips are fed.** The author chooses between:
   - **Single feed:** the extrusion is large enough that we wire the strips together inside it (the "fancy wiring")
     and one leader feeds both strips.
   - **Separate feeds:** the extrusion is built so each strip needs its own lead.

Words used below:

- **Strip** = one length of LED tape inside the extrusion.
- **Physical run** = one stretch of fixture that is fed from one place, as today's "run".
- **Circuit** = one leader cable and one driver output. In single feed a physical run is one circuit. In
  separate feeds a physical run is `strips` circuits.
- Not to be confused with the existing **"dual feed"** (feeding one run from both ends: `end_feed_direction`,
  `end_leader_len_mm`, tape spec `max_run_double_feed_ft`). To avoid a clash, this plan and the new fields say
  "strip", never "dual".
- Not to be confused with a fixture-group "run" (one dealer-entered fixture in a multi-run group,
  `api/fixture_group_*.py`).

## 2. Where it lives: the Fixture Template

A strip count is a physical property of the extrusion, so it goes on **`ilL-Fixture-Template`**, not on the
quote and not on the tape.

Why the template and not `ilL-Spec-Profile`:

- A profile spec has one row per finish (`family` + `variant_code`). The setting would be repeated per finish and
  could disagree between finishes.
- The template is what you are editing, one record per product, and it names its profile family
  (`default_profile_family`).
- The template already carries the engine's physical constants (`leader_allowance_mm_per_fixture`,
  `assembled_max_len_mm`, `default_profile_stock_len_mm`).

Why not a customer option: the customer cannot pick it. The extrusion decides.

### 2.1 New fields on `ilL-Fixture-Template`

Put them in the **Defaults** section, after `leader_allowance_mm_per_fixture`
(`doctype/ill_fixture_template/ill_fixture_template.json`):

| Field | Type | Rule |
|---|---|---|
| `tape_strip_count` | Int, default 1 | Whole number from 1 to 4. Blank or 0 means 1. Label: "Tape strips per fixture". Description: "1 for a normal extrusion. 2 if the extrusion holds two parallel strips of tape." |
| `tape_strip_feed_mode` | Select: `Single Feed` / `Separate Feeds` | Shown and required only when `tape_strip_count` > 1. Cleared when the count is 1. Descriptions: **Single Feed**: "Strips are wired together inside the extrusion; one leader feeds all of them." **Separate Feeds**: "Each strip needs its own leader." |

The engine maths is general in the strip count. QA and the UI wording target 2. The cap of 4 only stops typos.

### 2.2 Template validation

- `doctype/ill_fixture_template/ill_fixture_template.py` `validate()`: normalise the two fields (above) and throw
  on a count outside 1 to 4 or a missing mode.
- `api/authoring_contract.py` (~line 108, the `ilL-Fixture-Template` block): add the same checks so Catalog
  Studio and the YAML builder report the error at authoring time, not at save time.
- `api/product_readiness.py` `_electrical_preflight` (line 391): add a **warning** when the strip count is above 1
  and the profile's `max_w_per_ft` is set and is below `tape W/ft x strips` (see 7.2). The engine does not enforce
  `max_w_per_ft` today, so this stays a warning at first.

## 3. The model: a run row is a circuit

Everything downstream already treats a `runs` row as "one leader, one set of watts, one driver output".
Examples: `leader_qty = runs_count`, `linear_power.select` (one circuit per run row), `cable_manifest` (one feed
cut per run row), `build_points.linear_runs` (one run per feed cut), fixture groups (one circuit per member run).

So the design keeps that meaning and puts the strip maths in **how the rows are produced**. Consumers that only
read the rows stay right without edits.

### 3.1 Run rows

Each row of `computed["runs"]` is one **circuit**:

| Key | Meaning | Present |
|---|---|---|
| `run_index` | 1..n over all circuits, in order | always (as today) |
| `run_len_mm` | physical length of this stretch of fixture (one strip's length) | always |
| `run_watts` | watts on this circuit | always |
| `leader_item`, `leader_len_mm` | this circuit's leader | always |
| `run_group` | physical run number (1..R) | only when strips > 1 |
| `strip_index` | 1..N, which strip this circuit feeds (Separate Feeds only) | only when strips > 1 and separate |
| `strip_count` | strips on this circuit (N for Single Feed, 1 for Separate Feeds) | only when strips > 1 |

Order for Separate Feeds is physical run 1 strip 1, run 1 strip 2, run 2 strip 1, and so on.

### 3.2 Totals

New helper module **`api/tape_strips.py`**: pure functions, no Frappe, unit-tested on their own.

```
strip_setup(template) -> (count, mode)          # normalised; (1, None) for any single-strip template
strips_per_circuit(count, mode) -> int          # N for Single Feed, else 1
circuits_per_run(count, mode)   -> int          # 1 for Single Feed, N for Separate Feeds
expand_runs(physical_runs, count, mode, watts_per_ft) -> list[dict]   # the row rule in 3.1
tape_material_mm(per_strip_mm, count) -> float  # per-strip length x count
```

Definitions, with `L` the per-strip tape length and `w` the tape's watts per foot (offering override first, then
tape spec, exactly as today):

- `tape_cut_length_mm` / `total_tape_length_mm` / each segment's `tape_cut_len_mm`: **stay the per-strip length.**
  Pricing (`pricing_length_basis`), the preview, labels and cut lists all use it and must not change.
- **Tape material** (what is bought and cut): `L x N`. New computed key `tape_material_length_mm`.
- `total_watts` = sum of the circuits' `run_watts` = `L_ft x w x N` in both modes.
- `runs_count` = number of **circuits** (this is what the power planner, `leader_qty` and the 100-run guard need).
  New computed key `physical_runs_count` = R.
- `leader_qty` = `runs_count` (unchanged rule: one leader per circuit).

### 3.3 Identity rule: single-strip builds do not change

Follow the pattern already used for `equal_length_runs`: **the new keys appear only when the strip count is above
1.** Then every existing single-strip build keeps its exact `computed`, components, cables and `config_hash`.

New computed keys, present only when strips > 1:
`tape_strip_count`, `tape_strip_feed_mode`, `physical_runs_count`, `tape_material_length_mm`,
`watts_per_ft_per_strip`, `watts_per_ft_total`.

`api/linear_build.py`: strip builds seal as `ENGINE_VERSION = "linear-3"`; single-strip builds stay `linear-2`
(same mechanism the Ship-in-Pieces mode already uses to set its own engine version). The build's identity then
says which rules made it.

## 4. Engine changes (`api/configurator_engine.py`)

There are two run planners and both need the change.

| Path | Function | Run planning lines |
|---|---|---|
| Single segment | `_compute_manufacturable_outputs` (3010) | max run 3191-3229, rows 3238-3261, totals 3263-3267 |
| Multi segment | `_compute_multisegment_outputs` (1783) | max run 1842-1880, phase 2 rows 2137-2205, totals 2256-2260 |

### 4.1 Read the template

At the top of each planner: `count, mode = tape_strips.strip_setup(template_doc)`. Derive
`strips_on_circuit = strips_per_circuit(count, mode)`.

### 4.2 Watts and run rows

1. Plan the **physical** runs exactly as today (full runs then remainder, or `equal_run_lengths`), using the max
   run from 4.3.
2. Per physical run, `run_watts = run_ft x w x strips_on_circuit`.
3. Call `expand_runs(...)` to turn physical runs into circuit rows (3.1). `total_watts` sums the circuit rows.
4. Set `runs_count = len(circuit rows)`, `leader_qty = runs_count`, and `physical_runs_count`.
5. Multi-segment: `segment_index` on each row keeps its meaning (the segment where the physical run starts), and
   both circuits of a physical run share it.

### 4.3 Max run length (decision D1)

- **Voltage-drop limit** (`voltage_drop_max_run_length_ft`) is per strip and does not change. The strips are in
  parallel, each carrying its own current.
- **Watt limit** is per *lead and driver output* (`MAX_WATTS_PER_RUN` = 85 W, or the largest usable supply output
  via `linear_power.run_watt_limit`). It is the load on one circuit.
  - **Separate Feeds:** each circuit carries one strip, so `max_run_ft_by_watts = cap / w`. **Unchanged.** This is
    your "max run stays the same".
  - **Single Feed:** one circuit carries all strips, so `max_run_ft_by_watts = cap / (w x N)`. The effective max run
    is `min(voltage-drop limit, that)`. It stays the same whenever voltage drop is the binding limit, and gets
    shorter when the watt cap is.

Recommendation: apply the cap to the combined circuit in Single Feed. Otherwise a single 85 W leader and driver
output could be asked to carry 170 W, and the build would fail later in the power planner
("No compatible supply allocation...") instead of splitting into runs. The existing `override_max_run_ft` still
replaces both limits when staff need an exception. Report both numbers (`max_run_ft_by_watts` already is).

Worked example (4 W/ft tape, voltage-drop limit 16.4 ft, 85 W cap, 20 ft of fixture):

| | Max run | Physical runs | Circuits / leaders | Total watts | Tape bought |
|---|---|---|---|---|---|
| Today (1 strip) | 16.4 ft | 2 (16.4 + 3.6 ft) | 2 | 80 W | 20 ft |
| 2 strips, Separate Feeds | 16.4 ft (same) | 2 (16.4 + 3.6 ft) | 4 (65.6, 65.6, 14.4, 14.4 W) | 160 W | 40 ft |
| 2 strips, Single Feed | 10.6 ft (watt cap, 85 / 8) | 2 (10.6 + 9.4 ft) | 2 (85 W, 75 W) | 160 W | 40 ft |

### 4.4 Leader item and length

- Item: the same `ilL-Rel-Leader-Cable-Map` lookup as today. Every circuit uses the same leader item.
- Length: **every circuit in physical run 1 uses segment 1's start leader length** (`start_leader_cable_length_mm`,
  as today for run 1). `cable_manifest` currently applies that override only to the first row (`i == 0`); change
  it to every circuit whose `run_group` is 1 when strips > 1.
- Later physical runs today get `run.leader_len_mm`, which is the 15 mm *allowance*, not a cable length
  (already an open defect: `docs/LINEAR_SEGMENT_ALIGNED_RUNS_PLAN.md` section 3.4, decision D1). Strip builds must
  not inherit it. For strips > 1, later runs' leaders use run 1's leader length. Single-strip builds are
  untouched, so their identity is unchanged. If the aligned-runs plan lands first, take its per-feed lengths.

### 4.5 Jumpers between segments and end leaders (decisions D2, D3)

- **Separate Feeds:** each strip is its own circuit all the way along, so a jumper joint needs **N jumper cables**
  (one per strip). An end leader (the existing second feed at the far end) is likewise **N** cables.
- **Single Feed:** recommended **one** jumper per joint and one end leader. The next segment re-bridges its strips
  at its start. If production's practice is a jumper per strip, set the rule to N (one line in `tape_strips`).

### 4.6 Endcaps, profile, lens, mounting

Unchanged. There is one extrusion. (Separate Feeds sends two cables out of one endcap; that is an endcap-style
fitment question for the product, not a calculation. D6.)

### 4.7 Validation (`_validate_configuration`, `_validate_computed_edge_cases`)

- Run-count guards (`MAX_REASONABLE_RUNS` 50, `MAX_ABSOLUTE_RUNS` 100) count circuits. Strip builds hit them 2x
  sooner. The messages should name physical runs too.
- Warn when `watts_per_ft_total` exceeds the profile's `max_w_per_ft` (7.2).

## 5. Power supplies (`api/power_planner.py`, `api/linear_power.py`)

- `linear_power.select` builds one circuit per run row and `select_plan` requires `len(run_loads) == runs_count` and
  loads summing to `total_watts`. Because 3.2 sets `runs_count` to the circuit count, both hold with no change.
- **Limit to plan around:** `power_planner.MAX_CIRCUITS = 12` (the supply search is an exact subset search). Separate
  Feeds doubles the circuits, so a fixture over six physical runs (about 100 ft at 5 W/ft) or a group totalling over
  12 circuits stops with "Power plan exceeds the supported search size". Options, in order of effort:
  1. Ship as is and keep the message (it already says engineering review is required). Recommended for v1.
  2. Collapse identical circuits in `plan_power` (pairs of equal loads) before the search.
  3. Raise the limit with a smarter search.
- Allocation mode is unchanged: `per_run` gives each circuit its own output, `grouped` lets the two strips of a
  run share an output when the combined load fits.
- The power-supply lines (`api/power_supply_lines.py`) are driven from the plan and need no change.

## 6. Cables and the "builds listing" (`api/linear_build.py`, `api/cable_materials.py`)

`cable_manifest(fixture)` is the one cut list that BOMs, stock checks and travelers share.

- **Feed cuts:** one per run row (circuit). Strip builds therefore list **two leader cables per physical run in
  Separate Feeds**, and one in Single Feed. Keys stay unique: `feed-{run_index}` (already per circuit).
- **New cut fields** (only when strips > 1): `run_group`, `strip` (1..N or null). The traveler prints them.
- **Roles:** first circuit `leader`, all others `additional feed` (as today). `build_points.linear_runs` counts
  both roles, so Separate Feeds scores two powered circuits per physical run, which matches the extra labour.
- **Jumpers and end leaders:** emitted N times per 4.5. First copy keeps today's key (`end-{segment}`), copies
  2..N get `end-{segment}-s{k}`.
- **Custom-length leaders** (wire plus connector, `cable_materials.cable_rows`) work per cut, so each strip's
  lead is built independently.

Customer-facing and shop text: `Leader` lines say which strip and run: "Run 1, strip A: leader 72 in".

## 7. BOMs and material

### 7.1 BOM rows (`api/manufacturing_generator.py`)

| Role | Change |
|---|---|
| Profile, lens, endcaps, mounting | none |
| **LED tape** (`build_fixture_bom_items`, ~line 1023) | quantity = per-strip total x strips. Use `tape_strips.tape_material_mm`. |
| Leaders / jumpers / end leaders | come from `cable_manifest` (section 6), already per cut |
| Drivers | from the driver plan (section 5) |

`_calculate_total_tape_length` (line 1924) keeps returning the per-strip length. Add a sibling that returns tape
material (per-strip x strips) and use it for BOM quantity and for stock. Callers that want the per-strip length
(pricing, descriptions, preview) stay on the old function.

Remarks, item description and traveler text that say "Total Tape Length" (lines ~1437-1447, 1532-1612) should say
"Tape: 2 strips x 20.0 ft = 40.0 ft".

### 7.2 Profile heat limit

`ilL-Spec-Profile.max_w_per_ft` ("Max Tape Load") is the extrusion's rating. It is read by
`system_design/drawing_checks.py` (`PROFILE_OVER_WATTS`) and `system_design/cad_readiness.py`, not by the
configurator engine. Two strips double the load on the extrusion, which is probably why only some extrusions can
take them. Compare `watts_per_ft_total` to it in the engine validation and in the template preflight (2.2), as a
warning first.

### 7.3 Stock availability and pricing

- `api/pricing_utils.py` (~line 461, legacy path) builds the stock list from `_calculate_total_tape_length`:
  switch to tape material. Version-2 builds already read the sealed `components`, so they are right once 7.1 is.
- **Price:** `_calculate_pricing` prices `$/ft x per-strip length` (`price_per_ft_msrp`, `pricing_length_basis`) and
  adds the driver plan. Leave it. Author the second strip's cost into the template's `price_per_ft_msrp`.
  Drivers are priced from the plan, so extra supplies show up in price on their own. The pricing adder breakdown
  should state the strip count so a quote reads sensibly (D5).

### 7.4 Ship in Pieces (`api/fixture_fulfillment.py`, behind the production flag)

`split_runs` places jumpers by walking the run rows in order along the tape. Duplicated circuit rows (Separate
Feeds) would put the second strip's run "after" the first, so jumper positions land on the wrong light engine, and
Single Feed needs tape per engine x strips. For v1 either make `split_runs` group-aware (use `run_group` offsets;
tape per engine = `run_len x strips`; one lead per circuit) or, if the flag is off in production, **refuse the
combination with a clear message** until it is done. The flag is `ilL-Production-Settings` read by
`fixture_fulfillment.split_enabled()`.

## 8. Light output (lumens) and the part number

Two strips deliver about twice the light per foot. Today every output calculation is
`tape lm/ft x lens transmission`, with no strip factor. Left alone, the configurator offers the wrong fixture
outputs, auto-selects tape twice as bright as needed, and prints a one-strip output code.

Add one shared function in `api/tape_selection.py`:
`delivered_lm_ft(tape_lm_ft, transmission, strips=1)` = tape lm/ft x transmission x strips. Use it in every place
below; the strip count always comes from the template.

| Where | Line | Change |
|---|---|---|
| `configurator_engine.get_delivered_outputs_for_template` | CE 4879 | `delivered_lm_ft` x strips. The tape chosen for a target output uses target / strips (`tape_selection.closest_tape` takes the strips, so CE 4906 and 5141 pass it). |
| `configurator_engine.auto_select_tape_for_configuration` | CE 5115 | same |
| `ilL-Configured-Fixture._get_fixture_output_code` | `doctype/ill_configured_fixture/ill_configured_fixture.py:479-529` | `tape_output_value x transmission x strips` before the closest fixture-level match. This feeds `sku_fixture_output_code` (line 198) and the part number (line 353). |
| `template_delivered_lumens.rows_for` | `template_delivered_lumens.py:81-121`, `table` line 51 | multiply `delivered` by strips (the template-level lumens table on the spec sheet and Webflow). |
| `api/exports.py` | 270-300 | the fallback that recomputes delivered lm/ft when `estimated_delivered_output` is empty needs the factor. |
| `ilL-Configured-Fixture.estimated_delivered_output` | wherever the fixture saves it | store the fixture-level (all strips) value. |

The **customer-visible part number is the same shape** for a template that goes from one strip to two (it holds
the template's profile family, output code, lens, mounting, finish, length and feed). That is correct for a new
template. But because the output code now includes strips, two templates that share a profile family and differ
only in strip count could print identical part numbers. If that can happen, give them different series codes. The
sealed `config_hash` and the Item code (`ILL-CF-<hash>`, `build_item_code`) always differ, so nothing collides in
ERPNext.

`_generate_part_number` also uses only segment 1's leader length (line 413). In Separate Feeds both leaders in
physical run 1 share that length (4.4), so no change.

## 9. Documents and outputs

Verdicts: **A** = wrong for a multi-strip fixture unless changed; **B** = right automatically once the engine rows
are right; **C** = display wording or label only.

### 9.1 Sealed build and Desk documents

| Document | What it reads | Verdict | Change |
|---|---|---|---|
| `ilL-Configured-Fixture` (build) | `computed`, `runs`, `segments`, cable manifest, components | A | Add `tape_strip_count` (Int, read only, next to `tape_offering` in Selected Options) and `tape_strip_feed_mode` (Data, read only). Add `run_group`, `strip_index`, `strip_count` Int columns to `ilL-Child-Configured-Run`. Put the strip count in the build snapshot `inputs`/`computed` too, so a traveler or submittal reads a sealed value, not the live template. `engineering_sources.capture` seals tape, offering, profile, lens and driver only, never the template. |
| `ilL-Configured-Fixture` hash and name | `finish()` fingerprint | B | Already includes `computed`, `components`, `cables`. New keys only when strips > 1 (3.3), so old builds keep their hash. |
| Legacy (non-v2) hash `_compute_config_hash` | template name only | C | Not changed. Changing a template's strips after legacy builds exist is not reflected in them; v2 builds are unaffected. |
| BOM and Work Order | sealed `components` | B after 7.1 | Tape line doubles; cable lines come from the manifest. `assert_bom` and `item_belongs_to_build` compare against the sealed components, so no change. |
| Work Order traveler `manufacturing_order.traveler` | `cables`, power plan | A | Print the strip and run group on each cable line (section 6) and tape as "N strips x length". |
| Quotation and Sales Order lines | `build_links` copies `runs_count`, `total_watts` to `ill_runs_count`, `ill_total_watts` | B | `ill_runs_count` now counts circuits. Keep that and relabel it "Circuits / leaders" where shown. |
| Product Bundle and light engines (Ship in Pieces) | `fixture_fulfillment.plan` | A | See 7.4. |
| Build points (`build_points.linear_runs`) | feed cuts by role | B | A circuit is a "run" for points. Separate Feeds scores two per physical run, which matches the extra work. Single Feed scores one; if the bridging takes extra shop time, add an adder (D4). |

### 9.2 Printed and exported

| Output | Source | Verdict | Change |
|---|---|---|---|
| Work Order traveler print format | `printing.py:640-675`, `print_format/ill_work_order_traveler/ill_work_order_traveler.html:49-72` | A | "Tape cut length" and the per-segment "Tape" column are per-strip lengths, so a cutter would cut one strip. Print "Tape: N strips x length (total)", and show the run group and strip beside each leader in the runs table. Total watts and the runs table are otherwise right. |
| Labels | `api/labels.py:605-637` | B | Watts = `total_watts`. No per-run label rule exists, so none changes. |
| Schedule exports (HTML, PDF, Excel, CSV) | `api/exports.py` 253, 408, 517, 535, 1029, 1123, 1231 | B | Watts and run counts come from the build. Label the run column "circuits". Delivered lm/ft fix is in section 8. |
| Compare and portal summaries | `portal/compare.py` 150-237; `api/portal.py:1869, 3805` | B | Same. |
| Line power on schedule lines | `api/line_power.py` 245, 296-343; `api/line_power_math.py:158-172, 295-306` | A for display | `watts_each` (the build's `total_watts`) is right. The "W/ft" and "Max run" text come from the tape spec and are per strip. Show fixture W/ft (`watts_per_ft_total`) when the build carries it, and the build's own max run (`max_run_ft_effective`) rather than the spec's. |
| Spec sheet line summary `api/spec_sheet_steps.py:134-136, 549-575` | build fields | B | "N runs" counts circuits; reword to "N feeds" (C). |

### 9.3 Template-level published data (spec sheets, Webflow, CAD)

These are written from the **tape spec**, so they are one-strip numbers. Multiply by the template's strip count
at the point the per-foot value is read.

| Where | Change |
|---|---|
| `template_calculations.py:724-786` (rows "Watts per Foot", "Max Footage per 100W Supply", "Max Run Length") | W/ft = tape W/ft x strips (and use the offering's `watts_per_ft_override`, which this code ignores today). "Max Footage per 100W Supply" = 80 / fixture W/ft. "Max Run Length": Separate Feeds unchanged; Single Feed = min(voltage drop, cap / fixture W/ft) per 4.3. Add a "Tape Strips" row so the spec sheet says "2 strips, single feed". |
| `template_output_options.py:58-198` (child rows `fixture_wattage`, `max_run_length`, `max_footage_100w`) | same arithmetic. These feed the generated spec sheet and `n8n_workflows/lib/spec_sheet_record.js`. |
| `template_delivered_lumens.py:81-121` | section 8. |
| `api/spec_sheet_export.py` 529-530, 819-820, 932-935, 1563-1566, 1854-1865 | apply the multiplier where the `watts_per_foot` dicts are built (529, 819). `_max_footage_per_100w_supply` (338) follows. |
| `api/spec_sheets/fixtures/st_helens_sf_sw/model.json:44-94` | static rows for one product; regenerate if that template ever becomes multi-strip. |
| `api/webflow_configurator.py:108, 191` | hard-coded "Maximum length is 30 ft". Display only; leave unless the multi-strip max length differs. |
| Webflow Tape/Neon export (`webflow_export*.py` 2072-2125 / 2661-2720) | Tape/Neon templates only. No change. |
| `api/spec_submittal.py:119-125` and 336-344 | The `MAX_FOOTAGE_100W` transform and any mapping that reads `ilL-Spec-LED Tape.watts_per_foot` give one-strip values (A). Mappings that read `ilL-Configured-Fixture.total_watts` are right (B). **Audit the `ilL-Spec-Submittal-Mapping` rows on the site** (the code cannot say which exist). The virtual field `__start_leader_cable_len_mm` (336-344, declared in `doctype/ill_spec_submittal_mapping/ill_spec_submittal_mapping.py:83`) returns segment 1's leader only; add a `__leader_cable_count` virtual field so a submittal can say "2 leaders". Tests: `api/test_spec_submittal_computed_fields.py:25-71`. |

## 10. Authoring, portal UI, drawing import and CAD

### 10.1 Authoring the new template fields (every place a template field has to appear)

- **DocType**: `doctype/ill_fixture_template/ill_fixture_template.json`: `field_order` (the Defaults block ends at
  `leader_allowance_mm_per_fixture`, ~line 25) and the field definition (~line 207). Existing records read blank
  as 1, so no backfill patch is needed.
- **Catalog Studio**: no field allow-list. Its schema is read live from the DocType meta
  (`catalog_studio/meta.py`, `catalog_authoring/schema.py`), so the two fields show up in the template inspector and
  tables after `bench migrate`. Nothing to edit there. (`tools/fixture_builder` and `tools/yaml_builder_ui` are
  retired; `docs/B2B_AUTHORING_FIELD_REGISTER.md` line 35 still names the old tool.)
- **Validation**: `api/authoring_contract.py` (2.2).
- **Starter library and recipes**: `tools/catalog_recipes/starters/*.yaml` and `examples.py` write full template
  field dumps into `catalog_studio/builtin/{starters,examples}.json`. Do not edit the new fields in; a missing
  key means 1. If the dumps are regenerated for any reason, run
  `python -m tools.catalog_recipes.starters` and its `--check`, and add the dated rerun line the README asks for in
  `patches.txt`.
- **Per-family YAML** (`tools/catalog_expansion/catalogs/fixture_*.yaml`): only a 2-strip template needs the keys.
- **CAD catalog export** (`system_design/cad_catalog.py`): see 10.4.
- **Docs**: a line in `docs/B2B_AUTHORING_FIELD_REGISTER.md` (the Linear template row, ~line 13),
  `docs/CAD_CATALOG_TEMPLATE_EXPORT_PLAN.md` (~117, 277), `api/README.md` (~87), `api/IMPLEMENTATION_NOTES.md` (~15).
- **Authoring UX** (so the author can "notate" it clearly): put the two fields in their own **"Tape Strips"**
  section after Defaults, show `tape_strip_feed_mode` only when the count is above 1, and show a read-only
  summary under them, for example "2 strips x 4 W/ft = 8 W/ft of fixture. One leader feeds both strips." The
  summary is computed from the template's default tape offering, so the author sees the effect while flushing out
  the template. The template JS (`doctype/ill_fixture_template/ill_fixture_template.js`) is the place.

### 10.2 Portal configurator (Add / Edit Fixture, Desk Quotation dialog)

The results panel reads engine values and shows them correctly (**B**): counts and watts in
`public/js/configurator/fixture_steps.js:1097-1132`, `coordinator.js:1411-1459`, `portal/edit_fixture/page.js:914-945`
(the three copies are the same code). Display work:

- **Label** "LED Tape Runs" (`templates/includes/configurator_fixture_form.html:265`, `coordinator_form.html:293-309`)
  becomes "Leader cables / circuits". Two rows with the same length and segment would otherwise look like a
  duplicate, so add a **Strip** column (A/B) from `strip_index`, and a line "2 tape strips, single feed" or
  "2 tape strips, separate feeds" from `tape_strip_count` and `tape_strip_feed_mode`. Show `leader_qty` (not
  shown today).
- **Build preview** (`public/js/configurator/build_preview.js`) is **wrong** for strips:
  `linearRuns` (100-136) lays `computed.runs` end to end along the per-strip tape total and, when the runs add up
  to more than the tape, shrinks every run by `stretch = tapeTotal / runTotal` (~line 118). With Separate Feeds the
  rows add up to 2x, so runs are drawn half length. Fix: when `run_group` is present, place one block per physical
  run (use `strip_index` null or 1), draw "x2" or two parallel thin bars in it, and count feeds from the number
  of rows (lines 229 and 241) rather than from blocks. Update `tests/portal_ui/build_preview.test.cjs`.
- **Fixture group editor** (`fixture_group_editor.js:526-565`) and `api/fixture_group_configurator.py:119-165`:
  circuits and total watts are right (**B**) as long as `runs_count` is circuits. The leader text shows one
  leader (`leader_length_mm`, `group_display._member`, `group_summary.html`); add "x2 leaders" for strip builds
  (**C**). Remember the 12-circuit planner limit applies across a whole group (5).
- Nothing the dealer types changes, so no allow-list (`group_contract`, `configured_product_builder` key tuples,
  `drawing_import` keys, the JS `collectSegments` family) needs a new key. If this later becomes a per-line choice,
  those are the lists to extend: `api/group_contract.py:116,191-193`, `api/configured_product_builder.py:610,690,1071,1096,1114`,
  `portal/drawing_import.py:881,904`, `fixture_steps.js:968,1013`, `coordinator.js:54,1228`,
  `shared_configurator.js:266`, `fixture_group_editor.js:464`.

### 10.3 Drawing import, supply planning and schedule

- `portal/drawing_import.py:1231-1236` says "Splits into {runs_count} runs (max run X ft)". With Separate Feeds
  `runs_count` is circuits, so a drawn run within the limit would say it splits into 2. Read
  `physical_runs_count` for this message (fall back to `runs_count`).
- `portal/drawn_supply.py:75-81` divides watts evenly over `runs_count` circuits. That is right when `runs_count`
  is circuits (this plan's rule), so document that rule next to `runs_count` and leave the code.
- `system_design/expansion.py:216-234` creates one design run per `doc.runs` row, and group builds pair member runs
  with circuits by position (321). Both are right only while rows are circuits (this plan's rule). Carry
  `run_group` and `strip_index` into the design run so the designer can show both strips as one physical run.
- `api/line_power.py:296-305` and `line_power_math.py:295-319` (Rating and summary text: 8 W/ft x length must
  match "W each"): multiply W/ft by `tape_strip_count`, read from the build (add the field to `BUILD_FIELDS`,
  `line_power.py:72-80`). `public/js/line_power.js:114,139` then shows the right Rating and Max Run.
- `api/reconciliation.py:189` expects the leader Item to be in the BOM; two leaders of the same Item still satisfy
  it (**B**).
- `api/unit_conversion.py:333-350` maps mm keys to inches; add `tape_material_length_mm` -> `_in` if the portal
  shows it.

### 10.4 CAD, Bluebeam and System Designer (the part that recomputes from the tape spec)

These tools recompute W/ft and run splitting from the **catalog** (tape W/ft x length) rather than from a sealed
build, so they need the strip count in the catalog they read.

- **CAD catalog export** `system_design/cad_catalog.py`:
  - Read the new template fields in `load_templates` (~1371-1383, with the `_present` guard so an older site still
    exports).
  - Emit `tape_strips` and `strip_feed_mode` in `fixture_template()` (535-553), and fixture-level `w_per_ft`
    (tape x strips) in `linear_tape` (347-362) and `linear_options` (366-470; the delivered lumens at 460 also
    x strips).
  - `META_FIELDS` (~1291) is shared with the tape template list, so add the fields only to the fixture list.
  - Add a flag to `FEATURES` (~90) so an older toolkit warns instead of mis-reporting; bump `SCHEMA`
    (`cad-catalog/1`) only if the toolkit requires it.
  - Test and fixture files: `tests/portal_unit/test_cad_catalog.py` (~280, 711),
    `tools/system_designer/fixtures/cad/catalog.sample.json` (~100-108), `catalog-records.json`.
- **AutoCAD toolkit (LISP)**: `tools/cad_toolkit/lisp/il-catalog.lsp:109-127` (`il-linear-variant`) and
  `il-model.lsp:46-81` (`il-run-hint`), `il-math.lsp:35-105` (`il-max-run-ft`, `il-run-split`, `il-run-watts`) take
  `w_per_ft` from the variant. If the export sends fixture-level `w_per_ft` (above), the hints show the right watts,
  and the split uses the same cap rule as 4.3 only if the cap is applied to the circuit: in Single Feed the
  fixture-level W/ft already does that; in Separate Feeds the circuit W/ft is the per-strip value, so export
  both (`w_per_ft` = fixture total for display, `w_per_ft_circuit` for the split). The profile heat check
  (`il-model.lsp:373-377`, `PROFILE_OVER_WATTS`) then compares the fixture total to `max_w_per_ft`, which is the
  right comparison (7.2).
  Mirrors to update in lockstep: `tools/cad_toolkit/reference/cad_subset.py` (52, 62, 97, 128), the golden files
  `tools/system_designer/fixtures/cad/lisp-subset.json` and `check-cases.json`, and
  `tests/portal_unit/test_cad_lisp.py` (~1816-1829) and `test_cad_subset.py`. The Python port
  `system_design/drawing_checks.py` deliberately returns no variant for linear fixtures (351-374, 481-491), so it
  does not diverge from this plan.
- **System Designer engine** (`tools/system_designer/packages/engine/src`): `loads.ts:12-13`, `bom.ts:20` and
  `derive.ts:31` recompute watts and tape from tape W/ft and ONE strip length, ignoring `run.watts`; its server
  port is `system_design/verify.py:143-167, 195-202`. Add a `strips` multiplier to the design `Run`/`Load`
  (`core-schemas/src/design.ts:113-114`), set from `system_design/expansion.py:216-234`, and apply it in `loads.ts`,
  `bom.ts` and `verify.py` together. For Separate Feeds, two design runs of one strip each are also correct and need
  no multiplier; pick one representation for the designer and keep it identical in `verify.py`. Recommended:
  **one design run per circuit** (already what `expansion.py` produces from `doc.runs`), with `strips` = 1 for
  Separate Feeds and N for Single Feed.
  `packages/engine/src/runs.ts:63-80` compares a run's length to `maxRunFtEffective`, which is right once 4.3 sets it.
- **Bluebeam kit**: `system_design/bluebeam_kit.py:146-166, 178, 340` ("ilL W-ft" and "ilL Max run (ft)" tool
  columns) shows per-strip W/ft: multiply by strips. Tests: `test_bluebeam_kit.py:156-172`.
- **Product finder** `portal/product_finder/facts.py:221-233` (the lumens-per-foot facet): same delivered-output
  rule as section 8.


## 11. Decisions needed

Each has a recommendation. Work can start on the recommendations; D1 is the only one that changes numbers a
customer sees.

- **D1: Watt cap in Single Feed.** Your note says max run stays the same. That is exact for Separate Feeds and for
  Single Feed when voltage drop is the limit. When the 85 W / supply-output cap is the limit, one leader carrying
  both strips has twice the load per foot, so the run has to be shorter (4.3 example: 10.6 ft instead of 16.4 ft).
  Recommended: apply the cap to the combined circuit (so the build splits into runs instead of failing in the
  power planner). Alternative: keep max run strictly unchanged and rely on `override_max_run_ft`; risk is a 170 W
  circuit on an 85 W lead.
- **D2: Jumpers at a segment joint in Single Feed.** Recommended: one jumper, strips re-bridged in the next
  segment. Alternative: one per strip. (Separate Feeds is always one per strip.)
- **D3: End leaders (second feed at the far end).** Recommended: Separate Feeds emits one per strip; Single Feed
  one. Alternative: refuse end feed on multi-strip templates in v1.
- **D4: Single Feed bridging.** Is the "fancy wiring" extra labour or material? Options: nothing (traveler note
  only, recommended), an adder in `build_points` (extra points per run), and an optional bridge wire Item on the
  template (`strip_bridge_item`, `strip_bridge_len_mm`, quantity per physical run) that adds a BOM line.
- **D5: Price.** Recommended: no formula change; author the second strip's cost into `price_per_ft_msrp`, and show
  the strip count in the price breakdown text. Alternative: a per-strip price field on the template.
- **D6: Product fitment of two cables out of one endcap** (Separate Feeds). Calculation is the same. Decide whether
  the endcap style or the profile spec needs a flag, or whether the author's choice of endcap styles is enough.
- **D7: Profile heat limit.** Compare `tape W/ft x strips` with `ilL-Spec-Profile.max_w_per_ft`: warning only
  (recommended) or a hard error.
- **D8: Existing templates and builds.** Default of 1 means nothing changes until you set a template. Changing a
  template that already has quotes or orders only affects builds made after the change. Recommended: show a
  warning on the template when its strip count changes and open Quotations or Sales Orders reference it.
- **D9: Circuit limit.** Keep `MAX_CIRCUITS = 12` in v1 (5), or collapse paired circuits.

## 12. Tests

Run the repo's unit tests from the repo root:

```bash
PYTHONPATH=tests/portal_unit:. python3 -m unittest test_equal_length_runs test_linear_builds test_build_points test_cable_materials
```

(They use Frappe doubles through `tests/portal_unit/test_services.py`; no bench needed. The last run of those four
modules passed, 51 tests.) Add:

**New**
- `tests/portal_unit/test_tape_strips.py`: pure helper tests. Count and mode normalisation (blank, 0, 1 gives
  `(1, None)`); `strips_per_circuit` and `circuits_per_run` for both modes; `expand_runs` rows and order;
  watts sum equals `L_ft x w x N`; tape material.
- Engine cases in `test_equal_length_runs.py` style (`tape_docs` helper) or a new `test_tape_strip_runs.py`:
  the worked example in 4.3 for both modes (circuits, leaders, watts, max run) for the single-segment and the
  multi-segment planners; equal-length runs; `override_max_run_ft`; the identity rule (a one-strip template gives
  byte-identical `computed`).
- `test_linear_builds.py`: Separate Feeds lists two leaders per run, strips share run 1's leader length, keys unique,
  jumpers x N, end leaders x N; Single Feed lists one; the sealed hash of a one-strip build equals the pre-change
  hash.
- BOM: tape quantity x N; leaders and jumpers rows; no change to profile, lens, endcaps and mounting.
- `test_build_points.py`: points by circuit.
- Power: circuits equal `runs_count`; planner accepts 12 and gives the existing message at 13.
- Light output: `delivered_lm_ft` with strips; auto-select picks tape of target / strips; the sku output code.
- Template validation and `authoring_contract`: count 0, 5, "abc"; mode missing with count 2; mode cleared with
  count 1.
- Fulfillment: `split_runs` per `run_group` (or the refusal message).
- Spec rows (`template_calculations`, `template_output_options`, `spec_sheet_export`) with strips 1 and 2; the
  submittal `__leader_cable_count`.

**Expected values that move**
- None for one-strip templates (that is the identity rule). Run the full portal unit suite to prove it.

**Manual staging pass**
1. Set a test template to 2 strips, Separate Feeds. Configure 20 ft in the portal. Check the results: circuits,
   two leaders per run, watts, delivered output, build description.
2. Save to a schedule; quote it; make a Sales Order; submit it.
3. Check the Item, the BOM (tape x2, leaders, jumpers), the Work Order traveler and print, the label, the power
   supply lines, and the spec submittal.
4. Repeat for Single Feed. Repeat from the Desk Quotation dialog. Repeat with a multi-segment fixture and a
   fixture group.
5. Reopen an older one-strip line for another template and confirm nothing changed.

## 13. Order of work

1. `api/tape_strips.py` and its tests; template fields, validation, authoring contract, readiness warning.
2. Engine: both run planners, watts, max run, leader length, `computed` keys, `linear-3`.
3. `cable_manifest`, BOM tape quantity, traveler and print text, build points, `ilL-Configured-Fixture` and
   `ilL-Child-Configured-Run` fields.
4. Light output (section 8) and the template-level published data (9.3).
5. Fulfillment (7.4), line power text, submittal field.
6. UI and CAD (section 10).
7. Staging pass, then production.

Order matters in one place: finish step 2 and the light-output change before anyone authors a real multi-strip
template, or its published spec numbers and part-number output code will be one-strip values.
