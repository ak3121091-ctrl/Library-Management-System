"""Cashier portal API routes: dashboard, student search for circulation, personal activity."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from backend.database import Database
from backend.services.activity_service import ActivityService
from backend.services.analytics_service import AnalyticsService
from backend.utils.security import get_session_user, require_roles

cashier_bp = Blueprint("cashier", __name__, url_prefix="/api/cashier")


def _db() -> Database:
    return current_app.extensions["db"]


@cashier_bp.get("/dashboard")
@require_roles("admin", "cashier")
def cashier_dashboard():
    analytics: AnalyticsService = current_app.extensions["analytics_service"]
    data = analytics.get_cashier_dashboard(get_session_user())
    return jsonify(data), 200


@cashier_bp.get("/students")
@require_roles("admin", "cashier")
def search_students():
    query = request.args.get("q", "").strip()
    clauses = ["role = 'student'", "is_active = 1"]
    params = []

    if query:
        kw = f"%{query}%"
        clauses.append("(full_name LIKE ? OR email LIKE ? OR COALESCE(student_id, '') LIKE ? OR user_code LIKE ?)")
        params.extend([kw, kw, kw, kw])

    where_sql = f"WHERE {' AND '.join(clauses)}"
    with _db().connection() as conn:
        rows = conn.execute(
            f"""
            SELECT u.id, u.user_code, u.full_name, u.email, u.student_id,
                   (SELECT COUNT(*) FROM transactions t
                    WHERE t.status = 'issued' AND t.is_lost = 0
                      AND (t.user_id = u.id OR LOWER(t.borrower_id) = LOWER(COALESCE(u.student_id, '')))) AS active_loans_count,
                   (SELECT COALESCE(SUM(f.amount - f.paid_amount), 0) FROM fines f
                    WHERE f.status IN ('unpaid', 'partial')
                      AND (f.user_id = u.id OR LOWER(f.borrower_id) = LOWER(COALESCE(u.student_id, '')))) AS unpaid_fines_total
            FROM users u
            {where_sql}
            ORDER BY u.full_name ASC
            LIMIT 50
            """,
            params,
        ).fetchall()

    students = [
        {
            "id": r["id"],
            "user_code": r["user_code"],
            "full_name": r["full_name"],
            "email": r["email"],
            "student_id": r["student_id"],
            "active_loans_count": int(r["active_loans_count"] or 0),
            "unpaid_fines_total": round(float(r["unpaid_fines_total"] or 0), 2),
        }
        for r in rows
    ]
    return jsonify({"students": students, "count": len(students)}), 200


@cashier_bp.get("/activity")
@require_roles("admin", "cashier")
def personal_activity():
    user = get_session_user()
    query = request.args.get("q")
    try:
        page = int(request.args.get("page", "1"))
    except ValueError:
        page = 1
    service: ActivityService = current_app.extensions["activity_service"]
    data = service.list_logs(actor_user_id=user["id"], query=query, page=page, per_page=25)
    return jsonify(data), 200
