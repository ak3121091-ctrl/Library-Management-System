"""Fine management and administrative payment recording service."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from backend.database import Database, utc_now_iso
from backend.services.activity_service import record_activity_conn
from backend.services.exceptions import ConflictError, NotFoundError, ValidationError

PAY_ID_PATTERN = re.compile(r"^PAY-(\d+)$", re.IGNORECASE)


class FineService:
    """Manages overdue fines and payment records."""

    def __init__(self, db: Database) -> None:
        self.db = db

    @staticmethod
    def _generate_payment_id(conn: Any) -> str:
        rows = conn.execute("SELECT payment_id FROM fine_payments").fetchall()
        max_num = 0
        for r in rows:
            match = PAY_ID_PATTERN.match(r["payment_id"])
            if match:
                max_num = max(max_num, int(match.group(1)))
        return f"PAY-{max_num + 1:04d}"

    def list_fines(
        self,
        *,
        user_id: Optional[int] = None,
        student_id: Optional[str] = None,
        status_filter: Optional[str] = None,
        query: Optional[str] = None,
    ) -> Dict[str, Any]:
        clauses = []
        params: list[Any] = []

        if user_id is not None:
            if student_id:
                clauses.append("(f.user_id = ? OR LOWER(f.borrower_id) = LOWER(?))")
                params.extend([user_id, student_id])
            else:
                clauses.append("f.user_id = ?")
                params.append(user_id)

        if status_filter and status_filter.lower() != "all":
            clauses.append("LOWER(f.status) = LOWER(?)")
            params.append(status_filter.strip())

        if query and query.strip():
            kw = f"%{query.strip()}%"
            clauses.append(
                "(f.fine_id LIKE ? OR f.issue_id LIKE ? OR f.borrower_id LIKE ? OR f.borrower_name LIKE ?)"
            )
            params.extend([kw, kw, kw, kw])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.db.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT f.*, t.book_id, COALESCE(b.title, t.book_title_snapshot) AS book_title,
                       t.due_date, t.return_date
                FROM fines f
                JOIN transactions t ON t.issue_id = f.issue_id
                LEFT JOIN books b ON b.book_id = t.book_fk
                {where_sql}
                ORDER BY f.created_at DESC, f.fine_id DESC
                """,
                params,
            ).fetchall()

            payments_rows = conn.execute(
                "SELECT * FROM fine_payments ORDER BY paid_at DESC, payment_id DESC"
            ).fetchall()

        payments_by_fine: Dict[str, List[Dict[str, Any]]] = {}
        for p in payments_rows:
            payments_by_fine.setdefault(p["fine_id"], []).append(dict(p))

        fines = []
        total_assessed = 0.0
        total_collected = 0.0
        total_outstanding = 0.0
        unpaid_count = 0

        for r in rows:
            item = dict(r)
            remaining = max(0.0, round(float(item["amount"]) - float(item["paid_amount"]), 2))
            if item["status"] == "waived":
                remaining = 0.0
            item["remaining_amount"] = remaining
            item["payments"] = payments_by_fine.get(item["fine_id"], [])
            fines.append(item)

            total_assessed += float(item["amount"])
            total_collected += float(item["paid_amount"])
            total_outstanding += remaining
            if item["status"] in ("unpaid", "partial"):
                unpaid_count += 1

        return {
            "fines": fines,
            "summary": {
                "total_fines": len(fines),
                "unpaid_count": unpaid_count,
                "total_assessed": round(total_assessed, 2),
                "total_collected": round(total_collected, 2),
                "total_outstanding": round(total_outstanding, 2),
            },
        }

    def record_payment(
        self,
        *,
        fine_id: str,
        payload: Dict[str, Any],
        actor_user: Dict[str, Any],
        ip_address: str = "",
    ) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValidationError("Request body must be a valid JSON object.")

        method = str(payload.get("payment_method", "cash")).strip().lower()
        if method not in ("cash", "card", "upi", "waiver", "other"):
            raise ValidationError("Invalid payment method.")
        note = str(payload.get("reference_note", "")).strip()[:200]

        now = utc_now_iso()
        with self.db.connection() as conn:
            fine = conn.execute(
                "SELECT * FROM fines WHERE UPPER(fine_id) = UPPER(?)",
                (fine_id.strip(),),
            ).fetchone()
            if fine is None:
                raise NotFoundError(f"Fine '{fine_id}' was not found.")

            if fine["status"] in ("paid", "waived"):
                raise ConflictError(f"Fine '{fine['fine_id']}' is already {fine['status']}.")

            remaining = round(float(fine["amount"]) - float(fine["paid_amount"]), 2)
            if method == "waiver":
                pay_amount = remaining
                new_status = "waived"
                new_paid = float(fine["paid_amount"])
            else:
                try:
                    pay_amount = round(float(payload.get("amount", 0)), 2)
                except (TypeError, ValueError) as exc:
                    raise ValidationError("Payment amount must be a valid number.") from exc
                if pay_amount <= 0:
                    raise ValidationError("Payment amount must be greater than zero.")
                if pay_amount > remaining + 0.001:
                    raise ValidationError(f"Payment exceeds remaining fine balance ({remaining:.2f}).")

                new_paid = round(float(fine["paid_amount"]) + pay_amount, 2)
                new_status = "paid" if new_paid + 0.001 >= float(fine["amount"]) else "partial"

            payment_id = self._generate_payment_id(conn)
            conn.execute(
                """
                INSERT INTO fine_payments (
                    payment_id, fine_id, amount, payment_method, reference_note,
                    recorded_by_user_id, paid_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (payment_id, fine["fine_id"], pay_amount, method, note, actor_user["id"], now),
            )
            conn.execute(
                "UPDATE fines SET paid_amount = ?, status = ?, updated_at = ? WHERE fine_id = ?",
                (new_paid, new_status, now, fine["fine_id"]),
            )
            record_activity_conn(
                conn,
                actor_user_id=actor_user["id"],
                actor_name=actor_user["full_name"],
                actor_role=actor_user["role"],
                action="FINE_WAIVED" if method == "waiver" else "FINE_PAYMENT_RECORDED",
                target_type="fine",
                target_id=fine["fine_id"],
                details=f"{method.upper()} {pay_amount:.2f} on {fine['fine_id']} (status: {new_status})",
                ip_address=ip_address,
            )

            updated = conn.execute("SELECT * FROM fines WHERE fine_id = ?", (fine["fine_id"],)).fetchone()
            return {
                "fine": dict(updated),
                "payment": {
                    "payment_id": payment_id,
                    "fine_id": fine["fine_id"],
                    "amount": pay_amount,
                    "payment_method": method,
                    "reference_note": note,
                    "paid_at": now,
                },
            }
