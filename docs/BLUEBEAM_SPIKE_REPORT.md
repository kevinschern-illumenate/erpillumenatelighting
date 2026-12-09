# Bluebeam Revu spike report (WP0 spike items 1-10, WP 2.7, Gate C)

> **TEMPLATE: TO BE FILLED IN.** Nothing below is a finding yet. Replace every
> `_TBD_` with evidence from the corpus and cite the file and field each answer comes from
> (for example `residential-simple/plan.pdf`, page 1, annot[3] `/BSIColumnData`).
>
> How to fill it: the user follows [`tools/bluebeam_spike/SPIKE_STEPS.md`](../tools/bluebeam_spike/SPIKE_STEPS.md)
> in Revu 21, drops the files in `tools/system_designer/fixtures/cad/bluebeam/<job>/`, and runs
>
> ```
> python3 -m tools.bluebeam_spike.analyze_spike tools/system_designer/fixtures/cad/bluebeam/<job>
> ```
>
> The analyzer writes `analysis.md` with one section per item below (same numbers, same titles)
> and a status line for each (`answered`, `partial`, `needs-manual`, `n/a`). Paste each section
> under **Analyzer output**, then add the manual answers from the job's `NOTES.md`.
> The markup contract (Subjects and custom columns) is [`tools/bluebeam/conventions.json`](../tools/bluebeam/conventions.json).
> Tooling details: [`tools/bluebeam_spike/README.md`](../tools/bluebeam_spike/README.md).

| | |
|---|---|
| Author | _TBD_ |
| Date | _TBD_ |
| Corpus | `tools/system_designer/fixtures/cad/bluebeam/` (jobs: _TBD_) |
| Revu version(s) and plan | _TBD_ (Help > About, and `Producer` in the analyzer's PDF line) |
| Conventions version | `ilbluebeam-conventions/1`, kit _TBD_ |
| Master files in `tools/bluebeam/seed/` | `ilLumenate-master.btx`: _TBD_; `columns.xml`: _TBD_; `ilLumenate.bpx`: _TBD_ |
| Analyzer outputs | _TBD_ (`<job>/analysis.json`, `<job>/analysis.md`) |

## Summary

_TBD: three to five sentences. Can the portal read Revu markups (Subjects, geometry, scale,
custom columns) from the PDF alone? Can it ship or generate the Tool Set? What does the team
recommend at Gate C?_

### Status by item

| Item | Question | Status | Decision |
|---:|---|---|---|
| 1 | Tool Set (.btx) format, and whether an edited or generated .btx loads | _TBD_ | generate / master Tool Set |
| 2 | Saved tools keep custom column values and write them on the markups they place | _TBD_ | |
| 3 | Where custom column values live in the PDF, and their format | _TBD_ | PDF / summary CSV/XML / Subject only |
| 4 | PDF keys Revu writes for measurement and scale (/Measure, /VP) | _TBD_ | |
| 5 | Count structure in the PDF and in the Markups Summary (ID and Parent) | _TBD_ | |
| 6 | Dynamic Tool Set Scaler with Drawing-mode symbols and Count tools | _TBD_ | |
| 7 | Scripting plan tier | _TBD_ | |
| 8 | Studio API payloads | n/a | no Studio integration |
| 9 | iPad end of life, Symbols feature, DWG symbols | _TBD_ | |
| 10 | /NM stability through Save, Save As, copy-paste and Markups list edits | _TBD_ | |

## Corpus

| Job | Sheets | Viewports | Runs | Rooms | Fixtures (Count) | Variants saved | Size | Notes |
|---|---:|---:|---:|---:|---:|---|---:|---|
| `residential-simple` | | | | | | | | |
| `commercial-multisheet` | | | | | | | | |
| `curved-coves` | | | | | | | | |

Subjects against `conventions.json` (the analyzer's "Subjects against conventions.json" section:
by kind, non-matching, wrong markup type, ignored): _TBD_

## 1. Tool Set (.btx) format, and whether an edited or generated .btx loads

Third-party notes say a `.btx` is XML with `<Raw>` elements holding hex-encoded zlib data.
The analyzer decodes every `.btx`, `.bpx`, `.bax` and `.xml` (element paths, attributes,
hex/base64 payloads inflated and shown as text) and prints the `--edit-btx` command for the
hand-edit test (SPIKE_STEPS part J).

**Analyzer output:**

_TBD_

**Manual result** (from `NOTES.md`):

1. Container and encoding (XML? root element? payload encoding and compression?): _TBD_
2. What one tool holds (appearance, Subject, measurement settings, column values): _TBD_
3. Did `toolset.edited.btx` load? Did the placed markup show `IL Fixture D9`? Errors: _TBD_
4. What would break on a Revu update (version attributes, checksums, signatures)? _TBD_

**Decision:**

- [ ] **Generate** the `.btx` from the portal (one tool per style with the right Subject, colour
  and columns), because an edited `.btx` loads.
- [ ] **Master Tool Set fallback**: ship `tools/bluebeam/seed/ilLumenate-master.btx` as made
  in Revu, and only change it by hand in Revu.

Reason: _TBD_

## 2. Saved tools keep custom column values and write them on the markups they place

**Analyzer output** (tool payloads that mention `/BSIColumnData` or `ilL` columns; IL markups
that carry non-standard keys):

_TBD_

**Manual result** (SPIKE_STEPS part G):

| Tool | Columns visible in tool properties? | Values filled on a placed markup (no typing) | Evidence |
|---|---|---|---|
| `IL Run HD27-DRY @L1` (Polylength) | | | |
| `IL Fixture D1` (Count) | | | |

## 3. Where custom column values live in the PDF, and their format

Third-party notes say `/BSIColumnData` on the annotation. The analyzer dumps every
non-standard annotation key (types, keys, decoded strings and streams) and checks whether the
`ilL` values from the Markups Summary appear inside it (the `N-01`, `N-02` notes help).

**Analyzer output:**

_TBD_

| Item | Where it is stored (key, format) | Readable without Revu? | Evidence |
|---|---|---|---|
| Subject | `/Subj` | | |
| Custom column values | _TBD_ (`/BSIColumnData`?) | | |
| Column definitions (names, types, choices) | in the PDF? only in `columns.xml` / profile? | | |
| Layer | `/OC`? | | |
| Other Revu private keys | from `extra_key_names` | | |
| Revu Space | page keys? catalog keys? | | |

**Decision** (where the import reads column values from):

- [ ] **PDF**: read the column values from the annotation (`/BSIColumnData` or the key found).
- [ ] **Markups Summary CSV/XML**: the dealer uploads the summary with the PDF; rows are joined
  to markups by ID = `/NM` (item 10).
- [ ] **Subject only**: ignore columns; everything the import needs is in the Subject
  (`IL Run <style> @<type>`, `IL Fixture <type>`, `IL Room <name>`).

Reason: _TBD_

## 4. PDF keys Revu writes for measurement and scale (/Measure, /VP)

**Analyzer output** (viewports per page with `R`, `X[0]`, `D[0]`; measure source per markup;
markups with their own `/Measure`; markups with `/Path` curves; strict parse):

_TBD_

1. **Vertex storage.** Polylength, Length and Area geometry (`/PolyLine /Vertices`, `/Line /L`,
   `/Polygon /Vertices`) and the `/IT` values: _TBD_
2. **Scale location.** Page `/VP` viewports, each annotation's `/Measure`, or both? What do `/R`,
   `X[].U/C`, `D[].U/C`, `A[].U/C` look like? _TBD_
3. **Two viewports at different scales.** Does each markup take the viewport whose `/BBox`
   contains its first vertex? A markup outside all viewports? _TBD_
4. **Page size, `/UserUnit` and rotation.** Any effect? _TBD_
5. **Curves.** How is the Polylength arc stored (`/Path` Bézier, extra vertices, private keys)?
   Chord error against the AutoCAD arc length: _TBD_
6. **Revu's own length.** Is the measured value stored anywhere besides `/Contents`? Does the ISO
   32000-1 §12.9 formula (`computed_length`) reproduce the Markups list value? _TBD_
7. **Strict parsing.** Does every Revu file pass `strict_parse` (the portal parses strictly)? _TBD_

## 5. Count structure in the PDF and in the Markups Summary (ID and Parent)

**Analyzer output** (fixture markups by Subtype and `/IT`, `/IRT` links, distinct `/NM`;
summary ID and Parent columns, rows with a Parent, Parents that are another row's ID):

_TBD_

1. One annotation per Count or one per symbol? Subtype, `/IT`, private keys: _TBD_
2. Markups list and summary: one row per Count or per symbol? What do ID and Parent hold? _TBD_
3. Changing the Subject of one symbol: does it change the whole Count? _TBD_

## 6. Dynamic Tool Set Scaler with Drawing-mode symbols and Count tools

**Analyzer output** (fixture markup sizes): _TBD_

**Manual result** (SPIKE_STEPS part K): could the Count tool be set to Drawing mode? Did the
symbol scale? Did run line widths scale? Did the Count still count? _TBD_

## 7. Scripting plan tier

**Manual result:** plan used (Core), and whether it includes scripting or batch tools: _TBD_

## 8. Studio API payloads

**N/A.** The team decided on no Studio integration. Nothing to test.

## 9. iPad end of life, Symbols feature, DWG symbols

**Manual result** (informational): _TBD_

## 10. /NM stability through Save, Save As, copy-paste and Markups list edits

The analyzer compares `/NM` between `plan.pdf` and each `plan.<variant>.pdf`: same, same `/NM`
but edited, changed (the same markup with a new `/NM`), added, removed, and duplicates. It also
matches summary rows to PDF markups by Subject + page + length and reports whether the
summary ID equals `/NM`.

**Analyzer output:**

_TBD_

| Action (file) | `/NM` kept? | Other changes | Evidence |
|---|---|---|---|
| Save again after a move (`plan.saved-again.pdf`) | | | |
| Save As (`plan.save-as.pdf`) | | | |
| Copy / paste (`plan.copy-paste.pdf`) | | | |
| Duplicate page (`plan.duplicated-page.pdf`) | | | |
| Edit in the Markups list (`plan.edited-in-markups-list.pdf`) | | | |
| Flatten (`plan.flattened.pdf`, optional) | | | |
| Summary ID equals `/NM`? (`markups.csv`, `markups.xml`) | | | |

## Length accuracy (WP 2.6)

Run `probe_pdf` and `compare_lengths --markdown` per job (see the README). Tolerance: _TBD_ %.

| Job | Runs | Matched (id / order) | Mean error % | Mean abs % | Max abs % | p95 abs % | Within tolerance |
|---|---:|---|---:|---:|---:|---:|---:|
| `residential-simple` | | | | | | | |
| `commercial-multisheet` | | | | | | | |
| `curved-coves` | | | | | | | |

Per-run tables: _TBD_

Outliers and their cause (wrong viewport, curve chord, drawing error, calibration): _TBD_

## Supported Revu versions and plans

| Revu version | Plan (Basics / Core / Complete) | Polylength / custom columns / Tool Sets / Count? | Tested? | Notes |
|---|---|---|---|---|
| _TBD_ | | | | |

Minimum supported version: _TBD_. Plan requirement for dealers: _TBD_.

## Final markup conventions (for the dealer guide)

The contract is `tools/bluebeam/conventions.json`. Record here only what the spike changes.

| Convention | Decision |
|---|---|
| Subjects (`IL Run <style>[ @<type>]`, `IL Fixture <type>`, `IL Room <name>`, ...) | _TBD_ (keep / change) |
| Custom columns (names Revu refused, formula syntax) | _TBD_ |
| Where column values are read from (item 3 decision) | _TBD_ |
| Tool Set delivery (item 1 decision) | _TBD_ |
| Calibration and viewports | _TBD_ |
| Direction of drawing (feed end first?) | _TBD_ |
| What dealers upload (PDF; summary CSV/XML?) | _TBD_ |

## Risks and open questions

- _TBD_

## Gate C decision

Choose one and give the reason:

- [ ] **Go: PDF ingest.** The portal reads Subjects, geometry, scale and (if item 3 says so)
  column values from the marked-up PDF; strict parsing passes; lengths within tolerance.
- [ ] **Go with summary.** The PDF gives geometry and Subjects; column values come from the
  Markups Summary CSV/XML joined by ID = `/NM`.
- [ ] **Stop.** Neither path meets the accuracy or effort bar; stay with AutoCAD/DXF.

Reason: _TBD_

Conditions or follow-up work packages: _TBD_

### Sign-off

| Role | Name | Decision | Date | Signature |
|---|---|---|---|---|
| Estimating lead | | | | |
| Engineering lead | | | | |
| Product owner | | | | |
