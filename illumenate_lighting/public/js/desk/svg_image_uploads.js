// Frappe 16's uploader matches each allowed MIME type as a regular expression, so the
// "+" in "image/svg+xml" never matches an SVG and Attach Image fields skip every SVG.
// Allowing ".svg" too lets the uploader match SVGs by extension (owner, 2026-12-02).
(() => {
	const proto = frappe.ui.form.ControlAttachImage?.prototype;
	if (!proto?.set_upload_options) return;
	const original = proto.set_upload_options;
	proto.set_upload_options = function (...args) {
		const result = original.apply(this, args);
		const types = this.upload_options?.restrictions?.allowed_file_types;
		if (types?.includes("image/svg+xml") && !types.includes(".svg")) types.push(".svg");
		return result;
	};
})();
