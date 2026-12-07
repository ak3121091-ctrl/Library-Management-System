"""Password-reset email delivery with strict separation between SMTP and dev-only output."""

from __future__ import annotations

import logging
import os
import smtplib
from email.message import EmailMessage

logger = logging.getLogger(__name__)


def is_production_env() -> bool:
    """Return True when running in production mode."""
    env = os.environ.get("LIBRACORE_ENV") or os.environ.get("FLASK_ENV") or "development"
    return env.strip().lower() == "production"


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None or not value.strip():
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def deliver_password_reset_token(*, recipient_email: str, full_name: str, raw_token: str) -> str:
    """Deliver a password reset link/token via SMTP when configured, else dev-only log.

    Never logs raw reset tokens when production mode is active or SMTP is configured.
    Returns delivery channel: ``"smtp"``, ``"dev_console"``, or ``"suppressed_production"``.
    """
    smtp_host = os.environ.get("LIBRACORE_SMTP_HOST", "").strip()
    base_url = os.environ.get("LIBRACORE_APP_BASE_URL", "http://127.0.0.1:5000").strip().rstrip("/")
    reset_url = f"{base_url}/reset-password?token={raw_token}"

    if smtp_host:
        smtp_port = int(os.environ.get("LIBRACORE_SMTP_PORT", "587") or "587")
        smtp_user = os.environ.get("LIBRACORE_SMTP_USERNAME", "").strip()
        smtp_password = os.environ.get("LIBRACORE_SMTP_PASSWORD", "")
        use_tls = _parse_bool(os.environ.get("LIBRACORE_SMTP_USE_TLS"), default=True)
        sender = os.environ.get("LIBRACORE_SMTP_FROM", "").strip() or smtp_user or "no-reply@libracore.local"

        msg = EmailMessage()
        msg["Subject"] = "LibraCore Password Reset Instructions"
        msg["From"] = sender
        msg["To"] = recipient_email
        msg.set_content(
            f"Hello {full_name},\n\n"
            f"A password reset was requested for your LibraCore account.\n"
            f"Use this link within 15 minutes to set a new password:\n{reset_url}\n\n"
            f"If you did not request this change, you can ignore this message.\n"
        )

        with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as client:
            if use_tls:
                client.starttls()
            if smtp_user:
                client.login(smtp_user, smtp_password)
            client.send_message(msg)

        logger.info("Password reset instructions sent via SMTP to %s.", recipient_email)
        return "smtp"

    if is_production_env():
        logger.warning(
            "Password reset requested for %s, but SMTP is not configured; reset token suppressed in production.",
            recipient_email,
        )
        return "suppressed_production"

    if _parse_bool(os.environ.get("LIBRACORE_DEV_LOG_RESET_TOKEN"), default=True):
        logger.info(
            "[DEV ONLY — DO NOT ENABLE IN PRODUCTION] Password reset token for %s: %s",
            recipient_email,
            raw_token,
        )
        return "dev_console"

    return "suppressed_production"
