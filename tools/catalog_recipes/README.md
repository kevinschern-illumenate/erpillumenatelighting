# Catalog Studio built-in recipes

Catalog Studio's **Recipes** dialog lists built-in recipes from two sources, both kept here and
written to `illumenate_lighting/illumenate_lighting/catalog_studio/builtin/`:

| Source | Command | Writes |
| --- | --- | --- |
| `starters/*.yaml`: complete product families copied from active products by `tools/catalog_expansion/starters.py`, renamed to code `DEMO` and series `Example Series` | `python -m tools.catalog_recipes.starters` | `builtin/starters.json` |
| `examples.py`: one minimal, illustrative catalog per product type | `python -m tools.catalog_recipes.examples` | `builtin/examples.json` |
| `library/*.yaml`: recipes with inputs and steps (format 3, kind Steps), one per job in the speed PDR's library | `python -m tools.catalog_recipes.library` | `builtin/library.json` |

Add `--check` to any command to fail when the JSON is stale; the tests do the same. The
`catalog_studio_builtin_recipes` patch loads the three files as recipes. Library recipes are
described in [the format 3 reference](../../docs/CATALOG_STUDIO_RECIPES_FORMAT_3.md); the builder
checks every field and pattern against the DocTypes, and the Studio's `tests/library.test.js` runs
each recipe's `example`. After changing them, add a
dated rerun line for that patch to `illumenate_lighting/patches.txt` and Migrate.

This folder replaces the fixture builder CLI (`tools/fixture_builder`), which wrote ERPNext Data
Import CSVs. It was retired with the Catalog Builder in phase 4 of
[the Catalog Studio PDR](../../docs/CATALOG_STUDIO_PDR_2026_12.md): records are now created and
edited in Catalog Studio.

## Catalog files (version 2)

Starters are version 2 catalogs, the format Catalog Studio imports and exports (**Tools → Import
a file**). It also accepts the Catalog Builder's saved drafts.

```yaml
schema_version: 2
product_type: driver
series_name: My driver family
records:
  Item:
    - item_code: PS-EXAMPLE
      item_group: Drivers
      stock_uom: Nos
  # Add ilL-Spec-Driver and ilL-Driver-Template records, including child rows.
external_links:
  Item Group: [Drivers]
  UOM: [Nos]
```

Record keys are DocType fieldnames, and child tables are lists of mappings. Use `name` for
prompt-named records such as LED Package. Quote numeric-looking names (`"90"`, `"001"`); use
numbers for Float, Int and Currency fields, and booleans or 0/1 for Check. Every linked record must
be in the catalog or declared in `external_links`, including Dynamic Links and links in child rows.

An optional `builder` mapping holds editor settings and is never imported. A starter's
`builder.starter` block gives its id, label, description, and the code, series and product name its
records use, so the Recipes dialog can rename them for the new product.

`catalog_authoring/catalog.py` (`prepare_catalog`) validates catalogs: unknown fields and types,
malformed child rows, invalid choices, duplicate names, missing required values, nonfinite numbers,
unresolved links, ambiguous active variants and empty active template specification lists.
`api/authoring_contract.py` adds the engineering checks.
