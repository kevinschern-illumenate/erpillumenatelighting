# Catalog Studio on iPad: layout, responsive design and quality of life (PDR)

Status: implemented (T1–T5), 2026-12-13, with the recommended decision on TD1–TD6. See §9. Follows `CATALOG_STUDIO_PDR_2026_12.md` (phases 0 to 4 shipped).
Scope: the Studio page (`/catalog-studio`, `tools/catalog_studio_ui`) and its Command Center embed.
Nothing here changes how changesets are saved, checked or applied.

## 0. Summary

Catalog Studio was built for a desktop: three fixed panes (Explorer 230 px, grid, Inspector 360 px)
and one breakpoint at 1100 px that narrows them to 190 px and 300 px. On an iPad this leaves the grid
and the Inspector, the record editing panel on the right, too small to work in:

- **iPad portrait (820 px):** the grid gets 330 px, enough for one column, and the Inspector 300 px.
- **iPad mini portrait (744 px) or Split View:** about 200 px of grid, so cells can't be reached at all.

The Inspector shows a record's fields as one flat list with no grouping, find or filter. Real
DocTypes are long:

| DocType (live ERPNext) | Value fields | ERPNext sections | Child tables | Conditional fields (`depends_on`) |
|---|---|---|---|---|
| ilL-Fixture-Template | 60 | 21 | 16 | 0 |
| ilL-Webflow-Product | 58 | 12 | 12 | 13 |
| ilL-Spec-Driver | 48 | 8 | 2 | 3 |
| Item | 100 | 22 (12 tabs) | 9 | 46 |

The plan, in four phases:

| Phase | What changes | Size |
|---|---|---|
| T1 | Touch-friendly sizing: larger text and tap targets, a text-size setting, correct iPad screen height | S |
| T2 | Responsive layout: collapsible Explorer, resizable Inspector, a one-row top bar, a compact grid toolbar | M |
| T3 | Narrow layout: Grid and Record shown one at a time, record stepping, full-screen dialogs | M |
| T4 | Inspector features: ERPNext sections, find a field, filters, `depends_on`, two-column fields, jump menu | M–L |
| T5 | Verification at iPad sizes, folded into each phase | — |

T1 and T2 alone should make the iPad usable. T3 and T4 make it pleasant.

## 1. How this was evaluated

The current bundle (commit `47ac1e8`) was driven in Chromium against `tests/mock-erp.mjs`, with
iPad device emulation (touch, mobile viewport, the page's `width=device-width` viewport tag). The
driver schema was padded to about 25 fields so the Inspector looks like a real record. Field counts
in the table above come from the live ERPNext DocType metadata, read only.

| Viewport | Explorer | Grid area | Inspector | Top bar height | Result |
|---|---|---|---|---|---|
| Desktop 1500×950 | 230 | 910 | 360 | 48 | Fine |
| iPad Pro 13" landscape 1366×1024 | 230 | 776 | 360 | 48 | Fine, small text |
| iPad Air / Pro 11" landscape 1180×820 | 230 | 590 | 360 | **91** (wraps) | Usable, cramped; about 4 grid columns |
| iPad Air / Pro 11" portrait 820×1180 | 190 | **330** | **300** | **91** | One grid column; narrow Inspector |
| iPad mini portrait 744×1133 | 190 | **~250** | 300 | 112 | Grid cells beyond the name unreachable |
| Split View half 590×820 | 190 | **~200** | ~400 | 160 | Grid unusable |

Keyboard shortcuts already accept Cmd as well as Ctrl, so an iPad keyboard works for undo, redo,
save, search, copy and paste.

## 2. Findings

Severity: **H** blocks work on iPad, **M** slows it down, **L** polish.

### Layout
- **F1 (H) Fixed three-pane grid.** `.studio-main` is `230px | 1fr | 360px`, with one media query.
  Below about 1000 px the panes sit side by side even when the grid has no room.
- **F2 (H) No way to hide or resize panes.** The Explorer is needed for a few seconds per session
  but takes 190–230 px all the time. The Inspector can't be widened to edit, or narrowed to scan
  the grid.
- **F3 (M) The top bar wraps to two or three rows** below 1180 px: brand, title, save state,
  search, then six buttons. That uses 91–160 px of height.
- **F4 (M) The grid toolbar wraps to three or four rows** in portrait (filter rows, find a column,
  only columns with data, + New row, Set field). That is about 200 px before the first record.
- **F5 (M) `height: 100vh`.** On iPad Safari, `100vh` is taller than the visible area while the
  toolbar shows, so the changes bar can be partly hidden. The on-screen keyboard also covers the
  lower Inspector fields without resizing anything.
- **F6 (L) The grid footer hint** ("Paste blocks from Excel…") takes two to six lines on narrow
  widths.

### The Inspector (record editing panel)
- **F7 (H) A flat list of every field.** The 60 fields of a template appear in one column with no
  ERPNext sections. `meta.py` drops Section, Column and Tab Breaks (`NON_VALUE`), so the grouping
  people know from Desk is lost.
- **F8 (H) No way to find a field.** There is no field search, no "only filled / changed / required /
  with problems" filter, and no jump list. On a tablet, finding "Lens Finish" means scrolling past
  40 inputs.
- **F9 (M) `depends_on` is ignored.** The schema carries `depends_on`, but the Inspector shows every
  field. For Item, 46 of 100 fields carry a condition and Desk hides them when it is false.
- **F10 (M) One field per line at any width.** When the Inspector is wide, as it will be in
  portrait-narrow mode, short fields such as Int, Float, Check and Select waste space.
- **F11 (M) No previous/next record.** Editing a series of records means tapping back to the grid
  row each time, which in narrow layouts is in another pane.
- **F12 (L) Check fields render centered.** The checkbox stretches across the grid cell
  (visible on "Is Active").
- **F13 (L) The sticky header is tall.** Title, chip and three to five action buttons take about
  180 px at the top of a 1057 px pane in portrait.

### Touch and readability
- **F14 (H) Text is small for a tablet held at arm's length.** The base is 13 px, grid 12 px, help
  and status text 11 px. There is no text-size control, and pinch-zoom resizes the whole page,
  which breaks the pane layout.
- **F15 (M) Inputs below 16 px make iPad Safari zoom in on focus** in some modes, and the page then
  stays zoomed.
- **F16 (M) Small tap targets.** Grid rows are 28 px, checkboxes about 13 px, the tab close × and
  icon buttons are 15 px glyphs. Apple's guideline is 44 pt; 36–40 px is workable with care.
- **F17 (M) Information behind hover.** Cell problems and "Was: …" values are in `title` tooltips,
  which don't exist on touch. The Explorer's "+" icons are at 35% opacity until hovered, so on
  touch they look disabled.
- **F18 (L) Dialogs are capped at 90vh** and center at 5vh. On portrait they are fine; in Split
  View they waste the edges.

### Embed and performance
- **F19 (M) Command Center embed:** the iframe is `100vh - top - 16px` (`cc.css`). It inherits F5,
  and on iPad the Command Center's own navigation narrows it further. The "Open full screen" link
  exists but is easy to miss.
- **F20 (M) Bundle budget:** the bundle is 349.6 KB against the 350 KB budget (PDR 7.7). Any
  feature work here needs a decision on the budget (see TD5).

## 3. Goals and non-goals

**Goals**
1. On every iPad, in either orientation, a record can be found, opened, edited field by field and
   applied without pinch-zooming.
2. The grid always shows at least the name column plus two value columns, or is shown on its own.
3. In the Inspector, any field is at most two taps away: jump or find, then the field.
4. Layout choices (pane widths, collapsed Explorer, text size, collapsed sections) are remembered on
   that device.
5. The desktop stays as it is by default: same panes and density at ≥ 1280 px with a mouse.

**Non-goals**
- A phone layout below 590 px. It stays usable but is not designed for.
- Offline editing.
- Apple Pencil or handwriting input.
- Changing saves, checks, Apply or anything else server-side, apart from the schema's section
  labels in T4.

## 4. Design

### 4.1 Layout modes

The mode is chosen from the Studio's own width, which inside the Command Center iframe is the
iframe's width. The input type is chosen by `@media (pointer: coarse)`, independently of the mode.

| Mode | Width | Panes | Typical device |
|---|---|---|---|
| **Wide** | ≥ 1280 | Explorer · Grid · Inspector, as today; Explorer collapsible, Inspector resizable | Desktop, iPad Pro 13" landscape |
| **Medium** | 900–1279 | Explorer collapsed to a 44 px rail (opens as an overlay drawer) · Grid · Inspector (resizable, default 420 px) | iPad Air/Pro 11" landscape, iPad Pro 13" portrait (1024) |
| **Narrow** | < 900 | One pane at a time: **Grid** or **Record**, switched by a segmented control in the top bar; Explorer is a drawer | iPad portrait, iPad mini, Split View |

- **Resizing.** A drag handle sits between the grid and the Inspector (pointer events, so it works
  with touch and mouse). Its range is 300 px to 60% of the width, and double-tap resets it. The
  width is stored in `localStorage` per mode.
- **Explorer.** A collapse button («) works in Wide mode too. In collapsed form the rail keeps one
  icon per open DocType group, plus Find a DocType. Opening it shows an overlay drawer with a
  scrim; picking a DocType closes it.
- **Narrow Record view.** Tapping a row's mark, or any cell, while in Grid view sets the selection.
  A "Record ›" control then shows the Inspector full-width. Record view has a back control
  ("‹ Grid") and previous/next record arrows (F11). Editing a cell inline still works in Grid view.

### 4.2 Top bar and toolbars
- **One row in all modes.** Brand (hidden in Narrow and embedded) · changeset title (flexes,
  truncates) · save state as a dot plus a short word, with the full text in a popover on tap ·
  search (an icon in Medium and Narrow that expands over the bar) · **Review & apply** (always
  visible) · an overflow "⋯" menu with Changesets, Recipes, the Tools items, Undo and Redo.
  Undo and Redo also stay as buttons in Wide mode.
- **Grid toolbar.** One row: Filter rows (flexes), a "Columns ▾" popover holding Find a column and
  Only columns with data, + New row, and Set field (n) when rows are checked. The footer hint moves
  into the Columns popover and a first-visit tip.
- **Notices.** Banners stay, but stack under the top bar with a maximum of two visible; more
  collapse into "+n more".

### 4.3 Inspector
1. **Sections from ERPNext (F7).** `meta.py` adds `section` (the label of the nearest Section Break
   or Tab Break above the field, else the DocType name) and `tab` to each field. This bumps
   `schema_version` to 4; old clients ignore the new keys. The Inspector renders collapsible
   sections in ERPNext order:
   - each header shows changed and problem counts;
   - a section with a change or a problem opens automatically;
   - collapsed state is remembered per DocType.
2. **Find a field (F8).** A search box at the top of the field list matches labels, fieldnames and
   descriptions, and filters as you type.
3. **Filter chips (F8):** All · Filled · Changed · Required · Problems. Counts sit on each chip;
   the choice is remembered per DocType.
4. **Jump menu (F8).** A "Sections ▾" button in the sticky header lists the sections with counts and
   scrolls to one.
5. **`depends_on` (F9).** A small evaluator handles Frappe's common forms: a bare fieldname,
   `eval:doc.f`, `==`, `!=`, `&&`, `||`, `!`, `in [..]`, and numeric comparisons. Fields whose
   condition is false are hidden. Anything the evaluator can't read is shown, so nothing is wrongly
   hidden. The existing "Show hidden fields" toggle also shows these. This is display only:
   `mandatory_depends_on` stays the server's job.
6. **Two columns when wide (F10).** When the Inspector is ≥ 560 px, short field types (Int, Float,
   Currency, Percent, Check, Select, Date, Link, Data) pair up two per row. Long text, Attach and
   tables span both columns.
7. **Compact sticky header (F13).** The header shows the title, chip, ‹ › arrows and a "⋯" menu.
   The action buttons (Open in Desk, Reload, Revert, Deactivate, Close, family actions) move into
   that menu, except the one most likely action, which stays visible.
8. **Check fields aligned left (F12)**, with a 24 px hit area and the label to the right.
9. **Child tables** keep the inline mini grid, with a horizontally scrolling body and a sticky row
   number. On touch, each row gets a 40 px height.

### 4.4 Touch and readability
- **Text size setting (F14).** "Aa" in the overflow menu offers four steps: Compact 13 · Default
  14 · Large 15 · Larger 16. It is applied as CSS variables (`--fs`, `--fs-grid`, `--fs-help`,
  `--row-h`) on `.studio` and stored per device. The default is 13 on fine pointers, so the
  desktop is unchanged, and 15 on coarse pointers. Help and status text never go below 12 px.
- **No zoom on focus (F15).** On coarse pointers, inputs, selects and textareas render at ≥ 16 px.
  Grid cells keep a smaller *display* font and switch to 16 px only for the focused editor.
- **Tap targets (F16).** With `pointer: coarse`:
  - grid rows 40 px, and checkboxes 20 px inside a 40 px cell;
  - tab close and icon buttons get a 36 px hit area, with padding instead of a larger glyph;
  - Explorer rows are 36 px, and "+" is always fully visible (F17).
- **Tap to see cell details (F17).** On touch, tapping a selected cell that has problems, a change
  or a conflict shows a small popover under it with the messages, "Was: …" and Revert. Mouse users
  keep the tooltips.
- **Viewport (F5).** Use `height: 100dvh` with a `100vh` fallback, and pad the page for safe areas
  (`env(safe-area-inset-*)`). While the on-screen keyboard is open (`visualViewport` resize), keep
  the focused field scrolled into view, and hide the changes bar so the field isn't covered.
- **Dialogs (F18).** In Narrow mode, dialogs open full-screen with a sticky header and footer, so
  Apply and Close are always reachable.

### 4.5 Command Center embed (F19)
- The iframe height uses `dvh` (in `cc.css`).
- On coarse pointers, the Catalog tab's intro line gets a short "For the most room on a tablet, open
  full screen ↗" hint next to the existing link.
- Layout modes in the Studio follow the iframe's width, so the embed gets Medium or Narrow
  automatically.

### 4.6 Preferences

One `localStorage` key, `ill-catalog-studio-layout`, versioned:
`{ v: 1, explorer: 'open'|'collapsed', inspectorWidth: {wide, medium}, fontStep, sections: {doctype: [collapsed…]}, filters: {doctype: chip} }`.
Unreadable or old values are ignored and the defaults are used.

## 5. Work packages

Each package ends with the browser flows passing (desktop and iPad viewports), `npm test`, the
bundle under budget, and a commit and push. T1 to T3 change only the bundle and CSS (Pull, no
Migrate). T4 also changes `meta.py`, which is still a normal deploy with no Migrate.

### T1: Touch-friendly sizing (S)
- `studio.css`:
  - font and size variables; coarse-pointer rules for rows, inputs (≥ 16 px), checkboxes and
    icon hit areas;
  - help and status text at least 12 px;
  - `100dvh` and safe-area padding;
  - Check alignment fix (F12).
- App: an "Aa" text-size control (in the top bar until T2 adds the overflow menu); the preference
  is stored.
- Accept: at 820×1180 with touch emulation, grid rows are ≥ 40 px, focused inputs are ≥ 16 px, and
  the changes bar is fully visible. At 1500×950 with a mouse, screenshots match today's apart from
  the Check fix.

### T2: Responsive shell (M)
- Wide, Medium and Narrow modes from a `ResizeObserver` on `.studio`, exposed as a class
  (`is-wide`, `is-medium`, `is-narrow`) and a React value.
- Explorer collapse, rail and drawer; a resizable Inspector with stored widths.
- One-row top bar with the overflow menu; one-row grid toolbar with the Columns popover; notice
  stacking.
- Accept:
  - at 1180×820, the top bar is one row ≤ 56 px and the grid shows ≥ 5 columns with the Inspector
    at 420 px;
  - at 1024×1366, the Explorer is a rail;
  - resizing persists across reloads.

### T3: Narrow mode (M)
- Grid and Record switching, previous and next record (also on Inspector arrows and Cmd+↑/↓ in
  every mode), full-screen dialogs, the on-screen keyboard handling from 4.4.
- Accept:
  - at 744×1133 and 590×820, flow A (open three drivers, set a field on all, apply) and flow B (new
    record without a template) complete by touch alone;
  - the Review dialog's Apply button is visible without scrolling.

### T4: Inspector features (M–L)
- Server: `meta.py` adds `section` and `tab` to fields; `schema_version` 4; a unit test in
  `tests/portal_unit` for the section labels (Section Break with and without a label, Tab Break,
  child tables).
- Client: sections, find a field, filter chips, jump menu, the `depends_on` evaluator (with unit
  tests in `tests/*.test.js` for each supported form and the "unknown means show" rule),
  two-column fields, compact header with the "⋯" menu, touch cell popover (F17).
- Accept:
  - on a 60-field template, any field is reachable in ≤ 2 taps;
  - a section with a change or problem opens by itself;
  - Item hides its inapplicable fields and "Show hidden fields" brings them back;
  - no field that Desk would show is hidden.

### T5: Verification (folded into each phase)
- `tests/studio-browser.mjs` gains a tablet section that repeats flows A and B at 820×1180 and
  1180×820 with touch emulation, and asserts the pane widths and the one-row bars from the
  acceptance criteria.
- Screenshots of each mode are reviewed by hand before each push (`SHOTS=dir`).
- Training 11 (lesson 11.2) gets a short "Using Studio on an iPad" section in T3.

## 6. Decisions for you

| # | Question | Options | Recommendation |
|---|---|---|---|
| TD1 | Narrow-mode Inspector | (a) full-pane Grid/Record switch · (b) bottom sheet over the grid | **(a)**: a bottom sheet leaves too little height for 60-field records and fights the on-screen keyboard |
| TD2 | Default text size on iPad | (a) 15 px with the Aa control · (b) keep 13 px, control only | **(a)**: "hard to see" was the first complaint; the desktop keeps 13 |
| TD3 | Inspector sections | (a) from ERPNext Section/Tab Breaks (small `meta.py` change) · (b) client-only grouping by field type | **(a)**: matches Desk, so people find fields where they expect them |
| TD4 | `depends_on` fields | (a) hide when false, "Show hidden fields" reveals · (b) show greyed out | **(a)**: as Desk does; greyed fields still cost scrolling |
| TD5 | Bundle budget (349.6 / 350 KB now) | (a) raise to 380 KB · (b) keep 350 and trim elsewhere first | **(a)**: T1–T4 add an estimated 12–20 KB; 380 KB still loads in well under a second |
| TD6 | Command Center on iPad | (a) keep the embed and add the full-screen hint · (b) on touch, open the Studio full screen instead of embedding | **(a)**: the embed keeps undo and the open changeset across tabs; the hint covers the rest |

## 7. Risks
- **Desktop regressions.** Every rule that changes density sits behind `pointer: coarse` or a
  layout-mode class. T1's acceptance compares desktop screenshots before and after.
- **`depends_on` misreads.** The evaluator only hides fields whose expression it fully understands;
  anything else is shown. Tests cover each supported form.
- **Grid re-render cost.** New per-row props (row height, popover state) must keep the row
  memoization from commit `47ac1e8` intact. The typing-latency probe from that fix is re-run in T1
  and T4.
- **Old clients and schema v4.** The new keys are additive; a client without section support
  ignores them.

## 8. Order of work

T1 → T2 → T3 → T4. Each phase is independently deployable. After T1 and T2, iPad landscape is
comfortable and portrait is workable. T3 makes portrait, iPad mini and Split View first-class.
T4 is the biggest win for long records on any device.

## 9. Implementation notes

All four phases shipped together, with the recommendation taken on every decision: (a) on TD1 to TD6.

- **Code.** `layout-model.js` (modes, sizes, splitter clamp, device preferences), `depends-model.js`
  (a `depends_on` reader that returns "unknown" for anything it can't fully parse, so the field shows),
  `inspector-model.js` (sections, chips, field matching) and `Layout.jsx` (menus, text size,
  splitter, drawer), all with unit tests in `tests/tablet.test.js`. `meta.py` adds `section` and `tab`
  to each field from the DocType's Section and Tab Breaks; schema version 4 (additive).
- **One change from §4.2.** On a touch screen the grid toolbar uses **Columns ▾** in wide mode too:
  on an iPad Pro 13" landscape the inline controls wrapped the toolbar to two rows (91 px → 49 px).
- **Bundle.** 369.8 KB against the new 380 KB budget (TD5).
- **Checks.** `tests/studio-browser.mjs` adds iPad portrait (820×1180) and landscape (1180×820) with
  touch emulation: narrow and medium modes, the one-row top bar, the drawer, the Grid/Record switch,
  full-width Record view, sections fold, `depends_on` hide and reveal, chips, the stepper, record
  actions in **⋯**, a 420 px Inspector widened by the splitter, and Text size saved to the device.
  The desktop flows are unchanged and pass. The typing-latency probe from `47ac1e8` shows no long
  tasks while typing, including across the autosave.
