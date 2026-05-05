from __future__ import annotations

from typing import Any, Dict

from fastapi import HTTPException


def api_error(status_code: int, error_code: str, message: str, details: Dict[str, Any] | None = None) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={
            "error_code": error_code,
            "message": message,
            "details": details or {},
        },
    )


def not_found(error_code: str, message: str, details: Dict[str, Any] | None = None) -> HTTPException:
    return api_error(404, error_code, message, details)


def invalid_request(error_code: str, message: str, details: Dict[str, Any] | None = None) -> HTTPException:
    return api_error(422, error_code, message, details)


def unauthorized(error_code: str, message: str, details: Dict[str, Any] | None = None) -> HTTPException:
    return api_error(401, error_code, message, details)


def backend_error(message: str, details: Dict[str, Any] | None = None) -> HTTPException:
    return api_error(500, "BACKEND_ERROR", message, details)

