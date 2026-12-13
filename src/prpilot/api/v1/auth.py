"""Sign-in (GitHub OAuth or API token), session management and personal API tokens."""

from __future__ import annotations

import secrets
from urllib.parse import urlencode
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.api.dependencies import get_oauth_client, get_optional_github_client
from prpilot.api.security import (
    SESSION_COOKIE,
    client_ip,
    get_optional_principal,
    get_principal,
)
from prpilot.core.config import Settings, get_settings
from prpilot.core.errors import (
    AuthenticationRequiredError,
    ConfigurationError,
    EntityNotFoundError,
    GitHubError,
    PermissionDeniedError,
)
from prpilot.core.security import constant_time_equals, decrypt
from prpilot.db.session import get_db_session
from prpilot.github.client import GitHubClient
from prpilot.schemas.reviews import (
    MeOut,
    TokenCreatedOut,
    TokenCreateIn,
    TokenLoginIn,
    TokenOut,
    UserOut,
)
from prpilot.services.audit import record_audit
from prpilot.services.auth_service import AuthService, Principal
from prpilot.services.installation_sync import import_all_installations

logger = structlog.get_logger(__name__)
router = APIRouter(tags=["auth"])

STATE_COOKIE = "prpilot_oauth_state"


def _secure(settings: Settings) -> bool:
    return settings.public_base_url.startswith("https://")


def _callback_url(settings: Settings) -> str:
    return f"{settings.public_base_url.rstrip('/')}/api/v1/auth/callback"


def _set_session_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_ttl_hours * 3600,
        httponly=True,
        secure=_secure(settings),
        samesite="lax",
        path="/",
    )


@router.get("/auth/login", summary="Start GitHub sign-in")
async def login(settings: Settings = Depends(get_settings)) -> RedirectResponse:
    if not settings.github_oauth_configured:
        raise ConfigurationError("GitHub sign-in is not configured on this server.")
    state = secrets.token_urlsafe(24)
    query = urlencode(
        {
            "client_id": settings.github_oauth_client_id,
            "redirect_uri": _callback_url(settings),
            "state": state,
        }
    )
    response = RedirectResponse(f"{settings.github_web_url}/login/oauth/authorize?{query}")
    response.set_cookie(
        STATE_COOKIE,
        state,
        max_age=600,
        httponly=True,
        secure=_secure(settings),
        samesite="lax",
        path="/api/v1/auth",
    )
    return response


@router.get("/auth/callback", summary="GitHub OAuth callback")
async def callback(
    request: Request,
    code: str = "",
    state: str = "",
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    client: GitHubClient = Depends(get_oauth_client),
) -> RedirectResponse:
    if not settings.github_oauth_configured or settings.github_oauth_client_secret is None:
        raise ConfigurationError("GitHub sign-in is not configured on this server.")
    expected = request.cookies.get(STATE_COOKIE, "")
    if not code or not state or not expected or not constant_time_equals(state, expected):
        raise AuthenticationRequiredError("Sign-in failed: invalid or expired OAuth state.")

    token_data = await client.exchange_oauth_code(
        str(settings.github_oauth_client_id),
        settings.github_oauth_client_secret.get_secret_value(),
        code,
        _callback_url(settings),
    )
    gh_token = str(token_data["access_token"])
    gh_user = await client.get_authenticated_user(gh_token)

    auth = AuthService(session, settings)
    user = await auth.upsert_github_user(gh_user)
    new = await auth.create_session(
        user,
        github_token=gh_token,
        github_token_expires_in=int(token_data.get("expires_in") or 0) or None,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    try:
        await auth.sync_repository_access(user, client, gh_token)
    except GitHubError as exc:
        # Sign-in still succeeds; the user can retry the sync from the UI.
        logger.warning("auth.access_sync_failed", user=user.login, error=exc.message)
    await record_audit(session, "auth.login", "user", str(user.id), user.id, {"method": "github"})

    response = RedirectResponse(f"{settings.public_base_url.rstrip('/')}/app/", status_code=302)
    _set_session_cookie(response, new.token, settings)
    response.delete_cookie(STATE_COOKIE, path="/api/v1/auth")
    return response


@router.post(
    "/auth/token-login", response_model=MeOut, summary="Open a browser session with an API token"
)
async def token_login(
    body: TokenLoginIn,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> MeOut:
    auth = AuthService(session, settings)
    principal = await auth.resolve_api_token(body.token)
    if principal is None:
        raise AuthenticationRequiredError("Invalid, expired or revoked API token.")
    new = await auth.create_session(
        principal.user, ip=client_ip(request), user_agent=request.headers.get("user-agent")
    )
    await record_audit(
        session, "auth.login", "user", str(principal.user.id), principal.user.id,
        {"method": "api_token"}, ip=client_ip(request),
    )  # fmt: skip
    _set_session_cookie(response, new.token, settings)
    return MeOut(
        user=UserOut.model_validate(principal.user),
        auth="session",
        csrf_token=new.csrf_token,
        github_oauth_enabled=settings.github_oauth_configured,
        github_app_configured=settings.github_app_configured,
    )


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT, summary="Sign out")
async def logout(
    response: Response,
    principal: Principal | None = Depends(get_optional_principal),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> Response:
    if principal is not None and principal.session is not None:
        await AuthService(session, settings).revoke_session(principal.session)
    response.status_code = status.HTTP_204_NO_CONTENT
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@router.get("/auth/me", response_model=MeOut, summary="Current user")
async def me(
    principal: Principal = Depends(get_principal),
    settings: Settings = Depends(get_settings),
) -> MeOut:
    return MeOut(
        user=UserOut.model_validate(principal.user),
        auth=principal.via,
        csrf_token=principal.session.csrf_token if principal.session else None,
        github_oauth_enabled=settings.github_oauth_configured,
        github_app_configured=settings.github_app_configured,
    )


@router.get("/auth/config", summary="Public sign-in options")
async def auth_config(settings: Settings = Depends(get_settings)) -> dict[str, bool]:
    return {"github_oauth_enabled": settings.github_oauth_configured}


@router.post("/auth/sync", summary="Refresh repository access from GitHub")
async def sync_access(
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    client: GitHubClient = Depends(get_oauth_client),
    app_client: GitHubClient | None = Depends(get_optional_github_client),
) -> dict[str, int]:
    """Mirror the signed-in user's repository access from GitHub.

    Without a GitHub sign-in (API-token sessions, or servers with no OAuth app) an
    administrator imports every repository the GitHub App is installed on instead.
    Neither case is an authentication failure, so the client is never signed out.
    """
    record = principal.session
    gh_token = (
        decrypt(record.github_token_enc, settings) if record and record.github_token_enc else None
    )
    if gh_token:
        count = await AuthService(session, settings).sync_repository_access(
            principal.user, client, gh_token
        )
        return {"repositories": count}
    if not principal.is_admin:
        raise PermissionDeniedError(
            "Refreshing repository access needs a GitHub sign-in, or an administrator."
        )
    if app_client is None:
        raise ConfigurationError("The GitHub App is not configured on this server.")
    count = await import_all_installations(session, app_client)
    await record_audit(
        session, "repositories.synced", "app", "all-installations",
        principal.user.id, {"count": count},
    )  # fmt: skip
    return {"repositories": count}


# ------------------------------------------------------------- API tokens


@router.get("/tokens", response_model=list[TokenOut], summary="List your API tokens")
async def list_tokens(
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> list[TokenOut]:
    tokens = await AuthService(session, settings).list_api_tokens(principal.user)
    return [TokenOut.model_validate(t) for t in tokens]


@router.post(
    "/tokens",
    response_model=TokenCreatedOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create an API token",
)
async def create_token(
    body: TokenCreateIn,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> TokenCreatedOut:
    raw, token = await AuthService(session, settings).create_api_token(
        principal.user, body.name, body.expires_days
    )
    return TokenCreatedOut(token=raw, info=TokenOut.model_validate(token))


@router.delete(
    "/tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Revoke an API token"
)
async def revoke_token(
    token_id: UUID,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> Response:
    if not await AuthService(session, settings).revoke_api_token(principal.user, token_id):
        raise EntityNotFoundError("API token", token_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
