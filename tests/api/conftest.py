"""Fixtures for API tests that exercise real authentication and authorisation.

GitHub is replaced by an in-process fake served through ``httpx.MockTransport``; it
records every request so tests can assert exactly what would have been posted.
"""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.api.dependencies import get_oauth_client, get_optional_github_client
from prpilot.core.config import Settings, get_settings
from prpilot.db.models.repository import Repository
from prpilot.db.models.review import (
    RepositoryAccess,
    Review,
    ReviewFileRecord,
    ReviewFinding,
    User,
)
from prpilot.db.session import get_db_session
from prpilot.github.client import GitHubClient
from prpilot.main import app
from prpilot.services.auth_service import AuthService

HEAD = "a" * 40
NEW_HEAD = "b" * 40
BASE = "c" * 40
WEBHOOK_SECRET = "api-webhook-secret"


@dataclass
class FakeGitHub:
    head_sha: str = HEAD
    requests: list[httpx.Request] = field(default_factory=list)
    review_status: int = 200
    handlers: dict[tuple[str, str], Callable[[httpx.Request], httpx.Response]] = field(
        default_factory=dict
    )

    def pr(self, number: int = 7) -> dict[str, Any]:
        return {
            "number": number,
            "title": "Add user lookup",
            "user": {"login": "dev"},
            "state": "open",
            "draft": False,
            "html_url": f"https://github.com/acme/app/pull/{number}",
            "updated_at": "2026-12-01T00:00:00Z",
            "head": {"sha": self.head_sha, "ref": "feature"},
            "base": {"sha": BASE, "ref": "main"},
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        key = (request.method, request.url.path)
        if key in self.handlers:
            return self.handlers[key](request)
        path = request.url.path
        if request.method == "GET" and path.startswith("/repos/acme/app/pulls/"):
            return httpx.Response(200, json=self.pr(int(path.rsplit("/", 1)[1])))
        if request.method == "GET" and path == "/repos/acme/app/pulls":
            return httpx.Response(200, json=[self.pr(7)])
        if request.method == "POST" and path.endswith("/reviews"):
            if self.review_status != 200:
                return httpx.Response(self.review_status, json={"message": "Unprocessable"})
            return httpx.Response(
                200, json={"id": 991, "html_url": "https://github.com/acme/app/pull/7#review"}
            )
        return httpx.Response(404, json={"message": "Not Found"})

    def posted_reviews(self) -> list[dict[str, Any]]:
        return [
            json.loads(r.content)
            for r in self.requests
            if r.method == "POST" and r.url.path.endswith("/reviews")
        ]


class _StaticAuth:
    """Stands in for GitHubAppAuth: returns a fixed installation token."""

    async def get_installation_token(self, installation_id: int) -> str:
        return "ghs_test_installation_token"

    def create_jwt(self) -> str:
        return "app-jwt-test"


@pytest.fixture
def api_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        session_secret=SecretStr("test-session-secret-" + "x" * 32),
        github_webhook_secret=SecretStr(WEBHOOK_SECRET),
        review_rate_limit_per_hour=3,
    )


@pytest.fixture
def fake_github() -> FakeGitHub:
    return FakeGitHub()


@pytest.fixture
async def api(
    test_session: AsyncSession, api_settings: Settings, fake_github: FakeGitHub
) -> AsyncGenerator[AsyncClient, None]:
    """HTTP client with real authentication (no principal override)."""

    async def override_db() -> AsyncGenerator[AsyncSession, None]:
        try:
            yield test_session
            await test_session.commit()
        except Exception:
            await test_session.rollback()
            raise

    client = GitHubClient(
        auth=_StaticAuth(),  # type: ignore[arg-type]
        transport=httpx.MockTransport(fake_github),
        retry_base_delay=0,
    )
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_settings] = lambda: api_settings
    app.dependency_overrides[get_optional_github_client] = lambda: client
    app.dependency_overrides[get_oauth_client] = lambda: client
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
        yield ac
    app.dependency_overrides.clear()


async def make_user(
    session: AsyncSession, settings: Settings, login: str, *, admin: bool = False
) -> tuple[User, dict[str, str]]:
    auth = AuthService(session, settings)
    user = await auth.get_or_create_local_user(login, admin=admin)
    raw, _ = await auth.create_api_token(user, "test", 1)
    await session.commit()
    return user, {"Authorization": f"Bearer {raw}"}


async def make_repo(session: AsyncSession, **settings: Any) -> Repository:
    repo = Repository(
        github_repo_id=4242,
        owner="acme",
        name="app",
        full_name="acme/app",
        clone_url="https://github.com/acme/app.git",
        default_branch="main",
        installation_id=99,
        is_active=True,
        review_settings=settings,
    )
    session.add(repo)
    await session.commit()
    return repo


async def grant(session: AsyncSession, user: User, repo: Repository, permission: str) -> None:
    session.add(RepositoryAccess(user_id=user.id, repository_id=repo.id, permission=permission))
    await session.commit()


async def make_completed_review(session: AsyncSession, repo: Repository) -> Review:
    review = Review(
        repository_id=repo.id,
        pr_number=7,
        head_sha=HEAD,
        base_sha=BASE,
        status="completed",
        trigger="manual",
        overall_risk="high",
        summary={"summary": "Adds a user lookup."},
        stats={"files_total": 1},
        limitations=[],
        test_suggestions=[],
        settings_snapshot={},
    )
    session.add(review)
    await session.flush()
    session.add(
        ReviewFileRecord(
            review_id=review.id,
            path="app/users.py",
            change="modified",
            kind="source",
            language="python",
            additions=3,
            deletions=1,
            state="reviewed",
            commentable_ranges=[[1, 12]],
        )  # fmt: skip
    )
    for i, (sev, line) in enumerate([("high", 7), ("low", 12)]):
        session.add(
            ReviewFinding(
                review_id=review.id,
                fingerprint=f"fp{i}",
                source="llm",
                category="bug",
                severity=sev,
                confidence=0.9,
                verification="confirmed",
                path="app/users.py",
                start_line=line,
                end_line=line,
                anchor_line=line,
                title=f"Finding {i}",
                description="Something is wrong <script>x</script> @someone",
                evidence="return items[0 : n - 1]",
            )  # fmt: skip
        )
    await session.commit()
    return review


def review_id(review: Review) -> UUID:
    return review.id
