# LibraCore 2.0 — Library Management System & Role-Based Portal

A full-stack, responsive **Library Management System** featuring enterprise authentication, role-based access control (**Admin**, **Cashier**, **Student**), **SQLite** relational persistence, safe legacy **CSV migration**, and a **Vanilla HTML5, CSS3, and JavaScript** frontend backed by **Python Flask**.

---

## Core Capabilities

### 1. Authentication & Security Architecture
- **Premium Auth Pages (`/login`, `/signup`, `/forgot-password`, `/reset-password`)**: Dark charcoal glassmorphic interface with subtle radial lighting, show/hide password toggles, password strength indicator, loading states, and field-level error reporting.
- **Public Student Sign-Up Only**: `/api/auth/register` validates full name, email uniqueness, Student ID uniqueness, password confirmation, terms agreement, and blocks any non-student `role` payload with `403`.
- **Credential & Session Hardening**:
  - Passwords hashed with Werkzeug (`scrypt` / `pbkdf2`) — zero plaintext passwords stored or returned.
  - Anti-session-fixation (`session.clear()` on login), `HttpOnly` + `SameSite=Lax` cookies, CSRF protection via `X-CSRF-Token`, and account/IP login throttling (`429`).
  - Bootstrap accounts require a mandatory password rotation on first login (`must_change_password = 1`).
  - Server-side `@require_auth` and `@require_roles(...)` guard every protected page (`/`, `/app`, `/index.html`) and `/api/*` endpoint.

### 2. Three Role-Based Portals
- **Admin Portal**:
  - 8 live KPIs (Total Books, Total Students, Total Cashiers, Books Currently Issued, Available Books, Overdue Books, Total/Active Reservations, and Fine Collection Summary).
  - Full book catalog management (`add`, `edit`, `delete`, duplicate ISBN protection, stock reconciliation).
  - Cashier account provisioning & user activation/deactivation (`Admin` / `Cashier` / `Student` directory).
  - Reservation queue moderation, Fine assessment & payment/waiver recording, Activity Audit Logs, CSV/JSON Report Exports, and Legacy CSV-to-SQLite migration trigger.
- **Cashier Portal**:
  - Circulation desk overview (`Daily Transactions`, `Active Issued`, `Overdue Books`, `Available Copies`).
  - Issue and Return workflows with Quick Student Lookup, automatic 14-day due dates, overdue fine creation (`LIBRACORE_FINE_PER_DAY`), and duplicate-return prevention.
  - Registered Student search and personal Cashier Activity History.
  - Blocked from Admin-only actions (book catalog CRUD, cashier creation, fine overrides, full user directory, CSV export).
- **Student Portal**:
  - Personal dashboard showing borrowed books, overdue status, active holds, and unpaid fine balance.
  - Live Book Catalogue search, detailed metadata modal, and self-service Reservations (with active-loan & duplicate-reservation guards).
  - Personal Borrowing History (`My Loans`), Reservations (`Cancel`), Fines ledger, and Profile settings.
  - Strictly isolated to the signed-in student's own records.

### 3. Themes & Visual Modes
Includes 4 instant UI themes persisted locally: **White Mode (Vibrant Color)**, **Dark Mode (Midnight Neon)**, **Editorial Cinema**, and **Matcha Minimal**.

---

## Technology Stack

- **Frontend**: Vanilla HTML5, CSS3, ES6 JavaScript (`Fetch API`, inline SVG charts, safe `el()` DOM rendering) — zero frontend frameworks.
- **Backend**: Python 3.12+, Flask 3.x, Werkzeug security utilities, optional Flask-CORS.
- **Database & Storage**: SQLite (`backend/data/libracore.db`) with foreign keys & indexed tables (`users`, `books`, `transactions`, `reservations`, `fines`, `fine_payments`, `activity_logs`, `password_reset_tokens`), plus legacy CSV backup & migration (`backend/utils/migration.py`).

---

## Setup & Initialization (Windows / VS Code)

1. **Create & activate virtual environment**:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   ```

2. **Configure environment credentials safely (never commit `.env`)**:

   Copy `.env.example` to `.env` and fill in strong temporary bootstrap passwords for initial setup:

   ```powershell
   Copy-Item .env.example .env
   ```

   Edit `.env` or set temporary process environment variables:
   - `LIBRACORE_ADMIN_PASSWORD`
   - `LIBRACORE_CASHIER_PASSWORD`
   - `LIBRACORE_STUDENT_PASSWORD`

3. **Initialize SQLite database, migrate any legacy CSVs, and seed initial accounts**:

   ```powershell
   .\.venv\Scripts\python.exe -m backend.cli init-db
   .\.venv\Scripts\python.exe -m backend.cli migrate-csv
   .\.venv\Scripts\python.exe -m backend.cli seed-users
   ```

   Seeded accounts created idempotently (requiring password change on first login):
   - **Admin**: `admin@libracore.local`
   - **Cashier**: `cashier01@libracore.local`
   - **Student**: `student01@libracore.local` (`Student ID`: `STU-2026-001`)

4. **Start the Flask Server**:

   ```powershell
   .\.venv\Scripts\python.exe backend/app.py
   ```

   Open `http://127.0.0.1:5000` (unauthenticated visitors redirect to `/login`).

---

## Automated Testing

Run the complete `pytest` suite covering authentication, password hashing, CSRF, lockouts, RBAC isolation, circulation, overdue fines, reservations, CSV-to-SQLite migration, and CLI idempotency:

```powershell
python -m pytest -v tests/test_library_system.py
```
