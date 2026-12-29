"""Synthetic application submission regressions; no database connection."""
import ast
from contextlib import nullcontext
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
import unittest


class ConnectorError(Exception):
    pass


class Db:
    def __init__(self):
        self.employees = {7, 8}
        self.persisted = [(8, "Other", "Synthetic old note")]
        self.rows = self.persisted.copy()
        self.cursor = Cursor(self)
        self.sql = []
        self.commits = self.rollbacks = 0
        self.fail_insert = self.fail_commit = False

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
        self.db, self.result = db, None

    def execute(self, sql, params):
        query = " ".join(sql.lower().split())
        self.db.sql.append((query, params))
        if query == "select id from employee_data where id=%s for update":
            emp_id, = params
            self.result = (emp_id,) if emp_id in self.db.employees else None
        elif query.startswith("insert into applications"):
            emp_id, kind, description, applied_date, applied_time = params
            if emp_id not in self.db.employees:
                raise ConnectorError("Synthetic absent employee foreign key")
            self.db.rows.append((emp_id, kind, description))
            if self.db.fail_insert:
                raise ConnectorError("Synthetic private provider detail")
        else:
            raise AssertionError(query)

    def fetchone(self):
        return self.result


class FixedDate:
    @staticmethod
    def today():
        # Simulate crossing midnight between independent date/time captures.
        return date(2026, 12, 28)


class FixedClock:
    @staticmethod
    def now():
        return datetime(2026, 12, 29, 0, 0, 1)


class Streamlit:
    def __init__(self):
        self.session_state = {"emp_logged_in": 7}
        self.kind = "Leave"
        self.description = "  Synthetic leave request  "
        self.successes, self.errors = [], []

    def subheader(self, *args):
        pass

    def selectbox(self, label, *args):
        return "Apply for leave/Application" if label == "Choose:" else self.kind

    def form(self, *args):
        return nullcontext()

    def text_area(self, *args):
        return self.description

    def form_submit_button(self, *args):
        return True

    def error(self, msg):
        self.errors.append(msg)

    def success(self, msg):
        self.successes.append(msg)


class ApplicationSubmissionTests(unittest.TestCase):
    def setUp(self):
        self.db, self.st = Db(), Streamlit()
        source = (Path(__file__).resolve().parents[1] / "EPMS.py").read_text()
        body = ast.parse(source).body
        employee = next(x for x in body if isinstance(x, ast.ClassDef) and x.name == "Employee")
        method = next(x for x in employee.body if isinstance(x, ast.FunctionDef) and x.name == "apply_application")
        panel = next(x for x in body if isinstance(x, ast.FunctionDef) and x.name == "page_employee_panel")
        scope = {"st": self.st, "date": FixedDate, "datetime": FixedClock,
                 "mysql": SimpleNamespace(connector=SimpleNamespace(Error=ConnectorError))}
        exec(compile(ast.Module(body=[method, panel], type_ignores=[]), "EPMS.py", "exec"), scope)
        target = SimpleNamespace(db=self.db, cursor=self.db.cursor)
        self.submit = lambda *args: scope["apply_application"](target, *args)
        scope["emp_logic"] = SimpleNamespace(apply_application=self.submit)
        self.panel = scope["page_employee_panel"]

    def test_submission_records_trimmed_text_and_one_timestamp(self):
        self.panel()
        self.assertEqual(self.db.persisted[-1], (7, "Leave", "Synthetic leave request"))
        self.assertEqual(self.db.commits, 1)
        params = self.db.sql[-1][1]
        self.assertEqual(params[3:], (date(2026, 12, 29), datetime(2026, 12, 29, 0, 0, 1).time()))
        self.assertEqual(self.st.successes, ["Application submitted successfully"])

    def test_invalid_type_id_and_description_fail_before_database(self):
        for args in ((True, "Other", "Note"), (0, "Leave", "Note"),
                     (7, "Unknown", "Note"), (7, "Leave", "   "),
                     (7, "Other", None), (7, "Other", "名" * 21846)):
            with self.subTest(args=args[0:2]), self.assertRaises(ValueError):
                self.submit(*args)
        self.assertEqual(self.db.sql, [])

    def test_blank_ui_description_no_success(self):
        self.st.description = " \t "
        self.panel()
        self.assertFalse(self.st.successes)
        self.assertFalse(self.db.sql)
        self.assertEqual(self.st.errors, ["Select a valid application type and enter a description within the allowed length."])

    def test_missing_employee_does_not_insert(self):
        self.st.session_state["emp_logged_in"] = 99
        self.panel()
        self.assertEqual(self.db.rollbacks, 1)
        self.assertFalse(self.st.successes)
        self.assertFalse(any(q.startswith("insert") for q, _ in self.db.sql))
        self.assertEqual(self.st.errors, ["Employee no longer exists. Application was not submitted."])

    def test_insert_failure_rolls_back(self):
        self.db.fail_insert = True
        self.panel()
        self.assertEqual(self.db.rows, self.db.persisted)
        self.assertEqual(self.db.rollbacks, 1)
        self.assertFalse(self.st.successes)
        self.assertEqual(self.st.errors, ["Unable to submit the application. Check your applications before retrying."])

    def test_commit_failure_rolls_back(self):
        self.db.fail_commit = True
        self.panel()
        self.assertEqual(self.db.rows, self.db.persisted)
        self.assertEqual(self.db.rollbacks, 1)
        self.assertEqual(self.db.commits, 0)
        self.assertFalse(self.st.successes)


if __name__ == "__main__":
    unittest.main()
