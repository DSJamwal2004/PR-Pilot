"""GitHub OAuth sign-in, session cookies, CSRF and repository-access sync."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.core.config import Settings
from prpilot.db.models.review import AuditEvent, RepositoryAccess, User, UserSession

from .conftest import FakeGitHub


@pytest.fixture
def api_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        session_secret=SecretStr("test-session-secret-" + "x" * 32),
        github_oauth_client_id="Iv1.test",
        github_oauth_client_secret=SecretStr("oauth-secret"),
        admin_github_logins=["octo"],
        public_base_url="http://testserver",
    )


def _install_oauth(fake: FakeGitHub, repos: list[dict[str, object]]) -> None:
    def token(request: httpx.Request) -> httpx.Response:
        form = parse_qs(request.content.decode())
        if form.get("code") != ["good-code"]:
            return httpx.Response(200, json={"error": "bad_verification_code"})
        return httpx.Response(200, json={"access_token": "ghu_usertoken", "expires_in": 28800})

    fake.handlers[("POST", "/login/oauth/access_token")] = token
    fake.handlers[("GET", "/user")] = lambda r: httpx.Response(
        200, json={"id": 501, "login": "octo", "name": "Octo Cat", "avatar_url": None}
    )
    fake.handlers[("GET", "/user/installations")] = lambda r: httpx.Response(
        200, json={"total_count": 1, "installations": [{"id": 99}]}
    )
    fake.handlers[("GET", "/user/installations/99/repositories")] = lambda r: httpx.Response(
        200, json={"total_count": len(repos), "repositories": repos}
    )


def _gh_repo(rid: int, name: str, **perms: bool) -> dict[str, object]:
    return {
        "id": rid, "name": name, "full_name": f"acme/{name}", "owner": {"login": "acme"},
        "clone_url": f"https://github.com/acme/{name}.git", "default_branch": "main",
        "permissions": {"admin": False, "push": False, "pull": True, **perms},
    }  # fmt: skip


async def _start_login(api: AsyncClient) -> str:
    resp = await api.get("/api/v1/auth/login")
    assert resp.status_code in (302, 307)
    location = urlparse(resp.headers["location"])
    assert location.netloc == "github.com" and location.path == "/login/oauth/authorize"
    query = parse_qs(location.query)
    assert query["client_id"] == ["Iv1.test"]
    assert query["redirect_uri"] == ["http://testserver/api/v1/auth/callback"]
    return query["state"][0]


async def test_oauth_sign_in_creates_session_and_syncs_access(
    api: AsyncClient, test_session: AsyncSession, fake_github: FakeGitHub
) -> None:
    _install_oauth(fake_github, [_gh_repo(4242, "app", push=True), _gh_repo(4343, "docs")])
    state = await _start_login(api)

    resp = await api.get(f"/api/v1/auth/callback?code=good-code&state={state}")
    assert resp.status_code == 302
    assert resp.headers["location"] == "http://testserver/app/"
    cookie = resp.cookies.get("prpilot_session")
    assert cookie and "ghu_usertoken" not in resp.headers.get("set-cookie", "")

    me = await api.get("/api/v1/auth/me")
    assert me.status_code == 200
    body = me.json()
    assert body["user"]["login"] == "octo" and body["user"]["is_admin"] is True
    csrf = body["csrf_token"]

    repos = (await api.get("/api/v1/repositories")).json()
    assert {r["full_name"] for r in repos} == {"acme/app", "acme/docs"}
    access = {
        a.permission for a in (await test_session.execute(select(RepositoryAccess))).scalars()
    }
    assert access == {"write", "read"}

    stored = (await test_session.execute(select(UserSession))).scalar_one()
    assert stored.github_token_enc and "ghu_usertoken" not in stored.github_token_enc
    assert stored.token_hash != cookie  # only a hash of the session token is stored
    assert (
        await test_session.execute(select(AuditEvent).where(AuditEvent.action == "auth.login"))
    ).scalar_one()

    # Cookie sessions need the CSRF header for state-changing requests.
    no_csrf = await api.post("/api/v1/tokens", json={"name": "ci", "expires_in_days": 30})
    assert no_csrf.status_code == 403
    ok = await api.post(
        "/api/v1/tokens", json={"name": "ci", "expires_in_days": 30}, headers={"X-CSRF-Token": csrf}
    )
    assert ok.status_code in (200, 201) and ok.json()["token"].startswith("prp_")

    # Access revoked on GitHub disappears on the next sync.
    _install_oauth(fake_github, [_gh_repo(4242, "app", push=True)])
    assert (await api.post("/api/v1/auth/sync", headers={"X-CSRF-Token": csrf})).status_code == 200
    test_session.expire_all()
    remaining = (await test_session.execute(select(RepositoryAccess))).scalars().all()
    assert len(remaining) == 1 and remaining[0].permission == "write"

    logout = await api.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert logout.status_code == 204
    assert (await api.get("/api/v1/auth/me")).status_code == 401


async def test_oauth_callback_rejects_bad_state_and_bad_code(
    api: AsyncClient, test_session: AsyncSession, fake_github: FakeGitHub
) -> None:
    _install_oauth(fake_github, [])
    state = await _start_login(api)
    forged = await api.get("/api/v1/auth/callback?code=good-code&state=attacker-state")
    assert forged.status_code == 401
    bad_code = await api.get(f"/api/v1/auth/callback?code=stolen&state={state}")
    assert bad_code.status_code == 502
    assert (await test_session.execute(select(User))).scalars().all() == []
    assert not [r for r in fake_github.requests if r.url.path == "/user"]
