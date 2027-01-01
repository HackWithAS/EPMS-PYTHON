"""Local UI read-failure regressions with synthetic provider errors only."""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest


class ConnectorError(Exception):
    pass


class Panel:
    def __init__(self, menu):
        self.menu = menu
        self.session_state = {"admin_logged_in": "synthetic-owner", "emp_logged_in": 7}
        self.errors = []
        self.infos = []
        self.frames = []
        self.writes = []

    def subheader(self, *args):
        pass

    def selectbox(self, *args):
        return self.menu

    def error(self, message):
        self.errors.append(message)

    def info(self, message):
        self.infos.append(message)

    def dataframe(self, frame):
        self.frames.append(frame)

    def write(self, message):
        self.writes.append(message)


class ReadViewErrorTests(unittest.TestCase):
    def setUp(self):
        source = (Path(__file__).resolve().parents[1] / "EPMS.py").read_text()
        functions = [node for node in ast.parse(source).body
                     if isinstance(node, ast.FunctionDef)
                     and node.name in ("page_admin_panel", "page_employee_panel")]
        self.code = compile(ast.Module(body=functions, type_ignores=[]), "EPMS.py", "exec")

    def run_panel(self, panel_name, menu, logic_name, method, result, fail):
        panel = Panel(menu)
        arguments = []

        def query(*args):
            arguments.append(args)
            if fail:
                raise ConnectorError("SYNTHETIC PRIVATE PROVIDER DETAIL")
            return result

        scope = {
            "st": panel,
            "mysql": SimpleNamespace(connector=SimpleNamespace(Error=ConnectorError)),
            "pd": SimpleNamespace(DataFrame=lambda rows, **kwargs: rows),
            logic_name: SimpleNamespace(**{method: query}),
        }
        exec(self.code, scope)
        scope[panel_name]()
        return panel, arguments

    def test_each_read_failure_has_safe_feedback_not_empty_or_success(self):
        cases = (
            ("page_admin_panel", "View Employees", "admin_logic", "view_employees",
             "Unable to read employees. Please retry."),
            ("page_admin_panel", "View Applications", "admin_logic", "view_all_applications",
             "Unable to read applications. Please retry."),
            ("page_employee_panel", "View Personal Details", "emp_logic", "View_Details",
             "Unable to read employee details. Please retry."),
            ("page_employee_panel", "View Applications", "emp_logic", "view_applications_status",
             "Unable to read applications. Please retry."),
            ("page_employee_panel", "View Attendance", "emp_logic", "view_attendance",
             "Unable to read attendance. Please retry."),
        )
        for panel_name, menu, logic_name, method, expected in cases:
            with self.subTest(panel=panel_name, menu=menu):
                panel, arguments = self.run_panel(panel_name, menu, logic_name, method, [], True)
                self.assertEqual(panel.errors, [expected])
                self.assertEqual(arguments, [(7,)] if logic_name == "emp_logic" else [()])
                self.assertFalse(panel.infos)
                self.assertFalse(panel.frames)
                self.assertFalse(panel.writes)
                self.assertNotIn("PRIVATE", repr(panel.errors))

    def test_empty_and_successful_records_keep_their_original_meaning(self):
        panel, args = self.run_panel("page_employee_panel", "View Attendance", "emp_logic",
                                     "view_attendance", [], False)
        self.assertEqual(panel.infos, ["No attendance record found"])
        self.assertFalse(panel.errors)
        self.assertEqual(args, [(7,)])
        sample = [("2027-01-01", "10:00", "Present")]
        panel, args = self.run_panel("page_employee_panel", "View Attendance", "emp_logic",
                                     "view_attendance", sample, False)
        self.assertEqual(panel.frames, [sample])
        self.assertFalse(panel.errors)
        self.assertEqual(args, [(7,)])


if __name__ == "__main__":
    unittest.main()
