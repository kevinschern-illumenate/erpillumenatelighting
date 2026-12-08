"""Every brand label, described once. tools/label_layouts/build.py turns these into the ERPNext
label layouts (templates/labels/<key>.html and <key>_mono.html) and the list of gradient faces
the artwork needs. Sizes are inches, as the print files are named; rows and cells share the
space by weight.

A cell is ``(label, keys, weight, kind)`` or with a dict of options last. ``keys`` are context
keys tried in order (the first with a value prints). Kinds: pn, big, num, text, text2, notes
(see build.KINDS), checks (options=[...]), table (cols=[...], rows=n, key=list key), target
(an empty box for another sticker), of ("Carton 3 of 12" pair). A row is ``(weight, [cells])``;
the row "zones" is the Specifications and Certifications pair.
"""

PN = ("part_number", "item_code")
PRODUCT = ("product", "item_name")
LOT = ("lot", "wo")
ZONES = "zones"


def L(key, num, title, w, h, folder, file, face, rows, source="Work Order", footer=True, **kw):
	return dict(
		key=key,
		num=num,
		title=title,
		w=w,
		h=h,
		folder=folder,
		file=file,
		face=face,
		rows=rows,
		source=source,
		footer=footer,
		**kw,
	)


BOX = "02_Box_Labels"
WRAP = "03_Box_Wraps"
PACK = "04_Packaging_and_Operations"
SIGNS = "01_Building_Signs/Staging and receiving"

LABELS = [
	# ── Product box labels: brand face left of the fold, information face right ──
	L(
		"box_label_compact",
		"",
		"Product box label, compact",
		6,
		2.5,
		BOX,
		"Compact_6x2.5",
		dict(kind="side", width=3, content="logo"),
		[
			(1.5, [("Part number", PN, 1, "pn")]),
			(1, [("Product", PRODUCT, 1, "text")]),
			(1, [("Qty", ("qty",), 1, "num"), ("Lot / batch", LOT, 2, "num")]),
			(1.7, ZONES),
		],
	),
	L(
		"box_label_large",
		"",
		"Product box label, large",
		10,
		4,
		BOX,
		"Large_10x4",
		dict(kind="side", width=5, content="logo"),
		[
			(1.5, [("Part number", PN, 1, "pn")]),
			(1, [("Product", PRODUCT, 1, "text2")]),
			(
				1,
				[
					("Qty", ("qty",), 2.2, "num"),
					("Length", ("length",), 3, "num"),
					("Lot / batch", LOT, 4.4, "num"),
				],
			),
			(2, ZONES),
		],
	),
	L(
		"box_label_slim",
		"",
		"Product box label, slim",
		8,
		1.5,
		BOX,
		"Slim_8x1.5",
		dict(kind="side", width=2.75, content="logo"),
		[(1, [("Part number", PN, 1.1, "pn"), ("Product", PRODUCT, 1, "text2")]), (1, ZONES)],
		footer=False,
	),
	# ── Box wraps ──
	L(
		"wrap_halo",
		"01",
		"Halo wrap",
		8,
		3,
		WRAP,
		"01_Halo_8x3",
		dict(kind="side", width=4, content="logo"),
		[
			(1.6, [("Part number", PN, 1, "pn")]),
			(1, [("Product", PRODUCT, 1, "text")]),
			(1, [("Qty", ("qty",), 1, "num"), ("Lot", LOT, 2, "num")]),
			(1.9, ZONES),
		],
	),
	L(
		"wrap_right_hand",
		"02",
		"Right-hand wrap",
		8,
		3,
		WRAP,
		"02_Right-hand_wrap_8x3",
		dict(kind="side", width=4, content="wordmark", right=True),
		[
			(1.6, [("Part number", PN, 1, "pn")]),
			(1, [("Description", PRODUCT, 1, "text")]),
			(1, [("Quantity", ("qty",), 1, "num"), ("Lot / batch", LOT, 2, "num")]),
			(1.9, ZONES),
		],
	),
	L(
		"wrap_paper_band",
		"03",
		"Paper band wrap",
		8,
		3,
		WRAP,
		"03_Paper_band_8x3",
		dict(kind="band", width=4, content="paper"),
		[
			(1.6, [("Part number", PN, 1, "pn")]),
			(1, [("Description", PRODUCT, 1, "text")]),
			(
				1,
				[
					("Quantity", ("qty",), 1, "num"),
					("Length", ("length",), 1.3, "num"),
					("Lot", LOT, 1.6, "num"),
				],
			),
			(1.9, ZONES),
		],
	),
	L(
		"wrap_extrusion",
		"05",
		"Extrusion wrap",
		10,
		1.75,
		WRAP,
		"05_Extrusion_10x1.75",
		dict(kind="side", width=3.5, content="title", title="Extrusion", icon="profile"),
		[
			(1, [("Part number", PN, 1.6, "pn"), ("Profile / description", PRODUCT, 1.6, "text2")]),
			(
				1,
				[
					("Finish", ("finish",), 1, "num"),
					("Length", ("length",), 1, "num"),
					("Lens", ("lens",), 1, "num"),
					("Qty", ("qty",), 0.7, "num"),
				],
			),
		],
		footer=False,
	),
	L(
		"wrap_fixture_kit",
		"06",
		"Fixture kit wrap",
		10,
		4,
		WRAP,
		"06_Fixture_kit_10x4",
		dict(kind="side", width=4, content="title", title="Fixture kit", icon="box"),
		[
			(1.4, [("Part number", PN, 1, "pn")]),
			(1, [("Project", ("project",), 1.3, "text"), ("Room", ("room", "section"), 1, "text")]),
			(
				1,
				[
					("Fixture tag", ("fixture_tag", "fixture_type"), 1, "num"),
					("Run / segment", ("run", "subcomponent"), 1, "text"),
				],
			),
			(1.4, [("Kit contents", ("contents", "item_name"), 2.6, "text2"), ("Carton", None, 1, "of")]),
			(1.7, ZONES),
		],
	),
	L(
		"wrap_small_parts",
		"07",
		"Small parts wrap",
		6,
		2.25,
		WRAP,
		"07_Small_parts_6x2.25",
		dict(kind="side", width=2.25, content="title", title="Small parts", icon="tag"),
		[
			(1.4, [("Part number", PN, 1, "pn")]),
			(1, [("Description", PRODUCT, 1, "text")]),
			(1, [("Qty", ("qty",), 1, "num"), ("Finish / color", ("finish", "color"), 2, "text")]),
			(1.5, ZONES),
		],
		footer=False,
	),
	L(
		"wrap_power_supply",
		"08",
		"Power supply wrap",
		8.5,
		3,
		WRAP,
		"08_Power_supply_8.5x3",
		dict(kind="side", width=3.25, content="title", title="Power supply", icon="power"),
		[
			(1.5, [("Part number", PN, 1, "pn")]),
			(1, [("Model / description", PRODUCT, 1, "text")]),
			(
				1,
				[
					("Input", ("input_voltage",), 1, "num"),
					("Output", ("output_voltage", "voltage"), 1, "num"),
				],
			),
			(
				1,
				[
					("Rated power", ("rated_power", "watts"), 1, "num"),
					("Dimming type", ("dimming",), 1, "num"),
				],
			),
			(1.7, ZONES),
		],
	),
	L(
		"wrap_top_to_front",
		"09",
		"Top-to-front wrap",
		4,
		6.5,
		WRAP,
		"09_Top-to-front_4x6.5",
		dict(kind="header", height=3, content="logo_title", title="Finished fixture", icon="pendant"),
		[
			(1.5, [("Part number", PN, 1, "pn")]),
			(1, [("Fixture / description", PRODUCT, 1, "text")]),
			(
				1,
				[
					("Project", ("project",), 1.4, "text"),
					("Fixture tag", ("fixture_tag", "fixture_type"), 1, "num"),
				],
			),
			(
				1,
				[
					("Length", ("length",), 1, "num"),
					("CCT / color", ("cct", "color"), 1, "num"),
					("Qty", ("qty",), 0.7, "num"),
				],
			),
			(1.6, ZONES),
		],
	),
	# ── Packaging and operations ──
	L(
		"end_panel_wrap",
		"01",
		"End-panel fixture wrap",
		8,
		2.5,
		PACK,
		"01_End_panel_fixture_wrap_8x2.5",
		dict(kind="side", width=2.5, content="field", field=("Fixture tag", ("fixture_tag", "fixture_type"))),
		[
			(
				1.4,
				[
					("Part number", PN, 1.5, "pn"),
					("Project / room", ("project", "section"), 1, "text"),
					("Order", ("order", "so"), 0.9, "text"),
				],
			),
			(
				1,
				[("Product", PRODUCT, 2.4, "text"), ("Qty", ("qty",), 0.6, "num"), ("Carton", None, 1, "of")],
			),
			(1.3, ZONES),
		],
	),
	L(
		"inventory_wrap",
		"02",
		"Inventory sticker wrap",
		9,
		3,
		PACK,
		"02_Inventory_sticker_wrap_9x3",
		dict(kind="side", width=3, content="logo"),
		[
			(1.5, [("Part number", PN, 1.6, "pn"), ("Inventory sticker", None, 1, "target")]),
			(1, [("Description", PRODUCT, 1, "text")]),
			(
				1,
				[
					("Lot / batch", LOT, 1.3, "num"),
					("Qty", ("qty",), 0.6, "num"),
					("Project / order", ("project", "so"), 1.6, "text"),
				],
			),
			(1.7, ZONES),
		],
	),
	L(
		"bag_header",
		"03",
		"Fold-over bag header",
		4,
		4,
		PACK,
		"03_Fold_over_bag_header_4x4",
		dict(kind="fold_top", height=2, content="logo_title", title="Accessory kit"),
		[
			(1.2, [("Part number", PN, 2, "pn"), ("Qty", ("qty",), 1, "num")]),
			(1, [("Contents / description", ("contents", "item_name"), 1, "text2")]),
			(1.3, ZONES),
		],
		footer=False,
	),
	L(
		"packed_by_oval",
		"05",
		"Packed-by oval",
		3,
		1.5,
		PACK,
		"05_Packed_by_oval_3x1.5",
		dict(kind="oval"),
		[],
		footer=False,
		cut="oval",
	),
	L(
		"reel_flange_disc",
		"06",
		"Reel flange disc",
		6,
		6,
		PACK,
		"06_Reel_flange_disc_6x6",
		dict(kind="disc"),
		[],
		source="ilL-Reel",
		footer=False,
		cut="disc",
	),
	L(
		"reel_balance_log",
		"07",
		"Reel balance log",
		4,
		4,
		PACK,
		"07_Reel_balance_log_4x4",
		dict(kind="header", height=0.95, content="title", title="Reel balance", icon="reel"),
		[
			(1, [("Part number", PN, 1.4, "pn"), ("Reel ID", ("reel_id",), 1, "num")]),
			(
				1,
				[
					("Starting length", ("starting_length",), 1.4, "num"),
					("Unit (ft / m)", ("unit",), 1, "num"),
				],
			),
			(
				4.2,
				[
					(
						"Balance",
						None,
						1,
						"table",
						dict(
							cols=["Date", "Cut length", "Remaining", "By"],
							rows=6,
							key="balance",
							widths=[1, 1.1, 1.1, 0.7],
						),
					)
				],
			),
		],
		source="ilL-Reel",
		footer=False,
	),
	L(
		"extrusion_end",
		"08",
		"Extrusion end label",
		3,
		1.5,
		PACK,
		"08_Extrusion_end_label_3x1.5",
		dict(kind="header", height=0.36, content="wordmark"),
		[
			(1.2, [("Profile / part number", PN, 1, "pn")]),
			(
				1,
				[
					("Finish", ("finish",), 1.2, "num"),
					("Length", ("length",), 1.2, "num"),
					("Qty", ("qty",), 0.7, "num"),
				],
			),
		],
		footer=False,
	),
	L(
		"accessory_pouch",
		"09",
		"Accessory pouch",
		3,
		2,
		PACK,
		"09_Accessory_pouch_3x2",
		dict(kind="header", height=0.5, content="title", title="Accessory pouch"),
		[
			(1.2, [("Part number", PN, 1, "pn")]),
			(1, [("Description", PRODUCT, 1, "text")]),
			(1, [("Finish", ("finish",), 1.5, "num"), ("Qty", ("qty",), 1, "num")]),
		],
		footer=False,
	),
	L(
		"shelf_bin",
		"10",
		"Shelf bin locator",
		4,
		2,
		PACK,
		"10_Shelf_bin_locator_4x2",
		dict(kind="side", width=1.35, content="field", field=("Bin", ("location_code", "bin")), big=True),
		[
			(1.2, [("SKU / part number", ("part_number", "item_code", "sku"), 1, "pn")]),
			(1, [("Description", ("description", "item_name"), 1, "text")]),
			(1, [("Reorder at", ("reorder_at",), 1, "num"), ("Unit", ("unit", "uom"), 1, "num")]),
		],
		source="ilL-Reel-Location",
		footer=False,
		barcode="barcode",
	),
	L(
		"neon_feed",
		"11",
		"Neon feed detail",
		5,
		3,
		PACK,
		"11_Neon_feed_detail_5x3",
		dict(kind="header", height=0.5, content="title", title="Neon feed detail"),
		[
			(1, [("Part number", PN, 1.3, "pn"), ("Fixture tag", ("fixture_tag", "fixture_type"), 1, "num")]),
			(
				1,
				[
					(
						"Feed orientation",
						("feed",),
						1,
						"checks",
						dict(options=["End", "Side", "Bottom", "Other"]),
					)
				],
			),
			(1.3, [("Viewing reference / sketch note", ("feed_note", "notes"), 1, "text2")]),
			(
				1,
				[
					("Whip length", ("whip_length",), 1, "num"),
					("Run / segment", ("run", "subcomponent"), 1, "text"),
					("Finished length", ("length",), 1, "num"),
				],
			),
		],
		footer=False,
	),
	L(
		"cut_bundle",
		"12",
		"Cut bundle",
		6,
		2,
		PACK,
		"12_Cut_bundle_6x2",
		dict(
			kind="side",
			width=1.8,
			content="field_title",
			title="Cut bundle",
			field=("Fixture tag", ("fixture_tag", "fixture_type")),
		),
		[
			(
				1,
				[
					("Part number", PN, 1.5, "pn"),
					("Run / segment", ("run", "subcomponent"), 1, "text"),
					("Cut length", ("cut_length", "length"), 1, "num"),
				],
			),
			(
				1,
				[
					("Project / room", ("project", "section"), 1.5, "text"),
					("Qty", ("qty",), 0.5, "num"),
					("Material / finish", ("finish", "material"), 1.2, "text"),
				],
			),
		],
		footer=False,
	),
	L(
		"sample_tag",
		"13",
		"Finish and lens sample",
		3,
		2.5,
		PACK,
		"13_Finish_and_lens_sample_3x2.5",
		dict(kind="header", height=0.55, content="title", title="Sample"),
		[
			(1.2, [("Series / part number", PN, 1, "pn")]),
			(1, [("Finish", ("finish",), 1, "num"), ("Lens / optic", ("lens",), 1, "num")]),
			(1, [("CCT / color", ("cct", "color"), 1, "num"), ("Sample ID", ("sample_id",), 1, "num")]),
		],
		footer=False,
	),
	L(
		"lead_supply_end",
		"14",
		"Lead ID, supply end",
		3,
		1.25,
		PACK,
		"14_Lead_ID_supply_end_3x1.25",
		dict(kind="side", width=1.05, content="tag", title="Supply end"),
		[
			(1, [("Fixture tag", ("fixture_tag", "fixture_type"), 1, "num")]),
			(1, [("Run / segment", ("run", "subcomponent"), 1, "text")]),
		],
		footer=False,
	),
	L(
		"lead_fixture_end",
		"15",
		"Lead ID, fixture end",
		3,
		1.25,
		PACK,
		"15_Lead_ID_fixture_end_3x1.25",
		dict(kind="side", width=1.05, content="tag", title="Fixture end", gold=True),
		[
			(1, [("Fixture tag", ("fixture_tag", "fixture_type"), 1, "num")]),
			(1, [("Run / segment", ("run", "subcomponent"), 1, "text")]),
		],
		footer=False,
	),
	L(
		"carton_contents",
		"17",
		"Carton contents",
		4,
		6,
		PACK,
		"17_Carton_contents_4x6",
		dict(kind="header", height=1.03, content="title", title="Carton contents", icon="box"),
		[
			(
				1,
				[
					("Project / dealer", ("project", "customer"), 1.6, "text"),
					("Order", ("order", "so"), 1, "text"),
				],
			),
			(
				1,
				[
					("Carton", None, 1, "of"),
					("Packed by", ("packed_by",), 1, "text"),
					("Date", ("packed_on",), 1, "text"),
				],
			),
			(
				4.6,
				[
					(
						"Contents",
						None,
						1,
						"table",
						dict(cols=["Part number / description", "Qty"], rows=4, key="items", widths=[3.6, 1]),
					)
				],
			),
			(1.9, [("Notes", ("notes",), 1, "notes")]),
		],
		footer=True,
		footer_lead=True,
	),
	L(
		"final_inspection",
		"18",
		"Final inspection",
		4,
		3,
		PACK,
		"18_Final_inspection_4x3",
		dict(kind="header", height=0.55, content="title", title="Final inspection", icon="check-circle"),
		[
			(1, [("Part number", PN, 1.6, "pn"), ("Order", ("order", "so"), 1, "text")]),
			(
				1,
				[
					(
						"Checks completed",
						("checks",),
						1,
						"checks",
						dict(options=["Item ID", "Quantity", "Finish", "Packaging"]),
					)
				],
			),
			(
				1,
				[
					("Disposition", ("disposition",), 1.25, "checks", dict(options=["Release", "Hold"])),
					("Inspector", ("inspector",), 1, "text"),
					("Date", ("inspected_on",), 0.75, "text"),
				],
			),
			(1, [("Notes", ("notes",), 1, "text")]),
		],
		footer=False,
	),
	L(
		"return_intake",
		"19",
		"Return intake",
		4,
		3,
		PACK,
		"19_Return_intake_4x3",
		dict(kind="header", height=0.55, content="title", title="Return intake"),
		[
			(
				1,
				[
					("RMA / reference", ("rma", "reference"), 1.4, "num"),
					("Received", ("received",), 1, "text"),
				],
			),
			(1, [("Part number", PN, 2, "pn"), ("Qty", ("qty",), 0.7, "num")]),
			(1.3, [("Reported issue", ("issue", "notes"), 1, "text2")]),
			(
				1,
				[
					("Received by", ("received_by",), 1, "text"),
					("Location", ("location", "shelf"), 1, "text"),
				],
			),
		],
		footer=False,
	),
	L(
		"attic_stock",
		"20",
		"Attic stock handoff",
		4,
		3,
		PACK,
		"20_Attic_stock_handoff_4x3",
		dict(kind="header", height=0.55, content="title", title="Attic stock"),
		[
			(1, [("Part number", PN, 1, "pn")]),
			(1, [("Project", ("project",), 1.3, "text"), ("Room", ("room", "section"), 1, "text")]),
			(1, [("Finish / CCT", ("finish", "cct"), 1.3, "text"), ("Spare qty", ("qty",), 1, "num")]),
			(1, [("Storage location", ("storage_location",), 1, "text")]),
			(
				1,
				[
					("Handoff date", ("handoff_date",), 1, "text"),
					("Received by", ("received_by",), 1, "text"),
				],
			),
		],
		footer=False,
	),
	# ── Pickup tags (building signs folder, printed per order) ──
	L(
		"pickup_tag",
		"10",
		"Pickup tag",
		6,
		4,
		SIGNS,
		"10_Pickup_Tags_6x4in",
		dict(kind="header", height=1.05, content="title", title="Ready for pickup", icon="check-circle"),
		[
			(1.2, [("Dealer / company", ("customer", "dealer"), 1, "big")]),
			(1, [("Project", ("project",), 1, "text")]),
			(1, [("Order number", ("order", "so"), 1.6, "num"), ("Package", None, 1, "of")]),
		],
	),
	L(
		"pickup_tag_half",
		"10",
		"Pickup tag, half letter",
		8.5,
		5.5,
		SIGNS,
		"10_Pickup_Tags_8.5x5.5in",
		dict(kind="header", height=1.3, content="title", title="Ready for pickup", icon="check-circle"),
		[
			(1.2, [("Dealer / company", ("customer", "dealer"), 1, "big")]),
			(1, [("Project", ("project",), 1, "text")]),
			(1, [("Order number", ("order", "so"), 1.6, "num"), ("Package", None, 1, "of")]),
		],
	),
]
