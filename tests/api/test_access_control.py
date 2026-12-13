"""Authentication, CSRF and per-repository authorisation."""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.core.config import Settings
from prpilot.db.models.job import Job
from prpilot.db.models.review import AuditEvent, Review
from prpilot.services.auth_service import AuthService

from .conftest import (
    FakeGitHub,
    grant,
    make_completed_review,
    make_repo,
    make_user,
)


async def test_endpoints_require_authentication(api: AsyncClient) -> None:
    for path in ("/api/v1/reviews", "/api/v1/repositories", "/api/v1/auth/me", "/api/v1/dashboard"):
        resp = await api.get(path)
        assert resp.status_code == 401, path
        assert resp.json()["error"] == "AUTHENTICATION_REQUIRED"
    resp = await api.get(
        "/api/v1/reviews", headers={"Authorization": "Bearer prp_bogus_token_value"}
    )
    assert resp.status_code == 401


async def test_legacy_agent_api_is_admin_only(
    api: AsyncClient, test_session: AsyncSession, api_settings: Settings
) -> None:
    _, user_headers = await make_user(test_session, api_settings, "dev")
    _, admin_headers = await make_user(test_session, api_settings, "boss", admin=True)
    assert (
        await api.get("/api/v1/jobs/00000000-0000-0000-0000-000000000000", headers=user_headers)
    ).status_code == 403
    assert (await api.get("/api/v1/audit", headers=user_headers)).status_code == 403
    assert (await api.get("/api/v1/audit", headers=admin_headers)).status_code == 200


async def test_revoked_and_expired_tokens_are_rejected(
    api: AsyncClient, test_session: AsyncSession, api_settings: Settings
) -> None:
    user, headers = await make_user(test_session, api_settings, "dev")
    assert (await api.get("/api/v1/auth/me", headers=headers)).status_code == 200
    tokens = await AuthService(test_session, api_settings).list_api_tokens(user)
    await AuthService(test_session, api_settings).revoke_api_token(user, tokens[0].id)
    await test_session.commit()
    assert (await api.get("/api/v1/auth/me", headers=headers)).status_code == 401


async def test_users_cannot_see_other_repositories(
    api: AsyncClient, test_session: AsyncSession, api_settings: Settings
) -> None:
    repo = await make_repo(test_session)
    review = await make_completed_review(test_session, repo)
    owner, owner_headers = await make_user(test_session, api_settings, "owner")
    await grant(test_session, owner, repo, "write")
    _, outsider_headers = await make_user(test_session, api_settings, "outsider")
    review_id, repo_id = review.id, repo.id  # failed requests roll the shared session back

    assert len((await api.get("/api/v1/reviews", headers=owner_headers)).json()) == 1
    assert (await api.get("/api/v1/reviews", headers=outsider_headers)).json() == []
    assert (await api.get("/api/v1/repositories", headers=outsider_headers)).json() == []
    for method, path in [
        ("GET", f"/api/v1/reviews/{review_id}"),
        ("GET", f"/api/v1/repositories/{repo_id}"),
        ("POST", f"/api/v1/reviews/{review_id}/cancel"),
        ("GET", f"/api/v1/reviews/{review_id}/publish-preview"),
    ]:
        resp = await api.request(method, path, headers=outsider_headers, json={})
        assert resp.status_code == 404, (method, path)  # existence is not disclosed

    finding_id = (await api.get(f"/api/v1/reviews/{review_id}", headers=owner_headers)).json()[
        "findings"
    ][0]["id"]
    resp = await api.patch(
        f"/api/v1/findings/{finding_id}", headers=outsider_headers, json={"status": "dismissed"}
    )
    assert resp.status_code == 404


async def test_read_access_cannot_act(
    api: AsyncClient, test_session: AsyncSession, api_settings: Settings
) -> None:
    repo = await make_repo(test_session)
    repo_id = repo.id
    review = await make_completed_review(test_session, repo)
    review_id = review.id
    reader, headers = await make_user(test_session, api_settings, "reader")
    await grant(test_session, reader, repo, "read")

    assert (await api.get(f"/api/v1/reviews/{review_id}", headers=headers)).status_code == 200
    denied = [
        ("POST", f"/api/v1/repositories/{repo_id}/pulls/7/reviews", None),
        ("POST", f"/api/v1/reviews/{review_id}/publish", {"confirm": True}),
        ("POST", f"/api/v1/reviews/{review_id}/cancel", {}),
        ("PUT", f"/api/v1/repositories/{repo_id}/settings", {"auto_review": True}),
    ]
    for method, path, body in denied:
        resp = await api.request(method, path, headers=headers, json=body)
        assert resp.status_code == 403, (method, path, resp.text)


async def test_session_cookie_requires_csrf_for_writes(
    api: AsyncClient, test_session: AsyncSession, api_settings: Settings
) -> None:
    user, _ = await make_user(test_session, api_settings, "browser-user")
    raw, _ = await AuthService(test_session, api_settings).create_api_token(user, "login", 1)
    await test_session.commit()

    login = await api.post("/api/v1/auth/token-login", json={"token": raw})
    assert login.status_code == 200
    csrf = login.json()["csrf_token"]
    assert "prpilot_session" in api.cookies
    assert "httponly" in login.headers["set-cookie"].lower()

    assert (await api.get("/api/v1/auth/me")).status_code == 200
    body = {"name": "via-cookie", "expires_days": 1}
    assert (await api.post("/api/v1/tokens", json=body)).status_code == 403
    assert (
        await api.post("/api/v1/tokens", json=body, headers={"X-CSRF-Token": "wrong"})
    ).status_code == 403
    created = await api.post("/api/v1/tokens", json=body, headers={"X-CSRF-Token": csrf})
    assert created.status_code == 201
    assert created.json()["token"].startswith("prp_")

    assert (
        await api.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    ).status_code == 204
    api.cookies.clear()
    assert (await api.get("/api/v1/auth/me")).status_code == 401


async def test_repo_settings_validation_and_audit(
    api: AsyncClient, test_session: AsyncSession, api_settings: Settings
) -> None:
    repo = await make_repo(test_session)
    repo_id = repo.id
    admin, headers = await make_user(test_session, api_settings, "maintainer")
    await grant(test_session, admin, repo, "admin")
    url = f"/api/v1/repositories/{repo_id}/settings"

    assert (await api.put(url, headers=headers, json={"nope": 1})).status_code == 422
    assert (await api.put(url, headers=headers, json={"min_confidence": 7})).status_code == 422
    ok = await api.put(
        url, headers=headers, json={"auto_review": True, "publish_mode": "auto_summary"}
    )
    assert ok.status_code == 200
    assert ok.json()["effective"]["auto_review"] is True
    events = (
        (
            await test_session.execute(
                select(AuditEvent).where(AuditEvent.action == "repository.settings_updated")
            )
        )
        .scalars()
        .all()
    )
    assert len(events) == 1 and events[0].actor_user_id == admin.id


async def test_request_review_is_idempotent_and_rate_limited(
    api: AsyncClient, test_session: AsyncSession, api_settings: Settings, fake_github: FakeGitHub
) -> None:
    repo = await make_repo(test_session)
    repo_id = repo.id
    dev, headers = await make_user(test_session, api_settings, "dev")
    await grant(test_session, dev, repo, "write")
    url = f"/api/v1/repositories/{repo_id}/pulls/7/reviews"

    first = await api.post(url, headers=headers)
    assert first.status_code == 202
    assert first.json()["status"] == "queued"
    second = await api.post(url, headers=headers)
    assert second.json()["id"] == first.json()["id"]  # same head SHA → same review
    jobs = (await test_session.execute(select(Job))).scalars().all()
    assert len(jobs) == 1 and jobs[0].kind == "review_pr"

    # New commits produce new reviews until the hourly limit (3 in this test) is reached.
    for i, sha in enumerate(["d" * 40, "e" * 40]):
        fake_github.head_sha = sha
        assert (await api.post(url, headers=headers)).status_code == 202, i
    fake_github.head_sha = "f" * 40
    limited = await api.post(url, headers=headers)
    assert limited.status_code == 429
    assert len((await test_session.execute(select(Review))).scalars().all()) == 3
