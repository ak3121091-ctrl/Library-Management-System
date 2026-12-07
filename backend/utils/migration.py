"""Safe, idempotent CSV-to-SQLite migration with automatic backups and verification."""

from __future__ import annotations

import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from backend.database import Database, utc_now_iso
from backend.utils.csv_handler import CSVStorage


def _norm_isbn(isbn: str) -> str:
    return re.sub(r"[\s-]+", "", str(isbn or "")).upper()


def _backup_file(path: Path, backup_dir: Path, stamp: str) -> str | None:
    if not path.exists() or path.stat().st_size == 0:
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    dest = backup_dir / f"{path.name}.{stamp}.bak"
    shutil.copy2(path, dest)
    return dest.name


def migrate_csv_to_sqlite(data_dir: Path | str, db: Database) -> Dict[str, Any]:
    """Back up existing CSVs and safely import non-duplicate books & transactions into SQLite."""
    storage = CSVStorage(data_dir=data_dir)
    csv_books = storage.read_books()
    csv_transactions = storage.read_transactions()

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = Path(data_dir) / "backups"
    backups: List[str] = []

    if csv_books:
        b_name = _backup_file(storage.books_path, backup_dir, stamp)
        if b_name:
            backups.append(b_name)
    if csv_transactions:
        t_name = _backup_file(storage.transactions_path, backup_dir, stamp)
        if t_name:
            backups.append(t_name)

    now = utc_now_iso()
    books_migrated = 0
    books_skipped = 0
    tx_migrated = 0
    tx_skipped = 0

    with db.connection() as conn:
        for b in csv_books:
            norm = _norm_isbn(b["isbn"])
            exists = conn.execute(
                "SELECT 1 FROM books WHERE book_id = ? OR norm_isbn = ?",
                (b["book_id"], norm),
            ).fetchone()
            if exists:
                books_skipped += 1
                continue
            conn.execute(
                """
                INSERT INTO books (
                    book_id, title, author, isbn, norm_isbn, category, publisher,
                    publication_year, total_copies, available_copies, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    b["book_id"],
                    b["title"],
                    b["author"],
                    b["isbn"],
                    norm,
                    b["category"],
                    b["publisher"],
                    int(b["publication_year"]),
                    int(b["total_copies"]),
                    int(b["available_copies"]),
                    now,
                    now,
                ),
            )
            books_migrated += 1

        for tx in csv_transactions:
            exists = conn.execute(
                "SELECT 1 FROM transactions WHERE issue_id = ?",
                (tx["issue_id"],),
            ).fetchone()
            if exists:
                tx_skipped += 1
                continue

            book_row = conn.execute(
                "SELECT book_id, title, author FROM books WHERE UPPER(book_id) = UPPER(?)",
                (tx["book_id"],),
            ).fetchone()
            user_row = conn.execute(
                "SELECT id FROM users WHERE LOWER(student_id) = LOWER(?)",
                (tx["borrower_id"],),
            ).fetchone()

            conn.execute(
                """
                INSERT INTO transactions (
                    issue_id, book_id, book_fk, book_title_snapshot, book_author_snapshot,
                    user_id, borrower_id, borrower_name, issue_date, due_date, return_date,
                    status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tx["issue_id"],
                    book_row["book_id"] if book_row else tx["book_id"],
                    book_row["book_id"] if book_row else None,
                    book_row["title"] if book_row else "Legacy Book",
                    book_row["author"] if book_row else "Unknown",
                    user_row["id"] if user_row else None,
                    tx["borrower_id"],
                    tx["borrower_name"],
                    tx["issue_date"],
                    tx["due_date"],
                    tx["return_date"],
                    tx["status"],
                    now,
                ),
            )
            tx_migrated += 1

        # Reconcile available_copies against active issued transactions
        all_books = conn.execute("SELECT book_id, total_copies FROM books").fetchall()
        for row in all_books:
            active_count = conn.execute(
                "SELECT COUNT(*) FROM transactions WHERE UPPER(book_id) = UPPER(?) AND status = 'issued'",
                (row["book_id"],),
            ).fetchone()[0]
            total = max(int(row["total_copies"]), int(active_count))
            available = max(0, total - int(active_count))
            conn.execute(
                "UPDATE books SET total_copies = ?, available_copies = ?, updated_at = ? WHERE book_id = ?",
                (total, available, now, row["book_id"]),
            )

        db_books_count = conn.execute("SELECT COUNT(*) FROM books").fetchone()[0]
        db_tx_count = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]

    return {
        "backups_created": backups,
        "csv_books_found": len(csv_books),
        "books_migrated": books_migrated,
        "books_skipped": books_skipped,
        "csv_transactions_found": len(csv_transactions),
        "transactions_migrated": tx_migrated,
        "transactions_skipped": tx_skipped,
        "db_books_total": db_books_count,
        "db_transactions_total": db_tx_count,
        "verified": db_books_count >= books_migrated and db_tx_count >= tx_migrated,
    }
