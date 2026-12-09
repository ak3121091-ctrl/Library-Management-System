"""Digital reading, progress, annotations, streaks and revision quizzes."""
from __future__ import annotations

import html
import json
import posixpath
import re
import uuid
import zipfile
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from werkzeug.utils import secure_filename

from backend.database import Database, utc_now_iso
from backend.services.exceptions import ConflictError, NotFoundError, ValidationError

MAX_UPLOAD_BYTES = 30 * 1024 * 1024
ALLOWED_FORMATS = {"pdf", "epub", "txt", "md"}
ALLOWED_READER_THEMES = {"paper", "light", "sepia", "dark"}
ALLOWED_SPREAD_MODES = {"auto", "single", "double"}


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "svg", "nav"}:
            self.skip_depth += 1
        elif tag in {"p", "div", "br", "h1", "h2", "h3", "li", "section"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "svg", "nav"} and self.skip_depth:
            self.skip_depth -= 1
        elif tag in {"p", "div", "br", "h1", "h2", "h3", "li", "section"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip_depth and data.strip():
            self.parts.append(data.strip())


def _clean_text(value: str) -> str:
    value = html.unescape(value or "").replace("\r", "\n")
    value = re.sub(r"[\t\f\v]+", " ", value)
    value = re.sub(r" *\n *", "\n", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def _chunk_text(text: str, max_chars: int = 1800) -> list[str]:
    text = _clean_text(text)
    if not text:
        return []
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    pages: list[str] = []
    current = ""
    for paragraph in paragraphs:
        while len(paragraph) > max_chars:
            cut = paragraph.rfind(" ", 0, max_chars)
            if cut < max_chars // 2:
                cut = max_chars
            piece, paragraph = paragraph[:cut].strip(), paragraph[cut:].strip()
            if current:
                pages.append(current)
                current = ""
            pages.append(piece)
        if not paragraph:
            continue
        if current and len(current) + len(paragraph) + 2 > max_chars:
            pages.append(current)
            current = paragraph
        else:
            current = f"{current}\n\n{paragraph}".strip()
    if current:
        pages.append(current)
    return pages or [text[:max_chars]]


def _extract_pdf(raw: bytes) -> list[str]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ValidationError("PDF support is not installed. Run: python -m pip install -r requirements.txt") from exc
    try:
        reader = PdfReader(BytesIO(raw), strict=False)
        pages = [_clean_text(page.extract_text() or "") for page in reader.pages]
    except Exception as exc:
        raise ValidationError("Could not read this PDF. It may be encrypted or damaged.") from exc
    pages = [page for page in pages if page]
    if not pages:
        raise ValidationError("This PDF has no extractable text. Scanned/image-only PDFs need OCR before upload.")
    return pages


def _extract_epub(raw: bytes) -> list[str]:
    try:
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            container = archive.read("META-INF/container.xml").decode("utf-8", "ignore")
            opf_path_match = re.search(r"full-path=[\"']([^\"']+)[\"']", container)
            if not opf_path_match:
                raise ValueError("Missing EPUB package document")
            opf_path = opf_path_match.group(1)
            opf_dir = posixpath.dirname(opf_path)
            opf = archive.read(opf_path).decode("utf-8", "ignore")
            archive_names = set(archive.namelist())
            manifest = {}
            for item in re.findall(r"<item\b([^>]+)>", opf, flags=re.I):
                ident = re.search(r"id=[\"']([^\"']+)", item)
                href = re.search(r"href=[\"']([^\"']+)", item)
                media = re.search(r"media-type=[\"']([^\"']+)", item)
                if ident and href and (not media or "html" in media.group(1)):
                    clean_href = unquote(href.group(1).split("#", 1)[0])
                    resolved = posixpath.normpath(posixpath.join(opf_dir, clean_href)) if opf_dir else posixpath.normpath(clean_href)
                    manifest[ident.group(1)] = resolved.lstrip("./")
            spine = re.search(r"<spine\b[^>]*>(.*?)</spine>", opf, flags=re.I | re.S)
            ordered = re.findall(r"<itemref\b[^>]*idref=[\"']([^\"']+)", spine.group(1), flags=re.I) if spine else list(manifest)
            chapters = []
            for ident in ordered:
                path = manifest.get(ident)
                if not path or path not in archive_names:
                    continue
                parser = _TextExtractor()
                parser.feed(archive.read(path).decode("utf-8", "ignore"))
                text = _clean_text(" ".join(parser.parts))
                if text:
                    chapters.append(text)
            pages = []
            for chapter in chapters:
                pages.extend(_chunk_text(chapter))
            if not pages:
                raise ValueError("No readable chapters")
            return pages
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError("Could not read this EPUB. Check that it is a valid, unencrypted EPUB file.") from exc


def _extract_content(ext: str, raw: bytes) -> list[str]:
    if ext == "pdf":
        return _extract_pdf(raw)
    if ext == "epub":
        return _extract_epub(raw)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationError("Text files must use UTF-8 encoding.") from exc
    pages = _chunk_text(text)
    if not pages:
        raise ValidationError("The uploaded text file is empty.")
    return pages


class ReadingService:
    def __init__(self, db: Database):
        self.db = db
        self.ebook_dir = db.data_dir / "ebooks"
        self.ebook_dir.mkdir(parents=True, exist_ok=True)

    def upload_digital_book(self, book_id: str, file_storage: Any, actor: dict[str, Any]) -> dict[str, Any]:
        if not file_storage or not file_storage.filename:
            raise ValidationError("Choose a PDF, EPUB, TXT or Markdown file.")
        original = secure_filename(file_storage.filename)
        ext = Path(original).suffix.lower().lstrip(".")
        if ext not in ALLOWED_FORMATS:
            raise ValidationError("Supported formats: PDF, EPUB, TXT and MD.")
        raw = file_storage.read(MAX_UPLOAD_BYTES + 1)
        if not raw:
            raise ValidationError("The uploaded file is empty.")
        if len(raw) > MAX_UPLOAD_BYTES:
            raise ValidationError("Digital book file must be 30 MB or smaller.")
        pages = _extract_content(ext, raw)
        now = utc_now_iso()
        stored = f"{uuid.uuid4().hex}.{ext}"
        target = self.ebook_dir / stored
        target.write_bytes(raw)
        try:
            with self.db.connection() as conn:
                book = conn.execute("SELECT book_id FROM books WHERE UPPER(book_id)=UPPER(?)", (book_id,)).fetchone()
                if not book:
                    raise NotFoundError(f"Book '{book_id}' was not found.")
                book_id = book["book_id"]
                old = conn.execute("SELECT stored_filename FROM digital_books WHERE book_id=?", (book_id,)).fetchone()
                conn.execute(
                    """INSERT INTO digital_books
                    (book_id, stored_filename, original_filename, file_format, file_size, page_count, pages_json,
                     uploaded_by_user_id, uploaded_by_name, uploaded_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(book_id) DO UPDATE SET stored_filename=excluded.stored_filename,
                    original_filename=excluded.original_filename, file_format=excluded.file_format,
                    file_size=excluded.file_size, page_count=excluded.page_count, pages_json=excluded.pages_json,
                    uploaded_by_user_id=excluded.uploaded_by_user_id,
                    uploaded_by_name=excluded.uploaded_by_name, uploaded_at=excluded.uploaded_at""",
                    (book_id, stored, original, ext, len(raw), len(pages), json.dumps(pages, ensure_ascii=False),
                     actor["id"], actor["full_name"], now),
                )
            if old:
                (self.ebook_dir / old["stored_filename"]).unlink(missing_ok=True)
        except Exception:
            target.unlink(missing_ok=True)
            raise
        return {"book_id": book_id, "filename": original, "format": ext, "pages": len(pages), "file_size": len(raw)}

    def admin_catalogue(self) -> list[dict[str, Any]]:
        with self.db.connection() as conn:
            rows = conn.execute("""SELECT b.book_id,b.title,b.author,
                CASE WHEN d.book_id IS NULL THEN 0 ELSE 1 END AS has_digital,
                d.original_filename,d.file_format,d.page_count,d.uploaded_at
                FROM books b LEFT JOIN digital_books d ON d.book_id=b.book_id ORDER BY b.title""").fetchall()
        return [dict(r) for r in rows]

    def _assert_active_loan(self, conn: Any, user_id: int, book_id: str):
        row = conn.execute("""SELECT t.issue_id,t.due_date,t.issue_date,b.book_id,b.title,b.author,d.pages_json,
            d.file_format,d.original_filename FROM transactions t
            JOIN books b ON b.book_id=t.book_fk
            JOIN digital_books d ON d.book_id=b.book_id
            WHERE t.user_id=? AND UPPER(t.book_id)=UPPER(?) AND t.status='issued' AND t.is_lost=0
            ORDER BY t.issue_date DESC LIMIT 1""", (user_id, book_id)).fetchone()
        if not row:
            raise NotFoundError("This digital book is available only while you have an active issue for it.")
        return row

    def _compute_streak(self, session_days: list[str]) -> int:
        streak = 0
        today = date.today()
        day_set = set(session_days)
        cursor = today if today.isoformat() in day_set else today - timedelta(days=1)
        while cursor.isoformat() in day_set:
            streak += 1
            cursor -= timedelta(days=1)
        return streak

    def get_preferences(self, user: dict[str, Any]) -> dict[str, Any]:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT font_size, line_height, reader_theme, spread_mode, updated_at FROM reading_preferences WHERE user_id = ?",
                (user["id"],),
            ).fetchone()
        if not row:
            return {
                "font_size": 17,
                "line_height": 1.8,
                "reader_theme": "paper",
                "spread_mode": "auto",
                "updated_at": "",
            }
        return dict(row)

    def save_preferences(self, user: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValidationError("Preferences payload must be a JSON object.")
        current = self.get_preferences(user)
        try:
            font_size = int(payload.get("font_size", current["font_size"]))
        except (TypeError, ValueError) as exc:
            raise ValidationError("Font size must be an integer.") from exc
        if font_size < 13 or font_size > 28:
            raise ValidationError("Font size must be between 13 and 28 px.")

        try:
            line_height = round(float(payload.get("line_height", current["line_height"])), 2)
        except (TypeError, ValueError) as exc:
            raise ValidationError("Line spacing must be a valid number.") from exc
        if line_height < 1.3 or line_height > 2.4:
            raise ValidationError("Line spacing must be between 1.3 and 2.4.")

        reader_theme = str(payload.get("reader_theme", current["reader_theme"])).strip().lower()
        if reader_theme not in ALLOWED_READER_THEMES:
            raise ValidationError("Reader theme must be paper, light, sepia, or dark.")

        spread_mode = str(payload.get("spread_mode", current["spread_mode"])).strip().lower()
        if spread_mode not in ALLOWED_SPREAD_MODES:
            raise ValidationError("Spread mode must be auto, single, or double.")

        now = utc_now_iso()
        with self.db.connection() as conn:
            conn.execute(
                """INSERT INTO reading_preferences (user_id, font_size, line_height, reader_theme, spread_mode, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET
                     font_size=excluded.font_size,
                     line_height=excluded.line_height,
                     reader_theme=excluded.reader_theme,
                     spread_mode=excluded.spread_mode,
                     updated_at=excluded.updated_at""",
                (user["id"], font_size, line_height, reader_theme, spread_mode, now),
            )
        return {
            "font_size": font_size,
            "line_height": line_height,
            "reader_theme": reader_theme,
            "spread_mode": spread_mode,
            "updated_at": now,
        }

    def list_student_books(self, user: dict[str, Any]) -> dict[str, Any]:
        with self.db.connection() as conn:
            rows = conn.execute("""SELECT t.issue_id,t.book_id,t.issue_date,t.due_date,
                b.title,b.author,CASE WHEN d.book_id IS NULL THEN 0 ELSE 1 END AS has_digital,
                d.file_format,d.original_filename,d.page_count,
                rp.last_page,rp.total_pages,rp.progress_pct,rp.last_read_at,rp.completed_at,rp.device_label
                FROM transactions t JOIN books b ON b.book_id=t.book_fk
                LEFT JOIN digital_books d ON d.book_id=b.book_id
                LEFT JOIN reading_progress rp ON rp.user_id=t.user_id AND rp.book_id=b.book_id
                WHERE t.user_id=? AND t.status='issued' AND t.is_lost=0 ORDER BY t.issue_date DESC""", (user["id"],)).fetchall()
            session_days = [r[0] for r in conn.execute(
                "SELECT DISTINCT session_date FROM reading_sessions WHERE user_id=? ORDER BY session_date DESC", (user["id"],)
            ).fetchall()]
        streak = self._compute_streak(session_days)
        return {
            "books": [dict(r) for r in rows],
            "reading_streak": streak,
            "reading_days": len(session_days),
            "preferences": self.get_preferences(user),
        }

    def get_page(self, user: dict[str, Any], book_id: str, page_number: int) -> dict[str, Any]:
        with self.db.connection() as conn:
            row = self._assert_active_loan(conn, user["id"], book_id)
            pages = json.loads(row["pages_json"] or "[]")
            if page_number < 1 or page_number > len(pages):
                raise ValidationError("Page number is outside this book.")
            prog = conn.execute(
                "SELECT last_page, progress_pct, last_read_at, device_label FROM reading_progress WHERE user_id=? AND book_id=?",
                (user["id"], row["book_id"]),
            ).fetchone()
            return {"book_id": row["book_id"], "title": row["title"], "author": row["author"],
                    "issue_id": row["issue_id"], "page": page_number, "total_pages": len(pages),
                    "text": pages[page_number - 1], "format": row["file_format"],
                    "last_page": prog["last_page"] if prog else 1,
                    "progress_pct": float(prog["progress_pct"]) if prog else 0.0,
                    "last_read_at": prog["last_read_at"] if prog else "",
                    "device_label": prog["device_label"] if prog else ""}

    def save_progress(
        self,
        user: dict[str, Any],
        book_id: str,
        page_number: int,
        total_pages: int | None = None,
        device_label: str = "",
        client_updated_at: str = "",
        force: bool = True,
    ) -> dict[str, Any]:
        """Save reading position using server-side edition length with multi-device timestamp safety."""
        now = utc_now_iso()
        today = date.today().isoformat()
        clean_device = str(device_label or "")[:80].strip()
        clean_client_ts = str(client_updated_at or "")[:64].strip()
        with self.db.connection() as conn:
            loan = self._assert_active_loan(conn, user["id"], book_id)
            canonical_book_id = loan["book_id"]
            actual_total_pages = len(json.loads(loan["pages_json"] or "[]"))
            if actual_total_pages < 1 or page_number < 1 or page_number > actual_total_pages:
                raise ValidationError("Invalid reading page position.")
            existing = conn.execute(
                "SELECT last_page, progress_pct, started_at, last_read_at, client_updated_at, device_label, completed_at "
                "FROM reading_progress WHERE user_id=? AND book_id=?",
                (user["id"], canonical_book_id),
            ).fetchone()

            # Prevent stale background/offline tabs from rolling back a newer sync from another device
            if (
                existing
                and not force
                and clean_client_ts
                and existing["client_updated_at"]
                and clean_client_ts < existing["client_updated_at"]
            ):
                saved_pct = float(existing["progress_pct"])
                return {
                    "last_page": int(existing["last_page"]),
                    "total_pages": actual_total_pages,
                    "progress_pct": saved_pct,
                    "completed": saved_pct >= 100,
                    "last_read_at": existing["last_read_at"],
                    "device_label": existing["device_label"],
                    "stale_ignored": True,
                }

            pct = round((page_number / actual_total_pages) * 100, 2)
            started = existing["started_at"] if existing else now
            completed = now if pct >= 100 else ""
            conn.execute("""INSERT INTO reading_progress
                (user_id,book_id,last_page,total_pages,progress_pct,started_at,last_read_at,completed_at,device_label,client_updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id,book_id) DO UPDATE SET
                last_page=excluded.last_page,total_pages=excluded.total_pages,
                progress_pct=MAX(reading_progress.progress_pct,excluded.progress_pct),
                last_read_at=excluded.last_read_at,
                device_label=CASE WHEN excluded.device_label!='' THEN excluded.device_label ELSE reading_progress.device_label END,
                client_updated_at=CASE WHEN excluded.client_updated_at!='' THEN excluded.client_updated_at ELSE reading_progress.client_updated_at END,
                completed_at=CASE WHEN MAX(reading_progress.progress_pct,excluded.progress_pct)>=100
                    THEN CASE WHEN reading_progress.completed_at='' THEN excluded.last_read_at ELSE reading_progress.completed_at END
                    ELSE '' END""",
                (user["id"], canonical_book_id, page_number, actual_total_pages, pct, started, now, completed, clean_device, clean_client_ts))
            conn.execute("""INSERT INTO reading_sessions(user_id,book_id,session_date,minutes,pages_read,updated_at)
                VALUES(?,?,?,1,1,?) ON CONFLICT(user_id,book_id,session_date) DO UPDATE SET
                minutes=reading_sessions.minutes+1,pages_read=MAX(reading_sessions.pages_read,?),updated_at=excluded.updated_at""",
                (user["id"], canonical_book_id, today, now, page_number))
        with self.db.connection() as conn:
            saved = conn.execute(
                "SELECT last_page,progress_pct,completed_at,last_read_at,device_label FROM reading_progress WHERE user_id=? AND book_id=?",
                (user["id"], canonical_book_id),
            ).fetchone()
        saved_pct = float(saved["progress_pct"]) if saved else pct
        return {
            "last_page": int(saved["last_page"]) if saved else page_number,
            "total_pages": actual_total_pages,
            "progress_pct": saved_pct,
            "completed": saved_pct >= 100,
            "last_read_at": saved["last_read_at"] if saved else now,
            "device_label": saved["device_label"] if saved else clean_device,
        }

    def list_annotations(self, user: dict[str, Any], book_id: str) -> list[dict[str, Any]]:
        with self.db.connection() as conn:
            loan = self._assert_active_loan(conn, user["id"], book_id)
            rows = conn.execute("SELECT id,page_number,kind,selected_text,note_text,created_at FROM reading_annotations WHERE user_id=? AND book_id=? ORDER BY page_number,id", (user["id"], loan["book_id"])).fetchall()
        return [dict(r) for r in rows]

    def add_annotation(self, user: dict[str, Any], book_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        kind = str(payload.get("kind", "note")).lower()
        if kind not in {"highlight", "note", "bookmark"}:
            raise ValidationError("Annotation type must be highlight, note or bookmark.")
        try:
            page = int(payload.get("page_number", 0))
        except (TypeError, ValueError):
            page = 0
        selected = str(payload.get("selected_text", ""))[:2000]
        note = str(payload.get("note_text", ""))[:4000]
        if page < 1 or (kind == "note" and not note.strip()) or (kind == "highlight" and not selected.strip()):
            raise ValidationError("Provide a valid page and the text required for this annotation.")
        with self.db.connection() as conn:
            loan = self._assert_active_loan(conn, user["id"], book_id)
            canonical_book_id = loan["book_id"]
            cur = conn.execute("INSERT INTO reading_annotations(user_id,book_id,page_number,kind,selected_text,note_text,created_at) VALUES(?,?,?,?,?,?,?)",
                (user["id"], canonical_book_id, page, kind, selected, note, utc_now_iso()))
            row = conn.execute("SELECT id,page_number,kind,selected_text,note_text,created_at FROM reading_annotations WHERE id=?", (cur.lastrowid,)).fetchone()
        return dict(row)

    def delete_annotation(self, user: dict[str, Any], book_id: str, annotation_id: int) -> dict[str, Any]:
        with self.db.connection() as conn:
            loan = self._assert_active_loan(conn, user["id"], book_id)
            canonical_book_id = loan["book_id"]
            row = conn.execute(
                "SELECT id, page_number, kind FROM reading_annotations WHERE id=? AND user_id=? AND book_id=?",
                (annotation_id, user["id"], canonical_book_id),
            ).fetchone()
            if not row:
                raise NotFoundError("Annotation not found.")
            conn.execute("DELETE FROM reading_annotations WHERE id=? AND user_id=?", (annotation_id, user["id"]))
        return dict(row)

    def list_all_annotations(self, user: dict[str, Any], kind: str | None = None) -> list[dict[str, Any]]:
        clean_kind = str(kind or "").strip().lower()
        clauses = ["ra.user_id = ?"]
        params: list[Any] = [user["id"]]
        if clean_kind in {"highlight", "note", "bookmark"}:
            clauses.append("ra.kind = ?")
            params.append(clean_kind)
        where_sql = " AND ".join(clauses)
        with self.db.connection() as conn:
            rows = conn.execute(
                f"""SELECT ra.id, ra.book_id, ra.page_number, ra.kind, ra.selected_text, ra.note_text, ra.created_at,
                           b.title AS book_title, b.author AS book_author,
                           CASE WHEN EXISTS(
                               SELECT 1 FROM transactions t
                               JOIN digital_books d ON d.book_id = b.book_id
                               WHERE t.user_id = ra.user_id AND t.book_fk = b.book_id AND t.status = 'issued' AND t.is_lost = 0
                           ) THEN 1 ELSE 0 END AS can_open
                    FROM reading_annotations ra
                    JOIN books b ON b.book_id = ra.book_id
                    WHERE {where_sql}
                    ORDER BY ra.created_at DESC, ra.id DESC""",
                params,
            ).fetchall()
        return [dict(r) for r in rows]

    def get_reading_history(self, user: dict[str, Any]) -> dict[str, Any]:
        with self.db.connection() as conn:
            progress_rows = conn.execute(
                """SELECT rp.book_id, rp.last_page, rp.total_pages, rp.progress_pct,
                          rp.started_at, rp.last_read_at, rp.completed_at, rp.device_label,
                          b.title AS book_title, b.author AS book_author,
                          CASE WHEN EXISTS(
                              SELECT 1 FROM transactions t
                              JOIN digital_books d ON d.book_id = b.book_id
                              WHERE t.user_id = rp.user_id AND t.book_fk = b.book_id AND t.status = 'issued' AND t.is_lost = 0
                          ) THEN 1 ELSE 0 END AS can_open
                   FROM reading_progress rp
                   JOIN books b ON b.book_id = rp.book_id
                   WHERE rp.user_id = ?
                   ORDER BY rp.last_read_at DESC""",
                (user["id"],),
            ).fetchall()
            session_rows = conn.execute(
                """SELECT rs.session_date, SUM(rs.minutes) AS total_minutes, MAX(rs.pages_read) AS max_page,
                          COUNT(DISTINCT rs.book_id) AS books_touched
                   FROM reading_sessions rs
                   WHERE rs.user_id = ?
                   GROUP BY rs.session_date
                   ORDER BY rs.session_date DESC
                   LIMIT 30""",
                (user["id"],),
            ).fetchall()
            all_days = [r[0] for r in conn.execute(
                "SELECT DISTINCT session_date FROM reading_sessions WHERE user_id=? ORDER BY session_date DESC",
                (user["id"],),
            ).fetchall()]
        streak = self._compute_streak(all_days)
        history = [dict(r) for r in progress_rows]
        sessions = [dict(r) for r in session_rows]
        return {
            "history": history,
            "sessions": sessions,
            "reading_streak": streak,
            "reading_days": len(all_days),
            "completed_books": sum(1 for h in history if float(h["progress_pct"] or 0) >= 100),
            "total_minutes": sum(int(s["total_minutes"] or 0) for s in sessions),
        }

    def list_quiz_history(self, user: dict[str, Any]) -> dict[str, Any]:
        with self.db.connection() as conn:
            attempts = conn.execute(
                """SELECT a.attempt_id, a.quiz_id, a.book_id, a.score, a.total_questions, a.completed_at,
                          b.title AS book_title, b.author AS book_author
                   FROM reading_quiz_attempts a
                   JOIN books b ON b.book_id = a.book_id
                   WHERE a.user_id = ?
                   ORDER BY a.completed_at DESC""",
                (user["id"],),
            ).fetchall()
            eligible = conn.execute(
                """SELECT rp.book_id, b.title AS book_title, b.author AS book_author, rp.completed_at
                   FROM reading_progress rp
                   JOIN books b ON b.book_id = rp.book_id
                   JOIN digital_books d ON d.book_id = b.book_id
                   JOIN transactions t ON t.user_id = rp.user_id AND t.book_fk = b.book_id AND t.status = 'issued' AND t.is_lost = 0
                   WHERE rp.user_id = ? AND rp.progress_pct >= 100
                   ORDER BY rp.last_read_at DESC""",
                (user["id"],),
            ).fetchall()
        attempt_list = []
        for row in attempts:
            item = dict(row)
            total_q = int(item["total_questions"] or 0)
            item["percentage"] = round((int(item["score"] or 0) / total_q) * 100, 1) if total_q > 0 else 0.0
            attempt_list.append(item)
        return {"attempts": attempt_list, "eligible_books": [dict(r) for r in eligible]}

    def get_reading_overview(self, user: dict[str, Any]) -> dict[str, Any]:
        history_data = self.get_reading_history(user)
        quizzes = self.list_quiz_history(user)
        annotations = self.list_all_annotations(user)
        return {
            "reading_streak": history_data["reading_streak"],
            "reading_days": history_data["reading_days"],
            "completed_books": history_data["completed_books"],
            "total_minutes": history_data["total_minutes"],
            "bookmarks_count": sum(1 for a in annotations if a["kind"] == "bookmark"),
            "highlights_count": sum(1 for a in annotations if a["kind"] == "highlight"),
            "notes_count": sum(1 for a in annotations if a["kind"] == "note"),
            "quiz_attempts_count": len(quizzes["attempts"]),
            "eligible_quizzes_count": len(quizzes["eligible_books"]),
            "preferences": self.get_preferences(user),
        }

    @staticmethod
    def _make_questions(pages: list[str], limit: int = 10) -> list[dict[str, Any]]:
        stop = {"about","after","again","also","because","before","being","between","could","does","during","every","first","from","have","into","itself","other","should","their","there","these","those","through","under","using","which","while","where","would","with","when","what","this","that","they","them","then","than","your","you","were","will","more","most","some","such","only","over","each","very","make","made","many","much","used","use","been","both","same","like","must","often","once","part","also","can","may","not","are","was","for","and","the","but","all","any","its","our","out","has","had","his","her","she","him","who","how","why"}
        candidates = []
        all_terms = []
        for page_no, page in enumerate(pages, 1):
            for sentence in re.split(r"(?<=[.!?])\s+", page):
                words = re.findall(r"[A-Za-z][A-Za-z-]{4,}", sentence)
                terms = [w for w in words if w.lower() not in stop]
                all_terms.extend(terms)
                if len(words) >= 8 and terms:
                    answer = max(terms, key=lambda w: (len(w), w.lower()))
                    candidates.append((page_no, sentence.strip(), answer))
        unique_terms = list(dict.fromkeys(w for w in all_terms if w.lower() not in stop))
        questions = []
        seen = set()
        for page_no, sentence, answer in candidates:
            if answer.lower() in seen:
                continue
            seen.add(answer.lower())
            distractors = [w for w in unique_terms if w.lower() != answer.lower() and abs(len(w)-len(answer)) <= 5]
            distractors = list(dict.fromkeys(distractors))[:2]
            if len(distractors) < 2:
                distractors = (list(dict.fromkeys([w for w in unique_terms if w.lower() != answer.lower()]))[:2])
            if len(distractors) < 2:
                continue
            blanked = re.sub(rf"\b{re.escape(answer)}\b", "________", sentence, count=1, flags=re.I)
            options = [answer, *distractors]
            # Deterministic order per question; answer index is kept server-side.
            if len(questions) % 2:
                options = [distractors[0], answer, distractors[1]]
            else:
                options = [distractors[0], distractors[1], answer]
            questions.append({"prompt": f"Complete the statement from page {page_no}: {blanked}", "options": options, "answer": answer, "page": page_no})
            if len(questions) >= limit:
                break
        return questions

    def create_quiz(self, user: dict[str, Any], book_id: str) -> dict[str, Any]:
        with self.db.connection() as conn:
            loan = self._assert_active_loan(conn, user["id"], book_id)
            canonical_book_id = loan["book_id"]
            progress = conn.execute("SELECT progress_pct FROM reading_progress WHERE user_id=? AND book_id=?", (user["id"], canonical_book_id)).fetchone()
            if not progress or progress["progress_pct"] < 100:
                raise ConflictError("Finish reading the book before starting its revision test.")
            digital = conn.execute("SELECT pages_json FROM digital_books WHERE book_id=?", (canonical_book_id,)).fetchone()
            book = conn.execute("SELECT title FROM books WHERE book_id=?", (canonical_book_id,)).fetchone()
            questions = self._make_questions(json.loads(digital["pages_json"] or "[]"))
            if len(questions) < 3:
                raise ValidationError("There is not enough extractable text to build a reliable revision test for this file.")
            quiz_id = f"QUIZ-{uuid.uuid4().hex[:10].upper()}"
            conn.execute("INSERT INTO reading_quizzes(quiz_id,user_id,book_id,questions_json,created_at) VALUES(?,?,?,?,?)",
                (quiz_id, user["id"], canonical_book_id, json.dumps(questions, ensure_ascii=False), utc_now_iso()))
        return {"quiz_id": quiz_id, "book_title": book["title"], "questions": [{"prompt":q["prompt"],"options":q["options"],"page":q["page"]} for q in questions]}

    def submit_quiz(self, user: dict[str, Any], book_id: str, quiz_id: str, answers: list[Any]) -> dict[str, Any]:
        with self.db.connection() as conn:
            loan = self._assert_active_loan(conn, user["id"], book_id)
            canonical_book_id = loan["book_id"]
            quiz = conn.execute("SELECT * FROM reading_quizzes WHERE quiz_id=? AND user_id=? AND book_id=?", (quiz_id, user["id"], canonical_book_id)).fetchone()
            if not quiz:
                raise NotFoundError("Revision test not found or no longer available.")
            questions = json.loads(quiz["questions_json"])
            results = []
            score = 0
            for index, question in enumerate(questions):
                selected = str(answers[index]) if index < len(answers) and answers[index] is not None else ""
                correct = selected == question["answer"]
                score += int(correct)
                results.append({"question":question["prompt"],"selected":selected,"correct_answer":question["answer"],"is_correct":correct,"page":question["page"]})
            attempt_id = f"ATT-{uuid.uuid4().hex[:10].upper()}"
            now = utc_now_iso()
            conn.execute("INSERT INTO reading_quiz_attempts(attempt_id,quiz_id,user_id,book_id,score,total_questions,answers_json,completed_at) VALUES(?,?,?,?,?,?,?,?)",
                (attempt_id, quiz_id, user["id"], canonical_book_id, score, len(questions), json.dumps(results, ensure_ascii=False), now))
        return {"attempt_id":attempt_id,"score":score,"total_questions":len(questions),"percentage":round(score/len(questions)*100,1),"results":results,"completed_at":now}
