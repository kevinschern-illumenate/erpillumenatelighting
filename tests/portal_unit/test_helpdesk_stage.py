"""Stage on Helpdesk tickets (helpdesk_stage.py): follows the Sales Order, else the Quotation."""

import ast
import pathlib
import unittest
from unittest.mock import MagicMock, patch

from test_services import ROOT, Record, load_service

MODULE = ROOT + ".helpdesk_stage"
REPO = pathlib.Path(__file__).resolve().parents[2]
CUSTOM_FIELD = "frappe.custom.doctype.custom_field.custom_field"


def row(name, stage, waiting="", note=""):
	return Record(name=name, ill_stage=stage, ill_waiting_on=waiting, ill_stage_note=note)


def fields(stage):
	return {f: getattr(stage, f.upper()) for f in ("stage", "waiting", "note", "source")}


class Stages(unittest.TestCase):
	def test_tickets_use_the_quote_and_order_stages_once_each(self):
		with load_service(MODULE) as (stage, _):
			quote = stage.order_stage.STAGES["Quotation"]
			order = stage.order_stage.STAGES["Sales Order"]
			names = list(stage.STAGE_NAMES)
			self.assertEqual(len(names), len(set(names)))
			self.assertEqual(set(names), {s for s, _w, _c in quote} | {s for s, _w, _c in order})
			# Order stages keep their order and end the list (Cancelled last, as on orders).
			self.assertEqual(names[-len(order) :], [s for s, _w, _c in order])
			# Same Waiting On and colour as the document a stage comes from.
			for source in (quote, order):
				for name, waiting, colour in source:
					self.assertIn((name, waiting, colour), stage.TICKET_STAGES)


class TicketStage(unittest.TestCase):
	def test_sales_order_wins_over_quotation(self):
		with load_service(MODULE) as (stage, _):
			result = stage.ticket_stage(
				Record(),
				row("SO-1", "Waiting for parts", "Vendor", "Parts ETA 2026-12-01"),
				row("QTN-1", "Won"),
			)
			self.assertEqual(
				result,
				{
					"ill_stage": "Waiting for parts",
					"ill_waiting_on": "Vendor",
					"ill_stage_note": "Parts ETA 2026-12-01",
					"ill_stage_source": "Sales Order SO-1",
				},
			)

	def test_quotation_when_there_is_no_order_or_it_has_no_stage_yet(self):
		with load_service(MODULE) as (stage, _):
			quote = row("QTN-1", "Follow Up", "Us", "Sent 9 days ago, no reply")
			for order in (None, row("SO-1", "")):
				result = stage.ticket_stage(Record(), order, quote)
				self.assertEqual(result["ill_stage"], "Follow Up")
				self.assertEqual(result["ill_waiting_on"], "Us")
				self.assertEqual(result["ill_stage_source"], "Quotation QTN-1")

	def test_nothing_linked_means_no_stage(self):
		with load_service(MODULE) as (stage, _):
			self.assertEqual(set(stage.ticket_stage(Record()).values()), {""})

	def test_override_wins_and_says_what_it_hides(self):
		with load_service(MODULE) as (stage, _):
			result = stage.ticket_stage(
				Record(ill_stage_override="Hold for Ship"), row("SO-1", "In-Prod", "Warehouse")
			)
			self.assertEqual(
				result,
				{
					"ill_stage": "Hold for Ship",
					"ill_waiting_on": "Customer",
					"ill_stage_note": "Override · Sales Order is In-Prod",
					"ill_stage_source": "Override",
				},
			)
			alone = stage.ticket_stage(Record(ill_stage_override="Waiting on Info"))
			self.assertEqual((alone["ill_stage"], alone["ill_stage_note"]), ("Waiting on Info", "Override"))

	def test_override_can_be_any_stage_even_terminal_ones(self):
		# Unlike orders and quotes, nothing about a ticket forces Cancelled / Completed / Won.
		with load_service(MODULE) as (stage, _):
			for name in ("Completed", "Cancelled", "Won", "Lost"):
				result = stage.ticket_stage(Record(ill_stage_override=name), row("SO-1", "Pend-Ship"))
				self.assertEqual(result["ill_stage"], name)


class FakeData:
	"""frappe.get_all for tickets, orders, quotes and order lines."""

	def __init__(self, tickets=(), orders=(), quotes=(), lines=()):
		self.tickets, self.orders, self.quotes, self.lines = (
			list(tickets),
			list(orders),
			list(quotes),
			list(lines),
		)
		self.calls = []

	def __call__(self, doctype, filters=None, fields=None, pluck=None, **kw):
		self.calls.append((doctype, filters))
		if doctype == "Sales Order Item":
			quotes = filters["prevdoc_docname"][1]
			return [r for r in self.lines if r.prevdoc_docname in quotes]
		if doctype in ("Sales Order", "Quotation"):
			names = filters["name"][1]
			source = self.orders if doctype == "Sales Order" else self.quotes
			return [r for r in source if r.name in names]
		rows = [t for t in self.tickets if self.matches(t, filters)]
		return [t.name for t in rows] if pluck else rows

	@staticmethod
	def matches(ticket, filters):
		for field, condition in (filters or {}).items():
			value = ticket.get(field)
			if isinstance(condition, list):
				op, arg = condition
				ok = {
					"in": lambda: value in arg,
					"is": lambda: bool(value) == (arg == "set"),
				}[op]()
			else:
				ok = value == condition
			if not ok:
				return False
		return True


def ready(stage, frappe, data):
	frappe.get_all.side_effect = data
	frappe.db.exists.return_value = True
	frappe.get_meta.return_value.has_field.return_value = True
	return patch.object(stage.order_stage, "_ready", return_value=True)


class Resolve(unittest.TestCase):
	def test_a_quote_only_ticket_follows_the_newest_open_order_made_from_it(self):
		with load_service(MODULE) as (stage, frappe):
			data = FakeData(
				orders=[row("SO-2", "Pending Approval", "Us")],
				quotes=[row("QTN-1", "Won")],
				# Newest first, as ordered by the query; cancelled lines are filtered out by it.
				lines=[
					Record(parent="SO-2", prevdoc_docname="QTN-1"),
					Record(parent="SO-1", prevdoc_docname="QTN-1"),
				],
			)
			with ready(stage, frappe, data):
				[result] = stage.resolve([Record(ill_quotation="QTN-1")])
			self.assertEqual(
				(result["ill_stage"], result["ill_stage_source"]), ("Pending Approval", "Sales Order SO-2")
			)
			line_query = next(f for dt, f in data.calls if dt == "Sales Order Item")
			self.assertEqual(line_query["docstatus"], ["<", 2])

	def test_a_linked_order_is_used_as_is_and_skips_the_lookup(self):
		with load_service(MODULE) as (stage, frappe):
			data = FakeData(orders=[row("SO-9", "Cancelled")], quotes=[row("QTN-1", "Won")])
			with ready(stage, frappe, data):
				[result] = stage.resolve([Record(ill_quotation="QTN-1", ill_sales_order="SO-9")])
			self.assertEqual(result["ill_stage"], "Cancelled")
			self.assertNotIn("Sales Order Item", [dt for dt, _f in data.calls])

	def test_many_tickets_cost_a_fixed_number_of_queries(self):
		with load_service(MODULE) as (stage, frappe):
			tickets = [Record(name=f"T{i}", ill_quotation=f"QTN-{i}") for i in range(50)]
			data = FakeData(quotes=[row(f"QTN-{i}", "Sent", "Customer") for i in range(50)])
			with ready(stage, frappe, data):
				results = stage.resolve(tickets)
			self.assertEqual({r["ill_stage"] for r in results}, {"Sent"})
			self.assertLessEqual(len(data.calls), 3)


class Refresh(unittest.TestCase):
	def test_only_changed_tickets_are_written_without_touching_modified(self):
		with load_service(MODULE) as (stage, frappe):
			same = Record(
				name="HD-1",
				ill_quotation="QTN-1",
				ill_stage="Sent",
				ill_waiting_on="Customer",
				ill_stage_note="",
				ill_stage_source="Quotation QTN-1",
			)
			moved = Record(
				name="HD-2", ill_sales_order="SO-1", ill_stage="Pend-Prod", ill_waiting_on="Warehouse"
			)
			unlinked = Record(name="HD-3", ill_stage="Won", ill_stage_source="Quotation QTN-0")
			untouched = Record(name="HD-4")
			data = FakeData(
				tickets=[same, moved, unlinked, untouched],
				orders=[row("SO-1", "In-Prod", "Warehouse")],
				quotes=[row("QTN-1", "Sent", "Customer")],
			)
			with ready(stage, frappe, data):
				self.assertEqual(stage.refresh_tickets(), 2)
			writes = {c.args[1]: c.args[2] for c in frappe.db.set_value.call_args_list}
			self.assertEqual(set(writes), {"HD-2", "HD-3"})
			self.assertEqual(writes["HD-2"]["ill_stage"], "In-Prod")
			self.assertEqual(set(writes["HD-3"].values()), {""})
			for call in frappe.db.set_value.call_args_list:
				self.assertEqual(call.args[0], "HD Ticket")
				self.assertIs(call.kwargs["update_modified"], False)

	def test_named_refresh_reads_only_those_tickets(self):
		with load_service(MODULE) as (stage, frappe):
			data = FakeData(
				tickets=[
					Record(name="HD-1", ill_quotation="QTN-1"),
					Record(name="HD-2", ill_quotation="QTN-1"),
				],
				quotes=[row("QTN-1", "Sent")],
			)
			with ready(stage, frappe, data):
				self.assertEqual(stage.refresh_tickets(["HD-2"]), 1)
				self.assertEqual(stage.refresh_tickets([]), 0)
			self.assertEqual(frappe.db.set_value.call_args.args[1], "HD-2")

	def test_nothing_happens_without_helpdesk(self):
		with load_service(MODULE) as (stage, frappe):
			frappe.db.exists.return_value = False
			self.assertEqual(stage.refresh_tickets(), 0)
			frappe.get_all.assert_not_called()


class Validate(unittest.TestCase):
	def ticket(self, **values):
		doc = MagicMock()
		doc.get.side_effect = Record(values).get
		return doc

	def test_a_saved_ticket_takes_its_stage(self):
		with load_service(MODULE) as (stage, frappe):
			data = FakeData(quotes=[row("QTN-1", "Drafting", "Us")])
			frappe.get_meta.return_value.get_field.return_value = Record(
				options="\n" + "\n".join(stage.STAGE_NAMES)
			)
			doc = self.ticket(ill_quotation="QTN-1")
			with ready(stage, frappe, data):
				stage.on_validate(doc)
			doc.set.assert_any_call("ill_stage", "Drafting")
			doc.set.assert_any_call("ill_stage_source", "Quotation QTN-1")

	def test_a_stage_the_field_does_not_offer_yet_never_blocks_the_save(self):
		with load_service(MODULE) as (stage, frappe):
			data = FakeData(quotes=[row("QTN-1", "Brand New Stage")])
			frappe.get_meta.return_value.get_field.return_value = Record(options="\nSent")
			doc = self.ticket(ill_quotation="QTN-1")
			with ready(stage, frappe, data):
				stage.on_validate(doc)
			doc.set.assert_not_called()


class Propagate(unittest.TestCase):
	def doc(self, doctype, before, after, items=()):
		doc = MagicMock()
		doc.doctype, doc.name = doctype, "DOC-1"
		values = Record(name="DOC-1", items=list(items), **after)
		doc.get.side_effect = values.get
		doc.get_doc_before_save.return_value = None if before is None else Record(before)
		return doc

	def setup(self, stage, frappe, tickets):
		frappe.get_installed_apps = MagicMock(return_value=["frappe", "erpnext", "helpdesk"])
		frappe.enqueue = MagicMock()
		return ready(stage, frappe, FakeData(tickets=tickets))

	def test_a_stage_change_queues_its_tickets_after_commit(self):
		with load_service(MODULE) as (stage, frappe):
			with self.setup(stage, frappe, [Record(name="HD-1", ill_quotation="DOC-1"), Record(name="HD-2")]):
				stage.propagate(self.doc("Quotation", {"ill_stage": "Drafting"}, {"ill_stage": "Sent"}))
			kwargs = frappe.enqueue.call_args.kwargs
			self.assertTrue(frappe.enqueue.call_args.args[0].endswith(".refresh_tickets"))
			self.assertEqual(kwargs["names"], ["HD-1"])
			self.assertEqual(
				(kwargs["job_id"], kwargs["deduplicate"], kwargs["enqueue_after_commit"]),
				("ill-ticket-stage-Quotation-DOC-1", True, True),
			)

	def test_saves_that_keep_the_stage_queue_nothing(self):
		with load_service(MODULE) as (stage, frappe):
			with self.setup(stage, frappe, [Record(name="HD-1", ill_sales_order="DOC-1")]):
				same = {"ill_stage": "In-Prod", "ill_waiting_on": "Warehouse", "ill_stage_note": ""}
				stage.propagate(self.doc("Sales Order", same, same))
			frappe.enqueue.assert_not_called()

	def test_a_new_order_takes_over_its_quotes_tickets_without_an_order(self):
		with load_service(MODULE) as (stage, frappe):
			tickets = [
				Record(name="HD-1", ill_quotation="QTN-1"),
				Record(name="HD-2", ill_quotation="QTN-1", ill_sales_order="SO-OTHER"),
				Record(name="HD-3", ill_quotation="QTN-2"),
			]
			with self.setup(stage, frappe, tickets):
				order = self.doc(
					"Sales Order",
					None,
					{"ill_stage": "Pending Approval"},
					[Record(prevdoc_docname="QTN-1"), Record(prevdoc_docname=None)],
				)
				stage.propagate(order)
			self.assertEqual(frappe.enqueue.call_args.kwargs["names"], ["HD-1"])

	def test_skipped_without_helpdesk_or_during_migrate(self):
		with load_service(MODULE) as (stage, frappe):
			with self.setup(stage, frappe, [Record(name="HD-1", ill_quotation="DOC-1")]):
				frappe.get_installed_apps.return_value = ["frappe", "erpnext"]
				stage.propagate(self.doc("Quotation", {"ill_stage": "Drafting"}, {"ill_stage": "Sent"}))
				frappe.get_installed_apps.return_value = ["helpdesk"]
				frappe.flags["in_migrate"] = True
				stage.propagate(self.doc("Quotation", {"ill_stage": "Drafting"}, {"ill_stage": "Sent"}))
			frappe.enqueue.assert_not_called()


class Fields(unittest.TestCase):
	def test_definitions(self):
		with load_service(MODULE) as (stage, _):
			defs = {f["fieldname"]: f for f in stage.field_definitions()}
			names = "\n" + "\n".join(stage.STAGE_NAMES)
			self.assertEqual(defs["ill_stage"]["options"], names)
			self.assertEqual(defs["ill_stage_override"]["options"], names)
			self.assertTrue(defs["ill_stage"]["read_only"])
			self.assertFalse(defs["ill_stage_override"].get("read_only"))
			for name in ("ill_waiting_on", "ill_stage_note", "ill_stage_source"):
				self.assertTrue(defs[name]["read_only"], name)
			# Each field sits after one that exists by then: the links section ends at ill_sales_invoice.
			placed = {"ill_sales_invoice"}
			for f in stage.field_definitions():
				self.assertIn(f["insert_after"], placed, f["fieldname"])
				placed.add(f["fieldname"])
			self.assertEqual(set(stage.SIDEBAR_FIELDS) - set(defs), set())

	def ensure(self, existing):
		creator = MagicMock()
		with load_service(MODULE, extras={CUSTOM_FIELD: MagicMock(create_custom_fields=creator)}) as (
			stage,
			frappe,
		):
			defs = {f["fieldname"]: f for f in stage.field_definitions()}
			meta = frappe.get_meta.return_value
			meta.has_field.side_effect = lambda name: name in existing
			meta.get_field.side_effect = lambda name: Record(
				options=existing.get(name, defs[name].get("options"))
			)
			return stage.ensure_fields(), creator

	def test_missing_fields_are_created(self):
		new, creator = self.ensure({})
		self.assertTrue(new)
		creator.assert_called_once()
		self.assertTrue(creator.call_args.kwargs["update"])

	def test_matching_fields_are_left_alone(self):
		with load_service(MODULE) as (stage, _):
			existing = {f["fieldname"]: f.get("options") for f in stage.field_definitions()}
		new, creator = self.ensure(existing)
		self.assertFalse(new)
		creator.assert_not_called()

	def test_a_new_stage_updates_the_options(self):
		with load_service(MODULE) as (stage, _):
			existing = {f["fieldname"]: f.get("options") for f in stage.field_definitions()}
		existing["ill_stage"] = "\nSent"
		new, creator = self.ensure(existing)
		self.assertFalse(new)
		creator.assert_called_once()


class HelpdeskLinks(unittest.TestCase):
	def links(self, stage_module):
		return load_service(
			ROOT + ".helpdesk_links",
			extras={CUSTOM_FIELD: MagicMock(), MODULE: stage_module},
		)

	def test_sidebar_seeds_the_links_then_the_stage_fields(self):
		with load_service(MODULE) as (stage, _):
			sidebar = stage.SIDEBAR_FIELDS
		with self.links(MagicMock(SIDEBAR_FIELDS=sidebar)) as (links, _):
			self.assertEqual(
				links.sidebar_fields(),
				[
					*links.LINK_FIELDS.values(),
					"ill_stage",
					"ill_waiting_on",
					"ill_stage_note",
					"ill_stage_override",
				],
			)

	def test_existing_tickets_get_a_stage_only_when_the_fields_are_new(self):
		for new in (True, False):
			fake = MagicMock(SIDEBAR_FIELDS=())
			fake.ensure_fields.return_value = new
			with self.links(fake) as (links, frappe):
				frappe.db.exists.return_value = True
				frappe.get_meta.return_value.has_field.return_value = True
				with patch.object(links, "_add_to_agent_sidebar"):
					links.ensure_fields()
			self.assertEqual(fake.backfill.called, new)


class Wiring(unittest.TestCase):
	def hooks(self):
		tree = ast.parse((REPO / "illumenate_lighting" / "hooks.py").read_text(encoding="utf-8"))
		return {
			t.id: node.value
			for node in tree.body
			if isinstance(node, ast.Assign)
			for t in node.targets
			if isinstance(t, ast.Name)
		}

	def test_events(self):
		events = ast.literal_eval(self.hooks()["doc_events"])
		base = "illumenate_lighting.illumenate_lighting."
		# Upstream links first, so a ticket linked only to an invoice follows that invoice's order.
		self.assertEqual(
			events["HD Ticket"]["validate"],
			[base + "helpdesk_links.fill_upstream", base + "helpdesk_stage.on_validate"],
		)
		self.assertEqual(events["Quotation"]["on_change"], base + "helpdesk_stage.propagate")
		self.assertEqual(
			events["Sales Order"]["on_change"],
			[base + "api.order_stage.queue_refresh", base + "helpdesk_stage.propagate"],
		)

	def test_ticket_list_and_form_load_the_stage_scripts(self):
		source = (REPO / "illumenate_lighting" / "hooks.py").read_text(encoding="utf-8")
		self.assertIn('for _name in ("Sales Order", "Quotation", "HD Ticket")})', source)
		self.assertIn('doctype_js.update({"HD Ticket": "public/js/order_stage.js"})', source)


if __name__ == "__main__":
	unittest.main()
