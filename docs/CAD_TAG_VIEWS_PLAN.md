# Tag views: choose what each plan tag shows, in AutoCAD and Bluebeam

Status: **implemented** (2026-12-11, toolkit 0.11.0). Owner request: *"I want the tool to allow me to hide some
aspects of the E-ANNO-TAGS that are added, like for some, I want the full information but for some I just want
the fixture type and that's it, etc. ... for AutoCAD and Bluebeam."*

## 1. What exists

| Tag | Block | Attribute lines (today) | Redrawn by |
| --- | --- | --- | --- |
| Run | `IL-RUNTAG` on E-ANNO-TAGS | TAG = run id (`x N` when stacked), STYLE = style, LENGTH = length hint or built length (+ kits), PART = part number (hidden) | `il-tag-run` (ILUPDATE, ILSTYLE, ILRECEIPT, ...): erased and inserted again |
| Group | `IL-GROUPTAG` on E-ANNO-TAGS (the group itself) | TAG = group id, RUNS = `<Type>  <n> runs[  no PSU]`, PART (hidden) | `il-update-group-tag-in` sets attributes |
| Cabinet | `IL-CABTAG` on E-ANNO-TAGS, owned by the outline | TAG, RATING, ACCESS (hidden) | `il-tag-cabinet`: erased and inserted |
| Wire | `IL-WIRETAG` on E-ANNO-TAGS, owned by the path | TAG, LENGTH | `il-tag-wire` sets attributes, inserts when missing |
| PSU | `IL-PSUTAG` (the PSU itself; attributes on E-ANNO-TAGS) | TAG, LOAD, MODEL (hidden) | `il-update-psu-tag-in` sets LOAD |

Every tag shows the same lines; there is no way to show less on some and more on others. The schedule **Type**
(`fixture_type`, e.g. `L1`) is not on a run tag at all. Bluebeam has no tags: the parity registry says "Revu has
no tags to redraw"; the portal only gives back a schedule PDF and a checked PDF.

## 2. Design: one view model, two front ends

A **tag view** says which fields a tag shows, in order:

| Kind | Fields (in "Full" order) | Standard (today's look) | Can be left out |
| --- | --- | --- | --- |
| RUN | `id`, `type`, `style`, `length`, `part` | id, style, length | yes |
| GROUP | `id`, `type`, `runs`, `part` | id, type + runs | no (the tag is the group): None blanks it |
| CABINET | `id`, `rating`, `access` | id, rating | yes |
| WIRE | `id`, `length` | id, length | yes |
| PSU | `id`, `load`, `model` | id, load | no (the tag is the PSU): None blanks it |

A view is stored as text: `""` Standard (unchanged behaviour), `"none"` no tag, or a field list such as
`"type"` or `"type,length"`. Presets: **Standard**, **Full**, **Type only** (runs, groups), **Type and length**
(runs), **Tag only**, **None**, **Custom** (pick fields in order). Unknown fields are dropped; an empty list is
Standard.

**Rendering a view** onto a block: the chosen fields fill the block's attribute lines in order (TAG, then the
next...), each filled line visible, each unused line blank and hidden. When there are more fields than lines, the
first fields share line 1 (`L1-01  L1`). Standard keeps today's code path exactly (old drawings and existing
tests are untouched).

**Which view a tag gets** (most specific first): the object's own override → a rule for its schedule Type (runs
and groups) → the drawing's default for its kind → Standard.

The model exists twice with the same results: `system_design/tag_views.py` (Python, for the server and Bluebeam)
and `il-tag-*` in `tools/cad_toolkit/lisp/il-model.lsp` (pure AutoLISP); `tests/portal_unit/test_tag_views.py`
runs both on shared cases (`tools/system_designer/fixtures/cad/tag-view-cases.json`).

## 3. AutoCAD (toolkit 0.11.0)

- **Storage:** kind defaults in the drawing settings (`tag_views`: `{RUN: "type", ...}`), Type rules in
  `tag_types` (`{L1: "type,length"}`), overrides on the object's XData (`tags`). Copies keep their override.
- **`ILTAGS`** `[Defaults/Types/Select/Clear/List]`:
  - *Defaults*: a kind, then a preset (or Custom) for every tag of that kind;
  - *Types*: one or more schedule Types (listed from the drawing), then a preset (or "Drawing default" to remove
    the rule) for their runs and groups;
  - *Select*: pick runs, groups, cabinets, wires or PSUs (picking a tag picks its owner), then a preset for them;
  - *Clear*: picked objects go back to their Type rule or the default;
  - *List*: the defaults, Type rules and how many objects have their own view.
  Every change redraws the affected tags at once (the same pass ILUPDATE runs).
- **Rendering:** `il-insert` takes the attributes to show; `il-tag-run`, `il-tag-cabinet`, `il-tag-wire`,
  `il-update-group-tag-in` and `il-update-psu-tag-in` build the field values, resolve the view and either keep
  the Standard path or write the view's lines. None leaves run, cabinet and wire tags out (their owners stay
  checked and quoted); groups and PSUs keep their box with blank lines.
- The package (`ilq/2`) and its content hash do not change: views are display only.

## 4. Bluebeam

Revu has no tags to redraw, so the portal draws them: **the tagged PDF** of a Bluebeam import is the user's own
marked-up PDF with a small FreeText tag beside (to the right of, from the top of) each run, cabinet, wire and PSU
markup, and each group's tag beside its first run's markup (tags of one markup stack downwards). All tags are on
one optional content layer **ilLumenate tags** (switch it off in Revu's Layers panel). It is an incremental
update like the checked PDF: the user's bytes and markups are kept; tags an earlier tagged PDF left (a re-uploaded
tagged PDF) are removed from the pages first, so tags are never doubled. Tag text comes from the import's
package and receipt (`bluebeam_output.tag_objects`): run id (`x N` copies), Type, style, built length (else the
drawn length), part number; group id, Type, run count, part number; cabinet id, rating, access note; wire id and
length in feet; PSU id, load (the receipt's watts of the runs it feeds) and model (Item code). No prices. A tag
whose object has no markup in the import's markup map is left out; None leaves any tag out (the PDF has no
group or PSU block to blank).

- **Views:** the same kinds, presets and resolution order (`tag_views.resolve`). Stored on the import record
  (`ilL-CAD-Import.tag_views_json`, `{kinds, types, objects}`, cleaned by `tag_views.clean_views`) and copied to
  the schedule's next import (`drawing_import.previous_tag_views`), so a re-upload keeps the same tags.
- **Endpoints** (`portal/bluebeam_output.py`, Bluebeam imports with their stored PDF only, the drawing import's
  read access): `get_tag_views` (GET: the views, each kind's presets, fields and ids, the schedule Types),
  `save_tag_views` (POST, also needs schedule write access) and `download_tagged_pdf` (GET).
- **Portal:** after a Bluebeam import (and on an import opened from the history) the dialog shows a **Tags on the
  PDF** panel: a view per kind the drawing has, a view per schedule Type ("Drawing default" first) and single
  tags as lines (`L1-02: type, length`); **Save and download the tagged PDF** saves, then downloads.
- **Desk:** the import's links add **Tags on the PDF...**, a dialog with the same fields.
- **Re-upload:** tag markups (Subject `IL Tag <kind>`, name `iltag-...`) are skipped silently by the reader
  (`bluebeam_ingest.is_check_markup`), like the checked PDF's.

## 5. Tests

Parity cases (Python and LISP give the same lines for every case), LISP rendering through the fake drawing
(attribute text and visibility, None leaves the run tag out, Type rules and overrides win in order), ILTAGS
flows, the tagged PDF (one FreeText per tagged markup on the layer, views applied, skipped on re-upload), the
endpoint's access and storage, and the dialogs' Tags panel.
