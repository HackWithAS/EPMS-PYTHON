# 💼 Employee Payroll Management System

A web-based payroll and workforce management application developed using **Python, Streamlit, and MySQL** for handling salary processing, employee records, attendance monitoring, and internal application workflows.

This project demonstrates practical implementation of backend logic, database integration, and dashboard-based UI development in a real-world business scenario.

---

## 📌 Project Overview

The system automates payroll and HR-related operations by centralizing employee information, compensation calculations, attendance tracking, and request management into one platform.

---

## 👨‍💼 Administrator Functions

* 🔐 Register and authenticate admin accounts
* ➕ Add new employee profiles
* ✏️ Edit existing employee details
* ❌ Remove employee records
* 📋 Access full employee database
* 📊 Generate salary summaries and payroll reports
* 📨 Review employee applications
* ✅ Approve or reject submitted requests
* 🛠 Manage organization-wide payroll operations

---

## 👨‍🔧 Employee Functions

* 🔑 Secure employee login
* 👤 View profile and employment details
* 💰 Access salary breakdown
* 🔄 Update account password
* 📝 Submit leave or general requests
* 📍 Track request/application status
* 🕒 Mark attendance daily
* 📅 Review attendance history

---

## 🧮 Payroll Logic

Salary is processed automatically using the following rules:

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
├── tests/test_database_config.py
├── README.md
└── MySQL Database
```

---

## ⚙️ Setup Instructions

### 📦 Install Dependencies

```bash id="33nwm8"
pip install streamlit mysql-connector-python pandas
```

### 🗃 Create Database

```sql id="px80u7"
CREATE DATABASE Employee_Payroll_System;
```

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

Never commit credentials or secret files, or enter them into a public issue. Missing configuration stops startup without contacting MySQL; connection failures show a generic error. Restart Streamlit after changing configuration. Past source revisions may still contain old settings; if any value was ever real or reused, have the database owner rotate it before running the application. This setup does not migrate application-user passwords or change existing database records.

### 🧪 Run offline configuration tests

```bash
python -m unittest discover -s tests
```

The tests use mocked database and UI interfaces, and never connect to a real database.

### ▶️ Run Project

```bash id="f1b4bt"
streamlit run EPMS.py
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
