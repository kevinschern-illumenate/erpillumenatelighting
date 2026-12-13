# Catalog Studio recipes, format 3 (Steps)

A recipe of kind **Steps** asks for inputs, then runs its steps in the browser on the changeset.
Running it saves nothing: it makes ordinary changes (open, create, change, deactivate), which the
publisher previews, adds, reviews and applies as usual. The engine is
`tools/catalog_studio_ui/src/steps-model.js`; the server only checks a body when it is saved and
reads site defaults (`catalog_studio/steps.py`).

The built-in library is `tools/catalog_recipes/library/*.yaml`, one recipe per file. Build and check
it with `python -m tools.catalog_recipes.library` (`--check` in CI), then add a dated rerun line for
`catalog_studio_builtin_recipes` to `illumenate_lighting/patches.txt` and Migrate.
`tests/library.test.js` runs every recipe's `example` against data copied from production and
requires zero tier-1 findings.

```yaml
id: N2                      # library code (speed PDR, section 6)
label: LED packages for an existing profile
job: New                    # New, Extend, Sets, Website, Components or Maintenance
description: One or two sentences for the Recipes dialog.
inputs: {...}
steps: [...]
after: [Generate Spec on each template]   # shown under the preview
example: {...}              # input values for the tests (library only)
```

## Inputs

| Key | Meaning |
|---|---|
| `type` | `text`, `number`, `pick` (a record of `doctype`), `choice` (one of `options`), `set` (a standard set; `for` limits it to sets for that DocType) or `yes_no` |
| `many` | A list: several picks or choices. A `text` or `number` input with `many` is a box with one value per line; blank lines are dropped |
| `label`, `help` | Shown on the form |
| `required` | `false` for an optional input. Everything else must be filled before Preview |
| `default` | A value, or `{from: {doctype, field, filters}}`: the distinct values of `field` on the site. Its filters may name other inputs (`{family}`) |
| `options` | For `choice`: values, or `{value, label, ...}`. Extra keys are readable as `{input.key}` |

## Patterns

- `{name}` is an input, or the records a step named with `as`. A value that is exactly `{name}` keeps
  its type: a number, a list, or a table's rows.
- `{name.field}` reads a field of the picked record, choice or loop item; `{a.table.field}` reads a
  child table's column (a list).
- `{name|slug}`, `|lower` and `|upper` change the text (`ILL-CA01-SW|slug` is `ill-ca01-sw`).
- Some pipes take an argument after a colon, a number or another input's name:
  `{record.price_per_ft_msrp|percent:percent}` raises a price by the `percent` input (`-5` lowers it;
  rounded to cents), and `{kelvin|times:0.01}` multiplies (`2700` gives `27`).
- `{name|fill}` reads an input that is itself a pattern and fills it, so a person can type
  `{record.series}: {record.sublabel}` on the form and have it filled per record.
- Inside `set` and `add_rows`, `{record.field}` is the record being changed. Inside `tables_from`,
  `{row}` is the record found.

## Steps

Every step may carry `when: <input>` (run only when the input is filled or ticked) or
`unless: <input>`.

| Step | Does |
|---|---|
| `create` | New records of `doctype`, one per combination of `for_each` (inputs or earlier records). `values` are filled per combination; `tables` gives child rows (plain rows, or `{for_each, row}` to make one row per item); `tables_from` fills a table with one row per site record that matches `filters`; `copy: <loop item>` (or `{from, except}`) starts from a record's values; `replace: {from: to}` then rewrites text everywhere (`-27K-` to `-30K-`); `copy_tables_from: {name, tables}` copies tables from a record. A record already on the site, or made twice by the step, is left out with a note (`skip_existing: false` turns the first off) |
| `open` | Reads records by `names` or `filters` into the workspace, so later steps can change or deactivate them |
| `find` | Reads records the same way without opening them: for loops, copies and patterns only |
| `set` | Sets `values` on records made or opened earlier (`to: <as name>`, `created.<DocType>` or `opened.<DocType>`) |
| `add_rows` | Adds `rows` to `table` on those records, or with `from_table: true` copies their own rows through `replace`. A row whose `key` fields match an existing row is skipped |
| `apply_set` | Applies a standard set (`set: "{drivers}"`) to records; `family` fills `{family}` in the set. `exact: true` also takes out what the set lacks: extra table rows are dropped and extra active relationship records are deactivated (Bring sets in line, M5) |
| `copy_table` | Copies `table` from one record (`from: {doctype, name}`) to others, replacing, appending missing rows, or `fill_empty`: only records whose table is still empty (`mode`) |
| `deactivate` | Deactivates opened records (Is Active off, or Disabled on) |

`optional: true` on `open`, `find`, `set` or `add_rows` keeps the preview quiet when nothing matches.

### Filters

Filters are Frappe filters, `[field, operator, value]`. A filter whose value is empty makes the step
find nothing (with a note), so a forgotten input never reads the whole DocType. To mean "any" when an
input is empty, end the operator with `?`: `[fixture_template, "in?", "{templates}"]`. `open` and
`find` read at most 200 records each; the preview says when there were more.

## Example: swap a driver (M2)

```yaml
inputs:
  old: {type: pick, doctype: ilL-Spec-Driver, label: Driver to replace}
  new: {type: pick, doctype: ilL-Spec-Driver, label: New driver}
  templates: {type: pick, many: true, doctype: ilL-Fixture-Template, label: Only these templates, required: false}
steps:
  - open:
      doctype: ilL-Rel-Driver-Eligibility
      filters: [[driver_spec, "=", "{old}"], [is_active, "=", 1], [fixture_template, "in?", "{templates}"]]
      as: old_rows
  - deactivate: {to: old_rows}
  - create:
      doctype: ilL-Rel-Driver-Eligibility
      for_each: old_rows
      copy: old_rows
      values: {driver_spec: "{new}", is_active: 1}
```
