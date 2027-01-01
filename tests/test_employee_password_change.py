"""Regressions for employee password changes; all records are fictional."""
import ast
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
import unittest


class ConnectorError(Exception):
    pass


class Db:
    def __init__(self):
        self.persisted = {7: 202, 8: 808}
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
        if query == "select id from employee_data where id=%s and password=%s for update":
            emp_id, password = params
            self.result = (emp_id,) if self.db.rows.get(emp_id) == password else None
        elif query == "update employee_data set password =(%s) where id = (%s)":
            password, emp_id = params
            self.rowcount = int(emp_id in self.db.rows)
            if self.rowcount:
                self.db.rows[emp_id] = password
            if self.db.fail_update:
                raise ConnectorError("Synthetic private provider detail")
        elif query == "update employee_data set password=%s where id=%s and password=%s":
            password, emp_id, old = params
            self.rowcount = int(self.db.rows.get(emp_id) == old)
            if self.rowcount:
                self.db.rows[emp_id] = password
            if self.db.fail_update:
                raise ConnectorError("Synthetic private provider detail")
        else:
            raise AssertionError(query)

    def fetchone(self):
        return self.result


class Streamlit:
    def __init__(self):
        self.session_state = {"emp_logged_in": 7}
        self.old, self.new = "202", "303"
        self.successes, self.errors = [], []

    def subheader(self, *args):
        pass

    def selectbox(self, *args):
        return "Change Password"

    def form(self, *args):
        return nullcontext()

    def text_input(self, label, **kwargs):
        assert kwargs.get("type") == "password"
        return self.old if label == "Old Password" else self.new

    def form_submit_button(self, *args):
        return True

    def success(self, msg):
        self.successes.append(msg)

    def error(self, msg):
        self.errors.append(msg)


class EmployeePasswordChangeTests(unittest.TestCase):
    def setUp(self):
        self.db, self.st = Db(), Streamlit()
        self.cache = {7: 101, 8: 808, 99: 999}
        source = (Path(__file__).resolve().parents[1] / "EPMS.py").read_text()
        body = ast.parse(source).body
        employee = next(x for x in body if isinstance(x, ast.ClassDef) and x.name == "Employee")
        method = next(x for x in employee.body if isinstance(x, ast.FunctionDef) and x.name == "Change_Pass_Emp")
        panel = next(x for x in body if isinstance(x, ast.FunctionDef) and x.name == "page_employee_panel")
        self.refresh_calls = []
        scope = {
            "st": self.st,
            "refresh_credentials": lambda: self.refresh_calls.append(True),
            "mysql": SimpleNamespace(connector=SimpleNamespace(Error=ConnectorError)),
        }
        exec(compile(ast.Module(body=[method, panel], type_ignores=[]), "EPMS.py", "exec"), scope)
        target = SimpleNamespace(db=self.db, cursor=self.db.cursor, Employee_ID_Password=self.cache)
        self.change = lambda *args: scope["Change_Pass_Emp"](target, *args)
        scope["emp_logic"] = SimpleNamespace(Change_Pass_Emp=self.change)
        self.panel = scope["page_employee_panel"]

    def test_fresh_database_password_accepted_even_if_session_cache_stale(self):
        self.panel()
        self.assertEqual(self.db.persisted, {7: 303, 8: 808})
        self.assertEqual(self.cache[7], 101)
        self.assertEqual(self.st.successes, ["Password Updated Successfully"])
        self.assertEqual(self.db.commits, 1)
        self.assertEqual(self.refresh_calls, [])

    def test_cached_old_value_cannot_replace_current_password(self):
        self.st.old = "101"
        self.panel()
        self.assertEqual(self.db.persisted[7], 202)
        self.assertEqual(self.db.commits, 0)
        self.assertEqual(self.db.rollbacks, 1)
        self.assertFalse(self.st.successes)
        self.assertEqual(self.st.errors, ["Wrong old password or employee no longer exists."])

    def test_deleted_account_never_claims_success(self):
        self.st.session_state["emp_logged_in"] = 99
        self.st.old = "999"
        self.panel()
        self.assertFalse(self.st.successes)
        self.assertNotIn(99, self.db.persisted)
        self.assertEqual(self.db.rollbacks, 1)
        self.assertEqual(self.cache[99], 999)

    def test_bad_parameters_do_not_reach_database(self):
        for args in ((True, 202, 303), (7, True, 303), (7, 202, 2**31),
                     (7, 202, 202), (7.5, 202, 303)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.change(*args)
        self.assertFalse(self.db.sql)

    def test_provider_failure_keeps_committed_data_and_cache(self):
        self.cache[7] = 202
        self.db.fail_update = True
        self.panel()
        self.assertEqual(self.db.rows, self.db.persisted)
        self.assertEqual(self.db.persisted[7], 202)
        self.assertEqual(self.cache[7], 202)
        self.assertEqual(self.db.rollbacks, 1)
        self.assertFalse(self.st.successes)
        self.assertEqual(self.st.errors, ["Unable to change the password. Check the current password before retrying."])

    def test_commit_failure_does_not_update_session_cache(self):
        self.cache[7] = 202
        self.db.fail_commit = True
        self.panel()
        self.assertEqual(self.db.rows, self.db.persisted)
        self.assertEqual(self.cache[7], 202)
        self.assertEqual(self.db.rollbacks, 1)
        self.assertFalse(self.st.successes)

    def test_repeated_password_or_out_of_range_has_clear_form_error(self):
        for new in ("202", str(2**31), "not-a-number"):
            with self.subTest(new=new):
                self.st.new = new
                self.panel()
        self.assertEqual(len(self.st.errors), 3)
        self.assertFalse(self.st.successes)
        self.assertFalse(self.db.sql)


if __name__ == "__main__":
    unittest.main()
