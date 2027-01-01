import streamlit as st
import mysql.connector
from datetime import date, datetime
import pandas as pd

import os

class DatabaseConfigurationError(RuntimeError):
    """Missing required database environment settings."""


def database_settings():
    variables = {
        "host": "EPMS_DB_HOST",
        "user": "EPMS_DB_USER",
        "password": "EPMS_DB_PASSWORD",
        "database": "EPMS_DB_NAME",
    }
    settings = {key: os.environ.get(name) for key, name in variables.items()}
    missing = [
        variables[key]
        for key, value in settings.items()
        if value is None or not value.strip()
    ]
    if missing:
        raise DatabaseConfigurationError(
            "Required database settings are missing: " + ", ".join(missing)
        )
    return settings


class Database:
    def __init__(self):
        self.connection = mysql.connector.connect(**database_settings())
        try:
            self.cursor = self.connection.cursor()
        except mysql.connector.Error:
            # A connection was opened even though constructing the cursor
            # failed. Release it before another startup attempt.
            try:
                self.connection.close()
            except mysql.connector.Error:
                pass
            raise


    def create_tables(self):
        self.cursor.execute("""
        create table if not exists Employee_Data(
            ID BIGINT AUTO_INCREMENT PRIMARY KEY,
            Name varchar(255),
            Designation varchar(255),
            Age int,
            Salary float,
            Address varchar(255),
            Joining_date Date,
            Password int
        )""")
        try:
            self.cursor.execute("ALTER TABLE Employee_Data AUTO_INCREMENT = 2410303500")
        except Exception:
            pass

        self.cursor.execute("""
        CREATE TABLE IF NOT EXISTS Applications(
            Application_ID INT AUTO_INCREMENT PRIMARY KEY,
            Employee_ID BIGINT,
            Application_Type VARCHAR(255),
            Description TEXT,
            Status VARCHAR(50) DEFAULT 'Pending',
            Remarks TEXT,
            Applied_Date DATE,
            Applied_Time TIME,
            FOREIGN KEY (Employee_ID) REFERENCES Employee_Data(ID)
        )""")
        try:
            self.cursor.execute("ALTER TABLE Applications AUTO_INCREMENT = 1000")
        except Exception:
            pass

        self.cursor.execute("""
        CREATE TABLE IF NOT EXISTS Attendance(
            Attendance_ID INT AUTO_INCREMENT PRIMARY KEY,
            Employee_ID BIGINT,
            Attendance_Date DATE,
            Attendance_Time TIME,
            Status VARCHAR(50),
            FOREIGN KEY (Employee_ID) REFERENCES Employee_Data(ID)
        )""")

        self.cursor.execute("""
        create table if not exists About_Admin(
            Admin_ID varchar(255),
            Password varchar(255)
        )""")

    def commit(self):
        self.connection.commit()

    def rollback(self):
        self.connection.rollback()

    def close(self):
        self.connection.close()



def read_query(db, sql, params=(), *, one=False):
    """Own a standalone read-only app operation and release its snapshot.

    Session connections live across UI reruns. Leaving a plain SELECT
    transaction open can keep showing stale rows. These view methods are
    separate from the locked write transactions; never commit a read.
    """
    try:
        db.cursor.execute(sql, params)
        result = db.cursor.fetchone() if one else db.cursor.fetchall()
    except mysql.connector.Error:
        try:
            db.rollback()
        except mysql.connector.Error:
            pass
        raise
    db.rollback()
    return result


class Employee:
    def __init__(self, db, Employee_ID_Password=None):
        # The optional legacy argument is accepted for older callers only.
        # Authentication checks the database; never retain credential maps.
        self.db = db
        self.cursor = db.cursor

    def apply_application(self, emp_id, app_type, desc):
        if (type(emp_id) is not int or emp_id <= 0
                or app_type not in ("Leave", "Other")
                or not isinstance(desc, str) or not desc.strip()
                or len(desc.strip().encode("utf-8")) > 65535):
            raise ValueError("Invalid application")
        try:
            self.cursor.execute(
                "SELECT ID FROM Employee_Data WHERE ID=%s FOR UPDATE", (emp_id,)
            )
            if self.cursor.fetchone() is None:
                self.db.rollback()
                return False
            now = datetime.now()
            self.cursor.execute(
                "INSERT INTO Applications(Employee_ID, Application_Type, Description, Applied_Date, Applied_Time) "
                "VALUES (%s, %s, %s, %s, %s)",
                (emp_id, app_type, desc.strip(), now.date(), now.time()),
            )
            self.db.commit()
        except mysql.connector.Error:
            try:
                self.db.rollback()
            except mysql.connector.Error:
                pass
            raise
        return True

    def mark_attendance(self, emp_id):
        if type(emp_id) is not int or emp_id <= 0:
            raise ValueError("Invalid employee ID")
        try:
            # Serialize attendance writers for the same employee. Use a
            # current (locking) read, not a possibly stale session snapshot.
            self.cursor.execute(
                "SELECT ID FROM Employee_Data WHERE ID=%s FOR UPDATE", (emp_id,)
            )
            if self.cursor.fetchone() is None:
                self.db.rollback()
                return "missing"
            now = datetime.now()
            today = now.date()
            self.cursor.execute(
                "SELECT Attendance_ID FROM Attendance "
                "WHERE Employee_ID=%s AND Attendance_Date=%s LIMIT 1 FOR UPDATE",
                (emp_id, today),
            )
            if self.cursor.fetchone() is not None:
                self.db.rollback()
                return "already"
            self.cursor.execute(
                "INSERT INTO Attendance(Employee_ID, Attendance_Date, Attendance_Time, Status) "
                "VALUES (%s, %s, %s, %s)", (emp_id, today, now.time(), "Present")
            )
            self.db.commit()
        except mysql.connector.Error:
            try:
                self.db.rollback()
            except mysql.connector.Error:
                pass
            raise
        return "marked"

    def view_attendance(self, emp_id):
        return read_query(self.db, "SELECT Attendance_Date, Attendance_Time, Status FROM Attendance WHERE Employee_ID=%s ORDER BY Attendance_Date DESC", (emp_id,))

    def _insert_employee(self, sql, params):
        # The insert's generated ID belongs to this cursor. A name lookup
        # after commit can pick another employee when names are duplicated.
        try:
            self.cursor.execute(sql, params)
            employee_id = self.cursor.lastrowid
            if not isinstance(employee_id, int) or employee_id <= 0:
                raise mysql.connector.Error("Missing generated employee ID")
            self.db.commit()
        except mysql.connector.Error:
            try:
                self.db.rollback()
            except mysql.connector.Error:
                pass
            raise
        return employee_id

    @staticmethod
    def _validate_registration(name, password):
        # Match the legacy VARCHAR(255) name and signed MySQL INT password.
        # Reject unusable registrations before a transaction can insert them.
        if not isinstance(name, str) or not name.strip() or len(name) > 255:
            raise ValueError("Invalid employee name")
        try:
            name.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError("Invalid employee name") from None
        if type(password) is not int or not -(2**31) <= password < 2**31:
            raise ValueError("Invalid employee password")

    def register_employee(self, name, password):
        self._validate_registration(name, password)
        return self._insert_employee(
            "INSERT INTO Employee_Data(Name, Password) VALUES (%s, %s)",
            (name, password),
        )

    def Taking_Employee_data(self, name, designation, age, salary, address, joining_date, password):
        self._validate_registration(name, password)
        if type(salary) not in (int, float) or not 0 <= salary < float("inf"):
            raise ValueError("Invalid salary")
        return self._insert_employee("""
            INSERT INTO Employee_Data(Name, Designation, Age, Salary, Address, Joining_date, Password)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (name, designation, age, salary, address, joining_date, password))

    def Calculate_Salary(self, emp_id):
        result = read_query(self.db, "select Salary from Employee_Data where ID = (%s)", (emp_id,), one=True)
        if result is not None:
            base_salary = result[0]
            # Self-registration creates a partial profile; a missing salary
            # is not a zero salary and must not be shown as calculated pay.
            if base_salary is None:
                return {"Salary Status": "Not configured"}
            if type(base_salary) not in (int, float) or not 0 <= base_salary < float("inf"):
                return {"Salary Status": "Invalid base salary"}
            hra = 0.2 * (base_salary or 0)
            da = 0.1 * (base_salary or 0)
            gross_salary = ((base_salary + hra + da) or 0)
            tax = 0.1 * (gross_salary or 0)
            net_salary = ((gross_salary - tax) or 0)
            return {
                'Base Salary': base_salary,
                'HRA': hra,
                'DA': da,
                'Gross Salary': gross_salary,
                'Tax Deducted': tax,
                'Net Salary': net_salary
            }
        else:
            return None

    def authenticate(self, employee_id, password):
        # A session cache must not authenticate a deleted employee or an old
        # password. Locking reads see the current row under MySQL's default
        # transaction isolation; end this read-only transaction immediately.
        if (type(employee_id) is not int or employee_id <= 0
                or type(password) is not int or not -(2**31) <= password < 2**31):
            return False
        try:
            self.cursor.execute(
                "SELECT ID FROM Employee_Data WHERE ID=%s AND Password=%s FOR UPDATE",
                (employee_id, password),
            )
            matched = self.cursor.fetchone() is not None
            self.db.rollback()
            return matched
        except mysql.connector.Error:
            try:
                self.db.rollback()
            except mysql.connector.Error:
                pass
            raise

    def Change_Pass_Emp(self, id1, old_pass, new_pass):
        # The legacy database stores signed INT passwords. Preserve its
        # existing format but do not accept lossy coercions or overflow.
        if (type(id1) is not int or id1 <= 0
                or type(old_pass) is not int or type(new_pass) is not int
                or not -(2**31) <= old_pass < 2**31
                or not -(2**31) <= new_pass < 2**31
                or new_pass == old_pass):
            raise ValueError("Invalid password change")
        try:
            # A cached password can be stale after another session changes
            # it. Match the current value under a row lock before updating.
            self.cursor.execute(
                "SELECT ID FROM Employee_Data WHERE ID=%s AND Password=%s FOR UPDATE",
                (id1, old_pass),
            )
            if self.cursor.fetchone() is None:
                self.db.rollback()
                return False
            self.cursor.execute(
                "UPDATE Employee_Data SET Password=%s WHERE ID=%s AND Password=%s",
                (new_pass, id1, old_pass),
            )
            if self.cursor.rowcount != 1:
                self.db.rollback()
                return False
            self.db.commit()
        except mysql.connector.Error:
            try:
                self.db.rollback()
            except mysql.connector.Error:
                pass
            raise
        return True

    def View_Details(self, id1):
        return read_query(self.db,
            "SELECT ID, Name, Designation, Age, Salary, Address, Joining_date "
            "FROM Employee_Data WHERE ID=%s", (id1,), one=True
        )

    def view_applications_status(self, emp_id):
        return read_query(self.db, "SELECT Application_ID, Application_Type, Status, Remarks FROM Applications WHERE Employee_ID=%s", (emp_id,))


class Admin:
    def __init__(self, db, Admin_ID_Password=None, Employee_ID_Password=None):
        # Keep old positional arguments compatible without retaining secrets.
        self.db = db
        self.cursor = db.cursor
        self.emp = Employee(db)

    @staticmethod
    def _valid_credential_text(value):
        return isinstance(value, str) and bool(value.strip()) and len(value) <= 255

    def _admin_rows(self, admin_id):
        self.cursor.execute(
            "SELECT Admin_ID, Password FROM About_Admin WHERE Admin_ID=%s FOR UPDATE",
            (admin_id,),
        )
        return self.cursor.fetchall()

    def _current_admin(self, admin_id, password):
        rows = self._admin_rows(admin_id)
        # The legacy table does not enforce a unique admin ID. Reject
        # ambiguity rather than accepting whichever row happened to be first.
        return len(rows) == 1 and tuple(rows[0]) == (admin_id, password)

    def authenticate(self, admin_id, password):
        if not all(self._valid_credential_text(v) for v in (admin_id, password)):
            return False
        try:
            matched = self._current_admin(admin_id, password)
            self.db.rollback()
            return matched
        except mysql.connector.Error:
            try:
                self.db.rollback()
            except mysql.connector.Error:
                pass
            raise

    def registerAdmin(self, admin_login_id, admin_login_pass, new_admin_id, new_admin_pass):
        if not all(self._valid_credential_text(v) for v in
                   (admin_login_id, admin_login_pass, new_admin_id, new_admin_pass)):
            return False
        try:
            # Verify the current granting administrator in the same
            # transaction as the new account insert, not a session cache.
            if not self._current_admin(admin_login_id, admin_login_pass) or self._admin_rows(new_admin_id):
                self.db.rollback()
                return False
            self.cursor.execute("insert into About_Admin(Admin_ID, Password) values (%s,%s)", (new_admin_id, new_admin_pass))
            self.db.commit()
        except mysql.connector.Error:
            try:
                self.db.rollback()
            except mysql.connector.Error:
                pass
            raise
        return True

    def view_all_applications(self):
        return read_query(self.db, """SELECT A.Application_ID, E.Name, A.Application_Type, A.Description, A.Status, A.Remarks 
                          FROM Applications A JOIN Employee_Data E ON A.Employee_ID = E.ID""")

    def update_application_status(self, app_id, decision, remarks):
        if type(app_id) is not int or app_id <= 0 or decision not in ("A", "R"):
            raise ValueError("Invalid application ID or decision")
        # Remarks is a legacy MySQL TEXT field (byte limit, not character
        # count). Do not send malformed values or text that cannot fit.
        if not isinstance(remarks, str):
            raise ValueError("Invalid application remarks")
        try:
            remarks_size = len(remarks.encode("utf-8"))
        except UnicodeEncodeError:
            raise ValueError("Invalid application remarks") from None
        if remarks_size > 65535:
            raise ValueError("Invalid application remarks")
        status = "Approved" if decision == "A" else "Rejected"
        try:
            # Lock the application row so missing and unchanged records can
            # be distinguished without a race between lookup and update.
            self.cursor.execute(
                "SELECT Application_ID FROM Applications WHERE Application_ID=%s FOR UPDATE",
                (app_id,),
            )
            if self.cursor.fetchone() is None:
                self.db.rollback()
                return False
            self.cursor.execute(
                "UPDATE Applications SET Status=%s, Remarks=%s WHERE Application_ID=%s",
                (status, remarks, app_id),
            )
            self.db.commit()
        except mysql.connector.Error:
            try:
                self.db.rollback()
            except mysql.connector.Error:
                pass
            raise
        return True

   
    def add_employee(self, name, designation, age, salary, address, joining_date, password):
        return self.emp.Taking_Employee_data(name, designation, age, salary, address, joining_date, password)

    def delete_employee(self, del_id):
        # Lock the parent row before checking application history. Preserve
        # restrictive foreign-key behavior; never remove applications to force
        # an employee deletion.
        try:
            self.cursor.execute(
                "SELECT ID FROM Employee_Data WHERE ID=%s FOR UPDATE", (del_id,)
            )
            if self.cursor.fetchone() is None:
                self.db.rollback()
                return "missing"
            self.cursor.execute(
                "SELECT Application_ID FROM Applications WHERE Employee_ID=%s LIMIT 1",
                (del_id,),
            )
            if self.cursor.fetchone() is not None:
                self.db.rollback()
                return "has_applications"
            self.cursor.execute("DELETE FROM Attendance WHERE Employee_ID = %s", (del_id,))
            self.cursor.execute("DELETE FROM Employee_Data WHERE ID = %s", (del_id,))
            if self.cursor.rowcount != 1:
                self.db.rollback()
                return "missing"
            self.db.commit()
        except mysql.connector.Error:
            # A later successful operation must not commit an earlier
            # incomplete attendance deletion.
            try:
                self.db.rollback()
            except mysql.connector.Error:
                pass
            raise
        return "deleted"

    def update_employee(self, original, name, designation, intage, salary, address, joining_date):
        # Partial self-registered profiles can retain an unconfigured salary.
        # Other values must be finite, numeric and non-negative before a write.
        if salary is not None and (type(salary) not in (int, float) or not 0 <= salary < float("inf")):
            raise ValueError("Invalid salary")
        # The edit may have been open while another administrator updated the
        # same employee. Check the current row under a lock, then write in the
        # same transaction; never overwrite someone else's payroll change.
        upd_id = original[0]
        try:
            self.cursor.execute(
                "SELECT ID, Name, Designation, Age, Salary, Address, Joining_date "
                "FROM Employee_Data WHERE ID=%s FOR UPDATE", (upd_id,)
            )
            current = self.cursor.fetchone()
            if current is None:
                self.db.rollback()
                return "missing"
            if tuple(current) != tuple(original):
                self.db.rollback()
                return "changed"
            self.cursor.execute("""
                UPDATE Employee_Data
                SET Name=%s, Designation=%s, Age=%s, Salary=%s, Address=%s, Joining_date=%s
                WHERE ID=%s
            """, (name, designation, intage, salary, address, joining_date, upd_id))
            # An unchanged row can have zero affected rows in MySQL. The
            # locked read already established that this exact employee exists.
            self.db.commit()
        except mysql.connector.Error:
            try:
                self.db.rollback()
            except mysql.connector.Error:
                pass
            raise
        return "updated"


    def view_employees(self):
        return read_query(self.db,
            "SELECT ID, Name, Designation, Age, Salary, Address, Joining_date "
            "FROM Employee_Data"
        )

    def view_salary_report(self):
        return read_query(self.db, "select ID, Designation, Name, Salary from Employee_Data")




st.set_page_config(page_title="Employee Payroll System", layout="centered")

st.markdown("""
<style>
.header {
  background: linear-gradient(90deg,#4b6cb7,#182848);
  padding: 18px;
  border-radius: 12px;
  color: white;
  text-align: center;
}
.card {
  background: linear-gradient(180deg, #ffffffaa, #ffffff55);
  padding: 12px;
  border-radius: 10px;
  box-shadow: 0 4px 10px rgba(0,0,0,0.08);
}
</style>
""", unsafe_allow_html=True)

st.markdown('<div class="header"><h1>Employee Payroll System</h1></div>', unsafe_allow_html=True)
st.write("\n")


# Store the connection in the current session below, not a process-wide
# cache: concurrent sessions must not share a transaction or mutable cursor.
def get_db():
    return Database()

# Rerunning an older app session may still leave these obsolete dictionaries
# in Streamlit state. Drop them even if opening the database fails; never
# fetch every account password during startup or after an account mutation.
st.session_state.pop("Admin_ID_Password", None)
st.session_state.pop("Employee_ID_Password", None)

if 'db' not in st.session_state:
    db = None
    try:
        db = get_db()
        db.create_tables()
    except DatabaseConfigurationError as exc:
        st.error(str(exc))
        st.stop()
    except mysql.connector.Error:
        # Schema initialization can fail after a connection was opened.
        # Do not leave an uncached live connection on every retry.
        if db is not None:
            try:
                db.close()
            except mysql.connector.Error:
                pass
        # Do not display provider exception messages that may include connection details.
        st.error("Database unavailable. Check configured connection and database permissions, then retry.")
        st.stop()
    st.session_state.db = db

emp_logic = Employee(st.session_state.db)
admin_logic = Admin(st.session_state.db)


col1, col2, col3, col4 = st.columns(4)
with col1:
    if st.button("1. Register", key="register"):
        st.session_state.page = 'register'
with col2:
    if st.button("2. Admin Login", key="admin_login"):
        st.session_state.page = 'admin_login'
with col3:
    if st.button("3. Employee Login", key="emp_login"):
        st.session_state.page = 'emp_login'
with col4:
    if st.button("0. Exit", key="exit"):
        st.session_state.page = 'exit'

if 'page' not in st.session_state:
    st.session_state.page = None

st.write("---")



def page_register():
    st.subheader("Register")
    reg_type = st.radio("Register as:", ("Admin (requires existing admin)", "Employee"))
    if reg_type.startswith("Admin"):
        st.info("To register a new admin you must provide an existing admin's credentials first.")
        with st.form("register_admin_form"):
            login_admin_id = st.text_input("Existing Admin ID")
            login_admin_pass = st.text_input("Existing Admin Password", type='password')
            new_admin_id = st.text_input("New Admin ID")
            new_admin_pass = st.text_input("New Admin Password", type='password')
            submitted = st.form_submit_button("Register Admin")
        if submitted:
            try:
                ok = admin_logic.registerAdmin(login_admin_id, login_admin_pass, new_admin_id, new_admin_pass)
            except mysql.connector.Error:
                st.error("Unable to register the administrator. Verify the record before retrying.")
                return
            if ok:
                st.success("New admin created successfully")
            else:
                st.error("Failed to create admin. Check existing admin credentials.")
    else:
        st.info("Register a new Employee (password must be integer as in original system)")
        with st.form("register_emp_form"):
            name = st.text_input("Name")
            password = st.text_input("Password (integer)", type="password")
            submitted = st.form_submit_button("Register Employee")
        if submitted:
            try:
                pa = int(password)
            except ValueError:
                st.error("Password must be an integer between -2147483648 and 2147483647.")
                return
            try:
                employee_id = emp_logic.register_employee(name, pa)
                st.success(f"Employee Registered. ID: {employee_id}")
            except ValueError as exc:
                if str(exc) == "Invalid employee name":
                    st.error("Enter a valid name (1–255 characters).")
                else:
                    st.error("Password must be an integer between -2147483648 and 2147483647.")
            except mysql.connector.Error:
                st.error("Unable to register the employee. Check whether the record already exists before retrying.")


def page_admin_login():
    st.subheader("Admin Login")
    with st.form("admin_login_form"):
        admin_id = st.text_input("Admin ID")
        admin_pass = st.text_input("Password", type='password')
        submitted = st.form_submit_button("Login")
    if submitted:
        try:
            if admin_logic.authenticate(admin_id, admin_pass):
                st.session_state.admin_logged_in = admin_id
                st.session_state.page = 'admin_panel'
            else:
                st.error("Admin ID Not Found or Wrong Password")
        except mysql.connector.Error:
            st.error("Unable to verify login. Please retry.")


def page_admin_panel():
    st.subheader(f"Admin Panel — {st.session_state.get('admin_logged_in')}")
    menu = st.selectbox("Choose operation:", ["Select",
        "Add Employee",
        "Delete Employee",
        "Update Employee",
        "View Employees",
        "Calculate Salary",
        "View Salary Report",
        "View Applications",
        "Update Application Status",
        "Logout"
    ])
    if menu != "Update Employee":
        st.session_state.pop("update_employee_record", None)
    if menu == "Select":
        pass

    elif menu == "Add Employee":
        with st.form("add_emp_form"):
            name = st.text_input("Name")
            designation = st.text_input("Designation")
            age = st.number_input("Age", min_value=18, max_value=80, step=1)
            salary = st.number_input("Salary", min_value=0, step=100)
            address = st.text_input("Address")
            joining_date = st.date_input("Joining Date")
            password = st.text_input("Password (integer)", type="password")
            submitted = st.form_submit_button("Add Employee")
        if submitted:
            try:
                pwd = int(password)
            except ValueError:
                st.error("Password must be an integer between -2147483648 and 2147483647.")
            else:
                try:
                    emp_id = admin_logic.add_employee(name, designation, int(age), salary, address, joining_date, pwd)
                    st.success(f"Employee added with ID: {emp_id}")
                except ValueError as exc:
                    if str(exc) == "Invalid employee name":
                        st.error("Enter a valid name (1–255 characters).")
                    elif str(exc) == "Invalid employee password":
                        st.error("Password must be an integer between -2147483648 and 2147483647.")
                    else:
                        st.error("Enter a valid non-negative salary.")
                except mysql.connector.Error:
                    st.error("Unable to add the employee. Check whether the record already exists before retrying.")

    elif menu == "Delete Employee":
        del_id = st.text_input("Enter Employee ID to delete")
        if st.button("Delete"):
            try:
                employee_id = int(del_id)
                if employee_id <= 0:
                    raise ValueError
                result = admin_logic.delete_employee(employee_id)
                if result == "deleted":
                    st.success("Employee Deleted")
                elif result == "has_applications":
                    st.error("Employee has application history. No records were deleted.")
                else:
                    st.error("Employee not found. No records were deleted.")
            except ValueError:
                st.error("Enter a valid employee ID")
            except mysql.connector.Error:
                st.error("Unable to delete the employee. Check the record status before retrying.")

    elif menu == "Update Employee":
        upd_id = st.text_input("Enter Employee ID to update").strip()
        owner = st.session_state.get("admin_logged_in")
        draft = st.session_state.get("update_employee_record")
        # A form submission reruns the script; retain only the record explicitly
        # loaded for this administrator and the currently entered employee ID.
        if draft and (draft["owner"] != owner or draft["input"] != upd_id):
            st.session_state.pop("update_employee_record", None)
            draft = None

        if st.button("Load Employee"):
            st.session_state.pop("update_employee_record", None)
            draft = None
            try:
                employee_id = int(upd_id)
                if employee_id <= 0:
                    raise ValueError
                row = read_query(st.session_state.db,
                    "SELECT ID, Name, Designation, Age, Salary, Address, Joining_date "
                    "FROM Employee_Data WHERE ID=%s", (employee_id,), one=True
                )
                if row:
                    revision = st.session_state.get("update_employee_revision", 0) + 1
                    st.session_state.update_employee_revision = revision
                    draft = {"owner": owner, "input": upd_id, "row": row, "revision": revision}
                    st.session_state.update_employee_record = draft
                else:
                    st.error("Employee not found")
            except ValueError:
                st.error("Enter a valid employee ID")
            except mysql.connector.Error:
                st.error("Unable to load the employee. Please retry.")

        if draft:
            row = draft["row"]
            with st.form(f"update_emp_form_{draft['revision']}"):
                name = st.text_input("Name", value=row[1])
                designation = st.text_input("Designation", value=row[2])
                age = st.number_input("Age", value=row[3])
                salary = st.number_input("Salary", value=row[4])
                address = st.text_input("Address", value=row[5])
                joining_date = st.date_input("Joining Date", value=row[6])
                submitted = st.form_submit_button("Update Employee")
            if submitted:
                try:
                    result = admin_logic.update_employee(row, name, designation, int(age), salary, address, joining_date)
                    st.session_state.pop("update_employee_record", None)
                    if result == "updated":
                        st.success("Employee Updated Successfully ! ")
                    elif result == "changed":
                        st.error("Employee details changed. Load the employee again before editing.")
                    else:
                        st.error("Employee no longer exists. Load another employee.")
                except ValueError:
                    st.error("Enter a valid non-negative salary.")
                except mysql.connector.Error:
                    st.error("Unable to update the employee. Please retry.")

    elif menu == "View Employees":
        try:
            rows = admin_logic.view_employees()
        except mysql.connector.Error:
            st.error("Unable to read employees. Please retry.")
            return
        if not rows:
            st.info("No employees yet")
        else:
            
            df = pd.DataFrame(rows, columns=['ID','Name','Designation','Age','Salary','Address','Joining_date'])
            st.dataframe(df)

    elif menu == "Calculate Salary":
        emp_id = st.text_input("Enter Employee ID to calculate salary")
        if st.button("Calculate"):
            try:
                res = emp_logic.Calculate_Salary(int(emp_id))
                if res:
                    for k,v in res.items():
                        st.write(f"**{k}:** {v}")
                else:
                    st.error("Employee ID not found")
            except ValueError:
                st.error("Enter a valid integer employee ID.")
            except mysql.connector.Error:
                st.error("Unable to read salary details. Please retry.")

    elif menu == "View Salary Report":
        try:
            rows = admin_logic.view_salary_report()
        except mysql.connector.Error:
            st.error("Unable to read salary report. Please retry.")
            return
        
        if rows:
            df = pd.DataFrame(rows, columns=['ID','Designation','Name','Salary'])
            st.dataframe(df)
        else:
            st.info("No data")

    elif menu == "View Applications":
        try:
            apps = admin_logic.view_all_applications()
        except mysql.connector.Error:
            st.error("Unable to read applications. Please retry.")
            return
        if not apps:
            st.info("No applications found")
        else:
            
            df = pd.DataFrame(apps, columns=['Application_ID','Employee_Name','Type','Description','Status','Remarks'])
            st.dataframe(df)

    elif menu == "Update Application Status":
        with st.form("update_app_form"):
            app_id = st.number_input("Application ID", min_value=1, step=1)
            decision = st.selectbox("Decision", ("Approve (A)", "Reject (R)"))
            remarks = st.text_area("Remarks")
            submitted = st.form_submit_button("Update")
        if submitted:
            code = {"Approve (A)": "A", "Reject (R)": "R"}.get(decision)
            try:
                if admin_logic.update_application_status(app_id, code, remarks):
                    st.success("Application updated")
                else:
                    st.error("Application not found. No changes were made.")
            except ValueError as exc:
                if str(exc) == "Invalid application remarks":
                    st.error("Remarks must be valid text within 65,535 UTF-8 bytes.")
                else:
                    st.error("Enter a valid application ID and decision.")
            except mysql.connector.Error:
                st.error("Unable to update the application. Check its status before retrying.")

    elif menu == "Logout":
        st.subheader("Logout")
        with st.form("logout_form"):
            st.write("Are you sure you want to logout?")
            submitted = st.form_submit_button("Logout")
        if submitted:
            st.session_state.pop('admin_logged_in', None)
            st.session_state.page = None
            st.success("Logout Successfully! Thanks for using Employee Payroll System.")


def page_employee_login():
    st.subheader("Employee Login")
    with st.form("employee_login_form"):
        emp_id = st.text_input("Employee ID")
        emp_pass = st.text_input("Password (integer)", type='password')
        submitted = st.form_submit_button("Login")
    if submitted:
        try:
            id_int = int(emp_id)
            if emp_logic.authenticate(id_int, int(emp_pass)):
                st.session_state.emp_logged_in = id_int
                st.session_state.page = 'emp_panel'
                

            else:
                st.error("Employee ID Not Found or Wrong Password")
        except ValueError:
            st.error("Employee ID and Password should be integers")
        except mysql.connector.Error:
            st.error("Unable to verify login. Please retry.")


def page_employee_panel():
    st.subheader(f"Employee Panel — ID {st.session_state.get('emp_logged_in')}")
    choice = st.selectbox("Choose:", [
        "View Personal Details",
        "View Salary Report",
        "Change Password",
        "Apply for leave/Application",
        "View Applications",
        "Mark Attendance",
        "View Attendance",
        "Logout"
    ])
    emp_id = st.session_state.get('emp_logged_in')

    if choice == "View Personal Details":
        try:
            row = emp_logic.View_Details(emp_id)
        except mysql.connector.Error:
            st.error("Unable to read employee details. Please retry.")
            return
        if row:
            st.write(f"**ID:** {row[0]}")
            st.write(f"**Name:** {row[1]}")
            st.write(f"**Designation:** {row[2]}")
            st.write(f"**Age:** {row[3]}")
            st.write(f"**Salary:** {row[4]}")
            st.write(f"**Address:** {row[5]}")
            st.write(f"**Joining Date:** {row[6]}")
        else:
            st.error("Employee ID not found")

    elif choice == "View Salary Report":
        try:
            res = emp_logic.Calculate_Salary(emp_id)
        except mysql.connector.Error:
            st.error("Unable to read salary details. Please retry.")
            return
        if res:
            for k,v in res.items():
                st.write(f"**{k}:** {v}")
        else:
            st.error("Employee ID not found")

    elif choice == "Change Password":
        with st.form("change_pass_form"):
            old = st.text_input("Old Password", type='password')
            new = st.text_input("New Password (integer)", type='password')
            submitted = st.form_submit_button("Change Password")
        if submitted:
            try:
                ok = emp_logic.Change_Pass_Emp(emp_id, int(old), int(new))
                if ok:
                    st.success("Password Updated Successfully")
                else:
                    st.error("Wrong old password or employee no longer exists.")
            except ValueError:
                st.error("Enter valid integer passwords in range, with a different new password.")
            except mysql.connector.Error:
                st.error("Unable to change the password. Check the current password before retrying.")

    elif choice == "Apply for leave/Application":
        with st.form("apply_form"):
            app_type = st.selectbox("Application Type", ("Leave", "Other"))
            desc = st.text_area("Description")
            submitted = st.form_submit_button("Submit Application")
        if submitted:
            try:
                if emp_logic.apply_application(emp_id, app_type, desc):
                    st.success("Application submitted successfully")
                else:
                    st.error("Employee no longer exists. Application was not submitted.")
            except ValueError:
                st.error("Select a valid application type and enter a description within the allowed length.")
            except mysql.connector.Error:
                st.error("Unable to submit the application. Check your applications before retrying.")

    elif choice == "View Applications":
        try:
            apps = emp_logic.view_applications_status(emp_id)
        except mysql.connector.Error:
            st.error("Unable to read applications. Please retry.")
            return
        if not apps:
            st.info("No applications found")
        else:
            
            df = pd.DataFrame(apps, columns=['Application_ID','Type','Status','Remarks'])
            st.dataframe(df)

    elif choice == "Mark Attendance":
        if st.button("Mark Attendance"):
            try:
                result = emp_logic.mark_attendance(emp_id)
                if result == "marked":
                    st.success("Attendance marked successfully")
                elif result == "already":
                    st.warning("Attendance already marked for today")
                else:
                    st.error("Employee no longer exists. No attendance was marked.")
            except ValueError:
                st.error("Invalid employee ID. Please sign in again.")
            except mysql.connector.Error:
                st.error("Unable to mark attendance. Check today's record before retrying.")

    elif choice == "View Attendance":
        try:
            data = emp_logic.view_attendance(emp_id)
        except mysql.connector.Error:
            st.error("Unable to read attendance. Please retry.")
            return
        if not data:
            st.info("No attendance record found")
        else:
            
            df = pd.DataFrame(data, columns=['Date','Time','Status'])
            st.dataframe(df)

    elif choice == "Logout":
        st.session_state.pop('emp_logged_in', None)
        st.session_state.page = None
        st.write("Logout Successfully! Thanks for using Employee Payroll System ")




if st.session_state.page == 'register':
    page_register()
elif st.session_state.page == 'admin_login':
    page_admin_login()
elif st.session_state.page == 'admin_panel':

    if st.session_state.get('admin_logged_in'):
        page_admin_panel()
    else:
        st.warning("Please login as admin first")
        page_admin_login()
elif st.session_state.page == 'emp_login':
    page_employee_login()
elif st.session_state.page == 'emp_panel':
    if st.session_state.get('emp_logged_in'):
        page_employee_panel()
    else:
        st.warning("Please login as employee first")
        page_employee_login()
elif st.session_state.page == 'exit':
    st.balloons()
    st.success("Thank you for using Employee Payroll System. You can close this tab.")
else:
    st.info("Choose an option from above to get started.")

