"""Expected failures. ``app.main`` renders them as the standard error envelope."""

from __future__ import annotations


class AppError(Exception):
    def __init__(
        self, status: int, code: str, message: str, speak_key: str,
        details: list[dict[str, str]] | None = None,
    ) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message
        self.speak_key = speak_key
        self.details = details or []


def not_found(what: str = "Record") -> AppError:
    """Used for missing, other-tenant and out-of-scope records alike."""
    return AppError(404, "NOT_FOUND", f"{what} not found.", "error.common.not_found")


def forbidden() -> AppError:
    return AppError(
        403, "FORBIDDEN", "Your role does not allow this action.", "error.auth.forbidden"
    )


def unauthenticated() -> AppError:
    return AppError(401, "UNAUTHENTICATED", "Please log in again.", "error.auth.login_again")


def invalid(field: str, issue: str) -> AppError:
    return AppError(
        422, "VALIDATION_ERROR", "Some details need correction.", "error.common.validation",
        [{"field": field, "issue": issue}],
    )


def conflict(code: str, message: str) -> AppError:
    return AppError(409, code, message, f"error.conflict.{code.lower()}")
