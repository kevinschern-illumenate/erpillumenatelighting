# Module 11: Catalog, products & publishing

**Audience:** catalog publisher, engineering, marketing & web. **Length:** 3 sessions of 75 minutes (1: product model, Catalog Studio and readiness; 2: spec sheets and publishing; 3: Product Finder, troubleshooting and exercises).
**Roles used:** ilL Catalog Publisher, ilL Engineering, ilL Applications Engineer, ilL Product Finder Manager, ilL Integration (service users only), System Manager.
**Training login on staging:** `training.lead` holds ilL Catalog Publisher, ilL Engineering and ilL Product Finder Manager, so every exercise here runs as that user unless it says otherwise.

## Purpose

Trainees can add or change products in Catalog Studio or add one with the New Product Wizard, maintain the six template types, generate spec sheets, publish to the two Webflow websites (ilLumenate Lighting and 206 Lighting), clear readiness issues and keep the Product Finder accurate. They can read a failed publish job or Catalog Studio run receipt and fix the cause.

> **Status:** Catalog Studio replaced the Catalog Builder in December 2026; `/catalog-builder` redirects to it. Webflow automatic pushes are off unless the site config `webflow_auto_push` is on. Gallery sync is waiting on a staging run. Publishing from the Webflow Product form is Live.

## Where to go

| What | Where | Who sees it |
|---|---|---|
| Catalog Studio (full screen) | `/catalog-studio` | ilL Catalog Publisher, System Manager |
| Catalog Studio (inside the Command Center) | `/command-center#catalog` (Restricted) | ilL Catalog Publisher, System Manager |
| Changesets (drafts and applied, with history) | `/app/ill-catalog-changeset` | Owner and those it is shared with; System Manager sees all |
| Workspace: Product Catalog, New Product Setup Guide, Publishing & Website | `/app/illumenate-lighting` | All desk users (cards filter by permission) |
| Run receipts ("Catalog Import Runs": Studio Dry runs and Applies, and older Catalog Builder runs) | `/app/ill-catalog-import` | ilL Catalog Publisher (read), System Manager (read, delete) |
| Templates (six types) | `/app/ill-fixture-template`, `/app/ill-tape-neon-template`, `/app/ill-led-sheet-template`, `/app/ill-extrusion-kit-template`, `/app/ill-driver-template`, `/app/ill-controller-template` | Everyone reads fixture templates; Catalog Publisher and Engineering author |
| Webflow products | `/app/ill-webflow-product` | ilL Catalog Publisher (read, write, create), System Manager |
| Product publications (approved, staged, live hashes per brand) | `/app/ill-product-publication` | Catalog Publisher, System Manager |
| Publish jobs | `/app/ill-publish-job` | ilL Catalog Publisher, ilL Integration, System Manager (read only) |
| Webflow approvals | `/app/ill-webflow-approval` | Catalog Publisher (read; decides from the product form), System Manager |
| Webflow automatic pushes (waiting rows) | `/app/ill-webflow-auto-push` | System Manager |
| Brands | `/app/ill-webflow-brand` | System Manager |
| Webflow categories | `/app/ill-webflow-category` | Catalog Publisher, System Manager |
| Product Finder questions | `/app/ill-finder-question` | ilL Product Finder Manager (edit); Catalog Publisher, Sales Review, Engineering (read) |
| Product Finder settings | `/app/ill-product-finder-settings` | ilL Product Finder Manager, System Manager |
| Product Finder Coverage report | `/app/query-report/Product Finder Coverage` | Finder Manager, Catalog Publisher |
| Catalog Configurability report (Preview repair / Apply repair) | `/app/query-report/Catalog Configurability` | Catalog Publisher, System Manager |
| New Product Wizard | `/app/new-product-wizard` | ilL Catalog Publisher, System Manager |
| Product Readiness (CMS preflight per product) | `/app/product-readiness` | Catalog Publisher, Engineering, Integration, System Manager |
| Design Readiness (records the System Designer cannot use yet) | `/app/design-readiness` | Catalog Publisher, Engineering, Applications Engineer, System Manager |
| Spec Submittal Readiness | `/app/submittal-readiness` | Catalog Publisher, Engineering, System Manager |
| Stable spec sheet link | `https://<site>/spec-sheets/<brand>_<template>.pdf` | Public |
| Portal product page preview | `/portal/products/<slug>` | Dealers and staff |

---

## Process map: a new product from idea to website

```mermaid
flowchart TD
  A[Pick the family on the workspace<br/>New Product Setup Guide card] --> B{Build route}
  B -->|Many records, or changes| C[Catalog Studio changeset<br/>/catalog-studio]
  B -->|One product, step by step| D[New Product Wizard<br/>/app/new-product-wizard]
  C --> E[Review & apply<br/>optional Dry run, rolls back]
  E -->|Problems| C
  E -->|Apply| F[Apply<br/>all or nothing]
  F --> G[Receipt: ilL-Catalog-Import Applied]
  D --> H[Webflow Product saved as an inactive draft]
  G --> I[Fill the template: images, specs,<br/>Part No. Configurator, Target Brand]
  H --> I
  I --> J[Engineering preflight on the template<br/>Design Readiness, Product Readiness]
  J --> K[Generate Spec<br/>n8n renders the PDF, stable link set]
  K --> L[Template Product Status: Active + Live<br/>links its Webflow Product]
  L --> M[Webflow Product: Is Active, Webflow Status Published]
  M --> N[Actions > Readiness and Publication<br/>Inspect Saved Revision]
  N --> O[Approve and Stage: STAGE job]
  O --> P[Publish Live: PUBLISH job]
  P --> Q[n8n W2 workflow writes the Webflow CMS item]
  Q --> R[Publication History: published since]
```

In words:

1. Open the workspace `/app/illumenate-lighting` and find the family's card under **New Product Setup Guide** (for a linear fixture, 27 numbered steps from **1. Series** to **27. Webflow Product**).
2. Build the records: in **Catalog Studio** (a recipe, a cloned family, or record by record), or one product through the **New Product Wizard**.
3. In Catalog Studio, **Review & apply**: optionally **Dry run**, then **Apply**. Read the receipt.
4. Finish the template on the desk: hero image, dimensions image, specifications, Part No. Configurator, one enabled Target Brand.
5. Run **Engineering preflight** on the template; clear what **Design Readiness** and **Product Readiness** list.
6. **Spec Sheet → Preview**, then **Generate**. n8n renders the PDF; it waits in **Spec Sheet (Pending Approval)** until you publish it (**Spec Sheet → Sync to Webflow** or **Publish Spec Sheet**); then the stable link `/spec-sheets/...` points at it.
7. Set the template's **Product Status** to **Active + Live**. A popup makes you create or link its Webflow Product.
8. On the Webflow Product, tick **Is Active**, set **Webflow Status** to **Published**, save.
9. **Actions → Readiness and Publication**, pick the brand, **Inspect Saved Revision**, then **Approve and Stage** and **Publish Live**. (Or use the one-click **Sync to Webflow**.)
10. Check the publish jobs reached **COMPLETE** and the **Publication History** section shows the brand as published.

---

## Role and permission matrix

| Screen or action | Catalog Publisher | Engineering | Applications Engineer | Product Finder Manager | Sales Review | System Manager |
|---|---|---|---|---|---|---|
| Catalog Studio, Command Center Catalog tab | Yes | No | No | No | No | Yes |
| Dry run / Apply a changeset | Yes (needs create or write permission on every record it changes) | No | No | No | No | Yes |
| Rename an existing record in Catalog Studio | No | No | No | No | No | Yes |
| Read run receipts | Yes | No | No | No | No | Yes (and delete) |
| Edit templates, specs, attributes | Yes | Yes | No | No | Read only (fixture templates are readable by all) | Yes |
| Engineering preflight (templates) | Yes | Yes | No | No | No | Yes |
| Spec Sheet menu: Preview, Generate, Publish / Sync to Webflow | Yes | Preview, Generate and Publish only (sync needs Catalog Publisher) | No | No | No | Yes |
| Webflow Product: edit, Duplicate as new product | Yes | No | No | No | No | Yes |
| Actions → Channel preflight, Portal product preview | Yes | Yes | No | No | No | Yes |
| Actions → Readiness and Publication (inspect) | Yes | No | No | No | No | Yes (ilL Integration also inspects) |
| Approve and Stage, Publish Live, Retire from Webflow | Yes | No | No | No | No | Yes |
| Sync to Webflow | Yes | No | No | No | No | Yes |
| Approve / Reject a Webflow approval | Yes (anyone who can edit the product) | No | No | No | No | Yes |
| Retry Current Revision on a failed publish job | Yes | No | No | No | No | Yes (ilL Integration too) |
| Portal Operations → Publication failures | No (use the Failed Publish Jobs card) | No | No | No | No | Yes (ilL Integration too) |
| New Product Wizard | Yes | No | No | No | No | Yes |
| Product Readiness page | Yes | Yes | No | No | No | Yes |
| Design Readiness page | Yes | Yes | Yes | No | No | Yes |
| Finder questions and settings | Read | Read | No | Edit | Read | Edit |
| Portal Operations → Product verification queue | No | No | No | No | Yes (and Order Approver) | Yes |
| Brands (`ilL-Webflow-Brand`) | No | No | No | No | No | Yes |

The capability behind Catalog Studio is `catalog` (ilL Catalog Publisher or System Manager; `portal/staff.py`). Everything else follows standard DocType permissions.

---

### Lesson 11.1: The product model in one picture

**Objective:** name the record that holds each kind of product fact, and say which status decides what dealers and the website see.

- **Templates** (six DocTypes: ilL-Fixture-Template, ilL-Tape-Neon-Template, ilL-LED-Sheet-Template, ilL-Extrusion-Kit-Template, ilL-Driver-Template, ilL-Controller-Template) hold the product family's rules: allowed options, pricing, the Part Number Builder, spec sheet data, photometrics.
- **Specs, attributes and maps** (ilL-Spec-*, ilL-Attribute-*, ilL-Rel-*) feed the configurators, spec sheets and submittals.
- **Items:** catalog items come from Catalog Studio; configured items are created by the configurators automatically.
- **Webflow Product** (`ilL-Webflow-Product`): the website listing. One template links to exactly one Webflow Product; the product targets one or more brands.
- **Product Publication** (`ilL-Product-Publication`): per product and brand, the current, approved, staged and live revision hashes.
- **Publish Job** (`ilL-Publish-Job`): one STAGE, PUBLISH or RETIRE request, claimed by the n8n worker.
- The **New Product Setup Guide** cards on the workspace list the steps for each family in order: Linear Fixture Setup, LED Tape / Neon Setup, LED Sheet Setup, Extrusion Kit Setup, Controller Setup, Accessory Setup. "Each numbered step uses records created in the steps above it."
- Staging today: 174 fixture templates (130 Draft, 27 Active + Live, 17 Active), 31 tape / neon templates, 137 Webflow Products (34 Published, 103 Webflow Draft).

**SS-11-01** · Workspace Product Catalog and New Product Setup Guide cards
**URL:** `/app/illumenate-lighting`

**SS-11-17** · Needs Attention number cards: Products Not Ready and Failed Publish Jobs
**URL:** `/app/illumenate-lighting` · **Role:** ilL Catalog Publisher · **State:** at least one failed publish job on staging
**Highlight:** the Products Not Ready and Failed Publish Jobs cards

**SS-11-18** · New Product Setup Guide: the Linear Fixture Setup card expanded, steps 1 to 27
**URL:** `/app/illumenate-lighting` (scroll to New Product Setup Guide) · **Role:** ilL Catalog Publisher
**Highlight:** the numbered links from 1. Series to 27. Webflow Product

**SS-11-19** · Publishing & Website section: Product Publication, Publication Jobs, Item Literature, Catalog Imports shortcuts and the Catalog Publishing, Webflow Integration, Product Finder cards
**URL:** `/app/illumenate-lighting` (scroll to Publishing & Website) · **Role:** ilL Catalog Publisher
**Highlight:** the four shortcuts; the Webflow Integration card

#### Template status lifecycle (Product Status on every template)

| Product Status | What it means (form help text) | Dealers and staff | Website |
|---|---|---|---|
| Draft | Not offered | Hidden | A published page is hidden |
| Internal Only | "Offered to staff only, hidden from dealers and the website." New templates start here | Staff only | A page that was published stays up, marked discontinued |
| Active | "Offered to dealers and staff in ERPNext and the portal, not listed on the website" | Offered | A published page is hidden |
| Active + Live | "Offered the same way and listed on the website through its Webflow Product, which must be linked first" | Offered | Listed |
| Discontinued | Not offered | Hidden | A published page stays up, marked discontinued |
| Archived | Not offered | Hidden | The page is hidden; only the product's Webflow Status = Archived archives it in Webflow (through an approval) |

- Moving to **Active + Live** without a linked Webflow Product opens the popup **This template needs a Webflow Product** with **Create new** (name, slug, type and brand prefilled) or **Link existing**. Cancel puts the status back.
- **Is Active** is "Set from Product Status". Don't tick it by hand.
- Saving a template saves its linked Webflow Product, so a status change reaches the product without opening it.

#### Webflow Status lifecycle (on the Webflow Product)

| Webflow Status | What Webflow shows | How you get there | Needs approval? |
|---|---|---|---|
| Webflow Draft (default) | Page hidden. A sync stages, then publishes with Hidden From Public on | New products start here | No |
| Published | Page shown | Set by a Catalog Publisher | Only when coming back from Archived |
| Discontinued | Page stays up, marked discontinued | Set by hand, or **Is Discontinued** is set automatically from the template | Only when coming back from Archived |
| Archived | Page taken down (unpublished and archived, never deleted) | Set by hand | Yes, if the page was ever published |

**Is Discontinued** is "set automatically on save: on when the Webflow Status is Discontinued, or when the template is Discontinued or Internal Only and the product has been published. Never edited by hand."

**SS-11-02** · A linear fixture template form with its buttons
**Highlight:** Duplicate as new product; Generate Spec; Readiness and Publication

**SS-11-20** · Template Actions menu opened
**URL:** `/app/ill-fixture-template/ILL-SH01-SW` · **Role:** ilL Catalog Publisher · **State:** saved template with a linked Webflow Product
**Highlight:** Apply Spec Calculations, Engineering preflight, Duplicate as new product, Unlink Webflow Product

**SS-11-21** · Template Product Data tab: Spec Data, Specifications & Certifications, Configurator sections
**URL:** `/app/ill-fixture-template/ILL-SH01-SW` (Product Data tab) · **Role:** ilL Catalog Publisher
**Highlight:** Hero Image, Dimensions Image, Spec Sheet Public URL; the Part No. Configurator table

**SS-11-22** · (pair) Setting Product Status to Active + Live on a template with no Webflow Product: the "This template needs a Webflow Product" popup (-a), then the status back after Cancel (-b)
**URL:** `/app/ill-fixture-template/<name>` · **Role:** ilL Catalog Publisher · **State:** a saved TRAINING DEMO Draft template with one enabled Target Brand and no Webflow Product. Cancel; don't save
**Highlight:** Create new / Link existing; Product Name, Slug fields

**SS-11-23** · Webflow Product form, lower sections: Marketing Content, Attribute Links, Compatibility, Brands & Sync, Publication History
**URL:** `/app/ill-webflow-product/ill-sh01-sw` (scroll down) · **Role:** ilL Catalog Publisher
**Highlight:** Target Brands table; Sync Targets table (Sync Status per brand); the Publication History section

#### Field reference: template Identity section (ilL-Fixture-Template)

| Field (as shown) | What it means | Who fills it | Required | Where it flows next |
|---|---|---|---|---|
| Template Code | Record name, e.g. ILL-SH01-SW | Catalog Studio or publisher | Yes | Spec sheet link, Webflow Product link |
| Template Name | e.g. "St. Helens [SF] Static White" | Publisher | Yes | Spec sheet title (if no Display Name) |
| Product Status | Draft, Active, Active + Live, Internal Only, Discontinued, Archived | Publisher | No (defaults) | Portal offering, Webflow effective status |
| Is Active | Set from Product Status | Automatic | No | Configurator lists |
| Product Category | Webflow taxonomy, e.g. linear-fixtures | Publisher | Needed for spec sheet | Webflow category |
| Series | e.g. St. Helens | Builder | No | Filtering |
| Sublabel | Product application, e.g. Surface; "shows on spec sheet under product name" | Publisher | Needed for spec sheet | Spec sheet, Webflow |
| Target Brand | "The one brand this template is listed under. At most one row can be enabled" | Publisher | One enabled row needed to link a Webflow Product or generate a spec sheet | Spec sheet link, publication |
| Base Price (MSRP), Price per Foot (MSRP), Pricing Length Basis | List pricing (L_tape_cut or L_mfg) | Publisher | No | Configurator pricing |
| Webflow Product | The linked listing | Set by the go-live popup; change only through Actions → Unlink Webflow Product | No | Publishing |
| Spec Sheet, Spec Submittal Template | Current PDF and submittal template | Generate Spec; engineering | No | Stable link, submittals |

#### Field reference: Webflow Product (ilL-Webflow-Product), confirmed on staging

| Field (as shown) | What it means | Who fills it | Required | Where it flows next |
|---|---|---|---|---|
| Product Name | Display name | Publisher | Yes | Webflow item name |
| Webflow Status | Webflow Draft, Published, Discontinued, Archived | Publisher | No (Webflow Draft) | Effective status sent to Webflow |
| Is Discontinued | Automatic | System | No | Webflow "discontinued" flag |
| Product Slug | Lowercase web address; also the record name | Publisher (auto from name) | Yes | `/products/<slug>` on the brand site |
| Product Type | Fixture Template, Driver, Controller, Extrusion Kit, LED Tape, COB Tape, LED Neon, Component, Accessory, LED Sheet | Publisher | Yes | Which Source Reference link shows |
| Product Category | Set from the template's category | Automatic | No | Webflow category |
| Is Active | Must be ticked to stage or publish | Publisher | No | Readiness ("the product is not active") |
| Source Reference (Fixture Template, Tape / Neon Template, ...) | The template or single spec this page describes | Go-live popup or wizard | One for its type | Projection of specs and images |
| Is Configurable, Kit Components | Configurator on the page | Calculated | No | Webflow configurator embed |
| Spec Data, Documents | Specification rows; literature (Spec Sheet row copied from the template) | Calculated / publisher | No | Webflow |
| Web Badge | New, On Sale, Quick Ship | Marketing | No | Webflow badge |
| SEO Description, Features, Featured Image, Dimensions Image (Light), Series Family Image, Gallery Images | Marketing content | Marketing | No (readiness flags missing alt text and images) | Webflow |
| Attribute Links, Certifications, Compatible Products | Filters and cross-links | Calculated / publisher | No | Webflow filters |
| Target Brands | Brand + Enabled per row | Publisher | At least one enabled to publish | One publish job per brand |
| Sync Targets | Per brand: Sync Status (Never Synced, Pending, Synced, Error), Webflow Item ID, Last Synced At, Sync Error Message | Automatic | No | Health check |

---

### Lesson 11.2: Adding and changing products in Catalog Studio

**Objective:** create new catalog records and change existing ones in one saved changeset, review every change, and apply it in one all-or-nothing step.

Catalog Studio replaced the Catalog Builder in December 2026 (Catalog Studio PDR, phase 4). `/catalog-builder` now opens the Studio.

#### Screen tour: `/catalog-studio`

| Region | What is there |
|---|---|
| Header | **Catalog Studio**, the changeset title (click to rename), a status chip (Draft, Applying, Applied, Reverted), "Saved hh:mm", **Share**, the **Search any record…** box, **Changesets**, **Recipes**, **Tools ▾**, Undo, Redo, **Review & apply** |
| Tools menu | **Generate … rows…**, **Find & replace…**, **Set field where…**, **Match files to records…**, **Product images…**, **Export / import a file…**, and **Text size** (four sizes, remembered on this device) |
| Left panel | **In this changeset** (DocTypes with changes), **Find a DocType**, then every catalog DocType by group (Specs, Templates, Attributes, Relationships, Items…) with live record counts and a **+** to add a new record |
| Grid | The records you opened, one row each. Changed cells are shaded, new rows are marked **+**, deactivated rows are struck through, renamed rows show **↦**. Paste blocks from Excel or Google Sheets; rows past the end become new records |
| Inspector (right) | Every field of the selected record, in the same sections and tabs as the Desk form (click a heading to fold it; **Sections ▾** jumps to one), with **Find a field**, the chips **All · Filled · Changed · Required · Problems**, **‹ ›** to step to the previous or next record (Ctrl/Cmd+↑/↓), and **Was:** and **Revert** under each changed field. Fields the Desk hides for this record (Depends On) are hidden too: tick **Show hidden fields** to see them; **Reload from ERPNext**, **Deactivate**, **Revert all changes**, **Remove from changeset**; **Links to** and **Used by** (**Find what uses this record**); **Open family** and **Clone family…** on templates and website products; **Rename…** for System Managers |
| Changes bar (bottom) | "N modified · N new · N deactivated" (and renamed, bulk changes), plus the check state, e.g. "No problems · checked hh:mm" |

Steps:

1. Open `/catalog-studio`, the Command Center **Catalog** tab, or **Edit in Catalog Studio** on a catalog record's form (or ticked rows in its list, under Actions).
2. Start the work:
   - **Change existing records:** search for them or pick a DocType on the left, open them, and edit in the grid or the inspector.
   - **A new product:** **Recipes** → pick a starter or example, enter the new code, series and product name, preview, then add the records.
   - **A recipe with a form** (listed with a step count): fill in its inputs (some are filled from the site, such as the CCTs a family already offers), **Preview** to see what it creates, changes and deactivates, then **Add to the changeset**. These recipes can also open existing records and change them, apply standard sets and copy tables. Records that already exist are left as they are, and the preview says so.
   - **The built-in library** groups them by job:
     - **New products:** New profile family (complete), LED packages for an existing profile (the most common job: one template per package with its tape offerings, options copied from a similar template, and the driver, endcap and mounting sets), Extrusion kit for an existing fixture profile, Static white tape family, Static white neon family.
     - **Extend a family:** Add a CCT, Add an output level (tape and neon: the specs, offerings and leader cables are copied with the codes following, 27K → 30K), Add a finish, Add a profile to a series, Add a package to a profile.
     - **Website:** Webflow Products for fixture templates (Draft products for the templates that have none; nothing is published).
     - **Maintenance:** Retire a family (Discontinued, and its rows deactivated), Swap a driver, Turn Items on or off by filter.
     - The fixed starters (one product copied as it is) are still listed; their description names the recipe that asks for your own options instead.
   - **A copy of a family:** select a template or website product → **Clone family…**, set the rename rules, and choose copy or link for each record.
   - **One new record:** **+** next to its DocType. A spec needs no template.
3. Fill in the records. Use **Generate rows** for variant grids, **Find & replace** to rename new records (links follow them) and **Set field where…** to change one field on every record that matches a filter. Problems show on their cells as you type.
4. Nothing to save: every edit is saved to the changeset on the server. Close the tab and open it again from **Changesets**, on any computer.
5. **Review & apply** lists every change, old → new. **Dry run** saves everything and rolls it back. **Apply** checks everything again and saves all changes together, or none. Changesets over 150 changes run in the background with a progress bar.
6. Read the results: created, updated, deactivated and renamed records, and the receipt. **Next steps** links each template to Generate Spec and Readiness and Publication, and each product to its portal preview, and lists the after-steps of each recipe you used ("Generate Spec for each template", "Update the driver-list sets") as a checklist. For the templates the changeset touched, **Refresh compatible power supplies and specs** runs Apply Calculations on each (up to 50), and **Rebuild part number builder** fills the empty sections of each fixture template's Part Number Builder; each says which templates it could not do and why.
7. Publish separately (Lesson 11.5).

- **Share** gives another publisher view or edit access to the changeset, and can assign it to them. Comments sit in the same dialog. A banner says when another open changeset edits the same records.
- Records are never deleted: **Deactivate** sets Disabled or Is Active, or the record's status field.
- **Child tables** (Allowed Options, Feed Lengths, Specifications…) in the Inspector work like the grid: click a cell, paste a block from Excel (extra lines add rows), Shift+click or Shift+↓ selects a block, Ctrl/Cmd+D fills down, Delete clears. Each row's **⋯** inserts a row above or below, duplicates, moves or removes it; **Add rows** adds several at once. **Copy from…** copies the table from another record (in the changeset, or by name from ERPNext), replacing the rows or adding the ones missing. **Pick … rows…** searches the linked DocType with filters (several values separated by commas) and adds one row per ticked record; rows already in the table are skipped.
- **Long child tables** (Allowed Tape Offerings, Specifications…):
  - **Tick** rows in the first column (Shift+click ticks a run, the top box ticks every row shown), then **Remove**, **Duplicate**, **Move to top / bottom** or **Set a column…** (one value on every ticked row). Calculated rows can't be ticked.
  - **Filter rows** appears from 8 rows: every word must match; new empty rows stay in view.
  - **Resize a column** by dragging the line at the right of its heading (a finger works on the iPad), or focus it and press ← →; double-click resets it. Widths are kept per table on this device; **Reset column widths** clears them.
  - **Tap a row number** (or **⋯ → Open row**) to see that row with every field at full width; **‹ ›** go to the previous and next row. This is the easy way to edit a wide table on an iPad.
  - **⤢ Full screen** shows the whole table over the Studio; **Exit full screen** or Esc goes back. The heading row and the row numbers stay in view while you scroll.
- **Standard sets** are named lists of rows: a driver list, an endcap pattern, a mounting set, certifications, feed lengths or allowed options. **Apply a set…** (on a record, or **Rows ▾ → Apply a set to n rows…** for ticked templates) adds the set's rows to each record and skips rows it already has. In a set, `{family}` stands for the family code in the template's name (BN01 in ILL-BN01-DW), so one endcap pattern fits every family. **Save rows as a set…** saves a record's table, or the relationship records bound to it, as a set to share. The first sets were seeded from production and are named "Driver list 1: …", "Endcap pattern 1: …": a System Manager renames them to say what they are.
- **Drift from a set:** an open template shows, under its actions, the set closest to it for each kind of rows: "Rel-Driver-Eligibility records: matches Universal Dimming 24V", or "2 missing, 1 extra against …". **Show** lists the rows (+ missing, − extra); **Bring in line** adds the missing rows and deactivates the extra records (or drops extra table rows). To bring a whole series in line, tick its templates, **Rows ▾ → Apply a set…** and tick **Bring in line**. Review and apply as usual.
- **Rows ▾** in the grid toolbar: **Duplicate** the selected or ticked rows as new records (Ctrl/Cmd+Shift+D; a name field gets "-COPY"), add 5 or 10 new rows, **Edit {table} across rows…** (one sheet with every row of that table from the ticked records, with the record in the first column) and **Copy {table} from one row to the others…** (tick two or more rows first).
- **Sort and group:** the **↕** at the right of a column heading sorts by it (click again for Z→A, a third time to clear); numbers sort as numbers, RA03 comes before RA10, and empty cells go last. **Group by** (in **Columns ▾** on a narrow screen) puts a heading over each value, for example endcap maps grouped by template. A row whose sorted value you are typing stays where it is until you sort again.
- **Compare 2 to 6 rows:** tick them, then **Rows ▾ → Compare n rows…**. Fields that differ are shaded and **Show only differences** is on; tables are compared row by row, ignoring row numbers. To **make the others like one**, choose it as the source (the round button over its column), tick the fields or tables to copy and **Copy n fields to m records**. These are ordinary edits: review them, and Ctrl+Z undoes them.
- **Open related…** (**Rows ▾**, for the ticked rows or every row shown) lists the records that link to them (from ERPNext: other records, child-table rows and relationship records) and the records they link to, by DocType, each with **Open**. For example the driver eligibility of four templates, or the Items of a set of specs.
- **Retire family…** (Inspector, on a template or Webflow Product) lists what retiring takes with it: the template (Product Status → Discontinued), its driver, endcap and mounting rows and its Webflow Product (deactivated; untick a group to leave it), and, if you tick it, the enabled Items whose code contains the family code. **Still in use** lists the open quotations, sales orders and configured fixtures that use them; they are not changed. A System Manager can also rename the templates to `zzz_…`. Review and apply as usual; Revert undoes it.
- **Rows ▾ → Change status of n rows…** sets Product Status, Webflow Status or Active on the ticked rows. Rows that can't move are left out and the dialog says why: **Active + Live** needs a linked Webflow Product, and archiving a product (or bringing one back from Archived) goes through the approval on the product form.
- **Tools ▾ → Match files to records…** fills image and document fields from a pile of files. Open the templates, Items or Webflow Products first, then **Choose files**, **Choose a folder** or a ZIP. Each file is matched by its name: `RA01_LIT.png` becomes the hero image of every RA01 template, `Spec Dims_ILL-RA01.png` the dimensions image, `ILL-RA01-SW_Spec Sheet.pdf` the spec sheet, `CH-RA01-BK.jpg` the Item's image, `ra01-surface.webp` the product's featured image. The list shows what goes where, what matched no record and what was left out (a field that already has a file, unless you tick **Replace files already set**; a PDF for an image field). Change the rules under **Rules** (one per line, `pattern → DocType.field`; `{family}`, `{name}` or any `{field}`, and `*` for any text); they are kept in this browser. Each file is uploaded once and is made public when you apply.
- **⌕ next to a file field** uses a file already on the site: type part of its name and pick it. The record points at the same file; nothing is copied.
- **⤢ next to a text field** (Inspector) opens it in a larger editor with a character count and **Copy from** another record of the same type.
- **Rows ▾ → Fill a column from a pattern…** writes a column from each row's own fields, for example product names from `{series.series_name} {sublabel}` or codes from `CH-{default_profile_family}-BK`. `{family}` is the family code, `{name}` the record's name, and a dotted name follows a link. The preview shows the first rows; a row where a named field is empty is left out.
- **Checks as you type** also cover the rules that failed most builds: an Item variant needs its template's attributes and unit of measure and must not repeat another variant; a tape or neon template may only list tape specs of its category. A new kit without a Hero Image, or a website product without a Sublabel, gets a warning. In the review, records skipped because another one failed are listed once under it ("KIT-BN03 failed, so 39 records that depend on it were skipped"): fix that one first.
- **Sibling hints:** when a template's table (Allowed Options, Feed Lengths…) is empty but most templates of the same profile family have rows, the Inspector says so and offers **Copy from ILL-RA01-SW (n rows)**.
- **Recipes** are grouped by job (New products, Extend a family, Website, Components, Maintenance), most used first; a recipe shows its version and when it was last used. **Save family as a recipe…** (Inspector, on a template or Webflow Product) saves the records of that family named with its code (the template, specs, Items and maps; shared drivers and attributes stay links) as a recipe that asks for a new code and series. A changeset records which recipes and sets it was made with, how many bulk edits and how many cells were typed, and nothing else; applying it marks those recipes used.
- **Commands (Ctrl/Cmd+K)** finds any action, recipe, set, DocType or open record by typing part of its name; Enter runs it. **?** (when not typing in a field) lists the keyboard shortcuts. Tools ▾ has both, and a touch screen has a **⌘** button.
- **Pinned and recent:** the Explorer keeps the DocTypes you opened last under **Pinned and recent**; the ☆ on a DocType pins it there.
- **Views ▾** over the grid: **Save view** keeps, for this DocType and this browser, the columns shown (narrow them first with **Find a column** or **Only columns with data**), the frozen column, the sort, the grouping and the row filter. Pick a view to bring it back; **×** deletes it; **Show every column again** clears it. **Frozen column** picks the column that stays at the left while you scroll, for example Template Name instead of the code.
- **`=` in a cell:** type a pattern such as `={series} {sublabel}` in a cell and press Enter: the pattern fill opens for that column, for the ticked rows (or the selected rows, or every row shown), with a preview. The cell keeps its old value until you apply. Text with no `{field}` in it is an ordinary value.
- **Tools ▾ → Set a field across DocTypes…** sets one field the open DocTypes share, like Is Active, on all their open records at once; untick a DocType to leave it out. The dialog counts the records that change and those already set.
- **Lists in a cell:** a field that holds a JSON list, like a configurator option's Allowed Values or a specification's attribute options, has a **☰** button that edits it as rows (value, label, code, is default, and any other key it has, or **Add key**). Empty rows are left out and the list is written back as JSON.
- **Tables in the grid** show their row count; hover it to see the first rows, click it to edit them in the Inspector. Image fields show a small picture in the grid.
- **Calculated rows** (specifications filled from the linked records, compatible power supplies) are grey and can't be edited: the template rebuilds them when it is saved. Add a row of your own to override a calculated one.
- **Revert…** on an applied changeset builds a new draft that undoes it. Review and apply it like any other changeset. It restores ERPNext records only: attached images stay.
- If someone changed a record in the Desk after you opened it, the review shows a conflict on that field: **Keep mine** or **Use ERPNext's value**. Changes to other fields merge.
- **Export / import a file…** downloads the changeset as YAML, or imports a Studio file or an old Catalog Builder catalog as a new changeset. **Import my browser drafts** brings drafts from the old builder over once.

#### Using Studio on an iPad

The Studio fits itself to the width of the window (tablet PDR, December 2026):

| Width | Layout |
|---|---|
| 1280 px and wider (desktop, iPad Pro 13" landscape) | DocTypes, grid and Inspector side by side. **«** hides the DocTypes panel |
| 900 to 1279 px (iPad landscape) | DocTypes fold to a **☰** rail; the grid and Inspector share the screen. Drag the handle between them (or double-tap it to reset) to give the Inspector more room |
| Under 900 px (iPad portrait, iPad mini, Split View) | One pane at a time: the **Grid / Record** switch in the header changes between them. Tap a row number to open its record; **‹ Grid** goes back. **Review (n)** and **⋯** (Changesets, Recipes, Share, tools, Undo, Redo, Text size) stay in the header |

- On a touch screen the text starts at 15 px and every button, checkbox and row is finger-sized. **⋯ → Text size** (or **Tools ▾** on a wide screen) picks one of four sizes for this device.
- **⌕** opens the record search. The coloured dot by the title is the save state; tap it for the full text.
- Tap a shaded or flagged cell to see its messages, **Was: … Revert**, and **Show in the record ›**.
- **Columns ▾** in the grid toolbar holds **Find a column** and **Only columns with data**.
- In the Command Center the Catalog tab says **open it full screen ↗**: on an iPad that gives the Studio the whole screen, and the changeset follows you.
- With the on-screen keyboard up, the changes bar hides and the field you are typing in stays in view.

#### Changeset statuses (`ilL-Catalog-Changeset`)

| Status | Meaning | What you do next |
|---|---|---|
| Draft | Being edited; nothing has changed in ERPNext | Review & apply |
| Applying | Running in the background; locked against edits | Wait for the progress bar |
| Applied | Every change was saved; read only | Inspect, test, publish; **Revert…** if needed |
| Reverted | A later changeset undid it | — |

A failed Apply leaves the changeset a Draft: fix the rows named in the results and apply again.

#### Run receipt statuses (`ilL-Catalog-Import`)

Each Dry run and Apply writes a receipt linked to its changeset. Older receipts from the Catalog Builder have Mode Check or Import.

| Status | Mode | What happened | What you do next |
|---|---|---|---|
| Passed | Dry Run | Every change saved cleanly; rolled back | Apply |
| Failed | Dry Run | At least one record errored, was skipped or conflicts (shown per row) | Fix the rows named in the results; run again |
| Applied | Apply | All changes committed | Inspect, test, publish |
| Rolled Back | Apply | A change failed during the real save; nothing was kept | Fix and apply again |
| Refused | Dry Run or Apply | Stopped before saving: the changeset changed, is empty, was already applied, or another Apply holds the lock | Read Error Detail |
| Error | Dry Run or Apply | Unexpected server error | Check the Error Log; tell the admin |

#### Field reference: run receipt

| Field | Meaning |
|---|---|
| Mode | Dry Run or Apply (Check or Import on Catalog Builder receipts) |
| Status | See the table above |
| User | Who ran it |
| Changeset | The changeset it ran |
| Catalog Name | The changeset title |
| Catalog Hash | Fingerprint of the operations that ran |
| Records, Created, Updated, Deactivated, Errors, Skipped, Warnings | Counts |
| Duration (ms) | Server time |
| Submitted Catalog, Results, Before Images, Error Detail | The operations sent, per-record results, the values before Apply (used by Revert), error text |

**SS-11-03** · Catalog Studio with an existing template open and one field changed
**URL:** `/catalog-studio` · **Role:** ilL Catalog Publisher
**Highlight:** the shaded cell; "Was:" and Revert in the inspector; the changes bar

**SS-11-04** · Review & apply with a Dry run result (passed)

**SS-11-05** · Apply result with Next steps and the receipt link

**SS-11-06** · Catalog tab inside the Command Center

**SS-11-07** · Changesets dialog: yours and shared with you, with status

**SS-11-24** · Recipes dialog: a starter, the new code and the preview
**URL:** `/catalog-studio` → Recipes · **Role:** ilL Catalog Publisher · **State:** close without adding

**SS-11-25** · Clone family… with rename rules and the copy / link plan
**URL:** `/catalog-studio`, a template selected → Clone family… · **Role:** ilL Catalog Publisher · **State:** close without cloning

**SS-11-26** · Set field where… with three matching records previewed
**URL:** `/catalog-studio` → Tools → Set field where… · **Role:** ilL Catalog Publisher · **State:** close without adding

**SS-11-27** · A problem on a cell as you type (a required field blanked)
**URL:** `/catalog-studio` · **Role:** ilL Catalog Publisher

**SS-11-28** · A conflict in the review: Keep mine / Use ERPNext's value
**URL:** `/catalog-studio` · **Role:** ilL Catalog Publisher · **State:** a ZZTEST- record changed in the Desk after it was opened; Dry run only

**SS-11-29** · Run receipt list with Mode and Status columns
**URL:** `/app/ill-catalog-import` · **Role:** ilL Catalog Publisher
**Highlight:** Dry Run / Failed followed by Dry Run / Passed and Apply / Applied

**SS-11-30** · A Failed Dry Run receipt: Results JSON with an "error" row
**URL:** `/app/ill-catalog-import/<receipt>` · **Role:** ilL Catalog Publisher

**SS-11-31** · Revert… dialog on an applied changeset
**URL:** `/catalog-studio` → Changesets → an applied ZZTEST- changeset · **Role:** ilL Catalog Publisher · **State:** cancel at the dialog

**SS-11-32** · Share and discuss dialog with a comment
**URL:** `/catalog-studio` → Share · **Role:** ilL Catalog Publisher

**DATA-11-02** · The latest Studio runs, for the worked example
**API:** `GET /api/resource/ilL-Catalog-Import?fields=["name","mode","status","user","changeset","series_name","record_count","created_count","updated_count","error_count","duration_ms","creation"]&order_by=creation desc&limit_page_length=10`
**Use:** Worked example A

---

### Lesson 11.3: New Product Wizard and the readiness pages

**Objective:** start one product without Catalog Studio, and use the readiness pages to find what blocks configuring, spec sheets and publishing.

#### New Product Wizard (`/app/new-product-wizard`)

The wizard only uses existing records and APIs. It creates a **Webflow Product** draft; it does not hand off to Catalog Studio (build the template there first, or link an existing template).

| Step | What you do | Notes and messages |
|---|---|---|
| 1. Family | Product family: Fixture Template, LED Tape, COB Tape, LED Neon, LED Sheet, Extrusion Kit, Driver, Controller, Component, Accessory | "Choose a family." if blank |
| 2. Start | Start from: A blank product, or A copy of an existing product (slug); tick Reuse images and documents | "Choose the product to copy." |
| 3. Identity | Product name, Slug (auto from the name); for blank: Short description, Sublabel | "Enter a product name and slug." |
| 4. Source template | Existing template code with **Engineering preflight**, or **Create a new template**; for a copy, a new template code. **Create draft** saves the product | "Template {0} already belongs to {1}. Copy it instead, or leave this blank." Component and Accessory have no template |
| 5. Media | **Open the product gallery**, **Set the main image on the template** | The hero image is what dealers and Webflow show first |
| 6. Documents | **Add product documents**, **Attach the template spec sheet** | |
| 7. Readiness | CMS channel preflight of the draft | "No issues found." or a list of record / field: message |
| 8. Finish | Brand to publish to, **Inspect publication**, **Request staging** (only when ready), **Open product** | "{0} is saved as an inactive draft. Activate it on the product form when it is ready, then request staging." |

**SS-11-03a** · New Product Wizard, family chosen
**URL:** `/app/new-product-wizard` · **Role:** ilL Catalog Publisher

**SS-11-33** · Wizard step 2 Start: "A copy of an existing product" with the slug list
**URL:** `/app/new-product-wizard` · **Role:** ilL Catalog Publisher · **State:** family Extrusion Kit chosen
**Highlight:** Start from; Existing product to copy (slug); Reuse images and documents

**SS-11-34** · Wizard step 4 Source template with an Engineering preflight result
**URL:** `/app/new-product-wizard` · **Role:** ilL Catalog Publisher · **State:** blank Fixture Template, template code typed, Engineering preflight pressed. Don't press Create draft unless the lead approves a TRAINING DEMO draft
**Highlight:** the issue list; Create a new template link

**SS-11-35** · Wizard step 8 Finish with Inspect publication result
**URL:** `/app/new-product-wizard` · **Role:** ilL Catalog Publisher · **State:** needs a TRAINING DEMO draft product from step 4 (creates a record; lead decides). Don't press Request staging
**Highlight:** the inactive-draft sentence; Inspect publication; Request staging hidden until ready

#### Product Readiness (`/app/product-readiness`)

- Filters: **Family**, **Brand**, **Only incomplete**; **Refresh**; **Load more** pages.
- Columns: Product, Identity, Source, Specs, Images, Alt text, Docs, Spec sheet, Publication, Webflow sync, then a **Preflight** button. "Select a status to open the record and field that needs attention; Preflight runs the full CMS check."
- Each cell shows a status chip (**OK**, **Check**, **Fix**, **N/A**) and one line of detail, for example "Fix · Add the main product image", "Check · 1 gallery image(s) without alt text", "Check · Not requested" under Publication, "Check · Pending" under Webflow sync.
- Status line: "{0} products shown, {1} ready." (staging with Only incomplete on: "50 products shown, 0 ready.") The header has a **New product wizard** button.
- The workspace card **Products Not Ready** (31 on staging) counts the same products.

#### Design Readiness (`/app/design-readiness`)

- "Catalog records the System Designer cannot use yet. Open a record and fill the listed fields; Volume shows how many recent schedule lines use it, so start with the highest."
- Filters: **Product type**, **Only incomplete**; **Refresh**. Columns: Type, Record, Status, Fields to fill, Notes, Volume. Volume counts schedule lines from the last 180 days.
- Staging: "4 of 354 records are incomplete", led by driver PS-UNIV-24V-30W-IP66 (Volume 34, field `max_input_a_at_v`).

#### Catalog Configurability report

- Why each catalog product does or does not open its configurator on the portal. Filters: Product Type, "Only products that cannot be configured" (on by default), "Include inactive products".
- **Preview repair** shows what it would change; **Apply repair** links each product to the active template that points at it and marks it configurable. Saving regenerates configurator options and marks synced products as pending Webflow sync.

**SS-11-03b** · Product Readiness with "Only incomplete" on
**URL:** `/app/product-readiness`

**SS-11-03c** · Design Readiness showing fields to fill and volume
**URL:** `/app/design-readiness`

**SS-11-36** · Product Readiness: one status cell opened to its record and field
**URL:** `/app/product-readiness` · **Role:** ilL Catalog Publisher · **State:** a product with a red Fix chip under Images (e.g. Acc Test)
**Highlight:** the column statuses; the Preflight button

**SS-11-37** · Catalog Configurability report with Preview repair result
**URL:** `/app/query-report/Catalog Configurability` · **Role:** ilL Catalog Publisher · **State:** Preview repair only (dry run); never Apply repair for a capture
**Highlight:** "Repair preview" box: Would change / Needs a manual decision

**SS-11-38** · Template Engineering preflight dialog with affected products
**URL:** `/app/ill-fixture-template/ILL-SH01-SW` → Actions → Engineering preflight · **Role:** ilL Engineering
**Highlight:** "Saved master checks pass..." or the issue list; the product links; Scan next product page

---

### Lesson 11.4: Spec sheets and pricing

**Objective:** generate a spec sheet, find its stable link, and know what must be filled first.

- The **Spec Sheet** menu on any of the six templates (yellow when the template has a linked Webflow Product, light blue when not) holds the steps in order:
  1. **Apply Spec Calculations**: recalculates specifications, configurator, component and badge images, and saves the Webflow Product.
  2. **Preview**: the spec sheet page filled with the saved data, in a dialog. No n8n run, nothing saved. A yellow box above page 1 says how it differs from the real PDF; gray bars mark the page breaks. A red box lists anything Generate would refuse, and **Generate** stays greyed out until it is filled in.
  3. **Generate**: a background job posts the template to the n8n spec renderer. The PDF is attached to **Spec Sheet (Pending Approval)** and opens in a dialog for you to check the layout. The stable link, the portal and the configurators keep the current sheet until it is published. A template that is not ready gets "Fill these in before generating the spec sheet:" with a **Preview** button, and no job runs.
  4. **Sync to Webflow** (with a Webflow Product) or **Publish Spec Sheet** (without one): publishes the waiting sheet (it becomes the **Spec Sheet**, older spec files are unattached, the stable link points at it), then syncs the Webflow Product. With nothing waiting, Sync to Webflow only syncs; if the template was saved after its sheet was made, it offers **Generate first** or **Sync anyway**.
- The template must be saved first ("Save the template first."). A template with a sheet waiting shows "A new spec sheet is waiting for approval" at the top of the form.
- **Spec sheet regeneration** in bulk publishes each new sheet at once.
- **Must be filled before generating** ("Fill these in before generating the spec sheet:"): Target Brand (one enabled row); Display Name or Template Name; Sublabel; Hero Image; Dimensions Image; Specifications (at least one row with a value); Product Category (or Webflow Category); Part No. Configurator (at least one step, each step complete); for fixtures a Default Profile Spec with dimensions and Operating Temperature Min and Max; for kits Kit Components.
- **Stable link:** `https://<site>/spec-sheets/<brand>_<template>.pdf`, for example `/spec-sheets/illumenate-lighting_kit-ra01.pdf`. It is a redirect (302, not cached) to the file in the template's Spec Sheet field, so the link never changes. `/spec-sheets/kit-ra01.pdf` (no brand) works too. A wrong brand part gives 404.
- **Other template actions:** **Populate Part Number Builder** (fixture templates). **Export Spec Sheet CSV** is on the Webflow Product's Actions menu (fixture templates and tape / neon).
- Photometry and colorimetry specs are copied onto the template for spec sheets and submittals.
- **Prices:** MSRP is the Standard Selling Item Price (Catalog Publisher can edit Item Price). The template also carries Base Price (MSRP) and Price per Foot (MSRP). Tiers are customer-group pricing rules (Module 03).

**SS-11-08** · Generate Spec in progress and the attached PDF

**SS-11-09** · Stable spec sheet URL opened in a browser

**SS-11-39** · (pair) The two button styles: Generate Spec on a template with no Webflow Product (-a) and Generate Spec & Sync to Webflow on one with a product (-b)
**URL:** `/app/ill-fixture-template/<draft template>` and `/app/ill-fixture-template/ILL-SH01-SW` · **Role:** ilL Catalog Publisher
**Highlight:** the button label and colour

**SS-11-40** · "Fill these in before generating the spec sheet:" message
**URL:** `/app/ill-fixture-template/<draft template with no hero image>` → Generate Spec · **Role:** ilL Catalog Publisher · **State:** a TRAINING DEMO or Draft template missing Hero Image; the check refuses before any job starts
**Highlight:** the list of missing fields

**SS-11-41** · Spec Documents section: Spec Sheet attachment, Spec Submittal Template, Other Documents
**URL:** `/app/ill-fixture-template/ILL-SH01-SW` (scroll to Spec Documents) · **Role:** ilL Catalog Publisher
**Highlight:** the Spec Sheet file; Spec Sheet Public URL on the Product Data tab

---

### Lesson 11.5: Publishing to Webflow

**Objective:** publish, update and retire products on both brand sites safely, and read the job trail.

- **Brands:** `illumenate` (ilLumenate Lighting, default, illumenate.lighting) and `lighting_206` (206 Lighting, 206.lighting). Both are active with sync enabled on staging. A template is listed under one brand; a Webflow Product's **Target Brands** table can enable more than one, and each enabled brand gets its own job. The brand badge shows at the top of the sidebar.
- **Standard path** (Webflow Product form, **Actions** menu):
  1. **Actions → Readiness and Publication**: pick the Brand, **Inspect Saved Revision**. The dialog shows the state and revision hash, each issue as record / field: message, "Not published: <reason>" lines, warnings, Staged revision and Live revision, and **Open publication jobs**.
  2. **Approve and Stage**: enabled only when readiness passes. Creates a STAGE publish job.
  3. **Publish Live**: enabled only when the staged revision equals the current one. A separate PUBLISH job.
  4. An inactive product shows **Retire from Webflow** instead.
- **Engineering preflight** on templates and **Channel preflight** on products (channels: portal, configure, pdf, cms) check before you publish. **Portal product preview** opens `/portal/products/<slug>`.
- **One-click:** **Sync to Webflow** on the product (dark blue button), or **Spec Sheet → Sync to Webflow** on the template (which first publishes a spec sheet waiting for approval). A dialog shows "Sending to Webflow...", then "Waiting for Webflow..." for up to 3 minutes. Published and Discontinued products publish; a Webflow Draft product publishes with Hidden From Public on.
- **Open in Webflow** opens `https://illumenate.lighting/products/<slug>` or `https://206.lighting/products/<slug>` (a dropdown when two brands are enabled).
- **Banners on the form:** "Synced to Webflow - Last sync: ...", "Pending Sync - Changes need to be pushed to Webflow", "Sync Error - <message>". A grey line above the form explains what Webflow shows when the template status overrides the product (for example "Nothing goes to Webflow: the template is Active and this page was never published.") and when an automatic push is due, held or retrying.
- **Auto push** (when site config `webflow_auto_push` is on): saving an already-synced product queues a push 2 minutes after the last save; each save moves it. Runs as the `webflow_auto_push` service user. When off: "Automatic push to {brand} held: automatic pushes are off".
- **Retiring:** untick Is Active first; retiring unpublishes and archives, never deletes.
- **Approvals:** restoring an Archived product (to Webflow Draft, Published or Discontinued), or archiving one that was ever published, creates an `ilL-Webflow-Approval`. While it is Pending an orange banner shows "Waiting for approval: ... Nothing for this product goes to Webflow until this is approved or rejected." with **Approve** / **Reject**. Approve sends the change through the normal sync as the approver; Reject puts the status back.
- **Failures:** a temporary failure (rate limit, timeout, connection, 5xx) retries after 1, 5 and 15 minutes; a permanent one, or the third failed retry, notifies the users in site config `webflow_notify_users` (Desk bell, and email if their notification settings allow). Fix the cause, then **Retry Current Revision** on the failed job. Admins also see Portal Operations → Publication failures.
- **Publication History** (bottom of the product and template forms): per brand "published since", "on Webflow, never published" or "not on Webflow", and the latest pushes and status changes with When, Status, Result, By, Finished, Error.

#### Publish job states (`ilL-Publish-Job`)

| State | Meaning | What moves it | What you do |
|---|---|---|---|
| QUEUED | Waiting for the n8n worker | Approve and Stage, Publish Live, Retire, Sync to Webflow, auto push, Retry | Wait |
| RUNNING | Claimed by the worker (five-minute lease) | n8n W2 workflow | Wait |
| COMPLETE | Webflow confirmed | n8n callback | Check the site |
| FAILED | Webflow or n8n refused or did not answer | n8n callback or timeout | Read Last Error; fix; Retry Current Revision |
| SUPERSEDED | A newer revision replaced it before it ran | A later save or request | Nothing; the newer job carries the change |

Staging as of 2026-11-24: 95 jobs, all STAGE: 55 COMPLETE, 37 SUPERSEDED, 3 FAILED (each "Publication failed (500: n8n or Webflow had a server error) after 3 retries").

#### Webflow approval states (`ilL-Webflow-Approval`)

| State | Meaning | Who moves it |
|---|---|---|
| Pending | A Restore or Archive waits; nothing goes to Webflow for the product | Created on save of the product |
| Approved | The change was sent through the normal sync | System Manager or anyone who can edit the product |
| Rejected | Webflow left alone; status put back to From Status | Same |

**SS-11-10** · Readiness and Publication panel with preflight results (Webflow Product → **Actions** menu → Readiness and Publication, then Inspect Saved Revision)
**URL:** `/app/ill-webflow-product/ill-sh01-sw` · **Role:** ilL Catalog Publisher · **State:** pick brand illumenate; inspect only
**Highlight:** state and hash line; Staged revision / Live revision; Approve and Stage, Publish Live buttons

**SS-11-11** · Approve and Stage, then Publish Live (pair)

**SS-11-12** · Publish job list with statuses

**SS-11-13** · Pending Webflow approval on a product

**SS-11-14** · Webflow Product: target brands and sync status per brand

**SS-11-42** · Webflow Product Actions menu opened
**URL:** `/app/ill-webflow-product/ill-sh01-sw` · **Role:** ilL Catalog Publisher
**Highlight:** Readiness and Publication, Channel preflight, Portal product preview, Apply Calculations, Export Spec Sheet CSV, Duplicate as new product

**SS-11-43** · Channel preflight: the channel prompt (portal, configure, pdf, cms) and the result box
**URL:** `/app/ill-webflow-product/ill-sh01-sw` → Actions → Channel preflight · **Role:** ilL Engineering
**Highlight:** "Channel ready" or "Setup corrections required"

**SS-11-44** · A failed publish job form with Last Error and Retry Current Revision
**URL:** `/app/ill-publish-job/4dgju1osva` · **Role:** ilL Catalog Publisher · **State:** FAILED job for ps-univ; don't press Retry
**Highlight:** State FAILED; Attempts 4; Last Error; the Retry Current Revision button

**SS-11-45** · Publish job list filtered to State = FAILED
**URL:** `/app/ill-publish-job?state=FAILED` · **Role:** ilL Catalog Publisher
**Highlight:** the filter chip; Product and Brand columns

**SS-11-46** · Publication History section on a published product
**URL:** `/app/ill-webflow-product/ill-sh01-sw` (bottom) · **Role:** ilL Catalog Publisher
**Highlight:** the brand line "published since"; the push table; "All publication jobs"

**SS-11-47** · Status line above the form: "Nothing goes to Webflow: the template is Active and this page was never published." and an automatic push line
**URL:** `/app/ill-webflow-product/<product whose template is Active>` · **Role:** ilL Catalog Publisher
**Highlight:** the grey line; the Pending Sync banner

**SS-11-48** · (pair) Sync to Webflow: the "Syncing to Webflow" dialog (-a) and the result alert (-b)
**URL:** `/app/ill-webflow-product/<TRAINING DEMO product>` · **Role:** ilL Catalog Publisher · **State:** pushes to the staging Webflow site; lead decides
**Highlight:** "Waiting for Webflow..."; "Webflow sync finished."

**SS-11-49** · Webflow approval form with Summary and Decision sections
**URL:** `/app/ill-webflow-approval/WFA-00235` · **Role:** ilL Catalog Publisher
**Highlight:** Action Restore; State Pending; From Status / To Status; Requested By

**SS-11-50** · Webflow Brand form (illumenate): sync switches and collections
**URL:** `/app/ill-webflow-brand/illumenate` · **Role:** System Manager · **State:** credentials and IDs blurred
**Highlight:** Is Active, Is Default, Sync Enabled; Webflow Public Site URL; Collections table

**SS-11-51** · Webflow Product list filtered by Targeted to Brand
**URL:** `/app/ill-webflow-product` → Targeted to Brand… · **Role:** ilL Catalog Publisher
**Highlight:** the Filter by Target Brand dialog; the filtered list

**DATA-11-01** · Webflow products by Webflow Status
**API:** `GET /api/resource/ilL-Webflow-Product?fields=["webflow_status",{"COUNT":"*"}]&group_by=webflow_status` (the per-brand sync status lives in the Sync Targets child table; the old top-level `sync_status` is a hidden legacy field)

**DATA-11-03** · Failed publish jobs with their errors
**API:** `GET /api/resource/ilL-Publish-Job?filters=[["state","=","FAILED"]]&fields=["name","product","brand","operation","attempts","last_error","modified"]&order_by=modified desc`
**Use:** Troubleshooting exercise 4

---

### Lesson 11.6: Product Finder

**Objective:** keep the finder's questions mapped to real product data, and work the verification queue.

- Role: **ilL Product Finder Manager** (edits questions and settings).
- **Finder questions** (`/app/ill-finder-question`, 25 on staging: 21 Single, 2 Number, 1 Range, 1 Family chooser). Form buttons: **Preview** and **Preview matches**. Fields: Question, Short Label ("Shown in the step navigation"), Is Active, Sequence ("Order in the quiz; lower comes first"), Question Type (Single, Multi, Family chooser, Number, Range, Info), Required, Asked For Product Types (use "Any" for every path), Help Text (Tooltip, Learn More, Glossary Term), Options, When To Ask (conditions), Matching (Product Fact, Match Mode: None, Hard, Soft, Rank only; Comparison; When A Product Has No Data: Use default, Verify, Exclude, Include silently; Relax Priority; Verification Reason), ERP Mapping (Answer To ERP Values).
- **Product Finder Coverage** report: Issue, Question, Product Fact, ERP Value, Products, Detail. Two issue kinds: "Answer not mapped" (an answer with no ERP value, so choosing it matches nothing) and "ERP value not reachable" (active products use a value no answer leads to).
- **Product Finder Settings:** Enable In Dealer Portal, Enable Public (Webflow) Quiz, Public Brands, Content Version; Dashboard Banner; Needs Verification (When A Product Has No Data, **Verification Gate**: "Before quote is issued and order is placed", "Before order only" or "Warning only"; Verification Queue Role; Warning Title / Text); Maximum Results; Portal Session Expiry (Days).
- **Verification queue:** "Verify with our team" results create `ilL-Product-Verification-Request` rows due in 2 business days (weekdays). Portal Operations → **Product verification** (Sales Review, Order Approver). States: REQUESTED → UNDER_REVIEW → INFORMATION_NEEDED → VERIFIED or NOT_FEASIBLE; CANCELLED from any open state. None on staging yet.
- The public finder is enabled per brand (Public Brands). Finder sessions expire daily (scheduled job).

**SS-11-15** · Finder question with Preview matches

**SS-11-16** · Product Finder Coverage report

**SS-11-52** · Finder question Matching and ERP Mapping sections
**URL:** `/app/ill-finder-question/controller_mounting` (scroll down) · **Role:** ilL Product Finder Manager
**Highlight:** Product Fact, Match Mode, When A Product Has No Data; Answer To ERP Values table

**SS-11-53** · Preview matches result dialog
**URL:** `/app/ill-finder-question/<a mapped Single question>` → Preview matches · **Role:** ilL Product Finder Manager
**Highlight:** the matched product list

**SS-11-54** · Product Finder Settings: Availability and Needs Verification sections
**URL:** `/app/ill-product-finder-settings` · **Role:** ilL Product Finder Manager
**Highlight:** Enable In Dealer Portal; Enable Public (Webflow) Quiz; Verification Gate

**SS-11-55** · Product Finder Coverage filtered to "ERP value not reachable"
**URL:** `/app/query-report/Product Finder Coverage?issue=ERP value not reachable` · **Role:** ilL Product Finder Manager
**Highlight:** the Products column (e.g. Mounting Clip used by 28 products)

**SS-11-56** · Portal Operations → Product verification queue (empty state)
**URL:** `/app/ill-portal-operations` · **Role:** ilL Sales Review · **State:** no open verification requests on staging
**Highlight:** the Product verification section and its count

---

### Lesson 11.7: Pre-Assembled (vendor) linear fixtures

A vendor builds these fixtures in set lengths; we buy each SKU and resell it under our part number. They
use the same ilL-Fixture-Template as our own fixtures, with **Build Type = Pre-Assembled**
(docs/PRE_ASSEMBLED_LINEAR_FIXTURES_PDR_2026_12.md).

**Add a family in Catalog Studio**

1. Recipes → **N12 Pre-assembled linear family**. Enter the series, template code, SKU series code (the
   start of the part numbers, `LIN-` included, for example `LIN-LNC-SW`), family name,
   the vendor's Supplier, Power (Integral or Remote), the stock lengths in feet, the outputs, CCTs and
   finishes, the lens and mounting, and starting watts per foot, max run and MSRP per foot.
2. Review and Apply. You get one purchased Item per length × output × CCT × finish (Item Group
   "Pre-Assembled Fixtures") and a Draft template with a **Stock Variant** row for each.
3. In the Stock Variants grid, paste the vendor's real figures over the starting values: Fixture Watts,
   Delivered Lumens, Max Fixtures per Run or Max Run Length, and MSRP. Saving the template sets each Item's
   Standard Selling price to its MSRP.
4. On each Item, paste the vendor's part number into its Supplier row and its cost as a Standard Buying price.
5. On the template, fill Line Voltage (Integral) or Input Voltage (Remote), Dimming, photometry,
   colorimetry, certifications and images. A Remote fixture also needs Driver Eligibility rows for its power
   supplies.
6. Generate Spec. The sheet is the linear-fixtures page with a **Stock Lengths** table (watts, lumens and max
   run per length); each output shows its nominal lm/ft. Then set the template Active or Active + Live.

**What the template checks on save:** no tape offerings; Power is set; every active variant has a length,
Length Code, watts, output, CCT and max run; one Length Code per length; finishes, lenses, mountings and
environments are active Allowed Options and set on every variant or on none; no two active variants share
the same choices; each Item is a purchase item and a sales item and is used once. An Active or Active +
Live template also needs an Item and an MSRP on every active variant.

**How dealers order them:** from the portal (Configure → the fixture, or a schedule line → Configure), the
desk Quotation / Sales Order dialog (Pre-Assembled Fixture), or by adding the Item from the "Pre-Assembled
Fixtures" group. Each becomes a schedule line on the variant's Item showing our part number
(`<SKU series code>-<variant code>`, for example `LIN-LNC-SW-20-30K-200-120V-SV-48`, the same as the Item
code). `LIN-` means pre-made lengths assembled by a vendor; `ILL-` means a fixture we assemble from tape and
extrusions. The line quotes and orders like any stocked Item, with no BOM or Work Order. A Linear Fixture link to a Pre-Assembled template opens the stock fixture configurator, and the
linear configurator refuses these templates.

**Not yet:** run planning (type a run length, get stock lengths), System Designer runs, CAD symbols and
Product Finder facets. The CAD catalog leaves these templates out for now.

## Behind the scenes

| Trigger | What happens automatically | Where to see it |
|---|---|---|
| Catalog Studio edit | Saved to the changeset on the server; checked against ERPNext as you type | The changeset |
| Dry run | Every change saved in a transaction, then rolled back | `ilL-Catalog-Import` (Mode Dry Run) |
| Apply | Every change saved, committed only if all succeed; one Apply at a time on the site; over 150 changes runs on the background (long) queue | `ilL-Catalog-Import` (Mode Apply); changeset Applied |
| Template saved | Linked Webflow Product saved too (status, is_discontinued, mirrored data) | Product's modified time; Publication History status change |
| Template set to Active + Live without a product | Go-live popup creates or links an `ilL-Webflow-Product` | Template's Webflow Product field |
| Webflow Product saved (synced product) | `ilL-Webflow-Auto-Push` row due in 2 minutes per brand (held when `webflow_auto_push` is off) | Grey status line; `/app/ill-webflow-auto-push` |
| Every minute (scheduler) | `webflow_auto_push.tick` sends due pushes and claims due retries; `gallery_publication.tick` | Publish jobs |
| Product archived (ever published) or restored | `ilL-Webflow-Approval` Pending | Orange banner; approval list |
| Approve / Publish request | `ilL-Product-Publication` updated; `ilL-Publish-Job` QUEUED; n8n W2 webhook called | Job list |
| n8n callback | Job COMPLETE or FAILED; Sync Targets row updated; success = browser alert to the requester only | Job, product banner |
| Final failure | Notification Log (type Mention) to `webflow_notify_users`; emailed if their settings allow | Desk bell |
| Generate Spec | Background job posts to `n8n_spec_webhook_url`; n8n renders the PDF and uploads it; ERP registers the file and the stable link, unattaches older files, saves the product | Spec Sheet field; File Manager |
| Attribute, category, brand saved | `webflow_sync_events` hooks mark Webflow taxonomy for sync | Module 13 |
| Daily | Finder sessions expire | — |

---

## Worked examples

### A. A new extrusion kit family through the Catalog Builder (real staging run, 28 Oct 2026)

This run used the retired Catalog Builder; in Catalog Studio the same work is **Clone family…**, Dry run, then Apply.

1. Kevin opened `/catalog-builder`, chose **Extrusion kits** and named the catalog **Chimney**.
2. He used **Clone existing family** with find and replace to start from an existing kit, giving 41 records.
3. **Check in ERPNext** failed four times (receipts CAT-IMP-2026-00192 to 00195: 1, 1, 7, then 3 errors). One error: "Attribute Value Feed Through is not valid for the selected attribute Endcap Type." on item EC-CH03-WH-HO.
4. He fixed the endcap attribute values in the grid (one record removed, 40 left).
5. Check passed (CAT-IMP-2026-00196, 40 records, 695 ms).
6. Three seconds later he imported (CAT-IMP-2026-00197: Imported, 40 created, 547 ms).
7. Next: fill the kit template's images and Kit Components, Generate Spec, then go live.

### B. Taking St. Helens [SF] Static White to the website

1. Open `/app/ill-fixture-template/ILL-SH01-SW`. Check Product Status (Active), Target Brand (illumenate, enabled) and the Spec Documents section.
2. Actions → **Engineering preflight**. Fix any issue listed.
3. **Spec Sheet → Preview**, then **Generate**. Check the PDF that opens, then **Publish & Sync to Webflow** (the template already links Webflow Product `ill-sh01-sw`).
4. Set Product Status to **Active + Live** and save.
5. Open the Webflow Product. Confirm **Is Active** and **Webflow Status** = Published. Save.
6. Actions → **Readiness and Publication**, Brand = illumenate, **Inspect Saved Revision**. No issues: press **Approve and Stage**. Then inspect again and press **Publish Live**.
7. Watch `/app/ill-publish-job?product=ill-sh01-sw` until both jobs are COMPLETE. Open in Webflow.

### C. Retiring a product that was published

1. Untick **Is Active** on the Webflow Product and set **Webflow Status** to Archived. Save.
2. Because the page was published, an approval is created. The banner reads "Waiting for approval: Archive ...".
3. A second person with edit rights presses **Approve** ("Approve and send this change to Webflow now?").
4. The RETIRE path unpublishes and archives the CMS item. The ERP record stays.

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Refused: "The changeset changed since you opened it. Reload, then run it again." | Edited in another tab or by someone it is shared with | Reload, review, run again |
| Refused: "Another changeset is being applied; try again shortly" | Another Apply holds the site lock | Wait a minute and retry |
| "N operations are too many to check as you type: use Dry Run, which runs in the background" | Over 500 changes | Use Dry run or Apply; they run in the background (up to 5,000) |
| Conflict: "Changed in ERPNext since you opened it" | Someone changed the same field in the Desk | **Keep mine** or **Use ERPNext's value** |
| Failed: "You cannot create <DocType>" / "You cannot change <DocType> <name>" | Your roles lack create or write permission | Ask the admin for the role, or remove those records |
| Row error: "Depends on <record>, which failed" | An earlier record in the changeset failed | Fix the first error; the rest follow |
| A background Apply shows as stale | No worker on the long queue, or it stopped | Tell the admin; nothing is saved until the run finishes |
| Catalog Studio page says access denied (403) | Not ilL Catalog Publisher or System Manager | Role needed (decision 8: Kevin, Regina) |
| "Fill these in before generating the spec sheet:" | Missing template fields | Fill the listed fields and save |
| "Spec sheet not generated" / "n8n did not return a file." | n8n renderer failed | Retry; then check n8n executions (Module 13) |
| "Save the template first." / "Save the product first." | Unsaved edits | Save, then press the button |
| "A template is listed under one brand. Enable only one Target Brand row." | Two brand rows enabled on a template | Untick one |
| "Link a Webflow Product before setting the Product Status to Active + Live." | Went live without a product | Use the popup's Create new or Link existing |
| "The brand cannot change: {product} has been published on {brand}." | Brand switch after publishing | Retire on the old brand first, or keep it |
| "Use Actions > Unlink Webflow Product to change the Webflow Product." | Edited the link field directly | Use the Actions menu |
| "Template {0} already belongs to {1}. Copy it instead, or leave this blank." (wizard) | One template, one product | Copy the template, or leave blank |
| "Resolve product readiness issues before publication" | Readiness failed | Inspect Saved Revision and fix each record / field |
| "Product or dependencies changed; inspect the current revision first" | Something changed after the inspect | Inspect again, then Approve and Stage |
| "Stage this approved revision before publishing" | Publish Live before a matching stage | Approve and Stage first |
| "Nothing to publish: the product is not active" | Is Active unticked | Tick Is Active, save |
| "Nothing was sent: the product is not ready for any brand." (Sync to Webflow) | No enabled target brand passes readiness | Run Readiness and Publication to see why |
| "Syncing to Webflow needs the ilL Catalog Publisher role." | Missing role | Ask the admin |
| "Waiting for approval: ... Nothing goes to Webflow for this product until it is approved." | Pending approval | Approve or Reject on the product form |
| "Webflow finished an older revision. Sync again for the latest changes." (orange) | You saved during the sync | Sync again |
| "Not confirmed yet. It may still be running; check the product later." | The 3-minute wait ran out | Check the publish job later |
| Job FAILED "Publication failed (500: n8n or Webflow had a server error) after 3 retries" | n8n or Webflow down | Check n8n executions; then Retry Current Revision |
| Job FAILED "(401: Webflow or n8n credentials were refused)" | Expired token | Admin fixes the credential in n8n |
| Job FAILED "(identity-conflict: more than one Webflow item matches this product; reconcile it)" | Duplicate CMS items | Admin reconciles in Webflow (Module 13) |
| "Only a failed job for the current approved revision can be retried" | Product changed since the failure | Inspect and Approve and Stage again |
| Edit not showing on Webflow | Auto push off (held), approval pending, template not Active + Live, product inactive, job failed or superseded | Read the grey status line and Publication History |
| Spec link gives 404 | Wrong brand part in the URL, or two templates with the same name | Use `/spec-sheets/<template>.pdf`; ask the admin |

## Tips and shortcuts

- In the Studio grid and in child tables, Ctrl+C / Ctrl+V copy and paste blocks, Ctrl+D fills down; Ctrl+Shift+D duplicates grid rows; Undo / Redo cover every change. Ctrl/Cmd+K opens Commands; **?** lists every shortcut.
- Save a view per job (for example "Website copy" with only the names, sublabels and descriptions) and switch between them from **Views ▾**.
- To find the odd one out in a family, open it, tick the templates and **Compare**: only the fields that differ are shown.
- **Recipes → Save this changeset as a recipe** after a clean family; the next product of that type starts from it.
- Problems show on their cells as you type. A **Dry run** costs nothing and leaves a receipt that shows exactly which record failed.
- The Publish Job list's Product filter is the fastest history view: `/app/ill-publish-job?product=<slug>`.
- **Open in Webflow** shows the live page; **Portal product preview** shows the dealer page.
- Sort Design Readiness by Volume: fix the most-quoted product first.

## Common mistakes

- Expecting Revert to remove images or undo a website publish: it restores ERPNext records only.
- Ticking two Target Brand rows on a template.
- Expecting Generate Spec to update the website when the template has no Webflow Product.
- Setting Webflow Status to Published while the template is only Active: nothing shows on Webflow.
- Archiving a published product and expecting it gone at once: it waits for approval.
- Pressing Retry on a failed job without fixing the cause.
- Applying a changeset that touches a published product without reading the review's website-products warning.

## Exercises (staging, as `training.lead`)

1. **Find the model.** Open SS-11-01's workspace, open Linear Fixture Setup and list steps 12 to 16. *Expected:* Profile, Lens, LED Tape, Driver, Accessory (ilL-Spec-*).
2. **Read a receipt.** Open CAT-IMP-2026-00195. *Expected:* Mode Check (an old Catalog Builder run), Status Failed, 3 errors, one about "Feed Through" and Endcap Type.
3. **Dry run.** In `/catalog-studio`, **Recipes**, pick the Extrusion kit example, use code `ZZTEST<your initials>`, add it, then **Review & apply** → **Dry run**. *Expected:* a new Dry Run receipt (Passed or Failed) linked to your changeset. Do not Apply.
4. **Failed jobs.** Use DATA-11-03. Open job 4dgju1osva. *Expected:* FAILED, 4 attempts, server error after 3 retries; you can name the next step (check n8n, then Retry Current Revision).
5. **Inspect without publishing.** On `ill-sh01-sw`, Actions → Readiness and Publication, Brand illumenate, Inspect Saved Revision. Close without pressing Approve. *Expected:* state, hash and staged / live revisions shown.
6. **Approval trail.** Open `/app/ill-webflow-approval` and find WFA-00235. *Expected:* Restore of "acctest", Pending.
7. **Finder coverage.** Run Product Finder Coverage, Issue = ERP value not reachable. *Expected:* rows such as Mounting method / Mounting Clip with a product count.
8. **Spec check.** On a Draft template without a hero image, press Generate Spec. *Expected:* "Fill these in before generating the spec sheet:" with Hero Image listed. No job runs.

## Slide deck beats

1. Templates, items and website listings (one template, one Webflow Product)
2. Template Product Status vs Webflow Status
3. The New Product Setup Guide (27 steps for a linear fixture)
4. Catalog Studio: changeset → Review → Apply, the receipt, and Revert
5. New Product Wizard and the readiness pages
6. Spec sheets, the required fields, and stable links
7. Publishing: inspect, stage, live; one-click Sync to Webflow
8. Auto push, approvals and retiring
9. Failures: retries, notifications, Retry Current Revision
10. Product Finder: questions, coverage and verification

## Check yourself

1. Your Apply failed halfway. What state is ERPNext in? *(Nothing was kept: Apply is all or nothing; the receipt says Rolled Back and the changeset stays a Draft.)*
2. Does Generate update the website? *(No. The new sheet waits for approval; Spec Sheet → Sync to Webflow publishes it and syncs the Webflow Product.)*
3. How do you take a product off the website without deleting it? *(Untick Is Active, set Webflow Status Archived, get the approval; retiring archives the CMS item.)*
4. Why isn't your edit showing on Webflow? Name two possible reasons. *(Auto push off or held; approval pending; template not Active + Live; product inactive; job failed or superseded.)*
5. Do you need a Dry run before Apply? *(No. Apply checks everything again; a Dry run is optional.)*
6. Which button does Publish Live need first? *(Approve and Stage of the same revision.)*
7. A job failed with a 500 error. How many automatic retries happened, and when? *(Three: after 1, 5 and 15 minutes.)*
8. Where do you see which recent schedule lines use an incomplete driver? *(Design Readiness, Volume column.)*
9. What does "Answer not mapped" mean on Product Finder Coverage? *(Choosing that answer matches no product: it has no ERP value.)*
