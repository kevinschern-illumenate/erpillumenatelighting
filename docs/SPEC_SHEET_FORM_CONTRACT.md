# Generated spec sheet form contract

What the ERP reads from and writes into a spec sheet made by the spec sheet generator (n8n, the
Webflow layout page, the PDF generator and its pdf-lib form step). Two readers depend on it:

- the website's "Download Spec Sheet" popup, `webflow_scripts/configured-spec-sheet.html` (in the
  visitor's browser);
- schedule spec submittals, `api/spec_sheet_fill.py` with `api/spec_sheet_steps.py` (on the server).

Everything below was checked on real sheets from staging (2026-12-09; the reduced copies are in
`tests/fixtures/spec_sheets/generated/`, checked by `tests/portal_unit/test_spec_sheet_contract.py`).
Items marked **(ask)** are requests to the generator's owner, not yet in the sheets.

## 1. Text fields

| Field | Type | Widgets | Filled with |
|---|---|---|---|
| `project_name` | text (`/Tx`) | one on every page | the schedule's project name, else the schedule name |
| `fixture_type` | text | one on every page | the line's Type (a power supply: the types it feeds) |
| `project_location` | text | one on every page | the line's location, else the project's |
| `line_summary` **(ask)** | text | one on every page | qty, built length, runs, watts, the supplies that power it |

A field the sheet does not have is skipped, so `line_summary` starts printing as soon as the
generator adds it. Optional, also asked for: `configured_part_number` and `quantity`.

## 2. Part Number Builder

- **`step_N`** is a radio group for builder step `N` (the template's `part_no_configurator`
  `option_step`). Its `/Opt` array lists the option codes in the template's order. **The widget
  states are indexes** (`/0`, `/1`, …), not codes: select option `i` by setting the field's `/V`
  and each widget's `/AS` to `/i`.
- **`step_0`** is the series: one option, the template code upper-cased, preselected (`/V /0`).
- **Single-option steps are preselected** (`/V /0`) and their display box is already filled.
- **A blank code** (a feed length of "none") is listed in `/Opt` under its label:
  `None (Endcap)` on sheets made from 2026-12-07, `Endcap` before. Readers match a blank
  selection to an option named `""`, `None (Endcap)`, `Endcap` or `blank` (case-insensitive).
- **`display_step_N`** is a text box above step `N`; it shows the chosen code upper-cased.
- **A free Length has no `step_N` radio**, only `display_step_N` (the fixture's step 7, a tape's
  step 6, a neon's step 5). Its value is the ordered length as the part number writes it
  (`36.0` inches for a fixture, `120` for tape).
- **An LED sheet's Coverage has no `step_N` radio** and two boxes instead of one:
  `display_step_N_width` and `display_step_N_height`, in inches, with an X printed between them.
  A Coverage of `36X48` fills them with `36` and `48`. Sheets made before 2026-12-29 have neither.
- **A step whose template row has no options is left off the sheet** (for example `led-hd-sw`
  steps 4 Mounting Method and 5 Finish). Lookup rows (`option_step` 90 and up) are never on it.

## 3. Highlights (the PDF Subject)

- The document's Subject is a JSON array of boxes
  `{code, pageIndex, x, y, width, height, isRow}` in PDF points from the page's lower left.
- `code` is a space-separated list of **alternatives**; a box is highlighted when any alternative
  matches. An alternative is a tag `<step>:<code>` or several tags joined by `+`
  (`4:100+3:WH`: output 100 **and** lens WH); every tag in it must be selected.
- **A code may itself contain `+`** (the CCT `RGB+1840K`). A `+` joins two tags only when it is
  followed by `<step>:`, so `2:RGB+1840K` is one tag and `4:100+2:RGB+1840K` is two. The
  server splits on `\+(?=[0-9A-Za-z]+:)`.
- Matching is case-insensitive. A selected blank code is the tag `<step>:` (nothing after `:`).
- A box is drawn as a yellow (`rgb(1, 0.92, 0.25)`) rectangle at 30% opacity, padded 2 × 1.5 pt
  (0 × 0.5 pt for a row box, `isRow`).
- **Older sheets** carry row labels instead of tags (no `:` in any `code`): the server reports
  their highlight style as `rows` and asks staff to regenerate them. A sheet with no boxes is
  `none` (no rules for that family yet, or a sheet made before them).
- The document JavaScript `ill_no_field_highlight` sets `app.runtimeHighlight = false`.

## 4. Version marker **(ask)**

The sheets carry no version marker yet. The server reads one when present, from either:

- a `/Keywords` token `ill-sheet:<version>`, or
- a custom document info entry `/IllSheetVersion`.

Without one it reports `inferred:<highlight style>` (`inferred:steps`, `inferred:rows`,
`inferred:none`). Bump the version when field names, the state encoding, the Subject shape or
the tag grammar change.

## 5. What the server does with a sheet

`spec_sheet_fill.fill` selects each `step_N` radio and draws its appearance into the page, fills
the text fields and `display_step_N` boxes, draws the highlights, then **flattens** the sheet
(removes every widget and the form) so copies merged into one packet cannot share values. The
page count must not change. Sheets without form fields are returned unchanged.

## 6. Stable names

Field names, the radio state encoding and the Subject shape are the contract. Renaming a field
or changing the encoding breaks both readers: tell the ERP side first, and add the new name next
to the old one for one release.
