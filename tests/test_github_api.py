"""API endpoint integration tests for GitHub webhooks and repositories."""

import hashlib
import hmac
import json
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.api.dependencies import get_github_service
from prpilot.core.config import Settings
from prpilot.db.models.repository import Repository
from prpilot.github.auth import GitHubAppAuth
from prpilot.github.client import GitHubClient
from prpilot.main import app
from prpilot.services.github_service import GitHubService


def _sign(payload: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


@pytest.fixture
def override_github_service(test_session: AsyncSession) -> GitHubService:
    settings = Settings(github_webhook_secret=SecretStr("api-test-secret"))
    auth = GitHubAppAuth(app_id="12345", private_key="dummy_key")
    auth.get_installation_token = AsyncMock(return_value="ghs_test_token")  # type: ignore[method-assign]
    client = GitHubClient(auth=auth)

    service = GitHubService(
        session=test_session,
        github_client=client,
        settings=settings,
    )

    async def _get_service_override() -> GitHubService:
        return service

    app.dependency_overrides[get_github_service] = _get_service_override
    return service


@pytest.mark.asyncio
async def test_webhook_api_valid_ping(
    client: AsyncClient,
    override_github_service: GitHubService,
) -> None:
    payload = json.dumps({"zen": "Design for failure."}).encode("utf-8")
    sig = _sign(payload, "api-test-secret")
    delivery_id = str(uuid4())

    response = await client.post(
        "/api/v1/webhooks/github",
        content=payload,
        headers={
            "X-GitHub-Event": "ping",
            "X-GitHub-Delivery": delivery_id,
            "X-Hub-Signature-256": sig,
            "Content-Type": "application/json",
        },
    )

    assert response.status_code == 202
    data = response.json()
    assert data["status"] == "pong"
    assert data["delivery_id"] == delivery_id


@pytest.mark.asyncio
async def test_webhook_api_invalid_signature_returns_401(
    client: AsyncClient,
    override_github_service: GitHubService,
) -> None:
    payload = json.dumps({"zen": "test"}).encode("utf-8")
    delivery_id = str(uuid4())

    response = await client.post(
        "/api/v1/webhooks/github",
        content=payload,
        headers={
            "X-GitHub-Event": "ping",
            "X-GitHub-Delivery": delivery_id,
            "X-Hub-Signature-256": "sha256=invalid_hex_string",
            "Content-Type": "application/json",
        },
    )

    assert response.status_code == 401
    data = response.json()
    assert data["error"] == "GITHUB_WEBHOOK_ERROR"


@pytest.mark.asyncio
async def test_webhook_api_missing_signature_returns_401(
    client: AsyncClient,
    override_github_service: GitHubService,
) -> None:
    payload = json.dumps({"zen": "test"}).encode("utf-8")
    delivery_id = str(uuid4())

    response = await client.post(
        "/api/v1/webhooks/github",
        content=payload,
        headers={
            "X-GitHub-Event": "ping",
            "X-GitHub-Delivery": delivery_id,
            "Content-Type": "application/json",
        },
    )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_webhook_api_duplicate_delivery_idempotent(
    client: AsyncClient,
    override_github_service: GitHubService,
) -> None:
    payload = json.dumps({"zen": "duplicate test"}).encode("utf-8")
    sig = _sign(payload, "api-test-secret")
    delivery_id = str(uuid4())

    headers = {
        "X-GitHub-Event": "ping",
        "X-GitHub-Delivery": delivery_id,
        "X-Hub-Signature-256": sig,
        "Content-Type": "application/json",
    }

    # 1. First delivery
    resp1 = await client.post("/api/v1/webhooks/github", content=payload, headers=headers)
    assert resp1.status_code == 202
    assert resp1.json()["status"] == "pong"

    # 2. Duplicate delivery
    resp2 = await client.post("/api/v1/webhooks/github", content=payload, headers=headers)
    assert resp2.status_code == 202
    assert resp2.json()["status"] == "duplicate"


@pytest.mark.asyncio
async def test_get_repository_api_endpoints(
    client: AsyncClient,
    test_session: AsyncSession,
) -> None:
    # 1. Non-existent repository returns 404
    resp = await client.get("/api/v1/repositories/by-name/missing-owner/missing-repo")
    assert resp.status_code == 404
    assert resp.json()["error"] == "REPOSITORY_NOT_FOUND"

    # 2. Insert repository
    repo = Repository(
        github_repo_id=777888,
        owner="octo-org",
        name="pilot-target",
        full_name="octo-org/pilot-target",
        clone_url="https://github.com/octo-org/pilot-target.git",
        default_branch="main",
        installation_id=555444,
        is_active=True,
    )
    test_session.add(repo)
    await test_session.commit()

    # 3. Retrieve by owner and repo
    resp = await client.get("/api/v1/repositories/by-name/octo-org/pilot-target")
    assert resp.status_code == 200
    data = resp.json()
    assert data["full_name"] == "octo-org/pilot-target"
    assert data["installation_id"] == 555444

    # 4. List by installation ID
    resp = await client.get("/api/v1/repositories/installations/555444")
    assert resp.status_code == 200
    list_data = resp.json()
    assert len(list_data) == 1
    assert list_data[0]["full_name"] == "octo-org/pilot-target"
