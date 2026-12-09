# Bluebeam Revu spike (draw-to-quote WP 2.1–2.7)

ilLumenate plans a Bluebeam Revu front end for the draw-to-quote import: an estimator
marks up a plan in Revu, the dealer uploads the result, and the portal turns the markups
into an `ilq/2` package the same way the AutoCAD toolkit does. Before building it we need
evidence from real Revu files about what Revu actually writes. This folder holds the
spike tooling. The findings go in [`docs/BLUEBEAM_SPIKE_REPORT.md`](../../docs/BLUEBEAM_SPIKE_REPORT.md)
(WP 2.7, Gate C).

| WP | Question | How this folder helps |
|---|---|---|
| 2.1 | Build a sample corpus with ground truth | Corpus layout below |
| 2.2 | How are vertices and scale stored (viewports, measures, multi-viewport pages)? | `probe_pdf` dumps `/VP`, `/Measure`, vertices |
| 2.3 | Where do Subject, layer and custom columns live? Readable without Revu? | `probe_pdf` `Subj`, `layer`, `extra_keys` |
| 2.4 | Curves, and Revu's own stored length | `probe_pdf` `path`, `length_basis`, `Contents`, `contents_length_in` |
| 2.5 | Tool Set, custom-column profile, Markups List CSV/XML | `analyze_spike` decodes `.btx`/`.bpx`/`.xml` and reads the summaries |
| 2.6 | Length accuracy against AutoCAD | `compare_lengths` |
| 2.7 | Report and Gate C decision | `docs/BLUEBEAM_SPIKE_REPORT.md` |

Revu runs on Windows only, so the corpus is built by staff on a Windows machine. The
tools here run anywhere with Python 3.10+ and `pypdf` (already a server dependency).

**The click-by-click checklist for Revu 21 is [`SPIKE_STEPS.md`](SPIKE_STEPS.md).** It covers
spike items 1-10 of the report (Tool Set format, column values, measure keys, Count, Scaler,
`/NM` round trips) and ends with the one command to run, `analyze_spike` (section 2 below).
The markup Subjects and custom columns are the contract in
[`tools/bluebeam/conventions.json`](../bluebeam/conventions.json); the tables below follow it.

## 1. Build the sample corpus (WP 2.1)

Three plan sets:

| Job folder | Content | What it exercises |
|---|---|---|
| `residential-simple` | One sheet, one scale, a kitchen and a bath: under-cabinet, toe-kick, one cove | The happy path |
| `commercial-multisheet` | 3+ sheets, at least one sheet with two viewports at different scales (plan plus enlarged detail), one rotated sheet | Viewport selection, scale per viewport, rotation |
| `curved-coves` | Curved and arced coves, a circle, one run that turns through 270° | Curves (arc segments, splines) versus chords |

For each plan set:

1. **Ground truth first, in AutoCAD.** Draw the runs with the ilLumenate CAD toolkit
   (see `docs/CAD_TOOLKIT_IMPLEMENTATION.md`), give each run its id, and export the
   `ilq/2` package. Save it as `truth.ilq.json`. Plot the same layout to PDF with the
   correct scale; this PDF is what gets marked up in Revu.
2. **Calibrate in Revu.** Open the plotted PDF, set the scale (Measure → Calibrate or the
   scale dropdown). On sheets with more than one scale, create one **viewport** per scale
   (Measurements → Viewports) and name it.
3. **Mark up with these tools**, one Tool Set named `ilLumenate` (Subjects from
   `conventions.json`; matched case-insensitively after collapsing spaces; `<...>` are
   values, `[...]` optional):

   | Tool | Use | Subject | Example |
   |---|---|---|---|
   | **Polylength** | Every tape/linear run, one tool per product style | `IL Run <style>[ @<type>]` | `IL Run HD27-DRY @L1` |
   | **Length** | Short straight runs | `IL Run <style>[ @<type>]` | `IL Run HD27-DAMP @L2` |
   | **Area** | Each room | `IL Room <name>` | `IL Room Kitchen` |
   | **Count** | Fixtures (custom symbol, Drawing mode) | `IL Fixture <type>` | `IL Fixture D1` |
   | Rectangle / Area, Count, Polylength, Length | Phase 2: cabinets, PSUs, controls, wire, jumpers, feeds | `IL Cabinet[ @<tag>]`, `IL PSU <item>[ @<tag>]`, `IL Control <item>[ @<tag>]`, `IL Wire <class>`, `IL Jumper`, `IL Feed` | `IL PSU PS-96-24 @PS-01` |

   Markups whose Subject does not start with `IL` are ignored by the import. Draw each run
   in the same direction as the toolkit run starts (feed end first). Draw at least two
   runs with arcs (Polylength arc segments) in `curved-coves`.
4. **Custom columns** (Markups list > Manage Columns > Custom Columns > Add), named exactly
   as in `conventions.json`. Phase 1: `ilL Kind` (Choice), `ilL Type`, `ilL Style`,
   `ilL Feed` (Choice: End, Double-end, Center, Multi-feed), `ilL Lead (in)` (Number),
   `ilL Env` (Choice), `ilL Level`, `ilL Label`, `ilL Mount`, `ilL Aim`, `ilL Circuit`,
   `ilL Zone`, `ilL Note`, `ilL W-ft` (Number), `ilL Max run (ft)` (Number), `ilL Watts`
   (Formula), `ilL Over max` (Formula), `ilL Catalog`. `SPIKE_STEPS.md` part C lists the
   types and choices. For `compare_lengths`, put the toolkit run id (e.g. `L1-01`) in
   `ilL Note` or the markup's comment: it matches ids found in custom-column data,
   `/Contents`, `/Subj` or `/T`. Leave a few runs without an id so the order fallback is
   exercised.
5. **Export** (all from the same saved markup state; `SPIKE_STEPS.md` part H):
   `plan.pdf` (not flattened), Markups Summary as **CSV** `markups.csv` and **XML**
   `markups.xml` (with the ID, Parent and `ilL` columns), the Tool Set `toolset.btx`,
   Manage Columns > Export `columns.xml`, and the profile `profile.bpx`. The master Tool
   Set and `columns.xml` also go in `tools/bluebeam/seed/` (`ilLumenate-master.btx`,
   `columns.xml`, optional `ilLumenate.bpx`).
6. **Round-trip variants** for `/NM` stability (`SPIKE_STEPS.md` part I), each made from a
   copy of `plan.pdf`: `plan.saved-again.pdf`, `plan.save-as.pdf`, `plan.copy-paste.pdf`,
   `plan.duplicated-page.pdf`, `plan.edited-in-markups-list.pdf`, and optionally
   `plan.flattened.pdf`.

### Where the files go

```
tools/system_designer/fixtures/cad/bluebeam/<job>/
  plan.pdf
  markups.csv
  markups.xml
  toolset.btx
  toolset.edited.btx        (item 1 hand-edit test)
  columns.xml
  truth.ilq.json
  profile.bpx               (optional)
  plan.<variant>.pdf        (round-trip variants)
  NOTES.md                  (Revu version and plan, scale per viewport, manual answers, anything odd)
  analysis.json, analysis.md (written by analyze_spike)
```

Keep each job folder **under 5 MB** (crop or simplify the plan if needed) and use **no
confidential data**: no client names, addresses, title blocks or real project numbers.
Redraw or replace the title block before plotting.

## 2. Run the analyzer (spike items 1-10)

From the repository root:

```
python3 -m tools.bluebeam_spike.analyze_spike tools/system_designer/fixtures/cad/bluebeam/<job>
```

It reads every file in the job folder and prints one status line per spike item
(`answered`, `partial`, `needs-manual`, `n/a`) with evidence, then writes `analysis.json`
and `analysis.md` (sections numbered like `docs/BLUEBEAM_SPIKE_REPORT.md`). It decodes
`.btx`/`.bpx`/`.bax`/`.xml` (hex/base64 zlib payloads included), probes each PDF with
`probe_pdf` and dumps every non-standard key (e.g. `/BSIColumnData`), diffs `/NM` against each
`plan.<variant>.pdf`, reads the Markups Summary CSV/XML (columns, ID/Parent, ID = `/NM`?),
and checks Subjects against `conventions.json`. All inputs are untrusted: XML with a DOCTYPE
is refused, sizes are capped, nothing is executed or fetched. `--out-dir` writes elsewhere.

For the item 1 hand-edit test it prints a command like:

```
python3 -m tools.bluebeam_spike.analyze_spike --edit-btx <job>/toolset.btx \
	--old "IL Fixture D1" --new "IL Fixture D9" --out <job>/toolset.edited.btx
```

which writes a copy with the Subject changed in plain text and inside the decoded payloads
(re-encoded the same way). Import the copy in Revu and record whether it loads.

## 3. Run the probe

From the repository root:

```
python3 -m tools.bluebeam_spike.probe_pdf tools/system_designer/fixtures/cad/bluebeam/<job>/plan.pdf \
	--out /tmp/<job>.probe.json
```

- Exit code 0: report written. Exit code 2: refused (encrypted, document JavaScript or
  open action, more than 500 pages, over 200 MB, not a PDF, or strict parsing failed).
- `--lenient` retries a file that fails strict parsing and records why in
  `portal_checks.strict_parse`. **The portal parses strictly**, so a Revu file that
  needs `--lenient` is itself a finding for the report.
- The probe never executes, renders or writes the PDF. It only walks the object graph.

What to look at in the report:

| Field | Question |
|---|---|
| `document.info.Producer` / `Creator` | Revu version that wrote the file |
| `pages[].viewports[]` (`Name`, `BBox`, `Measure.R`, `Measure.X/D[].U/C`) | Where scale lives; one per viewport? |
| `pages[].UserUnit`, `rotation` | Do large or rotated sheets change anything? |
| `annotations[].Subtype`, `IT` | Polylength = `/PolyLine` + `/PolyLineDimension`? Area = `/Polygon` + `/PolygonDimension`? Count? |
| `annotations[].vertices`, `vertex_source`, `path`, `length_basis` | How vertices and curves are stored |
| `annotations[].Measure`, `measure_source` | Measure on the annotation or from the viewport |
| `annotations[].computed_length`, `computed_unit`, `computed_length_in` | Length from the ISO 32000 measure model |
| `annotations[].Contents`, `contents_length_in` | Revu's own displayed/stored length |
| `annotations[].Subj`, `layer`, `T` | Subject, layer (optional content), author |
| `annotations[].extra_keys` | Non-standard keys: custom columns and other Revu private data |
| `annotations[].NM` | Markup id (compare across the round-trip variants) |
| `summary` | Counts by Subtype/IT/Subj, `flattened_or_empty`, `has_viewports`, `has_measures` |
| `pages[].errors` | Malformed values (the probe records instead of crashing) |

The length formula is documented in the module docstring of `probe_pdf.py`
(ISO 32000-1 §12.9). Whether Revu follows it exactly is one of the things the spike
confirms.

## 4. Compare lengths with ground truth (WP 2.6)

```
python3 -m tools.bluebeam_spike.compare_lengths /tmp/<job>.probe.json \
	tools/system_designer/fixtures/cad/bluebeam/<job>/truth.ilq.json --markdown
```

Markups are matched to runs by a run id found in `extra_keys` (the `Run ID` column),
then `/Contents`, `/Subj`, `/T`; the rest by order. Several markups with the same id are
summed. The table (per run: truth, computed, error in inches and %, how it was matched)
and the summary line (mean, max |%|, p95 |%|) paste straight into the report. Options:
`--subtypes /PolyLine,/Line` (default), `--assume-unit ft` when the probe could not read
the unit label, `--tolerance-pct 1.0`, `--out result.json`.

## 5. Tests

```
python3 -B -m unittest discover -s tests/portal_unit -p 'test_bluebeam*'
```

The tests build synthetic PDFs with pypdf (no Revu files are checked in yet).
