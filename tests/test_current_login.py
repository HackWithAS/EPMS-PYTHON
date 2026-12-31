"""Legacy login must check current database values; no actual database."""
import ast
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
import unittest


class ConnectorError(Exception):
    pass


class Db:
    def __init__(self):
        self.admins = [("mock-admin", "current-pass")]
        self.employees = {7: 202}
        self.sql = []
        self.commits = self.rollbacks = 0
        self.cursor = self
        self.rows = []
        self.fail = False

    def execute(self, sql, params):
        q = " ".join(sql.lower().split())
        self.sql.append((q, params))
        if self.fail:
            raise ConnectorError("Synthetic provider detail")
        if q == "select id from employee_data where id=%s and password=%s for update":
            emp, password = params
            self.rows = [(emp,)] if self.employees.get(emp) == password else []
        elif q == "select admin_id, password from about_admin where admin_id=%s for update":
            self.rows = [row for row in self.admins if row[0].lower() == params[0].lower()]
        elif q == "insert into about_admin(admin_id, password) values (%s,%s)":
            self.admins.append(tuple(params))
        else:
            raise AssertionError(q)

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


class St:
    def __init__(self, username, password):
        self.username, self.password = username, password
        self.session_state = SimpleNamespace(Admin_ID_Password={"mock-admin": "old-pass"}, Employee_ID_Password={7: 101})
        self.errors = []

    def subheader(self, *args): pass
    def form(self, *args): return nullcontext()
    def text_input(self, label, **kwargs): return self.password if kwargs.get("type") == "password" else self.username
    def form_submit_button(self, *args): return True
    def error(self, message): self.errors.append(message)


class CurrentLoginTests(unittest.TestCase):
    def setUp(self):
        self.db = Db()
        self.admin_cache = {"mock-admin": "old-pass"}
        self.emp_cache = {7: 101}
        source = ast.parse((Path(__file__).resolve().parents[1] / "EPMS.py").read_text())
        body = [node for node in source.body if isinstance(node, (ast.ClassDef, ast.FunctionDef)) and node.name in ("Employee", "Admin", "page_admin_login", "page_employee_login", "page_register")]
        self.ns = {"mysql": SimpleNamespace(connector=SimpleNamespace(Error=ConnectorError))}
        exec(compile(ast.Module(body=body, type_ignores=[]), "synthetic", "exec"), self.ns)
        self.emp = self.ns["Employee"](self.db, self.emp_cache)
        self.admin = self.ns["Admin"](self.db, self.admin_cache, self.emp_cache)
        self.ns.update(emp_logic=self.emp, admin_logic=self.admin)

    def login(self, page, username, password):
        st = St(username, password)
        self.ns["st"] = st
        self.ns[page]()
        return st

    def test_employee_login_rechecks_password_not_stale_cache(self):
        old = self.login("page_employee_login", "7", "101")
        self.assertFalse(hasattr(old.session_state, "emp_logged_in"))
        new = self.login("page_employee_login", "7", "202")
        self.assertEqual(new.session_state.emp_logged_in, 7)
        self.assertEqual(self.db.commits, 0)
        self.assertEqual(self.db.rollbacks, 2)
        self.db.employees.clear()
        self.assertFalse(hasattr(self.login("page_employee_login", "7", "101").session_state, "emp_logged_in"))
        before = len(self.db.sql)
        self.assertFalse(self.emp.authenticate(7, 2**31))
        self.assertFalse(self.emp.authenticate(True, 202))
        self.assertEqual(len(self.db.sql), before)

    def test_admin_login_rechecks_password_and_rejects_ambiguous_rows(self):
        old = self.login("page_admin_login", "mock-admin", "old-pass")
        self.assertFalse(hasattr(old.session_state, "admin_logged_in"))
        new = self.login("page_admin_login", "mock-admin", "current-pass")
        self.assertEqual(new.session_state.admin_logged_in, "mock-admin")
        self.assertFalse(hasattr(self.login("page_admin_login", "MOCK-ADMIN", "current-pass").session_state, "admin_logged_in"))
        self.db.admins.append(("mock-admin", "another-pass"))
        self.assertFalse(hasattr(self.login("page_admin_login", "mock-admin", "current-pass").session_state, "admin_logged_in"))

    def test_admin_registration_uses_current_existing_admin_and_refuses_duplicate(self):
        self.assertFalse(self.admin.registerAdmin("mock-admin", "old-pass", "mock-new", "new-pass"))
        self.assertEqual(self.db.commits, 0)
        self.assertTrue(self.admin.registerAdmin("mock-admin", "current-pass", "mock-new", "new-pass"))
        self.assertFalse(self.admin.registerAdmin("mock-admin", "current-pass", "mock-new", "replacement"))
        self.assertEqual(self.db.commits, 1)
        self.assertIn(("mock-new", "new-pass"), self.db.admins)
        self.assertEqual(self.admin_cache, {"mock-admin": "old-pass"})
        self.assertEqual(self.emp_cache, {7: 101})
        self.assertFalse(self.admin.registerAdmin("mock-admin", "current-pass", "MOCK-NEW", "replacement"))
        self.assertFalse(self.admin.registerAdmin("mock-admin", "current-pass", "", "new-pass"))
        self.assertEqual(self.db.commits, 1)

    def test_logic_never_retains_legacy_credential_maps(self):
        # Optional legacy constructor arguments remain accepted for existing
        # callers, but no longer become attributes or persistent secrets.
        self.assertNotIn("Employee_ID_Password", vars(self.emp))
        self.assertNotIn("Employee_ID_Password", vars(self.admin))
        self.assertNotIn("Admin_ID_Password", vars(self.admin))
        self.assertNotIn("Employee_ID_Password", vars(self.admin.emp))

    def test_admin_registration_form_does_not_reload_all_passwords(self):
        class Form:
            def __init__(self):
                self.successes = []
                self.errors = []
                self.values = iter(("mock-admin", "current-pass", "mock-new", "new-pass"))
            def subheader(self, *_): pass
            def radio(self, *_): return "Admin (requires existing admin)"
            def info(self, *_): pass
            def form(self, *_): return nullcontext()
            def text_input(self, *_, **__): return next(self.values)
            def form_submit_button(self, *_): return True
            def success(self, message): self.successes.append(message)
            def error(self, message): self.errors.append(message)

        form = Form()
        self.ns["st"] = form
        calls = []
        self.ns["refresh_credentials"] = lambda: calls.append(True)
        self.ns["page_register"]()
        self.assertEqual(form.successes, ["New admin created successfully"])
        self.assertFalse(form.errors)
        self.assertEqual(calls, [])
        self.assertEqual(self.db.commits, 1)
        self.assertTrue(all("where admin_id=%s" in sql or sql.startswith("insert ")
                            for sql, _ in self.db.sql))

    def test_provider_error_is_generic_and_no_login(self):
        self.db.fail = True
        for page, user, pw in [("page_admin_login", "mock-admin", "old-pass"), ("page_employee_login", "7", "101")]:
            st = self.login(page, user, pw)
            self.assertFalse(hasattr(st.session_state, "page"))
            self.assertTrue(st.errors)
            self.assertNotIn("Synthetic provider detail", str(st.errors))
        self.assertGreaterEqual(self.db.rollbacks, 2)


if __name__ == "__main__":
    unittest.main()
