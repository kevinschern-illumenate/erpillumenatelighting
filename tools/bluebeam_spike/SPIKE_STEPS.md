# Bluebeam spike: steps in Revu 21

This is the checklist for the WP0 spike. You need Revu 21 (Core is enough) on Windows.
It takes about two hours. Work through the parts in order. Do not skip the exports.

The names below come from [`tools/bluebeam/conventions.json`](../bluebeam/conventions.json).
Type them exactly, with the same capitals and spaces.

When something does not work as written, do not stop. Write what you saw in `NOTES.md`
and go on. A surprise is a finding.

## A. Set up

1. Open Revu. Go to **Help > About**. Write the version and the plan (Core) in `NOTES.md`.
2. Make a folder for this job, for example `residential-simple`. All files below go in it.
3. Plot a plan to PDF. Use one sheet with a plan view and one enlarged detail at a
   different scale. No client names, addresses or title blocks.
4. Open the PDF in Revu. Save it right away as `plan.pdf` in the job folder.
5. Open these panels: **Markups list** (Alt+L), **Properties**, **Tool Chest**,
   **Measurements**, **Spaces** (all under the panel menu or **Window**).

## B. Calibrate and add two viewports (item 4)

1. In the **Measurements** panel, click **Calibrate**. Click two points of a known
   dimension on the plan view. Type the real length. Click **OK**.
2. In the **Measurements** panel, find **Viewports**. Click **Add**.
3. Drag a box around the plan view. Name the viewport `Plan`.
4. Add a second viewport around the enlarged detail. Name it `Detail`.
5. Select the `Detail` viewport. Calibrate it on a known dimension in the detail.
   Its scale must differ from `Plan` (for example 1/4" = 1'-0" and 1/2" = 1'-0").
6. Write both scales in `NOTES.md`.

## C. Create the custom columns

1. In the **Markups list**, open **Manage Columns** (the columns button, or right-click
   a column header).
2. Go to **Custom Columns**. Click **Add** for each column below. Use the name and type
   exactly as shown. For a Choice column, add each choice.

   | Name | Type | Choices or formula |
   |---|---|---|
   | `ilL Kind` | Choice | Run, Fixture, Room, Cabinet, PSU, Control, Wire, Jumper, Feed |
   | `ilL Type` | Text | |
   | `ilL Style` | Text | |
   | `ilL Feed` | Choice | End, Double-end, Center, Multi-feed |
   | `ilL Lead (in)` | Number | |
   | `ilL Env` | Choice | dry-concealed, in-wall, plenum, riser, raceway, damp, wet, outdoor-exposed, direct-burial |
   | `ilL Level` | Text | |
   | `ilL Label` | Text | |
   | `ilL Mount` | Text | |
   | `ilL Aim` | Text | |
   | `ilL Circuit` | Text | |
   | `ilL Zone` | Text | |
   | `ilL Note` | Text | |
   | `ilL W-ft` | Number | |
   | `ilL Max run (ft)` | Number | |
   | `ilL Watts` | Formula | `Measurement * [ilL W-ft]` |
   | `ilL Over max` | Formula | `Measurement / [ilL Max run (ft)]` |
   | `ilL Catalog` | Text | |

   These are the phase 1 columns. The phase 2 columns (`ilL PSU`, `ilL Cabinet`,
   `ilL Group`, `ilL Copies`, `ilL Item`, `ilL Rating`) are optional for the spike.
3. Revu does not accept `/` in a column name, which is why the watts-per-foot column is
   `ilL W-ft`. If Revu refuses another name (for example the brackets in `ilL Lead (in)`),
   or a formula, write the exact message in `NOTES.md`. Use the closest
   name Revu accepts and write that down too.
4. In the Markups list, right-click a column header. Turn on these columns: **Subject**,
   **Page Label**, **Page Index**, **Measurement**, **Length**, **Area**, **Count**,
   **Space**, **ID**, **Parent**, and all `ilL` columns. If **ID** or **Parent** is not
   offered, write that in `NOTES.md`.

## D. Draw runs and rooms

Set the Subject in the **Properties** panel, field **Subject**, right after you draw.

1. Choose **Tools > Measure > Polylength** (Shift+Alt+L).
2. In the `Plan` viewport, draw a run with three straight segments. Press Enter to finish.
   Subject: `IL Run HD27-DRY @L1`.
3. Draw a second run in the `Plan` viewport. Subject: `IL Run HD27-DAMP @L2`.
   Make one segment an arc: switch to arc mode while drawing (the **Arc** option in the
   Measurements panel or the right-click menu while the tool is active). Write in
   `NOTES.md` how you drew the arc.
4. Draw a third run inside the `Detail` viewport. Subject: `IL Run HD27-DRY @L1`.
5. Choose **Tools > Measure > Area** (Shift+Alt+A). Draw a room. Subject:
   `IL Room Kitchen`. Draw a second room. Subject: `IL Room Bath`.
6. In the **Spaces** panel, click **Add Space**. Draw a space over the kitchen. Name it
   `Kitchen`. This tests what Revu writes for a Space.

## E. Make a fixture Count tool and place fixtures (items 5 and 6)

1. Get a symbol to copy. Open the kit's symbols PDF,
   `illumenate_lighting/public/cad_toolkit/ilLumenate-lighting-symbols.pdf`, in Revu.
   Or plot `illumenate_lighting/public/cad_toolkit/ilLumenate-lighting-symbols.dxf` to PDF
   (AutoCAD or DWG TrueView) and open that.
2. Choose **Tools > Snapshot** (G). Drag a box around one downlight symbol.
3. Go back to `plan.pdf`. Press Ctrl+V to paste the symbol.
4. Right-click the pasted symbol. Choose **Add to Tool Chest** and pick
   **My Tools** for now.
5. In the Tool Chest, right-click the new tool. Choose **Create Count** (it may be called
   **Create Count Measurement**). Revu makes a Count tool from the symbol.
6. Right-click the Count tool. Choose **Drawing Mode**. Write in `NOTES.md` if this was
   not possible.
7. Select the Count tool. Click 5 times on the plan to place 5 fixtures. Press Esc.
8. Select one of the new fixtures. Set Subject: `IL Fixture D1`. Check whether the other
   four changed too. Write the answer in `NOTES.md`.
9. Start the Count tool again. Place 3 more fixtures. Press Esc. Set Subject:
   `IL Fixture D1`.
10. Look at the Markups list. Is it one row per Count, or one row per symbol? Is there a
    parent row? Write it in `NOTES.md`.

## F. Fill the columns and save the Tool Set

1. Fill the columns in the Markups list for every markup:
   - runs: `ilL Kind` = Run, `ilL Type` = L1 or L2, `ilL Style` = HD27-DRY or HD27-DAMP,
     `ilL Feed` = End, `ilL Lead (in)` = 120, `ilL W-ft` = 4.4, `ilL Max run (ft)` = 32;
   - rooms: `ilL Kind` = Room, `ilL Env` = dry-concealed, `ilL Level` = L1;
   - fixtures: `ilL Kind` = Fixture, `ilL Type` = D1, `ilL Mount` = recessed,
     `ilL Circuit` = 1.
2. Give every markup its own `ilL Note`: `N-01`, `N-02`, `N-03` and so on. The analyzer
   looks for these values inside the PDF to find where Revu stores columns (item 3).
3. Check that `ilL Watts` shows a number on the runs. Write in `NOTES.md` if not.
4. In the **Tool Chest**, click the add (+) button. Choose **New Tool Set**. Title:
   `ilLumenate`. Save it in the job folder.
5. Add one tool for each kind. Right-click a markup and choose **Add to Tool Chest >
   ilLumenate**:
   - the `IL Run HD27-DRY @L1` run (with its column values filled);
   - the `IL Run HD27-DAMP @L2` run;
   - the `IL Room Kitchen` area;
   - the `IL Fixture D1` Count tool (drag it from My Tools, or add a placed fixture).
6. Press Ctrl+S to save `plan.pdf`.

## G. Test: does a saved tool keep column values? (item 2)

1. In the Tool Chest, open the properties of the `IL Run HD27-DRY @L1` tool. Can you see
   or set the `ilL` columns there? Write the answer in `NOTES.md`.
2. Use that tool to draw one more run in the `Plan` viewport. Do not type anything.
3. Look at the new row in the Markups list. Which `ilL` values are filled? Write them in
   `NOTES.md`. Leave this run in the drawing.
4. Do the same with the `IL Fixture D1` Count tool: place one fixture, do not type,
   check the columns.
5. Press Ctrl+S.

## H. Export everything

Do all exports from the same saved state. Do not change `plan.pdf` after this part.

1. `plan.pdf`: already saved. Do not flatten.
2. **Markups Summary as CSV**: in the Markups list, choose **Summary > Create Summary**.
   Format **CSV**. Columns: all columns turned on in part C step 4, including **ID**,
   **Parent**, the column headers and the measurement units if offered, and every `ilL`
   column. Save as `markups.csv`.
3. **Markups Summary as XML**: same dialog, format **XML**, same columns. Save as
   `markups.xml`.
4. **Tool Set**: Tool Chest > **Manage Tool Sets**. Select `ilLumenate`. Click
   **Export**. Save as `toolset.btx`.
5. **Columns**: Markups list > **Manage Columns** > **Export**. Save as `columns.xml`.
6. **Profile**: **Revu > Profiles > Manage Profiles**. Select your profile. Click
   **Export**. Save as `profile.bpx`.

## I. Round-trip copies for /NM (item 10)

Each copy starts from `plan.pdf`. Copy the file in Windows Explorer first, then open the
copy. Never save `plan.pdf` itself again.

1. `plan.saved-again.pdf`: open the copy. Move one run a little. Press Ctrl+S. Close.
2. `plan.save-as.pdf`: open `plan.pdf`. Choose **File > Save As**. Save as
   `plan.save-as.pdf`. Close without saving `plan.pdf`.
3. `plan.copy-paste.pdf`: open the copy. Select one run. Press Ctrl+C, then Ctrl+V, and
   place the copy. Press Ctrl+S. Close.
4. `plan.duplicated-page.pdf`: open the copy. In **Thumbnails**, right-click the page and
   choose **Duplicate**. Press Ctrl+S. Close.
5. `plan.edited-in-markups-list.pdf`: open the copy. In the Markups list, change the
   `ilL Note` of one run to `EDITED` and change its **Status**. Press Ctrl+S. Close.
6. Optional: `plan.flattened.pdf`: open the copy, choose **Flatten Markups**, save.

## J. Test: does a hand-edited Tool Set load? (item 1)

1. Put the files in the corpus folder (part M) and run the analyzer once (part N).
2. The analyzer prints a line that starts with `python3 -m tools.bluebeam_spike.analyze_spike --edit-btx`.
   Run it. It writes `toolset.edited.btx` with the Subject `IL Fixture D1` changed to
   `IL Fixture D9`. The original file is not changed.
   - If the analyzer says the Subject is in plain text, you can also do it by hand: open a
     copy of `toolset.btx` in Notepad, change `IL Fixture D1` to `IL Fixture D9`, and save
     it as `toolset.edited.btx` with the same encoding.
3. In Revu: Tool Chest > **Manage Tool Sets** > **Add** (or **Import**). Pick
   `toolset.edited.btx`.
4. Write in `NOTES.md`: did it load? Any error?
5. Open a copy of `plan.pdf`. Place one fixture with the edited tool. Is its Subject
   `IL Fixture D9`? Close the copy without saving.
6. Remove the edited Tool Set from the Tool Chest again.

## K. Test: Tool Set Scaler with the Count symbol (item 6)

1. In the Tool Chest, open the `ilLumenate` Tool Set menu. Find the **Scale** control
   (the Dynamic Tool Set Scaler).
2. Open a copy of `plan.pdf`. Make the tools larger. Place one fixture with the
   `IL Fixture D1` Count tool.
3. Write in `NOTES.md`: did the Count symbol change size? Did the run tools change line
   width? Did the Count still count?
4. Set the scale back. Close the copy without saving.

## L. Things to write down (items 7, 8, 9)

1. Item 7: which plan you have (Core) and whether it includes scripting
   (Revu Script or batch tools). Look in **Help > About** or your account page.
2. Item 8: Studio API: not needed. The team decided on no Studio integration.
3. Item 9: anything you know about the iPad app end of life, the **Symbols** feature,
   and DWG symbols. This is for information only.

## M. Where the files go

Put the job files in the repository folder:

```
tools/system_designer/fixtures/cad/bluebeam/<job>/
  plan.pdf
  markups.csv
  markups.xml
  toolset.btx
  toolset.edited.btx          (after part J)
  columns.xml
  profile.bpx
  plan.saved-again.pdf
  plan.save-as.pdf
  plan.copy-paste.pdf
  plan.duplicated-page.pdf
  plan.edited-in-markups-list.pdf
  plan.flattened.pdf          (optional)
  NOTES.md
```

Put the master files in `tools/bluebeam/seed/`:

```
tools/bluebeam/seed/
  ilLumenate-master.btx       (the ilLumenate Tool Set, a copy of toolset.btx)
  columns.xml                 (from part H step 5)
  ilLumenate.bpx              (optional, the profile)
```

Keep each job folder under 5 MB. Use no confidential data.

## N. Run the analyzer

From the repository root:

```
python3 -m tools.bluebeam_spike.analyze_spike tools/system_designer/fixtures/cad/bluebeam/<job>
```

It prints one status line per spike item and writes `analysis.json` and `analysis.md` in
the job folder. Copy each item from `analysis.md` into
[`docs/BLUEBEAM_SPIKE_REPORT.md`](../../docs/BLUEBEAM_SPIKE_REPORT.md), and add your
`NOTES.md` answers for the items marked `needs-manual`.
