"""Book reservation service for students and administrators."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from backend.database import Database, utc_now_iso
from backend.services.activity_service import record_activity_conn
from backend.services.exceptions import ConflictError, NotFoundError, ServiceError, ValidationError

RES_ID_PATTERN = re.compile(r"^RES-(\d+)$", re.IGNORECASE)
MAX_ACTIVE_RESERVATIONS_PER_STUDENT = 5


class ReservationService:
    """Manages book reservations, cancellations, and fulfillment."""

    def __init__(self, db: Database) -> None:
        self.db = db

    @staticmethod
    def _generate_res_id(conn: Any) -> str:
        rows = conn.execute("SELECT reservation_id FROM reservations").fetchall()
        max_num = 0
        for r in rows:
            match = RES_ID_PATTERN.match(r["reservation_id"])
            if match:
                max_num = max(max_num, int(match.group(1)))
        return f"RES-{max_num + 1:04d}"

    def create_reservation(
        self,
        *,
        user: Dict[str, Any],
        book_id: str,
        ip_address: str = "",
    ) -> Dict[str, Any]:
        target_book = str(book_id or "").strip()
        if not target_book:
            raise ValidationError("Book ID is required to place a reservation.")

        now = utc_now_iso()
        today = date.today()
        expires_at = (today + timedelta(days=5)).isoformat()

        with self.db.connection() as conn:
            book = conn.execute(
                "SELECT * FROM books WHERE UPPER(book_id) = UPPER(?)",
                (target_book,),
            ).fetchone()
            if book is None:
                raise NotFoundError(f"Book '{book_id}' was not found.")

            active_loan = conn.execute(
                """
                SELECT 1 FROM transactions
                WHERE status = 'issued' AND UPPER(book_id) = UPPER(?)
                  AND (user_id = ? OR LOWER(borrower_id) = LOWER(?))
                """,
                (book["book_id"], user["id"], user.get("student_id") or ""),
            ).fetchone()
            if active_loan:
                raise ConflictError(f"You already have '{book['title']}' currently issued.")

            dup_res = conn.execute(
                """
                SELECT 1 FROM reservations
                WHERE user_id = ? AND UPPER(book_id) = UPPER(?) AND status = 'active'
                """,
                (user["id"], book["book_id"]),
            ).fetchone()
            if dup_res:
                raise ConflictError(f"You already have an active reservation for '{book['title']}'.")

            active_count = conn.execute(
                "SELECT COUNT(*) FROM reservations WHERE user_id = ? AND status = 'active'",
                (user["id"],),
            ).fetchone()[0]
            if active_count >= MAX_ACTIVE_RESERVATIONS_PER_STUDENT:
                raise ConflictError(
                    f"Maximum of {MAX_ACTIVE_RESERVATIONS_PER_STUDENT} active reservations reached."
                )

            res_id = self._generate_res_id(conn)
            conn.execute(
                """
                INSERT INTO reservations (
                    reservation_id, book_id, user_id, status, reserved_at, expires_at, updated_at
                ) VALUES (?, ?, ?, 'active', ?, ?, ?)
                """,
                (res_id, book["book_id"], user["id"], today.isoformat(), expires_at, now),
            )

            record_activity_conn(
                conn,
                actor_user_id=user["id"],
                actor_name=user["full_name"],
                actor_role=user["role"],
                action="RESERVATION_CREATED",
                target_type="reservation",
                target_id=res_id,
                details=f"Reserved {book['book_id']} ('{book['title']}')",
                ip_address=ip_address,
            )

            row = conn.execute(
                """
                SELECT r.*, b.title AS book_title, b.author AS book_author, b.available_copies,
                       u.full_name AS student_name, u.student_id, u.email AS student_email
                FROM reservations r
                JOIN books b ON b.book_id = r.book_id
                JOIN users u ON u.id = r.user_id
                WHERE r.reservation_id = ?
                """,
                (res_id,),
            ).fetchone()
            return dict(row)

    def cancel_reservation(
        self,
        *,
        reservation_id: str,
        actor_user: Dict[str, Any],
        is_admin: bool = False,
        ip_address: str = "",
    ) -> Dict[str, Any]:
        target_id = str(reservation_id or "").strip().upper()
        now = utc_now_iso()
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM reservations WHERE UPPER(reservation_id) = UPPER(?)",
                (target_id,),
            ).fetchone()
            if row is None:
                raise NotFoundError(f"Reservation '{reservation_id}' was not found.")

            if not is_admin and row["user_id"] != actor_user["id"]:
                raise ServiceError("You may only cancel your own reservations.", status_code=403)

            if row["status"] != "active":
                raise ConflictError(f"Reservation '{row['reservation_id']}' is already {row['status']}.")

            conn.execute(
                "UPDATE reservations SET status = 'cancelled', updated_at = ? WHERE reservation_id = ?",
                (now, row["reservation_id"]),
            )
            record_activity_conn(
                conn,
                actor_user_id=actor_user["id"],
                actor_name=actor_user["full_name"],
                actor_role=actor_user["role"],
                action="RESERVATION_CANCELLED",
                target_type="reservation",
                target_id=row["reservation_id"],
                details=f"Cancelled reservation for {row['book_id']}",
                ip_address=ip_address,
            )
            updated = conn.execute(
                """
                SELECT r.*, b.title AS book_title, b.author AS book_author, b.available_copies,
                       u.full_name AS student_name, u.student_id, u.email AS student_email
                FROM reservations r
                JOIN books b ON b.book_id = r.book_id
                JOIN users u ON u.id = r.user_id
                WHERE r.reservation_id = ?
                """,
                (row["reservation_id"],),
            ).fetchone()
            return dict(updated)

    def update_status_admin(
        self,
        *,
        reservation_id: str,
        new_status: str,
        actor_user: Dict[str, Any],
        ip_address: str = "",
    ) -> Dict[str, Any]:
        clean = str(new_status or "").strip().lower()
        if clean not in ("active", "fulfilled", "cancelled", "expired"):
            raise ValidationError("Invalid reservation status.")
        now = utc_now_iso()
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM reservations WHERE UPPER(reservation_id) = UPPER(?)",
                (reservation_id.strip(),),
            ).fetchone()
            if row is None:
                raise NotFoundError(f"Reservation '{reservation_id}' was not found.")

            conn.execute(
                "UPDATE reservations SET status = ?, updated_at = ? WHERE reservation_id = ?",
                (clean, now, row["reservation_id"]),
            )
            record_activity_conn(
                conn,
                actor_user_id=actor_user["id"],
                actor_name=actor_user["full_name"],
                actor_role=actor_user["role"],
                action="RESERVATION_UPDATED",
                target_type="reservation",
                target_id=row["reservation_id"],
                details=f"Updated reservation status to {clean}",
                ip_address=ip_address,
            )
            updated = conn.execute(
                """
                SELECT r.*, b.title AS book_title, b.author AS book_author, b.available_copies,
                       u.full_name AS student_name, u.student_id, u.email AS student_email
                FROM reservations r
                JOIN books b ON b.book_id = r.book_id
                JOIN users u ON u.id = r.user_id
                WHERE r.reservation_id = ?
                """,
                (row["reservation_id"],),
            ).fetchone()
            return dict(updated)

    def list_reservations(
        self,
        *,
        user_id: Optional[int] = None,
        status_filter: Optional[str] = None,
        query: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        clauses = []
        params: list[Any] = []

        if user_id is not None:
            clauses.append("r.user_id = ?")
            params.append(user_id)
        if status_filter and status_filter.lower() != "all":
            clauses.append("LOWER(r.status) = LOWER(?)")
            params.append(status_filter.strip())
        if query and query.strip():
            kw = f"%{query.strip()}%"
            clauses.append(
                "(r.reservation_id LIKE ? OR r.book_id LIKE ? OR b.title LIKE ? OR u.full_name LIKE ? OR COALESCE(u.student_id, '') LIKE ?)"
            )
            params.extend([kw, kw, kw, kw, kw])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.db.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT r.*, b.title AS book_title, b.author AS book_author, b.available_copies,
                       u.full_name AS student_name, u.student_id, u.email AS student_email
                FROM reservations r
                JOIN books b ON b.book_id = r.book_id
                JOIN users u ON u.id = r.user_id
                {where_sql}
                ORDER BY r.reserved_at DESC, r.reservation_id DESC
                """,
                params,
            ).fetchall()
        return [dict(r) for r in rows]
