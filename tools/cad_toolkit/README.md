# ilLumenate CAD toolkit (draw-to-quote)

A thin AutoCAD front end to the fixture schedule and the System Designer
(`docs/CAD_TOOLKIT_IMPLEMENTATION.md`). AutoCAD draws the geometry; the portal builds the products.

```
AutoCAD (this toolkit)          Portal (illumenate_lighting)                 System Designer
ILSTYLE / ILTAPE / ILROOM  ->   Import Drawing (portal/drawing_import.py) -> new design starts from
ILCAB / ILPSU / ILROUTE         plans every run through the configurators     the drawing's rooms,
ILCHECK -> ILQUOTE (ilq/2)      saves configured builds on the schedule       cabinets and measured
ILRECEIPT <- receipt            keeps package + receipt (ilL-CAD-Import)      home runs
```

## Layout

| Path | What |
| --- | --- |
| `lisp/il-util.lsp`, `il-json.lsp`, `il-math.lsp`, `il-route.lsp`, `il-sha256.lsp`, `il-catalog.lsp`, `il-model.lsp`, `il-controls.lsp` | Pure AutoLISP: helpers, JSON, hint math, wire routing, SHA-256, catalog lookups, model, ILCHECK rules, `ilq/2` writer, receipt. CI runs them. |
| `lisp/il-assets.lsp` | **Generated** layers, linetypes and blocks (riser symbols, plan symbols, title blocks): `npm run cad:export --prefix tools/system_designer`. |
| `lisp/il-core.lsp`, `il-blocks.lsp`, `il-types.lsp`, `il-commands.lsp` | AutoCAD side: command wrapper (undo, sysvars, `*error*`), XData (`ILLUMENATE`, schema version and migration), drawing dictionary, `entmake` blocks, fixture types (ILTYPE, ILAMEND), the `IL*` commands. |
| `reference/cad_subset.py` | Python reference for the hint math, tested against the configurator's own functions. |
| `test/mini_lisp.py` | A small AutoLISP interpreter so CI can run the pure files (`tests/portal_unit/test_cad_lisp.py`). |
| `test/il-tests.lsp`, `run_tests.scr`, `run_tests.bat` | The golden-case runner for real AutoCAD (`accoreconsole`), plan 3.10. |
| `build/layers.py`, `build/ilLumenate-layers.scr` | DWT layer script from `packages/data/src/layers.json`. |
| `package_bundle.py` | Builds `ilLumenate.bundle` (one joined `ilLumenate.lsp`, `PackageContents.xml`, layer script, README) and a reproducible zip; `--publish` copies it to `illumenate_lighting/public/cad_toolkit/`. |

Golden cases and fixtures live with the System Designer's so Python, TypeScript and LISP share them:
`tools/system_designer/fixtures/cad/` (`lisp-subset.json`, `catalog-records.json` → `catalog.sample.json`,
`packages/valid|invalid/*.json`).

## Rules

- **Hints only.** LISP mirrors cut snap, percent of max run, the equal split and a provisional PSU load sum.
  No PSU sizing, voltage drop, stick packing or BOM math. The import's server numbers always win.
- **No network, no prices.** The catalog is a file downloaded from the portal (`cad-catalog/1`, cost-free,
  checked by `forbidden_keys`). The package never carries prices; the import strips price keys anyway.
- **LT 2024+ and Mac safe core.** Only `entget`/`entmod`/`entmake`, dictionaries and command-line prompts.
  No `vlax-`/`vla-`/`vlr-` and no DCL; the CI source check refuses them.
- **Copies are allowed.** COPY, ARRAY and paste duplicate XData, id included. `il-fix-copies` (run by
  ILUPDATE, ILCHECK and ILQUOTE) keeps the id on the entity still on its own handle (`self`, else the
  oldest), renumbers the rest, drops what a copy must not inherit (a run's portal line key and part
  number, a PSU's fed runs, a fixed DMX address) and hands copied room and wire tags to the nearer owner.
- **Feeds and jumpers.** A run's feed is its first vertex: ILFEED turns the polyline round when it is
  picked near the other end (bulges and break indexes follow). ILJUMPER toggles a break at a vertex, or
  adds a vertex where a line or arc is picked. Feed and jumper markers are owned by the run and redrawn
  by ILUPDATE; the run tag sits halfway along the path.
- **Snapped points.** ILJUMPER and ILFEED ask for points (`getpoint`), so object snaps work, and find the
  run at the point within the pickbox (`il-run-at`; runs meeting there ask which). Placement is exact:
  within `*il-snap-tolerance*` (0.01 in) of a vertex is that vertex, anywhere else adds a vertex at the
  nearest point on the run, and a point off the run says how far off it was.
- **Jumper spans.** A run's `spans` (segment indexes) are drawn across a gap but are jumper cable, not
  tape: `il-run-pieces` splits the run into lit pieces and gives the jumper after each piece its length
  (a span's drawn length, or `jumper_in` at a break). Spans at either end join nothing and are left out
  (ILCHECK `JUMPER_SPAN_AT_END`). Closed runs are walked round to their first vertex, so a jumper on a
  closed run keeps the closing side.
- **Prompts.** `il-choose` asks again on a number outside the list; `il-ask-id` keeps typed ids unique.
  Settings and styles are parsed once per command (`*il-json-cache*`); tags go on their owner's layout
  (`*il-layout*`).
- **Symbol scale.** Plan symbols are drawn in paper inches and inserted at the ILSETUP scale factor;
  changing it in ILSETUP resizes every placed `IL-*` symbol (not title blocks) about its insertion point.
- **Package source and sheets (0.5.0).** `ilq/2` packages say who wrote them
  (`source: {tool: "autocad", version, platform, input: "ilq"}`) and list one sheet per layout that owns a
  run (`sheets[]`: id is a CadId slug of the layout name, `Model` for model space; label is the layout
  name). Runs carry `sheet` and `identity: "xdata"`; rooms carry `sheet` when their layout has runs. A
  sheet's scale is `verified` after ILSCALE, else `declared` (AutoCAD drawings always have units), so it
  always agrees with `drawing.scale_verified`. The content hash (`il-package-content`) leaves source,
  sheets and layouts out, so hashes match 0.4.x for an unchanged drawing.
- **Multi-run groups (0.6.0).** A group is runs quoted as one multi-run group line (the portal's
  `ilL-Configured-Group`): one schedule Type, room, style and power plan, shared supplies on their own
  lines. `ILGROUP` gathers drawn runs under a group tag (`IL-GROUPTAG`, XData kind `GROUP`, run ids in
  `runs`); `ILSTACK` makes one drawn run stand for N identical runs (`copies`, label stem `label`), for
  shelves stacked above each other, and gives it a group when it has none. The package writes `groups`
  and a run's `copies`/`label` only when used, so drawings without groups keep their 0.5.x content
  hash. ILCHECK adds `GROUP_*` and `COPIES_NOT_IN_GROUP`; PSU loads count every stacked copy. ILUPDATE
  gives a stacked run in no group its own group, drops deleted runs from group lists and keeps a
  group's room with its first run. A copied group tag lists the nearest copy of each of its runs, so
  ARRAY of a whole bay (runs and tag) makes independent groups. ILRECEIPT stamps each group's line key
  and part number; ILOUT lists each group's runs and shared supplies.
- **Linear fixture styles (0.7.0).** ILSTYLE "New linear fixture style" configures any linear template
  the catalog offers the way the portal's linear configurator does: LED package, environment, CCT, lens
  (with its transmission %), delivered output, mounting, finish, feed type and direction. The catalog
  carries each template's cascade (`fixture_templates[].linear`, built by `cad_catalog.linear_options`
  with the configurator's rules); only combinations that deliver an output are listed. The style keeps
  the configurator's own selection keys (`led_package_code`, `delivered_output_value`, ...), and the feed
  defaults go on its segments, so the import builds it as a fixture configured in the portal (the tape
  is picked from the output). Pure helpers: `il-linear-combos`, `il-linear-choices`,
  `il-linear-outputs`, `il-linear-style` in `il-catalog.lsp`.
- **Linear fixture watts (0.12.0).** A linear run shows watts, % of max run and splits like tape, and counts
  in its drawn PSU's load (PSU_OVERLOAD). Each catalog combination carries, per delivered output, the tape
  the configurator picks for it (`combos[].tapes`: W/ft and cut increment with the offering's overrides,
  voltage-drop run), and each template its smallest mapped endcap allowance (`endcap_allowance_in`).
  `il-linear-variant` finds the style's tape; `il-linear-lit` works out the lit tape as
  `_compute_manufacturable_outputs` does: each drawn piece less two endcaps (the first also the leader),
  whole cut increments of the rest. Watts and the max run come from the lit tape; the readout's length is
  the build (tape plus allowances). An estimate: the import still takes the configurator's figures. A
  catalog downloaded before this has no `tapes`, so its linear runs show no watts until it is downloaded
  again. The Bluebeam kit's linear tools carry the same W/ft and max run (`bluebeam_kit.linear_variant`).
- **Multi-strip linear fixtures (0.13.0).** A linear template with two or more tape strips per extrusion
  exports `tape_strips` and `strip_feed_mode`, and its tapes the fixture's `w_per_ft` (every strip) and
  `w_per_ft_circuit` (what one leader carries). `il-run-hint` shows watts from `w_per_ft` and splits on
  `w_per_ft_circuit` (`cad_subset.split_w_per_ft`), so Separate Feeds keeps the one-strip max run and
  Single Feed halves its watt limit for two strips; PROFILE_OVER_WATTS compares the fixture W/ft. An older toolkit
  splits on the fixture W/ft (shorter runs than the configurator in Separate Feeds; never longer).
- **Parallel wires (0.14.0).** ILROUTE wires many runs, fixtures, controls or PSUs back to one place. Pick where
  the wires start (or Settings, Lengths), the wire kind, then select what to wire (a window may cover
  everything: PSUs are left out of low-voltage wires from a PSU, and anything already wired there is named and
  skipped), or press Enter and pick exact points with object snaps. Pick the corners of the shared path (Undo
  steps back) or press Enter for none. Each wire is its own open polyline with ILWIRE's layer, XData and tag,
  so grips, ILUPDATE, ILTAGS, ILCHECK and ILQUOTE treat it like any wire.
  - **Geometry** (`il-route.lsp`, pure): horizontal and vertical legs only; each wire leaves the path at the leg
    nearest its point, square to it; lanes are given out in leaving order so wires on one path do not cross,
    and are centred on the path. A corner less than one spacing out of line is taken as in line. Rounded corners
    of the shared path share one centre, so the lanes stay evenly spaced round them (the tightest has the set
    radius). Crossings that remain, and wires over another's connection, are counted and reported.
  - **Ends**: a run's feed (both ends when double-end fed, halfway for a centre feed), the middle of a PSU or
    control symbol, a fixture's insertion point, or the exact point picked. The starts sit side by side when they
    all fit on the home symbol or in its cabinet; otherwise every wire starts at the picked point.
  - **Settings** (in the drawing): `route_spacing_in` (default 1/8 in on paper at the symbol scale),
    `route_direction` (`auto` keeps the fewer crossings, then the shorter wires; `h`, `v`), `route_radius_in`
    (0: square), `route_leave` (`nearest`, or `end`: only after the path's last corner), `route_kind`.
  - **Routing again**: select the wires themselves (with or without their objects) and they are redrawn in place
    with their ids, following a run or fixture that has moved.
  - **Lengths**: printed per wire, for the route and for everything at the home; ILROUTE Lengths lists every wire
    in the drawing (ILWIRE's too) with totals per kind, and can draw that as a table. These are drawn paths, as
    in the package: slack and waste are the System Designer's. Wire gauge is not chosen in CAD either.
  - After low-voltage wires from a PSU it offers to connect the runs to that PSU, as ILCONNECT does.
  - Placed fixtures (`FX-...`) can now be wire ends, in ILWIRE too. Servers older than this release reject a
    package with such a wire, so deploy the portal first. Coordinates are World, as for the other commands.
- **Printable layer colors (0.14.0).** Three plan layers were too pale on paper: `E-LITE-FEED` (feed points, jumpers)
  is orange (AutoCAD color 30, was yellow 2), `E-LITE-TAPE` a darker green (92, was 3) and `E-LITE-EXTR` teal (132,
  was cyan 4). Runs without problems are painted the same green 92 (`il-run-color`); ILCHECK repaints older ones.
  Layer colors come from `planLayers` in `layers.json`. A layer a drawing or template already has keeps its own color.
- **Minimum toolkit version.** A catalog's optional `settings.min_toolkit_version` (dotted integers,
  `il-version<`) newer than `*il-version*` prints a warning on ILCATALOG and the first catalog load (and in
  ILVERSION) to download the current toolkit from the portal Resources page; ILCHECK adds the warning
  `TOOLKIT_OUTDATED` (ref `drawing`).
- **Custom styles (0.8.0).** For a product with no catalog template, ILSTYLE offers "Custom style (no
  template)" (no presets needed; the catalog is still loaded). It asks, Enter skipping the optional ones:
  name (required), what it is (LED Tape, COB Tape, LED Neon, Linear Fixture, Extrusion Kit, Other), colour
  (AutoCAD colour 1-255; defaults by family keep off the red, yellow and green ILCHECK uses: tape 30, COB 40,
  neon 6, linear 4, kit 5, other 7), watts per foot, voltage, cut increment in inches (none: cuts anywhere),
  max run from one feed in feet, part number and option notes. The style's code is the name as an upper-case
  slug (letters, digits and dashes, at most 24 characters), made unique in the drawing (`-2`, `-3`, ...);
  the style is stored as `custom:<CODE>`, family `Custom`, template `<CODE>`, with a `custom` object
  (`il-custom-style`). Picking a custom style under "Recent style in this drawing" offers Use or Edit; Edit
  asks again with the current answers as defaults (`-` clears one), keeps the code, retags the style's runs
  and repaints the ones showing its old colour. Its runs draw in the style's colour when they are fine or
  imported (red and yellow still mark errors and warnings). Hints, cut snap, the run split and the PSU load
  use a variant made from its own numbers (`il-custom-variant`: W/ft, `cut_in` x 25.4 mm or free cut, and
  its max run as an override that always wins, over the 85 W per run rule too; with no max run the 85 W
  rule decides). ILCHECK skips the template,
  bend radius, profile and tape width rules for it and adds the info `CUSTOM_STYLE`. In the package the run's
  style is `{family: "Custom", template: <CODE>, selections: {}, custom: {code, label, family, color,
  w_per_ft?, voltage_v?, cut_in?, max_run_ft?, part_number?, notes?}}`. On import the preview lists each
  custom style with a preset picker: mapped to a saved preset, its runs are built from that preset;
  otherwise each run becomes a custom schedule line for Sales to price. Servers older than this release
  reject packages with custom styles.
- **Cabinets (0.8.0).** A cabinet is a closed outline on `E-POWR-CABN` at true size in drawing inches (not
  the symbol scale), so PSUs and controls go inside it. ILCAB asks `First corner of the cabinet, or
  [Size/Point/Edit] <Point>:` -- a corner then `Opposite corner:` (rubber band); Size: width and depth
  (`getdist`: inches, feet with `'`, or two points; Enter keeps the last) then the centre; Point or Enter: the
  centre of a cabinet of the last size (settings `cabinet_w_in`/`cabinet_d_in`, 24 x 18 in at first) -- then
  tag, rating and access note. Its label `IL-CABTAG` (tag, rating, access note hidden) is owned by the outline
  and sits on the middle of its top edge at the symbol scale; ILUPDATE redraws it, so grips and STRETCH just
  work (the centre is the middle of the outline's bounding box), and erases labels, run tags, markers and wire
  tags whose owner was erased. ILSETUP resizes labels, never outlines. Edit (pick inside a cabinet, on its
  outline or its label) changes rating, access note (`-` clears) and size about the centre; Enter keeps each
  and the id stays. A PSU or control placed inside an outline (or on it) is in that cabinet (`il-cabinet-for`;
  the smallest when outlines nest), and ILWIRE ends picked inside one, on it or on its label are that cabinet.
  Cabinets placed before 0.8.0 are `IL-CABINET` blocks and keep working (within 1.5 symbol sizes counts as
  at one); Edit turns one into an outline centred on its insertion point at the last size. Blocks already
  defined in a drawing are not redefined, so an old drawing's `IL-CABINET` keeps its cross line until Edit
  converts it.
- **Fixture types (0.9.0).** Another manufacturer's fixture (downlight, pendant, sconce) is drawn as a
  symbol block and counted: one schedule line per type, the portal counts its instances (no quantity, no
  price). A type is the block `ILX-<CODE>` (`IL-*` never matches it). Its definition -- the ilq fixture
  type keys (code, description, base, library, size_rule, line_key, spec_sheet_url and every field of the
  portal's other-manufacturer line) plus the toolkit's `cleared` (fields cleared with `-` since the last
  receipt, written as `null` so the import clears them), `stamped` (fixtures counted at the last receipt),
  `unit_scale` and `show_tag` -- is JSON in a hidden POINT (the carrier, `60 = 1`) inside the block
  definition, XData kind `TYPE`, cut into `j1..jN` strings of 250 characters (`n` says how many; a type is
  a few KB, far under the 16 KB XData limit). So a type travels with COPYCLIP/PASTECLIP, WBLOCK and INSERT
  of drawings. The drawing also keeps an index (XRECORD `TYPES`, code -> definition) that ILUPDATE
  rebuilds from the carriers (the carrier wins) and uses to put back a carrier a block lost (BEDIT). Two
  blocks whose carriers claim one code with different data are `TYPE_CONFLICT`. The block's base point is
  the picked base point, so geometry keeps its drawing coordinates and every kind copies unchanged; the
  package's `symbol` is made relative to it. Selected geometry goes on layer 0 (an adopted block keeps
  its layers), so a fixture shows its own layer.
  Instances are inserts of `ILX-<CODE>` on `E-LITE-FIXT`, XData kind `FIXTURE`: `id` (`FX-0001`, the next
  free), `type`, `self`, `room` (point in polygon), `label`, `mount`, `aim`, `circuit`, `zone`, `note`.
  COPY, ARRAY, MIRROR and paste are renumbered by the copy pass; a bare INSERT of an `ILX-` block (no
  XData) becomes a fixture of its type on ILUPDATE (and ILCHECK, ILQUOTE, ILTYPE, ILAMEND, ILOUT, which
  run it). An `ILX-` insert nested in another block (or an associative array) is not counted
  (`FIXTURE_NESTED`). Size rule: a **symbol** type's block is in `unit_scale` drawing units per paper inch
  (the symbol scale when it was drawn; 1 for a library symbol, which is in paper inches) and is inserted
  at the symbol scale over it, so ILSETUP resizes it with the other symbols; a **real** type is true size
  and never scales. `ILTYPE`:
  `New` (select lines, arcs, circles, polylines, text, MTEXT, hatch, points, ellipses or splines -- other
  kinds are refused by name -- pick the base point, Symbol/Real, the code, then the fields; the geometry
  becomes the block, is erased unless `Keep`, and the first fixture goes on the base point), `Place`
  (points and rotations until Enter), `Edit` (fields again, current answers as defaults, `-` clears; the
  code stays), `Symbol` (new geometry for the block, carrier kept), `Variant` (a copy under a new code,
  suggested `<CODE>-EM`, base = the original, asking only the fields that differ, selected fixtures move
  to it), `Library` (a catalog `library_types` item: its symbol entities, or a circle and cross, stamped
  `library {id, version}`), `Adopt` (pick an insert of any other block: the type's symbol is a copy of it,
  and every insert of it can become a fixture), `List` (maker, model, count by sheet and room), `Delete`
  (a type with fixtures: erase them or move them to another type; the carrier is retired and the block
  purged). The fields, in order: description, manufacturer (required; the last 10 used are offered by
  number), model number (required), trim, housing, driver, lamp, finish, dimming protocol (picked from the
  catalog's `dimming_protocols` when it has them, which also sets `third_party_dimming`; else typed), input
  voltage (12/24/48/120/208/240/277: sets the text, the volts and the voltage class, 48 V or less Low
  Voltage), watts each (over 0, at most 2000), drive (CV, CC with its mA 1-10000, or Integral Driver), spec
  sheet URL (http/https), notes (1000 characters; other text 140). Codes match
  `^[A-Z0-9][A-Z0-9-]{0,19}$` and share one space with runs', groups' and ILOTHER lines' Types.
  `ILAMEND` takes a selection (a window, or what QSELECT left selected) or every fixture of a type, then
  `Placement` (label, mount, aim, circuit, zone, note: Enter keeps each fixture's own, `-` clears),
  `Variant`, `Type` (move them to another type) or `Clear` (placement details). ILOTHER keeps
  schedule-only lines (a quantity, nothing drawn) with the same prompts; the manufacturer is required now.
  ILCHECK adds `TYPE_MISSING_FIELDS`, `TYPE_DEALER_DATA` (the portal's dealer-data rules), `TYPE_NO_LOAD_DATA`
  and `FIXTURE_NO_ROOM` (the portal checks these too: `check-cases.json`), and toolkit-only
  `TYPE_CODE_CLASH`, `TYPE_CONFLICT`, `FIXTURE_UNKNOWN_TYPE` (errors), `TYPE_UNUSED`,
  `FIXTURE_COUNT_DROPPED` (warnings) and `FIXTURE_NESTED` (info). The package writes `fixture_types` (types
  with fixtures, sorted by code, with `symbol: {entities}` from the block: LINE, CIRCLE, ARC, LWPOLYLINE
  (points, closed) and TEXT) and `fixtures` (sorted by id: id, type, handle, sheet, room, at, rotation in
  degrees, placement details) only when there are fixtures, so older drawings keep their content hash; a
  layout that owns a fixture is a sheet. ILRECEIPT reads the receipt's `fixture_types: {code: line_key}`,
  stamps the line key into the carrier, empties `cleared` and remembers the count (`stamped`). ILOUT draws
  a fixture type schedule (Type, Manufacturer, Model, Description, Count) beside the run schedule, with or
  without a receipt.
- **Extrusions for drawn runs (0.10.4).** `ILEXTR` puts tape runs already drawn in an extrusion kit in one
  step: select the runs, pick the kit, then its finish (which sets the profile), lens and mounting once. Each
  run keeps the tape its style already has (a kit run keeps its kit's tape), so runs on different tapes get
  one kit style each, named `<KIT> <finish> <lens> + <tape> <CCT> <output>`; the same kit and tape reuse one
  style, and a name another kit already uses gets a number. Runs keep their id, Type, feed, jumpers, room,
  PSU and schedule line (`il-restyle-run`, as ILRESTYLE) and move to `E-LITE-EXTR`. Grouped runs and runs
  that are not LED or COB tape (neon, linear fixtures, custom styles) are left alone and counted. A tape
  the kit does not list is reported; ILCHECK then reports curve, tape width and watts against the profile.
- **Bluebeam Revu.** The same drawing can be made in Revu 21 (Core or higher) and uploaded as a PDF: download
  the Bluebeam kit from Resources and follow its README. Markups are recognised by their Subject (`IL Run
  <style>[ @<type>]`, `IL Fixture <type>`, `IL Room <name>`, ...; `tools/bluebeam/conventions.json`), and the
  portal builds the same `ilq/2` package and runs the same checks. `tools/parity/features.json` records, for every
  command here, what Bluebeam does; adding a command, check, package section or catalog key without a row there
  fails CI.
- **Lighting symbol library.** `illumenate_lighting/public/cad_toolkit/ilLumenate-lighting-symbols.dxf` (on the
  portal's Resources page) holds 38 plan symbols (`LTG-...`, paper size: recessed, ceiling, wall, emergency,
  exterior, linear and controls) and 16 real-size blocks (`LTG-...-R`: troffers, strips, pendants, slots,
  downlights, high bays, track), each on layer 0 ByBlock with its base point at the centre (wall symbols on the
  wall face). Insert one (plan symbols at the drawing's symbol scale, real-size at 1), then ILTYPE Adopt with
  Size Symbol or Real makes it a fixture type. Rebuild with `python3 -m tools.cad_toolkit.symbols.build_symbol_library`
  (needs `pip install ezdxf`); `tests/portal_unit/test_symbol_library.py` checks the file matches the script.
- **Restyling runs (0.10.3).** `ILRESTYLE` changes the style of runs already drawn: select them, then press
  Enter for the current style or Choose (the same choices as ILSTYLE). Each run keeps its id, Type, feed,
  jumpers, room, PSU and schedule line, so the next import updates that line rather than replacing it; the
  last import's build stamps are cleared until ILRECEIPT. Restyling a grouped run offers its group mates
  too; kit and custom styles cannot be in a group, so grouped runs are left alone for those. ILCHECK then
  reports bends, fit and max runs for the new style.
- **Room ids (0.10.2).** A room's id is its name cleaned for the package: apostrophes and quotes dropped,
  any other character but letters, digits, `.`, `_` and `-` turned into `-` ("117 MEN'S RESTROOM" is
  `Z-117-MENS-RESTROOM`). ILUPDATE (so ILCHECK and ILQUOTE) repairs ids older toolkits made.
- **Plain-ASCII files (0.10.1).** Every JSON file the toolkit writes (ILQUOTE packages, ILSTYLEOUT, merged
  catalogs) is plain ASCII: a degree sign, accent or curly quote is written as a `\u` escape, because AutoCAD
  writes text in the Windows code page, which is not UTF-8. The portal still reads older files written that way.
- **Extrusion kit styles and the template catalog (0.10.0).** The catalog carries every kit template's choices
  (`kit_templates[].kit`, built by `cad_catalog.kit_options` with the kit configurator's rules): the finishes
  (each with the profile it builds and its endcap colour), lenses (with transmission) and mountings
  (`no_accessory` marks methods that ship none) the kit can resolve, its defaults, per-kit counts and the tape
  templates listed as compatible (`tapes`, default first; `tapes_verified` false when the kit lists none).
  ILSTYLE "New extrusion kit style" asks kit, finish, lens and mounting, then "Tape for the kit": a compatible
  tape template configured on the spot (every LED and COB template when the kit lists none; never neon) or a
  tape style already in the drawing or a preset, then a name (default `<KIT> <finish> <lens> + <tape> <CCT>
  <output>`). The style is `{id "kit:<name>", family "Extrusion Kit", template, selections {finish,
  lens_appearance, mounting_method}, tape {family, template, selections}}`, so the import builds it as a kit
  line (one kit per profile stick) plus a tape build; no `ilq/2` change. A kit run's profile is its finish's
  (`il-style-profile`), and its run tag adds the kit count (`il-kit-quantity`, golden cases `kit_quantity`).
  ILCHECK adds `KIT_OPTION_GONE` (error: a chosen finish, lens or mounting the kit no longer offers),
  `KIT_TAPE_NOT_LISTED` (warning) and `KIT_TAPE_UNVERIFIED` (info) for tape compatibility,
  `PROFILE_OVER_WATTS` (warning: tape W/ft over the profile's `max_w_per_ft`) and `RUN_UNDER_MIN_LENGTH` /
  `RUN_OVER_MAX_LENGTH` (warnings: a lit piece outside the template's length limits); the server ports them
  (`drawing_checks.py`, parity cases in `check-cases.json`). Every template also carries `series`,
  `spec_sheet_url`, length limits, `top_bend_radius_in`, `feed_lengths`, `compatible_psus` and `updated_on`:
  ILCATALOG summarises the catalog and lists templates changed since the drawing's last catalog
  (`catalog_generated_at`), ILFEED offers the template's standard leads, ILPSU lists the current style's
  supplies first and ILOUT adds a spec sheet table. Neon styles ask their IP rating (a template option the
  import copies onto every segment). ILRECEIPT reads the receipt's `styles` (drawn styles the import saved as
  presets) and marks the drawing's styles with them (`preset_name`, label, code), so the next package names the
  preset. The catalog lists `features` (`kit_options`, `kit_tapes`, ...) so an old catalog gets a "download the
  current catalog" message rather than an empty list.
- **Editing kit styles and exporting styles (0.10.0).** "Recent style in this drawing" offers Use or Edit for a
  kit style built in CAD (`il-kit-editable-p`; a saved preset is edited in the portal): finish, lens and
  mounting are asked again with the style's own as defaults (the kit's default when one is gone), the tape is
  kept or chosen again, then the name; the id stays (`il-kit-style-edit`), so its runs keep the style and are
  retagged, and an edited style is no longer the preset it was saved as. `ILSTYLEOUT` writes the drawing's
  catalog styles (custom ones are left out) to `<drawing>-styles.json` (`ilstyles/1`: `toolkit`, `drawing`,
  `styles`, each the package style plus `label` and `code`; `il-styles-export`). Upload it on the portal
  Resources page ("Save styles from AutoCAD", `portal.style_file`) to keep the styles as presets without
  importing a drawing.
- **Tag views (0.11.0, `ILTAGS`, `docs/CAD_TAG_VIEWS_PLAN.md`).** What each plan tag on E-ANNO-TAGS shows:
  Standard (the tags as before), Full (every field, the hidden part number and access note too), Type only,
  Type and length, Tag only, None (no tag; groups and PSUs are their own tag, so they cannot be left out), or
  Custom fields. Fields fill the block's attribute lines in order and the unused lines are hidden, so the block
  definitions are unchanged. A tag's view is the object's own (XData `tags`, ILTAGS Select/Clear), else its
  schedule Type's rule (settings `tag_types`, runs and groups), else the drawing's default for its kind
  (settings `tag_views`), else Standard (`il-tag-resolve`). ILUPDATE and every retag keep the view. The view
  model is shared with the portal (`system_design/tag_views.py`, fixtures `cad/tag-view-cases.json`), which
  draws the same tags on Bluebeam PDFs.
- **Groups over 12 runs split evenly (0.11.0).** A group holds at most 12 runs, stacked copies included (the
  portal's group engine plans supplies exactly for up to 12 circuits). ILGROUP New with more runs offers to make
  even groups in run id order (16 runs: 8 + 8, 26: 9 + 9 + 8; a stacked run is never cut; `il-split-sizes`);
  Add runs that would pass 12 offers to add and split; ILGROUP Split divides every group already over 12. The
  first group keeps its id, tag, Type and power; the others get the next free ids and the same Type and power,
  with their tags under their first run. Each group is its own schedule line.
- **Budget quote (portal and Desk import, every source).** Draw, scale, style, group and room the drawing, then
  import it with "Budget quote" ticked before power is designed: no PSU, wire or control is needed (that was
  already so), and power planning never stops the import. A run or group whose supplies cannot be planned
  (more than 12 circuits, no driver fits) is planned again without them and quoted that way, with a "Budget:"
  note; a drawn PSU whose Item cannot be ordered is set aside so its runs get estimated supplies; zone and
  control check errors (PROTOCOL_MISMATCH, CONTROL_UNKNOWN, DMX_*, RUN_IN_TWO_ZONES, ...) are warnings. Style,
  catalog, bend and length errors still stop it. The import record is marked Budget (`budget`), and the next
  full import, without the box, replaces it (`portal/drawing_import.py`, `BUDGET_NOTE`).
- **AutoLISP shares one namespace** for variables and functions: no local may be named after a function
  (CI checks it), and every call must be AutoLISP or defined in the toolkit (CI checks that too).

## Commands

`ILSETUP` `ILCATALOG` `ILSTYLE` `ILSTYLEOUT` `ILTAGS` `ILTAPE` `ILCONVERT` `ILJUMPER` `ILFEED` `ILSCALE` `ILROOM` `ILCAB` `ILPSU`
`ILCONNECT` `ILGROUP` `ILSTACK` `ILCTRL` `ILZONE` `ILDMX` `ILWIRE` `ILROUTE` `ILTYPE` `ILAMEND` `ILOTHER` `ILOVERRIDE` `ILUPDATE` `ILCHECK` `ILQUOTE` `ILRECEIPT` `ILOUT` `ILRISER`
`ILSTRIP` `ILVERSION` `ILHELP` (see `ILHELP` in AutoCAD).

## Release checklist

1. `python -B -m unittest discover -s tests/portal_unit -p "test_cad_*.py"` and `npm test --prefix tools/system_designer`.
2. On a staff Windows machine: `tools\cad_toolkit\test\run_tests.bat "<path>\accoreconsole.exe"`; commit `test/report.txt`.
3. Bump `*il-version*` in `lisp/il-util.lsp` with every release.
4. `python -m tools.cad_toolkit.package_bundle --out dist --publish` and commit
   `illumenate_lighting/public/cad_toolkit/ilLumenate-cad-toolkit-<version>.zip` (the build is byte-for-byte
   reproducible; `test_cad_bundle.py` fails when the committed zip's name or version is not `*il-version*`).
   Link it from the portal Resources page.
