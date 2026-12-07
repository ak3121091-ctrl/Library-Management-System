"""Book management REST API routes with RBAC enforcement."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from backend.services.book_service import BookService
from backend.utils.security import get_session_user, require_auth, require_roles

books_bp = Blueprint("books", __name__, url_prefix="/api/books")


def _service() -> BookService:
    return current_app.extensions["book_service"]


def _ip() -> str:
    return request.headers.get("X-Forwarded-For", request.remote_addr or "127.0.0.1").split(",")[0].strip()


@books_bp.get("")
@require_auth()
def get_books():
    category = request.args.get("category")
    availability = request.args.get("availability")
    sort_by = request.args.get("sort")
    books = _service().list_books(category=category, availability=availability, sort_by=sort_by)
    return jsonify({"books": books, "count": len(books)}), 200


@books_bp.get("/search")
@require_auth()
def search_books():
    query = request.args.get("q", "")
    field = request.args.get("field", "all")
    category = request.args.get("category")
    availability = request.args.get("availability")
    books = _service().search_books(
        query=query,
        field=field,
        category=category,
        availability=availability,
    )
    return jsonify({"books": books, "count": len(books), "query": query}), 200


@books_bp.get("/<book_id>")
@require_auth()
def get_book(book_id: str):
    book = _service().get_book(book_id)
    return jsonify({"book": book}), 200


@books_bp.post("")
@require_roles("admin")
def create_book():
    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify({"error": "Invalid or missing JSON payload."}), 400
    book = _service().create_book(payload, actor_user=get_session_user(), ip_address=_ip())
    return jsonify({"message": "Book added successfully.", "book": book}), 201


@books_bp.put("/<book_id>")
@require_roles("admin")
def update_book(book_id: str):
    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify({"error": "Invalid or missing JSON payload."}), 400
    book = _service().update_book(book_id, payload, actor_user=get_session_user(), ip_address=_ip())
    return jsonify({"message": "Book updated successfully.", "book": book}), 200


@books_bp.delete("/<book_id>")
@require_roles("admin")
def delete_book(book_id: str):
    removed = _service().delete_book(book_id, actor_user=get_session_user(), ip_address=_ip())
    return jsonify({"message": "Book deleted successfully.", "book": removed}), 200
