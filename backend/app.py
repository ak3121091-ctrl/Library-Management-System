"""Flask application factory and entrypoint for LibraCore 2.1.2."""

from __future__ import annotations

import os
import secrets
import sys
from datetime import timedelta
from pathlib import Path
from typing import Optional

from flask import Flask, jsonify, redirect, request, send_from_directory

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.cli import load_env_file  # noqa: E402
from backend.database import Database  # noqa: E402
from backend.routes.admin import admin_bp  # noqa: E402
from backend.routes.analytics import analytics_bp  # noqa: E402
from backend.routes.auth import auth_bp  # noqa: E402
from backend.routes.books import books_bp  # noqa: E402
from backend.routes.cashier import cashier_bp  # noqa: E402
from backend.routes.student import student_bp  # noqa: E402
from backend.routes.transactions import transactions_bp  # noqa: E402
from backend.routes.reading import reading_bp  # noqa: E402
from backend.services.activity_service import ActivityService  # noqa: E402
from backend.services.analytics_service import AnalyticsService  # noqa: E402
from backend.services.auth_service import AuthService  # noqa: E402
from backend.services.book_service import BookService  # noqa: E402
from backend.services.exceptions import ServiceError  # noqa: E402
from backend.services.fine_service import FineService  # noqa: E402
from backend.services.reservation_service import ReservationService  # noqa: E402
from backend.services.transaction_service import TransactionService  # noqa: E402
from backend.services.reading_service import ReadingService  # noqa: E402
from backend.utils.mailer import is_production_env  # noqa: E402
from backend.utils.migration import migrate_csv_to_sqlite  # noqa: E402
from backend.utils.security import get_session_user, parse_trusted_proxies  # noqa: E402

FRONTEND_DIR = PROJECT_ROOT / "frontend"


def _parse_cors_origins(raw_value: str) -> tuple[str, ...]:
    origins = []
    for item in str(raw_value or "").split(","):
        cleaned = item.strip().rstrip("/")
        if cleaned and cleaned != "*":
            origins.append(cleaned)
    return tuple(dict.fromkeys(origins))


def _resolve_secret_key(data_dir: Path) -> str:
    env_key = os.environ.get("LIBRACORE_SECRET_KEY", "").strip()
    if env_key and env_key != "replace-with-a-long-random-secret-key":
        return env_key
    key_file = data_dir / ".secret_key"
    if key_file.exists():
        stored = key_file.read_text(encoding="utf-8").strip()
        if len(stored) >= 32:
            return stored
    generated = secrets.token_urlsafe(48)
    key_file.write_text(generated, encoding="utf-8")
    return generated


def create_app(data_dir: Optional[Path | str] = None, auto_migrate_csv: bool = True) -> Flask:
    """Create and configure the LibraCore 2.1.2 Flask application instance."""
    load_env_file(PROJECT_ROOT / ".env")
    app = Flask(__name__, static_folder=str(FRONTEND_DIR), static_url_path="")

    db = Database(data_dir=data_dir)
    app.secret_key = _resolve_secret_key(db.data_dir)

    raw_cookie_secure = os.environ.get("LIBRACORE_COOKIE_SECURE", "").strip().lower()
    cookie_secure = is_production_env() or (raw_cookie_secure in ("1", "true", "yes", "on"))

    trusted_proxies = parse_trusted_proxies(os.environ.get("LIBRACORE_TRUSTED_PROXIES", ""))
    cors_allowed_origins = _parse_cors_origins(os.environ.get("LIBRACORE_CORS_ALLOWED_ORIGINS", ""))

    app.config.update(
        MAX_CONTENT_LENGTH=31 * 1024 * 1024,
        SESSION_COOKIE_NAME="libracore_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=cookie_secure,
        PERMANENT_SESSION_LIFETIME=timedelta(days=14),
        TRUSTED_PROXIES=trusted_proxies,
        CORS_ALLOWED_ORIGINS=cors_allowed_origins,
    )

    # One-time safe migration if SQLite has no books/transactions and legacy CSVs have records
    if auto_migrate_csv:
        with db.connection() as conn:
            b_cnt = conn.execute("SELECT COUNT(*) FROM books").fetchone()[0]
            t_cnt = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        if b_cnt == 0 and t_cnt == 0:
            books_csv = db.data_dir / "books.csv"
            tx_csv = db.data_dir / "transactions.csv"
            if (books_csv.exists() and books_csv.stat().st_size > 120) or (
                tx_csv.exists() and tx_csv.stat().st_size > 120
            ):
                migrate_csv_to_sqlite(db.data_dir, db)

    app.extensions["db"] = db
    app.extensions["activity_service"] = ActivityService(db)
    app.extensions["auth_service"] = AuthService(db)
    app.extensions["book_service"] = BookService(db)
    app.extensions["transaction_service"] = TransactionService(db)
    app.extensions["reservation_service"] = ReservationService(db)
    app.extensions["fine_service"] = FineService(db)
    app.extensions["analytics_service"] = AnalyticsService(db)
    app.extensions["reading_service"] = ReadingService(db)

    @app.before_request
    def handle_cors_preflight():
        if request.method == "OPTIONS" and request.path.startswith("/api/"):
            origin = request.headers.get("Origin", "").strip().rstrip("/")
            allowed_origins = app.config.get("CORS_ALLOWED_ORIGINS", ())
            if origin and origin not in allowed_origins:
                return jsonify({"error": "Origin not permitted by CORS policy."}), 403
            return ("", 204)
        return None

    @app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(self), microphone=(), geolocation=()")
        if request.path.startswith("/api/"):
            # Never store private API responses or digital book pages in shared/browser caches
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
            response.headers["Pragma"] = "no-cache"
            origin = request.headers.get("Origin", "").strip().rstrip("/")
            allowed_origins = app.config.get("CORS_ALLOWED_ORIGINS", ())
            if origin and origin in allowed_origins:
                response.headers["Access-Control-Allow-Origin"] = origin
                response.headers["Access-Control-Allow-Credentials"] = "true"
                response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
                response.headers["Access-Control-Allow-Headers"] = "Content-Type, X-CSRF-Token"
                response.headers.add("Vary", "Origin")
        elif request.path == "/sw.js":
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Service-Worker-Allowed"] = "/"
        elif request.path in ("/manifest.json", "/manifest.webmanifest"):
            response.headers["Cache-Control"] = "public, max-age=3600"
        return response

    app.register_blueprint(auth_bp)
    app.register_blueprint(books_bp)
    app.register_blueprint(transactions_bp)
    app.register_blueprint(analytics_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(cashier_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(reading_bp)

    @app.errorhandler(ServiceError)
    def handle_service_error(exc: ServiceError):
        payload = {"error": exc.message}
        if exc.errors:
            payload["errors"] = exc.errors
        return jsonify(payload), exc.status_code

    @app.errorhandler(404)
    def handle_not_found(_exc):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Requested API endpoint was not found."}), 404
        user = get_session_user()
        if user is None:
            return redirect("/login")
        return send_from_directory(FRONTEND_DIR, "index.html")

    @app.errorhandler(405)
    def handle_method_not_allowed(_exc):
        return jsonify({"error": "HTTP method not allowed for this endpoint."}), 405

    @app.errorhandler(500)
    def handle_internal_error(_exc):
        return jsonify({"error": "An unexpected internal server error occurred."}), 500

    @app.get("/manifest.json")
    @app.get("/manifest.webmanifest")
    def serve_manifest():
        return send_from_directory(FRONTEND_DIR, "manifest.json", mimetype="application/manifest+json")

    @app.get("/sw.js")
    def serve_service_worker():
        return send_from_directory(FRONTEND_DIR, "sw.js", mimetype="application/javascript")

    @app.get("/offline.html")
    def serve_offline_page():
        return send_from_directory(FRONTEND_DIR, "offline.html")

    @app.get("/")
    def root_entry():
        user = get_session_user()
        if user is None:
            return redirect("/login")
        return redirect("/app")

    @app.get("/login")
    @app.get("/signup")
    @app.get("/forgot-password")
    @app.get("/reset-password")
    def serve_auth_page():
        user = get_session_user()
        if user is not None and request.path in ("/login", "/signup"):
            return redirect("/app")
        return send_from_directory(FRONTEND_DIR, "auth.html")

    @app.get("/app")
    @app.get("/index.html")
    def serve_portal():
        user = get_session_user()
        if user is None:
            return redirect("/login")
        return send_from_directory(FRONTEND_DIR, "index.html")

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
