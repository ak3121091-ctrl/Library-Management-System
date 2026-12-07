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

    def list_student_books(self, user: dict[str, Any]) -> dict[str, Any]:
        with self.db.connection() as conn:
            rows = conn.execute("""SELECT t.issue_id,t.book_id,t.issue_date,t.due_date,
                b.title,b.author,CASE WHEN d.book_id IS NULL THEN 0 ELSE 1 END AS has_digital,
                d.file_format,d.original_filename,d.page_count,
                rp.last_page,rp.total_pages,rp.progress_pct,rp.last_read_at,rp.completed_at
                FROM transactions t JOIN books b ON b.book_id=t.book_fk
                LEFT JOIN digital_books d ON d.book_id=b.book_id
                LEFT JOIN reading_progress rp ON rp.user_id=t.user_id AND rp.book_id=b.book_id
                WHERE t.user_id=? AND t.status='issued' AND t.is_lost=0 ORDER BY t.issue_date DESC""", (user["id"],)).fetchall()
            session_days = [r[0] for r in conn.execute(
                "SELECT DISTINCT session_date FROM reading_sessions WHERE user_id=? ORDER BY session_date DESC", (user["id"],)
            ).fetchall()]
        streak = 0
        today = date.today()
        day_set = set(session_days)
        cursor = today if today.isoformat() in day_set else today - timedelta(days=1)
        while cursor.isoformat() in day_set:
            streak += 1
            cursor -= timedelta(days=1)
        return {"books": [dict(r) for r in rows], "reading_streak": streak, "reading_days": len(session_days)}

    def get_page(self, user: dict[str, Any], book_id: str, page_number: int) -> dict[str, Any]:
        with self.db.connection() as conn:
            row = self._assert_active_loan(conn, user["id"], book_id)
            pages = json.loads(row["pages_json"] or "[]")
            if page_number < 1 or page_number > len(pages):
                raise ValidationError("Page number is outside this book.")
            return {"book_id": row["book_id"], "title": row["title"], "author": row["author"],
                    "issue_id": row["issue_id"], "page": page_number, "total_pages": len(pages),
                    "text": pages[page_number - 1], "format": row["file_format"]}

    def save_progress(self, user: dict[str, Any], book_id: str, page_number: int, total_pages: int | None = None) -> dict[str, Any]:
        """Save reading position using the server-side edition length, never a client-supplied total."""
        now = utc_now_iso()
        today = date.today().isoformat()
        with self.db.connection() as conn:
            loan = self._assert_active_loan(conn, user["id"], book_id)
            canonical_book_id = loan["book_id"]
            actual_total_pages = len(json.loads(loan["pages_json"] or "[]"))
            if actual_total_pages < 1 or page_number < 1 or page_number > actual_total_pages:
                raise ValidationError("Invalid reading page position.")
            pct = round((page_number / actual_total_pages) * 100, 2)
            existing = conn.execute("SELECT started_at FROM reading_progress WHERE user_id=? AND book_id=?", (user["id"], canonical_book_id)).fetchone()
            started = existing["started_at"] if existing else now
            completed = now if pct >= 100 else ""
            conn.execute("""INSERT INTO reading_progress
                (user_id,book_id,last_page,total_pages,progress_pct,started_at,last_read_at,completed_at)
                VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(user_id,book_id) DO UPDATE SET
                last_page=excluded.last_page,total_pages=excluded.total_pages,
                progress_pct=MAX(reading_progress.progress_pct,excluded.progress_pct),
                last_read_at=excluded.last_read_at,
                completed_at=CASE WHEN MAX(reading_progress.progress_pct,excluded.progress_pct)>=100
                    THEN CASE WHEN reading_progress.completed_at='' THEN excluded.last_read_at ELSE reading_progress.completed_at END
                    ELSE '' END""",
                (user["id"], canonical_book_id, page_number, actual_total_pages, pct, started, now, completed))
            conn.execute("""INSERT INTO reading_sessions(user_id,book_id,session_date,minutes,pages_read,updated_at)
                VALUES(?,?,?,1,1,?) ON CONFLICT(user_id,book_id,session_date) DO UPDATE SET
                minutes=MAX(reading_sessions.minutes,1),pages_read=MAX(reading_sessions.pages_read,excluded.pages_read),updated_at=excluded.updated_at""",
                (user["id"], canonical_book_id, today, now))
        with self.db.connection() as conn:
            saved = conn.execute("SELECT progress_pct,completed_at FROM reading_progress WHERE user_id=? AND book_id=?", (user["id"], canonical_book_id)).fetchone()
        saved_pct = float(saved["progress_pct"]) if saved else pct
        return {"last_page": page_number, "total_pages": actual_total_pages, "progress_pct": saved_pct, "completed": saved_pct >= 100}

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
