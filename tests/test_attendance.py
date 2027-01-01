"""Synthetic attendance entry-point tests; never connects to MySQL."""
import ast
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
import unittest


class ConnectorError(Exception):
    pass


class Db:
    def __init__(self):
        self.employees = {7, 8}
        self.persisted = [(8, date(2026, 12, 29), "Present")]
        self.rows = self.persisted.copy()
        self.commits = self.rollbacks = 0
        self.sql = []
        self.fail_insert = self.fail_commit = False
        self.concurrent = False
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
        self.employee_locked = False

    def execute(self, sql, params):
        query = " ".join(sql.lower().split())
        self.db.sql.append((query, params))
        if query == "select id from employee_data where id=%s for update":
            emp_id, = params
            self.result = (emp_id,) if emp_id in self.db.employees else None
            self.employee_locked = self.result is not None
        elif query in ("select * from attendance where employee_id=%s and attendance_date=%s",
                       "select attendance_id from attendance where employee_id=%s and attendance_date=%s limit 1 for update"):
            emp_id, day = params
            # Model another session marking the record just before a locking
            # lookup; with an unlocked snapshot it arrives just after lookup.
            if self.db.concurrent and self.employee_locked:
                self.db.persisted.append((emp_id, day, "Present"))
                self.db.rows = self.db.persisted.copy()
                self.db.concurrent = False
            self.result = (1,) if any(r[:2] == (emp_id, day) for r in self.db.rows) else None
            if self.db.concurrent:
                self.db.persisted.append((emp_id, day, "Present"))
                self.db.rows = self.db.persisted.copy()
                self.db.concurrent = False
        elif query.startswith("insert into attendance"):
            emp_id, day, now, status = params
            if emp_id not in self.db.employees:
                raise ConnectorError("Synthetic absent foreign key")
            self.db.rows.append((emp_id, day, status))
            if self.db.fail_insert:
                raise ConnectorError("Synthetic private provider detail")
        else:
            raise AssertionError(query)

    def fetchone(self):
        return self.result


class FixedDate:
    @staticmethod
    def today():
        return date(2026, 12, 29)


class FixedClock:
    @staticmethod
    def now():
        return datetime(2026, 12, 29, 23, 59, 59)


class Streamlit:
    def __init__(self):
        self.session_state = {"emp_logged_in": 7}
        self.successes, self.warnings, self.errors = [], [], []

    def subheader(self, *args):
        pass

    def selectbox(self, *args):
        return "Mark Attendance"

    def button(self, *args):
        return True

    def success(self, msg):
        self.successes.append(msg)

    def warning(self, msg):
        self.warnings.append(msg)

    def error(self, msg):
        self.errors.append(msg)


class AttendanceTests(unittest.TestCase):
    def setUp(self):
        self.db, self.st = Db(), Streamlit()
        source = (Path(__file__).resolve().parents[1] / "EPMS.py").read_text()
        body = ast.parse(source).body
        employee = next(x for x in body if isinstance(x, ast.ClassDef) and x.name == "Employee")
        method = next(x for x in employee.body if isinstance(x, ast.FunctionDef) and x.name == "mark_attendance")
        panel = next(x for x in body if isinstance(x, ast.FunctionDef) and x.name == "page_employee_panel")
        scope = {"date": FixedDate, "datetime": FixedClock, "st": self.st,
                 "mysql": SimpleNamespace(connector=SimpleNamespace(Error=ConnectorError))}
        exec(compile(ast.Module(body=[method, panel], type_ignores=[]), "EPMS.py", "exec"), scope)
        target = SimpleNamespace(db=self.db, cursor=self.db.cursor)
        self.mark = lambda emp_id: scope["mark_attendance"](target, emp_id)
        scope["emp_logic"] = SimpleNamespace(mark_attendance=self.mark)
        self.panel = scope["page_employee_panel"]

    def test_success_serializes_per_employee_and_preserves_other_rows(self):
        before = self.db.persisted.copy()
        self.panel()
        self.assertEqual(self.db.persisted, before + [(7, date(2026, 12, 29), "Present")])
        self.assertIn("for update", self.db.sql[0][0])
        self.assertIn("for update", self.db.sql[1][0])
        self.assertEqual(self.db.commits, 1)
        self.assertEqual(self.st.successes, ["Attendance marked successfully"])

    def test_duplicate_is_not_inserted_and_releases_lock(self):
        self.st.session_state["emp_logged_in"] = 8
        before = self.db.persisted.copy()
        self.panel()
        self.assertEqual(self.db.persisted, before)
        self.assertEqual(self.db.rollbacks, 1)
        self.assertEqual(self.db.commits, 0)
        self.assertEqual(self.st.warnings, ["Attendance already marked for today"])

    def test_concurrent_writer_cannot_create_second_checkin(self):
        self.db.concurrent = True
        self.panel()
        self.assertEqual(sum(r[0] == 7 for r in self.db.persisted), 1)
        self.assertEqual(self.db.commits, 0)
        self.assertEqual(self.db.rollbacks, 1)
        self.assertFalse(self.st.successes)

    def test_missing_employee_is_distinguished_and_no_insert(self):
        self.st.session_state["emp_logged_in"] = 99
        self.panel()
        self.assertEqual(self.db.rollbacks, 1)
        self.assertFalse(self.st.successes)
        self.assertEqual(self.st.errors, ["Employee no longer exists. No attendance was marked."])
        self.assertFalse(any(q.startswith("insert") for q, _ in self.db.sql))

    def test_invalid_id_fails_before_database(self):
        for emp_id in (True, None, -1, 7.5, "7"):
            with self.subTest(emp_id=emp_id), self.assertRaises(ValueError):
                self.mark(emp_id)
        self.assertEqual(self.db.sql, [])

    def test_insert_error_rolls_back(self):
        self.db.fail_insert = True
        self.panel()
        self.assertEqual(self.db.rows, self.db.persisted)
        self.assertEqual(self.db.rollbacks, 1)
        self.assertFalse(self.st.successes)
        self.assertEqual(self.st.errors, ["Unable to mark attendance. Check today's record before retrying."])

    def test_commit_error_rolls_back_and_generic_message(self):
        self.db.fail_commit = True
        self.panel()
        self.assertEqual(self.db.rows, self.db.persisted)
        self.assertEqual(self.db.rollbacks, 1)
        self.assertFalse(self.st.successes)
        self.assertEqual(self.st.errors, ["Unable to mark attendance. Check today's record before retrying."])


if __name__ == "__main__":
    unittest.main()
