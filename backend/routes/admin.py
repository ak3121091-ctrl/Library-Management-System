"""Admin-only routes: user/cashier management, reservations, fines, activity logs, migration."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from backend.database import Database, utc_now_iso
from backend.services.activity_service import ActivityService, record_activity_conn
from backend.services.auth_service import AuthService, sanitize_user
from backend.services.exceptions import ConflictError, NotFoundError, ValidationError
from backend.services.fine_service import FineService
from backend.services.reservation_service import ReservationService
from backend.utils.migration import migrate_csv_to_sqlite
from backend.utils.security import get_session_user, require_roles

admin_bp = Blueprint("admin", __name__, url_prefix="/api/admin")


def _db() -> Database:
    return current_app.extensions["db"]


def _ip() -> str:
    return request.headers.get("X-Forwarded-For", request.remote_addr or "127.0.0.1").split(",")[0].strip()


@admin_bp.get("/users")
@require_roles("admin")
def list_users():
    role = request.args.get("role", "all")
    query = request.args.get("q", "").strip()
    clauses = []
    params = []

    if role and role.lower() != "all":
        clauses.append("LOWER(role) = LOWER(?)")
        params.append(role.strip())
    if query:
        kw = f"%{query}%"
        clauses.append("(full_name LIKE ? OR email LIKE ? OR user_code LIKE ? OR COALESCE(student_id, '') LIKE ?)")
        params.extend([kw, kw, kw, kw])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with _db().connection() as conn:
        rows = conn.execute(
            f"SELECT * FROM users {where_sql} ORDER BY id DESC",
            params,
        ).fetchall()
    return jsonify({"users": [sanitize_user(r) for r in rows], "count": len(rows)}), 200


@admin_bp.post("/cashiers")
@require_roles("admin")
def create_cashier():
    payload = request.get_json(silent=True)
    if payload is None or not isinstance(payload, dict):
        return jsonify({"error": "Invalid or missing JSON payload."}), 400

    auth: AuthService = current_app.extensions["auth_service"]
    actor = get_session_user()
    full_name = str(payload.get("full_name", "")).strip()
    email = str(payload.get("email", "")).strip().lower()
    password = str(payload.get("password", ""))

    user, created = auth.create_staff_account(
        full_name=full_name,
        email=email,
        password=password,
        role="cashier",
        must_change_password=True,
        actor_user=actor,
        ip_address=_ip(),
    )
    if not created:
        raise ConflictError(
            f"An account with email '{email}' already exists.",
            errors={"email": "Duplicate email address."},
        )
    return jsonify({"message": "Cashier account created successfully.", "user": user}), 201


@admin_bp.patch("/users/<int:user_id>/status")
@require_roles("admin")
def toggle_user_status(user_id: int):
    payload = request.get_json(silent=True)
    if payload is None or not isinstance(payload, dict) or "is_active" not in payload:
        raise ValidationError("is_active boolean is required.")

    actor = get_session_user()
    if actor["id"] == user_id:
        raise ConflictError("You cannot deactivate your own active administrator account.")

    is_active = 1 if bool(payload["is_active"]) else 0
    now = utc_now_iso()
    with _db().connection() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            raise NotFoundError("User account not found.")
        conn.execute(
            "UPDATE users SET is_active = ?, updated_at = ? WHERE id = ?",
            (is_active, now, user_id),
        )
        updated = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        record_activity_conn(
            conn,
            actor_user_id=actor["id"],
            actor_name=actor["full_name"],
            actor_role=actor["role"],
            action="USER_STATUS_UPDATED",
            target_type="user",
            target_id=updated["user_code"],
            details=f"Set active={bool(is_active)} for {updated['email']}",
            ip_address=_ip(),
        )
    return jsonify({"message": "User status updated.", "user": sanitize_user(updated)}), 200


@admin_bp.get("/reservations")
@require_roles("admin")
def list_reservations():
    status = request.args.get("status")
    query = request.args.get("q")
    service: ReservationService = current_app.extensions["reservation_service"]
    items = service.list_reservations(status_filter=status, query=query)
    return jsonify({"reservations": items, "count": len(items)}), 200


@admin_bp.patch("/reservations/<reservation_id>")
@require_roles("admin")
def update_reservation(reservation_id: str):
    payload = request.get_json(silent=True)
    if payload is None or not isinstance(payload, dict):
        return jsonify({"error": "Invalid or missing JSON payload."}), 400
    service: ReservationService = current_app.extensions["reservation_service"]
    updated = service.update_status_admin(
        reservation_id=reservation_id,
        new_status=str(payload.get("status", "")),
        actor_user=get_session_user(),
        ip_address=_ip(),
    )
    return jsonify({"message": "Reservation updated.", "reservation": updated}), 200


@admin_bp.get("/fines")
@require_roles("admin")
def list_fines():
    status = request.args.get("status")
    query = request.args.get("q")
    service: FineService = current_app.extensions["fine_service"]
    data = service.list_fines(status_filter=status, query=query)
    return jsonify(data), 200


@admin_bp.post("/fines/<fine_id>/pay")
@require_roles("admin")
def pay_fine(fine_id: str):
    payload = request.get_json(silent=True)
    if payload is None or not isinstance(payload, dict):
        return jsonify({"error": "Invalid or missing JSON payload."}), 400
    service: FineService = current_app.extensions["fine_service"]
    result = service.record_payment(
        fine_id=fine_id,
        payload=payload,
        actor_user=get_session_user(),
        ip_address=_ip(),
    )
    return jsonify({"message": "Fine payment recorded.", **result}), 200


@admin_bp.get("/activity-logs")
@require_roles("admin")
def list_activity_logs():
    role = request.args.get("role")
    action = request.args.get("action")
    query = request.args.get("q")
    try:
        page = int(request.args.get("page", "1"))
    except ValueError:
        page = 1
    try:
        per_page = int(request.args.get("per_page", "25"))
    except ValueError:
        per_page = 25

    service: ActivityService = current_app.extensions["activity_service"]
    data = service.list_logs(actor_role=role, action=action, query=query, page=page, per_page=per_page)
    return jsonify(data), 200


@admin_bp.post("/migrate-csv")
@require_roles("admin")
def trigger_csv_migration():
    db = _db()
    report = migrate_csv_to_sqlite(db.data_dir, db)
    actor = get_session_user()
    current_app.extensions["activity_service"].log(
        actor_user_id=actor["id"],
        actor_name=actor["full_name"],
        actor_role=actor["role"],
        action="CSV_MIGRATED",
        target_type="database",
        target_id="libracore.db",
        details=f"Migrated {report['books_migrated']} books, {report['transactions_migrated']} transactions",
        ip_address=_ip(),
    )
    return jsonify({"message": "CSV migration completed.", "report": report}), 200
