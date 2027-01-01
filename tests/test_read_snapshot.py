"""Model a repeated session read with a transaction-pinned snapshot."""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest


class ConnectorError(Exception):
    pass


class ReadDb:
    def __init__(self):
        self.value = "synthetic original"
        self.snapshot = None
        self.rollbacks = 0
        self.fail_query = self.fail_rollback = False
        self.cursor = self

    def execute(self, query, params=()):
        if self.fail_query:
            raise ConnectorError("synthetic query failure")
        if self.snapshot is None:
            self.snapshot = self.value

    def fetchall(self):
        return [(self.snapshot,)]

    def fetchone(self):
        return (self.snapshot,)

    def rollback(self):
        self.rollbacks += 1
        if self.fail_rollback:
            raise ConnectorError("synthetic rollback failure")
        self.snapshot = None


class ViewSnapshotTests(unittest.TestCase):
    def setUp(self):
        src = Path(__file__).resolve().parents[1] / "EPMS.py"
        nodes = [n for n in ast.parse(src.read_text()).body
                 if isinstance(n, (ast.ClassDef, ast.FunctionDef))
                 and n.name in ("Employee", "Admin", "read_query")]
        scope = {"mysql": SimpleNamespace(connector=SimpleNamespace(Error=ConnectorError))}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(src), "exec"), scope)
        self.db = ReadDb()
        self.emp = scope["Employee"](self.db)
        self.admin = scope["Admin"](self.db)

    def test_next_view_reads_new_snapshot(self):
        self.assertEqual(self.emp.view_attendance(7), [("synthetic original",)])
        self.db.value = "synthetic changed"
        self.assertEqual(self.emp.view_attendance(7), [("synthetic changed",)])
        self.assertEqual(self.db.rollbacks, 2)
        self.assertIsNone(self.db.snapshot)

    def test_each_nonlocking_view_ends_read_transaction(self):
        for count, query in enumerate((lambda: self.emp.view_attendance(7),
              lambda: self.emp.View_Details(7), lambda: self.emp.view_applications_status(7),
              self.admin.view_all_applications, self.admin.view_employees,
              self.admin.view_salary_report), 1):
            query()
            self.assertEqual(self.db.rollbacks, count)
            self.assertIsNone(self.db.snapshot)

    def test_failed_read_rolls_back_and_preserves_primary_error(self):
        self.db.fail_query = self.db.fail_rollback = True
        with self.assertRaisesRegex(ConnectorError, "query failure"):
            self.emp.view_attendance(7)
        self.assertEqual(self.db.rollbacks, 1)

    def test_failed_read_cleanup_cannot_report_success(self):
        self.db.fail_rollback = True
        with self.assertRaisesRegex(ConnectorError, "rollback failure"):
            self.admin.view_employees()


if __name__ == "__main__":
    unittest.main()
