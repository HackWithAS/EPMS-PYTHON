"""Offline regressions for application status updates and transaction handling."""
import ast
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
import unittest


class ConnectorError(Exception):
    pass


class Db:
    def __init__(self):
        self.persisted = {7: ("Pending", ""), 8: ("Approved", "Synthetic note")}
        self.rows = self.persisted.copy()
        self.commits = self.rollbacks = 0
        self.sql = []
        self.fail_update = self.fail_commit = False
        self.cursor = Cursor(self)

    def commit(self):
        if self.fail_commit:
            raise ConnectorError("Synthetic private provider detail")
        self.persisted = self.rows.copy()
        self.commits += 1

    def rollback(self):
        self.rows = self.persisted.copy()
        self.rollbacks += 1


class Cursor:
    def __init__(self, db):
        self.db = db
        self.result = None
        self.rowcount = 0

    def execute(self, sql, params):
        query = " ".join(sql.lower().split())
        self.db.sql.append((query, params))
        if query == "select application_id from applications where application_id=%s for update":
            app_id = params[0]
            self.result = (app_id,) if app_id in self.db.rows else None
        elif query == "update applications set status=%s, remarks=%s where application_id=%s":
            status, remarks, app_id = params
            self.rowcount = int(app_id in self.db.rows and self.db.rows[app_id] != (status, remarks))
            if app_id in self.db.rows:
                self.db.rows[app_id] = (status, remarks)
            if self.db.fail_update:
                raise ConnectorError("Synthetic private provider detail")
        else:
            raise AssertionError(query)

    def fetchone(self):
        return self.result


class Streamlit:
    def __init__(self):
        self.session_state = {"admin_logged_in": "synthetic"}
        self.app_id = 7
        self.decision = "Approve (A)"
        self.remarks = "Synthetic note"
        self.errors = []
        self.successes = []

    def subheader(self, *args):
        pass

    def selectbox(self, label, options):
        return "Update Application Status" if label == "Choose operation:" else self.decision

    def form(self, *args):
        return nullcontext()

    def number_input(self, *args, **kwargs):
        return self.app_id

    def text_area(self, *args):
        return self.remarks

    def form_submit_button(self, *args):
        return True

    def error(self, msg):
        self.errors.append(msg)

    def success(self, msg):
        self.successes.append(msg)


class ApplicationStatusTests(unittest.TestCase):
    def setUp(self):
        self.db = Db()
        self.st = Streamlit()
        src = (Path(__file__).resolve().parents[1] / "EPMS.py").read_text()
        nodes = ast.parse(src).body
        admin = next(n for n in nodes if isinstance(n, ast.ClassDef) and n.name == "Admin")
        method = next(n for n in admin.body if isinstance(n, ast.FunctionDef) and n.name == "update_application_status")
        panel = next(n for n in nodes if isinstance(n, ast.FunctionDef) and n.name == "page_admin_panel")
        scope = {"st": self.st,
                 "mysql": SimpleNamespace(connector=SimpleNamespace(Error=ConnectorError))}
        exec(compile(ast.Module(body=[method, panel], type_ignores=[]), "EPMS.py", "exec"), scope)
        target = SimpleNamespace(db=self.db, cursor=self.db.cursor)
        self.update = lambda *args: scope["update_application_status"](target, *args)
        scope["admin_logic"] = SimpleNamespace(update_application_status=self.update)
        self.panel = scope["page_admin_panel"]

    def test_existing_application_updates_only_selected_row(self):
        self.panel()
        self.assertEqual(self.db.persisted[7], ("Approved", "Synthetic note"))
        self.assertEqual(self.db.persisted[8], ("Approved", "Synthetic note"))
        self.assertEqual(self.db.commits, 1)
        self.assertEqual(self.st.successes, ["Application updated"])

    def test_unchanged_application_is_not_missing(self):
        self.st.app_id = 8
        self.panel()
        self.assertEqual(self.db.commits, 1)
        self.assertEqual(self.st.successes, ["Application updated"])
        self.assertFalse(self.st.errors)

    def test_missing_application_does_not_report_success(self):
        self.st.app_id = 999
        before = self.db.persisted.copy()
        self.panel()
        self.assertEqual(self.db.persisted, before)
        self.assertEqual(self.db.commits, 0)
        self.assertEqual(self.db.rollbacks, 1)
        self.assertFalse(self.st.successes)
        self.assertEqual(self.st.errors, ["Application not found. No changes were made."])
        self.assertFalse(any(sql.startswith("update") for sql, _ in self.db.sql))

    def test_invalid_method_arguments_never_reach_database(self):
        for args in [(0, "A", ""), (-1, "A", ""), (7.5, "A", ""),
                     (True, "A", ""), (7, "Unknown", "")]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.update(*args)
        self.assertEqual(self.db.sql, [])

    def test_invalid_remarks_never_reach_database(self):
        for remarks in (None, 3, ["synthetic"], "a" * 65536, "क" * 21846, "\ud800"):
            with self.subTest(kind=type(remarks).__name__), self.assertRaisesRegex(ValueError, "remarks"):
                self.update(7, "A", remarks)
        self.assertEqual(self.db.sql, [])
        self.assertEqual(self.db.commits, 0)

    def test_optional_remarks_and_exact_utf8_text_boundary(self):
        for remarks in ("", "क" * 21845, "x" * 65535):
            with self.subTest(length=len(remarks)):
                self.assertTrue(self.update(7, "R", remarks))
                self.assertEqual(self.db.persisted[7], ("Rejected", remarks))

    def test_invalid_ui_remarks_preserve_status_and_show_specific_error(self):
        self.st.remarks = "क" * 21846
        before = self.db.persisted.copy()
        self.panel()
        self.assertEqual(self.db.persisted, before)
        self.assertEqual(self.db.sql, [])
        self.assertFalse(self.st.successes)
        self.assertEqual(self.st.errors, ["Remarks must be valid text within 65,535 UTF-8 bytes."])

    def test_invalid_ui_input_never_truncates_an_id_or_decision(self):
        for app_id, decision in [(0, "Approve (A)"), (7.5, "Approve (A)"),
                                 (True, "Approve (A)"), (7, "Unexpected")]:
            with self.subTest(app_id=app_id, decision=decision):
                self.st.app_id, self.st.decision = app_id, decision
                self.panel()
        self.assertEqual(self.db.sql, [])
        self.assertEqual(self.st.errors, ["Enter a valid application ID and decision."] * 4)
        self.assertFalse(self.st.successes)

    def test_update_error_rolls_back_and_hides_provider_detail(self):
        before = self.db.persisted.copy()
        self.db.fail_update = True
        self.panel()
        self.assertEqual(self.db.rows, before)
        self.assertEqual(self.db.rollbacks, 1)
        self.assertEqual(self.db.commits, 0)
        self.assertFalse(self.st.successes)
        self.assertEqual(self.st.errors, ["Unable to update the application. Check its status before retrying."])

    def test_commit_error_rolls_back_and_does_not_claim_success(self):
        before = self.db.persisted.copy()
        self.db.fail_commit = True
        self.panel()
        self.assertEqual(self.db.rows, before)
        self.assertEqual(self.db.rollbacks, 1)
        self.assertEqual(self.db.commits, 0)
        self.assertFalse(self.st.successes)
        self.assertEqual(self.st.errors, ["Unable to update the application. Check its status before retrying."])


if __name__ == "__main__":
    unittest.main()
