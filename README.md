# LibraCore 2.1.2 — Library Management System & Role-Based Portal

A full-stack, responsive **Library Management System** featuring enterprise authentication, role-based access control (**Admin**, **Cashier**, **Student**), **SQLite** relational persistence, safe legacy **CSV migration**, and a **Vanilla HTML5, CSS3, and JavaScript** frontend backed by **Python Flask**.

---

## 2.1.2 Reader usability fixes
- Fixed narrow-screen reader layout so extracted PDF lines wrap within the page instead of being horizontally clipped.
- Made reader page columns explicitly shrinkable and constrained page content to the available width.
- Fixed mobile page navigation so a final single page can be reached when the book has an even number of pages.
- Reader fetches the facing page only in two-page desktop mode; mobile mode displays one page at a time.
- Highlights and notes selected on the right-hand page now save against that page number.
- Added left/right keyboard navigation while the reader is open (ignored while typing in form fields).
- Removed a duplicate annotations request when opening a book.

## Core Capabilities

### 1. Authentication & Security Architecture
- **Premium Auth Pages (`/login`, `/signup`, `/forgot-password`, `/reset-password`)**: Dark charcoal glassmorphic interface with subtle radial lighting, show/hide password toggles, password strength indicator, loading states, and field-level error reporting.
- **Public Student Sign-Up Only**: `/api/auth/register` validates full name, email uniqueness, password confirmation, terms agreement, and blocks any non-student `role` payload with `403`. Student IDs are generated automatically in the format `STU-YYYY-0001`; the ID is shown after registration and remains permanent.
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
  - **My Reading**: digital editions of currently issued books, two-page book-style reader, resume from last saved page, adjustable text size, highlights, bookmarks, notes, reading streaks, and book-completion revision tests.
- **Digital Book Content**: Admin can upload authorized PDF, EPUB, TXT, or Markdown copies (30 MB maximum). The backend extracts text for the reader and content-based revision tests. Students can open a digital edition only while they hold an active issue for that physical title.
- **Accountability & Lost Books**: every transaction stores the student's permanent ID and name plus the issuing/returning staff member's name and staff code. Admin/Cashier can mark an active issue as lost; the ledger keeps the borrower and staff audit trail and adjusts the catalogue copy count. If the book is later found, use Return / Found to restore the copy.

### 3. Themes & Visual Modes
Includes 4 instant UI themes persisted locally: **White Mode (Vibrant Color)**, **Dark Mode (Midnight Neon)**, **Editorial Cinema**, and **Matcha Minimal**.

---

## Technology Stack

- **Frontend**: Vanilla HTML5, CSS3, ES6 JavaScript (`Fetch API`, inline SVG charts, safe `el()` DOM rendering) — zero frontend frameworks.
- **Backend**: Python 3.12+, Flask 3.x, Werkzeug security utilities, optional Flask-CORS.
- **Database & Storage**: SQLite (`backend/data/libracore.db`) with foreign keys & indexed tables for users, books, transactions, digital books, reading progress, annotations, sessions, quizzes, reservations, fines, payments, activity logs, and password resets; legacy CSV backup & migration (`backend/utils/migration.py`). Uploaded digital files are stored under `backend/data/ebooks/`.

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

   To securely reset any existing user's temporary password (sets `must_change_password = 1` without deleting users or history), or sync all three initial accounts from `.env`:

   ```powershell
   .\.venv\Scripts\python.exe -m backend.cli reset-password --identifier admin@libracore.local
   .\.venv\Scripts\python.exe -m backend.cli sync-env-passwords
   ```

   To create a clean distributable archive excluding `.git/`, `.venv/`, caches, `.env`, `.secret_key`, databases, and backups:

   ```powershell
   .\.venv\Scripts\python.exe -m backend.cli package-zip
   ```

4. **Production Deployment Environment Variables** (in `.env` or host environment):
   - `LIBRACORE_ENV=production` (automatically enables `SESSION_COOKIE_SECURE=True` and suppresses dev token logging)
   - `LIBRACORE_TRUSTED_PROXIES=127.0.0.1` (only honor `X-Forwarded-For` behind listed proxy IPs/CIDRs)
   - `LIBRACORE_CORS_ALLOWED_ORIGINS=` (blank = same-origin only; explicit origin allowlist when needed)
   - `LIBRACORE_SMTP_HOST`, `LIBRACORE_SMTP_PORT`, `LIBRACORE_SMTP_USERNAME`, `LIBRACORE_SMTP_PASSWORD`, `LIBRACORE_SMTP_FROM` (for real password-reset email delivery)

5. **Start the Flask Server**:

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


---

## Seed Book Catalogue

The starter catalogue contains five real Computer Science titles covering Python, Machine Learning, Algorithms, DSA with C++, and Database Systems. Bibliographic metadata and short subject-coverage summaries are documented in [`backend/data/books_catalogue.md`](backend/data/books_catalogue.md).

The CSV seed records use ISBN-13 identifiers and proposed inventory counts:
- Python Crash Course, 3rd Edition — 5 copies
- Hands-On Machine Learning, 3rd Edition — 3 copies
- Introduction to Algorithms, 4th Edition — 5 copies
- Data Structure and Algorithm in C++, 4th Edition — 4 copies
- Database System Concepts, 7th Edition — 4 copies

**Important:** These counts are starter inventory values. Adjust them to match the physical books actually held by the library. The project includes bibliographic records and original subject summaries, not copyrighted full-text books or PDFs.


## Digital Reading Setup & Usage

1. Install the updated dependencies after extracting this version:

   ```powershell
   python -m pip install -r requirements.txt
   ```

2. Start the app and sign in as Admin. Open **Digital Book Content**, select the matching catalogue record, and upload an authorized PDF, EPUB, TXT, or Markdown file. PDF files must contain selectable text; scanned pages require OCR before upload.
3. Issue the physical book to a student through the normal Cashier/Admin circulation flow.
4. The student opens **My Reading**. Only books with an active issue and an uploaded digital edition can be opened. The reader saves page position, notes, highlights, bookmarks, and reading days.
5. A revision test becomes available after the reader reaches 100% progress. The current test generator creates simple cloze/keyword questions from extracted book text. It is a local, deterministic first version—not an AI tutor or a guarantee of deep comprehension questions. A higher-quality semantic quiz generator would need an AI model/API integration.

**Copyright:** LibraCore does not include complete copyrighted books. Upload only digital copies the library is licensed or otherwise authorized to store and provide to students.
