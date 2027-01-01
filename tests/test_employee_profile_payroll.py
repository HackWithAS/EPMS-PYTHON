"""Synthetic view/preview tests; the demo must not present passwords or fake pay."""
import ast
from contextlib import nullcontext
from datetime import date
from pathlib import Path
from types import SimpleNamespace
import unittest


class ConnectorError(Exception):
    pass


class Session(dict):
    __setattr__ = dict.__setitem__
    __getattr__ = dict.__getitem__


class Cursor:
    def __init__(self):
        self.row = (7, "Synthetic Employee", "Analyst", 25, 1000.0,
                    "Synthetic address", date(2026, 1, 1), "synthetic-password")
        self.result = None
        self.query = None

    def execute(self, sql, params=()):
        self.query = " ".join(sql.lower().split())
        result = self.row if not params or params[0] == 7 else None
        if self.query.startswith("select salary from"):
            self.result = (result[4],) if result else None
        elif self.query.startswith("select * from employee_data"):
            self.result = result
        elif self.query.startswith("select id, name, designation, age, salary, address, joining_date from employee_data"):
            self.result = result[:7] if result else None
        else:
            raise AssertionError(self.query)

    def fetchone(self):
        return self.result

    def fetchall(self):
        return [self.result] if self.result else []


class Streamlit:
    def __init__(self):
        self.session_state = Session(admin_logged_in="synthetic-admin", emp_logged_in=7)
        self.menu = ""
        self.writes = []
        self.errors = []
        self.frames = []
        self.inputs = []

    def subheader(self, *args):
        pass

    def info(self, message):
        self.writes.append(message)

    def write(self, message):
        self.writes.append(message)

    def error(self, message):
        self.errors.append(message)

    def selectbox(self, *args):
        return self.menu

    def dataframe(self, frame):
        self.frames.append(frame)

    def radio(self, *args):
        return "Employee"

    def form(self, *args):
        return nullcontext()

    def form_submit_button(self, *args):
        return False

    def text_input(self, label, **kwargs):
        self.inputs.append((label, kwargs))
        return "7"

    def number_input(self, *args, **kwargs):
        return 24

    def date_input(self, *args, **kwargs):
        return date.today()

    def button(self, *args):
        return True


class EmployeeProfilePayrollTests(unittest.TestCase):
    def setUp(self):
        self.cursor = Cursor()
        self.db = SimpleNamespace(cursor=self.cursor, rollback=lambda: None)
        self.st = Streamlit()
        src = (Path(__file__).resolve().parents[1] / "EPMS.py").read_text()
        nodes = [node for node in ast.parse(src).body
                 if isinstance(node, (ast.ClassDef, ast.FunctionDef))
                 and node.name in ("Employee", "Admin", "read_query", "page_admin_panel", "page_employee_panel", "page_register")]
        self.scope = {
            "st": self.st, "mysql": SimpleNamespace(connector=SimpleNamespace(Error=ConnectorError)),
            "pd": SimpleNamespace(DataFrame=lambda rows, columns: (rows, columns)),
        }
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "EPMS.py", "exec"), self.scope)
        self.logic = self.scope["Employee"](self.db, {})
        self.admin = self.scope["Admin"](self.db, {}, {})
        self.scope["admin_logic"] = self.admin
        self.scope["emp_logic"] = self.logic

    def salary(self, value):
        self.cursor.row = (*self.cursor.row[:4], value, *self.cursor.row[5:])

    def test_missing_salary_is_distinguished_from_zero_or_missing_employee(self):
        self.salary(None)
        self.assertEqual(self.logic.Calculate_Salary(7), {"Salary Status": "Not configured"})
        self.assertIsNone(self.logic.Calculate_Salary(99))
        self.salary(0)
        self.assertEqual(self.logic.Calculate_Salary(7)["Net Salary"], 0)
        self.salary(1000.0)
        self.assertEqual(self.logic.Calculate_Salary(7)["Net Salary"], 1170.0)

    def test_invalid_legacy_salary_is_not_presented_as_pay(self):
        for invalid in (-1, float("nan"), float("inf"), "1000", True):
            with self.subTest(salary=invalid):
                self.salary(invalid)
                self.assertEqual(self.logic.Calculate_Salary(7),
                                 {"Salary Status": "Invalid base salary"})

    def test_invalid_legacy_salary_on_employee_and_admin_screens(self):
        self.salary(-100)
        self.st.menu = "View Salary Report"
        self.scope["page_employee_panel"]()
        self.assertEqual(self.st.writes, ["**Salary Status:** Invalid base salary"])
        self.st.writes.clear()
        self.st.menu = "Calculate Salary"
        self.scope["page_admin_panel"]()
        self.assertEqual(self.st.writes, ["**Salary Status:** Invalid base salary"])

    def test_unconfigured_salary_employee_screen_does_not_crash(self):
        self.salary(None)
        self.st.menu = "View Salary Report"
        self.scope["page_employee_panel"]()
        self.assertEqual(self.st.errors, [])
        self.assertEqual(self.st.writes, ["**Salary Status:** Not configured"])

    def test_unconfigured_salary_admin_screen_does_not_claim_missing_employee(self):
        self.salary(None)
        self.st.menu = "Calculate Salary"
        self.scope["page_admin_panel"]()
        self.assertEqual(self.st.errors, [])
        self.assertEqual(self.st.writes, ["**Salary Status:** Not configured"])

    def test_admin_bad_salary_id_does_not_echo_user_input(self):
        self.st.menu = "Calculate Salary"
        self.st.text_input = lambda *args, **kwargs: "synthetic-private-id"
        self.scope["page_admin_panel"]()
        self.assertEqual(self.st.errors, ["Enter a valid integer employee ID."])

    def test_calculation_connector_errors_are_safe_on_both_screens(self):
        def fail(*_):
            raise ConnectorError("synthetic connector diagnostic")
        self.logic.Calculate_Salary = fail
        for menu, page in (("Calculate Salary", "page_admin_panel"),
                           ("View Salary Report", "page_employee_panel")):
            self.st.errors.clear()
            self.st.menu = menu
            self.scope[page]()
            self.assertEqual(self.st.errors, ["Unable to read salary details. Please retry."])

    def test_admin_salary_list_connector_error_is_safe(self):
        def fail():
            raise ConnectorError("synthetic database diagnostic")
        self.admin.view_salary_report = fail
        self.st.menu = "View Salary Report"
        self.scope["page_admin_panel"]()
        self.assertEqual(self.st.errors, ["Unable to read salary report. Please retry."])

    def test_employee_profile_excludes_password_from_query_and_ui(self):
        self.st.menu = "View Personal Details"
        self.scope["page_employee_panel"]()
        self.assertNotIn("*", self.cursor.query)
        self.assertNotIn("password", self.cursor.query)
        self.assertEqual(len(self.st.writes), 7)
        self.assertNotIn("synthetic-password", str(self.st.writes))
        self.assertNotIn("**Password:**", str(self.st.writes))

    def test_admin_list_excludes_password_from_query_and_table(self):
        self.st.menu = "View Employees"
        self.scope["page_admin_panel"]()
        self.assertNotIn("*", self.cursor.query)
        self.assertNotIn("password", self.cursor.query)
        rows, columns = self.st.frames[0]
        self.assertEqual(len(rows[0]), 7)
        self.assertEqual(len(columns), 7)
        self.assertNotIn("synthetic-password", str(rows))
        self.assertNotIn("Password", columns)

    def test_registration_and_admin_add_mask_password_inputs(self):
        self.scope["page_register"]()
        self.st.menu = "Add Employee"
        self.scope["page_admin_panel"]()
        password_inputs = [kwargs for label, kwargs in self.st.inputs if label == "Password (integer)"]
        self.assertEqual(password_inputs, [{"type": "password"}, {"type": "password"}])


if __name__ == "__main__":
    unittest.main()
