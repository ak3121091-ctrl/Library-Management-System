"""Book issue and return transaction REST API routes (Admin & Cashier)."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from backend.services.transaction_service import TransactionService
from backend.utils.security import get_client_ip, get_session_user, require_roles

transactions_bp = Blueprint("transactions", __name__, url_prefix="/api")


def _service() -> TransactionService:
    return current_app.extensions["transaction_service"]


def _ip() -> str:
    return get_client_ip()


@transactions_bp.post("/issue")
@require_roles("admin", "cashier")
def issue_book():
    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify({"error": "Invalid or missing JSON payload."}), 400
    transaction = _service().issue_book(payload, actor_user=get_session_user(), ip_address=_ip())
    return jsonify({"message": "Book issued successfully.", "transaction": transaction}), 201


@transactions_bp.post("/transactions/<issue_id>/lost")
@require_roles("admin", "cashier")
def mark_book_lost(issue_id: str):
    transaction = _service().mark_lost(issue_id, actor_user=get_session_user(), ip_address=_ip())
    return jsonify({"message": "Book marked as lost.", "transaction": transaction}), 200


@transactions_bp.post("/return")
@require_roles("admin", "cashier")
def return_book():
    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify({"error": "Invalid or missing JSON payload."}), 400
    transaction = _service().return_book(payload, actor_user=get_session_user(), ip_address=_ip())
    return jsonify({"message": "Book returned successfully.", "transaction": transaction}), 200


@transactions_bp.get("/transactions")
@require_roles("admin", "cashier")
def get_transactions():
    status = request.args.get("status")
    query = request.args.get("q")
    scope = request.args.get("scope")
    transactions = _service().list_transactions(status_filter=status, query=query, scope=scope)
    return jsonify({"transactions": transactions, "count": len(transactions)}), 200


@transactions_bp.get("/transactions/active")
@require_roles("admin", "cashier")
def get_active_transactions():
    query = request.args.get("q")
    transactions = _service().list_active_transactions(query=query)
    return jsonify({"transactions": transactions, "count": len(transactions)}), 200
