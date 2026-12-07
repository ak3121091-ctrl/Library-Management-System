"""Session management, CSRF protection, and RBAC route decorators."""

from __future__ import annotations

import hmac
import ipaddress
import secrets
from functools import wraps
from typing import Any, Callable, Dict, Iterable, List, Optional

from flask import current_app, g, jsonify, request, session

from backend.services.auth_service import AuthService

TrustedProxyNet = ipaddress.IPv4Network | ipaddress.IPv6Network


def parse_trusted_proxies(raw_value: str | Iterable[str] | None) -> List[TrustedProxyNet]:
    """Parse comma-separated IP addresses or CIDR ranges into ip_network objects."""
    if not raw_value:
        return []
    entries = raw_value.split(",") if isinstance(raw_value, str) else list(raw_value)
    networks: List[TrustedProxyNet] = []
    for entry in entries:
        text = str(entry or "").strip()
        if not text:
            continue
        try:
            networks.append(ipaddress.ip_network(text, strict=False))
        except ValueError:
            continue
    return networks


def _is_trusted_proxy(ip_text: str, trusted_nets: List[TrustedProxyNet]) -> bool:
    if not trusted_nets:
        return False
    try:
        addr = ipaddress.ip_address(ip_text)
    except ValueError:
        return False
    return any(addr in net for net in trusted_nets)


def get_client_ip() -> str:
    """Resolve real client IP, honoring X-Forwarded-For ONLY behind explicitly trusted proxies."""
    remote = (request.remote_addr or "127.0.0.1").strip()
    trusted_nets: List[TrustedProxyNet] = current_app.config.get("TRUSTED_PROXIES", [])
    if not _is_trusted_proxy(remote, trusted_nets):
        return remote

    forwarded = request.headers.get("X-Forwarded-For", "").strip()
    if not forwarded:
        return remote

    hops = [part.strip() for part in forwarded.split(",") if part.strip()]
    for hop in reversed(hops):
        try:
            ipaddress.ip_address(hop)
        except ValueError:
            return remote
        if not _is_trusted_proxy(hop, trusted_nets):
            return hop
    return remote


def ensure_csrf_token() -> str:
    """Ensure a CSRF token exists in the current session and return it."""
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def start_authenticated_session(user: Dict[str, Any], remember_me: bool = False) -> str:
    """Clear any prior session (anti-fixation) and establish authenticated session."""
    session.clear()
    session.permanent = bool(remember_me)
    session["user_id"] = user["id"]
    session["role"] = user["role"]
    session["session_nonce"] = secrets.token_urlsafe(24)
    csrf_token = secrets.token_urlsafe(32)
    session["csrf_token"] = csrf_token
    return csrf_token


def clear_authenticated_session() -> None:
    """Destroy the active user session."""
    session.clear()


def verify_csrf_header() -> bool:
    """Validate X-CSRF-Token header against session CSRF token."""
    expected = session.get("csrf_token")
    provided = request.headers.get("X-CSRF-Token", "")
    if not expected or not provided:
        return False
    return hmac.compare_digest(str(expected), str(provided))


def get_session_user() -> Optional[Dict[str, Any]]:
    """Load the currently authenticated user from DB (never trust role stored alone)."""
    if hasattr(g, "_cached_user"):
        return g._cached_user
    user_id = session.get("user_id")
    if not user_id:
        g._cached_user = None
        return None
    auth_service: AuthService = current_app.extensions["auth_service"]
    user = auth_service.get_user_by_id(int(user_id))
    if not user or not user["is_active"]:
        session.clear()
        g._cached_user = None
        return None
    g._cached_user = user
    return user


def require_auth(*, allow_password_change: bool = False, check_csrf: bool = True) -> Callable:
    """Protect API endpoints against unauthenticated access and CSRF on mutations."""

    def decorator(fn: Callable) -> Callable:
        @wraps(fn)
        def wrapper(*args: Any, **kwargs: Any):
            user = get_session_user()
            if user is None:
                return jsonify({"error": "Authentication required. Please sign in.", "code": "UNAUTHENTICATED"}), 401

            if check_csrf and request.method in ("POST", "PUT", "PATCH", "DELETE"):
                if not verify_csrf_header():
                    return jsonify({"error": "Invalid or missing CSRF token.", "code": "CSRF_INVALID"}), 403

            if user["must_change_password"] and not allow_password_change:
                return jsonify(
                    {
                        "error": "You must change your temporary password before continuing.",
                        "code": "PASSWORD_CHANGE_REQUIRED",
                    }
                ), 403

            return fn(*args, **kwargs)

        return wrapper

    return decorator


def require_roles(*allowed_roles: str) -> Callable:
    """Enforce backend role-based access control."""
    allowed = {r.lower() for r in allowed_roles}

    def decorator(fn: Callable) -> Callable:
        @wraps(fn)
        @require_auth(allow_password_change=False, check_csrf=True)
        def wrapper(*args: Any, **kwargs: Any):
            user = get_session_user()
            if user is None or user["role"].lower() not in allowed:
                return jsonify(
                    {
                        "error": "Access denied. You do not have permission to perform this action.",
                        "code": "FORBIDDEN",
                    }
                ), 403
            return fn(*args, **kwargs)

        return wrapper

    return decorator
