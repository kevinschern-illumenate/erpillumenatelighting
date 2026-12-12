# Portal operations

Open **ilLumenate Lighting → Portal Operations** (`/app/ill-portal-operations`). Counts and drilldowns call the same permission-aware server query. “Unavailable” means missing native read permission; it is not a zero count. No users are automatically assigned new roles.

| Staff role | Work |
|---|---|
| ilL Sales Review | Quote requests and draft order review. Prepare an ERP Quotation from the intake; submit it to issue an offer. Request information or propose a revision before order approval. |
| ilL Order Approver | Review the current buyer acknowledgment and pinned build/BOM, then submit the Sales Order. Drawing review is a separate manufacturing gate. |
| ilL Engineering | Drawing requests, unassigned/overdue work, reapproval tasks and incomplete technical exports. Open a request and use **Portal conversation** to ask for information or leave a staff-only note. Publish a new private deliverable with an explicit revision. Only the named reviewer records approval. |
| ilL Support | Issue response queue. Open **Portal conversation**, read the request, reply, request information, resolve with an explanation, or reopen. Returns remain requests; this flow does not issue credits. |
| ilL Operations | Read manufacturing drawing holds. Obtain a current technical approval before submitting the Work Order; this queue never releases work automatically. **Materials to order** lists submitted purchase Material Requests not yet fully ordered (also needs native Material Request read, e.g. Purchase User). |
| ilL Integration | Publication and email failures. Inspect publication job errors before retrying. For email, distinguish failed queue creation from an existing Email Queue attempt. Never create a replacement email when delivery is uncertain. |
| ilL Product Finder Manager | Maintain Finder questions, glossary, mappings and Settings; preview draft content and review product verification requests. |
| ilL Catalog Publisher | Catalog Studio changesets (Review & apply, Revert), product/template/specification/compatibility/mapping authoring, catalog Items and pricing, and approved Item literature. Run Engineering preflight on templates and Channel preflight on products, then approve/stage and explicitly publish the inspected revision. |

Sales Review, Order Approver, Support and Catalog Publisher share the **Sales inbox** queue (see [Shared sales inbox](#shared-sales-inbox)). Support, Sales Review and Order Approver also see **New customers to set up** (see [Won deals become customers](#won-deals-become-customers)). With native Purchase Invoice read they also see **Bills not in QuickBooks**, submitted supplier invoices that have not reached QuickBooks yet ([QuickBooks payables](QBO_PAYABLES_SYNC.md)).

Engineering also receives master authoring and Item-literature permissions. Catalog Publishers receive catalog Item and Item Price authoring permissions through the catalog permission migration. Other staff still need their corresponding native ERP roles for those tasks; stock/manufacturing execution and accounting require native ERP job permissions. The Operations role by itself supplies a drawing-hold view; it does not grant Work Order submission. See the [authoring field register](B2B_AUTHORING_FIELD_REGISTER.md) for setup/import order and public Sheet markup.

## Role assignment checklist

No user receives these roles automatically, and only System Manager is treated as internal staff everywhere. Staff who did this work with standard ERPNext roles before the B2B portal (Sales User, Sales Manager, Stock User…) lose it until they hold the matching ilL role. Assign roles on staging first, then on production right after the deploy ([recovery plan §7.1](DEPLOYMENT_RECOVERY_PLAN_2026_09_29.md)).

1. List every enabled System User, the capabilities each has or lacks, and the capabilities nobody but a System Manager covers (`uncovered`):
   `bench --site <site> execute illumenate_lighting.illumenate_lighting.portal.role_audit.report`
2. Map each person using the table below. The ilL role adds to, and never replaces, the native ERP role (for example, approving a portal order also needs Sales Order submit permission).
3. List Dealer users the portal cannot place in exactly one company (`unresolved`: fix their Contact → Customer links), and Dealer users who would lose Desk the next time their User record is saved (`desk_access_at_risk`):
   `bench --site <site> execute illumenate_lighting.illumenate_lighting.portal.role_audit.dealers`
4. Run step 1 again and confirm `uncovered` is empty, or that a System Manager intentionally covers the rest.
5. For Frappe HR, run `role_audit.hr` and follow [HR setup](HR_SETUP.md); only the HR lead should appear under `hr_role_holders`.

| Work they did before | Assign | What it restores |
|---|---|---|
| Quotes, dealer projects and fixture schedules; Desk **Configure & Add Fixture** | ilL Sales Review | All-company project and schedule visibility, the Desk configurator, quote request and draft order review |
| Submitting Sales Orders that came from the portal | ilL Order Approver | Portal order approval (includes the Sales Review work above) |
| Drawings and technical review | ilL Engineering | Drawing requests, technical exports, master authoring |
| Webflow **Mark Pending**, product and catalog authoring | ilL Catalog Publisher | Webflow sync, publication, Item literature |
| Publication and email failures | ilL Integration | Publication job and outbox retries |
| Customer issues and account requests | ilL Support | Issue queue and account change requests |
| Product Finder content and verification | ilL Product Finder Manager | Finder authoring, draft previews and verification queue |
| Work Order drawing holds | ilL Operations | Read-only drawing-hold view |

| Person | ilL roles assigned | Staging verified | Production assigned |
|---|---|---|---|
| | | | |

Use **Mine**, **Unassigned** or **Overdue** where offered. Department leads must assign an enabled System User and arrange absence coverage; no random fallback assignee is selected by the new queue service. Drawing request types continue to provide their existing default assignee, SLA and optional Task behavior.

Customer-visible replies appear in the portal and may generate a link-only notification. **Staff only** messages and their attachments do not appear in the customer thread or email. Reply retry keys avoid duplicate messages after a network interruption. Attachments are verified PDF/JPEG/PNG files, at most 20 MiB each and ten per reply.

Drawing impact uses physical rows, quantities, configured builds and BOMs. Price or terms edits do not create drawing reapproval work. A physical change creates a retained Task for that request/build. Review the task, revise the drawing as necessary, obtain a current decision, and close the task after completing the work. The manufacturing guard always checks the actual revision and build; the queue is an operational view.

A drawing associated only with a schedule can release an order only while the actual order rows still match that schedule. If staff changes the physical order scope, Engineering binds the request to that same-customer/same-schedule order, publishes a new revision and obtains a current review. Moving a requirement to a different existing order/schedule or waiving it still requires System Manager. Disabled reviewers and assignees are rejected.

Shipment/invoice rows copy designation, room, notes, configured links, BOM and engineering request from their exact submitted source row, with customer/company/Item checks. Use **ilL Delivery Note** for the unpriced delivery/return print, **ilL Sales Invoice** for invoices, and the existing ilL Quotation/Sales Order formats. The new print is additive and does not change site print defaults.

Notification Event/Delivery records retain recipient outcomes: pending, suppressed by preference, skipped for unavailable access, queued, failed, or delivered. “Delivered” means the native Email Queue reports SMTP acceptance; inbox delivery is not verified. Every five minutes the dispatcher creates bounded native queue batches and reconciles results. It performs no SMTP during the business request. Recipient preferences and current access are checked again by the Email Queue class immediately before sending, including native retries.

For failed queue creation, an integration user may call the approved `portal.outbox.retry` service or use its Desk action. A linked Email Queue must be inspected and retried using the native Email Queue workflow by a user with that permission. Missing historical Email Queue records are **unknown**, never evidence of delivery or permission to send a duplicate. Escalate to the site's email administrator when the integration role lacks native Email Queue access.

Workspace upgrades back up the existing record under the site's `private/ill-workspace` directory before the exported record is imported. The merge preserves site blocks and destinations and adds missing shipped shortcuts. Backups are retained; `last-merge.json` names the applied backup. Retain a separate private copy of this directory through site restores and moves; it is outside the standard files archive. Any migration moves an old `private/backups/ill-workspace` directory out of Frappe's backup cleanup path automatically ([recovery plan §6.3](DEPLOYMENT_RECOVERY_PLAN_2026_09_29.md); history in the [backup cleanup repair](FRAPPE_CLOUD_BACKUP_REPAIR_2026_09_28.md)). Rehearse this on a restored Cloud site before release. A customized layout may position the new shortcuts after existing content; it is not replaced wholesale.

Local service/DOM tests cover predicates, forbidden states, retry behavior and merge preservation. Actual ordinary-role Desk walkthroughs, asset loading, scheduler execution and fresh/upgraded Cloud migrations remain deployment acceptance tasks.

Use [Cloud acceptance](B2B_CLOUD_ACCEPTANCE.md) for fixture secrets, historical checksums, concurrent-session tests, the mandatory role walkthrough matrix, legacy private-copy rehearsal, restore and rollout. Department leads must record named ownership and absence coverage there before release.

## Material planning

Buy for orders with native ERPNext tools. On a submitted Sales Order use **Create → Request for Raw Materials**, or plan several orders at once with a Production Plan (**Get Sales Orders → Get Raw Materials for Purchase**), then create Purchase Orders from the Material Request. Three guards keep these tools on the order's pinned builds ([`material_planning.py`](../illumenate_lighting/illumenate_lighting/api/material_planning.py)):

- A Production Plan row for a Sales Order line uses the BOM that line pinned, not the Item default.
- **Request for Raw Materials** explodes each Item's default BOM, so it is refused when a line pins a different BOM. Use a Production Plan for that order, or have Engineering reconcile the default.
- A Production Plan cannot create a Work Order for an order line that already has one. Sales Order submit creates draft Work Orders for configured builds, and ERPNext counts only submitted Work Orders as covering an order, so plans are for materials only.

The Command Center **Purchasing** page (`/command-center#purch`) follows the whole cycle after that:
what to order, requests, vendor quotes, purchase orders (with vendor status, lead time and ETA),
inbound shipments and their freight/duty costs, receipts, bills and landed cost. Its buttons create
drafts only (submit in the desk), and its **Draft MR** buttons never set `sales_order` on the rows, so
the pinned-BOM guard above is not involved. See the Command Center README, "Purchasing (v8)".

## Reading the Availability section

Quotations and Sales Orders have an **Availability** section under the items. It answers "can we
build this?" from raw materials, not "is this exact Item on the shelf?" (which is all ERPNext's
coloured dots check). Design: [`COMPONENT_AVAILABILITY_PDR_2026_12.md`](COMPONENT_AVAILABILITY_PDR_2026_12.md).

- **Line status.**
  - **Ship from stock**: the Item itself is free in Stores or Finished Goods.
  - **Ready to build**: every part is free, so only assembly is left (cut the tape, add the leader).
  - **In production**: a started Work Order covers it.
  - **Waiting on parts**: the missing parts are on a PO; the ETA is when the last one arrives.
  - **Requested, not ordered**: the missing parts are only on a Material Request.
  - **No supply**: nothing covers them.
  - **Not stocked**: nothing on the line keeps stock.
- **Expand a line (▸)** for its parts: what it needs, on hand, free, short, and the PO / MR / Work
  Order covering it.
  - "for this order" means the supply is earmarked for this Sales Order.
  - "overdue" means a PO's ETA has passed.
  - Black profile that can be painted from silver says so.
- **Basis.**
  - **After open orders** (the default on open Sales Orders) hands parts to every open order by
    ship date first, so stock promised to an earlier order is not counted twice.
  - **This document only** (the default on quotes) ignores other orders' unreserved demand.
- **"Free"** is on hand minus every ERPNext reservation in the warehouses under
  ilL-Production-Settings → Availability. On the "After open orders" basis it is what was left when
  this line's turn came, with how much earlier orders took.
- **Request missing materials** (submitted orders with parts nobody is supplying) opens ERPNext's own
  **Request for Raw Materials**, with the pinned-BOM guard above.
- **Warnings.** "Not a stock item" warnings name raw parts (leader cables, some lenses and endcaps)
  whose Item has Maintain Stock off. Those parts can never show as available, so turn stock on for
  them when you can.
- **Kept on the order.** Each open order's status is refreshed every 15 minutes and after receipts,
  stock entries, Work Order / PO / MR changes and stock reconciliations. It shows as "Parts: …" on
  the order dashboard and in the **Order Buildability** report (filter by status, customer or ship
  date; ready lines are hidden by default).

## Shared sales inbox

Customers write to one address, sales@illumenate.lighting, and the team answers from ERPNext so every reply stays on the record. **Sales inbox** in Portal Operations lists received mail to that address that is still open and not filed against a document; **Mine** shows what is assigned to you.

Setup (System Manager, once):

1. **Email Account** → New: email `sales@illumenate.lighting`, the mailbox password or app password, **Enable Incoming** and **Enable Outgoing**. Leave **Append To** empty so new mail lands in the inbox queue rather than creating documents automatically. Leave **Default Outgoing** off unless sales@ should also send portal notifications.
2. For each person who answers customers, open their **User → Settings → Email** and add the Sales email account. ERPNext shows a person only the mail of accounts listed there.
3. **Assignment Rule** → New: Document Type `Communication`, Rule `Round Robin` (or `Load Balancing`), Users = the people from step 2, Assign Condition `sent_or_received == "Received" and "sales@illumenate.lighting" in (recipients or "")`, Close Condition `status != "Open"`. Each new email then gets an owner, who sees it under **Mine** and in their ToDo list.

Working the inbox:

- Open the email from the queue and use **Reply**. Replies go out from sales@ and are kept on the same thread.
- File it with **Relink** to the Customer, CRM Lead or Deal, Quotation or Sales Order it is about. Filed mail leaves the queue and shows on that document's timeline.
- Mail that needs no action (spam, newsletters) is closed from the email's form, which also closes its assignment.
- Hand an email to someone else with **Assign To** on the email; do not forward it outside ERPNext.

## Shipment tracking

On a Delivery Note, choose the **Carrier** (UPS, FedEx, USPS, Freight or Other) and fill in **Tracking Number**, next to Transporter Name. Both can be edited after submit. Dealers see the number on the order page and in the shipment email, with a tracking link for UPS, FedEx and USPS. Older notes that carry the number in Vehicle No or LR No still show it.

## Won deals become customers

When a Frappe CRM Deal is marked **Won**, ERPNext creates the Customer, its Contacts (matched by email or mobile) and links both ways: the Customer's **CRM Deal** and the Deal's **ERPNext Customer**. A Customer with the same name is reused, not duplicated. This is native Frappe CRM and ERPNext behavior; it only needs switching on (System Manager, once):

1. ERPNext **CRM Settings** → tick **Enable Frappe CRM Data Synchronization**. This also adds the **CRM Deal** link to Customer.
2. In Frappe CRM, **Settings → ERPNext**: **Enabled**, **Create customer on status change**, Deal status `Won`.

Accounting then sets the customer up. **New customers to set up** in Portal Operations lists enabled Customers that came from a Deal and have no **Default Payment Terms Template** yet. Set the payment terms (and credit limit, tax and price list as needed) and the Customer leaves the queue. The queue stays hidden until step 1 has added the CRM Deal link. If a won Deal has no Customer, check the Error Log: the integration records failures there instead of stopping the Deal update.

## Fixture schedule lines

**Add Fixture Line** on a portal schedule (and the Desk **Configure & Add Fixture**) starts every product family the same way: pick the category, pick its template on the card picker, then either **Add** the line to configure later or configure it now. Lines added for later show **Configure**; configured lines show **Edit Config** and reopen in their configurator.

**Multi-run group part numbers.** A multi-run group is sold under one readable part number, the same on the schedule, the Desk dialog, the Quotation and the Sales Order. It is the runs' shared configured part number up to the length, then the total of all runs (inches; square feet with `SF` for LED Sheet areas), then `GRP(` and four characters of the group's build hash `)`. Example: `ILL-SH01-HD-DR-30-HO-FR-SM-WH-144.0-GRP(A1B2)`. The code only grows past four characters if another group already holds it. Lines quoted under an older number keep it.

| Category | Template | Configurator | Notes |
|---|---|---|---|
| Linear fixtures | ilL-Fixture-Template | `/portal/configure` | Unchanged |
| LED Tape, COB Tape, LED Neon | ilL-Tape-Neon-Template | `category=LED Tape` / `LED Neon` | Configured Item names start with the template name |
| LED Sheet | ilL-LED-Sheet-Template | `category=LED Sheet` | When no approved supply fits (or it was retired), any active constant-voltage catalog supply at the sheet's voltage that can carry a panel is used, with as many supplies as the coverage needs |
| Extrusion Kits | ilL-Extrusion-Kit-Template | `category=Extrusion Kit` | Endcap style and color are not choices: the finish picks the endcap color (ilL-Rel-Finish Endcap Color) and the kit takes that color's solid and feed-through endcaps in the template's quantities (2 and 2 by default) |
| Power Supplies / Drivers | ilL-Driver-Template | `category=Driver` | The part number is the ilL-Spec-Driver ID. Choosing an existing line fills in its fixture type, location, quantity and notes |

A power supply line added from its template but not yet configured blocks the schedule from going **Ready**, like any other unconfigured line. Schedule and Sales Order lines for kits, power supplies and tape/neon lead with the template name.

### Quotation / Sales Order and schedule stay in sync

A draft Quotation or Sales Order linked to a Fixture Schedule (its **Fixture Schedule** field) and that schedule keep the same lines while the schedule is DRAFT or READY and not locked:

- **Saving the Quotation / Sales Order** updates the schedule. A stock Item row added by hand becomes an accessory line, and a configured row becomes its configured line. A line is removed once its last row is deleted. Quantity, Section / Room, Fixture Type and notes edits on a one-row line carry over, and so does a changed accessory Item. Freight, services and other non-stock rows stay on the document only. Linking an existing document to a schedule brings its rows along the same way.
- **Saving the schedule**, in the portal or in Desk, updates every other draft Quotation / Sales Order linked to it. New lines get rows priced the same way **Get Items From → Fixture Schedule** prices them. Removed lines lose their rows, and a reconfigured line's rows are replaced. Quantity changes scale the line's rows. Rate, discount and taxes on existing rows are never changed.
- Included power supplies follow their fixture line. Deleting a fixture row also removes its supply rows and lines.
- Submitted, cancelled and amended documents are never touched. Neither is a schedule that is QUOTED, ordered or locked. Use **Create New Version** on the schedule to keep editing. Changing the schedule after an offer is issued still makes that offer stale, so Sales must issue an updated one.
- If the schedule cannot take a change, the document still saves. An orange alert names the schedule, and the Error Log has the reason.

The retired `PS-UNIV-24V-100W-IP66` driver spec is removed by a one-time patch on deploy. Pinned LED Sheet builds keep their driver Item and snapshot, so existing orders and receipts are unaffected; any reference the patch does not recognise is logged and the spec is left in place.

## Spec submittal packets

Schedule packets fill each line's spec submittal from the template's submittal mappings: fixtures, tape/neon and LED sheets as before, extrusion kits from **ilL-Kit-Submittal-Mapping** (template, resolved profile/lens/accessory specs, selected options and the schedule line) and power supplies from the driver template's **ilL-Driver-Submittal-Mapping** for the exact variant (which can also read the schedule, project and line).

A packet no longer fails on one bad line:

- A template with no usable spec submittal uses its spec sheet instead. A template with neither is left out.
- Missing or unmapped PDF fields are left blank.
- Each of these is a warning, kept on the packet manifest and shown when the packet finishes. Read the warnings before sending the packet and fix the template or mapping in Desk.

## Catalog Studio operations

Open [Catalog Studio](https://illumenatelighting.v.frappe.cloud/catalog-studio), the
**Catalog Studio** workspace shortcut, **Edit in Catalog Studio** on a catalog record (form button,
or Actions on ticked list rows), or the **Catalog** tab of the Command Center
(`/command-center#catalog`, the same Studio embedded, with **Open full screen**). The old
`/catalog-builder` address redirects here; the Catalog Builder, its standalone Vercel app and the
CSV command-line tool were retired in phase 4 of the
[Catalog Studio PDR](CATALOG_STUDIO_PDR_2026_12.md). Use an enabled System User with **ilL Catalog
Publisher**; System Manager and Administrator can also use it. User assignments are
explicit. Kevin Yong Min Schern is the owner's intended Publisher for staging and
production; match the exact User account and record the assignment in the
[rollout checklist](CATALOG_BUILDER_ROLLOUT.md) before granting it.

1. Open the records to change, or add new ones: **Recipes** for a whole product from a starter
   or example, **Clone family…** on a template or website product, or **+** beside a DocType.
   Every edit saves to a changeset (`ilL-Catalog-Changeset`) on the server and is checked
   against ERPNext as you type. The shipped recipes carry example values; review engineering
   values before applying.
2. **Review & apply** lists every change, old → new, and flags published website products.
   **Dry run** saves everything and rolls it back, writing a receipt. A field someone changed in
   the Desk after you opened the record shows as a conflict to resolve.
3. **Apply** checks everything again and saves all changes in one transaction, or none.
   Records are created, updated, renamed (System Managers only) or deactivated, never deleted.
   Changesets over 150 changes apply in the background on the `long` queue, with progress.
4. Read the results and the receipt (`ilL-Catalog-Import`, Mode Apply). Verify the product in its
   configurator, including relevant variants, components, physical dimensions and pricing. An
   apply alone does not prove engineering readiness.
5. Run **Readiness and Publication** separately from **Next steps**. Complete Engineering and
   Channel preflight, approve/stage, then publish the inspected revision using the
   [publication runbook](B2B_PUBLICATION_RUNBOOK.md). Apply does not publish.
6. To undo an applied changeset, **Revert…** builds a new draft with the inverse changes; review
   and apply it. It restores records only: attached images and website publishes stay.

Changesets are private to their owner until shared (**Share**: view or edit, optionally assigned);
System Managers see all. Use **Export / import a file…** to move a changeset as YAML, or to bring
in a Catalog Builder catalog file.

Extrusion kits are authored end to end in the Studio: the kit recipes include their
maps, Kit Submittal Mappings and specs after the template, **Generate rows** has
kit profile, lens, endcap and mounting map presets plus a preset that copies
another template's submittal mappings, and a configurable Extrusion Kit product
must name its kit template. The kit template has its own **Image**, which leads
the portal kit cards. ilL-Spec-Driver has a **Channel Code** beside Form Code, and
Dimming Protocol offers TOUCH, APP, BLE, WIFI, ARTNET and SACN.

If an apply response is lost, open the changeset again: an applied changeset shows Applied with
its receipt, and a background apply shows its progress. The browser never retries a POST
automatically. Reload and log in again for session/CSRF failures. For a busy-site refusal
("Another changeset is being applied"), wait for the other run to finish, then apply again.

The catalog migration grants create/write/import on the schema's parent DocTypes:
Item, Item Attribute, Item Group, UOM, Brand, Item Price; product Attributes,
Specifications, relationship maps, submittal mappings, templates, and Webflow
Product/Category. Supplier, Price List, and Currency are read/select only. Catalog
Publishers receive read-only **ilL-Catalog-Import** receipts and cannot create, edit,
or delete them in Desk. They create and edit their own **ilL-Catalog-Changeset** and
**ilL-Catalog-Recipe** records; private tracebacks are System Manager-only. Permissions
on individual records and fields still apply. Confirm this matrix as a non-admin
Publisher on staging after migration.

## Product Finder operations

Assign `ilL Product Finder Manager` explicitly and confirm the `finder` capability in the role audit. Sales Review and Engineering also have Finder editing/verification access. Dealer users never edit questions or verification decisions.

Edit **ilL-Finder-Question** and its active options, images/swatches, conditions and value maps; use **Preview matches** to see live products before enabling content. The portal `?preview=1` includes draft questions only for authorized staff. Published client definitions omit private matching metadata. **Product Finder Coverage** identifies missing value maps and unmapped product facts. Unknown facts follow the question's Verify/Exclude/Include policy; Verify is the default.

Run **Catalog Configurability** Preview, inspect changes, then Apply safe repairs. Confirm Linear Fixture, Tape, Neon, Sheet, Kit, Driver and Controller products intended for configuration have active correct template links and an `ok` result. Kit backlinks are populated by the deployment patch.

The **Product verification** queue includes Requested, Under Review and Information Needed. Open a request, assign a reviewer, start review, request more information through the portal conversation, and record a resolution before Verified or Not Feasible. Decisions update only verification metadata on linked schedule lines, including locked historical versions, and advance the schedule revision. They notify the requester and add a conversation event. The default due date is two business days. Removed/replaced lines cancel requests with no remaining referenced lines. Matching verified reasons can be reused for the same product/session.

In **Product Finder Settings**, the default verification gate is **Before quote is issued and order is placed**. Alternatives are **Before order only** and **Warning only**. Pending and Not Feasible lines are subject to the gate; quote requests remain available. If verification changes an already frozen quote snapshot, review/regenerate it before issuing.

Enable Portal only after mapping and data checks. Public is separate: allowlist each Brand, set its HTTPS Webflow Site URL, and confirm enabled publication targets have Synced state and collection slugs. Guest responses contain no prices, stock or Item identifiers. Session retention defaults to 30 days for portal users; unclaimed public sessions expire at seven days and are removed after the additional 30-day retention period.
