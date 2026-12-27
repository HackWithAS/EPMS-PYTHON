"""Exercise the EPMS startup script without MySQL, Streamlit, or a real database."""

import os
import sys
import types
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

APP_SOURCE = (Path(__file__).resolve().parents[1] / "EPMS.py").read_bytes()
SETTINGS = {
    "EPMS_DB_HOST": "synthetic.invalid",
    "EPMS_DB_USER": "synthetic-user",
    "EPMS_DB_PASSWORD": "synthetic-password",
    "EPMS_DB_NAME": "synthetic-db",
}


class StartupStopped(Exception):
    pass


class ConnectorError(Exception):
    pass


class Session(dict):
    def __getattr__(self, key):
        return self[key]

    def __setattr__(self, key, value):
        self[key] = value


class StartupTests(unittest.TestCase):
    def run_app(self, settings, *, fail_connect=False, fail_query=False):
        self.calls = []
        self.errors = []
        self.session = Session()
        self.stopped = False
        self.connector_exception = ConnectorError("synthetic-password should never appear")

        class Cursor:
            def execute(cursor, sql, *args):
                if fail_query and "CREATE" in sql.upper():
                    raise self.connector_exception

            def fetchall(cursor):
                return []

        cursor = Cursor()

        def connect(**kwargs):
            self.calls.append(kwargs)
            if fail_connect:
                raise self.connector_exception
            return types.SimpleNamespace(cursor=lambda: cursor)

        def stop():
            raise StartupStopped()

        connector = types.ModuleType("mysql.connector")
        connector.connect = connect
        connector.Error = ConnectorError
        mysql = types.ModuleType("mysql")
        mysql.connector = connector
        st = types.ModuleType("streamlit")
        st.session_state = self.session
        st.cache_resource = lambda fn: fn
        st.error = self.errors.append
        st.stop = stop
        st.columns = lambda n: [nullcontext() for _ in range(n)]
        st.button = lambda *args, **kwargs: False
        for method in ("set_page_config", "markdown", "write", "info"):
            setattr(st, method, lambda *args, **kwargs: None)

        with patch.dict(os.environ, settings, clear=True), patch.dict(
            sys.modules,
            {
                "mysql": mysql,
                "mysql.connector": connector,
                "streamlit": st,
                "pandas": types.ModuleType("pandas"),
            },
        ):
            try:
                exec(compile(APP_SOURCE, "EPMS.py", "exec"), {"__name__": "__main__"})
            except StartupStopped:
                self.stopped = True

    def test_all_missing_stops_without_connecting(self):
        self.run_app({})
        self.assertTrue(self.stopped)
        self.assertEqual(self.calls, [])
        self.assertNotIn("db", self.session)
        for key in SETTINGS:
            self.assertIn(key, self.errors[0])

    def test_each_missing_field_stops_without_connecting(self):
        for setting in SETTINGS:
            for empty_value in (None, "", "   "):
                with self.subTest(setting=setting, value=empty_value):
                    settings = dict(SETTINGS)
                    if empty_value is None:
                        del settings[setting]
                    else:
                        settings[setting] = empty_value
                    self.run_app(settings)
                    self.assertTrue(self.stopped)
                    self.assertEqual(self.calls, [])
                    self.assertIn(setting, self.errors[0])
                    self.assertNotIn("db", self.session)
                    self.assertNotIn(SETTINGS["EPMS_DB_PASSWORD"], str(self.errors))

    def test_complete_configuration_reaches_connector_and_initializes(self):
        self.run_app(SETTINGS)
        self.assertFalse(self.stopped)
        self.assertEqual(
            self.calls, [{
                "host": SETTINGS["EPMS_DB_HOST"],
                "user": SETTINGS["EPMS_DB_USER"],
                "password": SETTINGS["EPMS_DB_PASSWORD"],
                "database": SETTINGS["EPMS_DB_NAME"],
            }]
        )
        self.assertEqual(self.errors, [])
        self.assertIn("db", self.session)
        self.assertEqual(self.session.Admin_ID_Password, {})
        self.assertEqual(self.session.Employee_ID_Password, {})

    def test_connector_error_is_sanitized(self):
        self.run_app(SETTINGS, fail_connect=True)
        self.assertTrue(self.stopped)
        self.assertEqual(len(self.calls), 1)
        self.assertNotIn("db", self.session)
        self.assertIn("Database unavailable", self.errors[0])
        self.assertNotIn("synthetic-password", str(self.errors))

    def test_schema_error_does_not_leave_partial_session(self):
        self.run_app(SETTINGS, fail_query=True)
        self.assertTrue(self.stopped)
        self.assertNotIn("db", self.session)
        self.assertNotIn("Admin_ID_Password", self.session)
        self.assertNotIn("Employee_ID_Password", self.session)
        self.assertIn("Database unavailable", self.errors[0])
        self.assertNotIn("synthetic-password", str(self.errors))


if __name__ == "__main__":
    unittest.main()
