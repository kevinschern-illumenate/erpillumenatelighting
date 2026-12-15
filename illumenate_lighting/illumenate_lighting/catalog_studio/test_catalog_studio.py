"""Installed-site Catalog Studio runs: real saves, rollbacks, conflicts and owner scoping.

The engine commits its own receipts and changesets, so every test removes its unique data.
"""

import json

import frappe
from frappe.tests import IntegrationTestCase

from illumenate_lighting.illumenate_lighting.catalog_studio import api, recipes
from illumenate_lighting.portal_staff_permissions import apply_staff_permissions

CHANGESET = "ilL-Catalog-Changeset"
AUDIT = "ilL-Catalog-Import"
RECIPE = "ilL-Catalog-Recipe"


class TestCatalogStudio(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		apply_staff_permissions()

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.prefix = "ZZSTUDIO-" + frappe.generate_hash(length=8)
		self.users, self.records = [], []
		self.addCleanup(self.cleanup)
		self.user = self.make_user("a")
		# a fixture that must survive the engine's rollbacks.
		frappe.db.commit()  # nosemgrep
		frappe.set_user(self.user)

	def make_user(self, suffix):
		email = f"{self.prefix.lower()}-{suffix}@example.invalid"
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": "Catalog Studio test",
				"send_welcome_email": 0,
				"user_type": "System User",
				"roles": [{"role": "ilL Catalog Publisher"}],
			}
		).insert(ignore_permissions=True)
		self.users.append(email)
		return email

	def cleanup(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		for doctype, name in reversed(self.records):
			if frappe.db.exists(doctype, name):
				frappe.delete_doc(doctype, name, ignore_permissions=True, force=True)
		for user in self.users:
			frappe.db.delete(AUDIT, {"user": user})
			frappe.db.delete(CHANGESET, {"owner": user})
			frappe.db.delete(RECIPE, {"owner": user})
			frappe.delete_doc("User", user, ignore_permissions=True, force=True)
		# endpoint commits require durable removal of unique test data.
		frappe.db.commit()  # nosemgrep

	def changeset(self, ops):
		created = api.create_changeset(ops=json.dumps(ops))
		return created["name"], created["revision"]

	def apply(self, ops, mode="Apply"):
		name, revision = self.changeset(ops)
		result = api.run(name, mode, revision)
		for row in result["results"]:
			if row["op"] == "create" and row["name"] and mode == "Apply":
				self.records.append((row["doctype"], row["name"]))
		return name, result

	def test_standalone_records_apply_together_with_a_receipt(self):
		uom, brand = self.prefix + "-UOM", self.prefix + "-BRAND"
		name, result = self.apply(
			[
				{"id": "u", "op": "create", "doctype": "UOM", "values": {"uom_name": uom}},
				{"id": "b", "op": "create", "doctype": "Brand", "values": {"brand": brand}},
			]
		)
		self.assertEqual(result["status"], "Applied", result)
		self.assertTrue(frappe.db.exists("UOM", uom))
		self.assertTrue(frappe.db.exists("Brand", brand))
		receipt = frappe.get_doc(AUDIT, result["receipt"])
		self.assertEqual((receipt.mode, receipt.changeset, receipt.created_count), ("Apply", name, 2))
		self.assertEqual(frappe.db.get_value(CHANGESET, name, "status"), "Applied")
		refused = api.run(name, "Apply")
		self.assertEqual(refused["status"], "Refused")

	def test_validate_and_dry_run_save_nothing(self):
		brand = self.prefix + "-DRY"
		for mode in ("Validate", "Dry Run"):
			_name, result = self.apply(
				[{"id": "b", "op": "create", "doctype": "Brand", "values": {"brand": brand}}], mode
			)
			self.assertEqual(result["status"], "Passed", result)
			self.assertFalse(frappe.db.exists("Brand", brand))
			self.assertEqual(bool(result["receipt"]), mode == "Dry Run")

	def test_updates_record_before_images_merge_other_fields_and_stop_on_conflicts(self):
		brand = self.prefix + "-EDIT"
		self.apply(
			[
				{
					"id": "c",
					"op": "create",
					"doctype": "Brand",
					"values": {"brand": brand, "description": "one"},
				}
			]
		)
		loaded = api.load("Brand", json.dumps([brand]))["records"][0]

		def edit(op_id, value, base):
			return {
				"id": op_id,
				"op": "update",
				"doctype": "Brand",
				"name": brand,
				"base_modified": loaded["modified"],
				"set": {"description": value},
				"base": {"description": base},
			}

		_name, result = self.apply([edit("e1", "two", "one")])
		self.assertEqual(result["status"], "Applied", result)
		self.assertEqual(frappe.db.get_value("Brand", brand, "description"), "two")
		before = json.loads(frappe.db.get_value(AUDIT, result["receipt"], "before_json"))
		self.assertEqual(before[0]["values"], {"description": "one"})

		# Loaded before e1 applied, and e1 changed the same field differently: a conflict.
		_name, result = self.apply([edit("e2", "three", "one")])
		self.assertEqual((result["status"], result["stage"]), ("Failed", "validate"), result)
		self.assertEqual(
			result["conflicts"]["e2"]["description"], {"base": "one", "theirs": "two", "mine": "three"}
		)
		self.assertEqual(frappe.db.get_value("Brand", brand, "description"), "two")

		# Still loaded before e1, but its base matches the record now: the edit applies on top.
		_name, result = self.apply([edit("e3", "three", "two")])
		self.assertEqual(result["status"], "Applied", result)
		self.assertEqual(frappe.db.get_value("Brand", brand, "description"), "three")

	def test_changesets_are_private_to_their_owner(self):
		name, _revision = self.changeset([])
		other = self.make_user("b")
		frappe.set_user("Administrator")
		frappe.db.commit()  # nosemgrep
		frappe.set_user(other)
		self.assertFalse(frappe.has_permission(CHANGESET, "read", doc=name))
		self.assertNotIn(name, [row["name"] for row in api.changesets()])
		frappe.set_user(self.user)
		self.assertTrue(frappe.has_permission(CHANGESET, "write", doc=name))
		api.discard_changeset(name)
		self.assertFalse(frappe.db.exists(CHANGESET, name))

	def test_recipes_are_private_unless_shared_and_built_ins_read_only(self):
		frappe.set_user("Administrator")
		recipes.sync_builtin()
		frappe.db.commit()  # nosemgrep
		frappe.set_user(self.user)
		body = {"records": {"Brand": [{"brand": self.prefix + "-RCP"}]}, "external_links": {}}
		mine = api.save_recipe(self.prefix + " recipe", body=json.dumps(body), code=self.prefix)
		self.assertEqual(mine["record_count"], 1)
		self.assertIn(mine["name"], [row["name"] for row in api.recipe_list(kind="Records")])
		builtin = frappe.get_all(RECIPE, filters={"builtin": 1}, pluck="name", limit=1)
		if builtin:
			self.assertTrue(frappe.has_permission(RECIPE, "read", doc=builtin[0]))
			self.assertFalse(frappe.has_permission(RECIPE, "write", doc=builtin[0]))

		other = self.make_user("r")
		frappe.set_user("Administrator")
		frappe.db.commit()  # nosemgrep
		frappe.set_user(other)
		self.assertFalse(frappe.has_permission(RECIPE, "read", doc=mine["name"]))
		self.assertNotIn(mine["name"], [row["name"] for row in api.recipe_list()])

		frappe.set_user(self.user)
		api.save_recipe(self.prefix + " recipe", body=json.dumps(body), shared=1, name=mine["name"])
		frappe.db.commit()  # nosemgrep
		frappe.set_user(other)
		self.assertTrue(frappe.has_permission(RECIPE, "read", doc=mine["name"]))
		self.assertFalse(frappe.has_permission(RECIPE, "write", doc=mine["name"]))

		frappe.set_user(self.user)
		made = api.recipe_run(mine["name"], code=self.prefix + "X", series=self.prefix + "X")
		self.assertEqual(made["records"], [{"doctype": "Brand", "values": {"brand": self.prefix + "X-RCP"}}])
		api.delete_recipe(mine["name"])
		self.assertFalse(frappe.db.exists(RECIPE, mine["name"]))

	def test_a_changeset_saves_as_a_recipe_and_media_rows_round_trip(self):
		brand = self.prefix + "-SAVE"
		name, _revision = self.changeset(
			[{"id": "b", "op": "create", "doctype": "Brand", "values": {"brand": brand}}]
		)
		saved = api.save_recipe(self.prefix + " from changeset", changeset=name, code=self.prefix)
		self.assertEqual(saved["record_count"], 1)
		self.assertEqual(api.recipe(saved["name"])["body"]["records"], {"Brand": [{"brand": brand}]})
		rows = [
			{
				"product_slug": "nowhere-" + self.prefix.lower(),
				"role": "hero",
				"file_url_or_zip_path": "/files/x.png",
			}
		]
		detail = api.changeset(name)
		api.save_changeset(name, detail["revision"], media_rows=json.dumps({"rows": rows}))
		self.assertEqual(api.changeset(name)["media"], {"rows": rows, "zip": None})
		# The product does not exist: the media plan fails the check and nothing is saved.
		result = api.run(name, "Validate")
		self.assertEqual(result["status"], "Failed", result)
		self.assertEqual(result["summary"]["media_errors"], 1, result)
		self.assertFalse(frappe.db.exists("Brand", brand))

	def test_revert_restores_an_update_and_marks_the_original_reverted(self):
		brand = self.prefix + "-UNDO"
		self.apply(
			[
				{
					"id": "c",
					"op": "create",
					"doctype": "Brand",
					"values": {"brand": brand, "description": "one"},
				}
			]
		)
		loaded = api.load("Brand", json.dumps([brand]))["records"][0]
		edit = {
			"id": "e",
			"op": "update",
			"doctype": "Brand",
			"name": brand,
			"base_modified": loaded["modified"],
			"set": {"description": "two"},
			"base": {"description": "one"},
		}
		name, result = self.apply([edit])
		self.assertEqual(result["status"], "Applied", result)

		inverse = api.revert(name)
		self.assertEqual(inverse["reverts"], name)
		self.assertEqual(inverse["ops"][0]["set"], {"description": "one"})
		self.assertEqual(api.revert(name)["name"], inverse["name"], "an open revert is reused")
		result = api.run(inverse["name"], "Apply", inverse["revision"])
		self.assertEqual(result["status"], "Applied", result)
		self.assertEqual(frappe.db.get_value("Brand", brand, "description"), "one")
		self.assertEqual(
			frappe.db.get_value(CHANGESET, name, ["status", "reverted_by"]), ("Reverted", inverse["name"])
		)

	def test_sharing_comments_and_also_edited_in(self):
		brand = self.prefix + "-SHARE"
		self.apply([{"id": "c", "op": "create", "doctype": "Brand", "values": {"brand": brand}}])
		edit = {"id": "e", "op": "update", "doctype": "Brand", "name": brand, "set": {"description": "x"}}
		mine, _revision = self.changeset([edit])
		other = self.make_user("b")
		frappe.set_user("Administrator")
		frappe.db.commit()  # nosemgrep
		frappe.set_user(other)
		theirs, _revision = self.changeset([edit])
		hint = api.overlaps(theirs)["records"][0]
		self.assertEqual((hint["name"], hint["changesets"][0]["name"]), (brand, mine))
		self.assertEqual(hint["changesets"][0]["title"], "", "not shared yet: no title")

		frappe.set_user(self.user)
		api.share(mine, other, write=0)
		api.comment(mine, "Check the <b>description</b>")
		frappe.set_user(other)
		self.assertTrue(frappe.has_permission(CHANGESET, "read", doc=mine))
		self.assertFalse(frappe.has_permission(CHANGESET, "write", doc=mine))
		self.assertEqual(api.comments(mine)[0]["text"], "Check the <b>description</b>")
		self.assertTrue(api.overlaps(theirs)["records"][0]["changesets"][0]["visible"])
		with self.assertRaises(frappe.PermissionError):
			api.share(mine, self.user)
