"""Exercise actual registration UI and SQL boundaries using a synthetic MySQL cursor."""
import ast
from contextlib import nullcontext
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
import unittest


class ConnectorError(Exception):
    pass


class Session(dict):
    __setattr__ = dict.__setitem__
    __getattr__ = dict.__getitem__


class Cursor:
    """A duplicate employee name can yield a different ID when queried afterward."""
    def __init__(self):
        self.lastrowid = 41
        self.writes = []
        self.queries = []
        self.fail = False

    def execute(self, sql, params):
        normalized = " ".join(sql.lower().split())
        if self.fail:
            raise ConnectorError("Synthetic private connection error")
        if normalized.startswith("insert into employee_data"):
            self.writes.append(params)
        elif normalized.startswith("select id from employee_data"):
            self.queries.append(params)
        else:
            raise AssertionError(normalized)

    def fetchone(self):
        # A distinct concurrent registration used the same name.
        return (42,)


class Db:
    def __init__(self):
        self.cursor = Cursor()
        self.commits = 0
        self.rollbacks = 0
        self.fail_commit = False

    def commit(self):
        if self.fail_commit:
            raise ConnectorError("Synthetic private connection error")
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


class Streamlit:
    def __init__(self, db, credentials):
        self.session_state = Session(db=db, Employee_ID_Password=credentials, admin_logged_in="synthetic-admin")
        self.errors = []
        self.successes = []
        self.salary = 1200
        self.name = "Synthetic Duplicate"
        self.password = "1234"

    def cache_resource(self, fn):
        cached = []
        def get():
            if not cached:
                cached.append(fn())
            return cached[0]
        return get

    def subheader(self, *args):
        pass

    def radio(self, *args):
        return "Employee"

    def info(self, *args):
        pass

    def selectbox(self, *args):
        return "Add Employee"

    def number_input(self, label, **kwargs):
        return 27 if label == "Age" else self.salary

    def date_input(self, *args):
        return date.today()

    def form(self, *args):
        return nullcontext()

    def text_input(self, label, **kwargs):
        return self.name if label == "Name" else self.password if label.startswith("Password") else "1234"

    def form_submit_button(self, *args):
        return True

    def success(self, message):
        self.successes.append(message)

    def error(self, message):
        self.errors.append(message)


class EmployeeRegistrationTests(unittest.TestCase):
    def setUp(self):
        self.db = Db()
        self.credentials = {}
        self.st = Streamlit(self.db, self.credentials)
        source = (Path(__file__).resolve().parents[1] / "EPMS.py").read_text()
        nodes = [node for node in ast.parse(source).body
                 if isinstance(node, (ast.ClassDef, ast.FunctionDef))
                 and node.name in ("Employee", "Admin", "get_db", "page_register", "page_admin_panel")]
        self.scope = {
            "st": self.st, "mysql": SimpleNamespace(connector=SimpleNamespace(Error=ConnectorError)),
            "date": date, "datetime": datetime, "refresh_credentials": lambda: None,
            "Database": Db,
        }
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "EPMS.py", "exec"), self.scope)
        self.logic = self.scope["Employee"](self.db, self.credentials)
        self.admin = self.scope["Admin"](self.db, {}, self.credentials)
        self.scope["emp_logic"] = self.logic
        self.scope["admin_logic"] = self.admin

    def test_same_name_admin_add_returns_only_own_insert_id(self):
        actual = self.admin.add_employee("Synthetic Duplicate", "Engineer", 27, 1200, "Test A", date.today(), 1234)
        self.assertEqual(actual, 41)
        self.assertEqual(self.credentials, {})
        self.assertEqual(self.db.cursor.queries, [])
        self.assertEqual(self.db.commits, 1)

    def test_admin_add_rejects_invalid_salary_before_insert(self):
        for invalid in (-1, float("nan"), float("inf"), "1000", True, None):
            with self.subTest(salary=invalid):
                with self.assertRaises(ValueError):
                    self.admin.add_employee("Synthetic Duplicate", "Engineer",
                                            27, invalid, "Test", date.today(), 1234)
                self.assertEqual(self.db.cursor.writes, [])
                self.assertEqual(self.db.commits, 0)
                self.assertEqual(self.credentials, {})

    def test_employee_creation_rejects_invalid_name_and_password_before_sql(self):
        for name, password in (
            ("   ", 1234), ("n" * 256, 1234), (None, 1234),
            ("\ud800", 1234), ("Synthetic", True), ("Synthetic", "1234"),
            ("Synthetic", 2**31), ("Synthetic", -(2**31)-1),
        ):
            for create in (
                lambda: self.logic.register_employee(name, password),
                lambda: self.admin.add_employee(name, "Engineer", 27, 1200,
                                                "Test", date.today(), password),
            ):
                with self.subTest(name=repr(name)[:32], password=password):
                    with self.assertRaises(ValueError):
                        create()
        self.assertEqual(self.db.cursor.writes, [])
        self.assertEqual(self.db.commits, 0)
        self.assertEqual(self.db.rollbacks, 0)

    def test_valid_legacy_password_boundaries_and_unicode_name(self):
        for password in (-(2**31), 2**31-1, 0):
            self.logic.register_employee("नाम" * 85, password)
            self.assertEqual(self.db.cursor.writes[-1], ("नाम" * 85, password))
        self.assertEqual(self.db.commits, 3)

    def test_both_forms_report_blank_name_and_out_of_range_password_without_insert(self):
        for page in ("page_register", "page_admin_panel"):
            for name, password, expected in (
                ("   ", "1234", "Enter a valid name (1–255 characters)."),
                ("Synthetic", "2147483648", "Password must be an integer between -2147483648 and 2147483647."),
                ("Synthetic", "-2147483649", "Password must be an integer between -2147483648 and 2147483647."),
                ("Synthetic", "synthetic-private-input", "Password must be an integer between -2147483648 and 2147483647."),
            ):
                with self.subTest(page=page, name=name, password=password):
                    self.st.name, self.st.password = name, password
                    self.st.errors.clear()
                    self.scope[page]()
                    self.assertEqual(self.st.errors, [expected])
                    self.assertEqual(self.st.successes, [])
        self.assertEqual(self.db.cursor.writes, [])
        self.assertEqual(self.db.commits, 0)

    def test_same_name_self_registration_uses_own_insert_id(self):
        self.scope["page_register"]()
        self.assertEqual(self.st.successes, ["Employee Registered. ID: 41"])
        self.assertEqual(self.credentials, {})
        self.assertEqual(self.db.cursor.queries, [])
        self.assertEqual(self.db.commits, 1)

    def test_admin_add_form_shows_own_generated_id(self):
        self.scope["page_admin_panel"]()
        self.assertEqual(self.st.successes, ["Employee added with ID: 41"])
        self.assertEqual(self.credentials, {})
        self.assertEqual(self.db.cursor.queries, [])
        self.assertEqual(self.db.commits, 1)

    def test_admin_add_form_rejects_negative_then_preserves_fractional_amount(self):
        self.st.salary = -1
        self.scope["page_admin_panel"]()
        self.assertEqual(self.db.cursor.writes, [])
        self.assertEqual(self.db.commits, 0)
        self.assertIn("Enter a valid non-negative salary.", self.st.errors)
        self.st.salary = 123.45
        self.scope["page_admin_panel"]()
        self.assertEqual(self.db.cursor.writes[0][3], 123.45)
        self.assertEqual(self.db.commits, 1)

    def test_admin_add_form_sanitizes_connector_error(self):
        self.db.fail_commit = True
        self.scope["page_admin_panel"]()
        self.assertEqual(self.st.successes, [])
        self.assertEqual(self.credentials, {})
        self.assertEqual(self.db.rollbacks, 1)
        self.assertEqual(self.st.errors, ["Unable to add the employee. Check whether the record already exists before retrying."])

    def test_missing_insert_id_never_claims_success_or_mutates_cache(self):
        self.db.cursor.lastrowid = None
        self.scope["page_register"]()
        self.assertEqual(self.st.successes, [])
        self.assertEqual(self.credentials, {})
        self.assertEqual(self.db.commits, 0)
        self.assertEqual(self.db.rollbacks, 1)
        self.assertEqual(self.st.errors, ["Unable to register the employee. Check whether the record already exists before retrying."])

    def test_insert_failure_is_sanitized_and_rolled_back(self):
        self.db.cursor.fail = True
        self.scope["page_register"]()
        self.assertEqual(self.st.successes, [])
        self.assertEqual(self.credentials, {})
        self.assertEqual(self.db.commits, 0)
        self.assertEqual(self.db.rollbacks, 1)
        self.assertEqual(self.st.errors, ["Unable to register the employee. Check whether the record already exists before retrying."])

    def test_commit_failure_does_not_publish_an_employee_id(self):
        self.db.fail_commit = True
        self.scope["page_register"]()
        self.assertEqual(self.st.successes, [])
        self.assertEqual(self.credentials, {})
        self.assertEqual(self.db.commits, 0)
        self.assertEqual(self.db.rollbacks, 1)
        self.assertEqual(self.st.errors, ["Unable to register the employee. Check whether the record already exists before retrying."])

    def test_each_session_initialization_gets_its_own_cursor(self):
        get_db = self.scope["get_db"]
        self.assertIsNot(get_db().cursor, get_db().cursor)


if __name__ == "__main__":
    unittest.main()
