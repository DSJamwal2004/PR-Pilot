"""Request authentication, CSRF protection and repository authorisation dependencies."""

from __future__ import annotations

from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.core.config import Settings, get_settings
from prpilot.core.errors import (
    AuthenticationRequiredError,
    EntityNotFoundError,
    PermissionDeniedError,
)
from prpilot.core.security import API_TOKEN_PREFIX, constant_time_equals
from prpilot.db.models.repository import Repository
from prpilot.db.session import get_db_session
from prpilot.services.auth_service import AccessService, AuthService, Principal, has_permission

SESSION_COOKIE = "prpilot_session"
CSRF_HEADER = "X-CSRF-Token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


async def get_optional_principal(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> Principal | None:
    auth = AuthService(session, settings)
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        raw = header[7:].strip()
        if not raw.startswith(API_TOKEN_PREFIX):
            raise AuthenticationRequiredError("Invalid API token.")
        principal = await auth.resolve_api_token(raw)
        if principal is None:
            raise AuthenticationRequiredError("Invalid, expired or revoked API token.")
        return principal  # bearer tokens are not sent automatically, so no CSRF check

    cookie = request.cookies.get(SESSION_COOKIE)
    if not cookie:
        return None
    principal = await auth.resolve_session(cookie)
    if principal is None:
        return None
    if request.method not in SAFE_METHODS:
        sent = request.headers.get(CSRF_HEADER, "")
        if (
            principal.session is None
            or not sent
            or not constant_time_equals(sent, principal.session.csrf_token)
        ):
            raise PermissionDeniedError("Missing or invalid CSRF token.")
    return principal


async def get_principal(
    principal: Principal | None = Depends(get_optional_principal),
) -> Principal:
    if principal is None:
        raise AuthenticationRequiredError("Authentication required.")
    return principal


async def require_admin(principal: Principal = Depends(get_principal)) -> Principal:
    if not principal.is_admin:
        raise PermissionDeniedError("Administrator access required.")
    return principal


async def authorize_repository(
    session: AsyncSession, principal: Principal, repository_id: UUID, required: str
) -> tuple[Repository, str]:
    """Load a repository the caller may access with at least ``required`` permission.

    Repositories the caller cannot see are reported as not found, so their existence is
    not disclosed.
    """
    repo = await session.get(Repository, repository_id)
    permission = (
        await AccessService(session).permission_for(principal, repository_id) if repo else None
    )
    if repo is None or permission is None:
        raise EntityNotFoundError("Repository", repository_id)
    if not has_permission(permission, required):
        raise PermissionDeniedError(
            f"This action requires '{required}' access to {repo.full_name}."
        )
    return repo, permission


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None
