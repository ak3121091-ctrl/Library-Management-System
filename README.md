# LibraCore 3.0 — Universal Multi-Device Library Management Platform

A full-stack, installable PWA **Library Management Platform** for **iPhone**, **Android**, **iPad/Tablets**, **Windows**, and **macOS**, featuring enterprise authentication, role-based access control (**Admin**, **Cashier**, **Student**), **SQLite** relational persistence, safe legacy **CSV migration**, a synchronized multi-device **Digital Book Reader**, and a **Vanilla HTML5, CSS3, and JavaScript** frontend backed by **Python Flask**.

---

## What's New in LibraCore 3.0
- **Universal Multi-Device Responsive UI:** Mobile-first bottom navigation bar, safe-area inset support (`env(safe-area-inset-*)`) for iPhone notch/home indicator, collapsible sidebar drawer, touch-friendly controls (`40–44px+`), and responsive tablet/desktop layouts (`375×812` through `1920×1080`).
- **Progressive Web App (PWA):** Web App Manifest (`/manifest.json`), PNG & Apple Touch icons, versioned Service Worker (`/sw.js`) caching only static shell assets, update-available prompt, `/offline.html` fallback, and strict `Cache-Control: no-store` on all `/api/*` endpoints.
- **Universal Digital Book Reader & Sync Hub:** Single-page mobile layout, adaptive tablet/desktop two-page spread, full-screen mode, touch swipe page turns, line spacing & font sizing, 4 reading themes (`Paper`, `Light`, `Sepia`, `Dark`), synced user preferences, conflict-safe multi-device progress sync (`device_label` + `client_updated_at`), note modal, annotation deletion, and dedicated Student views for **Reading History**, **Bookmarks**, **Highlights**, **Notes**, **Reading Streak**, and **Revision Tests**.
- **Mobile Staff Workflows & Dashboards:** Camera barcode/ISBN scanning (`BarcodeDetector` + manual barcode/ISBN fallback), mobile transaction receipts, **Lost & Found Books**, **Overdue Records**, Admin **Digital Reading Activity** card, and role-scoped `/api/notifications`.

## 2.1.2 Reader usability fixes (Preserved)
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
- **Backend**: Python 3.12+, Flask 3.x, Werkzeug security utilities, optional Flask-CORS, `pypdf`, and Waitress / Gunicorn WSGI (`wsgi.py`).
- **PWA & Offline Shell**: Web App Manifest (`/manifest.json`), Service Worker (`/sw.js`), and offline fallback (`/offline.html`). Static shell caching only; live APIs and digital books are never cached offline.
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

   To create a clean distributable archive (`dist/LibraCore_3_0_Final.zip`) excluding `.git/`, `.venv/`, caches, `.env`, `.secret_key`, databases, and uploaded ebooks:

   ```powershell
   .\.venv\Scripts\python.exe -m backend.cli package-zip --output dist/LibraCore_3_0_Final.zip
   ```

4. **Start the Server (Development or Waitress WSGI)**:

   Development server (`http://127.0.0.1:5000`):

   ```powershell
   .\.venv\Scripts\python.exe backend/app.py
   ```

   Production-style Waitress WSGI server on Windows (`http://127.0.0.1:5000` or `0.0.0.0:5000`):

   ```powershell
   .\.venv\Scripts\python.exe wsgi.py
   ```

   Open `http://127.0.0.1:5000` (unauthenticated visitors redirect to `/login`).

---

## Multi-Device Access & PWA Installation

### Local Network Mobile Testing (Same Wi-Fi)
1. Bind the WSGI server to all interfaces and allow TCP port `5000` in Windows Defender Firewall:
   ```powershell
   $env:LIBRACORE_HOST = "0.0.0.0"
   $env:LIBRACORE_PORT = "5000"
   .\.venv\Scripts\python.exe wsgi.py
   ```
2. Find your PC's Wi-Fi IPv4 address using `ipconfig`.
3. On a phone or tablet connected to the **same Wi-Fi**, open `http://<YOUR-PC-IP>:5000`.
   *(Note: `localhost` / `127.0.0.1` on a PC cannot be reached from an iPhone outside the PC. Devices outside your local Wi-Fi require public HTTPS hosting.)*

### Install on iPhone / iPad (Safari)
> iOS Safari requires **HTTPS** for full PWA standalone installation and camera barcode scanning.
1. Open your HTTPS LibraCore URL in **Safari**.
2. Tap the **Share** button in Safari's toolbar.
3. Scroll down and tap **Add to Home Screen**, then tap **Add**.

### Install on Android (Chrome)
1. Open your HTTPS LibraCore URL (or `http://localhost:5000` via USB port-forwarding) in **Chrome**.
2. Tap **Install App** in the LibraCore topbar (or **Settings → Install LibraCore App**, or Chrome **⋮ → Install app**).

### Install on PC (Windows / macOS)
1. Open LibraCore in **Chrome** or **Microsoft Edge**.
2. Click **Install App** in LibraCore or the install icon in the browser address bar.

---

## Production HTTPS Deployment

1. **Environment Variables** (in `.env` or host environment; never commit `.env`):
   - `LIBRACORE_ENV=production` (enables `SESSION_COOKIE_SECURE=True` and suppresses dev reset-token logs)
   - `LIBRACORE_SECRET_KEY=<long-random-secret>`
   - `LIBRACORE_TRUSTED_PROXIES=127.0.0.1` (only honor `X-Forwarded-For` behind your reverse proxy IP/CIDR)
   - `LIBRACORE_CORS_ALLOWED_ORIGINS=` (blank = same-origin only)
   - `LIBRACORE_SMTP_HOST`, `LIBRACORE_SMTP_PORT`, `LIBRACORE_SMTP_USERNAME`, `LIBRACORE_SMTP_PASSWORD`, `LIBRACORE_SMTP_FROM`
2. **WSGI Server behind HTTPS Reverse Proxy (Nginx / Caddy):**
   - **Windows:** `.\.venv\Scripts\python.exe wsgi.py` (Waitress)
   - **Linux/macOS:** `gunicorn -w 2 --threads 4 -b 127.0.0.1:8000 wsgi:app`
   - Terminate TLS (`https://`) at Caddy or Nginx and forward `X-Forwarded-For` / `X-Forwarded-Proto` to the WSGI upstream.
3. **Persistent Storage:** Mount persistent storage for `backend/data/libracore.db`, `backend/data/.secret_key`, `backend/data/ebooks/`, and `backend/data/backups/`.

---

## Database Backup & Restore

### Create a Safe Backup
- **Option A (Online SQLite hot backup via Python):**
  ```powershell
  .\.venv\Scripts\python.exe -c "import sqlite3, datetime; s=sqlite3.connect('backend/data/libracore.db'); d=sqlite3.connect(f'backend/data/backups/libracore.db.{datetime.datetime.now():%Y%m%d_%H%M%S}.bak'); s.backup(d); d.close(); s.close()"
  ```
- **Option B (Offline copy):** Stop the server (`Ctrl+C`), then copy `backend/data/libracore.db`, `backend/data/.secret_key`, and `backend/data/ebooks/` to your backup drive.

### Restore from Backup
1. Stop the running LibraCore server (`Ctrl+C`).
2. Move aside any `-wal` / `-shm` files (`libracore.db-wal`, `libracore.db-shm`) if present.
3. Copy your verified `.bak` file over `backend/data/libracore.db`.
4. Run `.\.venv\Scripts\python.exe -m backend.cli init-db` (applies any missing additive schema columns safely without overwriting rows) and restart the server.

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
