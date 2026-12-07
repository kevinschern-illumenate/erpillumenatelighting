// ERPNext's Item link formatter shows "ITEM-CODE: Item Name" in every grid where the row
// carries both item_code and item_name (quotations, orders, invoices, delivery notes...).
// Our codes are self-describing and item_name has its own column, so show the code alone.
// Set now (ERPNext's bundle loads first) and again on app_ready in case anything resets it.
(() => {
	const formatItemLink = (value, doc) => {
		// Keep ERPNext's fallback: an empty code shows the item name instead of a blank cell.
		if (!value && doc?.item_name) return doc.item_name;
		return value;
	};
	const apply = () => {
		frappe.form.link_formatters = frappe.form.link_formatters || {};
		frappe.form.link_formatters["Item"] = formatItemLink;
	};
	apply();
	$(document).on("app_ready", apply);
})();
