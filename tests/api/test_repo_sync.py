"""Refresh from GitHub without a GitHub sign-in session (API-token users)."""

from __future__ import annotations

import httpx
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.api.dependencies import get_optional_github_client
from prpilot.core.config import Settings
from prpilot.db.models.repository import Repository
from prpilot.db.models.review import AuditEvent
from prpilot.main import app

from .conftest import FakeGitHub, make_user


def _gh_repo(rid: int, name: str) -> dict[str, object]:
    return {
        "id": rid,
        "name": name,
        "full_name": f"acme/{name}",
        "owner": {"login": "acme"},
        "clone_url": f"https://github.com/acme/{name}.git",
        "default_branch": "main",
    }


def _install_app(fake: FakeGitHub) -> None:
    def installations(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer app-jwt-test"
        return httpx.Response(200, json=[{"id": 11}, {"id": 22}])

    def repositories(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer ghs_test_installation_token"
        return httpx.Response(
            200, json={"repositories": [_gh_repo(501, "app"), _gh_repo(502, "lib")]}
        )

    fake.handlers[("GET", "/app/installations")] = installations
    fake.handlers[("GET", "/installation/repositories")] = repositories


async def test_admin_token_user_imports_every_installation(
    api: AsyncClient, test_session: AsyncSession, api_settings: Settings, fake_github: FakeGitHub
) -> None:
    _install_app(fake_github)
    _, headers = await make_user(test_session, api_settings, "root", admin=True)

    res = await api.post("/api/v1/auth/sync", headers=headers)

    assert res.status_code == 200
    assert res.json() == {"repositories": 4}  # two installations, two repos each (upserted)
    test_session.expire_all()
    names = {r.full_name for r in (await test_session.execute(select(Repository))).scalars()}
    assert {"acme/app", "acme/lib"} <= names
    events = (
        (
            await test_session.execute(
                select(AuditEvent).where(AuditEvent.action == "repositories.synced")
            )
        )
        .scalars()
        .all()
    )
    assert events and events[-1].details == {"count": 4}


async def test_non_admin_without_github_sign_in_is_refused_but_stays_signed_in(
    api: AsyncClient, test_session: AsyncSession, api_settings: Settings, fake_github: FakeGitHub
) -> None:
    _install_app(fake_github)
    _, headers = await make_user(test_session, api_settings, "dev")

    res = await api.post("/api/v1/auth/sync", headers=headers)

    assert res.status_code == 403  # not 401: the web app must not sign the user out
    assert "administrator" in res.text
    assert (await api.get("/api/v1/auth/me", headers=headers)).status_code == 200
    assert not [r for r in fake_github.requests if r.url.path == "/app/installations"]


async def test_admin_sync_without_github_app_reports_not_configured(
    api: AsyncClient, test_session: AsyncSession, api_settings: Settings
) -> None:
    _, headers = await make_user(test_session, api_settings, "root", admin=True)
    app.dependency_overrides[get_optional_github_client] = lambda: None

    res = await api.post("/api/v1/auth/sync", headers=headers)

    assert res.status_code == 503
    assert "not configured" in res.text
