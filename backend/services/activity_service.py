"""Activity audit logging service for Admin and Cashier actions."""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, Optional

from backend.database import Database, utc_now_iso


def record_activity_conn(
    conn: sqlite3.Connection,
    *,
    actor_user_id: Optional[int],
    actor_name: str,
    actor_role: str,
    action: str,
    target_type: str = "",
    target_id: str = "",
    details: str = "",
    ip_address: str = "",
) -> None:
    """Insert an activity log entry inside an existing DB transaction."""
    conn.execute(
        """
        INSERT INTO activity_logs (
            actor_user_id, actor_name, actor_role, action,
            target_type, target_id, details, ip_address, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            actor_user_id,
            actor_name,
            actor_role,
            action,
            target_type,
            target_id,
            details,
            ip_address,
            utc_now_iso(),
        ),
    )


class ActivityService:
    """Reads and records system and user activity logs."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def log(
        self,
        *,
        actor_user_id: Optional[int],
        actor_name: str,
        actor_role: str,
        action: str,
        target_type: str = "",
        target_id: str = "",
        details: str = "",
        ip_address: str = "",
    ) -> None:
        with self.db.connection() as conn:
            record_activity_conn(
                conn,
                actor_user_id=actor_user_id,
                actor_name=actor_name,
                actor_role=actor_role,
                action=action,
                target_type=target_type,
                target_id=target_id,
                details=details,
                ip_address=ip_address,
            )

    def list_logs(
        self,
        *,
        actor_user_id: Optional[int] = None,
        actor_role: Optional[str] = None,
        action: Optional[str] = None,
        query: Optional[str] = None,
        page: int = 1,
        per_page: int = 25,
    ) -> Dict[str, Any]:
        clauses = []
        params: list[Any] = []

        if actor_user_id is not None:
            clauses.append("actor_user_id = ?")
            params.append(actor_user_id)
        if actor_role and actor_role.lower() != "all":
            clauses.append("LOWER(actor_role) = LOWER(?)")
            params.append(actor_role.strip())
        if action and action.lower() != "all":
            clauses.append("UPPER(action) = UPPER(?)")
            params.append(action.strip())
        if query and query.strip():
            kw = f"%{query.strip()}%"
            clauses.append(
                "(actor_name LIKE ? OR action LIKE ? OR target_id LIKE ? OR details LIKE ?)"
            )
            params.extend([kw, kw, kw, kw])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        safe_page = max(1, page)
        safe_per = max(1, min(100, per_page))
        offset = (safe_page - 1) * safe_per

        with self.db.connection() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) FROM activity_logs {where_sql}",
                params,
            ).fetchone()[0]
            rows = conn.execute(
                f"""
                SELECT id, actor_user_id, actor_name, actor_role, action,
                       target_type, target_id, details, ip_address, created_at
                FROM activity_logs
                {where_sql}
                ORDER BY id DESC
                LIMIT ? OFFSET ?
                """,
                [*params, safe_per, offset],
            ).fetchall()

        return {
            "logs": [dict(r) for r in rows],
            "total": total,
            "page": safe_page,
            "per_page": safe_per,
            "pages": max(1, (total + safe_per - 1) // safe_per),
        }
