"""Book management service backed by SQLite with validation, search, and audit logging."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, List, Optional

from backend.database import Database, utc_now_iso
from backend.services.activity_service import record_activity_conn
from backend.services.exceptions import ConflictError, NotFoundError, ValidationError

ISBN_PATTERN = re.compile(r"^(\d{9}[\dX]|\d{13})$")
BOOK_ID_PATTERN = re.compile(r"^BK-(\d+)$", re.IGNORECASE)


def normalize_isbn(isbn: str) -> str:
    """Strip whitespace and hyphens and uppercase ISBN characters."""
    return re.sub(r"[\s-]+", "", str(isbn or "")).upper()


def _parse_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer")
    if isinstance(value, int):
        return value
    text = str(value if value is not None else "").strip()
    if not text:
        raise ValueError(f"{field_name} is required")
    return int(text)


class BookService:
    """Handles CRUD and search operations for library books."""

    def __init__(self, db: Database) -> None:
        self.db = db

    @staticmethod
    def _generate_book_id(conn: Any) -> str:
        rows = conn.execute("SELECT book_id FROM books").fetchall()
        max_num = 0
        for r in rows:
            match = BOOK_ID_PATTERN.match(r["book_id"])
            if match:
                max_num = max(max_num, int(match.group(1)))
        return f"BK-{max_num + 1:04d}"

    @staticmethod
    def _validate_book_fields(
        payload: Dict[str, Any],
        conn: Any,
        is_update: bool = False,
        current_book_id: Optional[str] = None,
        active_issued_count: int = 0,
    ) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValidationError("Request body must be a valid JSON object.")

        errors: Dict[str, str] = {}
        current_year = datetime.now().year

        title = str(payload.get("title", "")).strip()
        author = str(payload.get("author", "")).strip()
        isbn_raw = str(payload.get("isbn", "")).strip()
        category = str(payload.get("category", "")).strip()
        publisher = str(payload.get("publisher", "")).strip()

        if not title:
            errors["title"] = "Title is required."
        elif len(title) > 200:
            errors["title"] = "Title must be 200 characters or fewer."

        if not author:
            errors["author"] = "Author is required."
        elif len(author) > 150:
            errors["author"] = "Author must be 150 characters or fewer."

        norm_isbn = normalize_isbn(isbn_raw)
        if not isbn_raw:
            errors["isbn"] = "ISBN is required."
        elif not ISBN_PATTERN.match(norm_isbn):
            errors["isbn"] = "ISBN must be a valid 10 or 13 digit ISBN (hyphens allowed)."

        if not category:
            errors["category"] = "Category is required."
        elif len(category) > 80:
            errors["category"] = "Category must be 80 characters or fewer."

        if not publisher:
            errors["publisher"] = "Publisher is required."
        elif len(publisher) > 150:
            errors["publisher"] = "Publisher must be 150 characters or fewer."

        pub_year = 0
        try:
            pub_year = _parse_int(payload.get("publication_year"), "Publication year")
            if pub_year < 1450 or pub_year > current_year + 1:
                errors["publication_year"] = f"Publication year must be between 1450 and {current_year + 1}."
        except ValueError:
            errors["publication_year"] = "Publication year must be a valid integer."

        total_copies = 0
        try:
            total_copies = _parse_int(payload.get("total_copies"), "Total copies")
            min_allowed = active_issued_count if is_update else 1
            if total_copies < 0:
                errors["total_copies"] = "Total copies cannot be negative."
            elif not is_update and total_copies < 1:
                errors["total_copies"] = "Total copies must be at least 1."
            elif is_update and total_copies < min_allowed:
                errors["total_copies"] = (
                    f"Total copies cannot be less than currently issued copies ({active_issued_count})."
                )
        except ValueError:
            errors["total_copies"] = "Total copies must be a valid integer."

        if errors:
            raise ValidationError(next(iter(errors.values())), errors=errors)

        dup = conn.execute(
            "SELECT book_id FROM books WHERE norm_isbn = ?",
            (norm_isbn,),
        ).fetchone()
        if dup and (not current_book_id or dup["book_id"].upper() != current_book_id.upper()):
            raise ConflictError(
                f"A book with ISBN '{isbn_raw}' already exists ({dup['book_id']}).",
                errors={"isbn": "Duplicate ISBN is not allowed."},
            )

        available_copies = total_copies - active_issued_count if is_update else total_copies
        return {
            "title": title,
            "author": author,
            "isbn": isbn_raw,
            "norm_isbn": norm_isbn,
            "category": category,
            "publisher": publisher,
            "publication_year": pub_year,
            "total_copies": total_copies,
            "available_copies": max(0, available_copies),
        }

    @staticmethod
    def _row_to_dict(row: Any) -> Dict[str, Any]:
        return {
            "book_id": row["book_id"],
            "title": row["title"],
            "author": row["author"],
            "isbn": row["isbn"],
            "category": row["category"],
            "publisher": row["publisher"],
            "publication_year": row["publication_year"],
            "total_copies": row["total_copies"],
            "available_copies": row["available_copies"],
        }

    def list_books(
        self,
        category: Optional[str] = None,
        availability: Optional[str] = None,
        sort_by: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        clauses = []
        params: list[Any] = []

        if category and category.lower() != "all":
            clauses.append("LOWER(category) = LOWER(?)")
            params.append(category.strip())
        if availability == "available":
            clauses.append("available_copies > 0")
        elif availability == "out_of_stock":
            clauses.append("available_copies = 0")

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sort_key = (sort_by or "book_id").lower()
        order_map = {
            "title": "LOWER(title) ASC",
            "author": "LOWER(author) ASC",
            "year_desc": "publication_year DESC, LOWER(title) ASC",
            "available_desc": "available_copies DESC, LOWER(title) ASC",
            "book_id": "book_id ASC",
        }
        order_sql = order_map.get(sort_key, "book_id ASC")

        with self.db.connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM books {where_sql} ORDER BY {order_sql}",
                params,
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def get_book(self, book_id: str) -> Dict[str, Any]:
        target_id = str(book_id or "").strip().upper()
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM books WHERE UPPER(book_id) = UPPER(?)",
                (target_id,),
            ).fetchone()
            if row is None:
                raise NotFoundError(f"Book '{book_id}' was not found.")
            active_issues = conn.execute(
                "SELECT COUNT(*) FROM transactions WHERE UPPER(book_id) = UPPER(?) AND status = 'issued' AND is_lost = 0",
                (row["book_id"],),
            ).fetchone()[0]
            active_res = conn.execute(
                "SELECT COUNT(*) FROM reservations WHERE UPPER(book_id) = UPPER(?) AND status = 'active'",
                (row["book_id"],),
            ).fetchone()[0]
        return {
            **self._row_to_dict(row),
            "issued_copies": active_issues,
            "active_reservations": active_res,
        }

    def search_books(
        self,
        query: str = "",
        field: str = "all",
        category: Optional[str] = None,
        availability: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        books = self.list_books(category=category, availability=availability)
        keyword = str(query or "").strip().lower()
        if not keyword:
            return books

        norm_kw = normalize_isbn(keyword).lower()
        search_field = (field or "all").strip().lower()

        def matches(book: Dict[str, Any]) -> bool:
            if search_field == "book_id":
                return keyword in book["book_id"].lower()
            if search_field == "title":
                return keyword in book["title"].lower()
            if search_field == "author":
                return keyword in book["author"].lower()
            if search_field == "isbn":
                return keyword in book["isbn"].lower() or (
                    bool(norm_kw) and norm_kw in normalize_isbn(book["isbn"]).lower()
                )
            if search_field == "category":
                return keyword in book["category"].lower()

            return (
                keyword in book["book_id"].lower()
                or keyword in book["title"].lower()
                or keyword in book["author"].lower()
                or keyword in book["isbn"].lower()
                or (bool(norm_kw) and norm_kw in normalize_isbn(book["isbn"]).lower())
                or keyword in book["category"].lower()
            )

        return [book for book in books if matches(book)]

    def create_book(
        self,
        payload: Dict[str, Any],
        actor_user: Optional[Dict[str, Any]] = None,
        ip_address: str = "",
    ) -> Dict[str, Any]:
        now = utc_now_iso()
        with self.db.connection() as conn:
            validated = self._validate_book_fields(payload, conn=conn, is_update=False)
            book_id = self._generate_book_id(conn)
            conn.execute(
                """
                INSERT INTO books (
                    book_id, title, author, isbn, norm_isbn, category, publisher,
                    publication_year, total_copies, available_copies, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    book_id,
                    validated["title"],
                    validated["author"],
                    validated["isbn"],
                    validated["norm_isbn"],
                    validated["category"],
                    validated["publisher"],
                    validated["publication_year"],
                    validated["total_copies"],
                    validated["available_copies"],
                    now,
                    now,
                ),
            )
            if actor_user:
                record_activity_conn(
                    conn,
                    actor_user_id=actor_user["id"],
                    actor_name=actor_user["full_name"],
                    actor_role=actor_user["role"],
                    action="BOOK_CREATED",
                    target_type="book",
                    target_id=book_id,
                    details=f"Added '{validated['title']}' ({validated['total_copies']} copies)",
                    ip_address=ip_address,
                )
            row = conn.execute("SELECT * FROM books WHERE book_id = ?", (book_id,)).fetchone()
            return {**self._row_to_dict(row), "issued_copies": 0}

    def update_book(
        self,
        book_id: str,
        payload: Dict[str, Any],
        actor_user: Optional[Dict[str, Any]] = None,
        ip_address: str = "",
    ) -> Dict[str, Any]:
        target_id = str(book_id or "").strip().upper()
        now = utc_now_iso()
        with self.db.connection() as conn:
            existing = conn.execute(
                "SELECT * FROM books WHERE UPPER(book_id) = UPPER(?)",
                (target_id,),
            ).fetchone()
            if existing is None:
                raise NotFoundError(f"Book '{book_id}' was not found.")

            canonical_id = existing["book_id"]
            active_issued = conn.execute(
                "SELECT COUNT(*) FROM transactions WHERE UPPER(book_id) = UPPER(?) AND status = 'issued' AND is_lost = 0",
                (canonical_id,),
            ).fetchone()[0]

            validated = self._validate_book_fields(
                payload,
                conn=conn,
                is_update=True,
                current_book_id=canonical_id,
                active_issued_count=active_issued,
            )
            conn.execute(
                """
                UPDATE books
                SET title = ?, author = ?, isbn = ?, norm_isbn = ?, category = ?,
                    publisher = ?, publication_year = ?, total_copies = ?,
                    available_copies = ?, updated_at = ?
                WHERE book_id = ?
                """,
                (
                    validated["title"],
                    validated["author"],
                    validated["isbn"],
                    validated["norm_isbn"],
                    validated["category"],
                    validated["publisher"],
                    validated["publication_year"],
                    validated["total_copies"],
                    validated["available_copies"],
                    now,
                    canonical_id,
                ),
            )
            if actor_user:
                record_activity_conn(
                    conn,
                    actor_user_id=actor_user["id"],
                    actor_name=actor_user["full_name"],
                    actor_role=actor_user["role"],
                    action="BOOK_UPDATED",
                    target_type="book",
                    target_id=canonical_id,
                    details=f"Updated '{validated['title']}' (total copies: {validated['total_copies']})",
                    ip_address=ip_address,
                )
            row = conn.execute("SELECT * FROM books WHERE book_id = ?", (canonical_id,)).fetchone()
            return {**self._row_to_dict(row), "issued_copies": active_issued}

    def delete_book(
        self,
        book_id: str,
        actor_user: Optional[Dict[str, Any]] = None,
        ip_address: str = "",
    ) -> Dict[str, Any]:
        target_id = str(book_id or "").strip().upper()
        with self.db.connection() as conn:
            existing = conn.execute(
                "SELECT * FROM books WHERE UPPER(book_id) = UPPER(?)",
                (target_id,),
            ).fetchone()
            if existing is None:
                raise NotFoundError(f"Book '{book_id}' was not found.")

            canonical_id = existing["book_id"]
            active_issued = conn.execute(
                "SELECT COUNT(*) FROM transactions WHERE UPPER(book_id) = UPPER(?) AND status = 'issued' AND is_lost = 0",
                (canonical_id,),
            ).fetchone()[0]
            if active_issued > 0:
                raise ConflictError(
                    f"Cannot delete '{existing['title']}': {active_issued} "
                    f"{'copy is' if active_issued == 1 else 'copies are'} currently issued."
                )

            removed = self._row_to_dict(existing)
            conn.execute("DELETE FROM books WHERE book_id = ?", (canonical_id,))
            if actor_user:
                record_activity_conn(
                    conn,
                    actor_user_id=actor_user["id"],
                    actor_name=actor_user["full_name"],
                    actor_role=actor_user["role"],
                    action="BOOK_DELETED",
                    target_type="book",
                    target_id=canonical_id,
                    details=f"Deleted '{removed['title']}'",
                    ip_address=ip_address,
                )
            return removed
