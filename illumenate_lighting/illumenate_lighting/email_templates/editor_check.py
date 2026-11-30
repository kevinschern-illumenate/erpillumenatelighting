# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Email Template validate: warn when a table won't survive the composer's rich-text editor.

Templates made on the site skip the tests that hold the shipped ones to the rules in
blocks.py, and the damage only shows once someone sends with "Use HTML editor" off:
header labels run together in one cell, columns shift. Saving still goes through; this
says what to change.
"""

import frappe

from illumenate_lighting.illumenate_lighting.email_templates.blocks import editor_problems


def warn_if_not_editor_safe(doc, method=None):
	html = doc.get("response_html") if doc.get("use_html") else doc.get("response")
	problems = editor_problems(html)
	if not problems:
		return
	items = "".join(f"<li>{frappe.utils.escape_html(p)}</li>" for p in dict.fromkeys(problems))
	frappe.msgprint(
		"Tables in this template will break when it is sent from the email composer with "
		"<strong>Use HTML editor</strong> switched off:"
		f"<ul>{items}</ul>"
		"Use bold <code>&lt;td&gt;&lt;strong&gt;</code> cells for a header row, keep each cell "
		"to one line (put details after a middle dot), and put a line of text between tables.",
		title="Email tables",
		indicator="orange",
	)
