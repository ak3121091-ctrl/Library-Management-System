"""CLI administration commands for DB init, CSV migration, and initial account bootstrap."""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path
from typing import Dict, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.database import Database  # noqa: E402
from backend.services.auth_service import AuthService  # noqa: E402
from backend.utils.migration import migrate_csv_to_sqlite  # noqa: E402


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


def cmd_seed_users(args: argparse.Namespace) -> int:
    load_env_file(PROJECT_ROOT / ".env")
    db = Database(data_dir=args.data_dir)
    auth = AuthService(db)

    accounts = [
        {
            "role": "admin",
            "email": os.environ.get("LIBRACORE_ADMIN_EMAIL", "admin@libracore.local"),
            "name": os.environ.get("LIBRACORE_ADMIN_NAME", "System Administrator"),
            "password": _resolve_credential(
                "LIBRACORE_ADMIN_PASSWORD", "Enter initial Admin temporary password", args.admin_password
            ),
            "student_id": None,
        },
        {
            "role": "cashier",
            "email": os.environ.get("LIBRACORE_CASHIER_EMAIL", "cashier01@libracore.local"),
            "name": os.environ.get("LIBRACORE_CASHIER_NAME", "Desk Cashier 01"),
            "password": _resolve_credential(
                "LIBRACORE_CASHIER_PASSWORD", "Enter initial Cashier temporary password", args.cashier_password
            ),
            "student_id": None,
        },
        {
            "role": "student",
            "email": os.environ.get("LIBRACORE_STUDENT_EMAIL", "student01@libracore.local"),
            "name": os.environ.get("LIBRACORE_STUDENT_NAME", "Student Reader 01"),
            "password": _resolve_credential(
                "LIBRACORE_STUDENT_PASSWORD", "Enter initial Student temporary password", args.student_password
            ),
            "student_id": os.environ.get("LIBRACORE_STUDENT_ID", "STU-2026-001"),
        },
    ]

    for acc in accounts:
        user, created = auth.create_staff_account(
            full_name=acc["name"],
            email=acc["email"],
            password=acc["password"],
            role=acc["role"],
            must_change_password=True,
            student_id=acc["student_id"],
        )
        status = "CREATED (must change password on first login)" if created else "ALREADY EXISTS (skipped)"
        print(f"[{acc['role'].upper()}] {user['email']} ({user['user_code']}) -> {status}")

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

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
