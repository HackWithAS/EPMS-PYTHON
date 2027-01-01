# 💼 Employee Payroll Management System

A web-based payroll and workforce management application developed using **Python, Streamlit, and MySQL** for handling salary processing, employee records, attendance monitoring, and internal application workflows.

This learning project demonstrates backend logic, database integration, and dashboard-based UI development for a fictional business scenario. Use a synthetic development database, not real employee or payroll records.

---

## 📌 Project Overview

The system automates payroll and HR-related operations by centralizing employee information, compensation calculations, attendance tracking, and request management into one platform.

---

## 👨‍💼 Administrator Functions

* 🔐 Register and authenticate admin accounts
* ➕ Add new employee profiles
* ✏️ Edit existing employee details
* ❌ Remove an employee without application history; failed transactions are rolled back
* 📋 Access employee profiles (passwords excluded)
* 📊 Generate salary summaries and payroll reports
* 📨 Review employee applications
* ✅ Approve or reject submitted requests
* 🛠 Manage organization-wide payroll operations

---

## 👨‍🔧 Employee Functions

* 🔑 Employee login (demo credential format; not production-ready)
* 👤 View profile and employment details
* 💰 Access salary breakdown
* 🔄 Update account password
* 📝 Submit leave or general requests
* 📍 Track request/application status
* 🕒 Mark attendance daily
* 📅 Review attendance history

---

## 🧮 Payroll Logic

The demo calculates salary using these illustrative fixed rates, not a jurisdiction-specific tax or payroll policy. A missing base salary is reported as not configured, distinct from a zero salary. Invalid stored salary values are not displayed as calculated pay. Invalid salary lookup IDs and database read failures show bounded, generic messages rather than raw input or connector diagnostics. New administrative salary entries and edits reject negative, non-finite or nonnumeric amounts before writing; incomplete self-registered profiles may retain an unconfigured salary.

* 🏠 HRA = 20% of Base Salary
* 📈 DA = 10% of Base Salary
* 💸 Tax = 10% of Gross Salary
* 💵 Net Salary = Gross Salary − Tax

---

## 🛠 Technology Stack

* 🐍 Python
* 🎨 Streamlit
* 🗄 MySQL
* 📊 Pandas
* 🔌 MySQL Connector

---

## 📂 Folder Structure

```text id="i9yj1f"
Employee-Payroll-Management-System/
├── EPMS.py
├── tests/
│   ├── test_database_config.py
│   ├── test_employee_edit.py
│   ├── test_employee_registration.py
│   ├── test_employee_delete.py
│   ├── test_employee_profile_payroll.py
│   └── test_application_status.py
├── README.md
└── MySQL Database
```

---

## ⚙️ Setup Instructions

### 📦 Install Dependencies

Use a local virtual environment so these packages do not change your system Python:

```sh
python -m venv .venv
```

Activate with `source .venv/bin/activate` on Bash or `.\.venv\Scripts\Activate.ps1` on Windows PowerShell. If you cannot activate a PowerShell script, invoke the virtual environment's Python directly rather than weakening machine policy.

```bash id="33nwm8"
python -m pip install streamlit mysql-connector-python pandas
```

### 🗃 Create Database

```sql id="px80u7"
CREATE DATABASE Employee_Payroll_System;
```

The database itself must already exist. On first launch `EPMS.py` attempts to create `Employee_Data`, `Applications`, `Attendance` and `About_Admin`, and adjusts the starting auto-increment values for two tables when permitted. Use a dedicated local development schema with the necessary schema-scoped CREATE/ALTER and CRUD permissions, not a MySQL root or production account. These statements are initialization, not a schema migration.

**Fresh-install limit:** the Admin registration screen requires an existing admin account, while `About_Admin` begins empty; the application has no secure first-admin bootstrap. Employee self-registration and administrative employee creation require a nonblank name of at most 255 characters and a signed 32-bit integer password, matching the legacy database and login constraints; invalid values are rejected before any insert. This is compatibility validation, not a password-strength or storage improvement. Do not seed a real administrator or use real employee credentials to work around this limitation. A secure bootstrap/migration and authorization review are prerequisites for any real payroll deployment.

### 🔒 Configure the database connection privately

Set all four environment variables in the same shell that starts Streamlit:

| Variable | Meaning |
| --- | --- |
| `EPMS_DB_HOST` | Host for your authorized development database |
| `EPMS_DB_USER` | Dedicated MySQL user with only the required database permissions |
| `EPMS_DB_PASSWORD` | Password for that user |
| `EPMS_DB_NAME` | Database name created above |

For a local Bash shell, enter values interactively so the password is not written into shell history:

```bash
read -r -p "Database host: " EPMS_DB_HOST
read -r -p "Database user: " EPMS_DB_USER
read -r -s -p "Database password: " EPMS_DB_PASSWORD; echo
read -r -p "Database name: " EPMS_DB_NAME
export EPMS_DB_HOST EPMS_DB_USER EPMS_DB_PASSWORD EPMS_DB_NAME
```

On Windows PowerShell, configure the same variables in the current session; prompt privately for the password:

```powershell
$env:EPMS_DB_HOST = Read-Host "Database host"
$env:EPMS_DB_USER = Read-Host "Database user"
$env:EPMS_DB_PASSWORD = [System.Net.NetworkCredential]::new("", (Read-Host "Database password" -AsSecureString)).Password
$env:EPMS_DB_NAME = Read-Host "Database name"
```

Never commit credentials or secret files, or enter them into a public issue. Missing configuration stops startup without contacting MySQL; connection failures show a generic error. Restart Streamlit after changing configuration. Past source revisions may still contain old settings; if any value was ever real or reused, have the database owner rotate it before running the application. This setup does not migrate application-user passwords or change existing database records. Although this review masks password entry and removes credentials from profile queries and tables, the legacy password schema and authentication still require a separate secure migration and access-control review before real employee use.

### 🧪 Run offline regression tests

```bash
python -m unittest discover -s tests
```

The tests cover startup, editing, registration ID collisions, transaction rollback, application-status changes, profile/payroll display, and attendance check-ins. Attendance uses a per-employee transactional lock before reading and inserting the current day; repeated or missing-employee requests roll back instead of reporting a new check-in. Existing attendance history is not rewritten. Employee edits compare the loaded profile with a current locked database row before saving, so concurrent changes (including salary) require a fresh load rather than being overwritten; failed writes roll back. Employee password changes now verify the current database value under a lock, reject stale old-password values, and commit only the database update. Employee/admin login and new-admin registration verify current credentials using a transaction-scoped locking read; ambiguous or duplicate legacy admin IDs fail closed. Startup and account mutations no longer fetch or retain bulk password dictionaries in application state; obsolete caches from older app sessions are removed at startup. This reduces plaintext copies but does not secure the legacy database password columns or password input widgets. Already-authenticated sessions are not retroactively revoked, and the legacy schema still needs a unique admin key, password hashing, secure bootstrap, and authorization migration before real use. Application submission rejects empty descriptions, validates the employee still exists, records the date/time from one timestamp, and rolls back unconfirmed writes. They use mocked database and UI interfaces, and never connect to a real database. MySQL locking/transaction behavior and real Streamlit sessions must be verified in an isolated synthetic integration database before deployment.

### ▶️ Run Project

```bash id="f1b4bt"
python -m streamlit run EPMS.py
```

---

## 👨‍💻 Author

**Ayush Sharma**

---

## 🚀 Future Improvements

* 📄 Automated Payslip Generation
* 📧 Email Notification Integration
* ☁️ Cloud Deployment
* 🔐 Advanced Role Management
