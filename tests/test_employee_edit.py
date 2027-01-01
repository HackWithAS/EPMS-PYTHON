"""Regression tests for the employee edit form, without Streamlit or a live database."""

import ast
from contextlib import nullcontext
from datetime import date
from pathlib import Path
from types import SimpleNamespace
import unittest

SOURCE = (Path(__file__).resolve().parents[1] / "EPMS.py").read_text(encoding="utf-8")

class ConnectorError(Exception):
    pass


class Session(dict):
    __setattr__ = dict.__setitem__
    __getattr__ = dict.__getitem__


class Cursor:
    """Synthetic rows and deliberately strict UPDATE grammar, not a DB driver."""

    def __init__(self):
        self.rows = {7: (7, "Synthetic Alpha", "Analyst", 24, 101.25, "Test A", date(2026, 1, 1)),
                     8: (8, "Synthetic Beta", "Analyst", 25, 202.50, "Test B", date(2026, 1, 2))}
        self.result = None
        self.rowcount = 0
        self.writes = []
        self.fail = False
        self.locked_id = None
        self.pending_original = None

    def execute(self, sql, params):
        normalized = " ".join(sql.lower().split())
        if self.fail:
            raise ConnectorError("Synthetic unavailable")
        if normalized.startswith("update employee_data"):
            expected = ("update employee_data set name=%s, designation=%s, age=%s, salary=%s, "
                        "address=%s, joining_date=%s where id=%s")
            if normalized != expected:
                raise ConnectorError("Synthetic SQL grammar rejects parenthesized SET")
            employee_id = params[-1]
            if self.locked_id != employee_id:
                raise AssertionError("Write did not lock the employee row first")
            self.pending_original = self.rows.get(employee_id)
            row = (employee_id, *params[:-1])
            self.writes.append(params)
            self.rowcount = int(employee_id in self.rows and self.rows[employee_id] != row)
            if employee_id in self.rows:
                self.rows[employee_id] = row
        elif normalized.startswith("select"):
            row = self.rows.get(params[0])
            if normalized.endswith("for update"):
                self.locked_id = params[0]
            # Old SELECT * can load the same synthetic record, so this mock
            # reproduces the old rerun bug independently of its query shape.
            self.result = (row[0],) if row and normalized.startswith("select id from") else row
        else:
            raise AssertionError(normalized)

    def fetchone(self):
        return self.result


class Db:
    def __init__(self):
        self.cursor = Cursor()
        self.commits = 0
        self.rollbacks = 0
        self.fail_commit = False

    def commit(self):
        if self.fail_commit:
            raise ConnectorError("Synthetic commit interrupted")
        self.commits += 1
        self.cursor.pending_original = None
        self.cursor.locked_id = None

    def rollback(self):
        self.rollbacks += 1
        if self.cursor.pending_original:
            self.cursor.rows[self.cursor.pending_original[0]] = self.cursor.pending_original
        self.cursor.pending_original = None
        self.cursor.locked_id = None


class Streamlit:
    def __init__(self, db):
        self.session_state = Session(admin_logged_in="synthetic-admin", db=db)
        self.employee_id = "7"
        self.load = False
        self.submit = False
        self.menu = "Update Employee"
        self.forms = []
        self.errors = []
        self.successes = []
        self.edited_name = None
        self.edited_salary = None

    def subheader(self, *args):
        pass

    def selectbox(self, label, options):
        return self.menu

    def text_input(self, label, value=""):
        if label == "Enter Employee ID to update":
            return self.employee_id
        if label == "Name" and self.edited_name is not None:
            return self.edited_name
        return value

    def number_input(self, label, value=0):
        if label == "Salary" and self.edited_salary is not None:
            return self.edited_salary
        return value

    def date_input(self, label, value=None):
        return value

    def button(self, label):
        return self.load

    def form(self, key):
        self.forms.append(key)
        return nullcontext()

    def form_submit_button(self, label):
        return self.submit

    def error(self, message):
        self.errors.append(message)

    def success(self, message):
        self.successes.append(message)


class EmployeeEditTests(unittest.TestCase):
    def setUp(self):
        self.db = Db()
        self.st = Streamlit(self.db)
        module = ast.parse(SOURCE)
        admin = next(node for node in module.body if isinstance(node, ast.ClassDef) and node.name == "Admin")
        panel = next(node for node in module.body if isinstance(node, ast.FunctionDef) and node.name == "page_admin_panel")
        update = next(node for node in admin.body if isinstance(node, ast.FunctionDef) and node.name == "update_employee")
        # Execute the actual UI entry point and DB method, not the app startup.
        # No external imports, account data, or database connections.
        scope = {
            "st": self.st, "mysql": SimpleNamespace(connector=SimpleNamespace(Error=ConnectorError)),
            "refresh_credentials": lambda: None,
        }
        read_query = next(n for n in module.body if isinstance(n, ast.FunctionDef) and n.name == "read_query")
        exec(compile(ast.Module(body=[read_query, update, panel], type_ignores=[]), "EPMS.py", "exec"), scope)
        self.update = scope["update_employee"]
        db_method = SimpleNamespace(db=self.db, cursor=self.db.cursor)
        scope["admin_logic"] = SimpleNamespace(update_employee=lambda *args: self.update(db_method, *args))
        self.method_self = db_method
        self.panel = scope["page_admin_panel"]

    def run_panel(self, *, load=False, submit=False):
        self.st.load, self.st.submit = load, submit
        self.panel()

    def test_submit_after_load_rerun_updates_original_employee(self):
        self.run_panel(load=True)
        self.st.edited_name = "Synthetic Updated"
        self.run_panel(submit=True)
        self.assertEqual(self.db.cursor.rows[7][1], "Synthetic Updated")
        self.assertEqual(self.db.cursor.rows[7][4], 101.25)
        self.assertEqual(self.db.commits, 1)
        self.assertEqual(len(self.st.successes), 1)
        self.run_panel(submit=True)
        self.assertEqual(len(self.db.cursor.writes), 1)

    def test_changed_target_or_admin_invalidates_loaded_form(self):
        self.run_panel(load=True)
        self.st.employee_id = "8"
        self.run_panel(submit=True)
        self.assertEqual(self.db.cursor.writes, [])
        self.run_panel(load=True)
        self.st.session_state.admin_logged_in = "different-synthetic-admin"
        self.run_panel(submit=True)
        self.assertEqual(self.db.cursor.writes, [])
        self.assertNotIn("update_employee_record", self.st.session_state)

    def test_switching_operation_discards_loaded_record(self):
        self.run_panel(load=True)
        self.st.menu = "Select"
        self.run_panel()
        self.st.menu = "Update Employee"
        self.run_panel(submit=True)
        self.assertEqual(self.db.cursor.writes, [])
        self.assertNotIn("update_employee_record", self.st.session_state)

    def test_missing_or_invalid_employee_does_not_leave_old_draft(self):
        self.run_panel(load=True)
        self.st.employee_id = "invalid"
        self.run_panel(load=True)
        self.assertIn("Enter a valid employee ID", self.st.errors)
        self.assertNotIn("update_employee_record", self.st.session_state)
        self.st.employee_id = "99"
        self.run_panel(load=True)
        self.assertIn("Employee not found", self.st.errors)
        self.run_panel(submit=True)
        self.assertEqual(self.db.cursor.writes, [])

    def test_parameterized_update_distinguishes_changed_unchanged_and_missing(self):
        row = self.db.cursor.rows[7]
        edited = ("Revised Synthetic", *row[2:])
        self.assertEqual(self.update(self.method_self, row, *edited), "updated")
        updated = self.db.cursor.rows[7]
        self.assertEqual(self.update(self.method_self, updated, *edited), "updated")
        self.assertEqual(self.update(self.method_self, (99, *row[1:]), *edited), "missing")
        self.assertEqual(self.db.cursor.rows[7], (7, *edited))
        self.assertEqual(self.db.commits, 2)
        self.assertEqual(self.db.rollbacks, 1)

    def test_deleted_employee_during_edit_reports_failure(self):
        self.run_panel(load=True)
        self.db.cursor.rows.pop(7)
        self.run_panel(submit=True)
        self.assertEqual(self.st.successes, [])
        self.assertIn("Employee no longer exists. Load another employee.", self.st.errors)

    def test_concurrent_salary_edit_is_not_overwritten_by_stale_name_form(self):
        self.run_panel(load=True)
        current = self.db.cursor.rows[7]
        self.db.cursor.rows[7] = (*current[:4], 999.50, *current[5:])
        self.st.edited_name = "Synthetic Updated"
        self.run_panel(submit=True)
        self.assertEqual(self.db.cursor.rows[7][4], 999.50)
        self.assertEqual(self.db.cursor.writes, [])
        self.assertEqual(self.db.commits, 0)
        self.assertEqual(self.st.successes, [])
        self.assertEqual(self.db.rollbacks, 2)
        self.assertNotIn("update_employee_record", self.st.session_state)
        self.assertIn("Employee details changed. Load the employee again before editing.", self.st.errors)
        self.run_panel(load=True)
        self.run_panel(submit=True)
        self.assertEqual(self.db.cursor.rows[7][1], "Synthetic Updated")
        self.assertEqual(self.db.cursor.rows[7][4], 999.50)
        self.assertEqual(self.db.commits, 1)

    def test_commit_failure_rolls_back_without_losing_draft(self):
        self.run_panel(load=True)
        original = self.db.cursor.rows[7]
        self.st.edited_name = "Synthetic Updated"
        self.db.fail_commit = True
        self.run_panel(submit=True)
        self.assertEqual(self.db.cursor.rows[7], original)
        self.assertEqual(self.db.rollbacks, 2)
        self.assertEqual(self.db.commits, 0)
        self.assertEqual(self.st.successes, [])
        self.assertIn("update_employee_record", self.st.session_state)
        self.db.fail_commit = False
        self.run_panel(submit=True)
        self.assertEqual(self.db.cursor.rows[7][1], "Synthetic Updated")
        self.assertEqual(self.db.commits, 1)

    def test_invalid_salary_cannot_mutate_employee(self):
        row = self.db.cursor.rows[7]
        for invalid in (-0.01, float("nan"), float("inf"), "1200", True):
            with self.subTest(salary=invalid):
                with self.assertRaises(ValueError):
                    self.update(self.method_self, row, row[1], row[2], row[3],
                                invalid, row[5], row[6])
                self.assertEqual(self.db.cursor.rows[7], row)
                self.assertEqual(self.db.cursor.writes, [])
                self.assertEqual(self.db.commits, 0)

    def test_invalid_salary_form_retains_draft_for_valid_retry(self):
        self.run_panel(load=True)
        original = self.db.cursor.rows[7]
        self.st.edited_salary = -1
        self.run_panel(submit=True)
        self.assertEqual(self.db.cursor.rows[7], original)
        self.assertEqual(self.db.commits, 0)
        self.assertIn("update_employee_record", self.st.session_state)
        self.assertEqual(self.st.successes, [])
        self.assertIn("Enter a valid non-negative salary.", self.st.errors)
        self.st.edited_salary = 125.25
        self.run_panel(submit=True)
        self.assertEqual(self.db.cursor.rows[7][4], 125.25)
        self.assertEqual(self.db.commits, 1)

    def test_unconfigured_salary_remains_distinct_from_zero_during_edit(self):
        row = self.db.cursor.rows[7]
        self.db.cursor.rows[7] = (*row[:4], None, *row[5:])
        self.run_panel(load=True)
        self.st.edited_name = "Synthetic Updated"
        self.run_panel(submit=True)
        self.assertIsNone(self.db.cursor.rows[7][4])
        self.assertEqual(self.db.commits, 1)

    def test_explicit_reload_uses_fresh_form_identity(self):
        self.run_panel(load=True)
        self.run_panel(load=True)
        self.assertNotEqual(self.st.forms[0], self.st.forms[1])

    def test_update_failure_keeps_record_for_retry(self):
        self.run_panel(load=True)
        self.db.cursor.fail = True
        self.run_panel(submit=True)
        self.assertIn("Unable to update the employee. Please retry.", self.st.errors)
        self.assertIn("update_employee_record", self.st.session_state)
        self.db.cursor.fail = False
        self.run_panel(submit=True)
        self.assertEqual(len(self.st.successes), 1)


if __name__ == "__main__":
    unittest.main()
