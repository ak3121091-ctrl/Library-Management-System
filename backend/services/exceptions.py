"""Domain exceptions for consistent HTTP API error mapping."""

from __future__ import annotations

from typing import Dict, Optional


class ServiceError(Exception):
    """Base service exception carrying HTTP status code and optional field errors."""

    status_code: int = 400

    def __init__(
        self,
        message: str,
        status_code: Optional[int] = None,
        errors: Optional[Dict[str, str]] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code
        self.errors = errors or {}


class ValidationError(ServiceError):
    status_code = 400


class NotFoundError(ServiceError):
    status_code = 404


class ConflictError(ServiceError):
    status_code = 409
