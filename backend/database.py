"""SQLite database connection, schema initialization, and helpers for LibraCore 2.0."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional


def utc_now_iso() -> str:
    """Return current UTC timestamp as ISO-8601 string."""
    return datetime.now(timezone.utc).isoformat()


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_code TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    username TEXT NOT NULL UNIQUE,
    email TEXT NOT NULL UNIQUE,
    student_id TEXT UNIQUE,
    role TEXT NOT NULL CHECK(role IN ('admin', 'cashier', 'student')),
    password_hash TEXT NOT NULL,
    must_change_password INTEGER NOT NULL DEFAULT 0 CHECK(must_change_password IN (0, 1)),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS books (
    book_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    author TEXT NOT NULL,
    isbn TEXT NOT NULL,
    norm_isbn TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL,
    publisher TEXT NOT NULL,
    publication_year INTEGER NOT NULL,
    total_copies INTEGER NOT NULL CHECK(total_copies >= 0),
    available_copies INTEGER NOT NULL CHECK(available_copies >= 0 AND available_copies <= total_copies),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS transactions (
    issue_id TEXT PRIMARY KEY,
    book_id TEXT NOT NULL,
    book_fk TEXT REFERENCES books(book_id) ON DELETE SET NULL,
    book_title_snapshot TEXT NOT NULL DEFAULT '',
    book_author_snapshot TEXT NOT NULL DEFAULT '',
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    borrower_id TEXT NOT NULL,
    borrower_name TEXT NOT NULL,
    issued_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    issued_by_name TEXT NOT NULL DEFAULT '',
    issued_by_code TEXT NOT NULL DEFAULT '',
    returned_to_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    returned_to_name TEXT NOT NULL DEFAULT '',
    returned_to_code TEXT NOT NULL DEFAULT '',
    is_lost INTEGER NOT NULL DEFAULT 0 CHECK(is_lost IN (0,1)),
    lost_at TEXT NOT NULL DEFAULT '',
    lost_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    lost_by_name TEXT NOT NULL DEFAULT '',
    lost_by_code TEXT NOT NULL DEFAULT '',
    issue_date TEXT NOT NULL,
    due_date TEXT NOT NULL,
    return_date TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK(status IN ('issued', 'returned')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reservations (
    reservation_id TEXT PRIMARY KEY,
    book_id TEXT NOT NULL REFERENCES books(book_id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK(status IN ('active', 'fulfilled', 'cancelled', 'expired')),
    reserved_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fines (
    fine_id TEXT PRIMARY KEY,
    issue_id TEXT NOT NULL UNIQUE REFERENCES transactions(issue_id) ON DELETE CASCADE,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    borrower_id TEXT NOT NULL,
    borrower_name TEXT NOT NULL,
    overdue_days INTEGER NOT NULL CHECK(overdue_days >= 0),
    amount REAL NOT NULL CHECK(amount >= 0),
    paid_amount REAL NOT NULL DEFAULT 0 CHECK(paid_amount >= 0),
    status TEXT NOT NULL CHECK(status IN ('unpaid', 'partial', 'paid', 'waived')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fine_payments (
    payment_id TEXT PRIMARY KEY,
    fine_id TEXT NOT NULL REFERENCES fines(fine_id) ON DELETE CASCADE,
    amount REAL NOT NULL CHECK(amount > 0),
    payment_method TEXT NOT NULL CHECK(payment_method IN ('cash', 'card', 'upi', 'waiver', 'other')),
    reference_note TEXT NOT NULL DEFAULT '',
    recorded_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    paid_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS activity_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    actor_name TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    action TEXT NOT NULL,
    target_type TEXT NOT NULL DEFAULT '',
    target_id TEXT NOT NULL DEFAULT '',
    details TEXT NOT NULL DEFAULT '',
    ip_address TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS password_reset_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    expires_at TEXT NOT NULL,
    used INTEGER NOT NULL DEFAULT 0 CHECK(used IN (0, 1)),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS digital_books (
    book_id TEXT PRIMARY KEY REFERENCES books(book_id) ON DELETE CASCADE,
    stored_filename TEXT NOT NULL,
    original_filename TEXT NOT NULL,
    file_format TEXT NOT NULL CHECK(file_format IN ('pdf', 'epub', 'txt', 'md')),
    file_size INTEGER NOT NULL DEFAULT 0,
    page_count INTEGER NOT NULL DEFAULT 0,
    pages_json TEXT NOT NULL DEFAULT '[]',
    uploaded_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    uploaded_by_name TEXT NOT NULL DEFAULT '',
    uploaded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reading_progress (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    book_id TEXT NOT NULL REFERENCES books(book_id) ON DELETE CASCADE,
    last_page INTEGER NOT NULL DEFAULT 1,
    total_pages INTEGER NOT NULL DEFAULT 1,
    progress_pct REAL NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL,
    last_read_at TEXT NOT NULL,
    completed_at TEXT NOT NULL DEFAULT '',
    device_label TEXT NOT NULL DEFAULT '',
    client_updated_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(user_id, book_id)
);

CREATE TABLE IF NOT EXISTS reading_preferences (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    font_size INTEGER NOT NULL DEFAULT 17,
    line_height REAL NOT NULL DEFAULT 1.8,
    reader_theme TEXT NOT NULL DEFAULT 'paper',
    spread_mode TEXT NOT NULL DEFAULT 'auto',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reading_annotations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    book_id TEXT NOT NULL REFERENCES books(book_id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('highlight', 'note', 'bookmark')),
    selected_text TEXT NOT NULL DEFAULT '',
    note_text TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reading_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    book_id TEXT NOT NULL REFERENCES books(book_id) ON DELETE CASCADE,
    session_date TEXT NOT NULL,
    minutes INTEGER NOT NULL DEFAULT 1,
    pages_read INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    UNIQUE(user_id, book_id, session_date)
);

CREATE TABLE IF NOT EXISTS reading_quizzes (
    quiz_id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    book_id TEXT NOT NULL REFERENCES books(book_id) ON DELETE CASCADE,
    questions_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reading_quiz_attempts (
    attempt_id TEXT PRIMARY KEY,
    quiz_id TEXT NOT NULL REFERENCES reading_quizzes(quiz_id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    book_id TEXT NOT NULL REFERENCES books(book_id) ON DELETE CASCADE,
    score INTEGER NOT NULL,
    total_questions INTEGER NOT NULL,
    answers_json TEXT NOT NULL,
    completed_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_users_role ON users(role);
CREATE INDEX IF NOT EXISTS idx_users_student_id ON users(student_id);
CREATE INDEX IF NOT EXISTS idx_books_category ON books(category);
CREATE INDEX IF NOT EXISTS idx_tx_status ON transactions(status);
CREATE INDEX IF NOT EXISTS idx_tx_book_id ON transactions(book_id);
CREATE INDEX IF NOT EXISTS idx_tx_borrower_id ON transactions(borrower_id);
CREATE INDEX IF NOT EXISTS idx_tx_user_id ON transactions(user_id);
CREATE INDEX IF NOT EXISTS idx_tx_issue_date ON transactions(issue_date);
CREATE INDEX IF NOT EXISTS idx_res_book_status ON reservations(book_id, status);
CREATE INDEX IF NOT EXISTS idx_res_user_status ON reservations(user_id, status);
CREATE INDEX IF NOT EXISTS idx_fines_status ON fines(status);
CREATE INDEX IF NOT EXISTS idx_fines_user ON fines(user_id);
CREATE INDEX IF NOT EXISTS idx_logs_created ON activity_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logs_actor ON activity_logs(actor_user_id);
CREATE INDEX IF NOT EXISTS idx_reading_prog_user ON reading_progress(user_id, last_read_at DESC);
CREATE INDEX IF NOT EXISTS idx_reading_ann_user_kind ON reading_annotations(user_id, kind, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_reading_sess_user_date ON reading_sessions(user_id, session_date DESC);
CREATE INDEX IF NOT EXISTS idx_reading_quiz_att_user ON reading_quiz_attempts(user_id, completed_at DESC);
"""


class Database:
    """Thread-safe SQLite database manager."""

    def __init__(self, data_dir: Optional[Path | str] = None, db_path: Optional[Path | str] = None) -> None:
        if data_dir is None:
            self.data_dir = Path(__file__).resolve().parent / "data"
        else:
            self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = Path(db_path) if db_path else (self.data_dir / "libracore.db")
        self._lock = threading.RLock()
        self.init_db()

    @contextmanager
    def lock(self) -> Iterator[None]:
        with self._lock:
            yield

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(str(self.db_path), timeout=15.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    @staticmethod
    def _ensure_legacy_columns(conn: sqlite3.Connection) -> None:
        """Additive schema migrations for databases created by earlier LibraCore builds."""
        digital_columns = {row[1] for row in conn.execute("PRAGMA table_info(digital_books)").fetchall()}
        if digital_columns and "page_count" not in digital_columns:
            conn.execute("ALTER TABLE digital_books ADD COLUMN page_count INTEGER NOT NULL DEFAULT 0")
        prog_columns = {row[1] for row in conn.execute("PRAGMA table_info(reading_progress)").fetchall()}
        if prog_columns and "device_label" not in prog_columns:
            conn.execute("ALTER TABLE reading_progress ADD COLUMN device_label TEXT NOT NULL DEFAULT ''")
        if prog_columns and "client_updated_at" not in prog_columns:
            conn.execute("ALTER TABLE reading_progress ADD COLUMN client_updated_at TEXT NOT NULL DEFAULT ''")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(transactions)").fetchall()}
        additions = {
            "issued_by_name": "TEXT NOT NULL DEFAULT ''",
            "issued_by_code": "TEXT NOT NULL DEFAULT ''",
            "returned_to_name": "TEXT NOT NULL DEFAULT ''",
            "returned_to_code": "TEXT NOT NULL DEFAULT ''",
            "is_lost": "INTEGER NOT NULL DEFAULT 0",
            "lost_at": "TEXT NOT NULL DEFAULT ''",
            "lost_by_user_id": "INTEGER REFERENCES users(id) ON DELETE SET NULL",
            "lost_by_name": "TEXT NOT NULL DEFAULT ''",
            "lost_by_code": "TEXT NOT NULL DEFAULT ''",
        }
        for name, declaration in additions.items():
            if name not in columns:
                conn.execute(f"ALTER TABLE transactions ADD COLUMN {name} {declaration}")
        # Backfill actor snapshots where linked accounts still exist.
        conn.execute(
            "UPDATE transactions SET issued_by_name = COALESCE((SELECT full_name FROM users WHERE users.id = transactions.issued_by_user_id), '') WHERE issued_by_name = ''"
        )
        conn.execute(
            "UPDATE transactions SET issued_by_code = COALESCE((SELECT user_code FROM users WHERE users.id = transactions.issued_by_user_id), '') WHERE issued_by_code = ''"
        )
        conn.execute(
            "UPDATE transactions SET returned_to_name = COALESCE((SELECT full_name FROM users WHERE users.id = transactions.returned_to_user_id), '') WHERE returned_to_name = ''"
        )
        conn.execute(
            "UPDATE transactions SET returned_to_code = COALESCE((SELECT user_code FROM users WHERE users.id = transactions.returned_to_user_id), '') WHERE returned_to_code = ''"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tx_lost ON transactions(is_lost, status)")

    def init_db(self) -> None:
        with self._lock:
            conn = sqlite3.connect(str(self.db_path), timeout=15.0)
            try:
                conn.execute("PRAGMA journal_mode = WAL;")
                conn.execute("PRAGMA foreign_keys = ON;")
                conn.executescript(SCHEMA_SQL)
                self._ensure_legacy_columns(conn)
                conn.commit()
            finally:
                conn.close()
