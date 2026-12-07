"""The fixture type library (portal/fixture_types.py): other manufacturers' fixtures, never priced."""

import copy
import json
import types
import unittest
from unittest.mock import MagicMock

from test_services import ROOT, Record, load_service

MODULE = ROOT + ".portal.fixture_types"
DOCTYPE = "ilL-Fixture-Type"
SYMBOL = {
	"entities": [
		{"kind": "circle", "c": [0, 0], "r": 2},
		{"kind": "text", "at": [0, 3], "height": 1, "text": "D1"},
	]
}


class Doc(Record):
	__setattr__ = dict.__setitem__

	def set(self, key, value):
		self[key] = value


def matches(row, filters):
	for key, wanted in (filters or {}).items():
		if isinstance(wanted, (list, tuple)) and wanted[0] == "is":
			if row.get(key):
				return False
		elif row.get(key) != wanted:
			return False
	return True


class Library(unittest.TestCase):
	def setUp(self):
		self.rows = {
			"FT-0001": self.row("FT-0001", "D1", "Company", "Dealer Co"),
			"FT-0002": self.row("FT-0002", "P1", "Global", None, spec=True),
			"FT-0003": self.row("FT-0003", "X9", "Company", "Other Co"),
			"FT-0004": self.row("FT-0004", "OLD", "Global", None, active=0),
			"FT-0005": self.row("FT-0005", "R1", "Company", "Dealer Co", active=0),
		}
		self.actor = types.SimpleNamespace(
			user="dealer@example.com", customer="Dealer Co", is_dealer=True, is_internal=False
		)
		self.sales = False
		self.inserted = []
		self.line_documents = []
		self.uploads = {}
		self.files = {}

	@staticmethod
	def row(name, code, scope, company, active=1, spec=False):
		return Record(
			name=name,
			code=code,
			description=f"{code} fixture",
			scope=scope,
			company=company,
			active=active,
			version=2,
			size_rule="symbol",
			symbol_json=json.dumps(SYMBOL),
			spec_sheet="/private/files/p1.pdf" if spec else None,
			spec_sheet_file="F-P1" if spec else None,
			spec_sheet_name="p1.pdf" if spec else None,
			spec_sheet_sha256="ab" * 32 if spec else None,
			modified="2026-12-01 10:00:00",
			manufacturer_name="DMF",
			fixture_model_number=f"M-{code}",
			watts_each=10.0,
			input_voltage_v=120.0,
			voltage_class="Line Voltage",
			notes="IC rated",
		)

	def module(self, **more):
		extras = {
			ROOT + ".portal.access": types.SimpleNamespace(get_actor=lambda user=None: self.actor),
			ROOT + ".portal.staff": types.SimpleNamespace(allowed=lambda capability, user=None: self.sales),
			ROOT + ".portal.line_documents": types.SimpleNamespace(
				active=lambda schedule, line: list(self.line_documents)
			),
			ROOT + ".portal.file_validation": types.SimpleNamespace(
				validate_content=lambda name, content: {"sha256": "cd" * 32}
			),
			**{ROOT + "." + key.replace("__", "."): value for key, value in more.items()},
		}
		context = load_service(MODULE, extras)
		module, frappe = context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)
		frappe.session.user = self.actor.user
		frappe.local.response = {}

		def get_all(doctype, filters=None, fields=None, pluck=None, limit=None, **kwargs):
			rows = [row for row in self.rows.values() if matches(row, filters)] if doctype == DOCTYPE else []
			rows = sorted(rows, key=lambda row: row["code"])
			return [row[pluck] for row in rows] if pluck else [Record(row) for row in rows]

		def get_value(doctype, name, fields=None, as_dict=False):
			if doctype == DOCTYPE:
				row = self.rows.get(name)
				return Record(row) if row else None
			if doctype == "File":
				return "/private/files/" + name + ".pdf"
			return None

		def get_doc(doctype, name=None):
			if isinstance(doctype, dict):
				values = doctype
				doc = Doc(values)
				if values["doctype"] == DOCTYPE:
					doc.insert = MagicMock(side_effect=lambda **kw: self._insert(doc))
				else:
					doc.flags = Record()
					doc.insert = MagicMock(side_effect=lambda **kw: self.inserted.append(doc))
				return doc
			if doctype == DOCTYPE:
				doc = Doc(copy.deepcopy(self.rows[name]))
				doc.save = MagicMock(side_effect=lambda **kw: self.rows.__setitem__(name, Record(doc)))
				return doc
			if doctype == "File":
				return self.files[name]
			if doctype == "ilL-Portal-Upload":
				return self.uploads[name]
			raise LookupError(name)

		frappe.get_all.side_effect = get_all
		frappe.db.get_value.side_effect = get_value
		frappe.get_doc.side_effect = get_doc
		frappe.db.exists.side_effect = lambda doctype, name=None: doctype != "File" or name in self.files
		self.frappe = frappe
		return module

	def _insert(self, doc):
		doc.name = f"FT-{len(self.rows) + 1:04d}"
		doc.version = 1
		self.rows[doc.name] = Record(doc)

	def upload(self, file_id="FILE-1", requested_by="dealer@example.com", parent=None):
		artifact = Doc(
			name="UP-1",
			requested_by=requested_by,
			file=file_id,
			state="STAGING",
			parent_type=parent and "ilL-Project-Fixture-Schedule",
			parent_name=parent,
			sha256="cd" * 32,
		)
		artifact.save = MagicMock()
		self.uploads["UP-1"] = artifact
		file = Record(
			name=file_id,
			file_name="spec.pdf",
			file_url=f"/private/files/{file_id}.pdf",
			is_private=1,
			attached_to_doctype="ilL-Portal-Upload",
			attached_to_name="UP-1",
		)
		file.get_content = lambda: b"%PDF-1.4"
		self.files[file_id] = file
		return artifact

	# --- Visibility --------------------------------------------------------------------------

	def test_dealer_sees_their_company_and_active_global_types(self):
		module = self.module()
		rows = module.list_fixture_types()
		self.assertEqual([row["name"] for row in rows], ["FT-0001", "FT-0002"])
		mine, shared = rows
		self.assertTrue(mine["editable"])
		self.assertFalse(shared["editable"])
		self.assertEqual(mine["symbol"], SYMBOL)
		self.assertEqual(
			(mine["version"], mine["scope"], mine["fixture_model_number"]), (2, "Company", "M-D1")
		)
		self.assertIsNone(mine["spec_sheet"])
		self.assertTrue(shared["spec_sheet"].endswith("fixture_types.download_spec_sheet?name=FT-0002"))
		self.assertEqual(shared["spec_sheet_name"], "p1.pdf")
		retired = module.list_fixture_types(include_retired=1)
		self.assertEqual([row["name"] for row in retired], ["FT-0001", "FT-0005", "FT-0002"])
		self.assertEqual([row["code"] for row in module.list_fixture_types(search="m-p")], ["P1"])
		with self.assertRaises(LookupError):
			module.get_fixture_type("FT-0003")
		with self.assertRaises(LookupError):
			module.fixture_type_line_values("FT-0004")

	def test_staff_see_and_keep_every_type(self):
		self.actor = types.SimpleNamespace(
			user="sales@example.com", customer=None, is_dealer=False, is_internal=False
		)
		self.sales = True
		module = self.module()
		rows = module.list_fixture_types(include_retired=1)
		self.assertEqual(len(rows), 5)
		self.assertTrue(all(row["editable"] for row in rows))
		saved = module.save_fixture_type(
			json.dumps(
				{"code": "g2", "scope": "Global", "manufacturer_name": "Lutron", "fixture_model_number": "Q"}
			)
		)
		self.assertEqual((saved["code"], saved["scope"], saved["company"]), ("g2", "Global", None))

	def test_line_values_prefill_an_other_line(self):
		values = self.module().fixture_type_line_values("FT-0002")
		self.assertEqual(
			(
				values["manufacturer_type"],
				values["line_id"],
				values["fixture_type_ref"],
				values["fixture_type_version"],
			),
			("OTHER", "P1", "FT-0002", 2),
		)
		self.assertEqual(values["notes"], "P1 fixture\nIC rated")
		self.assertEqual(values["spec_sheet_name"], "p1.pdf")

	# --- Keeping types -----------------------------------------------------------------------

	def test_dealer_saves_company_types_only_for_their_company(self):
		module = self.module()
		self.upload()
		saved = module.save_fixture_type(
			{
				"code": "D2",
				"manufacturer_name": "DMF",
				"fixture_model_number": "M2",
				"symbol": SYMBOL,
				"spec_sheet_file_id": "FILE-1",
			}
		)
		self.assertEqual((saved["scope"], saved["company"]), ("Company", "Dealer Co"))
		stored = self.rows[saved["name"]]
		self.assertEqual((stored["spec_sheet_file"], stored["spec_sheet_name"]), ("FILE-1", "spec.pdf"))
		self.assertEqual(json.loads(stored["symbol_json"]), SYMBOL)
		artifact = self.uploads["UP-1"]
		self.assertEqual(
			(artifact.parent_type, artifact.parent_name, artifact.state),
			(DOCTYPE, saved["name"], "FINALIZED"),
		)
		for values in ({"code": "G", "scope": "Global"}, {"code": "G", "company": "Other Co"}):
			with self.assertRaises(PermissionError):
				module.save_fixture_type({**values, "manufacturer_name": "A", "fixture_model_number": "B"})
		with self.assertRaises(PermissionError):
			module.save_fixture_type({"description": "x"}, name="FT-0002")
		with self.assertRaises(LookupError):
			module.save_fixture_type({"description": "x"}, name="FT-0003")
		changed = module.save_fixture_type({"description": "New text"}, name="FT-0001")
		self.assertEqual(changed["description"], "New text")

	def test_non_dealers_and_foreign_uploads_are_refused(self):
		self.actor = types.SimpleNamespace(
			user="viewer@example.com", customer="Dealer Co", is_dealer=False, is_internal=False
		)
		module = self.module()
		with self.assertRaises(PermissionError):
			module.save_fixture_type({"code": "D2", "manufacturer_name": "A", "fixture_model_number": "B"})
		with self.assertRaises(PermissionError):
			module.retire_fixture_type("FT-0001")
		self.actor = types.SimpleNamespace(
			user="dealer@example.com", customer="Dealer Co", is_dealer=True, is_internal=False
		)
		self.upload(requested_by="someone@example.com")
		with self.assertRaises(PermissionError):
			module.save_fixture_type(
				{
					"code": "D2",
					"manufacturer_name": "A",
					"fixture_model_number": "B",
					"spec_sheet_file_id": "FILE-1",
				}
			)
		self.upload(parent="S1")
		with self.assertRaises(PermissionError):
			module.save_fixture_type(
				{
					"code": "D2",
					"manufacturer_name": "A",
					"fixture_model_number": "B",
					"spec_sheet_file_id": "FILE-1",
				}
			)

	def test_retire_and_restore(self):
		module = self.module()
		self.assertFalse(module.retire_fixture_type("FT-0001")["active"])
		self.assertEqual(self.rows["FT-0001"]["active"], 0)
		self.assertTrue(module.restore_fixture_type("FT-0001")["active"])

	def test_save_line_as_fixture_type_copies_fields_and_spec_sheet(self):
		line = Doc(
			line_key="LK1",
			name="row1",
			manufacturer_type="OTHER",
			line_id="d7",
			cad_type_code=None,
			manufacturer_name="Lutron",
			fixture_model_number="HQR",
			watts_each=5.0,
			spec_sheet="/private/files/F-LINE.pdf",
		)
		schedule = Record(name="S1", customer="Dealer Co", lines=[line])
		configuration = types.SimpleNamespace(
			schedule_context=lambda name, write=False: schedule,
			resolve_line=lambda doc, key: next(item for item in doc.lines if item.line_key == key),
		)
		module = self.module(portal__configuration=configuration)
		documents = [Record(file="F-LINE", file_name="line.pdf", sha256="ef" * 32)]
		rows = self.frappe.get_all.side_effect
		self.frappe.get_all.side_effect = lambda doctype, **kwargs: (
			documents if doctype == "ilL-Line-Document" else rows(doctype, **kwargs)
		)
		result = module.save_line_as_fixture_type("S1", "LK1")
		self.assertEqual(result["code"], "D7")
		stored = self.rows[result["name"]]
		self.assertEqual(
			(stored["scope"], stored["company"], stored["fixture_model_number"], stored["watts_each"]),
			("Company", "Dealer Co", "HQR", 5.0),
		)
		self.assertEqual((stored["spec_sheet_file"], stored["spec_sheet_name"]), ("F-LINE", "line.pdf"))
		with self.assertRaisesRegex(ValueError, "already has D7"):
			module.save_line_as_fixture_type("S1", "LK1")
		line.manufacturer_type = "ILLUMENATE"
		with self.assertRaisesRegex(ValueError, "another manufacturer"):
			module.save_line_as_fixture_type("S1", "LK1", code="Z1")

	# --- Lines, catalog and imports ----------------------------------------------------------

	def test_apply_library_fills_only_empty_fields(self):
		module = self.module()
		filled, row = module.apply_library(
			{"manufacturer_type": "OTHER", "fixture_model_number": "MINE", "qty": 3}, "FT-0002"
		)
		self.assertEqual(row["name"], "FT-0002")
		self.assertEqual(
			(
				filled["fixture_model_number"],
				filled["manufacturer_name"],
				filled["line_id"],
				filled["watts_each"],
			),
			("MINE", "DMF", "P1", 10.0),
		)
		self.assertEqual(module.apply_library({}, "FT-0003")[1], None)

	def test_attach_primary_makes_the_spec_sheet_the_lines_primary_document(self):
		module = self.module()
		line = Doc(line_key="LK1", spec_sheet=None)
		file = {
			"name": "F-P1",
			"file_name": "p1.pdf",
			"file_url": "/private/files/p1.pdf",
			"sha256": "ab" * 32,
		}
		self.assertTrue(module.attach_primary("S1", line, file))
		doc = self.inserted[0]
		self.assertEqual(
			(doc["doctype"], doc["is_primary"], doc["line_key"], doc["file"]),
			("ilL-Line-Document", 1, "LK1", "F-P1"),
		)
		self.assertTrue(doc.flags.line_document_service)
		self.assertEqual(line.spec_sheet, "/private/files/p1.pdf")
		self.line_documents = [Record(name="LD-1", file="F-OLD", is_primary=1)]
		self.assertFalse(module.attach_primary("S1", line, file, replace=False))
		self.assertTrue(module.attach_primary("S1", line, file, replace=True))
		self.frappe.db.set_value.assert_called_with(
			"ilL-Line-Document", "LD-1", {"is_primary": 0, "active": 0}
		)

	def test_catalog_rows_list_active_company_and_global_types(self):
		module = self.module()
		rows = module.catalog_rows()
		self.assertEqual([row["id"] for row in rows], ["FT-0001", "FT-0002"])
		shared = rows[1]
		self.assertEqual((shared["code"], shared["version"], shared["size_rule"]), ("P1", 2, "symbol"))
		self.assertEqual(shared["symbol"], SYMBOL)
		self.assertEqual(
			shared["spec_sheet_url"],
			"https://portal.test/api/method/illumenate_lighting.illumenate_lighting.portal.fixture_types.download_spec_sheet?name=FT-0002",
		)
		self.assertIsNone(rows[0]["spec_sheet_url"])
		self.assertEqual(shared["manufacturer_name"], "DMF")
		self.actor = types.SimpleNamespace(
			user="sales@example.com", customer=None, is_dealer=False, is_internal=True
		)
		self.assertEqual([row["id"] for row in module.catalog_rows()], ["FT-0002"])

	def test_find_by_code_prefers_the_company_type(self):
		self.rows["FT-0009"] = self.row("FT-0009", "D1", "Global", None)
		module = self.module()
		self.assertEqual(module.find_by_code("d1")["name"], "FT-0001")
		self.assertEqual(module.find_by_code("P1")["name"], "FT-0002")
		self.assertIsNone(module.find_by_code("X9"))
		self.assertIsNone(module.find_by_code("bad code"))

	def test_drawing_upload_moves_from_the_locked_version_to_the_new_one(self):
		module = self.module()
		artifact = self.upload(parent="S1")
		file = module.finalize_schedule_upload("FILE-1", "S1-v2", "S1")
		self.assertEqual(file["file_url"], "/private/files/FILE-1.pdf")
		self.assertEqual((artifact.parent_name, artifact.state), ("S1-v2", "FINALIZED"))
		self.upload(parent="S9")
		with self.assertRaises(PermissionError):
			module.finalize_schedule_upload("FILE-1", "S1-v2", "S1")

	def test_save_from_drawing_creates_or_updates_the_company_type(self):
		module = self.module()
		kind = {
			"code": "D1",
			"manufacturer_name": "DMF",
			"fixture_model_number": "NEW",
			"symbol": SYMBOL,
			"trim_info": None,
		}
		name, _version = module.save_from_drawing(kind, "Dealer Co")
		self.assertEqual(name, "FT-0001")
		self.assertEqual(self.rows["FT-0001"]["fixture_model_number"], "NEW")
		name, version = module.save_from_drawing(
			{**kind, "code": "N1"},
			"Dealer Co",
			{"name": "F", "file_name": "f.pdf", "file_url": "/f", "sha256": "x"},
		)
		self.assertEqual(
			(self.rows[name]["company"], self.rows[name]["spec_sheet_file"], version), ("Dealer Co", "F", 1)
		)

	def test_download_serves_the_file_to_whoever_sees_the_type(self):
		module = self.module()
		file = Record(file_name="p1.pdf")
		file.get_content = lambda: b"%PDF"
		self.files["F-P1"] = file
		module.download_spec_sheet("FT-0002")
		self.assertEqual(self.frappe.local.response["filecontent"], b"%PDF")
		with self.assertRaises(LookupError):
			module.download_spec_sheet("FT-0001")


class Rules(unittest.TestCase):
	"""``validate_type`` (the doctype controller) and the symbol shape."""

	def setUp(self):
		context = load_service(MODULE, {ROOT + ".system_design.dealer_data": self.dealer_data()})
		self.module, self.frappe = context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)
		self.frappe.get_all.return_value = []

	@staticmethod
	def dealer_data():
		fields = (
			"watts_each",
			"input_voltage_v",
			"voltage_class",
			"third_party_drive",
			"third_party_ma",
			"third_party_dimming",
		)

		def clean(values):
			from illumenate_lighting.illumenate_lighting.system_design.drawing_checks import (
				dealer_data_problems,
			)

			problems = dealer_data_problems(values)
			if problems:
				raise ValueError(problems[0])
			return dict(values)

		return types.SimpleNamespace(FIELDS=fields, clean=clean)

	def doc(self, new=True, before=None, **values):
		doc = Doc(
			{
				"name": "FT-0001",
				"code": "d1",
				"scope": "Company",
				"company": "Dealer Co",
				"manufacturer_name": "DMF",
				"fixture_model_number": "M",
				"size_rule": None,
				**values,
			}
		)
		doc.is_new = lambda: new
		doc.get_doc_before_save = lambda: before
		return doc

	def test_code_scope_and_symbol_are_normalized(self):
		doc = self.doc(symbol_json=json.dumps(SYMBOL), scope="Global")
		self.module.validate_type(doc)
		self.assertEqual((doc.code, doc.company, doc.size_rule, doc.version), ("D1", None, "symbol", 1))
		self.assertEqual(json.loads(doc.symbol_json), SYMBOL)
		for values, message in (
			({"code": "d 1"}, "fixture type code"),
			({"company": None}, "Choose the company"),
			({"fixture_model_number": " "}, "model number"),
			({"symbol_json": '{"entities": [{"kind": "spline"}]}'}, "not a CAD symbol"),
			({"watts_each": 0}, "Watts each"),
		):
			with self.subTest(values), self.assertRaisesRegex(ValueError, message):
				self.module.validate_type(self.doc(**values))

	def test_code_is_unique_within_its_library(self):
		self.frappe.get_all.return_value = ["FT-0009"]
		with self.assertRaisesRegex(ValueError, "already a fixture type"):
			self.module.validate_type(self.doc())
		filters = self.frappe.get_all.call_args.kwargs["filters"]
		self.assertEqual(filters, {"scope": "Company", "company": "Dealer Co", "code": "D1"})

	def test_version_goes_up_only_when_a_field_changes(self):
		before = Record(self.doc(version=3, code="D1", size_rule="symbol", active=1))
		doc = self.doc(new=False, before=before, version=3, active=0, size_rule="symbol")
		self.module.validate_type(doc)
		self.assertEqual(doc.version, 3)
		doc = self.doc(new=False, before=before, version=3, fixture_model_number="M2", size_rule="symbol")
		self.module.validate_type(doc)
		self.assertEqual(doc.version, 4)

	def test_symbol_problems(self):
		self.assertEqual(self.module.symbol_problems(SYMBOL), [])
		self.assertEqual(
			self.module.symbol_problems(
				{
					"entities": [
						{"kind": "pline", "points": [[0, 0], [1, 1]], "closed": True},
						{"kind": "arc", "c": [0, 0], "r": 1, "start": 0, "end": 90},
						{"kind": "line", "a": [0, 0], "b": [1, 0]},
					]
				}
			),
			[],
		)
		self.assertTrue(self.module.symbol_problems({"entities": []}))
		self.assertTrue(self.module.symbol_problems({"entities": [{"kind": "circle", "c": [0, 0], "r": -1}]}))
		self.assertTrue(
			self.module.symbol_problems(
				{"entities": [{"kind": "line", "a": [0, 0], "b": [1, 0], "color": 1}]}
			)
		)
		self.assertTrue(self.module.symbol_problems({"entities": [SYMBOL["entities"][0]], "extra": 1}))


if __name__ == "__main__":
	unittest.main()


class AddLineFromLibrary(unittest.TestCase):
	"""``line_add.append_line`` with ``fixture_type_ref``: the add-line dialog's "From library"."""

	def append(self, line_data, row=None):
		self.attached = []
		library = Record(
			name="FT-0002",
			code="P1",
			version=3,
			spec_sheet="/private/files/p1.pdf",
			spec_sheet_file="F-P1",
			spec_sheet_name="p1.pdf",
		)
		library = row if row is not None else library

		def apply_library(data, name, user=None):
			if not library:
				return data, None
			filled = {
				"manufacturer_name": "DMF",
				"fixture_model_number": "KW",
				"watts_each": 10.0,
				**{k: v for k, v in data.items() if v},
			}
			filled.setdefault("line_id", library["code"])
			return filled, library

		fixture_types = types.SimpleNamespace(
			apply_library=apply_library,
			library_file=lambda row: (
				{
					"name": row["spec_sheet_file"],
					"file_name": row["spec_sheet_name"],
					"file_url": row["spec_sheet"],
					"sha256": None,
				}
				if row.get("spec_sheet_file")
				else None
			),
			attach_primary=lambda schedule, line, file, replace=True: self.attached.append(
				(schedule, line.line_key, file["name"])
			),
		)
		extras = {
			ROOT + ".portal.fixture_types": fixture_types,
			ROOT + ".system_design.dealer_data": types.SimpleNamespace(
				apply=lambda line, data: line.set("watts_each", data.get("watts_each"))
			),
			ROOT + ".portal.files": types.SimpleNamespace(
				finalize_spec=lambda file_id, schedule: "/private/files/upload.pdf"
			),
			ROOT + ".api.portal": types.SimpleNamespace(
				is_extrusion_kit_group=lambda group: False, is_power_supply_group=lambda group: False
			),
		}
		schedule = Record(name="S1", lines=[])
		schedule.append = lambda field, values: schedule.lines.append(Doc(values)) or schedule.lines[-1]
		with load_service(ROOT + ".portal.line_add", extras) as (module, _frappe):
			error = module.append_line(schedule, line_data, False)
		return error, schedule.lines[-1] if schedule.lines else None

	def test_library_type_fills_empty_fields_and_its_spec_sheet(self):
		error, line = self.append({"fixture_type_ref": "FT-0002", "qty": 4, "fixture_model_number": "MINE"})
		self.assertIsNone(error)
		self.assertEqual((line.manufacturer_type, line.line_id, line.qty), ("OTHER", "P1", 4))
		self.assertEqual(
			(line.manufacturer_name, line.fixture_model_number, line.watts_each), ("DMF", "MINE", 10.0)
		)
		self.assertEqual((line.fixture_type_ref, line.fixture_type_version), ("FT-0002", 3))
		self.assertEqual(self.attached, [("S1", line.line_key, "F-P1")])
		self.assertEqual(len(line.line_key), 32)

	def test_an_uploaded_spec_sheet_wins_over_the_library_one(self):
		_error, line = self.append({"fixture_type_ref": "FT-0002", "spec_sheet_file_id": "FILE-UP"})
		self.assertEqual(line.spec_sheet, "/private/files/upload.pdf")
		self.assertEqual(self.attached, [])

	def test_unknown_type_or_another_line_kind_is_refused(self):
		error, line = self.append({"fixture_type_ref": "FT-0003"}, row={})
		self.assertIn("not in your library", error)
		self.assertIsNone(line)
		error, _line = self.append({"fixture_type_ref": "FT-0002", "manufacturer_type": "ILLUMENATE"})
		self.assertIn("another manufacturer", error)


class DuplicateLine(unittest.TestCase):
	def test_a_duplicated_line_leaves_the_drawing_behind(self):
		document = types.ModuleType("frappe.model.document")
		document.Document = object
		extras = {
			"frappe.model.document": document,
			ROOT + ".api.power_supply_lines": types.SimpleNamespace(OWNER_FIELD="power_supply_for_line"),
			ROOT + ".portal.line_documents": types.SimpleNamespace(clone=MagicMock()),
		}
		with load_service(
			ROOT + ".doctype.ill_project_fixture_schedule.ill_project_fixture_schedule", extras
		) as (module, _frappe):
			source = Doc(
				line_id="D1",
				line_key="LK1",
				cad_run_id="OTHER.D1",
				cad_type_code="D1",
				cad_count_detail="Rooms: Kitchen 3",
				fixture_type_ref="FT-0001",
				qty=3,
			)
			source.as_dict = lambda: dict(source)
			schedule = types.SimpleNamespace(name="S1", lines=[source], save=MagicMock())

			def append(field, values):
				row = Doc(values)
				schedule.lines.append(row)
				return row

			schedule.append = append
			index = module.ilLProjectFixtureSchedule.duplicate_line(schedule, 0)
		copy_line = schedule.lines[index]
		self.assertEqual(
			(copy_line.line_id, copy_line.qty, copy_line.fixture_type_ref), ("D1 (copy)", 3, "FT-0001")
		)
		self.assertEqual(
			(copy_line.cad_run_id, copy_line.cad_type_code, copy_line.cad_count_detail), (None, None, None)
		)
		self.assertNotEqual(copy_line.line_key, "LK1")
		self.assertEqual(source.cad_run_id, "OTHER.D1")
