"""Digital book content upload and student reading APIs."""
from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from backend.services.reading_service import ReadingService
from backend.utils.security import get_session_user, require_roles

reading_bp = Blueprint("reading", __name__, url_prefix="/api")


def _service() -> ReadingService:
    return current_app.extensions["reading_service"]


@reading_bp.get("/admin/digital-books")
@require_roles("admin")
def admin_digital_books():
    return jsonify({"books": _service().admin_catalogue()}), 200


@reading_bp.post("/admin/digital-books/<book_id>")
@require_roles("admin")
def upload_digital_book(book_id: str):
    result = _service().upload_digital_book(book_id, request.files.get("file"), get_session_user())
    return jsonify({"message": "Digital book uploaded and processed.", "digital_book": result}), 201


@reading_bp.get("/student/reading/books")
@require_roles("student")
def student_reading_books():
    return jsonify(_service().list_student_books(get_session_user())), 200


@reading_bp.get("/student/reading/<book_id>/page")
@require_roles("student")
def read_page(book_id: str):
    try:
        page = int(request.args.get("page", "1"))
    except ValueError:
        page = 0
    return jsonify(_service().get_page(get_session_user(), book_id, page)), 200


@reading_bp.post("/student/reading/<book_id>/progress")
@require_roles("student")
def save_reading_progress(book_id: str):
    payload = request.get_json(silent=True) or {}
    try:
        page = int(payload.get("page", 0))
    except (TypeError, ValueError):
        page = 0
    device_label = str(payload.get("device_label", ""))
    client_updated_at = str(payload.get("client_updated_at", ""))
    force = bool(payload.get("force", True))
    # The server derives the true page count from the uploaded digital edition.
    return jsonify({
        "progress": _service().save_progress(
            get_session_user(),
            book_id,
            page,
            device_label=device_label,
            client_updated_at=client_updated_at,
            force=force,
        )
    }), 200


@reading_bp.get("/student/reading/preferences")
@require_roles("student")
def get_reading_preferences():
    return jsonify({"preferences": _service().get_preferences(get_session_user())}), 200


@reading_bp.put("/student/reading/preferences")
@require_roles("student")
def save_reading_preferences():
    payload = request.get_json(silent=True)
    if payload is None or not isinstance(payload, dict):
        return jsonify({"error": "Invalid or missing JSON payload."}), 400
    return jsonify({"preferences": _service().save_preferences(get_session_user(), payload)}), 200


@reading_bp.get("/student/reading/overview")
@require_roles("student")
def get_reading_overview():
    return jsonify(_service().get_reading_overview(get_session_user())), 200


@reading_bp.get("/student/reading/annotations")
@require_roles("student")
def list_all_student_annotations():
    kind = request.args.get("kind")
    return jsonify({"annotations": _service().list_all_annotations(get_session_user(), kind=kind)}), 200


@reading_bp.get("/student/reading/history")
@require_roles("student")
def get_student_reading_history():
    return jsonify(_service().get_reading_history(get_session_user())), 200


@reading_bp.get("/student/reading/quizzes")
@require_roles("student")
def get_student_quiz_history():
    return jsonify(_service().list_quiz_history(get_session_user())), 200


@reading_bp.get("/student/reading/<book_id>/annotations")
@require_roles("student")
def get_annotations(book_id: str):
    return jsonify({"annotations": _service().list_annotations(get_session_user(), book_id)}), 200


@reading_bp.post("/student/reading/<book_id>/annotations")
@require_roles("student")
def add_annotation(book_id: str):
    payload = request.get_json(silent=True) or {}
    annotation = _service().add_annotation(get_session_user(), book_id, payload)
    return jsonify({"annotation": annotation}), 201


@reading_bp.delete("/student/reading/<book_id>/annotations/<int:annotation_id>")
@require_roles("student")
def delete_annotation(book_id: str, annotation_id: int):
    removed = _service().delete_annotation(get_session_user(), book_id, annotation_id)
    return jsonify({"message": "Annotation removed.", "annotation": removed}), 200


@reading_bp.get("/student/reading/<book_id>/quiz")
@require_roles("student")
def create_revision_quiz(book_id: str):
    return jsonify({"quiz": _service().create_quiz(get_session_user(), book_id)}), 200


@reading_bp.post("/student/reading/<book_id>/quiz/<quiz_id>/submit")
@require_roles("student")
def submit_revision_quiz(book_id: str, quiz_id: str):
    payload = request.get_json(silent=True) or {}
    answers = payload.get("answers", [])
    if not isinstance(answers, list):
        return jsonify({"error": "Answers must be an array."}), 400
    return jsonify({"result": _service().submit_quiz(get_session_user(), book_id, quiz_id, answers)}), 200
