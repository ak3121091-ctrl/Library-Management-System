"""Transaction service for issuing, returning, overdue fine creation, and listing loans."""

from __future__ import annotations

import os
import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from backend.database import Database, utc_now_iso
from backend.services.activity_service import record_activity_conn
from backend.services.exceptions import ConflictError, NotFoundError, ValidationError

DEFAULT_LOAN_DAYS = 14
ISSUE_ID_PATTERN = re.compile(r"^ISS-(\d+)$", re.IGNORECASE)
FINE_ID_PATTERN = re.compile(r"^FINE-(\d+)$", re.IGNORECASE)


def _parse_iso_date(value: Any, field_name: str) -> date:
    text = str(value or "").strip()
    if not text:
        raise ValidationError(f"{field_name} is required.")
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValidationError(f"{field_name} must be in YYYY-MM-DD format.") from exc


class TransactionService:
    """Manages book issue and return transactions in SQLite."""

    def __init__(self, db: Database, fine_rate_per_day: Optional[float] = None) -> None:
        self.db = db
        if fine_rate_per_day is not None:
            self.fine_rate_per_day = float(fine_rate_per_day)
        else:
            try:
                self.fine_rate_per_day = max(0.0, float(os.environ.get("LIBRACORE_FINE_PER_DAY", "1.0")))
            except ValueError:
                self.fine_rate_per_day = 1.0

    @staticmethod
    def _generate_issue_id(conn: Any) -> str:
        rows = conn.execute("SELECT issue_id FROM transactions").fetchall()
        max_num = 0
        for r in rows:
            match = ISSUE_ID_PATTERN.match(r["issue_id"])
            if match:
                max_num = max(max_num, int(match.group(1)))
        return f"ISS-{max_num + 1:04d}"

    @staticmethod
    def _generate_fine_id(conn: Any) -> str:
        rows = conn.execute("SELECT fine_id FROM fines").fetchall()
        max_num = 0
        for r in rows:
            match = FINE_ID_PATTERN.match(r["fine_id"])
            if match:
                max_num = max(max_num, int(match.group(1)))
        return f"FINE-{max_num + 1:04d}"

    @staticmethod
    def _enrich_row(row: Any, today: Optional[date] = None) -> Dict[str, Any]:
        ref_today = today or date.today()
        due_dt: Optional[date] = None
        try:
            due_dt = datetime.strptime(row["due_date"], "%Y-%m-%d").date()
        except ValueError:
            due_dt = None

        return_dt: Optional[date] = None
        if row["return_date"]:
            try:
                return_dt = datetime.strptime(row["return_date"], "%Y-%m-%d").date()
            except ValueError:
                return_dt = None

        overdue_days = 0
        if due_dt is not None:
            if row["status"] == "returned" and return_dt is not None:
                overdue_days = max(0, (return_dt - due_dt).days)
            elif row["status"] == "issued":
                overdue_days = max(0, (ref_today - due_dt).days)

        is_lost = bool(row["is_lost"]) if "is_lost" in row.keys() else False
        is_overdue = row["status"] == "issued" and overdue_days > 0 and not is_lost
        effective_status = "lost" if is_lost else ("overdue" if is_overdue else row["status"])

        book_title = row["live_title"] if "live_title" in row.keys() and row["live_title"] else (row["book_title_snapshot"] or "Removed Book")
        book_author = row["live_author"] if "live_author" in row.keys() and row["live_author"] else (row["book_author_snapshot"] or "Unknown")

        return {
            "issue_id": row["issue_id"],
            "book_id": row["book_id"],
            "borrower_id": row["borrower_id"],
            "borrower_name": row["borrower_name"],
            "user_id": row["user_id"],
            "issued_by_user_id": row["issued_by_user_id"],
            "issued_by_name": row["issued_by_name"] if "issued_by_name" in row.keys() else "",
            "issued_by_code": row["issued_by_code"] if "issued_by_code" in row.keys() else "",
            "returned_to_user_id": row["returned_to_user_id"],
            "returned_to_name": row["returned_to_name"] if "returned_to_name" in row.keys() else "",
            "returned_to_code": row["returned_to_code"] if "returned_to_code" in row.keys() else "",
            "is_lost": is_lost,
            "lost_at": row["lost_at"] if "lost_at" in row.keys() else "",
            "lost_by_name": row["lost_by_name"] if "lost_by_name" in row.keys() else "",
            "lost_by_code": row["lost_by_code"] if "lost_by_code" in row.keys() else "",
            "issue_date": row["issue_date"],
            "due_date": row["due_date"],
            "return_date": row["return_date"],
            "status": row["status"],
            "book_title": book_title,
            "book_author": book_author,
            "book_isbn": row["live_isbn"] if "live_isbn" in row.keys() and row["live_isbn"] else "",
            "book_category": row["live_category"] if "live_category" in row.keys() and row["live_category"] else "",
            "overdue_days": overdue_days,
            "is_overdue": is_overdue,
            "effective_status": effective_status,
        }

    def issue_book(
        self,
        payload: Dict[str, Any],
        actor_user: Optional[Dict[str, Any]] = None,
        ip_address: str = "",
    ) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValidationError("Request body must be a valid JSON object.")

        errors: Dict[str, str] = {}
        book_id = str(payload.get("book_id", "")).strip()
        borrower_id = str(payload.get("borrower_id", "")).strip()
        borrower_name = str(payload.get("borrower_name", "")).strip()

        if not book_id:
            errors["book_id"] = "Please select a book."
        if not borrower_id:
            errors["borrower_id"] = "Borrower ID is required."
        elif len(borrower_id) > 60:
            errors["borrower_id"] = "Borrower ID must be 60 characters or fewer."
        if not borrower_name:
            errors["borrower_name"] = "Borrower name is required."
        elif len(borrower_name) > 120:
            errors["borrower_name"] = "Borrower name must be 120 characters or fewer."

        if errors:
            raise ValidationError(next(iter(errors.values())), errors=errors)

        today = date.today()
        issue_date_raw = payload.get("issue_date")
        issue_dt = _parse_iso_date(issue_date_raw, "Issue date") if issue_date_raw else today

        loan_days = DEFAULT_LOAN_DAYS
        if payload.get("loan_days") is not None and str(payload.get("loan_days")).strip() != "":
            try:
                loan_days = int(payload["loan_days"])
                if loan_days < 1 or loan_days > 365:
                    raise ValidationError(
                        "Loan duration must be between 1 and 365 days.",
                        errors={"loan_days": "Loan duration must be between 1 and 365 days."},
                    )
            except (TypeError, ValueError) as exc:
                raise ValidationError("Loan duration must be an integer.") from exc

        due_date_raw = payload.get("due_date")
        due_dt = (
            _parse_iso_date(due_date_raw, "Due date")
            if due_date_raw
            else issue_dt + timedelta(days=loan_days)
        )
        if due_dt < issue_dt:
            raise ValidationError(
                "Due date cannot be earlier than issue date.",
                errors={"due_date": "Due date cannot be earlier than issue date."},
            )

        now = utc_now_iso()
        with self.db.connection() as conn:
            book = conn.execute(
                "SELECT * FROM books WHERE UPPER(book_id) = UPPER(?)",
                (book_id,),
            ).fetchone()
            if book is None:
                raise NotFoundError(f"Book '{book_id}' was not found.")

            if book["available_copies"] <= 0:
                raise ConflictError(
                    f"Cannot issue '{book['title']}': no copies available (0 of {book['total_copies']})."
                )

            dup = conn.execute(
                """
                SELECT 1 FROM transactions
                WHERE status = 'issued' AND UPPER(book_id) = UPPER(?) AND UPPER(borrower_id) = UPPER(?)
                """,
                (book["book_id"], borrower_id),
            ).fetchone()
            if dup:
                raise ConflictError(
                    f"Borrower '{borrower_name}' ({borrower_id}) already has an active issue for '{book['title']}'."
                )

            student_row = conn.execute(
                "SELECT id, full_name, student_id FROM users WHERE LOWER(student_id) = LOWER(?) AND role = 'student'",
                (borrower_id,),
            ).fetchone()
            # IDs generated by LibraCore must resolve to a real student account.
            # Other legacy membership codes remain supported for older non-student records.
            if re.fullmatch(r"STU-\d{4}-\d{1,6}", borrower_id, flags=re.IGNORECASE) and not student_row:
                raise NotFoundError(f"Student ID '{borrower_id}' was not found. Select a registered student.")
            linked_user_id = student_row["id"] if student_row else None
            if student_row:
                # Student ID is the authoritative identity; do not trust a typed display name.
                borrower_id = student_row["student_id"]
                borrower_name = student_row["full_name"]

            issue_id = self._generate_issue_id(conn)
            conn.execute(
                """
                INSERT INTO transactions (
                    issue_id, book_id, book_fk, book_title_snapshot, book_author_snapshot,
                    user_id, borrower_id, borrower_name, issued_by_user_id,
                    issued_by_name, issued_by_code, issue_date, due_date, return_date, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'issued', ?)
                """,
                (
                    issue_id,
                    book["book_id"],
                    book["book_id"],
                    book["title"],
                    book["author"],
                    linked_user_id,
                    borrower_id,
                    borrower_name,
                    actor_user["id"] if actor_user else None,
                    actor_user["full_name"] if actor_user else "",
                    actor_user["user_code"] if actor_user else "",
                    issue_dt.isoformat(),
                    due_dt.isoformat(),
                    now,
                ),
            )

            new_avail = max(0, int(book["available_copies"]) - 1)
            conn.execute(
                "UPDATE books SET available_copies = ?, updated_at = ? WHERE book_id = ?",
                (new_avail, now, book["book_id"]),
            )

            # Automatically fulfill any active reservation held by this student for this book
            if linked_user_id is not None:
                conn.execute(
                    """
                    UPDATE reservations
                    SET status = 'fulfilled', updated_at = ?
                    WHERE user_id = ? AND UPPER(book_id) = UPPER(?) AND status = 'active'
                    """,
                    (now, linked_user_id, book["book_id"]),
                )

            if actor_user:
                record_activity_conn(
                    conn,
                    actor_user_id=actor_user["id"],
                    actor_name=actor_user["full_name"],
                    actor_role=actor_user["role"],
                    action="BOOK_ISSUED",
                    target_type="transaction",
                    target_id=issue_id,
                    details=f"Issued {book['book_id']} ('{book['title']}') to {borrower_name} ({borrower_id})",
                    ip_address=ip_address,
                )

            joined = conn.execute(
                """
                SELECT t.*, b.title AS live_title, b.author AS live_author,
                       b.isbn AS live_isbn, b.category AS live_category
                FROM transactions t
                LEFT JOIN books b ON b.book_id = t.book_fk
                WHERE t.issue_id = ?
                """,
                (issue_id,),
            ).fetchone()
            return self._enrich_row(joined, today=today)

    def return_book(
        self,
        payload: Dict[str, Any],
        actor_user: Optional[Dict[str, Any]] = None,
        ip_address: str = "",
    ) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValidationError("Request body must be a valid JSON object.")

        issue_id = str(payload.get("issue_id", "")).strip()
        if not issue_id:
            raise ValidationError("Issue ID is required.", errors={"issue_id": "Issue ID is required."})

        today = date.today()
        return_date_raw = payload.get("return_date")
        return_dt = _parse_iso_date(return_date_raw, "Return date") if return_date_raw else today
        now = utc_now_iso()

        with self.db.connection() as conn:
            tx = conn.execute(
                "SELECT * FROM transactions WHERE UPPER(issue_id) = UPPER(?)",
                (issue_id,),
            ).fetchone()
            if tx is None:
                raise NotFoundError(f"Transaction '{issue_id}' was not found.")

            if tx["status"] == "returned":
                raise ConflictError(
                    f"Transaction '{tx['issue_id']}' has already been returned on {tx['return_date']}."
                )

            issue_dt = _parse_iso_date(tx["issue_date"], "Issue date")
            if return_dt < issue_dt:
                raise ValidationError(
                    "Return date cannot be earlier than issue date.",
                    errors={"return_date": "Return date cannot be earlier than issue date."},
                )

            due_dt = _parse_iso_date(tx["due_date"], "Due date")
            overdue_days = max(0, (return_dt - due_dt).days)

            if bool(tx["is_lost"]) if "is_lost" in tx.keys() else False:
                conn.execute("UPDATE books SET total_copies = total_copies + 1 WHERE book_id = ?", (tx["book_id"],))

            conn.execute(
                """
                UPDATE transactions
                SET status = 'returned', return_date = ?, returned_to_user_id = ?,
                    returned_to_name = ?, returned_to_code = ?, is_lost = 0
                WHERE issue_id = ?
                """,
                (
                    return_dt.isoformat(),
                    actor_user["id"] if actor_user else None,
                    actor_user["full_name"] if actor_user else "",
                    actor_user["user_code"] if actor_user else "",
                    tx["issue_id"],
                ),
            )

            book = conn.execute(
                "SELECT book_id, total_copies FROM books WHERE UPPER(book_id) = UPPER(?)",
                (tx["book_id"],),
            ).fetchone()
            if book:
                active_for_book = conn.execute(
                    "SELECT COUNT(*) FROM transactions WHERE UPPER(book_id) = UPPER(?) AND status = 'issued' AND is_lost = 0",
                    (book["book_id"],),
                ).fetchone()[0]
                new_avail = max(0, int(book["total_copies"]) - int(active_for_book))
                conn.execute(
                    "UPDATE books SET available_copies = ?, updated_at = ? WHERE book_id = ?",
                    (new_avail, now, book["book_id"]),
                )

            generated_fine = None
            if overdue_days > 0 and self.fine_rate_per_day > 0:
                fine_amount = round(overdue_days * self.fine_rate_per_day, 2)
                fine_id = self._generate_fine_id(conn)
                conn.execute(
                    """
                    INSERT OR IGNORE INTO fines (
                        fine_id, issue_id, user_id, borrower_id, borrower_name,
                        overdue_days, amount, paid_amount, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 'unpaid', ?, ?)
                    """,
                    (
                        fine_id,
                        tx["issue_id"],
                        tx["user_id"],
                        tx["borrower_id"],
                        tx["borrower_name"],
                        overdue_days,
                        fine_amount,
                        now,
                        now,
                    ),
                )
                generated_fine = {"fine_id": fine_id, "amount": fine_amount, "overdue_days": overdue_days}

            if actor_user:
                record_activity_conn(
                    conn,
                    actor_user_id=actor_user["id"],
                    actor_name=actor_user["full_name"],
                    actor_role=actor_user["role"],
                    action="BOOK_RETURNED",
                    target_type="transaction",
                    target_id=tx["issue_id"],
                    details=f"Returned {tx['book_id']} from {tx['borrower_name']} (overdue: {overdue_days}d)",
                    ip_address=ip_address,
                )

            joined = conn.execute(
                """
                SELECT t.*, b.title AS live_title, b.author AS live_author,
                       b.isbn AS live_isbn, b.category AS live_category
                FROM transactions t
                LEFT JOIN books b ON b.book_id = t.book_fk
                WHERE t.issue_id = ?
                """,
                (tx["issue_id"],),
            ).fetchone()
            result = self._enrich_row(joined, today=today)
            if generated_fine:
                result["fine"] = generated_fine
            return result

    def mark_lost(self, issue_id: str, actor_user: Dict[str, Any], ip_address: str = "") -> Dict[str, Any]:
        issue_id = str(issue_id or "").strip()
        if not issue_id:
            raise ValidationError("Issue ID is required.")
        now = utc_now_iso()
        with self.db.connection() as conn:
            tx = conn.execute("SELECT * FROM transactions WHERE UPPER(issue_id)=UPPER(?)", (issue_id,)).fetchone()
            if not tx:
                raise NotFoundError(f"Transaction '{issue_id}' was not found.")
            if tx["status"] != "issued":
                raise ConflictError("Only an active issued book can be marked lost.")
            if bool(tx["is_lost"]):
                raise ConflictError("This issue is already marked as lost.")
            book = conn.execute("SELECT total_copies FROM books WHERE book_id=?", (tx["book_id"],)).fetchone()
            if not book or int(book["total_copies"]) <= 0:
                raise ConflictError("The catalogue copy count cannot be reduced further.")
            conn.execute("""UPDATE transactions SET is_lost=1,lost_at=?,lost_by_user_id=?,lost_by_name=?,lost_by_code=?
                WHERE issue_id=?""", (now, actor_user["id"], actor_user["full_name"], actor_user["user_code"], tx["issue_id"]))
            new_total = int(book["total_copies"]) - 1
            active = conn.execute("SELECT COUNT(*) FROM transactions WHERE book_id=? AND status='issued' AND is_lost=0", (tx["book_id"],)).fetchone()[0]
            new_available = max(0, new_total - int(active))
            conn.execute("UPDATE books SET total_copies=?,available_copies=?,updated_at=? WHERE book_id=?",
                (new_total,new_available,now,tx["book_id"]))
            record_activity_conn(conn, actor_user_id=actor_user["id"], actor_name=actor_user["full_name"],
                actor_role=actor_user["role"], action="BOOK_MARKED_LOST", target_type="transaction",
                target_id=tx["issue_id"], details=f"Marked {tx['book_id']} as lost; borrower {tx['borrower_name']} ({tx['borrower_id']})",
                ip_address=ip_address)
            joined = conn.execute("""SELECT t.*,b.title AS live_title,b.author AS live_author,b.isbn AS live_isbn,b.category AS live_category
                FROM transactions t LEFT JOIN books b ON b.book_id=t.book_fk WHERE t.issue_id=?""", (tx["issue_id"],)).fetchone()
            return self._enrich_row(joined)

    def list_transactions(
        self,
        status_filter: Optional[str] = None,
        query: Optional[str] = None,
        scope: Optional[str] = None,
        user_id: Optional[int] = None,
        student_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        clauses = []
        params: list[Any] = []

        if user_id is not None:
            if student_id:
                clauses.append("(t.user_id = ? OR LOWER(t.borrower_id) = LOWER(?))")
                params.extend([user_id, student_id])
            else:
                clauses.append("t.user_id = ?")
                params.append(user_id)

        if scope and scope.lower() == "daily":
            today_str = date.today().isoformat()
            clauses.append("(t.issue_date = ? OR t.return_date = ?)")
            params.extend([today_str, today_str])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self.db.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT t.*, b.title AS live_title, b.author AS live_author,
                       b.isbn AS live_isbn, b.category AS live_category
                FROM transactions t
                LEFT JOIN books b ON b.book_id = t.book_fk
                {where_sql}
                ORDER BY t.issue_date DESC, t.issue_id DESC
                """,
                params,
            ).fetchall()

        today = date.today()
        enriched = [self._enrich_row(r, today=today) for r in rows]

        if status_filter and status_filter.lower() != "all":
            target = status_filter.strip().lower()
            if target == "overdue":
                enriched = [tx for tx in enriched if tx["is_overdue"]]
            elif target == "issued":
                enriched = [tx for tx in enriched if tx["status"] == "issued" and not tx["is_lost"]]
            elif target == "lost":
                enriched = [tx for tx in enriched if tx["is_lost"]]
            elif target == "returned":
                enriched = [tx for tx in enriched if tx["status"] == "returned"]

        if query and query.strip():
            kw = query.strip().lower()
            enriched = [
                tx
                for tx in enriched
                if kw in tx["issue_id"].lower()
                or kw in tx["book_id"].lower()
                or kw in tx["book_title"].lower()
                or kw in tx["borrower_id"].lower()
                or kw in tx["borrower_name"].lower()
                or kw in str(tx.get("issued_by_name", "")).lower()
                or kw in str(tx.get("issued_by_code", "")).lower()
                or kw in str(tx.get("returned_to_name", "")).lower()
                or kw in str(tx.get("returned_to_code", "")).lower()
                or kw in str(tx.get("lost_by_name", "")).lower()
                or kw in str(tx.get("lost_by_code", "")).lower()
            ]

        return enriched

    def list_active_transactions(self, query: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.list_transactions(status_filter="issued", query=query)
