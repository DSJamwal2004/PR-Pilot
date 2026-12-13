"""Publishing to (fake) GitHub, and pull_request webhooks."""

from __future__ import annotations

import hashlib
import hmac
import json
from uuid import uuid4

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from prpilot.core.config import Settings
from prpilot.db.models.review import AuditEvent, Publication, Review
from prpilot.github.client import GitHubClient
from prpilot.services.publish_service import auto_publish

from .conftest import (
    HEAD,
    NEW_HEAD,
    WEBHOOK_SECRET,
    FakeGitHub,
    _StaticAuth,
    grant,
    make_completed_review,
    make_repo,
    make_user,
)


async def _writer(session: AsyncSession, settings: Settings) -> tuple[str, dict[str, str], str]:
    repo = await make_repo(session)
    review = await make_completed_review(session, repo)
    user, headers = await make_user(session, settings, "dev")
    await grant(session, user, repo, "write")
    return str(review.id), headers, str(user.id)


async def test_publish_requires_confirmation_and_posts_comment_review(
    api: AsyncClient, test_session: AsyncSession, api_settings: Settings, fake_github: FakeGitHub
) -> None:
    rid, headers, uid = await _writer(test_session, api_settings)

    preview = (await api.get(f"/api/v1/reviews/{rid}/publish-preview", headers=headers)).json()
    assert preview["stale"] is False and len(preview["comments"]) == 2
    assert "<script>" not in preview["body"] + json.dumps(preview["comments"])
    assert fake_github.posted_reviews() == []  # preview posts nothing

    refused = await api.post(f"/api/v1/reviews/{rid}/publish", headers=headers, json={})
    assert refused.status_code == 422
    assert fake_github.posted_reviews() == []

    ok = await api.post(f"/api/v1/reviews/{rid}/publish", headers=headers, json={"confirm": True})
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "published"
    posted = fake_github.posted_reviews()
    assert len(posted) == 1
    assert posted[0]["event"] == "COMMENT"  # never APPROVE / REQUEST_CHANGES
    assert posted[0]["commit_id"] == HEAD
    assert {c["line"] for c in posted[0]["comments"]} == {7, 12}
    assert all("@someone" not in c["body"] for c in posted[0]["comments"])

    again = await api.post(
        f"/api/v1/reviews/{rid}/publish", headers=headers, json={"confirm": True}
    )
    assert again.status_code == 409  # idempotent: no second post
    assert len(fake_github.posted_reviews()) == 1

    audit = (
        (
            await test_session.execute(
                select(AuditEvent).where(AuditEvent.action == "review.published")
            )
        )
        .scalars()
        .all()
    )
    assert len(audit) == 1 and str(audit[0].actor_user_id) == uid


async def test_dismissed_findings_are_not_published(
    api: AsyncClient, test_session: AsyncSession, api_settings: Settings, fake_github: FakeGitHub
) -> None:
    rid, headers, _ = await _writer(test_session, api_settings)
    detail = (await api.get(f"/api/v1/reviews/{rid}", headers=headers)).json()
    target = next(f for f in detail["findings"] if f["severity"] == "high")
    resp = await api.patch(
        f"/api/v1/findings/{target['id']}", headers=headers,
        json={"status": "dismissed", "reason": "false positive"},
    )  # fmt: skip
    assert resp.status_code == 200 and resp.json()["status"] == "dismissed"
    event = (
        await test_session.execute(
            select(AuditEvent).where(AuditEvent.action == "finding.dismissed")
        )
    ).scalar_one()
    assert event.target_id == target["id"]
    assert event.details["reason"] == "false positive"
    assert event.details["review_id"] == str(rid)
    await api.post(f"/api/v1/reviews/{rid}/publish", headers=headers, json={"confirm": True})
    lines = {c["line"] for c in fake_github.posted_reviews()[0]["comments"]}
    assert lines == {12}


async def test_stale_head_blocks_publishing_unless_allowed(
    api: AsyncClient, test_session: AsyncSession, api_settings: Settings, fake_github: FakeGitHub
) -> None:
    rid, headers, _ = await _writer(test_session, api_settings)
    fake_github.head_sha = NEW_HEAD
    preview = (await api.get(f"/api/v1/reviews/{rid}/publish-preview", headers=headers)).json()
    assert preview["stale"] is True
    blocked = await api.post(
        f"/api/v1/reviews/{rid}/publish", headers=headers, json={"confirm": True}
    )
    assert blocked.status_code == 409
    assert fake_github.posted_reviews() == []
    allowed = await api.post(
        f"/api/v1/reviews/{rid}/publish",
        headers=headers,
        json={"confirm": True, "allow_stale": True},
    )
    assert allowed.status_code == 200
    assert fake_github.posted_reviews()[0]["commit_id"] == HEAD  # pinned to the reviewed commit


async def test_rejected_inline_positions_fall_back_to_summary(
    api: AsyncClient, test_session: AsyncSession, api_settings: Settings, fake_github: FakeGitHub
) -> None:
    rid, headers, _ = await _writer(test_session, api_settings)
    calls = {"n": 0}

    def reviews(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if json.loads(request.content).get("comments"):
            return httpx.Response(422, json={"message": "Line could not be resolved"})
        return httpx.Response(200, json={"id": 5, "html_url": "https://github.com/x"})

    fake_github.handlers[("POST", "/repos/acme/app/pulls/7/reviews")] = reviews
    resp = await api.post(f"/api/v1/reviews/{rid}/publish", headers=headers, json={"confirm": True})
    assert resp.status_code == 200
    assert resp.json()["inline_count"] == 0 and calls["n"] == 2


async def test_github_failure_is_recorded_not_hidden(
    api: AsyncClient, test_session: AsyncSession, api_settings: Settings, fake_github: FakeGitHub
) -> None:
    rid, headers, _ = await _writer(test_session, api_settings)
    fake_github.review_status = 403
    resp = await api.post(f"/api/v1/reviews/{rid}/publish", headers=headers, json={"confirm": True})
    assert resp.status_code == 502
    pub = (await test_session.execute(select(Publication))).scalar_one()
    assert pub.status == "failed" and pub.error


# ------------------------------------------------------------------ webhooks


def _signed(
    event: str, payload: dict[str, object], secret: str = WEBHOOK_SECRET
) -> tuple[bytes, dict[str, str]]:
    body = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return body, {
        "X-GitHub-Event": event,
        "X-GitHub-Delivery": str(uuid4()),
        "X-Hub-Signature-256": sig,
        "Content-Type": "application/json",
    }


def _pr_event(action: str, head: str = HEAD, draft: bool = False) -> dict[str, object]:
    return {
        "action": action,
        "repository": {"id": 4242, "full_name": "acme/app"},
        "installation": {"id": 99},
        "pull_request": {
            "number": 7, "title": "Add user lookup", "draft": draft, "state": "open",
            "user": {"login": "dev"}, "html_url": "https://github.com/acme/app/pull/7",
            "head": {"sha": head, "ref": "feature"}, "base": {"sha": "c" * 40, "ref": "main"},
        },
    }  # fmt: skip


async def test_pull_request_webhook_queues_review_when_enabled(
    api: AsyncClient, test_session: AsyncSession
) -> None:
    await make_repo(test_session, auto_review=True)
    body, headers = _signed("pull_request", _pr_event("opened"))
    resp = await api.post("/api/v1/webhooks/github", content=body, headers=headers)
    assert resp.status_code == 202, resp.text
    assert resp.json()["status"] == "accepted" and resp.json()["review_id"]

    replay = await api.post("/api/v1/webhooks/github", content=body, headers=headers)
    assert replay.json()["status"] == "duplicate"

    body, headers = _signed("pull_request", _pr_event("synchronize", head=NEW_HEAD))
    assert (await api.post("/api/v1/webhooks/github", content=body, headers=headers)).json()[
        "status"
    ] == "accepted"
    statuses = sorted(r.status for r in (await test_session.execute(select(Review))).scalars())
    assert statuses == ["cancelled", "queued"]  # the superseded review was cancelled

    body, headers = _signed("pull_request", _pr_event("closed", head=NEW_HEAD))
    assert (
        await api.post("/api/v1/webhooks/github", content=body, headers=headers)
    ).status_code == 202
    statuses = sorted(r.status for r in (await test_session.execute(select(Review))).scalars())
    assert statuses == ["cancelled", "cancelled"]


async def test_pull_request_webhook_respects_settings_and_signature(
    api: AsyncClient, test_session: AsyncSession
) -> None:
    await make_repo(test_session)  # auto_review defaults to off
    body, headers = _signed("pull_request", _pr_event("opened"))
    resp = await api.post("/api/v1/webhooks/github", content=body, headers=headers)
    assert resp.json()["status"] == "ignored"

    body, headers = _signed("pull_request", _pr_event("opened"), secret="wrong-secret")
    assert (
        await api.post("/api/v1/webhooks/github", content=body, headers=headers)
    ).status_code == 401
    assert (await test_session.execute(select(Review))).scalars().all() == []


# ------------------------------------------------------------------ auto-publish


@pytest.mark.parametrize(
    ("mode", "expected", "inline"),
    [("manual", "manual", None), ("auto_summary", "published", 0), ("auto_review", "published", 2)],
)
async def test_auto_publish_follows_admin_mode(
    test_engine: AsyncEngine,
    test_session: AsyncSession,
    api_settings: Settings,
    fake_github: FakeGitHub,
    mode: str,
    expected: str,
    inline: int | None,
) -> None:
    repo = await make_repo(test_session, publish_mode=mode)
    review = await make_completed_review(test_session, repo)
    client = GitHubClient(
        auth=_StaticAuth(),  # type: ignore[arg-type]
        transport=httpx.MockTransport(fake_github),
        retry_base_delay=0,
    )
    factory = async_sessionmaker(test_engine, expire_on_commit=False)
    result = await auto_publish(factory, api_settings, client, review.id)
    assert result == expected
    posted = fake_github.posted_reviews()
    if inline is None:
        assert posted == []
    else:
        assert len(posted) == 1 and posted[0]["event"] == "COMMENT"
        assert len(posted[0].get("comments") or []) == inline
        # Idempotent: a second run (e.g. a retried job) does not post again.
        assert await auto_publish(factory, api_settings, client, review.id) == "skipped"
        assert len(fake_github.posted_reviews()) == 1
