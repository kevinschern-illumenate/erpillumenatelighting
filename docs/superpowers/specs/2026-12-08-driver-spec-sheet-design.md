# Driver spec sheet generation: design

Date: 2026-12-08, revised the same day after owner review. Decisions by the owner unless marked
"my call".

## Intent

"Generate Spec" on `ilL-Driver-Template` prints a power supply sheet like the three hand-made
references (shared drive, Products/…/Power Supplies): Universal Dimming (30W / 60W / 96W), DIN
Rail Non-Dimming (100W), Mini ELV / TRIAC (60W / 96W). Most values depend on the wattage, so those
sections are a table with one column per wattage.

The Webflow page is `https://illumenate.lighting/spec-sheet-templates/power-supply` (owner built
it, 2026-12-08).

## Owner decisions (2026-12-08)

1. **Per-wattage values live on each wattage's `ilL-Spec-Driver`.** The template calculates its
   table on save, like fixture Output Options.
2. **Certifications (Safety Compliance) and Operating Temperature are on `ilL-Driver-Template`**,
   Product Data section: one value for the whole product, never per wattage.
3. **One column per wattage; where forms differ, a line per form** (`… (JBOX)` / `… (IP66)`).
4. **Only single-unit wattages get a column.** A variant whose spec has `outputs_count` > 1
   (200W = 100W × 2) is left out of the table; it still prints in the Part Number Builder.
5. **Web listing: each wattage on its own line** (`30W: …` / `60W: …`), the value once when all
   match. The `TBD` rows go.
6. **Form is its own attribute**, not Mounting Type: new `ilL-Attribute-Driver-Form`.
7. **The owner orders the Allowed Options** to match the sheet (Control, Voltage Output, Wattage,
   Form); the driver configurator follows the row order, as controllers do.

## Design

### Data

- `ilL-Spec-Driver`, new "Spec Sheet" section: `input_frequency`, `power_factor_text`,
  `thd_text`, `efficiency_text`, `start_up_time`, `minimum_load`, `inrush_text`,
  `max_input_current_text`, `dim_current_draw_ma`. System Designer numeric fields unchanged.
- `ilL-Child-Driver-Input-Protocol`: `dimming_range`.
- `ilL-Driver-Template`, Product Data (stamped from `web_listing_schema`, part `driver_sheet`):
  `safety_certifications` (Small Text, "Certifications (Safety Compliance)"),
  `operating_temp_min_c`, `operating_temp_max_c`.
- `ilL-Attribute-Driver-Form` (my call on the name and fields, modelled on Mounting Type): `label`
  (name), `code`, `description`, `is_active`, `sort_order`. Allowed Options gain option type
  `Form`; variants gain `form` (Link); `DRIVER_VARIANT_AXES["Form"] = "form"`; the portal
  `DRIVER_STEPS` gains a Form step. Not added to Webflow attribute sync or Product Finder facets
  (drivers are not on Webflow).
- New read-only child table `wattage_specs` (`ilL-Child-Driver-Wattage-Spec`: section,
  spec_label, column_label, value) on the template, rebuilt on save. The shared Specifications
  table is not changed.

### The wattage table

Columns: distinct `max_wattage` of active variants' specs with `outputs_count` ≤ 1, ascending,
headed `f"{max_wattage:g}W"` (my call: 96W, the unit's real rating, as the reference).

| Section (page id) | Label | Source |
|---|---|---|
| Specifications (`#specifications`) | Voltage / Frequency | `input_voltage_min`/`max`/`type` + `input_frequency`: `120V - 277V AC @ 50/60Hz`; legacy `input_voltage` when min/max are empty |
| | Power Factor | `power_factor_text`, else `power_factor` `:g` |
| | Total Harmonic Distortion | `thd_text` |
| | Efficiency | `efficiency_text`, else `efficiency` `:g` |
| | Start Up Time | `start_up_time` |
| | Minimum Load | `minimum_load` |
| | Dimensions | `controller_dimensions_text(width_mm, height_mm, depth_mm)` |
| Input (`#input`) | Inrush Current | `inrush_text`, else `inrush_a` → `20A` |
| | Maximum Input Current | `max_input_current_text`, else `max_input_a` (+ ` @ {max_input_a_at_v:g}V AC`) |
| Output (`#output`) | Output Voltage | `voltage_output` → `dc_voltage` → `24V DC` |
| | Maximum Output Current | `max_wattage` → `30W` |
| Dimming (`#dimming`) | Dimming (`<protocol label>`) | each `input_protocols` row with a `dimming_range` |
| | 0-10V Current Draw | `dim_current_draw_ma` → `0.2mA` |

- Same wattage, values differing across forms: one line per form, `f"{value} ({form code})"`.
- Empty cell `—`; a row empty in every column or a section with no rows is left out.
- `#safety`: `#power-safety-cert` = `safety_certifications`; `#power-oper-temp` =
  `controller_temperature_text(min, max)`; a row with no value is hidden, both empty hides the
  section.

### Page mapping (`/spec-sheet-templates/power-supply`, source read 2026-12-08)

- Generic, already handled: `#product-name`, `#sublabel`, `#feat-img`, certification icons,
  `#dimensions` / `#spec-dims-img`, `#wiring-diagram` (Spec Gallery rows, section "Wiring
  Diagram"), `#part-no-builder`, footer.
- Series: the controller rule extends to drivers (`series_details`, `PS`, "ilLumenate AC to DC
  Constant Voltage Power Supply").
- Per section, `#spec-data-item` (first one) is the row pattern, its `#spec-data-title` the
  label and its first `#spec-data-value` the cell pattern, cloned once per column.
  `#power-wattage-title` (first one) in `#specifications .spec-title-wrapper` is the header
  pattern, one per column; with one column the headers are removed. The last row gets
  `last-row`. IDs repeat across sections, so lookups are scoped to the section.
- For drivers the generic specifications block (formatter section C) is skipped.
- Page slug: `SHARED_PAGES["Driver"]` and the n8n "Fetch Webflow Template" map become
  `power-supply`.

## Out of scope / owner items

- `#for-use-msg` ("For use with … Light Source.") is not filled for drivers: owner removes it from
  the page.
- Configured spec sheet still prints every wattage column; sublabel stays typed; drivers stay out
  of `webflow_sync_scope`.
- Reference data mismatches (96W column vs 100W code) are data for the owner.
