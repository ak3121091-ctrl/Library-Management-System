"""Authentication, registration, password change, and password reset API routes."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from backend.services.activity_service import ActivityService
from backend.services.auth_service import AuthService
from backend.utils.security import (
    clear_authenticated_session,
    ensure_csrf_token,
    get_session_user,
    require_auth,
    start_authenticated_session,
)

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")

ROLE_PORTAL_REDIRECT = {
    "admin": "/app#admin-dashboard",
    "cashier": "/app#cashier-dashboard",
    "student": "/app#student-dashboard",
}


def _auth() -> AuthService:
    return current_app.extensions["auth_service"]


def _activity() -> ActivityService:
    return current_app.extensions["activity_service"]


def _client_ip() -> str:
    return request.headers.get("X-Forwarded-For", request.remote_addr or "127.0.0.1").split(",")[0].strip()


@auth_bp.get("/csrf")
def get_csrf():
    token = ensure_csrf_token()
    return jsonify({"csrf_token": token}), 200


@auth_bp.get("/me")
def get_me():
    user = get_session_user()
    if user is None:
        return jsonify({"authenticated": False, "csrf_token": ensure_csrf_token()}), 200
    return jsonify(
        {
            "authenticated": True,
            "user": user,
            "csrf_token": ensure_csrf_token(),
            "redirect_to": "/app#change-password" if user["must_change_password"] else ROLE_PORTAL_REDIRECT[user["role"]],
        }
    ), 200


@auth_bp.post("/login")
def login():
    payload = request.get_json(silent=True)
    if payload is None or not isinstance(payload, dict):
        return jsonify({"error": "Invalid or missing JSON payload."}), 400

    identifier = payload.get("identifier") or payload.get("email") or payload.get("username") or ""
    password = payload.get("password") or ""
    remember_me = bool(payload.get("remember_me", False))

    user = _auth().authenticate(identifier, password, ip_address=_client_ip())
    csrf_token = start_authenticated_session(user, remember_me=remember_me)
    redirect_to = "/app#change-password" if user["must_change_password"] else ROLE_PORTAL_REDIRECT[user["role"]]

    return jsonify(
        {
            "message": "Signed in successfully.",
            "user": user,
            "csrf_token": csrf_token,
            "redirect_to": redirect_to,
        }
    ), 200


@auth_bp.post("/register")
def register():
    payload = request.get_json(silent=True)
    if payload is None or not isinstance(payload, dict):
        return jsonify({"error": "Invalid or missing JSON payload."}), 400

    user = _auth().register_student(payload, ip_address=_client_ip())
    csrf_token = start_authenticated_session(user, remember_me=False)
    return jsonify(
        {
            "message": "Student account created successfully.",
            "user": user,
            "csrf_token": csrf_token,
            "redirect_to": ROLE_PORTAL_REDIRECT["student"],
        }
    ), 201


@auth_bp.post("/logout")
@require_auth(allow_password_change=True, check_csrf=True)
def logout():
    user = get_session_user()
    if user:
        _activity().log(
            actor_user_id=user["id"],
            actor_name=user["full_name"],
            actor_role=user["role"],
            action="USER_LOGOUT",
            target_type="user",
            target_id=user["user_code"],
            details="Signed out",
            ip_address=_client_ip(),
        )
    clear_authenticated_session()
    return jsonify({"message": "Signed out successfully.", "redirect_to": "/login"}), 200


@auth_bp.post("/change-password")
@require_auth(allow_password_change=True, check_csrf=True)
def change_password():
    payload = request.get_json(silent=True)
    if payload is None or not isinstance(payload, dict):
        return jsonify({"error": "Invalid or missing JSON payload."}), 400

    user = get_session_user()
    updated = _auth().change_password(
        user_id=user["id"],
        current_password=str(payload.get("current_password", "")),
        new_password=str(payload.get("new_password", "")),
        confirm_password=str(payload.get("confirm_password", "")),
        ip_address=_client_ip(),
    )
    csrf_token = start_authenticated_session(updated, remember_me=False)
    return jsonify(
        {
            "message": "Password changed successfully.",
            "user": updated,
            "csrf_token": csrf_token,
            "redirect_to": ROLE_PORTAL_REDIRECT[updated["role"]],
        }
    ), 200


@auth_bp.post("/forgot-password")
def forgot_password():
    payload = request.get_json(silent=True)
    if payload is None or not isinstance(payload, dict):
        return jsonify({"error": "Invalid or missing JSON payload."}), 400

    identifier = str(payload.get("identifier") or payload.get("email") or "").strip()
    raw_token = _auth().create_reset_token(identifier, ip_address=_client_ip())

    resp = {
        "message": "If a matching active account exists, a password reset token has been generated (check server console in local dev).",
    }
    # Never expose reset token in HTTP responses unless explicitly configured for automated tests
    if raw_token and current_app.config.get("EXPOSE_RESET_TOKEN_FOR_TEST"):
        resp["dev_reset_token"] = raw_token
    return jsonify(resp), 200


@auth_bp.post("/reset-password")
def reset_password():
    payload = request.get_json(silent=True)
    if payload is None or not isinstance(payload, dict):
        return jsonify({"error": "Invalid or missing JSON payload."}), 400

    _auth().reset_password_with_token(
        token=str(payload.get("token", "")),
        new_password=str(payload.get("new_password", "")),
        confirm_password=str(payload.get("confirm_password", "")),
        ip_address=_client_ip(),
    )
    return jsonify({"message": "Your password has been reset. Please sign in with your new password."}), 200
