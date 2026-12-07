"""Thread-safe CSV storage handler with atomic writes, recovery, and inventory sync."""

from __future__ import annotations

import csv
import logging
import os
import shutil
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterator, List, Tuple

logger = logging.getLogger(__name__)

BOOKS_HEADERS = [
    "book_id",
    "title",
    "author",
    "isbn",
    "category",
    "publisher",
    "publication_year",
    "total_copies",
    "available_copies",
]

TRANSACTIONS_HEADERS = [
    "issue_id",
    "book_id",
    "borrower_id",
    "borrower_name",
    "issue_date",
    "due_date",
    "return_date",
    "status",
]


class CSVStorage:
    """Manages persistent CSV storage for books and transactions."""

    def __init__(self, data_dir: Path | str | None = None) -> None:
        if data_dir is None:
            self.data_dir = Path(__file__).resolve().parent.parent / "data"
        else:
            self.data_dir = Path(data_dir)
        self.books_path = self.data_dir / "books.csv"
        self.transactions_path = self.data_dir / "transactions.csv"
        self._lock = threading.RLock()
        self.last_warnings: List[str] = []
        self.ensure_storage()

    @contextmanager
    def lock(self) -> Iterator[None]:
        """Acquire storage re-entrant lock for multi-file atomic operations."""
        with self._lock:
            yield

    def ensure_storage(self) -> None:
        """Create data directory and CSV files with headers if missing or empty."""
        with self._lock:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            self._ensure_csv_file(self.books_path, BOOKS_HEADERS)
            self._ensure_csv_file(self.transactions_path, TRANSACTIONS_HEADERS)

    @staticmethod
    def _ensure_csv_file(path: Path, headers: List[str]) -> None:
        if not path.exists() or path.stat().st_size == 0:
            CSVStorage._atomic_write_rows(path, headers, [])

    @staticmethod
    def _atomic_write_rows(path: Path, headers: List[str], rows: List[Dict[str, Any]]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{path.stem}_",
            suffix=".tmp",
            dir=str(path.parent),
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=headers, extrasaction="ignore")
                writer.writeheader()
                for row in rows:
                    writer.writerow({key: row.get(key, "") for key in headers})
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, path)
        except Exception:
            if os.path.exists(tmp_name):
                try:
                    os.remove(tmp_name)
                except OSError:
                    pass
            raise

    def _backup_corrupted_file(self, path: Path, reason: str) -> None:
        if not path.exists():
            return
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = path.with_name(f"{path.stem}.corrupted.{timestamp}.bak")
        try:
            shutil.copy2(path, backup_path)
            warning = f"Recovered corrupted {path.name} ({reason}); backup created."
            logger.warning(warning)
            self.last_warnings.append(warning)
        except OSError as exc:
            logger.warning("Failed to backup corrupted %s: %s", path.name, exc)

    def _read_raw_csv(self, path: Path, expected_headers: List[str]) -> Tuple[List[Dict[str, str]], bool]:
        self._ensure_csv_file(path, expected_headers)
        try:
            with open(path, "r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                if not reader.fieldnames:
                    self._backup_corrupted_file(path, "missing header row")
                    self._atomic_write_rows(path, expected_headers, [])
                    return [], True

                normalized_fields = [f.strip() for f in reader.fieldnames if f is not None]
                missing_cols = [col for col in expected_headers if col not in normalized_fields]
                if missing_cols:
                    self._backup_corrupted_file(path, f"missing columns: {', '.join(missing_cols)}")
                    self._atomic_write_rows(path, expected_headers, [])
                    return [], True

                rows: List[Dict[str, str]] = []
                for raw_row in reader:
                    if not raw_row:
                        continue
                    cleaned: Dict[str, str] = {}
                    has_value = False
                    for key in expected_headers:
                        val = raw_row.get(key)
                        val_str = "" if val is None else str(val).strip()
                        if val_str:
                            has_value = True
                        cleaned[key] = val_str
                    if has_value:
                        rows.append(cleaned)
                return rows, False
        except (csv.Error, UnicodeDecodeError, OSError) as exc:
            self._backup_corrupted_file(path, str(exc))
            self._atomic_write_rows(path, expected_headers, [])
            return [], True

    def read_books(self) -> List[Dict[str, Any]]:
        """Read, validate, and deduplicate books from books.csv."""
        with self._lock:
            raw_rows, _ = self._read_raw_csv(self.books_path, BOOKS_HEADERS)
            books: List[Dict[str, Any]] = []
            seen_ids = set()
            seen_isbns = set()
            needs_rewrite = False

            for row in raw_rows:
                book_id = row.get("book_id", "").strip()
                title = row.get("title", "").strip()
                author = row.get("author", "").strip()
                isbn = row.get("isbn", "").strip()
                norm_isbn = "".join(ch for ch in isbn.upper() if ch.isalnum())

                if not book_id or not title or not author or not isbn:
                    needs_rewrite = True
                    continue
                if book_id in seen_ids or (norm_isbn and norm_isbn in seen_isbns):
                    needs_rewrite = True
                    continue

                try:
                    pub_year = int(row.get("publication_year", "0"))
                    total_copies = int(row.get("total_copies", "0"))
                    available_copies = int(row.get("available_copies", "0"))
                except ValueError:
                    needs_rewrite = True
                    continue

                if total_copies < 0 or available_copies < 0:
                    total_copies = max(0, total_copies)
                    available_copies = max(0, min(available_copies, total_copies))
                    needs_rewrite = True

                seen_ids.add(book_id)
                if norm_isbn:
                    seen_isbns.add(norm_isbn)

                books.append(
                    {
                        "book_id": book_id,
                        "title": title,
                        "author": author,
                        "isbn": isbn,
                        "category": row.get("category", "General").strip() or "General",
                        "publisher": row.get("publisher", "Unknown").strip() or "Unknown",
                        "publication_year": pub_year,
                        "total_copies": total_copies,
                        "available_copies": min(available_copies, total_copies),
                    }
                )

            if needs_rewrite:
                self.write_books(books)
            return books

    def write_books(self, books: List[Dict[str, Any]]) -> None:
        """Persist book records atomically to books.csv."""
        with self._lock:
            self._atomic_write_rows(self.books_path, BOOKS_HEADERS, books)

    def read_transactions(self) -> List[Dict[str, Any]]:
        """Read, validate, and deduplicate transactions from transactions.csv."""
        with self._lock:
            raw_rows, _ = self._read_raw_csv(self.transactions_path, TRANSACTIONS_HEADERS)
            transactions: List[Dict[str, Any]] = []
            seen_ids = set()
            needs_rewrite = False

            for row in raw_rows:
                issue_id = row.get("issue_id", "").strip()
                book_id = row.get("book_id", "").strip()
                borrower_id = row.get("borrower_id", "").strip()
                borrower_name = row.get("borrower_name", "").strip()
                issue_date = row.get("issue_date", "").strip()
                due_date = row.get("due_date", "").strip()
                return_date = row.get("return_date", "").strip()
                status = row.get("status", "").strip().lower()

                if not issue_id or not book_id or not borrower_id or not borrower_name:
                    needs_rewrite = True
                    continue
                if issue_id in seen_ids:
                    needs_rewrite = True
                    continue
                if status not in ("issued", "returned"):
                    status = "returned" if return_date else "issued"
                    needs_rewrite = True

                seen_ids.add(issue_id)
                transactions.append(
                    {
                        "issue_id": issue_id,
                        "book_id": book_id,
                        "borrower_id": borrower_id,
                        "borrower_name": borrower_name,
                        "issue_date": issue_date,
                        "due_date": due_date,
                        "return_date": return_date,
                        "status": status,
                    }
                )

            if needs_rewrite:
                self.write_transactions(transactions)
            return transactions

    def write_transactions(self, transactions: List[Dict[str, Any]]) -> None:
        """Persist transaction records atomically to transactions.csv."""
        with self._lock:
            self._atomic_write_rows(self.transactions_path, TRANSACTIONS_HEADERS, transactions)

    def load_consistent_state(self) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Load books and transactions and synchronize available_copies with active issues."""
        with self._lock:
            books = self.read_books()
            transactions = self.read_transactions()

            active_counts: Dict[str, int] = {}
            for tx in transactions:
                if tx["status"] == "issued":
                    bid = tx["book_id"]
                    active_counts[bid] = active_counts.get(bid, 0) + 1

            changed = False
            for book in books:
                issued_count = active_counts.get(book["book_id"], 0)
                if book["total_copies"] < issued_count:
                    book["total_copies"] = issued_count
                    changed = True
                expected_available = max(0, book["total_copies"] - issued_count)
                if book["available_copies"] != expected_available:
                    book["available_copies"] = expected_available
                    changed = True

            if changed:
                self.write_books(books)

            return books, transactions
