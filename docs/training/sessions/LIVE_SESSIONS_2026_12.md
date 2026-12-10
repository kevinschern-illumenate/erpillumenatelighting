# Command Center Training: Four Live Sessions

7 Dec 2026 · Kevin Schern

Shared copy in Claude Docs: [Command Center Training: Four Live Sessions](https://claude.ai/artifact/QvHYwJEP7ptoEFVb2JeNbQ). Keep the two in step. The documentation outline in this folder (modules 01 to 13) is left as it is; this file only points at its screenshot prompts.

## How to run these four sessions

Four 60-minute sessions follow one job from the first drawing request to the last payment, so Jay, Charlotte, Ryan and Reigine all see every hand-off. Each person drives their own step on staging; the others watch and ask.

The screenshots come from the documentation outline ([ilLumenate Staff Training Outline](https://claude.ai/artifact/FaKD1XWDgfwxqFn9kouLEx), `docs/training/01_…13_*.md`). Every **SS-xx-yy** ID below is a prompt in that outline: module `xx`, prompt `yy`. Pull the image and caption from there. Prompts marked **LS-nn** are new: they cover features merged after the outline was written (23 Nov to 7 Dec), so nothing exists for them yet.

### Who is in the room

| Person | Owns day to day | Drives in |
| --- | --- | --- |
| Jay | Sales calls, standard quotes, dealer relationships; drawings and system design review with Kevin | Sessions 1 and 2 |
| Charlotte | Invoicing, payments, AP/AR, QuickBooks; the Accounts-role queues in Portal Operations | Session 4 (money); watches 2 and 3 |
| Ryan | Production, warehouse, shipping, purchasing, vendors | Session 3 |
| Reigine | Branding, sales documents, eblasts, spec sheet layout | Session 4 (catalog and spec sheets); print formats in Session 2 |
| Kevin | Systems administrator; drawings and design review | Runs every session |

### The four sessions

| Day | Session | The question it answers | Main driver |
| --- | --- | --- | --- |
| 1 | One system, one job: the map and design | Where does work live, and how does a project become a reviewed design? | Jay |
| 2 | Quote to order | How does a design become a priced quote, then an approved Sales Order? | Jay |
| 3 | Build, buy and ship | How does an order get its parts, get built and leave the building? | Ryan |
| 4 | Money, catalog and the connected apps | How do we bill, pay, publish products, and know when something is broken? | Charlotte, Reigine |

Every session has the same shape: 5 minutes of recap, four or five timed segments, a hands-on round on staging, and 5 minutes of check questions. Timings add up to 60 minutes. Cut the segments marked **(stretch)** if you run long.

### Before Day 1

- [ ] Deploy current `main` (7 Dec, PR #561) to staging, so the Availability section, Labels tab and the other new features in the last section are there to show.
- [ ] Confirm each person can sign in to staging with their own roles, plus the training users (`training.*@example.com`) for role-switch demos.
- [ ] Open the staging training records: the training dealer project and schedule, its quote request, Quotation, Sales Order, Work Orders, RFQ PUR-RFQ-2026-00001, inbound shipment and draft bill.
- [ ] Remind everyone that staging email really sends. Never type a real customer or supplier address on staging; use kevin@schern or kevins@cascadeintegration if a send must be tested.
- [ ] Capture the **LS-nn** prompts listed in each session (the last section lists them all).
- [ ] Decide the open items that change what you teach: the company holiday list, the Portal routing table, the landed-cost basis, and whether Reigine sends supplier email from the purchasing mailbox.

### The rule everyone leaves with

Work it out from the screen, the record's timeline and the documentation first. Ask Kevin for **issues** (an error the troubleshooting tables don't cover, data that looks wrong, a refused permission) and **weird things** (an integration that didn't fire, a number that moved by itself). Session 4 ends with how to report one.

## Session 1 · Day 1: One system, one job (the map and design)

By the end of Day 1 everyone can find any job in the Command Center, say who owns each step, and follow a project from a dealer's schedule to an approved drawing. Jay drives the design half.

Source modules: 01 (Command Center orientation), 02 (Design, tickets and tasks), 10 (Portal Operations).

| Time | Segment | Who drives | Screens to show |
| --- | --- | --- | --- |
| 0:00–0:05 | Why we're here; staging rules | Kevin | none |
| 0:05–0:15 | The map: five places work lives, and who owns which step | Kevin | SS-01-01, SS-01-02, SS-01-03, SS-01-04, SS-10-01 |
| 0:15–0:25 | Command Center tour | Kevin, then each person finds their own tab | SS-01-05, SS-01-07, SS-01-10, SS-01-11, SS-01-15, SS-01-16, SS-01-50, LS-02 |
| 0:25–0:38 | Design: project, schedule, configurators, Design board, drawing requests | Jay | SS-02-01, SS-02-02, SS-02-06, SS-02-08, LS-03, LS-04, SS-02-10, LS-01, SS-02-12, SS-02-13, SS-02-15, SS-02-63 |
| 0:38–0:48 | Drawing to quote: AutoCAD, Import Drawing, System Designer, review | Jay with Kevin | SS-02-72, SS-02-26, LS-05, LS-06, LS-07, LS-08, LS-09, SS-02-19, SS-02-20, SS-02-21, SS-02-16, SS-02-17 |
| 0:48–0:55 | Inbox and tickets (stretch: trim to 3 min) | Kevin | SS-02-30, SS-02-31, SS-02-32, SS-02-27 |
| 0:55–1:00 | Check questions and homework | Kevin | none |

### 0:00 Why we're here

- Goal of the four days: nobody needs to ask Kevin how something works, only about issues and weird things.
- Staging (stagingillumenate) is the practice site. Production is the real one. Do every exercise on staging.
- Email on staging really sends. Never type a real customer or supplier address there.
- Each record keeps a timeline. If you want to know who changed something and when, read the timeline first.

### 0:05 The map

Show the five places in this order, one screenshot each:

1. **ERPNext desk** (SS-01-02): the records themselves (Quotations, Sales Orders, Work Orders, POs, invoices).
2. **Command Center** (SS-01-01): the boards that sit over those records, with a tab per stage.
3. **Dealer portal** (SS-01-03): what a dealer sees: projects, schedules, quotes, orders, shipments, invoices.
4. **Helpdesk** (SS-01-04): customer tickets.
5. **Portal Operations** (SS-10-01): the work queues (things waiting on a person, with due dates).

Then walk the hand-off diagram below. Point at each person's box and name what they own.

```mermaid
flowchart LR
  K["Kevin: systems administrator, drawings and design review, issues and weird things"]
  D["Design<br/>Jay with Kevin"] --> Q["Quote<br/>Jay"] --> O["Order<br/>Jay, approver"] --> B["Build<br/>Ryan"] --> S["Ship<br/>Ryan"]
  BY["Buy<br/>Ryan"] -- parts --> B
  S -- delivered --> M["Bill and pay<br/>Charlotte"]
  BY --> M
  R["Reigine: spec sheets, print formats, email templates, website"] --> D
  R --> Q
```

Ryan owns three steps in a row (buy, build, ship); Charlotte's step is the only one fed by two others: receipts from purchasing and deliveries from shipping.

### 0:15 Command Center tour

- Tab bar dots and counts (SS-01-05): a dot means something is waiting in that tab.
- Pipeline stepper (SS-01-07): Design → Quotes → Sales orders → Manufacturing → Shipping → Service.
- Side sheet (SS-01-10): edit a record without leaving the board. Every save writes a "Command Center:" comment on the record's timeline (SS-01-11).
- Tasks and saved views (SS-01-15, SS-01-16): filter to My items, then save the view.
- **New: project tasks sort** in both Board and List (LS-02). Show sorting by due date, then by owner.
- Hands-on (2 min): each person opens the tab they own and says one thing waiting there.

### 0:25 Design

- A dealer (or staff) creates a project and fixture schedule on the portal (SS-02-01, SS-02-02).
- Fixture lines come from the configurators (SS-02-06, SS-02-08).
  - **New: Tape and Neon configurator steps now follow the fixture template's own steps**, numbered 1 to 10 with no gaps, and Neon has no Lens step (LS-03).
  - **New: DC-Jack leaders** can be chosen on LED Tape, COB Tape and LED Neon. Any leader length works: a 24" length uses the stocked pigtail, any other length is wire plus a jack (LS-04).
- **Design board** (SS-02-10). **New: columns are a fixed height, each scrolls on its own, and each has a search box** that filters its cards by every word typed (LS-01).
- **Drawing requests** (SS-02-12, SS-02-13, SS-02-15). The SLA clock counts **weekday hours only and skips company holidays** (SS-02-63 shows where the holiday list lives). The company holiday list is still unset; say so.
- Jay's line to rehearse: "A drawing request is due in N working hours, so a Friday afternoon request is due Tuesday, not Monday."

### 0:38 Drawing to quote (Jay and Kevin)

- AutoCAD toolkit: draw with `ILSTYLE`, `ILTAPE`, `ILROOM`, `ILCAB`, `ILPSU`; check with `ILCHECK`; package with `ILQUOTE`. The portal's **Import Drawing** builds every run through the configurators (SS-02-72, SS-02-26).
- **New since 23 Nov** (show the screens, keep each to a sentence):
  - **Multi-run groups** (`ILGROUP`, `ILSTACK`) import as one group line with one readable part number ending `GRP(xxxx)` (LS-05).
  - **Custom styles** without a template, and **real-size cabinets** you can resize and fill.
  - **Other-manufacturer fixture types**: drawn types import as one specification line per type, counted from the drawn instances, and can be saved to the **fixture type library** (LS-06, LS-07).
  - **Kit + tape styles** built from the catalog; open kit options (finish, lens, mounting) are asked on import.
  - **Save styles from AutoCAD** on the portal Resources page, with a readiness banner, and the **CAD Catalog Readiness** report listing template gaps that switch AutoCAD features off (LS-08, LS-09).
- System Designer: runs step, Finish step with checks, reviewer mode with Approved / Changes Requested (SS-02-19, SS-02-20, SS-02-21).
- Drawing approval gates manufacturing: a Work Order cannot be submitted while its drawing is on hold (SS-02-16, SS-02-17). Ryan will see this again on Day 3.

### 0:48 Inbox and tickets

- Inbox views: Routing, Needs a reply, All tickets (SS-02-30, SS-02-31).
- Link a ticket to its quotation or order so the next person finds the history (SS-02-32, SS-02-27).

### Hands-on round (fold into the segments above)

| Person | Do this on staging |
| --- | --- |
| Jay | Add one LED Tape line with a DC-Jack leader to the training schedule; open the Design board and find the project with the column search. |
| Charlotte | Open Portal Operations and name the two Accounting queues. |
| Ryan | Find the training Sales Order from the Command Center search; open its side sheet. |
| Reigine | Open the training schedule on the portal as the dealer would see it; note what a dealer sees on a spec sheet link. |

### Check questions

1. Where would you look to see who changed a Sales Order's ship date yesterday?
2. A dealer asks for a drawing at 3 pm Friday with a 16-hour SLA. When is it due?
3. What does a dot on a Command Center tab mean?
4. Why can't Ryan submit a Work Order for a line whose drawing is on hold?
5. What happens to a 24" DC-Jack leader versus a 40" one?

**Homework:** read Module 01 and your own module's "What you see" lists before Day 2.

## Session 2 · Day 2: Quote to order

By the end of Day 2 everyone can turn a schedule into a priced, printed and sent Quotation, and take a dealer's acceptance through to a submitted Sales Order. Jay drives; Reigine owns the print formats and email templates; Charlotte watches the payment schedule.

Source modules: 03 (Quotes), 04 (Sales orders), 10 (Portal Operations queues).

| Time | Segment | Who drives | Screens to show |
| --- | --- | --- | --- |
| 0:00–0:05 | Recap of Day 1; today's job | Kevin | SS-01-07 |
| 0:05–0:15 | Quote requests: from a dealer, or raised by staff | Jay | SS-03-04, SS-03-32, SS-03-33, SS-03-05, SS-03-38, SS-03-09, SS-03-06, LS-12 |
| 0:15–0:25 | Building the Quotation: configured rows, power, availability | Jay | SS-03-11, SS-03-13, SS-03-14, SS-03-16, SS-03-17, SS-03-45, LS-10, LS-11 |
| 0:25–0:32 | Pricing and print formats | Jay, then Reigine | SS-03-22, SS-03-23, SS-03-24, SS-03-59, SS-03-60, LS-13, LS-14, LS-15 |
| 0:32–0:38 | Sending and follow-up | Reigine | SS-03-25, SS-03-61, LS-16, LS-17, SS-03-26, SS-03-64 |
| 0:38–0:50 | Acceptance to Sales Order | Jay | SS-03-28, SS-03-29, SS-04-04, SS-04-25, SS-04-06, SS-04-07, LS-18, LS-19, SS-04-08, SS-04-16, LS-20 |
| 0:50–0:55 | The order after submit: stage, holds, changes, availability | Kevin | SS-04-10, SS-04-13, SS-04-14, SS-04-21, LS-21, LS-22, LS-23 |
| 0:55–1:00 | Check questions | Kevin | none |

### 0:05 Quote requests

- A dealer clicks **Request quote** on a ready schedule (SS-03-04). Staff can raise one for a dealer from the desk schedule: **Actions → Request Quote for Dealer** (SS-03-32, SS-03-33). The request notes who raised it.
- The request lands in Portal Operations → Sales (SS-03-09) and in the quote request list (SS-03-38).
- **Prepare Quotation** creates the draft Quotation from the schedule (SS-03-05, SS-03-06).
  - **New (7 Dec): configured fixture and accessory rows now arrive priced.** Before this fix they landed at 0.00 (LS-12). Still check every rate before sending.

### 0:15 Building the Quotation

- Configure & Add Fixture: project and schedule, line details, configure with price preview (SS-03-11, SS-03-13, SS-03-14).
- Get Items From → Fixture Schedule, and the verification warning for unverified lines (SS-03-16, SS-03-17).
- **New: Power Summary shows configured builds**: voltage, W/ft, max run, length and load for every configured fixture, tape, neon, sheet or group row. The print's connected-load total uses the same numbers (LS-10).
- **New: Availability section under the items** (LS-11). On a quote the basis defaults to **This document only**.

| Line status | What it means for the dealer |
| --- | --- |
| Ship from stock | The finished item is free in Stores or Finished Goods |
| Ready to build | Every part is free; only assembly is left |
| In production | A started Work Order covers it |
| Waiting on parts | Missing parts are on a PO; the ETA is when the last one lands |
| Requested, not ordered | Missing parts are only on a Material Request |
| No supply | Nothing covers the missing parts |
| Not stocked | Nothing on the line keeps stock |

- Expand a line (▸) to see each part: needed, on hand, free, short, and the PO, MR or Work Order covering it. "Overdue" means a PO's ETA has passed.
- Jay's line to rehearse: "Ready to build means we hold every part; add the build days before you promise a ship date."

### 0:25 Pricing and print formats

- The dealer's tier is the Customer Group; Pricing Rules apply the discount (SS-03-22, SS-03-23).
- Print formats (SS-03-24, SS-03-59, SS-03-60): ilL Quotation (dealer net) and ilL Quotation - MSRP.
- **New formats** (Reigine owns their look):
  - **ilL Quotation Image** and **Image - MSRP**: the same quotes with item images (LS-13). In the print picker they appear under their raw names, ill\_quotation\_image and ill\_quotation\_image\_\_msrp; Reigine should know both names until they are renamed.
  - **ilL Quotation - MSRP - Lot** (with and without images): lines show quantities only; the bottom shows one Lot price, then discount, shipping, tax and grand total (LS-14). Use it when line prices must not be shown.
  - **ilL Fixture Schedule - MSRP** now prints (the "No template found" error is fixed) (LS-15).

### 0:32 Sending and follow-up

- Email composer with the PDF attached, then pick a template (SS-03-25, SS-03-61).
- **New: templates no longer carry a sign-off.** Your own ERPNext email signature signs the email, so everyone sets one under User → Email Signature today (LS-16). Reigine owns the standard signature layout.
- **New: replies come back to the mailbox that sent the email.** A quote sent from sales@ gets replies at sales@, and a PO from purchasing@ gets replies at purchasing@, not info@ (LS-17).
- Follow-up: Portal Operations → Offers expiring soon (SS-03-26, SS-03-64).

### 0:38 Acceptance to Sales Order

- The dealer accepts the offer with a requested delivery date and PO number (SS-03-28, SS-03-29).
- Staff open the draft SO and use **Review order request** (SS-04-04, SS-04-25). The SO cannot be submitted until the buyer acknowledges the current revision (SS-04-06, SS-04-07).
- **New: Approve on buyer's behalf** (ilL Order Approver or System Manager), for a buyer who accepted by email, phone or signed PO (LS-18).
  - Enter how they accepted. One step records their acceptance in your name and submits the SO.
  - The reason is kept in the request's Decisions (`STAFF_ACKNOWLEDGED`) and on the SO timeline (LS-19).
  - The buyer sees "ilLumenate accepted on your behalf" (without the reason), then the normal approval email and acknowledgement PDF (SS-04-08).
  - If the request says Information needed, use Review order request → Start review first.
- Payment schedule with a deposit row (SS-04-16). **New: due dates that fall before the order date now move forward automatically**, so "Due Date cannot be before Posting Date" no longer blocks quote-to-order (LS-20). Charlotte: check the moved rows still match the agreed terms.

### 0:50 After submit

- Stage pill, Waiting On and Stage Detail on the SO (SS-04-13); hold reasons move the stage (SS-04-14).
- Dealer change and cancellation requests (SS-04-21).
- **New: Availability on the Sales Order** defaults to **After open orders**: parts go to open orders by ship date first, so stock promised to an earlier order is not counted twice (LS-21).
  - **Request missing materials** opens ERPNext's Request for Raw Materials for parts nobody is supplying. Ryan picks this up on Day 3.
  - Each open order shows "Parts: …" on its dashboard (LS-23), refreshed every 15 minutes, and the **Order Buildability** report lists every open line by status (LS-22).

### Hands-on round

| Person | Do this on staging |
| --- | --- |
| Jay | Raise a quote request for the training dealer, Prepare Quotation, and check every rate and the Availability section. |
| Reigine | Print the training Quotation in ilL Quotation Image and MSRP - Lot; set your email signature. |
| Charlotte | Open the training SO's payment schedule and explain each row. |
| Ryan | Open Order Buildability and find the training order's status. |

### Check questions

1. A dealer phones to accept. What do you click, and what does the dealer see?
2. When would you print MSRP - Lot instead of MSRP?
3. What is the difference between "Ready to build" and "Ship from stock"?
4. Why might the same part show as free on a quote but short on the Sales Order?
5. Where does a supplier's reply to a PO land now?

## Session 3 · Day 3: Build, buy and ship

By the end of Day 3 everyone can tell why an order is or isn't building, get its missing parts ordered and received, and ship it with tracking the dealer can see. Ryan drives; Charlotte watches the receipts and bills that feed Day 4.

Source modules: 05 (Manufacturing), 07 (Purchasing and receiving), 06 (Shipping, delivery notes and tracking).

| Time | Segment | Who drives | Screens to show |
| --- | --- | --- | --- |
| 0:00–0:05 | Recap of Day 2; today's job | Kevin | SS-04-13 |
| 0:05–0:15 | Sales Order to Work Orders, travelers, start and finish | Ryan | SS-05-01, SS-05-02, SS-05-05, SS-05-24, LS-24, LS-25, SS-05-08, SS-05-09, SS-05-11 |
| 0:15–0:23 | Why an order is waiting: Schedule board, shortages, availability | Ryan with Kevin | SS-05-13, SS-05-14, SS-05-36, LS-26, LS-27, LS-21 |
| 0:23–0:28 | Labels and Reel count (stretch: show one screen each) | Ryan | LS-31, LS-28, LS-29, LS-30, SS-05-44 |
| 0:28–0:42 | Purchasing: shortage to PO to receipt | Ryan | SS-07-01, SS-07-04, LS-33, LS-32, SS-07-07, SS-07-08, SS-07-09, SS-07-11, SS-07-12, SS-07-14, SS-07-16, SS-07-50, SS-07-17, SS-07-20, SS-07-22 |
| 0:42–0:55 | Shipping: pick, pack, deliver, track | Ryan | SS-06-01, SS-06-02, SS-06-04, SS-06-05, SS-06-07, SS-06-08, SS-06-09, SS-06-14, SS-06-16, SS-06-21, SS-06-22, SS-06-27, LS-34 |
| 0:55–1:00 | Check questions | Kevin | none |

### 0:05 Sales Order to Work Orders

- Submitting an SO creates draft Work Orders with a pinned BOM and the traveler in the remarks (SS-05-01, SS-05-02).
- The Manufacturing **Flow** tab is Ryan's home screen (SS-05-05). Filter Submitted sales orders to Needs work orders (SS-05-24).
- **New: orders with build lines that have no Work Order are flagged.** Before, an order with one line's Work Order done and another line missing one looked ready to ship. Now any such line makes the order Pend-Prod, with the stage **Needs Work Orders** and "N build line(s) without a Work Order" (LS-24). The Command Center queue names the lines: "Needs a work order: …" (LS-25).
- Traveler print, Start (material transfer), QC fields, Finish (manufacture entry) (SS-05-08, SS-05-09, SS-05-11).
- Reminder from Day 1: a drawing hold blocks Work Order submit.

### 0:15 Why an order is waiting

- Schedule board and order queue (SS-05-13, SS-05-14); Waiting for parts table (SS-05-36).
- **New: two rules for "Waiting for parts"**, chosen in ilL-Production-Settings → Availability → **Production Board Shortages** (LS-26).

| Setting | What drives Waiting for parts | Status today |
| --- | --- | --- |
| Current (default) | The existing shortage check on build lines | In use |
| Availability engine | The same rule as the Availability section; also checks stock lines and kits | Off; compare first |

- Under the Availability engine, an order with nothing left to build but short stock shows **Waiting for parts** instead of Pend-Ship. On production data that moves 8 orders today.
- Before switching, read the **Production Board Comparison** report daily for a week (LS-27). Switching back is instant. Ryan owns this check; agree a start date in the session.
- Same settings section: the Availability warehouses (Stores and Finished Goods), **Build Days After Parts** (3) and the portal switches shown at 0:42.
- Recap the Availability section from Day 2 on the training SO (LS-21): Ryan reads it before promising a ship date.

### 0:23 Labels and Reel count (new)

Two Manufacturing tabs for the warehouse PC, hidden until their flag is on in ilL-Production-Settings (SS-05-44).

- **Labels** (LS-28): one card per printer roll. The Dymo keeps 1.5 × 2.5, the Rollo keeps 4 × 6, so rolls are never swapped. Each card shows the queued count, work orders, earliest ship-by, **Print** and **Test print**.
  - Print moves the batch to Sent and shows the printer, paper, no margins and 100% scale in large type. If the printer differs from the last batch, it first says "Switch the printer to …" (LS-29).
  - A banner asks about batches still unconfirmed after 2 hours.
  - From a Sales Order, **Open label queue** lands on Labels filtered to that order (LS-31).
- **Reel count** (LS-30): one scan box that keeps focus. Scan tag → item → length (Full, feet + inches, or Weigh in grams) → scrap check → shelf. **Count summary** highlights differences; Stock Managers can draft a stock reconciliation per warehouse.
- Confirm in the session whether both flags are on in production yet.

### 0:28 Purchasing: shortage to PO to receipt

- Purchasing Overview with its flow strip (SS-07-01); To order tab, draft one MR for the selected shortages (SS-07-04).
- **New: from a Sales Order's Availability section, Request missing materials** opens ERPNext's Request for Raw Materials, guarded against pinned-BOM mismatches (LS-33).
- **New: Supplier Parts button** now also sits on Material Request, Quotation, Sales Order, Supplier Quotation, Purchase Receipt and Purchase Invoice (LS-32). It edits the Items' supplier part numbers; it uses the document's supplier or asks for one.
- Requests lanes → RFQ → vendor quotes → Accept → draft PO (SS-07-07, SS-07-08, SS-07-09).
- POs: lanes, side sheet tracking fields, desk tracking section (SS-07-11, SS-07-12).
- **Purchasing mailbox:** supplier email always leaves from purchasing@, keeping the sender's name, and replies thread onto the PO (SS-07-14, SS-07-16, SS-07-50). **New: Reply-To now points back at purchasing@**, not info@.
- Inbound shipments, then the draft receipt and a rejected quantity (SS-07-17, SS-07-20, SS-07-22). **Fixed 23 Nov:** Draft bill no longer fails on lapsed PO payment terms. Charlotte picks the bill up on Day 4.

### 0:42 Shipping

- Shipping stage and "Can it go out?" with an At risk reason (SS-06-01, SS-06-02).
- SO → Pick List, ilL Pick List print (SS-06-04, SS-06-05); delivery note with carrier, tracking and on-time review; ilL Delivery Note print (SS-06-07, SS-06-08).
- Shipment and labels (SS-06-09, SS-06-14, SS-06-16). EasyPost label buying is not live; teach it as coming.
- Freight with a PRO number; Will Call (SS-06-21, SS-06-22).
- The dealer's Shipments panel with tracking links (SS-06-27).
- **New (off by default): "Parts expected week of …" labels on dealer schedules** when **Show Build Availability on Portal** is on (LS-34). Dates come from open POs and MRs not tied to a Sales Order, plus a 5-day buffer, rounded to the week. Dealers never see suppliers, PO numbers or other customers.

### Hands-on round

| Person | Do this on staging |
| --- | --- |
| Ryan | On the training SO: read Availability, request the missing materials, find the MR on the Purchasing board, then draft a receipt for the training PO. |
| Jay | Find the training order on the Schedule board and say what it is waiting on. |
| Charlotte | Open the training receipt and find its "Draft bill" button (don't press it until Day 4). |
| Reigine | Print the ilL Pick List and ilL Delivery Note and note any layout issues. |

### Check questions

1. An order shows Pend-Prod / Needs Work Orders but one Work Order is complete. Why?
2. What would change on the board if we switch to the Availability engine?
3. A supplier replies to a PO email. Where does the reply land, and where does it show?
4. Which printer does a 4 × 6 label go to?
5. What does a dealer see about parts on their schedule, and what never shows?

## Session 4 · Day 4: Money, catalog and the connected apps

By the end of Day 4 everyone can follow the money from vendor bill to customer payment, knows how a product reaches the website and spec sheet, and can tell a broken integration from a slow one. Charlotte drives the money half, Reigine the catalog half, and the session closes with a full-job capstone.

Source modules: 08 (Vendor bills, payments and landed cost), 09 (Invoicing, receivables and finance), 11 (Catalog, products and publishing), 13 (Integrations).

| Time | Segment | Who drives | Screens to show |
| --- | --- | --- | --- |
| 0:00–0:03 | Recap of Day 3 | Kevin | none |
| 0:03–0:12 | Paying vendors: bills, broker bills, landed cost, QuickBooks | Charlotte | SS-08-03, SS-08-02, SS-08-01, SS-08-18, SS-08-04, SS-08-05, SS-08-06, SS-08-12, SS-08-13, SS-08-14 |
| 0:12–0:20 | Getting paid: invoice, payment, receivables, Accounting queues | Charlotte | SS-09-01, SS-09-02, SS-09-03, SS-09-06, SS-09-07, SS-09-09, SS-09-10, SS-09-37, SS-08-26 |
| 0:20–0:33 | Products, spec sheets and the website | Reigine | SS-11-02, SS-11-08, SS-11-09, SS-11-41, LS-35, LS-36, LS-37, LS-38, LS-39, LS-40, SS-11-10, SS-11-48, SS-11-46 |
| 0:33–0:41 | The connected apps and how to spot a failure | Kevin | SS-13-01, SS-13-02, SS-13-18, SS-13-19, SS-13-25, SS-13-12, SS-13-13, SS-13-39, LS-41 |
| 0:41–0:53 | Capstone: one job end to end, each person drives their step | Everyone | the training records |
| 0:53–1:00 | When to ask Kevin, and how | Kevin | none |

### 0:03 Paying vendors (Charlotte)

- From the receipt Ryan made on Day 3: **Draft bill** (SS-08-03, SS-08-02), then the Bills tab lanes with QuickBooks and 3-way match chips (SS-08-01, SS-08-18).
- Broker bills use the DUTY and BROKERAGE service items and link to the inbound shipment's cost lines (SS-08-04, SS-08-05).
- A submitted bill gets its QuickBooks id (SS-08-06). The "Bills not in QuickBooks" queue stays hidden until QuickBooks bill sync is configured (SS-08-26); say so.
- Landed cost: needs-voucher list, draft voucher, and the mixed-basis refusal (SS-08-12, SS-08-13, SS-08-14).
  - Open decision: which basis (By qty or By value) is the rule. Until it is set, Charlotte asks before submitting a voucher.
  - Known gap: an empty actual cost is read as $0 billed. Check every cost line has its actual before the voucher.

### 0:12 Getting paid (Charlotte)

- Delivery note → Create → Sales Invoice (SS-09-01, SS-09-02); the ilL Sales Invoice print with How to pay (SS-09-03).
- The dealer sees invoices on their order page (SS-09-06).
- Customer payments come in from QuickBooks as Payment Entries (SS-09-07).
- Finance tab and Accounts Receivable ageing (SS-09-09, SS-09-10).
- **Portal Operations → Accounting** belongs to the Accounts roles: **New customers to set up** and **Bills not in QuickBooks** (SS-09-37). Dealer account applications stay with Sales and Support.
- Reminder from Day 2: SO payment due dates that fell before the order date now move forward on their own. If a dealer questions a due date, check the payment schedule first.

### 0:20 Products, spec sheets and the website (Reigine)

- A fixture template and its buttons; Generate Spec; the stable spec sheet link (SS-11-02, SS-11-08, SS-11-09, SS-11-41).
- **New spec sheet content since 23 Nov** (Reigine checks the layout of each):
  - **Configured highlights** for Linear Fixtures, and for LED and COB Tape, with new PCB Mounting and Finish rows (LS-35, LS-36). Louvered lenses highlight their own row and column; Tunable White and RGB+TW gradient lines show.
  - **Controller spec sheets**: series block from the template's Series, calculated spec rows, scenes and protocol channels, dimension drawings side by side (LS-37). An unset operating temperature prints no row.
  - **Product overview image** at its natural size, and a **Wiring Diagram** section in the Spec Gallery, one item per gallery row (LS-38).
  - **SVG files** can now be uploaded to image fields.
  - The footer star is drawn as an image, so it prints in every PDF.
  - **New (10 Dec): spec submittal packets use these generated sheets**, filled with each line's configuration (radios, code boxes, length, feeds, highlights). A sheet made before a template's options changed is listed as stale by Submittal Readiness (`readiness`) and can be regenerated in bulk; field names on the sheet are a contract (`docs/SPEC_SHEET_FORM_CONTRACT.md`), so tell Kevin before renaming one.
- **Templates and Webflow:** the template sidebar links to its Webflow Product, which shows the Product Name under its ID (LS-39). The **Fixture Readiness** report lists what a template still needs (LS-40).
- Publishing: readiness panel, Sync to Webflow, Publication History (SS-11-10, SS-11-48, SS-11-46).
  - **New: a Webflow Draft product now publishes with Hidden From Public on**, so it can be checked on the site before going live.
  - **New:** spec sheet links on the website use one base address, so links stay stable; duplicate compatible products are blocked.
- **Email templates** (Reigine owns the branding): templates end without a sign-off, and the editor now warns when a table won't survive the rich-text composer (LS-41).

### 0:33 The connected apps

| App | What it does for us | Where a failure shows | Live today? |
| --- | --- | --- | --- |
| n8n | Runs the automations (spec sheet + Webflow sync, forms to CRM, QuickBooks payments) | n8n Executions (Kevin); Error Log in ERPNext | Yes |
| Webflow | The public website and product pages | Publication job FAILED; Publication History | Yes |
| QuickBooks Online | The accounting books; payments sync in, bills sync out | ilL-QBO-Sync-Log with Failed rows | Payment sync: Kevin confirms before Day 4; bill push not configured |
| EasyPost | Shipping labels and tracking | Label error banner on the Shipment | Not yet |
| Email accounts (sales@, purchasing@, accounting@, info@) | Sending and threading replies | Email Queue; the record's timeline | Yes |
| Helpdesk and CRM | Tickets; web leads and deals | Ticket list; CRM leads | Yes |

- A change made by an integration shows on the record's timeline under a service user (SS-13-02, SS-13-18).
- Failures land in the Error Log and in the QuickBooks sync log (SS-13-19, SS-13-25).
- Most "ilL -" notifications are switched off on purpose (SS-13-12, SS-13-13); don't switch one on without Kevin.

### 0:41 Capstone

Run the training job once more, end to end, with each person driving their own step on staging and narrating it aloud.

1. **Jay**: add a line to the training schedule, raise a quote request for the dealer, Prepare Quotation, check prices and availability, print MSRP - Lot.
2. **Jay** (as approver, or Kevin): approve the order request on the buyer's behalf, "accepted by phone". Don't send to a real address.
3. **Ryan**: read the SO's Availability, request missing materials, find the MR on the Purchasing board, receive the training PO.
4. **Charlotte**: draft the bill from that receipt, check its match chip, then find where the customer invoice would come from.
5. **Reigine**: open the template behind one line, generate its spec sheet, and check the highlights match the configured line.

### 0:53 When to ask Kevin, and how

| Fix it yourself | Ask Kevin |
| --- | --- |
| A message that names the fix ("Save the Delivery Note first", "Pick a supplier") | An error the module's troubleshooting table doesn't list |
| A value you entered wrong (undo it, the timeline shows the old value) | Numbers that changed and nobody on the timeline changed them |
| A board that looks stale (press Refresh) | "Not permitted" on something your job needs |
| A question about how a screen works (the module's "What you see" list) | An integration that didn't fire (no QuickBooks id, no Webflow update, no reply threaded) |

When you ask, send one message with: what you were doing, the record link, the exact error text, a screenshot, the time, and whether it was staging or production.

### Check questions

1. A vendor bill has no QuickBooks id an hour after submit. Where do you look first?
2. Which basis must every line of one landed cost voucher share?
3. What happens on the website when you sync a product that is still a Webflow Draft?
4. Where would you see that n8n changed a record?
5. Name one thing you will no longer ask Kevin about, and one thing you still will.

## Changes since the outline (23 Nov to 7 Dec) and new screenshots

Thirty-one changes that staff will meet merged after the documentation outline was written; each is taught in the session shown. Pull requests are on `main`; staging needs today's deploy before Day 1.

### Changes and where they are taught

| Merged | Change | PR | Session |
| --- | --- | --- | --- |
| 7 Dec | Component availability on quotes, orders, portal and Production Board (Order Buildability, Production Board Comparison, Needs Work Orders, Waiting for parts on short stock) | #561 | 2, 3 |
| 7 Dec | Prepare Quotation prices configured rows (no more 0.00 rows) | #560 | 2 |
| 7 Dec | ilL Fixture Schedule - MSRP prints again | #548 | 2 |
| 4 Dec | Duplicate compatible products blocked on Webflow Products | #558 | 4 |
| 3–4 Dec | Spec sheets: overview image, Wiring Diagram gallery section, controller dimension drawings, duplicate dimension items removed | #546, #549–#554 | 4 |
| 3 Dec | Controller templates: calculated spec rows, scenes, protocol channels; Series code sent to Webflow | #543, #555, #556 | 4 |
| 3 Dec | Runs group onto shared power supply outputs by default | #545 | 1 |
| 3 Dec | MSRP - Lot quotation print formats | #548 | 2 |
| 2 Dec | SVG uploads on image fields | #541 | 4 |
| 2 Dec | Quote-to-order "Due Date cannot be before Posting Date" fixed | #540 | 2 |
| 2 Dec | LED/COB Tape spec highlights; PCB Mounting and Finish rows | #539 | 4 |
| 2 Dec | DC-Jack leaders on LED Tape, COB Tape and LED Neon | #537 | 1 |
| 2 Dec | CAD catalog: kit + tape styles, template export, Save styles from AutoCAD, CAD Catalog Readiness | #533 | 1 |
| 2 Dec | Dealer portal "Invalid Request" on new project fixed | #530 | 1 |
| 1 Dec | Webflow Drafts publish hidden; Product Name under the ID; old feed lengths cleared | #531, #532, #534 | 4 |
| 1 Dec | AutoCAD other-manufacturer fixture types and fixture type library (toolkit 0.9.0) | #529 | 1 |
| 30 Nov | Custom styles, real-size cabinets, Pharos/Advatek controls (toolkit 0.8.0); linear fixtures in ILSTYLE (0.7.0) | #527, #528 | 1 |
| 30 Nov | Email templates: no double signature; table warning in the editor | #526 | 2, 4 |
| 30 Nov | Approve a portal order on the buyer's behalf | #525 | 2 |
| 30 Nov | Sort project tasks in Board and List | #524 | 1 |
| 30 Nov | Configured items in the Power Summary | #523 | 2 |
| 30 Nov | Tape/Neon configurator steps follow the template | #522 | 1 |
| 30 Nov | Replies go to the sending mailbox, not info@ | #521 | 2, 3 |
| 30 Nov | Design board: fixed-height columns with per-column search | #520 | 1 |
| 25 Nov | Multi-run groups in AutoCAD, readable group part numbers | #506, #507 | 1 |
| 25 Nov | Quotation print formats with item images | #512 | 2 |
| 24 Nov | Linear Fixture spec highlights; Fixture Readiness report | #502, #504 | 4 |
| 24 Nov | Supplier Parts button on MR, Quotation, SO and more | #500 | 3 |
| 23 Nov | Labels print station (Dymo + Rollo) and Reel count | #491 | 3 |
| 23 Nov | Spec submittals from generated spec sheets | #485 | 2 (mention) |
| 23 Nov | Purchasing "Draft bill" fix for lapsed payment terms | #486 | 3, 4 |

Kevin's Desk changes (#490, #492, #542, #559) are Kevin's own screen and are left out.

### New screenshot prompts (LS-nn)

Same conventions as the outline: capture on staging, as the role named, with the state described. Keep images out of git.

| ID | Session | Screen | URL or place | Role | Highlight |
| --- | --- | --- | --- | --- | --- |
| LS-01 | 1 | Design board with a search typed in one column | `/command-center#design` | Command Center Editor | the column search box; the column scrolling on its own |
| LS-02 | 1 | Project board with the sort control open | Command Center → Projects & tasks | Command Center Editor | sort options in Board and in List |
| LS-03 | 1 | Tape or Neon configurator steps numbered 1–10 | portal schedule → Add Fixture Line → LED Neon | Dealer | step numbers; no Lens step |
| LS-04 | 1 | Lead step with a DC-Jack leader chosen | portal configurator, LED Tape | Dealer | DC-Jack option; leader length |
| LS-05 | 1 | Import Drawing preview with a multi-run group line | desk schedule → CAD → Import Drawing | Administrator | the `GRP(xxxx)` part number; group members |
| LS-06 | 1 | Import preview with other-manufacturer fixture types | same | Administrator | counted quantity; Save to my library |
| LS-07 | 1 | Fixture type library and Add line from a library type | portal schedule | Dealer | the library list |
| LS-08 | 1 | Resources page drawing tools with the readiness banner and Save styles from AutoCAD | portal `/resources` | Administrator | banner counts; the upload button |
| LS-09 | 1 | CAD Catalog Readiness report | `/app/query-report/CAD Catalog Readiness` | System Manager | one error row and its fix column |
| LS-10 | 2 | Power Summary on a Quotation with configured rows | Quotation form | Sales User | V, W/ft, max run, load per row |
| LS-11 | 2 | Availability section on a Quotation, one line expanded | Quotation form, under Items | Sales User | status column; the basis; a part row with its PO |
| LS-12 | 2 | Quotation made by Prepare Quotation, rows priced | quote request → Prepare Quotation | ilL Sales Review | rates filled on configured rows |
| LS-13 | 2 | Print preview with item images | Quotation → Print → ill\_quotation\_image | Sales User | the image column |
| LS-14 | 2 | Print preview ilL Quotation - MSRP - Lot, last page | Quotation → Print | Sales User | qty-only lines; Lot price block |
| LS-15 | 2 | Print preview ilL Fixture Schedule - MSRP | schedule → Print | Sales User | MSRP Unit and Amount; "About these prices" |
| LS-16 | 2 | User form, Email Signature field filled | `/app/user/<you>` | the user | the signature editor |
| LS-17 | 2 | Email Account form for sales@ | `/app/email-account/<sales>` | System Manager | Enable Incoming on; Reply-To Addresses empty |
| LS-18 | 2 | Approve on buyer's behalf dialog | draft SO → Portal request menu | ilL Order Approver | how the buyer accepted |
| LS-19 | 2 | SO timeline after approving on the buyer's behalf | SO form, timeline | ilL Order Approver | the STAFF\_ACKNOWLEDGED note |
| LS-20 | 2 | SO payment schedule with a moved due date | SO → Payment Terms | Accounts User | due date equal to the order date |
| LS-21 | 2, 3 | Availability on a submitted SO, After open orders, with Request missing materials | SO form | Sales User | basis; "earlier orders took"; the button |
| LS-22 | 2 | Order Buildability report | `/app/query-report/Order Buildability` | Stock User | status filter; one Waiting on parts row |
| LS-23 | 2 | SO dashboard "Parts: …" indicator | SO form header | Sales User | the indicator |
| LS-24 | 3 | Order with stage Needs Work Orders | Schedule board order queue, or SO form | Manufacturing User | "N build line(s) without a Work Order" |
| LS-25 | 3 | Command Center queue row "Needs a work order: …" | `/command-center#mfg` | Manufacturing User | the named lines |
| LS-26 | 3 | ilL-Production-Settings → Availability section | `/app/ill-production-settings` | System Manager | warehouses; Build Days; portal switch; Production Board Shortages |
| LS-27 | 3 | Production Board Comparison report | `/app/query-report/Production Board Comparison` | Manufacturing Manager | rows whose status differs |
| LS-28 | 3 | Labels tab with Dymo and Rollo cards | `/command-center#mfg` → Labels | Stock User | queued count; Print; Test print |
| LS-29 | 3 | Print panel saying "Switch the printer to …" | same, after Print | Stock User | printer, paper, margins none, scale 100% |
| LS-30 | 3 | Reel count screen mid-count | `/command-center#mfg` → Reel count | Stock User | scan box; length step; last reels list |
| LS-31 | 3 | Sales Order with the Open label queue button | SO form | Stock User | the button |
| LS-32 | 3 | Supplier Parts dialog on a Material Request | MR form → Supplier Parts | Purchase User | supplier suggestion list |
| LS-33 | 3 | Request for Raw Materials opened from Availability | SO → Request missing materials | Purchase User | prefilled lines |
| LS-34 | 3 | Dealer schedule with "Parts expected week of …" | portal schedule (switch on, staging only) | Dealer | the label on a line |
| LS-35 | 4 | Linear Fixture spec sheet with configured highlights | template → Generate Spec | Catalog Publisher | highlighted rows and columns |
| LS-36 | 4 | LED Tape spec sheet highlights with PCB Mounting and Finish rows | same | Catalog Publisher | the two new rows |
| LS-37 | 4 | Controller spec sheet | controller template → Generate Spec | Catalog Publisher | series block; calculated rows; drawings side by side |
| LS-38 | 4 | Spec Gallery with the Wiring Diagram section | gallery form | Catalog Publisher | one item per row |
| LS-39 | 4 | Template sidebar link and the Webflow Product with Product Name under the ID | template form; Webflow Product form | Catalog Publisher | the sidebar link; the name line |
| LS-40 | 4 | Fixture Readiness report | `/app/query-report/Fixture Readiness` | Catalog Publisher | one incomplete template |
| LS-41 | 4 | Email Template editor table warning | `/app/email-template/<an ilL template>` | System Manager | the warning text |
