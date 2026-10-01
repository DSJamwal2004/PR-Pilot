"""HTTP exception handlers ensuring structured, secure error responses."""

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from prpilot.core.errors import (
    ConflictError,
    EntityNotFoundError,
    GitHubAuthError,
    GitHubWebhookError,
    GitTimeoutError,
    InvalidStateTransitionError,
    PRPilotError,
    RepositoryNotFoundError,
    RepositoryTooLargeError,
    ValidationError,
)


def register_error_handlers(app: FastAPI) -> None:
    """Register all domain and generic error handlers on the FastAPI application."""

    @app.exception_handler(EntityNotFoundError)
    async def entity_not_found_handler(
        request: Request,
        exc: EntityNotFoundError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={
                "error": "NOT_FOUND",
                "message": exc.message,
                "details": exc.details,
            },
        )

    @app.exception_handler(RepositoryNotFoundError)
    async def repository_not_found_handler(
        request: Request,
        exc: RepositoryNotFoundError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={
                "error": "REPOSITORY_NOT_FOUND",
                "message": exc.message,
                "details": exc.details,
            },
        )

    @app.exception_handler(GitHubAuthError)
    async def github_auth_error_handler(
        request: Request,
        exc: GitHubAuthError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={
                "error": "GITHUB_AUTH_ERROR",
                "message": exc.message,
                "details": exc.details,
            },
        )

    @app.exception_handler(GitHubWebhookError)
    async def github_webhook_error_handler(
        request: Request,
        exc: GitHubWebhookError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={
                "error": "GITHUB_WEBHOOK_ERROR",
                "message": exc.message,
                "details": exc.details,
            },
        )

    @app.exception_handler(RepositoryTooLargeError)
    async def repository_too_large_handler(
        request: Request,
        exc: RepositoryTooLargeError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            content={
                "error": "REPOSITORY_TOO_LARGE",
                "message": exc.message,
                "details": exc.details,
            },
        )

    @app.exception_handler(GitTimeoutError)
    async def git_timeout_handler(
        request: Request,
        exc: GitTimeoutError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            content={
                "error": "GIT_TIMEOUT",
                "message": exc.message,
                "details": exc.details,
            },
        )

    @app.exception_handler(ConflictError)
    async def conflict_handler(
        request: Request,
        exc: ConflictError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={
                "error": "CONFLICT",
                "message": exc.message,
                "details": exc.details,
            },
        )

    @app.exception_handler(InvalidStateTransitionError)
    async def invalid_transition_handler(
        request: Request,
        exc: InvalidStateTransitionError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "error": "INVALID_STATE_TRANSITION",
                "message": exc.message,
                "details": exc.details,
            },
        )

    @app.exception_handler(ValidationError)
    async def domain_validation_handler(
        request: Request,
        exc: ValidationError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={
                "error": "VALIDATION_ERROR",
                "message": exc.message,
                "details": exc.details,
            },
        )

    @app.exception_handler(RequestValidationError)
    async def request_validation_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={
                "error": "REQUEST_VALIDATION_ERROR",
                "message": "Invalid request body or parameters.",
                "details": {"errors": exc.errors()},
            },
        )

    @app.exception_handler(PRPilotError)
    async def prpilot_error_handler(
        request: Request,
        exc: PRPilotError,
    ) -> JSONResponse:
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
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": "INTERNAL_SERVER_ERROR",
                "message": "An unexpected error occurred. Please contact the administrator.",
                "details": {},
            },
        )
