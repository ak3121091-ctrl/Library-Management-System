"""Student portal API routes: personal dashboard, loans, reservations, fines, and profile."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from backend.database import Database, utc_now_iso
from backend.services.activity_service import record_activity_conn
from backend.services.analytics_service import AnalyticsService
from backend.services.auth_service import sanitize_user
from backend.services.exceptions import ValidationError
from backend.services.fine_service import FineService
from backend.services.reservation_service import ReservationService
from backend.services.transaction_service import TransactionService
from backend.utils.security import get_session_user, require_roles

student_bp = Blueprint("student", __name__, url_prefix="/api/student")


def _db() -> Database:
    return current_app.extensions["db"]


def _ip() -> str:
    return request.headers.get("X-Forwarded-For", request.remote_addr or "127.0.0.1").split(",")[0].strip()


@student_bp.get("/dashboard")
@require_roles("student")
def student_dashboard():
    analytics: AnalyticsService = current_app.extensions["analytics_service"]
    data = analytics.get_student_dashboard(get_session_user())
    return jsonify(data), 200


@student_bp.get("/loans")
@require_roles("student")
def my_loans():
    user = get_session_user()
    status = request.args.get("status", "all")
    tx_service: TransactionService = current_app.extensions["transaction_service"]
    loans = tx_service.list_transactions(
        status_filter=status,
        user_id=user["id"],
        student_id=user.get("student_id"),
    )
    return jsonify({"loans": loans, "count": len(loans)}), 200


@student_bp.get("/reservations")
@require_roles("student")
def my_reservations():
    user = get_session_user()
    status = request.args.get("status", "all")
    service: ReservationService = current_app.extensions["reservation_service"]
    items = service.list_reservations(user_id=user["id"], status_filter=status)
    return jsonify({"reservations": items, "count": len(items)}), 200


@student_bp.post("/reservations")
@require_roles("student")
def place_reservation():
    payload = request.get_json(silent=True)
    if payload is None or not isinstance(payload, dict):
        return jsonify({"error": "Invalid or missing JSON payload."}), 400
    service: ReservationService = current_app.extensions["reservation_service"]
    res = service.create_reservation(
        user=get_session_user(),
        book_id=str(payload.get("book_id", "")),
        ip_address=_ip(),
    )
    return jsonify({"message": "Book reserved successfully.", "reservation": res}), 201


@student_bp.post("/reservations/<reservation_id>/cancel")
@require_roles("student")
def cancel_my_reservation(reservation_id: str):
    service: ReservationService = current_app.extensions["reservation_service"]
    updated = service.cancel_reservation(
        reservation_id=reservation_id,
        actor_user=get_session_user(),
        is_admin=False,
        ip_address=_ip(),
    )
    return jsonify({"message": "Reservation cancelled.", "reservation": updated}), 200


@student_bp.get("/fines")
@require_roles("student")
def my_fines():
    user = get_session_user()
    service: FineService = current_app.extensions["fine_service"]
    data = service.list_fines(user_id=user["id"], student_id=user.get("student_id"))
    return jsonify(data), 200


@student_bp.get("/profile")
@require_roles("student")
def get_profile():
    return jsonify({"profile": get_session_user()}), 200


@student_bp.put("/profile")
@require_roles("student")
def update_profile():
    payload = request.get_json(silent=True)
    if payload is None or not isinstance(payload, dict):
        return jsonify({"error": "Invalid or missing JSON payload."}), 400

    full_name = str(payload.get("full_name", "")).strip()
    if len(full_name) < 2 or len(full_name) > 120:
        raise ValidationError(
            "Full name must be between 2 and 120 characters.",
            errors={"full_name": "Full name must be between 2 and 120 characters."},
        )

    user = get_session_user()
    now = utc_now_iso()
    with _db().connection() as conn:
        conn.execute(
            "UPDATE users SET full_name = ?, updated_at = ? WHERE id = ?",
            (full_name, now, user["id"]),
        )
        updated = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
        record_activity_conn(
            conn,
            actor_user_id=user["id"],
            actor_name=full_name,
            actor_role="student",
            action="PROFILE_UPDATED",
            target_type="user",
            target_id=user["user_code"],
            details="Updated student display name",
            ip_address=_ip(),
        )
    return jsonify({"message": "Profile updated successfully.", "profile": sanitize_user(updated)}), 200
