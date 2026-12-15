// "Edit in Catalog Studio" from the Desk (Catalog Studio PDR WP 1.4): a button on the form of any
// catalog record the Studio can edit, and an Actions item on those lists for the ticked rows.
// Only catalog staff see either; the Studio's own DocType list decides which forms qualify.
(() => {
	const DOCTYPES = "/api/method/illumenate_lighting.illumenate_lighting.catalog_studio.api.doctypes";
	const ROLES = ["ilL Catalog Publisher", "System Manager"];
	const LABEL = "Edit in Catalog Studio";
	const MAX_LIST = 100; // Keeps the /catalog-studio?open=... address a safe length.
	let known = null;

	const isStaff = () =>
		frappe.session?.user === "Administrator" || ROLES.some((role) => frappe.user?.has_role?.(role));

	// The authorable DocTypes, fetched once per page load. Any failure means "none".
	const authorable = () => {
		if (!known) {
			known = fetch(DOCTYPES, { credentials: "same-origin", headers: { Accept: "application/json" } })
				.then((response) => (response.ok ? response.json() : { message: [] }))
				.then((data) => new Set((data.message || []).map((row) => row.doctype)))
				.catch(() => new Set());
		}
		return known;
	};

	const studioUrl = (doctype, names) =>
		"/catalog-studio?" + names.map((name) => "open=" + encodeURIComponent(`${doctype}:${name}`)).join("&");

	const open = (doctype, names) => window.open(studioUrl(doctype, names), "_blank", "noopener");

	function onFormRefresh(_event, frm) {
		if (!frm || !frm.doc || frm.is_new?.() || frm.doc.__islocal || !isStaff()) return;
		authorable().then((doctypes) => {
			if (!doctypes.has(frm.doctype) || window.cur_frm !== frm) return;
			frm.add_custom_button(__(LABEL), () => open(frm.doctype, [frm.doc.name]));
		});
	}

	function addListAction() {
		const list = window.cur_list;
		if (!list || !list.doctype || list.__ill_catalog_studio || !isStaff()) return;
		authorable().then((doctypes) => {
			if (!doctypes.has(list.doctype) || list.__ill_catalog_studio || !list.page?.add_actions_menu_item) return;
			list.__ill_catalog_studio = true;
			list.page.add_actions_menu_item(
				__(LABEL),
				() => {
					const names = list.get_checked_items(true) || [];
					if (!names.length) return;
					if (names.length > MAX_LIST) {
						frappe.msgprint(__("Open up to {0} records at once in Catalog Studio.", [MAX_LIST]));
						return;
					}
					open(list.doctype, names);
				},
				false,
			);
		});
	}

	let timer = null;
	const scheduleList = () => {
		clearTimeout(timer);
		timer = setTimeout(addListAction, 300);
	};

	$(document).on("form-refresh", onFormRefresh);
	$(document).on("app_ready", scheduleList);
	frappe.router?.on?.("change", scheduleList);
	window.addEventListener("popstate", scheduleList);

	window.illCatalogStudioLinks = { studioUrl, onFormRefresh, addListAction, MAX_LIST };
})();
