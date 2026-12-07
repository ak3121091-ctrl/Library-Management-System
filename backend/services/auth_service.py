"""Authentication, registration, password management, and login throttling."""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

from werkzeug.security import check_password_hash, generate_password_hash

from backend.database import Database, utc_now_iso
from backend.services.activity_service import record_activity_conn
from backend.services.exceptions import ConflictError, NotFoundError, ServiceError, ValidationError
from backend.utils.mailer import deliver_password_reset_token

logger = logging.getLogger(__name__)

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
STUDENT_ID_REGEX = re.compile(r"^[A-Za-z0-9_-]{3,40}$")
ROLE_PREFIX = {"admin": "ADM", "cashier": "CSH", "student": "STU"}


def sanitize_user(row: Any) -> Dict[str, Any]:
    """Return a public user dictionary without password_hash."""
    return {
        "id": row["id"],
        "user_code": row["user_code"],
        "full_name": row["full_name"],
        "username": row["username"],
        "email": row["email"],
        "student_id": row["student_id"],
        "role": row["role"],
        "must_change_password": bool(row["must_change_password"]),
        "is_active": bool(row["is_active"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def validate_password_strength(password: str, field_name: str = "password") -> None:
    """Enforce strong password rules (min 8 chars, upper, lower, digit, symbol)."""
    if not isinstance(password, str) or len(password) < 8:
        raise ValidationError(
            "Password must be at least 8 characters long.",
            errors={field_name: "Minimum 8 characters required."},
        )
    if len(password) > 128:
        raise ValidationError(
            "Password must be 128 characters or fewer.",
            errors={field_name: "Maximum 128 characters allowed."},
        )
    has_upper = any(c.isupper() for c in password)
    has_lower = any(c.islower() for c in password)
    has_digit = any(c.isdigit() for c in password)
    has_symbol = any(not c.isalnum() for c in password)
    if not (has_upper and has_lower and has_digit and has_symbol):
        raise ValidationError(
            "Password must include uppercase, lowercase, number, and special character.",
            errors={
                field_name: "Include uppercase, lowercase, number, and special character."
            },
        )


class LoginThrottle:
    """Thread-safe in-memory rate limiter for failed login attempts."""

    def __init__(self, max_attempts: int = 5, window_seconds: int = 300, lock_seconds: int = 120) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self.lock_seconds = lock_seconds
        self._failures: Dict[str, list[float]] = {}
        self._locked_until: Dict[str, float] = {}
        self._lock = threading.Lock()

    def _keys(self, identifier: str, ip_address: str) -> Tuple[str, str]:
        ident = (identifier or "").strip().lower()
        ip = (ip_address or "unknown").strip()
        return f"acct:{ip}:{ident}", f"ip:{ip}"

    def check(self, identifier: str, ip_address: str) -> None:
        now = time.monotonic()
        with self._lock:
            for key in self._keys(identifier, ip_address):
                until = self._locked_until.get(key, 0.0)
                if until > now:
                    retry = int(until - now) + 1
                    raise ServiceError(
                        f"Too many failed login attempts. Try again in {retry} seconds.",
                        status_code=429,
                    )

    def record_failure(self, identifier: str, ip_address: str) -> None:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        acct_key, ip_key = self._keys(identifier, ip_address)
        with self._lock:
            # Account+IP limit
            attempts = [ts for ts in self._failures.get(acct_key, []) if ts >= cutoff]
            attempts.append(now)
            self._failures[acct_key] = attempts
            if len(attempts) >= self.max_attempts:
                self._locked_until[acct_key] = now + self.lock_seconds

            # Broad IP limit (higher threshold to protect against enumeration)
            ip_attempts = [ts for ts in self._failures.get(ip_key, []) if ts >= cutoff]
            ip_attempts.append(now)
            self._failures[ip_key] = ip_attempts
            if len(ip_attempts) >= self.max_attempts * 3:
                self._locked_until[ip_key] = now + self.lock_seconds

    def clear(self, identifier: str, ip_address: str) -> None:
        acct_key, _ = self._keys(identifier, ip_address)
        with self._lock:
            self._failures.pop(acct_key, None)
            self._locked_until.pop(acct_key, None)


class AuthService:
    """Manages user authentication, student sign-up, cashier creation, and password resets."""

    def __init__(self, db: Database, throttle: Optional[LoginThrottle] = None) -> None:
        self.db = db
        self.throttle = throttle or LoginThrottle()

    @staticmethod
    def _next_user_code(conn: Any, role: str) -> str:
        prefix = ROLE_PREFIX[role]
        rows = conn.execute(
            "SELECT user_code FROM users WHERE user_code LIKE ?",
            (f"{prefix}-%",),
        ).fetchall()
        max_num = 0
        for r in rows:
            parts = str(r["user_code"]).split("-")
            if len(parts) == 2 and parts[1].isdigit():
                max_num = max(max_num, int(parts[1]))
        return f"{prefix}-{max_num + 1:04d}"

    @staticmethod
    def _next_student_id(conn: Any) -> str:
        year = datetime.now(timezone.utc).year
        prefix = f"STU-{year}-"
        rows = conn.execute(
            "SELECT student_id FROM users WHERE role = 'student' AND student_id LIKE ?",
            (f"{prefix}%",),
        ).fetchall()
        max_num = 0
        for row in rows:
            value = str(row["student_id"] or "")
            suffix = value[len(prefix):] if value.startswith(prefix) else ""
            if suffix.isdigit():
                max_num = max(max_num, int(suffix))
        return f"{prefix}{max_num + 1:04d}"

    def get_user_by_id(self, user_id: int) -> Optional[Dict[str, Any]]:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return sanitize_user(row) if row else None

    def register_student(self, payload: Dict[str, Any], ip_address: str = "") -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValidationError("Request body must be a valid JSON object.")

        # Block role escalation attempts explicitly
        requested_role = payload.get("role")
        if requested_role is not None and str(requested_role).strip().lower() != "student":
            raise ServiceError(
                "Public registration is only permitted for Student accounts.",
                status_code=403,
            )

        full_name = str(payload.get("full_name", "")).strip()
        email = str(payload.get("email", "")).strip().lower()
        requested_student_id = str(payload.get("student_id", "")).strip().upper()
        password = str(payload.get("password", ""))
        confirm_password = str(payload.get("confirm_password", ""))
        terms_accepted = bool(payload.get("terms_accepted"))

        errors: Dict[str, str] = {}
        if not full_name or len(full_name) < 2:
            errors["full_name"] = "Full name is required (at least 2 characters)."
        elif len(full_name) > 120:
            errors["full_name"] = "Full name must be 120 characters or fewer."

        if not email or not EMAIL_REGEX.match(email):
            errors["email"] = "Please enter a valid email address."

        if requested_student_id and not STUDENT_ID_REGEX.match(requested_student_id):
            errors["student_id"] = "Student ID must be 3–40 characters (letters, numbers, - or _)."

        if not terms_accepted:
            errors["terms_accepted"] = "You must accept the Terms and Conditions to register."

        if errors:
            raise ValidationError(next(iter(errors.values())), errors=errors)

        validate_password_strength(password, field_name="password")
        if password != confirm_password:
            raise ValidationError(
                "Passwords do not match.",
                errors={"confirm_password": "Password confirmation does not match."},
            )

        now = utc_now_iso()
        with self.db.connection() as conn:
            dup_email = conn.execute(
                "SELECT 1 FROM users WHERE LOWER(email) = LOWER(?) OR LOWER(username) = LOWER(?)",
                (email, email),
            ).fetchone()
            if dup_email:
                raise ConflictError(
                    "An account with this email address already exists.",
                    errors={"email": "This email is already registered."},
                )

            # Public sign-up generates a permanent Student ID. A supplied ID is
            # accepted only for backwards-compatible API clients; the UI no longer asks for it.
            student_id = requested_student_id or self._next_student_id(conn)
            dup_sid = conn.execute(
                "SELECT 1 FROM users WHERE LOWER(student_id) = LOWER(?)",
                (student_id,),
            ).fetchone()
            if dup_sid:
                raise ConflictError(
                    "A student account with this Student ID already exists.",
                    errors={"student_id": "This Student ID is already registered."},
                )

            user_code = self._next_user_code(conn, "student")
            pw_hash = generate_password_hash(password)
            cur = conn.execute(
                """
                INSERT INTO users (
                    user_code, full_name, username, email, student_id, role,
                    password_hash, must_change_password, is_active, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'student', ?, 0, 1, ?, ?)
                """,
                (user_code, full_name, email, email, student_id, pw_hash, now, now),
            )
            user_id = cur.lastrowid
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            record_activity_conn(
                conn,
                actor_user_id=user_id,
                actor_name=full_name,
                actor_role="student",
                action="STUDENT_REGISTERED",
                target_type="user",
                target_id=user_code,
                details=f"Registered student account ({student_id})",
                ip_address=ip_address,
            )
            return sanitize_user(row)

    def authenticate(self, identifier: str, password: str, ip_address: str = "") -> Dict[str, Any]:
        ident = str(identifier or "").strip().lower()
        pw = str(password or "")
        if not ident or not pw:
            raise ValidationError(
                "Email/username and password are required.",
                errors={"identifier": "Required." if not ident else "", "password": "Required." if not pw else ""},
            )

        self.throttle.check(ident, ip_address)

        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE LOWER(email) = LOWER(?) OR LOWER(username) = LOWER(?)",
                (ident, ident),
            ).fetchone()

            if row is None or not check_password_hash(row["password_hash"], pw):
                self.throttle.record_failure(ident, ip_address)
                record_activity_conn(
                    conn,
                    actor_user_id=row["id"] if row else None,
                    actor_name=ident,
                    actor_role=row["role"] if row else "anonymous",
                    action="LOGIN_FAILED",
                    target_type="auth",
                    target_id=ident,
                    details="Invalid credentials provided",
                    ip_address=ip_address,
                )
                raise ServiceError("Invalid email/username or password.", status_code=401)

            if not row["is_active"]:
                raise ServiceError("This account has been deactivated. Contact an administrator.", status_code=403)

            self.throttle.clear(ident, ip_address)
            record_activity_conn(
                conn,
                actor_user_id=row["id"],
                actor_name=row["full_name"],
                actor_role=row["role"],
                action="USER_LOGIN",
                target_type="user",
                target_id=row["user_code"],
                details=f"Signed in ({row['role']})",
                ip_address=ip_address,
            )
            return sanitize_user(row)

    def change_password(
        self,
        user_id: int,
        current_password: str,
        new_password: str,
        confirm_password: str,
        ip_address: str = "",
    ) -> Dict[str, Any]:
        if not current_password:
            raise ValidationError(
                "Current password is required.",
                errors={"current_password": "Current password is required."},
            )
        validate_password_strength(new_password, field_name="new_password")
        if new_password != confirm_password:
            raise ValidationError(
                "New password and confirmation do not match.",
                errors={"confirm_password": "Passwords do not match."},
            )
        if new_password == current_password:
            raise ValidationError(
                "New password must be different from your current password.",
                errors={"new_password": "Choose a different password than your current one."},
            )

        now = utc_now_iso()
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if row is None:
                raise NotFoundError("User account not found.")
            if not check_password_hash(row["password_hash"], current_password):
                raise ServiceError(
                    "Current password is incorrect.",
                    status_code=400,
                    errors={"current_password": "Incorrect current password."},
                )

            new_hash = generate_password_hash(new_password)
            conn.execute(
                "UPDATE users SET password_hash = ?, must_change_password = 0, updated_at = ? WHERE id = ?",
                (new_hash, now, user_id),
            )
            updated = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            record_activity_conn(
                conn,
                actor_user_id=user_id,
                actor_name=updated["full_name"],
                actor_role=updated["role"],
                action="PASSWORD_CHANGED",
                target_type="user",
                target_id=updated["user_code"],
                details="Password updated successfully",
                ip_address=ip_address,
            )
            return sanitize_user(updated)

    def create_reset_token(self, identifier: str, ip_address: str = "") -> Optional[str]:
        """Generate a 15-minute reset token if user exists. Returns raw token for server log/CLI."""
        ident = str(identifier or "").strip().lower()
        if not ident:
            raise ValidationError("Please enter your email address or username.")

        now_dt = datetime.now(timezone.utc)
        expires_iso = (now_dt + timedelta(minutes=15)).isoformat()
        now_iso = now_dt.isoformat()

        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE (LOWER(email) = LOWER(?) OR LOWER(username) = LOWER(?)) AND is_active = 1",
                (ident, ident),
            ).fetchone()
            if row is None:
                return None

            raw_token = secrets.token_urlsafe(32)
            token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

            conn.execute(
                "UPDATE password_reset_tokens SET used = 1 WHERE user_id = ? AND used = 0",
                (row["id"],),
            )
            conn.execute(
                """
                INSERT INTO password_reset_tokens (user_id, token_hash, expires_at, used, created_at)
                VALUES (?, ?, ?, 0, ?)
                """,
                (row["id"], token_hash, expires_iso, now_iso),
            )
            record_activity_conn(
                conn,
                actor_user_id=row["id"],
                actor_name=row["full_name"],
                actor_role=row["role"],
                action="PASSWORD_RESET_REQUESTED",
                target_type="user",
                target_id=row["user_code"],
                details="Password reset token generated",
                ip_address=ip_address,
            )
            deliver_password_reset_token(
                recipient_email=row["email"],
                full_name=row["full_name"],
                raw_token=raw_token,
            )
            return raw_token

    def reset_password_with_token(
        self,
        token: str,
        new_password: str,
        confirm_password: str,
        ip_address: str = "",
    ) -> Dict[str, Any]:
        raw_token = str(token or "").strip()
        if not raw_token:
            raise ValidationError("Reset token is required.", errors={"token": "Reset token is required."})
        validate_password_strength(new_password, field_name="new_password")
        if new_password != confirm_password:
            raise ValidationError(
                "Passwords do not match.",
                errors={"confirm_password": "Passwords do not match."},
            )

        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()

        with self.db.connection() as conn:
            tok_row = conn.execute(
                "SELECT * FROM password_reset_tokens WHERE token_hash = ? AND used = 0",
                (token_hash,),
            ).fetchone()
            if tok_row is None:
                raise ValidationError("Invalid or already used password reset token.")

            exp_dt = datetime.fromisoformat(tok_row["expires_at"])
            if exp_dt < now_dt:
                raise ValidationError("This password reset token has expired. Request a new one.")

            new_hash = generate_password_hash(new_password)
            conn.execute(
                "UPDATE users SET password_hash = ?, must_change_password = 0, updated_at = ? WHERE id = ?",
                (new_hash, now_iso, tok_row["user_id"]),
            )
            conn.execute(
                "UPDATE password_reset_tokens SET used = 1 WHERE id = ?",
                (tok_row["id"],),
            )
            user_row = conn.execute("SELECT * FROM users WHERE id = ?", (tok_row["user_id"],)).fetchone()
            record_activity_conn(
                conn,
                actor_user_id=user_row["id"],
                actor_name=user_row["full_name"],
                actor_role=user_row["role"],
                action="PASSWORD_RESET_COMPLETED",
                target_type="user",
                target_id=user_row["user_code"],
                details="Password reset completed via token",
                ip_address=ip_address,
            )
            return sanitize_user(user_row)

    def create_staff_account(
        self,
        *,
        full_name: str,
        email: str,
        password: str,
        role: str,
        must_change_password: bool = True,
        actor_user: Optional[Dict[str, Any]] = None,
        ip_address: str = "",
        student_id: Optional[str] = None,
    ) -> Tuple[Dict[str, Any], bool]:
        """Create an admin, cashier, or student account. Returns (user, created_bool)."""
        clean_role = role.strip().lower()
        if clean_role not in ROLE_PREFIX:
            raise ValidationError("Invalid user role.")

        clean_email = email.strip().lower()
        clean_name = full_name.strip()
        clean_sid = student_id.strip().upper() if student_id else None

        if not clean_name:
            raise ValidationError("Full name is required.", errors={"full_name": "Required."})
        if not clean_email or not EMAIL_REGEX.match(clean_email):
            raise ValidationError("Valid email is required.", errors={"email": "Valid email required."})
        validate_password_strength(password, field_name="password")

        now = utc_now_iso()
        with self.db.connection() as conn:
            existing = conn.execute(
                "SELECT * FROM users WHERE LOWER(email) = LOWER(?) OR LOWER(username) = LOWER(?)",
                (clean_email, clean_email),
            ).fetchone()
            if existing:
                return sanitize_user(existing), False

            if clean_sid:
                dup_sid = conn.execute(
                    "SELECT 1 FROM users WHERE LOWER(student_id) = LOWER(?)",
                    (clean_sid,),
                ).fetchone()
                if dup_sid:
                    raise ConflictError(
                        f"Student ID '{clean_sid}' is already in use.",
                        errors={"student_id": "Duplicate Student ID."},
                    )

            user_code = self._next_user_code(conn, clean_role)
            pw_hash = generate_password_hash(password)
            cur = conn.execute(
                """
                INSERT INTO users (
                    user_code, full_name, username, email, student_id, role,
                    password_hash, must_change_password, is_active, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    user_code,
                    clean_name,
                    clean_email,
                    clean_email,
                    clean_sid,
                    clean_role,
                    pw_hash,
                    1 if must_change_password else 0,
                    now,
                    now,
                ),
            )
            created_row = conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
            record_activity_conn(
                conn,
                actor_user_id=actor_user["id"] if actor_user else None,
                actor_name=actor_user["full_name"] if actor_user else "System Bootstrap",
                actor_role=actor_user["role"] if actor_user else "system",
                action=f"{clean_role.upper()}_CREATED",
                target_type="user",
                target_id=user_code,
                details=f"Created {clean_role} account ({clean_email})",
                ip_address=ip_address,
            )
            return sanitize_user(created_row), True

    def admin_reset_password(
        self,
        *,
        identifier: str,
        new_password: str,
        must_change_password: bool = True,
        actor_label: str = "System CLI",
        ip_address: str = "",
    ) -> Dict[str, Any]:
        """Reset an existing account's password securely by email, username, or user_code."""
        ident = str(identifier or "").strip().lower()
        if not ident:
            raise ValidationError("Account email or username is required.")

        validate_password_strength(new_password, field_name="password")
        new_hash = generate_password_hash(new_password)
        now = utc_now_iso()

        with self.db.connection() as conn:
            row = conn.execute(
                """
                SELECT * FROM users
                WHERE LOWER(email) = LOWER(?)
                   OR LOWER(username) = LOWER(?)
                   OR LOWER(user_code) = LOWER(?)
                """,
                (ident, ident, ident),
            ).fetchone()
            if row is None:
                raise NotFoundError(f"No user account found matching '{identifier}'.")

            conn.execute(
                """
                UPDATE users
                SET password_hash = ?, must_change_password = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_hash, 1 if must_change_password else 0, now, row["id"]),
            )
            conn.execute(
                "UPDATE password_reset_tokens SET used = 1 WHERE user_id = ? AND used = 0",
                (row["id"],),
            )
            updated = conn.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()
            record_activity_conn(
                conn,
                actor_user_id=updated["id"],
                actor_name=actor_label,
                actor_role="system",
                action="PASSWORD_RESET_CLI",
                target_type="user",
                target_id=updated["user_code"],
                details=f"Temporary password rotated for {updated['email']} (must_change_password={bool(must_change_password)})",
                ip_address=ip_address,
            )
        return sanitize_user(updated)
