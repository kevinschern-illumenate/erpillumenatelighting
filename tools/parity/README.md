# Feature parity registry

`features.json` (schema `parity-features/1`) records what each front end of draw-to-quote does for every
feature the AutoCAD toolkit defines. It has one row for each of these:

| kind | one row per | source of truth |
|------|-------------|-----------------|
| `command` | toolkit command | `tools/cad_toolkit/package_bundle.py` `COMMANDS` |
| `check` | ILCHECK code | `(il-add "CODE" ...)` / `(il-issue "CODE" ...)` in `tools/cad_toolkit/lisp/*.lsp`, plus `il-length-limit`'s `RUN_UNDER_MIN_LENGTH` / `RUN_OVER_MAX_LENGTH` |
| `package` | top-level `ilq/2` key | `illumenate_lighting/public/system_designer/schema/ilq.schema.json` `properties` |
| `catalog` | top-level `cad-catalog/1` key | `system_design/cad_catalog.py` `build_payload` and `tools/system_designer/fixtures/cad/catalog.sample.json` |
| `column`, `subject` | Bluebeam custom column, Subject kind | `tools/bluebeam/conventions.json` |
| `reader_check` | Bluebeam reader check (`BB_...`) | `portal/bluebeam_ingest.py` |

Each row says what `autocad`, `bluebeam` and `dxf` do, as `{status, how}`:

- `supported`: works today. A Bluebeam row lists `tests` (`tests/<file>.py::test_<name>`) that prove it.
- `server`: the portal does it on import, whatever made the package. A `check` row that is not in
  `drawing_checks.PORTED_CODES` names the function that handles it in `handled_by`
  (`path/to/module.py::function`).
- `planned`: not yet. `wp` names the work package that delivers it.
- `not_applicable`: the front end has no such thing. `how` says why.
- `toolkit_only`: only AutoCAD can do it. `how` says why.

Package and catalog keys, columns and subjects have ids like `package:runs`, `catalog:templates`,
`column:ilL Type` and `subject:run`, with the bare key in `name`. Commands and codes are their own ids.

## The rule

**A change to the toolkit, the package or the catalog states its Bluebeam row in the same PR.** That means
a new or renamed command, ILCHECK code, `ilq/2` key, catalog key, custom column, Subject kind or reader
check. Add the row, or update it, and say in the PR what Bluebeam does for it, even if that is `planned` or
`not_applicable`. When a Bluebeam feature lands, flip its row to `supported` and list its tests. When a
check is ported to `system_design/drawing_checks.py`, its row becomes `server`.

`tests/portal_unit/test_parity_registry.py` enforces this. It fails when:

- a command, code, package key, catalog key, column, Subject kind or reader check has no row, or a row
  outlives its feature;
- a status is not one of the five, an id repeats, a row leaves out a front end or its `how`, or a planned
  Bluebeam row has no `wp`;
- a supported Bluebeam row lists no tests, or lists tests that do not exist;
- a `server` check is neither ported nor `handled_by` a function that exists, or a ported check is not
  `server`;
- a lighting symbol of `build_symbol_library.py` is missing from `symbols.json`, which the Bluebeam kit
  turns into fixture tools;
- a key holds a price or cost. The Bluebeam kit ships this file as `parity-features.json`.

Edit `features.json` by hand. It is tab-indented JSON.
