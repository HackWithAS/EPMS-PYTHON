"""Synthetic transaction tests: employee deletion must preserve data on failure."""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest


class ConnectorError(Exception):
    pass


class Session(dict):
    __setattr__ = dict.__setitem__
    __getattr__ = dict.__getitem__


class Cursor:
    def __init__(self, db):
        self.db = db
        self.result = None
        self.rowcount = 0

    def execute(self, sql, params):
        self.db.sql.append(sql)
        query = " ".join(sql.lower().split())
        employee = params[0]
        if query.startswith("select id from employee_data"):
            self.result = (employee,) if employee in self.db.rows else None
        elif query.startswith("select application_id from applications"):
            self.result = (1000,) if employee in self.db.applications else None
        elif query.startswith("delete from attendance"):
            self.db.attendance.discard(employee)
        elif query.startswith("delete from employee_data"):
            if employee in self.db.applications or self.db.fail_delete:
                # Simulate restrictive application foreign key or failing DELETE.
                raise ConnectorError("Synthetic private provider detail")
            self.rowcount = int(employee in self.db.rows)
            self.db.rows.discard(employee)
        else:
            raise AssertionError(query)

    def fetchone(self):
        return self.result


class Db:
    def __init__(self):
        self.persisted_rows = {7, 8}
        self.persisted_attendance = {7, 8}
        self.applications = {7}
        self.rows = self.persisted_rows.copy()
        self.attendance = self.persisted_attendance.copy()
        self.commits = 0
        self.rollbacks = 0
        self.sql = []
        self.fail_delete = False
        self.fail_commit = False
        self.cursor = Cursor(self)

    def commit(self):
        if self.fail_commit:
            raise ConnectorError("Synthetic private provider detail")
        self.commits += 1
        self.persisted_rows = self.rows.copy()
        self.persisted_attendance = self.attendance.copy()

    def rollback(self):
        self.rollbacks += 1
        self.rows = self.persisted_rows.copy()
        self.attendance = self.persisted_attendance.copy()


class Streamlit:
    def __init__(self, db):
        self.session_state = Session(admin_logged_in="synthetic", db=db)
        self.employee_id = "7"
        self.successes = []
        self.errors = []

    def subheader(self, *args):
        pass

    def selectbox(self, *args):
        return "Delete Employee"

    def text_input(self, *args):
        return self.employee_id

    def button(self, *args):
        return True

    def success(self, message):
        self.successes.append(message)

    def error(self, message):
        self.errors.append(message)


class EmployeeDeletionTests(unittest.TestCase):
    def setUp(self):
        self.db = Db()
        self.credentials = {7: 1111, 8: 2222}
        self.st = Streamlit(self.db)
        src = (Path(__file__).resolve().parents[1] / "EPMS.py").read_text()
        nodes = [node for node in ast.parse(src).body
                 if isinstance(node, (ast.ClassDef, ast.FunctionDef))
                 and node.name in ("Employee", "Admin", "page_admin_panel")]
        scope = {"st": self.st,
                 "mysql": SimpleNamespace(connector=SimpleNamespace(Error=ConnectorError)),
                 "refresh_credentials": lambda: None}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "EPMS.py", "exec"), scope)
        self.logic = scope["Admin"](self.db, {}, self.credentials)
        scope["admin_logic"] = self.logic
        self.panel = scope["page_admin_panel"]

    def run_panel(self, employee):
        self.st.employee_id = employee
        self.panel()

    def assert_preserved(self):
        self.assertEqual(self.db.rows, {7, 8})
        self.assertEqual(self.db.attendance, {7, 8})
        self.assertEqual(self.credentials, {7: 1111, 8: 2222})
        self.assertEqual(self.st.successes, [])
        self.assertEqual(self.db.commits, 0)

    def test_application_blocks_delete_without_touching_attendance(self):
        self.run_panel("7")
        self.assert_preserved()
        self.assertEqual(self.db.applications, {7})
        self.assertEqual(self.st.errors, ["Employee has application history. No records were deleted."])
        self.assertFalse(any(sql.lower().startswith("delete") for sql in self.db.sql))
        # A later unrelated commit must not remove historical attendance.
        self.db.commit()
        self.assertEqual(self.db.persisted_attendance, {7, 8})

    def test_missing_employee_never_reports_success(self):
        self.run_panel("99")
        self.assert_preserved()
        self.assertEqual(self.st.errors, ["Employee not found. No records were deleted."])

    def test_valid_remove_cleans_only_selected_employee(self):
        self.run_panel("8")
        self.assertEqual(self.db.persisted_rows, {7})
        self.assertEqual(self.db.persisted_attendance, {7})
        self.assertEqual(self.db.applications, {7})
        self.assertEqual(self.credentials, {7: 1111, 8: 2222})
        self.assertEqual(self.db.commits, 1)
        self.assertEqual(self.st.successes, ["Employee Deleted"])
        self.assertEqual(self.st.errors, [])
        self.assertTrue(any(sql.startswith("DELETE FROM Attendance ") for sql in self.db.sql))

    def test_delete_error_rolls_back_partial_attendance_write(self):
        self.db.fail_delete = True
        self.run_panel("8")
        self.assert_preserved()
        self.assertEqual(self.db.rollbacks, 1)
        self.assertEqual(self.st.errors, ["Unable to delete the employee. Check the record status before retrying."])

    def test_commit_error_does_not_claim_deletion(self):
        self.db.fail_commit = True
        self.run_panel("8")
        self.assert_preserved()
        self.assertEqual(self.db.rollbacks, 1)
        self.assertEqual(self.st.errors, ["Unable to delete the employee. Check the record status before retrying."])

    def test_invalid_id_is_rejected_before_sql(self):
        for invalid in ("", "-7", "0", "abc"):
            with self.subTest(invalid=invalid):
                self.run_panel(invalid)
        self.assert_preserved()
        self.assertEqual(self.db.sql, [])
        self.assertEqual(self.st.errors, ["Enter a valid employee ID"] * 4)


if __name__ == "__main__":
    unittest.main()
