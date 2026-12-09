"""Analytics, role-based dashboards, inventory, and report export service (SQLite)."""

from __future__ import annotations

import csv
import io
from datetime import date, timedelta
from typing import Any, Dict, List, Tuple

from backend.database import Database
from backend.services.exceptions import ValidationError
from backend.services.fine_service import FineService
from backend.services.reading_service import ReadingService
from backend.services.reservation_service import ReservationService
from backend.services.transaction_service import TransactionService


class AnalyticsService:
    """Computes real-time Admin, Cashier, and Student metrics, inventory, and CSV/JSON exports."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def get_most_issued_books(self, limit: int = 5) -> Dict[str, Any]:
        with self.db.connection() as conn:
            tx_rows = conn.execute(
                """
                SELECT UPPER(t.book_id) AS bid,
                       COUNT(*) AS issue_count,
                       SUM(CASE WHEN t.status = 'issued' AND COALESCE(t.is_lost, 0) = 0 THEN 1 ELSE 0 END) AS currently_issued,
                       MAX(t.book_title_snapshot) AS snap_title,
                       MAX(t.book_author_snapshot) AS snap_author,
                       b.book_id, b.title, b.author, b.category, b.isbn,
                       b.total_copies, b.available_copies
                FROM transactions t
                LEFT JOIN books b ON b.book_id = t.book_fk
                GROUP BY UPPER(t.book_id)
                ORDER BY issue_count DESC, LOWER(COALESCE(b.title, snap_title)) ASC
                """
            ).fetchall()

        ranked: List[Dict[str, Any]] = []
        category_counts: Dict[str, int] = {}

        for r in tx_rows:
            title = r["title"] or r["snap_title"] or "Removed Book"
            author = r["author"] or r["snap_author"] or "Unknown"
            category = r["category"] or "Archived"
            count = int(r["issue_count"])
            ranked.append(
                {
                    "book_id": r["book_id"] or r["bid"],
                    "title": title,
                    "author": author,
                    "category": category,
                    "isbn": r["isbn"] or "",
                    "issue_count": count,
                    "currently_issued": int(r["currently_issued"] or 0),
                    "total_copies": int(r["total_copies"] or 0),
                    "available_copies": int(r["available_copies"] or 0),
                }
            )
            category_counts[category] = category_counts.get(category, 0) + count

        top_books = ranked[: max(1, limit)]
        categories = [
            {"category": cat, "issue_count": count}
            for cat, count in sorted(category_counts.items(), key=lambda pair: (-pair[1], pair[0]))
        ]
        total_tx = sum(item["issue_count"] for item in ranked)

        return {
            "top_books": top_books,
            "total_transactions": total_tx,
            "category_breakdown": categories,
        }

    def get_dashboard_stats(self) -> Dict[str, Any]:
        tx_service = TransactionService(self.db)
        fine_service = FineService(self.db)

        all_tx = tx_service.list_transactions()
        today_str = date.today().isoformat()
        with self.db.connection() as conn:
            book_stats = conn.execute(
                """
                SELECT COUNT(*) AS total_books,
                       COALESCE(SUM(total_copies), 0) AS total_copies,
                       COALESCE(SUM(available_copies), 0) AS available_copies,
                       SUM(CASE WHEN available_copies = 0 THEN 1 ELSE 0 END) AS out_of_stock_books
                FROM books
                """
            ).fetchone()
            total_students = conn.execute(
                "SELECT COUNT(*) FROM users WHERE role = 'student' AND is_active = 1"
            ).fetchone()[0]
            total_cashiers = conn.execute(
                "SELECT COUNT(*) FROM users WHERE role = 'cashier' AND is_active = 1"
            ).fetchone()[0]
            total_reservations = conn.execute("SELECT COUNT(*) FROM reservations").fetchone()[0]
            active_reservations = conn.execute(
                "SELECT COUNT(*) FROM reservations WHERE status = 'active'"
            ).fetchone()[0]
            digital_books_count = conn.execute("SELECT COUNT(*) FROM digital_books").fetchone()[0]
            active_readers_count = conn.execute(
                "SELECT COUNT(DISTINCT user_id) FROM reading_progress"
            ).fetchone()[0]
            sessions_today_count = conn.execute(
                "SELECT COUNT(*) FROM reading_sessions WHERE session_date = ?",
                (today_str,),
            ).fetchone()[0]
            completed_reads_count = conn.execute(
                "SELECT COUNT(*) FROM reading_progress WHERE progress_pct >= 100"
            ).fetchone()[0]
            quiz_attempts_count = conn.execute("SELECT COUNT(*) FROM reading_quiz_attempts").fetchone()[0]

        issued_books = sum(1 for tx in all_tx if tx["status"] == "issued" and not tx.get("is_lost"))
        lost_books = sum(1 for tx in all_tx if tx.get("is_lost"))
        overdue_books = sum(1 for tx in all_tx if tx["is_overdue"])
        most_issued = self.get_most_issued_books(limit=5)["top_books"]
        fine_summary = fine_service.list_fines()["summary"]

        return {
            "total_books": int(book_stats["total_books"] or 0),
            "total_copies": int(book_stats["total_copies"] or 0),
            "available_copies": int(book_stats["available_copies"] or 0),
            "issued_books": issued_books,
            "lost_books": lost_books,
            "overdue_books": overdue_books,
            "out_of_stock_books": int(book_stats["out_of_stock_books"] or 0),
            "total_students": int(total_students),
            "total_cashiers": int(total_cashiers),
            "total_reservations": int(total_reservations),
            "active_reservations": int(active_reservations),
            "reading_activity": {
                "digital_books_count": int(digital_books_count),
                "active_readers_count": int(active_readers_count),
                "sessions_today_count": int(sessions_today_count),
                "completed_reads_count": int(completed_reads_count),
                "quiz_attempts_count": int(quiz_attempts_count),
            },
            "fine_summary": fine_summary,
            "recent_transactions": all_tx[:8],
            "most_issued_books": most_issued,
        }

    def get_cashier_dashboard(self, cashier_user: Dict[str, Any]) -> Dict[str, Any]:
        tx_service = TransactionService(self.db)
        all_tx = tx_service.list_transactions()
        daily_tx = tx_service.list_transactions(scope="daily")

        with self.db.connection() as conn:
            book_stats = conn.execute(
                """
                SELECT COUNT(*) AS total_books,
                       COALESCE(SUM(total_copies), 0) AS total_copies,
                       COALESCE(SUM(available_copies), 0) AS available_copies
                FROM books
                """
            ).fetchone()
            my_actions_count = conn.execute(
                "SELECT COUNT(*) FROM activity_logs WHERE actor_user_id = ?",
                (cashier_user["id"],),
            ).fetchone()[0]

        issued_books = sum(1 for tx in all_tx if tx["status"] == "issued" and not tx.get("is_lost"))
        lost_books = sum(1 for tx in all_tx if tx.get("is_lost"))
        overdue_books = sum(1 for tx in all_tx if tx["is_overdue"])

        return {
            "total_books": int(book_stats["total_books"] or 0),
            "total_copies": int(book_stats["total_copies"] or 0),
            "available_copies": int(book_stats["available_copies"] or 0),
            "issued_books": issued_books,
            "lost_books": lost_books,
            "overdue_books": overdue_books,
            "daily_transactions_count": len(daily_tx),
            "my_actions_count": int(my_actions_count),
            "recent_transactions": all_tx[:8],
            "daily_transactions": daily_tx[:10],
        }

    def get_student_dashboard(self, student_user: Dict[str, Any]) -> Dict[str, Any]:
        tx_service = TransactionService(self.db)
        res_service = ReservationService(self.db)
        fine_service = FineService(self.db)
        reading_service = ReadingService(self.db)

        my_loans = tx_service.list_transactions(
            user_id=student_user["id"],
            student_id=student_user.get("student_id"),
        )
        active_loans = [tx for tx in my_loans if tx["status"] == "issued" and not tx.get("is_lost", False)]
        overdue_loans = [tx for tx in active_loans if tx["is_overdue"]]
        my_reservations = res_service.list_reservations(user_id=student_user["id"])
        active_reservations = [r for r in my_reservations if r["status"] == "active"]
        fines_data = fine_service.list_fines(
            user_id=student_user["id"],
            student_id=student_user.get("student_id"),
        )
        reading_data = reading_service.list_student_books(student_user)
        digital_ready = [b for b in reading_data["books"] if b.get("has_digital")]

        with self.db.connection() as conn:
            total_books = conn.execute("SELECT COUNT(*) FROM books").fetchone()[0]
            available_titles = conn.execute(
                "SELECT COUNT(*) FROM books WHERE available_copies > 0"
            ).fetchone()[0]

        return {
            "student": student_user,
            "total_catalog_books": int(total_books),
            "available_titles": int(available_titles),
            "my_issued_count": len(active_loans),
            "my_overdue_count": len(overdue_loans),
            "my_active_reservations_count": len(active_reservations),
            "my_history_count": len(my_loans),
            "my_unpaid_fines_total": fines_data["summary"]["total_outstanding"],
            "my_active_loans": active_loans,
            "my_overdue_loans": overdue_loans,
            "my_reservations": my_reservations[:5],
            "my_fines_summary": fines_data["summary"],
            "reading_streak": reading_data["reading_streak"],
            "reading_days": reading_data["reading_days"],
            "digital_ready_count": len(digital_ready),
        }

    def get_notifications(self, user: Dict[str, Any]) -> List[Dict[str, Any]]:
        role = str(user.get("role", "")).lower()
        notifications: List[Dict[str, Any]] = []
        tx_service = TransactionService(self.db)

        if role in ("admin", "cashier"):
            overdue = tx_service.list_transactions(status_filter="overdue")
            lost = tx_service.list_transactions(status_filter="lost")
            if overdue:
                notifications.append({
                    "id": "staff-overdue",
                    "severity": "danger",
                    "title": f"{len(overdue)} overdue loan{'s' if len(overdue) != 1 else ''}",
                    "message": "Follow up on past-due returns.",
                    "view": "transactions" if role == "admin" else "cashier-overdue",
                })
            if lost:
                notifications.append({
                    "id": "staff-lost",
                    "severity": "warning",
                    "title": f"{len(lost)} lost book case{'s' if len(lost) != 1 else ''} open",
                    "message": "Review lost books or mark recovered copies as found.",
                    "view": "lost-books",
                })
            with self.db.connection() as conn:
                active_res = conn.execute("SELECT COUNT(*) FROM reservations WHERE status='active'").fetchone()[0]
                out_stock = conn.execute("SELECT COUNT(*) FROM books WHERE available_copies = 0").fetchone()[0]
            if active_res and role == "admin":
                notifications.append({
                    "id": "admin-res",
                    "severity": "info",
                    "title": f"{active_res} active reservation{'s' if active_res != 1 else ''}",
                    "message": "Student holds awaiting issue or moderation.",
                    "view": "admin-reservations",
                })
            if out_stock:
                notifications.append({
                    "id": "staff-out-stock",
                    "severity": "info",
                    "title": f"{out_stock} title{'s' if out_stock != 1 else ''} out of stock",
                    "message": "All physical copies are currently checked out.",
                    "view": "inventory",
                })
            return notifications

        if role == "student":
            loans = tx_service.list_transactions(user_id=user["id"], student_id=user.get("student_id"))
            active = [t for t in loans if t["status"] == "issued" and not t.get("is_lost")]
            overdue = [t for t in active if t["is_overdue"]]
            soon_cutoff = (date.today() + timedelta(days=3)).isoformat()
            due_soon = [t for t in active if not t["is_overdue"] and t["due_date"] <= soon_cutoff]
            if overdue:
                notifications.append({
                    "id": "stu-overdue",
                    "severity": "danger",
                    "title": f"{len(overdue)} overdue book{'s' if len(overdue) != 1 else ''}",
                    "message": "Return overdue copies promptly to minimize fines.",
                    "view": "student-loans",
                })
            if due_soon:
                notifications.append({
                    "id": "stu-due-soon",
                    "severity": "warning",
                    "title": f"{len(due_soon)} book{'s' if len(due_soon) != 1 else ''} due within 3 days",
                    "message": f"Next due on {min(t['due_date'] for t in due_soon)}.",
                    "view": "student-loans",
                })
            fines = FineService(self.db).list_fines(user_id=user["id"], student_id=user.get("student_id"))
            outstanding = float(fines["summary"]["total_outstanding"] or 0)
            if outstanding > 0:
                notifications.append({
                    "id": "stu-fines",
                    "severity": "warning",
                    "title": f"${outstanding:.2f} unpaid fine balance",
                    "message": "Visit the library desk to settle outstanding fines.",
                    "view": "student-fines",
                })
            reading_books = ReadingService(self.db).list_student_books(user)["books"]
            digital_ready = [b for b in reading_books if b.get("has_digital")]
            if digital_ready:
                notifications.append({
                    "id": "stu-digital",
                    "severity": "success",
                    "title": f"{len(digital_ready)} digital edition{'s' if len(digital_ready) != 1 else ''} ready to read",
                    "message": "Open My Reading to continue on any device.",
                    "view": "student-reading",
                })
        return notifications

    def get_inventory(self, low_stock_threshold: int = 2) -> Dict[str, Any]:
        with self.db.connection() as conn:
            books = conn.execute("SELECT * FROM books ORDER BY book_id ASC").fetchall()
            active_rows = conn.execute(
                "SELECT UPPER(book_id) AS bid, COUNT(*) AS cnt FROM transactions WHERE status = 'issued' AND is_lost = 0 GROUP BY UPPER(book_id)"
            ).fetchall()

        active_counts = {r["bid"]: int(r["cnt"]) for r in active_rows}
        items: List[Dict[str, Any]] = []
        out_of_stock_count = 0
        low_stock_count = 0

        for b in books:
            issued_copies = active_counts.get(b["book_id"].upper(), 0)
            total_copies = int(b["total_copies"])
            available_copies = max(0, total_copies - issued_copies)

            if available_copies == 0:
                stock_status = "out_of_stock"
                out_of_stock_count += 1
            elif available_copies <= low_stock_threshold:
                stock_status = "low_stock"
                low_stock_count += 1
            else:
                stock_status = "available"

            utilization_pct = round((issued_copies / total_copies) * 100, 1) if total_copies > 0 else 0.0
            items.append(
                {
                    "book_id": b["book_id"],
                    "title": b["title"],
                    "author": b["author"],
                    "isbn": b["isbn"],
                    "category": b["category"],
                    "publisher": b["publisher"],
                    "publication_year": b["publication_year"],
                    "total_copies": total_copies,
                    "issued_copies": issued_copies,
                    "available_copies": available_copies,
                    "stock_status": stock_status,
                    "utilization_pct": utilization_pct,
                }
            )

        total_copies = sum(item["total_copies"] for item in items)
        available_copies = sum(item["available_copies"] for item in items)
        issued_copies = sum(item["issued_copies"] for item in items)

        return {
            "summary": {
                "total_books": len(items),
                "total_copies": total_copies,
                "available_copies": available_copies,
                "issued_copies": issued_copies,
                "out_of_stock_count": out_of_stock_count,
                "low_stock_count": low_stock_count,
            },
            "items": items,
        }

    def export_report(self, report_type: str = "books") -> Tuple[str, str, List[Dict[str, Any]]]:
        kind = (report_type or "books").strip().lower()
        today_str = date.today().isoformat()

        if kind == "books":
            with self.db.connection() as conn:
                rows = [dict(r) for r in conn.execute("SELECT * FROM books ORDER BY book_id ASC").fetchall()]
            headers = [
                "book_id", "title", "author", "isbn", "category",
                "publisher", "publication_year", "total_copies", "available_copies",
            ]
            filename = f"library_books_{today_str}.csv"
        elif kind == "inventory":
            rows = self.get_inventory()["items"]
            headers = [
                "book_id", "title", "author", "category", "total_copies",
                "issued_copies", "available_copies", "stock_status", "utilization_pct",
            ]
            filename = f"library_inventory_{today_str}.csv"
        elif kind == "transactions":
            rows = TransactionService(self.db).list_transactions()
            headers = [
                "issue_id", "book_id", "book_title", "borrower_id", "borrower_name",
                "issue_date", "due_date", "return_date", "status", "effective_status", "overdue_days",
            ]
            filename = f"library_transactions_{today_str}.csv"
        elif kind == "overdue":
            rows = TransactionService(self.db).list_transactions(status_filter="overdue")
            headers = [
                "issue_id", "book_id", "book_title", "borrower_id", "borrower_name",
                "issue_date", "due_date", "overdue_days",
            ]
            filename = f"library_overdue_{today_str}.csv"
        elif kind == "most_issued":
            rows = self.get_most_issued_books(limit=50)["top_books"]
            headers = [
                "book_id", "title", "author", "category", "issue_count",
                "currently_issued", "total_copies", "available_copies",
            ]
            filename = f"library_most_issued_{today_str}.csv"
        elif kind == "fines":
            rows = FineService(self.db).list_fines()["fines"]
            headers = [
                "fine_id", "issue_id", "borrower_id", "borrower_name",
                "overdue_days", "amount", "paid_amount", "remaining_amount", "status",
            ]
            filename = f"library_fines_{today_str}.csv"
        elif kind == "reservations":
            rows = ReservationService(self.db).list_reservations()
            headers = [
                "reservation_id", "book_id", "book_title", "student_name",
                "student_id", "status", "reserved_at", "expires_at",
            ]
            filename = f"library_reservations_{today_str}.csv"
        else:
            raise ValidationError(
                "Invalid report type. Allowed: books, inventory, transactions, overdue, most_issued, fines, reservations."
            )

        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=headers, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({col: row.get(col, "") for col in headers})

        return filename, buffer.getvalue(), rows
