# Bluebeam seed files (exported from real Revu only)

The Bluebeam kit (`illumenate_lighting/illumenate_lighting/system_design/bluebeam_kit.py`, downloaded from
the portal's Resources page) is generated from the CAD catalog, `tools/cad_toolkit/symbols/symbols.json`
and `tools/bluebeam/conventions.json`. It works without anything in this folder: the README.pdf inside
the kit tells the user to make the custom columns by hand (with `choices/*.csv` for the Choice lists)
and to make each tool listed in `tools.csv`.

Bluebeam does not publish the Tool Set (`.btx`) or custom-column XML formats, so the generator never
writes them from scratch. When files **exported from Revu itself** are placed here, every kit copies them
verbatim (byte for byte), README.pdf switches its setup steps to "import", and the kit also carries files
**derived** from them (below):

| File | What it is | How to make it in Revu | README step it enables |
| --- | --- | --- | --- |
| `ilLumenate-master.btx` | the ilLumenate Tool Set | build the tools from a kit's `tools.csv` in one tool set named ilLumenate, then export the tool set from the Tool Chest (Manage Tool Sets) | import the derived tool sets (or this one) into the Tool Chest |
| `columns.xml` | the custom column set | create every column in `columns.md` (Markups list, Manage Columns), then export them | import in Manage Columns |
| `ilLumenate.bpx` (optional) | a Revu profile | export the profile from Manage Profiles | import with Manage Profiles |

Rules:

- Only real exports from Revu 21 (Core or higher) go here. Never hand-edit or generate these files, and
  never commit made-up ones (tests build their synthetic seeds in temporary folders).
- The names must match exactly; other files in this folder (like this README) are ignored.
- Re-export after any change to `conventions.json` (columns, Subjects), then bump `kit_version` in
  `conventions.json` through its owners.
- No prices: tool column values must never carry a price, cost or MSRP.

## What the kit derives from the seeds

`ilLumenate Runs.btx` (runs and rooms), `ilLumenate Fixtures.btx` and `ilLumenate Power and Controls.btx`
are made from `ilLumenate-master.btx`, one tool per row of `tools.json`:

- The seed is read as XML (no DOCTYPE or entities, 32 MB cap). A tool item is an element holding a child
  whose text is hex or base64 of zlib data inflating to a PDF annotation (`/Subtype ...`). All items must
  share one parent.
- Each seed tool is classified by its Subject first (name the seed tools as SPIKE_STEPS.md says:
  `IL Run ...`, `IL Room ...`, `IL Fixture ...`, `IL PSU ...`), then by its shape: `/PolyLine` with
  `/IT /PolyLineDimension` is a Polylength, `/Line` + `/LineDimension` a Length, `/Polygon` +
  `/PolygonDimension` an Area, `/Square` a Rectangle, and a Count is whatever shape the seed's
  `IL Fixture` (or PSU, control, feed) tool has.
- A tool is a copy of the seed tool of its kind (else of a seed tool with one of its kind's markups), with
  only these replaced: every `/Subj` string (a PDF literal, escaped), the value string right after a
  conventions column name written as a PDF string (emptied when the tool has no value), an item
  `Subject` attribute or element, and the item's `Name`/`Title` element (the tool name). It is
  re-compressed at the seed's zlib level and re-encoded as the seed wrote it (hex case, base64, line
  wrapping, UTF-8 or UTF-16 and byte order mark). The tool set's `Title` element, when present, is set.
  Everything else in the file is the seed's bytes. The result is read back and checked.
- Tools whose markup the seed has no tool for are left out and listed in `kit.json` (`btx.skipped`,
  `btx.missing_kinds`) and in README.pdf.
- If any part of the seed cannot be read with certainty, no tool set is made: the kit ships the seed
  verbatim and `kit.json` says why (`btx.generated` false, `btx.reason`).

`ilLumenate columns.xml` is `columns.xml` with the conventions columns it lacks added. Columns are found
by their names (in an attribute or a child element); a missing column is a copy of a seed column of the
same type (or, for Text/Number/Date/Checkmark, of another simple column when the seed shows a
recognisable type field) with its name set, and its choices or formula only where a seed column of that
type shows where they go. Seed columns that carry a per-column field (an id, an index, a value that
differs between columns of one type) are never copied. What cannot be added is listed in `kit.json`
(`columns_xml.not_added`) and in README.pdf for the user to add by hand; when nothing can be added only
the seed ships.

## What a real seed must confirm

These rules follow third-party notes on the formats, not Bluebeam documentation. With the first real
export, check `kit.json` and import the derived files into Revu:

- `btx.seed_items` lists every seed tool with the kind and markup it was read as (none unread).
- `btx.payloads` says the zlib data re-compresses byte for byte (else Revu's zlib differs from Python's;
  the level comes from the zlib header).
- `btx.columns_written` lists the columns the seed tools carry values for (empty means the values are
  not stored as name/value PDF strings, so tools keep only their Subjects).
- Revu imports the three tool sets (Tool Chest > Manage Tool Sets > Import), each tool shows its Subject
  and column values, and placing one works. Copies share the seed tool's other fields (an `/NM` id, if
  any): check that Revu accepts several tools cloned from one.
- Revu imports `ilLumenate columns.xml` and the added columns have the right types, choices and
  formulas.

`tests/portal_unit/test_bluebeam_kit.py` checks that seed files are copied only when present and are
copied unchanged, and checks the derivation on synthetic seeds built in temporary folders.
