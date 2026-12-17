"""Not Fully Launched gets its first values: the 39 products whose Webflow Products item had the
"Not fully launched" switch on when the field was added (read from Webflow, 2026-12-17).

Stored directly (products are not saved). Runs before any sync can send the new field, so the
switch is not turned off in Webflow for these products.
"""

import frappe

PRODUCTS = (
	"lin-lgo-sw",
	"non-uch-sw",
	"non-ucl-sw",
	"non-rsk-sw",
	"flra-pth01",
	"flra-pwr",
	"flra-spt01",
	"kit-sn01",
	"kit-sl02",
	"kit-tr03",
	"kit-tr01",
	"kit-tr02",
	"kit-sl03",
	"kit-ne03",
	"kit-ne02",
	"kit-ne01",
	"ill-ca02-dw",
	"ill-ca02-fs",
	"ill-ca02-sw",
	"kit-ca02",
	"ill-ca02-tw",
	"kit-ca03",
	"kit-el03",
	"ill-ca01-tw",
	"ill-ca01-dw",
	"ill-ca01-fs",
	"kit-az01",
	"ill-az01-tw",
	"opt-dt-sw",
	"kit-bn01",
	"flra-pth02",
	"flra-wll01",
	"kit-ca01",
	"kit-sl01",
	"advatek-pixlite-e16-s-mk3",
	"flra-spt02",
	"kit-ch02",
	"kit-ra05",
	"kit-ra02",
)


def execute():
	doctype = "ilL-Webflow-Product"
	if not frappe.db.has_column(doctype, "not_fully_launched"):
		return
	for name in PRODUCTS:
		if frappe.db.exists(doctype, name):
			frappe.db.set_value(doctype, name, "not_fully_launched", 1, update_modified=False)
