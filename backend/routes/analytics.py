"""Dashboard, analytics, inventory, health, and report export REST API routes."""

from __future__ import annotations

from datetime import datetime, timezone

from flask import Blueprint, Response, current_app, jsonify, request

from backend.database import Database
from backend.services.analytics_service import AnalyticsService
from backend.utils.security import require_roles

analytics_bp = Blueprint("analytics", __name__, url_prefix="/api")


def _service() -> AnalyticsService:
    return current_app.extensions["analytics_service"]


def _db() -> Database:
    return current_app.extensions["db"]


@analytics_bp.get("/dashboard/stats")
@require_roles("admin", "cashier")
def dashboard_stats():
    stats = _service().get_dashboard_stats()
    return jsonify(stats), 200


@analytics_bp.get("/analytics/most-issued")
@require_roles("admin", "cashier")
def most_issued():
    limit_raw = request.args.get("limit", "5")
    try:
        limit = max(1, min(50, int(limit_raw)))
    except ValueError:
        limit = 5
    data = _service().get_most_issued_books(limit=limit)
    return jsonify(data), 200


@analytics_bp.get("/inventory")
@require_roles("admin", "cashier")
def inventory():
    threshold_raw = request.args.get("low_stock_threshold", "2")
    try:
        threshold = max(1, min(100, int(threshold_raw)))
    except ValueError:
        threshold = 2
    data = _service().get_inventory(low_stock_threshold=threshold)
    return jsonify(data), 200


@analytics_bp.get("/health")
def health():
    db = _db()
    with db.connection() as conn:
        books_count = conn.execute("SELECT COUNT(*) FROM books").fetchone()[0]
        tx_count = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        users_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    return jsonify(
        {
            "status": "ok",
            "service": "LibraCore 2.0 API",
            "storage": "sqlite",
            "books_count": books_count,
            "transactions_count": tx_count,
            "users_count": users_count,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    ), 200


@analytics_bp.get("/reports/export")
@require_roles("admin")
def export_report():
    report_type = request.args.get("type", "books")
    export_format = request.args.get("format", "csv").strip().lower()
    filename, csv_content, json_rows = _service().export_report(report_type)

    if export_format == "json":
        return jsonify({"type": report_type, "count": len(json_rows), "records": json_rows}), 200

    return Response(
        csv_content,
        status=200,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
