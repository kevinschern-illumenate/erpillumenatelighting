# Bluebeam seed files (exported from real Revu only)

The Bluebeam kit (`illumenate_lighting/illumenate_lighting/system_design/bluebeam_kit.py`, downloaded from
the portal's Resources page) is generated from the CAD catalog, `tools/cad_toolkit/symbols/symbols.json`
and `tools/bluebeam/conventions.json`. It works without anything in this folder: the README.pdf inside
the kit tells the user to make the custom columns by hand (with `choices/*.csv` for the Choice lists)
and to make each tool listed in `tools.csv`.

Bluebeam does not publish the Tool Set (`.btx`) or custom-column XML formats, so the generator never
writes them. When files **exported from Revu itself** are placed here, every kit copies them verbatim
(byte for byte) and README.pdf switches its setup steps to "import":

| File | What it is | How to make it in Revu | README step it enables |
| --- | --- | --- | --- |
| `ilLumenate-master.btx` | the ilLumenate Tool Set | build the tools from a kit's `tools.csv` in one tool set named ilLumenate, then export the tool set from the Tool Chest (Manage Tool Sets) | import into the Tool Chest |
| `columns.xml` | the custom column set | create every column in `columns.md` (Markups list, Manage Columns), then export them | import in Manage Columns |
| `ilLumenate.bpx` (optional) | a Revu profile | export the profile from Manage Profiles | import with Manage Profiles |

Rules:

- Only real exports from Revu 21 (Core or higher) go here. Never hand-edit or generate these files.
- The names must match exactly; other files in this folder (like this README) are ignored.
- Re-export after any change to `conventions.json` (columns, Subjects) or to the tool list, then bump
  `kit_version` in `conventions.json` through its owners.
- A `.btx` holds the Subjects and column values of the tools it was made with: tools for presets or
  templates added to the catalog later are still listed in `tools.csv` for the user to add by hand.
- No prices: tool column values must never carry a price, cost or MSRP.

`tests/portal_unit/test_bluebeam_kit.py` checks that seed files are copied only when present and are
copied unchanged.
