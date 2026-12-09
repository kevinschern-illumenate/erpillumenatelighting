# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Helpdesk ticket Stage on a real site; skipped where Helpdesk is not installed."""

import frappe
from frappe.tests import IntegrationTestCase

from illumenate_lighting.illumenate_lighting import helpdesk_links, helpdesk_stage


class TestHelpdeskStage(IntegrationTestCase):
	def setUp(self):
		if not helpdesk_links.helpdesk_installed():
			self.skipTest("Helpdesk is not installed")
		helpdesk_links.ensure_fields()

	def test_fields_offer_every_quote_and_order_stage(self):
		meta = frappe.get_meta("HD Ticket")
		for fieldname in (helpdesk_stage.STAGE, helpdesk_stage.OVERRIDE):
			options = (meta.get_field(fieldname).options or "").split("\n")
			self.assertEqual(options[1:], list(helpdesk_stage.STAGE_NAMES), fieldname)
		self.assertTrue(meta.get_field(helpdesk_stage.STAGE).read_only)
		self.assertFalse(meta.get_field(helpdesk_stage.OVERRIDE).read_only)
		# A second migrate finds nothing to create.
		self.assertFalse(helpdesk_stage.ensure_fields())

	def test_unsaved_ticket_follows_its_quotation_until_overridden(self):
		quote = frappe.db.get_value(
			"Quotation", {helpdesk_stage.STAGE: ["is", "set"]}, ["name", helpdesk_stage.STAGE], as_dict=True
		)
		if not quote:
			self.skipTest("no Quotation with a stage on this site")
		ticket = frappe.get_doc(
			{"doctype": "HD Ticket", "subject": "Stage test", "ill_quotation": quote.name}
		)
		helpdesk_stage.on_validate(ticket)
		if not frappe.db.exists("Sales Order Item", {"prevdoc_docname": quote.name, "docstatus": ["<", 2]}):
			self.assertEqual(ticket.get(helpdesk_stage.STAGE), quote.get(helpdesk_stage.STAGE))
			self.assertEqual(ticket.get(helpdesk_stage.SOURCE), f"Quotation {quote.name}")
		ticket.set(helpdesk_stage.OVERRIDE, "Waiting on Vendor")
		helpdesk_stage.on_validate(ticket)
		self.assertEqual(ticket.get(helpdesk_stage.STAGE), "Waiting on Vendor")
		self.assertEqual(ticket.get(helpdesk_stage.SOURCE), "Override")

	def test_sweep_settles(self):
		helpdesk_stage.refresh_tickets()
		self.assertEqual(helpdesk_stage.refresh_tickets(), 0)
