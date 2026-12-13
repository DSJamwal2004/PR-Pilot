"""HTTP exception handlers ensuring structured, secure error responses."""

from __future__ import annotations

import structlog
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from prpilot.core.errors import (
    AuthenticationRequiredError,
    ConfigurationError,
    ConflictError,
    EntityNotFoundError,
    GitHubAuthError,
    GitHubError,
    GitHubRateLimitError,
    GitHubWebhookError,
    GitTimeoutError,
    InvalidStateTransitionError,
    PermissionDeniedError,
    PRPilotError,
    PublishError,
    RateLimitExceededError,
    RepositoryNotFoundError,
    RepositoryTooLargeError,
    ReviewError,
    ValidationError,
)

logger = structlog.get_logger(__name__)

# (exception class, HTTP status, error code). FastAPI resolves handlers by MRO, so a
# subclass entry wins over its parent.
_DOMAIN_ERRORS: list[tuple[type[PRPilotError], int, str]] = [
    (EntityNotFoundError, status.HTTP_404_NOT_FOUND, "NOT_FOUND"),
    (RepositoryNotFoundError, status.HTTP_404_NOT_FOUND, "REPOSITORY_NOT_FOUND"),
    (AuthenticationRequiredError, status.HTTP_401_UNAUTHORIZED, "AUTHENTICATION_REQUIRED"),
    (PermissionDeniedError, status.HTTP_403_FORBIDDEN, "PERMISSION_DENIED"),
    (RateLimitExceededError, status.HTTP_429_TOO_MANY_REQUESTS, "RATE_LIMITED"),
    (GitHubWebhookError, status.HTTP_401_UNAUTHORIZED, "GITHUB_WEBHOOK_ERROR"),
    # GitHub credential problems are the server's, not the caller's: 502, not 401, so
    # browser clients do not mistake them for an expired session.
    (GitHubAuthError, status.HTTP_502_BAD_GATEWAY, "GITHUB_AUTH_ERROR"),
    (GitHubRateLimitError, status.HTTP_503_SERVICE_UNAVAILABLE, "GITHUB_RATE_LIMITED"),
    (GitHubError, status.HTTP_502_BAD_GATEWAY, "GITHUB_ERROR"),
    (RepositoryTooLargeError, status.HTTP_413_CONTENT_TOO_LARGE, "REPOSITORY_TOO_LARGE"),
    (GitTimeoutError, status.HTTP_504_GATEWAY_TIMEOUT, "GIT_TIMEOUT"),
    (ConflictError, status.HTTP_409_CONFLICT, "CONFLICT"),
    (InvalidStateTransitionError, status.HTTP_400_BAD_REQUEST, "INVALID_STATE_TRANSITION"),
    (ValidationError, status.HTTP_422_UNPROCESSABLE_CONTENT, "VALIDATION_ERROR"),
    (ReviewError, status.HTTP_422_UNPROCESSABLE_CONTENT, "REVIEW_ERROR"),
    (PublishError, status.HTTP_502_BAD_GATEWAY, "PUBLISH_ERROR"),
    (ConfigurationError, status.HTTP_503_SERVICE_UNAVAILABLE, "NOT_CONFIGURED"),
]


def _handler(status_code: int, code: str):  # type: ignore[no-untyped-def]
    async def handle(request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, PRPilotError)
        headers = (
            {"WWW-Authenticate": "Bearer"}
            if status_code == 401 and code != ("GITHUB_WEBHOOK_ERROR")
            else None
        )
        return JSONResponse(
            status_code=status_code,
            content={"error": code, "message": exc.message, "details": exc.details},
            headers=headers,
        )

    return handle


def register_error_handlers(app: FastAPI) -> None:
    """Register all domain and generic error handlers on the FastAPI application."""
    for exc_class, status_code, code in _DOMAIN_ERRORS:
        app.add_exception_handler(exc_class, _handler(status_code, code))

    @app.exception_handler(RequestValidationError)
    async def request_validation_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        errors = [
            {"loc": list(e.get("loc", [])), "msg": str(e.get("msg", "")), "type": e.get("type")}
            for e in exc.errors()
        ]
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={
                "error": "REQUEST_VALIDATION_ERROR",
                "message": "Invalid request body or parameters.",
                "details": {"errors": errors},
            },
        )

    @app.exception_handler(PRPilotError)
    async def prpilot_error_handler(
        request: Request,
        exc: PRPilotError,
    ) -> JSONResponse:
        logger.error("api.domain_error", error_type=type(exc).__name__, path=request.url.path)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": "INTERNAL_ERROR",
                "message": "An internal domain error occurred.",
                "details": {},
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request,
        exc: Exception,
    ) -> JSONResponse:
        # Never leak internal database state or raw traces (INV-06 / ERROR_HANDLING.md)
        logger.exception("api.unhandled_error", path=request.url.path)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": "INTERNAL_SERVER_ERROR",
                "message": "An unexpected error occurred. Please contact the administrator.",
                "details": {},
            },
        )
