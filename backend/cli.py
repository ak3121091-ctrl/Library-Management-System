"""CLI administration commands for DB init, CSV migration, user management, and packaging."""

from __future__ import annotations

import argparse
import getpass
import os
import sys
import zipfile
from pathlib import Path
from typing import Dict, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.database import Database  # noqa: E402
from backend.services.auth_service import AuthService  # noqa: E402
from backend.utils.migration import migrate_csv_to_sqlite  # noqa: E402

DIST_EXCLUDED_DIRS = {
    ".git",
    ".venv",
    "venv",
    ".pytest_cache",
    "__pycache__",
    "pycache",
    "backups",
    "ebooks",
    "dist",
}
DIST_EXCLUDED_SUFFIXES = (".db", ".db-wal", ".db-shm", ".db-journal", ".sqlite", ".sqlite3", ".bak", ".backup", ".pyc", ".pyo", ".zip")


def load_env_file(env_path: Path) -> Dict[str, str]:
    """Parse key=value pairs from a .env file without overwriting existing process env."""
    loaded: Dict[str, str] = {}
    if not env_path.exists():
        return loaded
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, val = stripped.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val
        loaded[key] = val
    return loaded


def _resolve_credential(env_key: str, prompt_label: str, cli_val: Optional[str]) -> str:
    if cli_val:
        return cli_val
    env_val = os.environ.get(env_key, "").strip()
    if env_val:
        return env_val
    if sys.stdin.isatty():
        return getpass.getpass(f"{prompt_label}: ")
    raise RuntimeError(
        f"Missing required credential '{env_key}'. Set it in environment/.env or run interactively."
    )


def _bootstrap_specs(args: argparse.Namespace) -> list[dict[str, Optional[str]]]:
    return [
        {
            "role": "admin",
            "email": os.environ.get("LIBRACORE_ADMIN_EMAIL", "admin@libracore.local"),
            "name": os.environ.get("LIBRACORE_ADMIN_NAME", "System Administrator"),
            "password": _resolve_credential(
                "LIBRACORE_ADMIN_PASSWORD",
                "Enter Admin temporary password",
                getattr(args, "admin_password", None),
            ),
            "student_id": None,
        },
        {
            "role": "cashier",
            "email": os.environ.get("LIBRACORE_CASHIER_EMAIL", "cashier01@libracore.local"),
            "name": os.environ.get("LIBRACORE_CASHIER_NAME", "Desk Cashier 01"),
            "password": _resolve_credential(
                "LIBRACORE_CASHIER_PASSWORD",
                "Enter Cashier temporary password",
                getattr(args, "cashier_password", None),
            ),
            "student_id": None,
        },
        {
            "role": "student",
            "email": os.environ.get("LIBRACORE_STUDENT_EMAIL", "student01@libracore.local"),
            "name": os.environ.get("LIBRACORE_STUDENT_NAME", "Student Reader 01"),
            "password": _resolve_credential(
                "LIBRACORE_STUDENT_PASSWORD",
                "Enter Student temporary password",
                getattr(args, "student_password", None),
            ),
            "student_id": os.environ.get("LIBRACORE_STUDENT_ID", "STU-2026-001"),
        },
    ]


def cmd_seed_users(args: argparse.Namespace) -> int:
    load_env_file(PROJECT_ROOT / ".env")
    db = Database(data_dir=args.data_dir)
    auth = AuthService(db)

    for acc in _bootstrap_specs(args):
        user, created = auth.create_staff_account(
            full_name=str(acc["name"]),
            email=str(acc["email"]),
            password=str(acc["password"]),
            role=str(acc["role"]),
            must_change_password=True,
            student_id=acc["student_id"],
        )
        status = "CREATED (must change password on first login)" if created else "ALREADY EXISTS (skipped)"
        print(f"[{acc['role'].upper()}] {user['email']} ({user['user_code']}) -> {status}")

    return 0


def cmd_reset_password(args: argparse.Namespace) -> int:
    load_env_file(PROJECT_ROOT / ".env")
    db = Database(data_dir=args.data_dir)
    auth = AuthService(db)

    if args.password:
        new_password = args.password
    elif args.password_env:
        new_password = _resolve_credential(
            args.password_env,
            f"Enter temporary password for {args.identifier}",
            None,
        )
    elif sys.stdin.isatty():
        new_password = getpass.getpass(f"Enter new temporary password for {args.identifier}: ")
        confirm = getpass.getpass("Confirm temporary password: ")
        if new_password != confirm:
            print("Error: Password confirmation does not match.", file=sys.stderr)
            return 1
    else:
        print(
            "Error: Provide --password, --password-env, or run in an interactive terminal.",
            file=sys.stderr,
        )
        return 1

    user = auth.admin_reset_password(
        identifier=args.identifier,
        new_password=new_password,
        must_change_password=True,
        actor_label="CLI Admin Reset",
    )
    print(
        f"[OK] Password rotated for {user['email']} ({user['user_code']}, role={user['role']}). "
        f"must_change_password={user['must_change_password']}."
    )
    return 0


def cmd_sync_env_passwords(args: argparse.Namespace) -> int:
    """Set temporary passwords for the 3 initial accounts from .env / environment variables."""
    load_env_file(PROJECT_ROOT / ".env")
    db = Database(data_dir=args.data_dir)
    auth = AuthService(db)

    for acc in _bootstrap_specs(args):
        email = str(acc["email"])
        user, created = auth.create_staff_account(
            full_name=str(acc["name"]),
            email=email,
            password=str(acc["password"]),
            role=str(acc["role"]),
            must_change_password=True,
            student_id=acc["student_id"],
        )
        if not created:
            user = auth.admin_reset_password(
                identifier=email,
                new_password=str(acc["password"]),
                must_change_password=True,
                actor_label="CLI Env Sync",
            )
            action = "PASSWORD UPDATED FROM ENV (must change on next login)"
        else:
            action = "CREATED (must change password on first login)"
        print(f"[{acc['role'].upper()}] {user['email']} ({user['user_code']}) -> {action}")
    return 0


def is_distributable_path(rel_path: Path) -> bool:
    """Return True if a relative project path is safe for distributable ZIP archives."""
    parts = [p.lower() for p in rel_path.parts]
    if any(part in DIST_EXCLUDED_DIRS for part in parts):
        return False

    name_lower = rel_path.name.lower()
    if name_lower == ".secret_key" or name_lower.startswith("libracore.db"):
        return False
    if name_lower == ".env" or (name_lower.startswith(".env.") and name_lower != ".env.example"):
        return False
    if name_lower.endswith(DIST_EXCLUDED_SUFFIXES):
        return False
    return True


def build_distributable_zip(source_root: Path, output_zip: Path) -> Path:
    """Create a clean distributable ZIP excluding secrets, caches, VCS, and runtime DB files."""
    output_zip.parent.mkdir(parents=True, exist_ok=True)
    root_resolved = source_root.resolve()
    out_resolved = output_zip.resolve()

    with zipfile.ZipFile(output_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(root_resolved.rglob("*")):
            if not path.is_file():
                continue
            if path.resolve() == out_resolved:
                continue
            rel = path.relative_to(root_resolved)
            if is_distributable_path(rel):
                zf.write(path, arcname=rel.as_posix())
    return output_zip


def cmd_package_zip(args: argparse.Namespace) -> int:
    output = Path(args.output) if args.output else (PROJECT_ROOT / "dist" / "LibraCore_3_0_Final.zip")
    created = build_distributable_zip(PROJECT_ROOT, output)
    # Ensure safe empty runtime data folders exist inside the release archive
    with zipfile.ZipFile(created, "a", compression=zipfile.ZIP_DEFLATED) as zf:
        existing = set(zf.namelist())
        for empty_dir in ("backend/data/backups/", "backend/data/ebooks/"):
            if empty_dir not in existing:
                zf.writestr(empty_dir, "")
    print(f"Distributable archive created at: {created}")
    return 0


def cmd_migrate_csv(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir) if args.data_dir else (PROJECT_ROOT / "backend" / "data")
    db = Database(data_dir=data_dir)
    report = migrate_csv_to_sqlite(data_dir, db)
    print("CSV-to-SQLite Migration Report:")
    for key, val in report.items():
        print(f"  {key}: {val}")
    return 0 if report["verified"] else 1


def cmd_init_db(args: argparse.Namespace) -> int:
    db = Database(data_dir=args.data_dir)
    print(f"Database initialized at: {db.db_path}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="LibraCore 2.0 Management CLI")
    parser.add_argument("--data-dir", default=None, help="Override data directory path")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init-db", help="Initialize SQLite database tables")
    p_init.set_defaults(func=cmd_init_db)

    p_mig = sub.add_parser("migrate-csv", help="Backup and migrate CSV records to SQLite")
    p_mig.set_defaults(func=cmd_migrate_csv)

    p_seed = sub.add_parser("seed-users", help="Create initial Admin, Cashier, and Student accounts")
    p_seed.add_argument("--admin-password", default=None)
    p_seed.add_argument("--cashier-password", default=None)
    p_seed.add_argument("--student-password", default=None)
    p_seed.set_defaults(func=cmd_seed_users)

    p_reset = sub.add_parser("reset-password", help="Securely reset an existing user's password")
    p_reset.add_argument("--identifier", required=True, help="Account email, username, or user code")
    p_reset.add_argument("--password", default=None, help="New temporary password (prefer --password-env or prompt)")
    p_reset.add_argument("--password-env", default=None, help="Environment variable holding new temporary password")
    p_reset.set_defaults(func=cmd_reset_password)

    p_sync = sub.add_parser(
        "sync-env-passwords",
        help="Update Admin, Cashier, and Student temporary passwords from .env / environment variables",
    )
    p_sync.add_argument("--admin-password", default=None)
    p_sync.add_argument("--cashier-password", default=None)
    p_sync.add_argument("--student-password", default=None)
    p_sync.set_defaults(func=cmd_sync_env_passwords)

    p_pkg = sub.add_parser("package-zip", help="Create a clean distributable ZIP archive")
    p_pkg.add_argument("--output", default=None, help="Output ZIP file path")
    p_pkg.set_defaults(func=cmd_package_zip)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
