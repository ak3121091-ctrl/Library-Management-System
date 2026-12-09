"""Comprehensive automated test suite for LibraCore 2.0 Library Management System."""

from __future__ import annotations

import csv
import logging
import os
import subprocess
import sys
import zipfile
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app import create_app  # noqa: E402
from backend.cli import build_distributable_zip  # noqa: E402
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


# =====================================================================
# 6. CLI PASSWORD RESET, ENV SYNC, LOGGING, PROXIES, CORS & PACKAGING
# =====================================================================


def test_cli_reset_password_and_env_sync_preserves_users_and_history(tmp_path: Path):
    data_dir = tmp_path / "cli_reset_data"
    seed_cmd = [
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
    assert subprocess.run(seed_cmd, cwd=str(PROJECT_ROOT), capture_output=True, text=True).returncode == 0

    # Record user IDs & initial activity count before CLI reset
    db = Database(data_dir=data_dir)
    with db.connection() as conn:
        before_ids = {
            r["email"]: r["id"]
            for r in conn.execute("SELECT id, email FROM users ORDER BY id").fetchall()
        }
        before_logs = conn.execute("SELECT COUNT(*) FROM activity_logs").fetchone()[0]

    # Reject weak password via CLI
    weak_cmd = [
        sys.executable,
        "-m",
        "backend.cli",
        "--data-dir",
        str(data_dir),
        "reset-password",
        "--identifier",
        "admin@libracore.local",
        "--password",
        "weak",
    ]
    weak_run = subprocess.run(weak_cmd, cwd=str(PROJECT_ROOT), capture_output=True, text=True)
    assert weak_run.returncode != 0

    # Reset Admin by email, Cashier by user_code, and Student via env var
    env_with_pw = os.environ.copy()
    env_with_pw["LIBRACORE_STUDENT_TEMP_TEST"] = NEW_STRONG_PW

    for ident, extra in [
        ("admin@libracore.local", ["--password", NEW_STRONG_PW]),
        ("CSH-0001", ["--password", NEW_STRONG_PW]),
        ("student01@libracore.local", ["--password-env", "LIBRACORE_STUDENT_TEMP_TEST"]),
    ]:
        reset_cmd = [
            sys.executable,
            "-m",
            "backend.cli",
            "--data-dir",
            str(data_dir),
            "reset-password",
            "--identifier",
            ident,
            *extra,
        ]
        res = subprocess.run(reset_cmd, cwd=str(PROJECT_ROOT), capture_output=True, text=True, env=env_with_pw)
        assert res.returncode == 0, res.stderr
        assert NEW_STRONG_PW not in res.stdout
        assert NEW_STRONG_PW not in res.stderr
        assert "must_change_password=True" in res.stdout

    # Sync all 3 accounts from env vars and verify existing IDs & activity logs preserved
    sync_env = os.environ.copy()
    sync_env["LIBRACORE_ADMIN_PASSWORD"] = "SyncAdmin#2026!"
    sync_env["LIBRACORE_CASHIER_PASSWORD"] = "SyncCashier#2026!"
    sync_env["LIBRACORE_STUDENT_PASSWORD"] = "SyncStudent#2026!"
    sync_cmd = [
        sys.executable,
        "-m",
        "backend.cli",
        "--data-dir",
        str(data_dir),
        "sync-env-passwords",
    ]
    sync_res = subprocess.run(sync_cmd, cwd=str(PROJECT_ROOT), capture_output=True, text=True, env=sync_env)
    assert sync_res.returncode == 0, sync_res.stderr
    assert "SyncAdmin#2026!" not in sync_res.stdout

    with db.connection() as conn:
        rows = conn.execute("SELECT id, email, password_hash, must_change_password FROM users").fetchall()
        after_ids = {r["email"]: r["id"] for r in rows}
        assert after_ids == before_ids
        assert all(r["must_change_password"] == 1 for r in rows)
        assert all(r["password_hash"].startswith(("scrypt:", "pbkdf2:")) for r in rows)
        after_logs = conn.execute("SELECT COUNT(*) FROM activity_logs").fetchone()[0]
        assert after_logs > before_logs

    # Confirm updated password logs in and requires rotation on first login
    flask_app = create_app(data_dir=data_dir)
    c = CsrfClient(flask_app.test_client())
    assert c.login("admin@libracore.local", "SyncAdmin#2026!").status_code == 200
    assert c.get("/api/books").status_code == 403
    rot = c.post(
        "/api/auth/change-password",
        json={
            "current_password": "SyncAdmin#2026!",
            "new_password": "FinalAdmin#2026!",
            "confirm_password": "FinalAdmin#2026!",
        },
    )
    assert rot.status_code == 200
    assert rot.get_json()["user"]["must_change_password"] is False
    c.csrf_token = rot.get_json()["csrf_token"]
    assert c.get("/api/books").status_code == 200


def test_password_reset_token_never_logged_in_production_and_uses_smtp_when_configured(
    tmp_path: Path, monkeypatch, caplog
):
    data_dir = tmp_path / "mailer_data"
    flask_app = create_app(data_dir=data_dir)
    auth: AuthService = flask_app.extensions["auth_service"]
    auth.create_staff_account(
        full_name="Mail User",
        email="mailuser@libracore.local",
        password=TEST_STUDENT_PW,
        role="student",
        must_change_password=False,
        student_id="STU-MAIL-1",
    )

    # 1. Production mode without SMTP must NEVER log the raw token
    monkeypatch.setenv("LIBRACORE_ENV", "production")
    monkeypatch.delenv("LIBRACORE_SMTP_HOST", raising=False)
    caplog.clear()
    with caplog.at_level(logging.DEBUG):
        prod_token = auth.create_reset_token("mailuser@libracore.local", ip_address="127.0.0.1")
    assert prod_token
    combined_prod_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert prod_token not in combined_prod_logs
    assert "suppressed in production" in combined_prod_logs

    # 2. When SMTP is configured, send email via SMTP and do NOT log raw token
    monkeypatch.setenv("LIBRACORE_SMTP_HOST", "smtp.example.local")
    monkeypatch.setenv("LIBRACORE_SMTP_PORT", "587")
    monkeypatch.setenv("LIBRACORE_SMTP_FROM", "library@example.local")
    smtp_instance = MagicMock()
    smtp_cm = MagicMock()
    smtp_cm.__enter__.return_value = smtp_instance
    caplog.clear()
    with patch("backend.utils.mailer.smtplib.SMTP", return_value=smtp_cm) as smtp_cls:
        with caplog.at_level(logging.DEBUG):
            smtp_token = auth.create_reset_token("mailuser@libracore.local", ip_address="127.0.0.1")
    assert smtp_token
    smtp_cls.assert_called_once_with("smtp.example.local", 587, timeout=10)
    smtp_instance.starttls.assert_called_once()
    smtp_instance.send_message.assert_called_once()
    sent_msg = smtp_instance.send_message.call_args[0][0]
    assert smtp_token in sent_msg.get_content()
    combined_smtp_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert smtp_token not in combined_smtp_logs

    # 3. Development mode without SMTP clearly marks dev-only log
    monkeypatch.setenv("LIBRACORE_ENV", "development")
    monkeypatch.delenv("LIBRACORE_SMTP_HOST", raising=False)
    caplog.clear()
    with caplog.at_level(logging.INFO):
        dev_token = auth.create_reset_token("mailuser@libracore.local", ip_address="127.0.0.1")
    assert dev_token
    combined_dev_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "[DEV ONLY" in combined_dev_logs
    assert dev_token in combined_dev_logs


def test_trusted_proxy_ip_handling_and_spoof_protection(tmp_path: Path, monkeypatch):
    # 1. Default (no trusted proxies): arbitrary X-Forwarded-For is ignored
    monkeypatch.delenv("LIBRACORE_TRUSTED_PROXIES", raising=False)
    app_untrusted = create_app(data_dir=tmp_path / "untrusted")
    app_untrusted.extensions["auth_service"].create_staff_account(
        full_name="Proxy Test",
        email="proxy@libracore.local",
        password=TEST_STUDENT_PW,
        role="student",
        must_change_password=False,
        student_id="STU-PRX-1",
    )
    client_u = app_untrusted.test_client()
    client_u.post(
        "/api/auth/login",
        json={"identifier": "proxy@libracore.local", "password": TEST_STUDENT_PW},
        headers={"X-Forwarded-For": "203.0.113.99"},
    )
    with app_untrusted.extensions["db"].connection() as conn:
        ip_logged = conn.execute(
            "SELECT ip_address FROM activity_logs WHERE action = 'USER_LOGIN' ORDER BY id DESC LIMIT 1"
        ).fetchone()["ip_address"]
    assert ip_logged == "127.0.0.1"

    # 2. Explicitly configured trusted proxy honors X-Forwarded-For (right-to-left untrusted hop)
    monkeypatch.setenv("LIBRACORE_TRUSTED_PROXIES", "127.0.0.1, 10.0.0.0/8")
    app_trusted = create_app(data_dir=tmp_path / "trusted")
    app_trusted.extensions["auth_service"].create_staff_account(
        full_name="Proxy Test 2",
        email="proxy2@libracore.local",
        password=TEST_STUDENT_PW,
        role="student",
        must_change_password=False,
        student_id="STU-PRX-2",
    )
    client_t = app_trusted.test_client()
    client_t.post(
        "/api/auth/login",
        json={"identifier": "proxy2@libracore.local", "password": TEST_STUDENT_PW},
        headers={"X-Forwarded-For": "198.51.100.42, 10.0.0.5"},
    )
    with app_trusted.extensions["db"].connection() as conn:
        ip_logged_t = conn.execute(
            "SELECT ip_address FROM activity_logs WHERE action = 'USER_LOGIN' ORDER BY id DESC LIMIT 1"
        ).fetchone()["ip_address"]
    assert ip_logged_t == "198.51.100.42"


def test_cors_allowlist_and_production_secure_cookie_and_csrf(tmp_path: Path, monkeypatch):
    # Default: no origins allowed, no reflection of arbitrary Origin
    monkeypatch.delenv("LIBRACORE_CORS_ALLOWED_ORIGINS", raising=False)
    monkeypatch.setenv("LIBRACORE_ENV", "production")
    prod_app = create_app(data_dir=tmp_path / "prod")
    assert prod_app.config["SESSION_COOKIE_SECURE"] is True

    prod_app.extensions["auth_service"].create_staff_account(
        full_name="Prod Admin",
        email="admin@libracore.local",
        password=TEST_ADMIN_PW,
        role="admin",
        must_change_password=False,
    )
    raw = prod_app.test_client()
    evil_get = raw.get("/api/health", headers={"Origin": "https://evil.example"})
    assert "Access-Control-Allow-Origin" not in evil_get.headers
    assert "Access-Control-Allow-Credentials" not in evil_get.headers
    evil_opt = raw.open("/api/books", method="OPTIONS", headers={"Origin": "https://evil.example"})
    assert evil_opt.status_code == 403

    # Session cookie carries Secure flag in production
    login_res = raw.post(
        "/api/auth/login",
        json={"identifier": "admin@libracore.local", "password": TEST_ADMIN_PW},
    )
    assert login_res.status_code == 200
    cookie_header = ";".join(login_res.headers.getlist("Set-Cookie"))
    assert "HttpOnly" in cookie_header
    assert "Secure" in cookie_header

    # CSRF check fails when X-CSRF-Token omitted on mutating endpoints
    assert raw.post("/api/books", json=_sample_book()).status_code == 403
    assert raw.post("/api/auth/logout", json={}).status_code == 403

    # Explicit CORS allowlist only allows listed origins
    monkeypatch.setenv("LIBRACORE_CORS_ALLOWED_ORIGINS", "https://portal.libracore.edu")
    cors_app = create_app(data_dir=tmp_path / "cors")
    cors_raw = cors_app.test_client()
    ok_res = cors_raw.get("/api/health", headers={"Origin": "https://portal.libracore.edu"})
    assert ok_res.headers.get("Access-Control-Allow-Origin") == "https://portal.libracore.edu"
    assert ok_res.headers.get("Access-Control-Allow-Credentials") == "true"
    blocked_res = cors_raw.get("/api/health", headers={"Origin": "https://attacker.example"})
    assert "Access-Control-Allow-Origin" not in blocked_res.headers


def test_distributable_zip_excludes_sensitive_and_runtime_files(tmp_path: Path):
    src = tmp_path / "repo"
    (src / "backend" / "data" / "backups").mkdir(parents=True)
    (src / "backend" / "__pycache__").mkdir(parents=True)
    (src / "backend" / "pycache").mkdir(parents=True)
    (src / ".git").mkdir()
    (src / ".venv").mkdir()
    (src / ".pytest_cache").mkdir()

    # Files that MUST be included
    (src / "backend" / "app.py").write_text("# app", encoding="utf-8")
    (src / ".env.example").write_text("LIBRACORE_ENV=development", encoding="utf-8")
    (src / ".gitignore").write_text(".env\n", encoding="utf-8")

    # Files that MUST be excluded
    (src / ".git" / "config").write_text("git", encoding="utf-8")
    (src / ".venv" / "pyvenv.cfg").write_text("venv", encoding="utf-8")
    (src / ".pytest_cache" / "README.md").write_text("cache", encoding="utf-8")
    (src / "backend" / "__pycache__" / "app.cpython-312.pyc").write_bytes(b"pyc")
    (src / "backend" / "pycache" / "junk.txt").write_text("junk", encoding="utf-8")
    (src / ".env").write_text("LIBRACORE_ADMIN_PASSWORD=secret", encoding="utf-8")
    (src / "backend" / "data" / ".secret_key").write_text("secret", encoding="utf-8")
    (src / "backend" / "data" / "libracore.db").write_bytes(b"sqlite")
    (src / "backend" / "data" / "libracore.db-wal").write_bytes(b"wal")
    (src / "backend" / "data" / "libracore.db.backup").write_bytes(b"backup")
    (src / "backend" / "data" / "backups" / "books.csv.bak").write_text("bak", encoding="utf-8")

    out_zip = tmp_path / "dist" / "libracore-test.zip"
    build_distributable_zip(src, out_zip)

    with zipfile.ZipFile(out_zip, "r") as zf:
        names = set(zf.namelist())

    assert names == {".env.example", ".gitignore", "backend/app.py"}


def test_registration_generates_permanent_student_id(app, anon_client):
    response = anon_client.raw.post(
        "/api/auth/register",
        json={
            "full_name": "Generated ID Student",
            "email": "generated-id@uni.edu",
            "password": TEST_STUDENT_PW,
            "confirm_password": TEST_STUDENT_PW,
            "terms_accepted": True,
        },
    )
    assert response.status_code == 201
    user = response.get_json()["user"]
    assert user["student_id"].startswith(f"STU-{date.today().year}-")
    assert user["student_id"] == f"STU-{date.today().year}-0002"


def test_staff_snapshots_and_lost_book_reconciliation(admin_client, cashier_client):
    admin_client.post("/api/books", json=_sample_book(total_copies=2))
    issued = cashier_client.post(
        "/api/issue",
        json={"book_id": "BK-0001", "borrower_id": "STU-2026-001", "borrower_name": "Typed Wrong Name"},
    )
    assert issued.status_code == 201
    tx = issued.get_json()["transaction"]
    assert tx["borrower_name"] == "Test Student"
    assert tx["issued_by_name"] == "Test Cashier"
    assert tx["issued_by_code"] == "CSH-0001"

    lost = cashier_client.post(f"/api/transactions/{tx['issue_id']}/lost", json={})
    assert lost.status_code == 200
    lost_tx = lost.get_json()["transaction"]
    assert lost_tx["is_lost"] is True
    assert lost_tx["effective_status"] == "lost"
    assert lost_tx["lost_by_name"] == "Test Cashier"

    book_after_loss = admin_client.get("/api/books/BK-0001").get_json()["book"]
    assert book_after_loss["total_copies"] == 1
    assert book_after_loss["available_copies"] == 1

    found = cashier_client.post("/api/return", json={"issue_id": tx["issue_id"]})
    assert found.status_code == 200
    found_tx = found.get_json()["transaction"]
    assert found_tx["status"] == "returned"
    assert found_tx["returned_to_name"] == "Test Cashier"
    assert found_tx["returned_to_code"] == "CSH-0001"
    book_after_found = admin_client.get("/api/books/BK-0001").get_json()["book"]
    assert book_after_found["total_copies"] == 2
    assert book_after_found["available_copies"] == 2


def test_digital_reader_requires_active_issue_and_saves_learning_data(admin_client, cashier_client, student_client):
    from io import BytesIO

    admin_client.post("/api/books", json=_sample_book(total_copies=2))
    text = (
        "Distributed architecture improves system reliability through independent components.\n\n"
        "Concurrency management prevents conflicting operations during simultaneous requests.\n\n"
        "Observability combines metrics logging tracing and diagnostics for modern services.\n\n"
        "Authentication verifies identity before authorization grants resource permissions.\n\n"
        "Transactional consistency protects records during important database updates.\n\n"
        + ("Reliable systems preserve state across failures and coordinate independent services. " * 80)
    )
    upload = admin_client.post(
        "/api/admin/digital-books/BK-0001",
        data={"file": (BytesIO(text.encode("utf-8")), "systems-notes.txt")},
        content_type="multipart/form-data",
    )
    assert upload.status_code == 201

    # Digital content is not readable until the student has an active physical issue.
    assert student_client.get("/api/student/reading/BK-0001/page?page=1").status_code == 404
    issued = cashier_client.post(
        "/api/issue",
        json={"book_id": "BK-0001", "borrower_id": "STU-2026-001", "borrower_name": "Test Student"},
    )
    assert issued.status_code == 201

    books = student_client.get("/api/student/reading/books").get_json()["books"]
    assert books[0]["has_digital"] == 1
    page = student_client.get("/api/student/reading/BK-0001/page?page=1").get_json()
    assert "Distributed architecture" in page["text"]

    # The server must not trust a forged client page count to unlock the quiz early.
    spoofed_progress = student_client.post(
        "/api/student/reading/BK-0001/progress",
        json={"page": 1, "total_pages": 1},
    )
    assert spoofed_progress.status_code == 200
    spoofed_data = spoofed_progress.get_json()["progress"]
    assert spoofed_data["total_pages"] == page["total_pages"]
    assert spoofed_data["progress_pct"] < 100
    assert spoofed_data["completed"] is False

    progress = student_client.post(
        "/api/student/reading/BK-0001/progress",
        json={"page": page["total_pages"], "total_pages": 1},
    )
    assert progress.status_code == 200
    assert progress.get_json()["progress"]["completed"] is True

    annotation = student_client.post(
        "/api/student/reading/BK-0001/annotations",
        json={"kind": "highlight", "page_number": 1, "selected_text": "Distributed architecture"},
    )
    assert annotation.status_code == 201

    quiz = student_client.get("/api/student/reading/BK-0001/quiz")
    assert quiz.status_code == 200
    quiz_data = quiz.get_json()["quiz"]
    submitted = student_client.post(
        f"/api/student/reading/BK-0001/quiz/{quiz_data['quiz_id']}/submit",
        json={"answers": [question["options"][0] for question in quiz_data["questions"]]},
    )
    assert submitted.status_code == 200
    assert submitted.get_json()["result"]["total_questions"] >= 3


def test_epub_nested_opf_and_case_insensitive_book_id_reading(admin_client, cashier_client, student_client):
    from io import BytesIO

    admin_client.post("/api/books", json=_sample_book(total_copies=2))

    epub_buf = BytesIO()
    with zipfile.ZipFile(epub_buf, "w") as zf:
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container version="1.0"><rootfiles>'
            '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
            "</rootfiles></container>",
        )
        zf.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0"?><package><manifest>'
            '<item id="ch1" href="Text/chapter%201.xhtml#start" media-type="application/xhtml+xml"/>'
            "</manifest><spine><itemref idref=\"ch1\"/></spine></package>",
        )
        zf.writestr(
            "OEBPS/Text/chapter 1.xhtml",
            "<html><body>"
            "<p>Structured modularity enables independent verification across distributed software components during development.</p>"
            "<p>Deterministic regression checks catch platform specific path errors before production deployment.</p>"
            "<p>Persistent annotations keep student study notes synchronized with each digital reading page.</p>"
            "<p>Transactional consistency protects records during important database updates and concurrent circulation operations.</p>"
            "</body></html>",
        )
    epub_buf.seek(0)

    upload = admin_client.post(
        "/api/admin/digital-books/bk-0001",
        data={"file": (epub_buf, "handbook.epub")},
        content_type="multipart/form-data",
    )
    assert upload.status_code == 201
    assert upload.get_json()["digital_book"]["book_id"] == "BK-0001"

    issued = cashier_client.post(
        "/api/issue",
        json={"book_id": "BK-0001", "borrower_id": "STU-2026-001", "borrower_name": "Test Student"},
    )
    assert issued.status_code == 201

    page = student_client.get("/api/student/reading/bk-0001/page?page=1")
    assert page.status_code == 200
    assert "Structured modularity" in page.get_json()["text"]

    progress = student_client.post("/api/student/reading/bk-0001/progress", json={"page": 1})
    assert progress.status_code == 200
    assert progress.get_json()["progress"]["completed"] is True

    note = student_client.post(
        "/api/student/reading/bk-0001/annotations",
        json={"kind": "note", "page_number": 1, "note_text": "Key concept"},
    )
    assert note.status_code == 201

    quiz = student_client.get("/api/student/reading/bk-0001/quiz")
    assert quiz.status_code == 200
    quiz_data = quiz.get_json()["quiz"]
    submitted = student_client.post(
        f"/api/student/reading/bk-0001/quiz/{quiz_data['quiz_id']}/submit",
        json={"answers": [q["options"][0] for q in quiz_data["questions"]]},
    )
    assert submitted.status_code == 200


def test_pwa_endpoints_and_api_no_store_headers(anon_client, student_client):
    manifest = anon_client.get("/manifest.json")
    assert manifest.status_code == 200
    manifest_data = manifest.get_json()
    assert manifest_data["display"] == "standalone"
    assert manifest_data["start_url"] == "/app"

    sw = anon_client.get("/sw.js")
    assert sw.status_code == 200
    assert sw.headers.get("Service-Worker-Allowed") == "/"
    assert "no-cache" in (sw.headers.get("Cache-Control") or "")

    offline = anon_client.get("/offline.html")
    assert offline.status_code == 200
    assert b"Offline" in offline.data

    assert anon_client.get("/assets/icons/icon-192.png").status_code == 200
    assert anon_client.get("/assets/icons/apple-touch-icon.png").status_code == 200

    health = anon_client.get("/api/health")
    assert health.status_code == 200
    assert "no-store" in (health.headers.get("Cache-Control") or "")
    assert "camera=(self)" in (health.headers.get("Permissions-Policy") or "")

    notif_unauth = anon_client.get("/api/notifications")
    assert notif_unauth.status_code == 401
    notif_stu = student_client.get("/api/notifications")
    assert notif_stu.status_code == 200
    assert "notifications" in notif_stu.get_json()


def test_reading_preferences_multidevice_sync_hub_and_notifications(admin_client, cashier_client, student_client):
    from io import BytesIO

    admin_client.post("/api/books", json=_sample_book(total_copies=2))
    text = (
        "Distributed systems coordinate independent processes across networks cleanly.\n\n"
        "Synchronization preserves reading position across mobile phones tablets and desktops.\n\n"
        "Deterministic revision quizzes verify comprehension after completing digital editions.\n\n"
        "Bookmarks highlights and study notes remain linked to the student account.\n\n"
        + ("Consistent state synchronization keeps multi-device workflows reliable. " * 60)
    )
    upload = admin_client.post(
        "/api/admin/digital-books/BK-0001",
        data={"file": (BytesIO(text.encode("utf-8")), "sync-guide.txt")},
        content_type="multipart/form-data",
    )
    assert upload.status_code == 201

    assert cashier_client.post(
        "/api/issue",
        json={"book_id": "BK-0001", "borrower_id": "STU-2026-001", "borrower_name": "Test Student"},
    ).status_code == 201

    # Preferences sync
    pref_res = student_client.put(
        "/api/student/reading/preferences",
        json={"font_size": 20, "line_height": 2.0, "reader_theme": "sepia", "spread_mode": "single"},
    )
    assert pref_res.status_code == 200
    assert pref_res.get_json()["preferences"]["reader_theme"] == "sepia"
    assert student_client.get("/api/student/reading/preferences").get_json()["preferences"]["font_size"] == 20

    # Multi-device progress sync & stale timestamp guard
    page1 = student_client.get("/api/student/reading/BK-0001/page?page=1").get_json()
    total = page1["total_pages"]
    sync_new = student_client.post(
        "/api/student/reading/BK-0001/progress",
        json={"page": total, "device_label": "iPhone", "client_updated_at": "2026-12-10T10:00:00Z", "force": True},
    )
    assert sync_new.status_code == 200
    assert sync_new.get_json()["progress"]["device_label"] == "iPhone"

    sync_stale = student_client.post(
        "/api/student/reading/BK-0001/progress",
        json={"page": 1, "device_label": "Old Tab", "client_updated_at": "2026-12-10T09:00:00Z", "force": False},
    )
    assert sync_stale.status_code == 200
    assert sync_stale.get_json()["progress"]["stale_ignored"] is True
    assert sync_stale.get_json()["progress"]["last_page"] == total

    # Annotations create, list across hub, and delete
    ann = student_client.post(
        "/api/student/reading/BK-0001/annotations",
        json={"kind": "bookmark", "page_number": 1},
    )
    assert ann.status_code == 201
    ann_id = ann.get_json()["annotation"]["id"]
    hub_bm = student_client.get("/api/student/reading/annotations?kind=bookmark").get_json()["annotations"]
    assert len(hub_bm) == 1
    assert student_client.delete(f"/api/student/reading/BK-0001/annotations/{ann_id}").status_code == 200

    # History, overview, quizzes, and dashboard reading_activity + lost_books
    assert student_client.get("/api/student/reading/history").status_code == 200
    assert student_client.get("/api/student/reading/overview").get_json()["completed_books"] == 1
    assert student_client.get("/api/student/reading/quizzes").get_json()["eligible_books"][0]["book_id"] == "BK-0001"

    dash = admin_client.get("/api/dashboard/stats").get_json()
    assert dash["lost_books"] == 0
    assert dash["reading_activity"]["digital_books_count"] == 1
    assert dash["reading_activity"]["active_readers_count"] == 1
    assert admin_client.get("/api/notifications").status_code == 200

    # RBAC check: cashier/admin blocked from student reading hub
    assert cashier_client.get("/api/student/reading/overview").status_code == 403
    assert admin_client.get("/api/student/reading/preferences").status_code == 403


def test_additive_database_upgrade_preserves_existing_rows(tmp_path: Path):
    import sqlite3

    data_dir = tmp_path / "legacy_data"
    data_dir.mkdir(parents=True)
    db_path = data_dir / "libracore.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_code TEXT NOT NULL UNIQUE,
            full_name TEXT NOT NULL, username TEXT NOT NULL UNIQUE, email TEXT NOT NULL UNIQUE,
            student_id TEXT UNIQUE, role TEXT NOT NULL, password_hash TEXT NOT NULL,
            must_change_password INTEGER NOT NULL DEFAULT 0, is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE books (
            book_id TEXT PRIMARY KEY, title TEXT NOT NULL, author TEXT NOT NULL,
            isbn TEXT NOT NULL, norm_isbn TEXT NOT NULL UNIQUE, category TEXT NOT NULL,
            publisher TEXT NOT NULL, publication_year INTEGER NOT NULL,
            total_copies INTEGER NOT NULL, available_copies INTEGER NOT NULL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE transactions (
            issue_id TEXT PRIMARY KEY, book_id TEXT NOT NULL, book_fk TEXT,
            book_title_snapshot TEXT NOT NULL DEFAULT '', book_author_snapshot TEXT NOT NULL DEFAULT '',
            user_id INTEGER, borrower_id TEXT NOT NULL, borrower_name TEXT NOT NULL,
            issued_by_user_id INTEGER, returned_to_user_id INTEGER,
            issue_date TEXT NOT NULL, due_date TEXT NOT NULL, return_date TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE reading_progress (
            user_id INTEGER NOT NULL, book_id TEXT NOT NULL,
            last_page INTEGER NOT NULL DEFAULT 1, total_pages INTEGER NOT NULL DEFAULT 1,
            progress_pct REAL NOT NULL DEFAULT 0, started_at TEXT NOT NULL,
            last_read_at TEXT NOT NULL, completed_at TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(user_id, book_id)
        );
        INSERT INTO books VALUES ('BK-0001','Legacy Title','Author','9780132350884','9780132350884','CS','Pub',2020,3,3,'t','t');
        """
    )
    conn.commit()
    conn.close()

    upgraded_db = Database(data_dir=data_dir)
    with upgraded_db.connection() as c:
        books_count = c.execute("SELECT COUNT(*) FROM books WHERE book_id='BK-0001'").fetchone()[0]
        prog_cols = {r[1] for r in c.execute("PRAGMA table_info(reading_progress)").fetchall()}
        pref_exists = c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='reading_preferences'").fetchone()
    assert books_count == 1
    assert "device_label" in prog_cols
    assert "client_updated_at" in prog_cols
    assert pref_exists is not None
