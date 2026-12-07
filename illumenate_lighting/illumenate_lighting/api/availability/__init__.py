# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Component availability: can a quote or order line ship, be built now, or when?

See docs/COMPONENT_AVAILABILITY_PDR_2026_12.md. Modules:

- ``scope``: which warehouses count (settings on ilL-Production-Settings).
- ``eta``: the one ETA rule for open purchase supply.
- ``engine``: pure allocation and verdicts over plain dicts (no Frappe).
- ``structure``: explode document lines into component demand (BOM, bundle, WO).
- ``supply``: Bins, open POs, open MRs and Work Orders, batched.
- ``document``: evaluate one Quotation / Sales Order.
- ``desk``: whitelisted endpoints for the desk Availability tab.
"""
