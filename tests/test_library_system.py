"""Comprehensive automated test suite for LibraCore 2.0 Library Management System."""

from __future__ import annotations

import csv
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app import create_app  # noqa: E402
from backend.database import Database  # noqa: E402
from backend.services.auth_service import AuthService  # noqa: E402
from backend.utils.csv_handler import BOOKS_HEADERS, TRANSACTIONS_HEADERS  # noqa: E402
from backend.utils.migration import migrate_csv_to_sqlite  # noqa: E402


TEST_ADMIN_PW = "TestAdmin#2026!"
TEST_CASHIER_PW = "TestCashier#2026!"
TEST_STUDENT_PW = "TestStudent#2026!"
NEW_STRONG_PW = "RotatedPass#9988!"


class CsrfClient:
    """Thin wrapper around Flask test_client that tracks the session CSRF token."""

    def __init__(self, test_client):
        self.raw = test_client
        self.csrf_token = ""

    def login(self, identifier: str, password: str, remember_me: bool = False):
        res = self.raw.post(
            "/api/auth/login",
            json={"identifier": identifier, "password": password, "remember_me": remember_me},
        )
        data = res.get_json(silent=True) or {}
        if res.status_code == 200 and data.get("csrf_token"):
            self.csrf_token = data["csrf_token"]
        return res

    def logout(self):
        res = self.post("/api/auth/logout", json={})
        self.csrf_token = ""
        return res

    def register_student(
        self,
        full_name: str,
        email: str,
        student_id: str,
        password: str,
        confirm_password: str | None = None,
        terms_accepted: bool = True,
    ):
        res = self.raw.post(
            "/api/auth/register",
            json={
                "full_name": full_name,
                "email": email,
                "student_id": student_id,
                "password": password,
                "confirm_password": confirm_password if confirm_password is not None else password,
                "terms_accepted": terms_accepted,
            },
        )
        data = res.get_json(silent=True) or {}
        if res.status_code == 201 and data.get("csrf_token"):
            self.csrf_token = data["csrf_token"]
        return res

    def get(self, url: str, **kwargs):
        return self.raw.get(url, **kwargs)

    def post(self, url: str, **kwargs):
        headers = dict(kwargs.pop("headers", {}) or {})
        if self.csrf_token:
            headers.setdefault("X-CSRF-Token", self.csrf_token)
        return self.raw.post(url, headers=headers, **kwargs)

    def put(self, url: str, **kwargs):
        headers = dict(kwargs.pop("headers", {}) or {})
        if self.csrf_token:
            headers.setdefault("X-CSRF-Token", self.csrf_token)
        return self.raw.put(url, headers=headers, **kwargs)

    def patch(self, url: str, **kwargs):
        headers = dict(kwargs.pop("headers", {}) or {})
        if self.csrf_token:
            headers.setdefault("X-CSRF-Token", self.csrf_token)
        return self.raw.patch(url, headers=headers, **kwargs)

    def delete(self, url: str, **kwargs):
        headers = dict(kwargs.pop("headers", {}) or {})
        if self.csrf_token:
            headers.setdefault("X-CSRF-Token", self.csrf_token)
        return self.raw.delete(url, headers=headers, **kwargs)


@pytest.fixture()
def data_dir(tmp_path: Path) -> Path:
    return tmp_path / "data"


@pytest.fixture()
def app(data_dir: Path):
    flask_app = create_app(data_dir=data_dir)
    flask_app.config["TESTING"] = True
    flask_app.config["EXPOSE_RESET_TOKEN_FOR_TEST"] = True
    auth: AuthService = flask_app.extensions["auth_service"]
    auth.create_staff_account(
        full_name="Test Admin",
        email="admin@libracore.local",
        password=TEST_ADMIN_PW,
        role="admin",
        must_change_password=False,
    )
    auth.create_staff_account(
        full_name="Test Cashier",
        email="cashier01@libracore.local",
        password=TEST_CASHIER_PW,
        role="cashier",
        must_change_password=False,
    )
    auth.create_staff_account(
        full_name="Test Student",
        email="student01@libracore.local",
        password=TEST_STUDENT_PW,
        role="student",
        must_change_password=False,
        student_id="STU-2026-001",
    )
    return flask_app


@pytest.fixture()
def anon_client(app):
    return CsrfClient(app.test_client())


@pytest.fixture()
def admin_client(app):
    wrapped = CsrfClient(app.test_client())
    res = wrapped.login("admin@libracore.local", TEST_ADMIN_PW)
    assert res.status_code == 200
    return wrapped


@pytest.fixture()
def cashier_client(app):
    wrapped = CsrfClient(app.test_client())
    res = wrapped.login("cashier01@libracore.local", TEST_CASHIER_PW)
    assert res.status_code == 200
    return wrapped


@pytest.fixture()
def student_client(app):
    wrapped = CsrfClient(app.test_client())
    res = wrapped.login("student01@libracore.local", TEST_STUDENT_PW)
    assert res.status_code == 200
    return wrapped


def _sample_book(**overrides):
    base = {
        "title": "Clean Code",
        "author": "Robert C. Martin",
        "isbn": "978-0-13-235088-4",
        "category": "Software Engineering",
        "publisher": "Prentice Hall",
        "publication_year": 2008,
        "total_copies": 3,
    }
    base.update(overrides)
    return base


# =====================================================================
# 1. HEALTH, SQLITE INIT & PROTECTED SHELL
# =====================================================================


def test_health_and_unauthenticated_protection(anon_client, data_dir: Path):
    assert (data_dir / "libracore.db").exists()

    res = anon_client.get("/api/health")
    assert res.status_code == 200
    payload = res.get_json()
    assert payload["status"] == "ok"
    assert payload["storage"] == "sqlite"
    assert payload["books_count"] == 0
    assert payload["transactions_count"] == 0
    assert payload["users_count"] == 3

    # Unauthenticated access to private app routes redirects to /login
    assert anon_client.get("/app").status_code == 302
    assert "/login" in anon_client.get("/app").headers["Location"]
    assert anon_client.get("/index.html").status_code == 302

    # Public auth pages serve HTTP 200
    assert anon_client.get("/login").status_code == 200
    assert anon_client.get("/signup").status_code == 200
    assert anon_client.get("/forgot-password").status_code == 200

    # Protected APIs reject unauthenticated requests with 401
    assert anon_client.get("/api/books").status_code == 401
    assert anon_client.get("/api/dashboard/stats").status_code == 401
    assert anon_client.get("/api/student/dashboard").status_code == 401


# =====================================================================
# 2. AUTHENTICATION, REGISTRATION, PASSWORD HASHING, CSRF & LOCKOUT
# =====================================================================


def test_student_signup_validation_and_password_hashing(app, anon_client):
    # Reject self-registration with non-student role (role escalation attempt)
    esc = anon_client.raw.post(
        "/api/auth/register",
        json={
            "full_name": "Evil Admin",
            "email": "evil@libracore.local",
            "student_id": "STU-9999",
            "password": TEST_STUDENT_PW,
            "confirm_password": TEST_STUDENT_PW,
            "role": "admin",
        },
    )
    assert esc.status_code == 403

    # Reject mismatched confirmation password
    mismatch = anon_client.register_student("Sam", "sam@uni.edu", "STU-500", TEST_STUDENT_PW, "Different#1!")
    assert mismatch.status_code == 400

    # Reject weak password and unchecked terms
    weak = anon_client.register_student("Sam", "sam@uni.edu", "STU-500", "weak")
    assert weak.status_code == 400
    no_terms = anon_client.register_student("Sam", "sam@uni.edu", "STU-500", TEST_STUDENT_PW, terms_accepted=False)
    assert no_terms.status_code == 400

    # Valid registration creates student only
    ok = anon_client.register_student("Maya Lin", "maya@uni.edu", "STU-2026-009", TEST_STUDENT_PW)
    assert ok.status_code == 201
    user_json = ok.get_json()["user"]
    assert user_json["role"] == "student"
    assert "password_hash" not in user_json

    # Password stored as Werkzeug scrypt/pbkdf2 hash, never plaintext
    db: Database = app.extensions["db"]
    with db.connection() as conn:
        row = conn.execute("SELECT password_hash FROM users WHERE email = ?", ("maya@uni.edu",)).fetchone()
        assert row is not None
        assert TEST_STUDENT_PW not in row["password_hash"]
        assert row["password_hash"].startswith(("scrypt:", "pbkdf2:"))

    # Duplicate email & duplicate student_id rejected
    dup_email = anon_client.register_student("Other", "maya@uni.edu", "STU-2026-010", TEST_STUDENT_PW)
    assert dup_email.status_code == 409
    dup_sid = anon_client.register_student("Other", "other@uni.edu", "STU-2026-009", TEST_STUDENT_PW)
    assert dup_sid.status_code == 409


def test_login_logout_csrf_throttling_and_password_rotation(app, anon_client):
    # Create temporary bootstrap user requiring password change
    auth: AuthService = app.extensions["auth_service"]
    auth.create_staff_account(
        full_name="Temp Staff",
        email="tempstaff@libracore.local",
        password=TEST_CASHIER_PW,
        role="cashier",
        must_change_password=True,
    )

    # Wrong password fails with 401
    bad = anon_client.login("tempstaff@libracore.local", "WrongPass!123")
    assert bad.status_code == 401

    # Valid login returns CSRF token & must_change_password=True
    good = anon_client.login("tempstaff@libracore.local", TEST_CASHIER_PW, remember_me=True)
    assert good.status_code == 200
    assert good.get_json()["user"]["must_change_password"] is True

    # Endpoint blocked until temporary password is changed
    blocked = anon_client.get("/api/cashier/dashboard")
    assert blocked.status_code == 403
    assert blocked.get_json()["code"] == "PASSWORD_CHANGE_REQUIRED"

    # CSRF header missing rejects state-changing POST
    no_csrf = anon_client.raw.post(
        "/api/auth/change-password",
        json={
            "current_password": TEST_CASHIER_PW,
            "new_password": NEW_STRONG_PW,
            "confirm_password": NEW_STRONG_PW,
        },
    )
    assert no_csrf.status_code == 403

    # With CSRF header, password change succeeds and unlocks workspace
    changed = anon_client.post(
        "/api/auth/change-password",
        json={
            "current_password": TEST_CASHIER_PW,
            "new_password": NEW_STRONG_PW,
            "confirm_password": NEW_STRONG_PW,
        },
    )
    assert changed.status_code == 200
    assert changed.get_json()["user"]["must_change_password"] is False
    anon_client.csrf_token = changed.get_json()["csrf_token"]

    assert anon_client.get("/api/cashier/dashboard").status_code == 200
    assert anon_client.logout().status_code == 200
    assert anon_client.get("/api/auth/me").get_json()["authenticated"] is False

    # Throttling triggers 429 after repeated failed attempts
    for _ in range(5):
        anon_client.login("tempstaff@libracore.local", "BadAttempt!1")
    throttled = anon_client.login("tempstaff@libracore.local", NEW_STRONG_PW)
    assert throttled.status_code == 429


def test_forgot_and_reset_password_flow(anon_client):
    forgot = anon_client.raw.post("/api/auth/forgot-password", json={"identifier": "student01@libracore.local"})
    assert forgot.status_code == 200
    token = forgot.get_json().get("dev_reset_token")
    assert token

    reset = anon_client.raw.post(
        "/api/auth/reset-password",
        json={"token": token, "new_password": NEW_STRONG_PW, "confirm_password": NEW_STRONG_PW},
    )
    assert reset.status_code == 200

    # Old password fails, new password works, token cannot be reused
    assert anon_client.login("student01@libracore.local", TEST_STUDENT_PW).status_code == 401
    assert anon_client.login("student01@libracore.local", NEW_STRONG_PW).status_code == 200
    reuse = anon_client.raw.post(
        "/api/auth/reset-password",
        json={"token": token, "new_password": TEST_STUDENT_PW, "confirm_password": TEST_STUDENT_PW},
    )
    assert reuse.status_code == 400


# =====================================================================
# 3. CORE BOOK, SEARCH, ISSUE, RETURN, ANALYTICS & EXPORT (AUTHENTICATED)
# =====================================================================


def test_add_edit_delete_and_validation(admin_client):
    res = admin_client.post("/api/books", json=_sample_book())
    assert res.status_code == 201
    book = res.get_json()["book"]
    assert book["book_id"] == "BK-0001"
    assert book["available_copies"] == 3

    dup = admin_client.post("/api/books", json=_sample_book(title="Another Title", isbn="9780132350884"))
    assert dup.status_code == 409

    assert admin_client.post("/api/books", json=_sample_book(isbn="9780134685991", publication_year=1200)).status_code == 400
    assert admin_client.post("/api/books", json=_sample_book(isbn="9780134685991", total_copies=-2)).status_code == 400
    assert admin_client.post("/api/books", json=_sample_book(isbn="abc-123")).status_code == 400
    assert admin_client.post("/api/books", data="not-json", content_type="application/json").status_code == 400

    edit_res = admin_client.put(
        "/api/books/BK-0001",
        json=_sample_book(title="Clean Code (2nd Ed)", total_copies=5),
    )
    assert edit_res.status_code == 200
    updated = edit_res.get_json()["book"]
    assert updated["title"] == "Clean Code (2nd Ed)"
    assert updated["total_copies"] == 5
    assert updated["available_copies"] == 5

    del_res = admin_client.delete("/api/books/BK-0001")
    assert del_res.status_code == 200
    assert admin_client.get("/api/books/BK-0001").status_code == 404


def test_search_books_across_all_fields(admin_client):
    admin_client.post("/api/books", json=_sample_book())
    admin_client.post(
        "/api/books",
        json=_sample_book(
            title="Designing Data-Intensive Applications",
            author="Martin Kleppmann",
            isbn="9781449373320",
            category="Distributed Systems",
            publisher="O'Reilly Media",
            publication_year=2017,
            total_copies=2,
        ),
    )

    assert admin_client.get("/api/books/search?q=BK-0002").get_json()["count"] == 1
    assert admin_client.get("/api/books/search?q=Clean").get_json()["count"] == 1
    assert admin_client.get("/api/books/search?q=Kleppmann").get_json()["count"] == 1
    assert admin_client.get("/api/books/search?q=9781449373320").get_json()["count"] == 1
    assert admin_client.get("/api/books/search?q=9780132350884").get_json()["count"] == 1
    assert admin_client.get("/api/books/search?q=Distributed").get_json()["count"] == 1


def test_issue_return_stock_overdue_fines_and_delete_protection(admin_client):
    admin_client.post("/api/books", json=_sample_book(total_copies=1))

    issue_dt = date.today() - timedelta(days=20)
    due_dt = issue_dt + timedelta(days=14)
    issue_res = admin_client.post(
        "/api/issue",
        json={
            "book_id": "BK-0001",
            "borrower_id": "STU-2026-001",
            "borrower_name": "Test Student",
            "issue_date": issue_dt.isoformat(),
        },
    )
    assert issue_res.status_code == 201
    tx = issue_res.get_json()["transaction"]
    assert tx["issue_id"] == "ISS-0001"
    assert tx["due_date"] == due_dt.isoformat()
    assert tx["is_overdue"] is True
    assert tx["overdue_days"] == 6

    book_after_issue = admin_client.get("/api/books/BK-0001").get_json()["book"]
    assert book_after_issue["available_copies"] == 0

    unavail_res = admin_client.post(
        "/api/issue",
        json={"book_id": "BK-0001", "borrower_id": "MEM-102", "borrower_name": "Bob Smith"},
    )
    assert unavail_res.status_code == 409

    assert admin_client.delete("/api/books/BK-0001").status_code == 409
    assert admin_client.put("/api/books/BK-0001", json=_sample_book(total_copies=0)).status_code == 400

    active_res = admin_client.get("/api/transactions/active?q=Student")
    assert active_res.status_code == 200
    assert active_res.get_json()["count"] == 1

    # Return 3 days late -> automatically creates a $3.00 fine
    return_dt = due_dt + timedelta(days=3)
    ret_res = admin_client.post(
        "/api/return",
        json={"issue_id": "ISS-0001", "return_date": return_dt.isoformat()},
    )
    assert ret_res.status_code == 200
    returned_tx = ret_res.get_json()["transaction"]
    assert returned_tx["status"] == "returned"
    assert returned_tx["overdue_days"] == 3
    assert returned_tx["fine"]["amount"] == 3.0

    # Prevent duplicate return
    assert admin_client.post("/api/return", json={"issue_id": "ISS-0001"}).status_code == 409
    assert admin_client.get("/api/books/BK-0001").get_json()["book"]["available_copies"] == 1

    # Partial then full fine payment
    fine_id = returned_tx["fine"]["fine_id"]
    excess = admin_client.post(f"/api/admin/fines/{fine_id}/pay", json={"amount": 10.0, "payment_method": "cash"})
    assert excess.status_code == 400

    partial = admin_client.post(
        f"/api/admin/fines/{fine_id}/pay",
        json={"amount": 1.5, "payment_method": "cash", "reference_note": "Desk #1"},
    )
    assert partial.status_code == 200
    assert partial.get_json()["fine"]["status"] == "partial"

    full = admin_client.post(
        f"/api/admin/fines/{fine_id}/pay",
        json={"amount": 1.5, "payment_method": "upi", "reference_note": "Desk #2"},
    )
    assert full.status_code == 200
    assert full.get_json()["fine"]["status"] == "paid"


def test_dashboard_inventory_most_issued_and_exports(admin_client):
    for idx in range(1, 7):
        admin_client.post(
            "/api/books",
            json=_sample_book(title=f"Book {idx}", isbn=f"978000000000{idx}", total_copies=5),
        )

    issue_plan = [("BK-0003", 4), ("BK-0001", 3), ("BK-0002", 2), ("BK-0004", 1), ("BK-0005", 1)]
    for book_id, times in issue_plan:
        for t in range(times):
            res = admin_client.post(
                "/api/issue",
                json={"book_id": book_id, "borrower_id": f"MEM-{book_id}-{t}", "borrower_name": f"Reader {t}"},
            )
            assert res.status_code == 201
            if book_id == "BK-0003" and t == 0:
                tx_id = res.get_json()["transaction"]["issue_id"]
                assert admin_client.post("/api/return", json={"issue_id": tx_id}).status_code == 200

    dash = admin_client.get("/api/dashboard/stats").get_json()
    assert dash["total_books"] == 6
    assert dash["total_copies"] == 30
    assert dash["issued_books"] == 10
    assert dash["available_copies"] == 20
    assert dash["total_students"] >= 1
    assert dash["total_cashiers"] >= 1
    assert "fine_summary" in dash
    assert dash["most_issued_books"][0]["book_id"] == "BK-0003"
    assert dash["most_issued_books"][0]["issue_count"] == 4

    inv = admin_client.get("/api/inventory").get_json()
    assert inv["summary"]["total_copies"] == 30
    assert inv["summary"]["issued_copies"] == 10
    assert inv["summary"]["available_copies"] == 20

    csv_res = admin_client.get("/api/reports/export?type=books&format=csv")
    assert csv_res.status_code == 200
    assert "BK-0001" in csv_res.get_data(as_text=True)

    json_res = admin_client.get("/api/reports/export?type=most_issued&format=json")
    assert json_res.status_code == 200
    assert json_res.get_json()["records"][0]["book_id"] == "BK-0003"

    assert admin_client.get("/api/reports/export?type=unknown").status_code == 400


# =====================================================================
# 4. ROLE-BASED PORTALS, RESERVATIONS & RBAC ENFORCEMENT
# =====================================================================


def test_rbac_portal_isolation_and_reservations(app, admin_client, cashier_client, student_client):
    # Admin adds 2 books
    admin_client.post("/api/books", json=_sample_book(total_copies=2))
    admin_client.post(
        "/api/books",
        json=_sample_book(title="Pragmatic Programmer", isbn="9780135957059", total_copies=1),
    )

    # Admin creates a new Cashier account
    c_res = admin_client.post(
        "/api/admin/cashiers",
        json={"full_name": "Desk Cashier 02", "email": "cashier02@libracore.local", "password": TEST_CASHIER_PW},
    )
    assert c_res.status_code == 201
    assert c_res.get_json()["user"]["role"] == "cashier"

    # Cashier permissions: CAN access cashier dashboard, search students, issue & return books
    assert cashier_client.get("/api/cashier/dashboard").status_code == 200
    students_res = cashier_client.get("/api/cashier/students?q=STU-2026-001")
    assert students_res.status_code == 200
    assert students_res.get_json()["count"] == 1
    assert cashier_client.post(
        "/api/issue",
        json={"book_id": "BK-0001", "borrower_id": "STU-2026-001", "borrower_name": "Test Student"},
    ).status_code == 201
    assert cashier_client.get("/api/cashier/activity").get_json()["total"] >= 1

    # Cashier CANNOT manage books, create cashiers, export admin reports, view admin logs/fines
    assert cashier_client.post("/api/books", json=_sample_book(isbn="9780201633610")).status_code == 403
    assert cashier_client.delete("/api/books/BK-0001").status_code == 403
    assert cashier_client.post(
        "/api/admin/cashiers",
        json={"full_name": "Rogue", "email": "rogue@libracore.local", "password": TEST_CASHIER_PW},
    ).status_code == 403
    assert cashier_client.get("/api/admin/users").status_code == 403
    assert cashier_client.get("/api/admin/fines").status_code == 403
    assert cashier_client.get("/api/reports/export?type=books").status_code == 403

    # Student permissions: CAN browse books, view own loans, reserve BK-0002 (NOT BK-0001 because already issued to student)
    assert student_client.get("/api/student/dashboard").get_json()["my_issued_count"] == 1
    assert student_client.post("/api/student/reservations", json={"book_id": "BK-0001"}).status_code == 409
    resv = student_client.post("/api/student/reservations", json={"book_id": "BK-0002"})
    assert resv.status_code == 201
    res_id = resv.get_json()["reservation"]["reservation_id"]

    # Student CANNOT see another student's loans/fines or hit Admin/Cashier endpoints
    cashier_client.post(
        "/api/issue",
        json={"book_id": "BK-0001", "borrower_id": "STU-OTHER", "borrower_name": "Other Person"},
    )
    my_loans = student_client.get("/api/student/loans").get_json()["loans"]
    assert all(l["borrower_id"] == "STU-2026-001" for l in my_loans)

    assert student_client.get("/api/admin/users").status_code == 403
    assert student_client.get("/api/cashier/dashboard").status_code == 403
    assert student_client.post(
        "/api/issue",
        json={"book_id": "BK-0002", "borrower_id": "STU-2026-001", "borrower_name": "Me"},
    ).status_code == 403
    assert student_client.post("/api/return", json={"issue_id": "ISS-0001"}).status_code == 403
    assert student_client.get("/api/transactions").status_code == 403

    # Student can update own profile display name & cancel own reservation
    prof = student_client.put("/api/student/profile", json={"full_name": "Updated Student Name"})
    assert prof.status_code == 200
    assert prof.get_json()["profile"]["full_name"] == "Updated Student Name"

    cancel = student_client.post(f"/api/student/reservations/{res_id}/cancel")
    assert cancel.status_code == 200
    assert cancel.get_json()["reservation"]["status"] == "cancelled"

    # Admin activity logs recorded everything
    logs = admin_client.get("/api/admin/activity-logs").get_json()
    assert logs["total"] >= 3


# =====================================================================
# 5. CSV MIGRATION & CLI IDEMPOTENCY
# =====================================================================


def test_csv_to_sqlite_migration_with_backup_and_reconciliation(tmp_path: Path):
    data_dir = tmp_path / "legacy_data"
    data_dir.mkdir(parents=True, exist_ok=True)

    with open(data_dir / "books.csv", "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=BOOKS_HEADERS)
        writer.writeheader()
        writer.writerow(
            {
                "book_id": "BK-0001",
                "title": "Legacy Systems",
                "author": "Ada Lovelace",
                "isbn": "9780131103627",
                "category": "Computer Science",
                "publisher": "MIT Press",
                "publication_year": "1999",
                "total_copies": "4",
                "available_copies": "99",  # intentionally wrong to verify reconciliation
            }
        )

    with open(data_dir / "transactions.csv", "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=TRANSACTIONS_HEADERS)
        writer.writeheader()
        writer.writerow(
            {
                "issue_id": "ISS-0001",
                "book_id": "BK-0001",
                "borrower_id": "MEM-1",
                "borrower_name": "Jane",
                "issue_date": "2026-01-01",
                "due_date": "2026-01-15",
                "return_date": "",
                "status": "issued",
            }
        )

    db = Database(data_dir=data_dir)
    report1 = migrate_csv_to_sqlite(data_dir, db)
    assert report1["books_migrated"] == 1
    assert report1["transactions_migrated"] == 1
    assert report1["db_books_total"] == 1
    assert report1["db_transactions_total"] == 1
    assert report1["verified"] is True
    assert list((data_dir / "backups").glob("books.csv.*.bak"))

    with db.connection() as conn:
        row = conn.execute("SELECT available_copies FROM books WHERE book_id = 'BK-0001'").fetchone()
        assert row["available_copies"] == 3  # 4 total - 1 active issued

    # Re-running migration skips duplicates cleanly
    report2 = migrate_csv_to_sqlite(data_dir, db)
    assert report2["books_migrated"] == 0
    assert report2["books_skipped"] == 1
    assert report2["transactions_migrated"] == 0
    assert report2["transactions_skipped"] == 1


def test_cli_seed_users_is_idempotent(tmp_path: Path):
    data_dir = tmp_path / "cli_data"
    cmd = [
        sys.executable,
        "-m",
        "backend.cli",
        "--data-dir",
        str(data_dir),
        "seed-users",
        "--admin-password",
        TEST_ADMIN_PW,
        "--cashier-password",
        TEST_CASHIER_PW,
        "--student-password",
        TEST_STUDENT_PW,
    ]
    run1 = subprocess.run(cmd, cwd=str(PROJECT_ROOT), capture_output=True, text=True, check=False)
    assert run1.returncode == 0, run1.stderr
    assert "CREATED" in run1.stdout

    run2 = subprocess.run(cmd, cwd=str(PROJECT_ROOT), capture_output=True, text=True, check=False)
    assert run2.returncode == 0, run2.stderr
    assert "ALREADY EXISTS (skipped)" in run2.stdout
