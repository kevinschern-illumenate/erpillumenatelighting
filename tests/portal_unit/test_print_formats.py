"""The ilL print formats: helpers (printing.py), the shared template and every format.

Templates render in an environment like Frappe's: sandboxed, DebugUndefined (a missing
value prints as literal "{{ ... }}"), the app's template loader, and the ill_print_*
helpers registered as globals. Lookups are stubbed to return nothing, which is also
what a print sees for a document with few links filled in.
"""

import importlib.util
import json
import re
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from jinja2 import ChoiceLoader, DebugUndefined, FileSystemLoader, PrefixLoader
from jinja2.sandbox import SandboxedEnvironment

REPO = Path(__file__).resolve().parents[2]
APP = REPO / "illumenate_lighting"
MODULE = APP / "illumenate_lighting"
ROOT_PACKAGE = "illumenate_lighting.illumenate_lighting"
FORMATS = MODULE / "print_format"


def load_printing():
	frappe = types.ModuleType("frappe")
	frappe.db = MagicMock()
	frappe.db.get_value.return_value = None
	frappe.db.exists.return_value = False
	frappe.get_all = MagicMock(return_value=[])
	frappe.get_doc = MagicMock()
	frappe.get_meta = MagicMock()
	frappe.log_error = MagicMock()
	frappe.defaults = types.SimpleNamespace(get_user_default=lambda key: "ilLumenate Lighting")
	utils = types.ModuleType("frappe.utils")
	utils.get_url = lambda: "https://example.test"
	html_utils = types.ModuleType("frappe.utils.html_utils")
	html_utils.sanitize_html = lambda text: text
	frappe.utils = utils
	spec = importlib.util.spec_from_file_location("isolated_printing", MODULE / "printing.py")
	module = importlib.util.module_from_spec(spec)
	with patch.dict(
		sys.modules, {"frappe": frappe, "frappe.utils": utils, "frappe.utils.html_utils": html_utils}
	):
		spec.loader.exec_module(module)
	return module, frappe


PRINTING, FRAPPE = load_printing()


class Doc:
	"""A Document stand-in: attribute access, .get(), None for unset fields."""

	def __init__(self, **values):
		self.__dict__.update(values)

	def __getattr__(self, key):
		if key.startswith("__"):
			raise AttributeError(key)
		return None

	def get(self, key, default=None):
		value = self.__dict__.get(key)
		return default if value is None else value


def environment():
	env = SandboxedEnvironment(
		undefined=DebugUndefined,
		loader=ChoiceLoader(
			[PrefixLoader({"illumenate_lighting": FileSystemLoader(str(APP))}), FileSystemLoader(str(APP))]
		),
	)
	for name in dir(PRINTING):
		if name.startswith("ill_print"):
			env.globals[name] = getattr(PRINTING, name)
	env.globals["ill_invoice_payments"] = lambda doc: []
	env.globals["ill_sanitize_html"] = lambda text: text or ""
	env.globals["_"] = lambda text: text
	env.globals["frappe"] = Doc(
		utils=Doc(
			fmt_money=lambda value, currency=None, **kw: f"$ {float(value or 0):,.2f}",
			format_date=lambda value, *a: str(value),
			formatdate=lambda value, *a: str(value),
			date_diff=lambda a, b: 0,
			today=lambda: "2026-11-18",
		),
		db=Doc(get_value=lambda *a, **kw: None),
	)
	return env


def render(folder, doc):
	source = (FORMATS / folder / f"{folder}.html").read_text(encoding="utf-8")
	return environment().from_string(source).render(doc=doc)


TAPE = (
	"Configured LED Tape: ILL-CTN-00297\nPart Number: LED-HD-SW-I-27K-200-3M-WH-216.3-J(8E3F)\nCCT: 2700K\n"
	'Output Level: 200 lm/ft\nLength: 216.3" / 5494mm (requested: 219.0" / 5562mm)\nTotal Watts: 30.65W\n'
	"Environment: Dry\nPCB Mounting: N/A\nPCB Finish: N/A\nFeed Type: N/A\n\nBuild Description:\n"
	'LED Tape: LED-HD-SW-I-27K | Environment: Dry | CCT: 2700K | Lead Length: 24.0"'
)


def line(**values):
	base = dict(
		name="row1",
		idx=1,
		item_code="LED-HD-SW",
		item_name="LED Tape - 2700K",
		qty=792.0,
		uom="Inch",
		stock_uom="Inch",
		rate=0.51,
		amount=403.92,
		price_list_rate=0.85,
		discount_percentage=40.0,
		description=TAPE,
		ill_section_label="Kitchen",
		ill_fixture_type="A1",
	)
	base.update(values)
	return Doc(**base)


def sales_doc(**values):
	base = dict(
		name="DOC-0001",
		doctype="Quotation",
		docstatus=1,
		status="Open",
		company="ilLumenate Lighting",
		currency="USD",
		customer="Dealer Co",
		customer_name="Dealer Co",
		party_name="Dealer Co",
		transaction_date="2026-11-01",
		posting_date="2026-11-01",
		valid_till="2026-12-01",
		due_date="2026-12-01",
		items=[
			line(),
			line(
				name="row2",
				idx=2,
				item_code="PS-24V",
				item_name="Power Supply 24V",
				qty=2,
				uom="Ea",
				rate=72.0,
				amount=144.0,
				price_list_rate=120.0,
				description="",
				ill_section_label="",
				ill_fixture_type="",
			),
		],
		taxes=[Doc(description="FedEx Ground", charge_type="Actual", tax_amount=30.0)],
		total=547.92,
		grand_total=577.92,
		outstanding_amount=577.92,
		address_display="1 Main St<br>Tacoma, WA 98406<br>",
		contact_display="Pat Buyer",
		contact_email="pat@example.com",
		payment_schedule=[],
	)
	base.update(values)
	return Doc(**base)


class Helpers(unittest.TestCase):
	def test_specs_drop_internal_reference_build_dump_and_na_values(self):
		info = PRINTING.ill_print_specs(line())
		self.assertEqual(info["part_number"], "LED-HD-SW-I-27K-200-3M-WH-216.3-J(8E3F)")
		self.assertEqual(
			info["specs"],
			[
				("CCT", "2700K"),
				("Output", "200 lm/ft"),
				("Length", '216.3" / 5494mm'),
				("Watts", "30.65W"),
				("Environment", "Dry"),
			],
		)
		self.assertEqual(info["notes"], [])

	def test_specs_keep_plain_lines_but_not_ones_repeating_the_item(self):
		item = line(
			item_name="Power Supply-24V-200W",
			description="Non-Dimming Power Supply · PS-NON · Power Supply-24V-200W\nKit KIT-RA03 - Profile - 2000mm",
		)
		self.assertEqual(PRINTING.ill_print_specs(item)["notes"], ["Kit KIT-RA03 - Profile - 2000mm"])

	def test_specs_read_html_descriptions_and_skip_pipe_summaries(self):
		item = line(
			description='<div class="ql-editor"><p>non-pnc | 154.3" | RGB | White</p><p>Finish: White</p></div>'
		)
		info = PRINTING.ill_print_specs(item)
		self.assertEqual(info["specs"], [("Finish", "White")])
		self.assertEqual(info["notes"], [])

	def test_sections_follow_header_rows_merge_case_and_total(self):
		items = [
			line(name="h", item_code="", qty=0, ill_section_label="Kitchen", amount=0),
			line(name="a", ill_section_label="", amount=10.0),
			line(name="b", ill_section_label="Bath", amount=5.0),
			line(name="c", ill_section_label="KITCHEN", amount=2.0),
		]
		sections = PRINTING.ill_print_sections(items)
		self.assertEqual([s["label"] for s in sections], ["Kitchen", "Bath"])
		self.assertEqual([i.name for i in sections[0]["items"]], ["a", "c"])
		self.assertEqual(sections[0]["subtotal"], 12.0)

	def test_merge_same_adds_up_repeated_rows_and_keeps_every_row(self):
		def part(name, **values):
			base = dict(
				name=name,
				item_code="EC-CA01",
				item_name="End cap",
				qty=1.0,
				uom="Ea",
				rate=0.18,
				amount=0.18,
				ill_section_label="",
				ill_fixture_type="",
				schedule_date="2026-12-01",
				sales_order="SO-1",
			)
			base.update(values)
			return Doc(**base)

		items = [
			part("a"),
			part("b", sales_order="SO-2"),
			part("other", item_code="CH-CA01", rate=3.8, amount=3.8),
			part("c"),
			part("dearer", rate=0.25, amount=0.25),
			part("later", schedule_date="2026-12-15"),
			part("broken", page_break=1),
		]
		(section,) = PRINTING.ill_print_sections(items, merge_same=True)
		lines = section["lines"]
		self.assertEqual(len(lines), 5)
		merged = lines[0]["item"]
		self.assertEqual((merged.item_code, merged.qty, merged.merged_rows), ("EC-CA01", 3.0, 3))
		self.assertAlmostEqual(merged.amount, 0.54)
		self.assertEqual(merged.get("rate"), 0.18)
		self.assertEqual(lines[0]["orders"], ["SO-1", "SO-2"])
		self.assertEqual(merged.sales_order, "SO-1, SO-2")
		# A different price or required-by date stays its own line, and so does a row with a
		# page break; single rows are the document's own rows, untouched.
		self.assertEqual([e["item"].name for e in lines[1:]], ["other", "dearer", "later", "broken"])
		self.assertIs(lines[1]["item"], items[2])
		self.assertEqual(len(section["items"]), 7)
		self.assertAlmostEqual(section["subtotal"], 0.18 * 5 + 3.8 + 0.25)
		# Off by default: every other format prints every row.
		self.assertEqual(len(PRINTING.ill_print_sections(items)[0]["lines"]), 7)

	def test_merge_same_stays_inside_a_room_and_repeats_headers_after_breaks(self):
		items = [
			line(name="k1", ill_section_label="Kitchen", qty=1, amount=1),
			line(name="k2", ill_section_label="Kitchen", qty=2, amount=2, page_break=1),
			line(name="k3", ill_section_label="Kitchen", qty=4, amount=4, item_code="OTHER"),
			line(name="b1", ill_section_label="Bath", qty=5, amount=5),
			line(name="k4", ill_section_label="Kitchen", qty=8, amount=8),
		]
		kitchen, bath = PRINTING.ill_print_sections(items, merge_same=True)
		self.assertEqual([e["item"].qty for e in kitchen["lines"]], [9.0, 2, 4])
		self.assertEqual([e["header"] for e in kitchen["lines"]], ["Kitchen", "", "Kitchen (continued)"])
		self.assertEqual([e["item"].qty for e in bath["lines"]], [5])

	def test_msrp_is_list_rate_but_never_below_the_selling_rate(self):
		self.assertEqual(PRINTING.ill_print_msrp(line()), 0.85)
		self.assertEqual(PRINTING.ill_print_msrp(line(price_list_rate=0, rate_with_margin=0, rate=9.0)), 9.0)
		self.assertEqual(PRINTING.ill_print_msrp(line(price_list_rate=5.0, rate=7.5)), 7.5)

	def test_discount_and_pricing_columns(self):
		self.assertEqual(PRINTING.ill_print_discount(line()), 40.0)
		self.assertEqual(
			PRINTING.ill_print_discount(line(discount_percentage=0, price_list_rate=100, rate=55)), 45.0
		)
		self.assertFalse(
			PRINTING.ill_print_pricing([line(discount_percentage=0, price_list_rate=0.51)])["has_discount"]
		)

	def test_totals_skip_zero_charges_and_label_rates_once(self):
		doc = sales_doc(
			discount_amount=10.0,
			additional_discount_percentage=5,
			taxes=[
				Doc(description="Shipping", charge_type="Actual", tax_amount=0),
				Doc(description="WA Sales Tax", charge_type="On Net Total", rate=10.1, tax_amount=5.0),
				Doc(description="ST 6% @ 6.0", charge_type="On Net Total", rate=6.0, tax_amount=3.0),
			],
		)
		rows = PRINTING.ill_print_totals(doc)["rows"]
		self.assertEqual(
			[r[0] for r in rows], ["Subtotal", "Discount (5%)", "WA Sales Tax (10.1%)", "ST 6% @ 6.0"]
		)
		self.assertEqual(rows[1][1], -10.0)

	def test_terms_prefer_the_document_then_the_default_record(self):
		self.assertEqual(PRINTING.ill_print_terms(Doc(terms="<p>Own</p>")), "<p>Own</p>")
		FRAPPE.db.exists.return_value = True
		FRAPPE.db.get_value.return_value = "<p>One</p><p>Two two</p><p>Three</p>"
		try:
			columns = PRINTING.ill_print_terms_columns(Doc(terms="<p></p>"), "sales")
		finally:
			FRAPPE.db.exists.return_value = False
			FRAPPE.db.get_value.return_value = None
		self.assertEqual(columns, ["<p>One</p><p>Two two</p>", "<p>Three</p>"])

	def test_small_formatters(self):
		self.assertEqual(PRINTING.ill_print_qty(792.0, "Inch"), "792 in")
		self.assertEqual(PRINTING.ill_print_qty(1.5, "Foot"), "1.5 ft")
		self.assertEqual(PRINTING.ill_print_qty(20, "6.56ft Piece"), "20 6.56ft Piece")
		self.assertEqual(PRINTING.ill_print_warehouse("Finished Goods - ilL"), "Finished Goods")
		self.assertEqual(PRINTING.ill_print_note("Install <left>\nA: 1 | B: 2 | C: 3"), "Install <left>")
		self.assertEqual(
			PRINTING.ill_print_address("1 Main St<br>\nTacoma, WA<br>"), ["1 Main St", "Tacoma, WA"]
		)

	def test_helpers_never_raise(self):
		broken = Doc(items="not a list", description=object())
		self.assertEqual(PRINTING.ill_print_specs(broken)["specs"], [])
		self.assertEqual(PRINTING.ill_print_build(Doc(description=None))["cuts"]["rows"], [])
		self.assertEqual(PRINTING.ill_print_schedule(Doc(lines=None))["sections"], [])


SAMPLES = {
	"ill_quotation": lambda: sales_doc(),
	"ill_quotation___msrp": lambda: sales_doc(),
	"ill_quotation_image": lambda: sales_doc(),
	"ill_quotation_image__msrp": lambda: sales_doc(),
	"ill_quotation___msrp___lot": lambda: sales_doc(),
	"ill_quotation_image___msrp___lot": lambda: sales_doc(),
	"ill_sales_order": lambda: sales_doc(
		doctype="Sales Order", status="On Hold", po_no="PO-77", advance_paid=100.0
	),
	"ill_sales_order___msrp": lambda: sales_doc(doctype="Sales Order", status="To Deliver and Bill"),
	"ill_sales_invoice": lambda: sales_doc(doctype="Sales Invoice", outstanding_amount=0, status="Paid"),
	"ill_delivery_note": lambda: sales_doc(
		doctype="Delivery Note",
		vehicle_no="1Z999",
		packed_items=[
			Doc(parent_detail_docname="row1", item_code="CH-1", item_name="Profile", qty=3, uom="Ea")
		],
	),
	"ill_packing_list": lambda: Doc(
		name="PS-1",
		docstatus=1,
		delivery_note="DN-1",
		from_case_no=1,
		to_case_no=2,
		items=[line(stock_uom="Ea")],
	),
	"ill_pick_list": lambda: Doc(
		name="PL-1",
		docstatus=1,
		purpose="Delivery",
		customer_name="Dealer Co",
		locations=[line(warehouse="Stores - ilL", sales_order="SO-1", picked_qty=0)],
	),
	"ill_payment_receipt": lambda: Doc(
		name="PE-1",
		docstatus=1,
		payment_type="Receive",
		party_name="Dealer Co",
		received_amount=577.92,
		paid_to_account_currency="USD",
		reference_no="QBO-2112",
		posting_date="2026-11-02",
		references=[
			Doc(
				reference_doctype="Sales Invoice",
				reference_name="SINV-1",
				total_amount=577.92,
				allocated_amount=577.92,
			)
		],
	),
	"ill_purchase_order": lambda: sales_doc(
		doctype="Purchase Order", supplier="Vendor Co", supplier_name="Vendor Co", ill_vendor_order_no="ACK-5"
	),
	"ill_request_for_quotation": lambda: Doc(
		name="RFQ-1",
		docstatus=1,
		transaction_date="2026-11-01",
		suppliers=[Doc(supplier="Vendor Co", supplier_name="Vendor Co", email_id="v@example.com")],
		items=[line()],
		message_for_supplier="Please quote.",
	),
	"ill_receiving_report": lambda: Doc(
		name="PR-1",
		docstatus=1,
		supplier_name="Vendor Co",
		posting_date="2026-11-01",
		total_qty=10,
		items=[line(purchase_order="PO-1", received_qty=10, qty=8, rejected_qty=2, warehouse="Stores - ilL")],
	),
	"ill_purchase_invoice": lambda: sales_doc(
		doctype="Purchase Invoice",
		supplier_name="Vendor Co",
		bill_no="INV-9",
		remarks="Against Supplier Invoice INV-9",
	),
	"ill_material_request": lambda: Doc(
		name="MR-1",
		docstatus=1,
		status="Pending",
		material_request_type="Manufacture",
		items=[line(warehouse="Stores - ilL", sales_order="SO-1", actual_qty=0)],
	),
	"ill_work_order_traveler": lambda: Doc(
		name="WO-1",
		docstatus=1,
		status="In Process",
		production_item="LED-HD-SW",
		item_name="LED Tape",
		qty=1,
		stock_uom="Ea",
		description=TAPE,
		sales_order=None,
		required_items=[
			Doc(
				item_code="TAPE",
				item_name="Tape reel",
				required_qty=216,
				stock_uom="Inch",
				source_warehouse="Stores - ilL",
			)
		],
	),
	"ill_fixture_schedule": lambda: Doc(
		name="SCHED-1",
		schedule_name="Main Schedule",
		version=2,
		status="DRAFT",
		lines=[
			Doc(
				line_id="A1",
				qty=4,
				location="Kitchen",
				manufacturer_type="OTHER",
				manufacturer_name="Acme",
				fixture_model_number="DL-4",
				watts_each=9.0,
				notes="Trim to match",
			)
		],
	),
}


SAMPLES["ill_fixture_schedule___msrp"] = lambda: Doc(
	name="SCHED-1",
	schedule_name="Main Schedule",
	version=2,
	status="DRAFT",
	lines=[
		Doc(
			name="ROW-1",
			line_id="A1",
			qty=4,
			location="Kitchen",
			manufacturer_type="OTHER",
			manufacturer_name="Acme",
			fixture_model_number="DL-4",
			notes="Trim to match",
		),
		Doc(
			name="ROW-2",
			line_id="B1",
			qty=2,
			location="Kitchen",
			manufacturer_type="OTHER",
			manufacturer_name="Acme",
			fixture_model_number="DL-6",
		),
	],
)


class Formats(unittest.TestCase):
	def test_payment_receipt_shows_quickbooks_method_last_four_and_reference(self):
		doc = SAMPLES["ill_payment_receipt"]()
		doc.custom_qbo_payment_method = "Visa"
		doc.custom_qbo_account_last4 = "1234"
		doc.custom_qbo_payment_ref_num = "Payment ID 02453G"
		html = render("ill_payment_receipt", doc)
		self.assertIn("Visa ending 1234", html)
		self.assertIn("Payment ID 02453G", html)
		self.assertNotIn("QuickBooks #2112", html)
		plain = render("ill_payment_receipt", SAMPLES["ill_payment_receipt"]())
		self.assertIn("QuickBooks #2112", plain)

	def test_every_format_folder_has_a_matching_record_and_sample(self):
		folders = sorted(p.name for p in FORMATS.iterdir() if p.is_dir() and not p.name.startswith("__"))
		self.assertEqual(folders, sorted(SAMPLES))
		for folder in folders:
			record = json.loads((FORMATS / folder / f"{folder}.json").read_text(encoding="utf-8"))
			self.assertEqual(record["module"], "ilLumenate Lighting", folder)
			self.assertEqual(record["custom_format"], 1, folder)
			# Frappe reads a custom format's HTML from print_format/<scrub(name)>/: lowercase, spaces and
			# hyphens to underscores. Any other folder prints "No template found" (417).
			self.assertEqual(record["name"].replace(" ", "_").replace("-", "_").lower(), folder, folder)

	def test_every_format_renders_completely_in_the_sandbox(self):
		for folder, sample in SAMPLES.items():
			with self.subTest(folder=folder):
				html = render(folder, sample())
				self.assertNotIn("{{", html)
				self.assertNotIn("{%", html)
				self.assertIn('class="ill-doc', html)
				self.assertIn("ill-title", html)

	def test_templates_follow_the_sandbox_rules(self):
		for path in [*FORMATS.glob("*/*.html"), APP / "templates/print/ill_print.html"]:
			source = path.read_text(encoding="utf-8")
			with self.subTest(path=path.name):
				self.assertNotRegex(source, r"set\s+_\s*=")
				self.assertNotIn("frappe.get_doc", source)
				# An inline "x if y" with no else prints DebugUndefined text in Frappe.
				for expression in re.findall(r"\{\{(.*?)\}\}", source, re.S):
					if re.search(r"\sif\s", expression):
						self.assertRegex(expression, r"\selse\s", expression.strip()[:80])

	def test_dealer_formats_show_discounts_and_msrp_formats_do_not(self):
		for dealer_format, msrp_format in (
			("ill_quotation", "ill_quotation___msrp"),
			("ill_quotation_image", "ill_quotation_image__msrp"),
		):
			with self.subTest(format=dealer_format):
				dealer = render(dealer_format, sales_doc())
				self.assertIn(">Disc<", dealer)
				self.assertIn("$0.51", dealer)
				retail = render(msrp_format, sales_doc())
				self.assertNotIn(">Disc<", retail)
				self.assertNotIn("$0.51", retail)
				self.assertNotIn("FedEx", retail)
				self.assertIn("$0.85", retail)
				self.assertIn("Total (MSRP)", retail)

	def test_lot_quotes_show_quantities_and_only_the_bottom_line_totals(self):
		doc = sales_doc(
			items=[
				line(),
				line(name="row2", idx=2, item_code="PS-24V", qty=2, uom="Ea", rate=72.0, amount=144.0),
			],
			taxes=[
				Doc(description="FedEx Ground", charge_type="Actual", tax_amount=30.0),
				Doc(description="WA Sales Tax", charge_type="On Net Total", rate=10.1, tax_amount=55.34),
			],
			grand_total=633.26,
		)
		for folder, columns in (("ill_quotation___msrp___lot", 3), ("ill_quotation_image___msrp___lot", 4)):
			with self.subTest(folder=folder):
				html = render(folder, doc)
				head = html[html.index("<thead>") : html.index("</thead>")]
				self.assertEqual(re.findall(r"<th[^>]*>([^<]*)</th>", head)[-3:], ["#", "Item", "Qty"])
				self.assertEqual(len(re.findall(r"<th[ >]", head)), columns)
				body = html[html.index("</thead>") : html.index('<table class="ill-totals">')]
				self.assertNotRegex(body, r"\$\s?\d")
				self.assertNotIn("ill-section-total", body)
				self.assertIn("792 in", body)
				self.assertIn(f'<tr class="ill-section"><td colspan="{columns}">', body)
				totals = html[html.index('<table class="ill-totals">') :]
				labels = re.findall(r'<td class="ill-total-label">([^<]*)</td>', totals)
				self.assertEqual(labels, ["Lot price", "FedEx Ground", "WA Sales Tax (10.1%)", "Grand total"])
				self.assertIn("$547.92", totals)
				self.assertIn("$633.26", totals)

	def test_quotation_images_use_the_row_then_the_item_master(self):
		doc = sales_doc(
			items=[
				line(image="/files/line.png?size=full&v=1", page_break=1),
				line(name="row2", idx=2, item_code="PS-24V", ill_section_label="Bath", image=" "),
				line(name="row3", idx=3, item_code="PS-24V", ill_section_label="Bath"),
				line(name="row4", idx=4, item_code="NO-IMAGE", ill_section_label="Bath"),
			],
		)
		for folder, columns in (("ill_quotation_image", 8), ("ill_quotation_image__msrp", 6)):
			with self.subTest(folder=folder), patch.object(
				FRAPPE, "get_all", return_value=[Doc(name="PS-24V", image="/files/item.png")]
			) as get_all:
				html = render(folder, doc)
				get_all.assert_called_once_with(
					"Item", filters={"name": ["in", ["NO-IMAGE", "PS-24V"]]}, fields=["name", "image"]
				)
				self.assertEqual(html.count('<th class="ill-item-image">Image</th>'), 2)
				self.assertIn(f'<tr class="ill-section"><td colspan="{columns}">', html)
				self.assertIn(f'<tr class="ill-section-total"><td colspan="{columns - 1}"', html)
				rows = re.findall(r'<tr class="ill-line-row[^"]*">(.*?)</tr>', html, re.S)
				self.assertEqual(len(rows), 4)
				for row in rows:
					self.assertTrue(row.lstrip().startswith('<td class="ill-item-image">'))
					self.assertEqual(row.count("<td"), columns)
				self.assertIn('src="/files/line.png?size=full&amp;v=1"', rows[0])
				self.assertIn('src="/files/item.png"', rows[1])
				self.assertIn('src="/files/item.png"', rows[2])
				self.assertIn('<td class="ill-item-image"></td>', rows[3])

	def test_shipping_and_shop_documents_carry_no_prices(self):
		for folder in (
			"ill_delivery_note",
			"ill_packing_list",
			"ill_pick_list",
			"ill_receiving_report",
			"ill_material_request",
			"ill_work_order_traveler",
			"ill_fixture_schedule",
		):
			with self.subTest(folder=folder):
				self.assertNotRegex(render(folder, SAMPLES[folder]()), r"\$\s?\d")

	def test_delivery_note_lists_tracking_order_and_kit_contents(self):
		html = render("ill_delivery_note", SAMPLES["ill_delivery_note"]())
		self.assertIn("Packing Slip", html)
		self.assertIn("1Z999", html)
		self.assertIn("Includes 3 ea", html)

	def test_internal_build_text_stays_off_customer_documents(self):
		html = render("ill_quotation", sales_doc())
		self.assertNotIn("ILL-CTN-00297", html)
		self.assertNotIn("Build Description", html)
		self.assertIn("LED-HD-SW-I-27K-200-3M-WH-216.3-J(8E3F)", html)

	def test_work_order_traveler_keeps_the_build_description(self):
		html = render("ill_work_order_traveler", SAMPLES["ill_work_order_traveler"]())
		self.assertIn("Lead Length: 24.0", html)


BREAK = '<div class="page-break ill-page-break">'


class LineLayout(unittest.TestCase):
	"""Section header, fixture type above the line, additional notes below it, everywhere."""

	def assert_order(self, html, *parts):
		positions = [html.index(part) for part in parts]
		self.assertEqual(positions, sorted(positions), parts)

	def test_quotes_orders_and_invoices_keep_section_type_line_notes_order(self):
		doc = sales_doc(items=[line(additional_notes="Power supply for L1")])
		for folder in (
			"ill_quotation",
			"ill_quotation___msrp",
			"ill_sales_order",
			"ill_sales_order___msrp",
			"ill_sales_invoice",
		):
			with self.subTest(folder=folder):
				html = render(folder, doc)
				self.assert_order(
					html,
					'class="ill-section"',
					"Kitchen",
					'class="ill-type-line"',
					">A1<",
					"LED Tape - 2700K",
					'class="ill-line-note"',
					"Power supply for L1",
				)

	def test_each_line_is_one_table_row_so_page_breaks_cannot_split_it(self):
		html = render("ill_sales_order", sales_doc(items=[line(additional_notes="Power supply for L1")]))
		row = html[
			html.index('<tr class="ill-line-row') : html.index("</tr>", html.index('<tr class="ill-line-row'))
		]
		for part in ("Fixture type", ">A1<", "LED Tape - 2700K", "Power supply for L1"):
			self.assertIn(part, row)

	def test_dealer_documents_always_show_list_disc_and_net(self):
		doc = sales_doc(items=[line(discount_percentage=0, price_list_rate=0.51)])
		for folder in ("ill_quotation", "ill_sales_order", "ill_sales_invoice"):
			with self.subTest(folder=folder):
				html = render(folder, doc)
				for heading in (">List<", ">Disc<", ">Net<", ">Amount<"):
					self.assertIn(heading, html)
				self.assertIn('<span class="ill-none">&mdash;</span>', html)

	def test_catalog_tape_lines_show_spec_between_line_and_notes_and_a_connected_load(self):
		summary = "24VDC · 2.74 W/ft · Max run 16.4 ft · Length 72.00 ft · Load 197.3 W"
		doc = sales_doc(
			items=[
				line(additional_notes="Power supply for L1", ill_lp_summary=summary, ill_lp_watts=197.3),
				line(
					name="row2", idx=2, ill_lp_summary="24VDC · 10 W/ft", ill_lp_watts=50.0, is_alternative=1
				),
				line(name="row3", idx=3, ill_lp_summary="24VDC · 1 W/ft", ill_lp_watts=10.0),
			]
		)
		for folder in ("ill_quotation", "ill_quotation___msrp", "ill_sales_order", "ill_sales_order___msrp"):
			with self.subTest(folder=folder):
				html = render(folder, doc)
				self.assertNotIn("{{", html)
				row = html[
					html.index('<tr class="ill-line-row') : html.index(
						"</tr>", html.index('<tr class="ill-line-row')
					)
				]
				self.assert_order(
					row, "LED Tape - 2700K", 'class="ill-specs ill-power"', summary, "Power supply for L1"
				)
				self.assertIn("Connected load (LED)", html)
				self.assertIn("207.3 W", html)  # the alternative line is left out

	def test_documents_without_line_power_print_no_spec_or_load(self):
		for folder in ("ill_quotation", "ill_sales_order", "ill_sales_invoice"):
			with self.subTest(folder=folder):
				html = render(folder, sales_doc())
				self.assertNotIn("ill-power", html.split("</style>", 1)[1])
				self.assertNotIn("Connected load", html)

	def test_phone_numbers_print_formatted(self):
		self.assertEqual(PRINTING.ill_print_phone("5599167300"), "(559) 916-7300")
		self.assertEqual(PRINTING.ill_print_phone("+1 206-502-3521"), "(206) 502-3521")
		self.assertEqual(PRINTING.ill_print_phone("+86 13929110802"), "+86 13929110802")
		self.assertEqual(PRINTING.ill_print_phone("pat@example.com"), "pat@example.com")

	def test_lines_without_type_or_notes_get_no_extra_rows(self):
		html = render("ill_quotation", sales_doc(items=[line(ill_fixture_type="", additional_notes="")]))
		self.assertNotIn('class="ill-type-line"', html)
		self.assertNotIn('class="ill-line-note"', html)

	def test_rep_agency_stays_off_customer_documents(self):
		doc = sales_doc(sales_partner="Rep Co", referral_sales_partner="Rep Co")
		for folder in (
			"ill_quotation",
			"ill_quotation___msrp",
			"ill_sales_order",
			"ill_sales_order___msrp",
			"ill_sales_invoice",
		):
			with self.subTest(folder=folder):
				self.assertNotIn("Rep Co", render(folder, doc))

	def test_linked_documents_take_type_section_and_notes_from_their_source_lines(self):
		sources = {
			"Delivery Note Item": [
				Doc(
					name="dn1",
					ill_section_label="Theater",
					ill_fixture_type="T1",
					additional_notes="Hang left",
					so_detail="so1",
				)
			],
			"Purchase Order Item": [Doc(name="po1", ill_section_label="Bar", sales_order_item="so2")],
			"Sales Order Item": [
				Doc(name="so2", ill_section_label="", ill_fixture_type="B2", additional_notes="Dim to warm")
			],
		}
		FRAPPE.get_meta.return_value = Doc(has_field=lambda field: True)
		FRAPPE.get_all.side_effect = lambda doctype, filters=None, fields=None: [
			r for r in sources.get(doctype, []) if r.name in filters["name"][1]
		]
		try:
			packing = render(
				"ill_packing_list",
				Doc(
					name="PS-1",
					docstatus=1,
					items=[
						line(
							doctype="Packing Slip Item",
							dn_detail="dn1",
							ill_section_label="",
							ill_fixture_type="",
						)
					],
				),
			)
			receipt = render(
				"ill_receiving_report",
				Doc(
					name="PR-1",
					docstatus=1,
					items=[
						line(
							doctype="Purchase Receipt Item",
							purchase_order_item="po1",
							ill_section_label="",
							ill_fixture_type="",
							received_qty=1,
						)
					],
				),
			)
		finally:
			FRAPPE.get_all.side_effect = None
			FRAPPE.get_all.return_value = []
		self.assert_order(packing, "Theater", ">T1<", "LED Tape - 2700K", "Hang left")
		self.assert_order(receipt, "Bar", ">B2<", "LED Tape - 2700K", "Dim to warm")

	def test_purchase_order_shows_supplier_part_number_and_description(self):
		FRAPPE.get_meta.return_value = Doc(has_field=lambda field: True)
		FRAPPE.get_all.side_effect = lambda doctype, filters=None, fields=None: (
			[
				Doc(
					parent="CH-RA01-BK",
					supplier_part_no="ALP260",
					custom_supplier_description="2M Aluminum Profile\n\nAnodized",
				)
			]
			if doctype == "Item Supplier"
			else []
		)
		try:
			html = render(
				"ill_purchase_order",
				sales_doc(
					doctype="Purchase Order",
					supplier="Linea Lighting",
					items=[
						line(
							item_code="CH-RA01-BK", item_name="Rainier [SF]-Profile-BK", ill_section_label=""
						),
						line(
							name="r2", item_code="EC-RA01", item_name="Rainier Endcap", ill_section_label=""
						),
					],
				),
			)
		finally:
			FRAPPE.get_all.side_effect = None
			FRAPPE.get_all.return_value = []
		self.assertIn(">Supplier part no.<", html)
		self.assert_order(
			html,
			"ALP260",
			"2M Aluminum Profile\nAnodized",
			'Our part <span class="ill-our-code">CH-RA01-BK</span>',
		)
		# With supplier details our item name is left off; without them it leads the line.
		self.assertNotIn("Rainier [SF]-Profile-BK", html)
		self.assert_order(
			html, "&mdash;", "Rainier Endcap", 'Our part <span class="ill-our-code">EC-RA01</span>'
		)

	def test_purchase_order_line_supplier_description_leads(self):
		FRAPPE.get_meta.return_value = Doc(has_field=lambda field: True)
		FRAPPE.get_all.side_effect = lambda doctype, filters=None, fields=None: (
			[Doc(parent="CH-RA01-BK", supplier_part_no="ALP260", custom_supplier_description="From the item")]
			if doctype == "Item Supplier"
			else []
		)
		try:
			html = render(
				"ill_purchase_order",
				sales_doc(
					doctype="Purchase Order",
					supplier="Linea Lighting",
					items=[
						line(
							item_code="CH-RA01-BK",
							item_name="Rainier [SF]-Profile-BK",
							ill_section_label="",
							supplier_part_no="ALP260-B",
							ill_supplier_description="Edited on the line",
						)
					],
				),
			)
		finally:
			FRAPPE.get_all.side_effect = None
			FRAPPE.get_all.return_value = []
		self.assert_order(html, "ALP260-B", "Edited on the line", "CH-RA01-BK")
		self.assertNotIn("From the item", html)

	def test_request_for_quotation_shows_the_printed_suppliers_description(self):
		FRAPPE.get_meta.return_value = Doc(has_field=lambda field: True)
		calls = []

		def get_all(doctype, filters=None, fields=None):
			calls.append((doctype, filters))
			if doctype == "Item Supplier":
				return [
					Doc(
						parent="CH-RA01-BK",
						supplier_part_no="ALP260",
						custom_supplier_description="2M Profile",
					)
				]
			return []

		FRAPPE.get_all.side_effect = get_all
		try:
			doc = SAMPLES["ill_request_for_quotation"]()
			doc.vendor = "Linea Lighting"
			doc.items = [line(item_code="CH-RA01-BK", item_name="Rainier Profile", supplier_part_no="ALP260")]
			html = render("ill_request_for_quotation", doc)
		finally:
			FRAPPE.get_all.side_effect = None
			FRAPPE.get_all.return_value = []
		self.assert_order(html, "2M Profile", "CH-RA01-BK", "ALP260")
		self.assertNotIn("Rainier Profile", html)
		supplier_filters = [f for d, f in calls if d == "Item Supplier"]
		self.assertEqual(supplier_filters[0]["supplier"], "Linea Lighting")

	def test_vendor_documents_group_by_section_without_customer_fixture_types(self):
		html = render(
			"ill_purchase_order",
			sales_doc(
				doctype="Purchase Order",
				items=[line(doctype="Purchase Order Item", ill_fixture_type="", sales_order_item="so9")],
			),
		)
		self.assertIn('class="ill-section"', html)
		self.assertNotIn('class="ill-type-line"', html)

	def test_purchase_order_and_material_request_print_repeated_parts_once(self):
		def part(name, order, qty=1.0):
			return line(
				name=name,
				item_code="EC-CA01-GR-HO",
				item_name="End cap",
				qty=qty,
				uom="Ea",
				rate=0.18,
				amount=round(0.18 * qty, 2),
				ill_section_label="",
				ill_fixture_type="",
				description="End cap",
				sales_order=order,
				warehouse="Stores - ilL",
			)

		items = [part("r1", "SO-1"), part("r2", "SO-2"), part("r3", "SO-1")]
		html = render(
			"ill_purchase_order",
			sales_doc(doctype="Purchase Order", supplier_name="Vendor Co", items=items),
		)
		self.assertEqual(html.count("EC-CA01-GR-HO"), 1)
		self.assertIn("For orders SO-1, SO-2", html)
		self.assertIn("$0.54", html)
		self.assertEqual(html.count('<td class="ill-idx">'), 1)
		self.assertNotIn("{{", html)

		html = render(
			"ill_material_request",
			Doc(name="MR-1", docstatus=1, status="Pending", material_request_type="Purchase", items=items),
		)
		self.assertEqual(html.count('<td class="ill-idx">'), 1)
		self.assertIn(">3 ea<", html.replace("\n", ""))
		self.assertIn("For SO-1, SO-2", html)
		self.assertNotIn("{{", html)

		# A single linked order still reads "For order".
		html = render(
			"ill_purchase_order",
			sales_doc(doctype="Purchase Order", supplier_name="Vendor Co", items=[part("r1", "SO-1")]),
		)
		self.assertIn("For order SO-1", html)

	def test_page_break_check_starts_a_new_page_and_repeats_the_headings(self):
		# The item tables with ERPNext's per-line "Page Break" check.
		for folder in (
			"ill_quotation",
			"ill_quotation___msrp",
			"ill_sales_order",
			"ill_sales_order___msrp",
			"ill_sales_invoice",
			"ill_delivery_note",
			"ill_packing_list",
			"ill_purchase_order",
			"ill_request_for_quotation",
			"ill_receiving_report",
			"ill_purchase_invoice",
			"ill_material_request",
		):
			with self.subTest(folder=folder):
				doc = SAMPLES[folder]()
				first = line(name="r1", page_break=1, additional_notes="Mount high")
				second = line(name="r2", item_name="Second line")
				doc.items = [first, second]
				html = render(folder, doc)
				self.assertEqual(html.count(BREAK), 1)
				self.assertEqual(html.count("<thead>"), 2)
				position = 0
				for part in ("Mount high", BREAK, "<thead>", "Kitchen (continued)", "Second line"):
					position = html.index(part, position)
				doc.items = [line(name="r1"), second]
				html = render(folder, doc)
				self.assertNotIn(BREAK, html)
				self.assertEqual(html.count("<thead>"), 1)
				self.assertNotIn("(continued)", html)

	def test_only_the_fixture_schedule_uses_the_brand_typefaces(self):
		fonts = [
			(
				"ilL Poppins",
				400,
				"https://example.test/assets/illumenate_lighting/fonts/print/Poppins-Regular.ttf",
			)
		]
		with patch.object(PRINTING, "ill_print_fonts", lambda: fonts):
			for folder, sample in SAMPLES.items():
				with self.subTest(folder=folder):
					html = render(folder, sample())
					if folder in ("ill_fixture_schedule", "ill_fixture_schedule___msrp"):
						self.assertIn("@font-face", html)
						self.assertIn('class="ill-doc ill-brand"', html)
					else:
						self.assertNotIn("@font-face", html)
						self.assertNotIn("ilL Poppins", html)
						self.assertNotIn("ilL Manrope", html)
						self.assertIn('"Helvetica Neue", Helvetica, Arial, sans-serif', html)

	def test_msrp_schedule_prices_each_line_and_says_it_is_msrp(self):
		prices = {
			"lines": {"ROW-1": {"unit": 125.5, "amount": 502.0}},
			"total": 502.0,
			"unpriced": 1,
			"allowed": True,
		}
		with patch.object(PRINTING, "ill_print_schedule_prices", lambda doc: prices):
			html = render("ill_fixture_schedule___msrp", SAMPLES["ill_fixture_schedule___msrp"]())
		self.assertIn("Fixture Schedule (MSRP)", html)
		self.assertIn(">MSRP Unit<", html)
		self.assertIn(">MSRP Amount<", html)
		self.assertIn("$125.50", html)
		self.assertIn("$502.00", html)
		self.assertIn("MSRP total", html)
		self.assertIn("All prices are MSRP", html)
		self.assertIn("1 line is not priced", html)
		self.assert_order(html, "DL-4", "$502.00", "DL-6", "&mdash;")

	def test_msrp_schedule_shows_no_prices_without_pricing_permission(self):
		prices = {"lines": {}, "total": 0.0, "unpriced": 0, "allowed": False}
		with patch.object(PRINTING, "ill_print_schedule_prices", lambda doc: prices):
			html = render("ill_fixture_schedule___msrp", SAMPLES["ill_fixture_schedule___msrp"]())
		self.assertNotIn("$125", html)
		self.assertIn("shown only to users who can view pricing", html)

	def test_schedule_prices_need_pricing_permission(self):
		exports = types.ModuleType("exports")
		exports._check_pricing_permission = lambda: False
		exports._get_schedule_data = MagicMock()
		with patch.dict(sys.modules, {ROOT_PACKAGE + ".api.exports": exports}):
			info = PRINTING.ill_print_schedule_prices(Doc(name="SCHED-1"))
		self.assertFalse(info["allowed"])
		self.assertEqual(info["lines"], {})
		exports._get_schedule_data.assert_not_called()

	def test_schedule_prices_add_power_supply_sub_lines_to_the_total(self):
		exports = types.ModuleType("exports")
		exports._check_pricing_permission = lambda: True
		exports._get_schedule_data = MagicMock(
			return_value={
				"lines": [
					{
						"line_name": "R1",
						"qty": 2,
						"unit_price": 100.0,
						"line_total": 200.0,
						"driver_unit_price": 40.0,
						"driver_line_total": 80.0,
					},
					{"line_name": "R2", "qty": 1},
				]
			}
		)
		with patch.dict(sys.modules, {ROOT_PACKAGE + ".api.exports": exports}):
			info = PRINTING.ill_print_schedule_prices(Doc(name="SCHED-1"))
		self.assertEqual(info["total"], 280.0)
		self.assertEqual(info["unpriced"], 1)
		self.assertEqual(info["lines"]["R1"]["driver_amount"], 80.0)

	def test_fixture_schedule_uses_the_same_rows(self):
		html = render("ill_fixture_schedule", SAMPLES["ill_fixture_schedule"]())
		self.assert_order(html, "Kitchen", ">A1<", "DL-4", "Trim to match")


class Seeds(unittest.TestCase):
	def test_terms_records_and_default_formats_line_up(self):
		spec = importlib.util.spec_from_file_location("isolated_terms", MODULE / "print_terms.py")
		terms = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(terms)
		self.assertEqual(set(terms.RECORDS), set(PRINTING.TERMS.values()))
		source = (APP / "patches/seed_print_terms.py").read_text(encoding="utf-8")
		names = {json.loads(p.read_text(encoding="utf-8"))["name"] for p in FORMATS.glob("*/*.json")}
		for name in re.findall(r'": "(ilL [^"]+)"', source):
			self.assertIn(name, names)
		self.assertIn("illumenate_lighting.patches.seed_print_terms", (APP / "patches.txt").read_text())

	def test_print_helpers_are_registered_as_jinja_methods(self):
		hooks = (APP / "hooks.py").read_text(encoding="utf-8")
		for name in dir(PRINTING):
			if name.startswith("ill_print_"):
				self.assertIn(f"illumenate_lighting.illumenate_lighting.printing.{name}", hooks, name)


if __name__ == "__main__":
	unittest.main()
