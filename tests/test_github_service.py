"""Tests for GitHubService coordinating webhooks, repository state, and task creation."""

import hashlib
import hmac
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.core.config import Settings
from prpilot.core.errors import GitHubWebhookError
from prpilot.db.repositories.repository_repository import RepositoryRepository
from prpilot.db.repositories.task_repository import TaskRepository
from prpilot.db.repositories.webhook_delivery_repository import WebhookDeliveryRepository
from prpilot.github.auth import GitHubAppAuth
from prpilot.github.client import GitHubClient
from prpilot.services.github_service import GitHubService


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        github_app_id="12345",
        github_webhook_secret=SecretStr("test-webhook-secret"),
        enable_issue_agent=True,
    )


@pytest.fixture
def mock_github_client() -> GitHubClient:
    auth = GitHubAppAuth(app_id="12345", private_key="dummy_key")
    auth.get_installation_token = AsyncMock(return_value="ghs_test_token")  # type: ignore[method-assign]
    client = GitHubClient(auth=auth)
    return client


def _sign_payload(payload_bytes: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


@pytest.mark.asyncio
async def test_github_service_handle_ping(
    test_session: AsyncSession,
    mock_github_client: GitHubClient,
    test_settings: Settings,
) -> None:
    service = GitHubService(
        session=test_session,
        github_client=mock_github_client,
        settings=test_settings,
    )

    payload = {"zen": "Keep it logically awesome."}
    payload_bytes = json.dumps(payload).encode("utf-8")
    sig = _sign_payload(payload_bytes, "test-webhook-secret")
    delivery_id = str(uuid4())

    res = await service.handle_webhook(
        delivery_id=delivery_id,
        event="ping",
        raw_payload=payload_bytes,
        signature_header=sig,
    )

    assert res["status"] == "pong"
    assert res["delivery_id"] == delivery_id

    # Verify delivery record in database
    delivery_repo = WebhookDeliveryRepository(test_session)
    rec = await delivery_repo.get_by_delivery_id(delivery_id)
    assert rec is not None
    assert rec.status == "processed"
    assert rec.event == "ping"


@pytest.mark.asyncio
async def test_github_service_invalid_signature_raises(
    test_session: AsyncSession,
    mock_github_client: GitHubClient,
    test_settings: Settings,
) -> None:
    service = GitHubService(
        session=test_session,
        github_client=mock_github_client,
        settings=test_settings,
    )

    payload_bytes = b'{"action": "ping"}'

    with pytest.raises(GitHubWebhookError, match="Invalid or missing GitHub webhook signature"):
        await service.handle_webhook(
            delivery_id=str(uuid4()),
            event="ping",
            raw_payload=payload_bytes,
            signature_header="sha256=invalid_signature",
        )


@pytest.mark.asyncio
async def test_github_service_duplicate_delivery(
    test_session: AsyncSession,
    mock_github_client: GitHubClient,
    test_settings: Settings,
) -> None:
    service = GitHubService(
        session=test_session,
        github_client=mock_github_client,
        settings=test_settings,
    )

    payload_bytes = json.dumps({"zen": "duplicate check"}).encode("utf-8")
    sig = _sign_payload(payload_bytes, "test-webhook-secret")
    delivery_id = str(uuid4())

    # First delivery
    res1 = await service.handle_webhook(
        delivery_id=delivery_id,
        event="ping",
        raw_payload=payload_bytes,
        signature_header=sig,
    )
    assert res1["status"] == "pong"

    # Second delivery with same delivery ID
    res2 = await service.handle_webhook(
        delivery_id=delivery_id,
        event="ping",
        raw_payload=payload_bytes,
        signature_header=sig,
    )
    assert res2["status"] == "duplicate"
    assert res2["message"] == "Webhook delivery already processed."


@pytest.mark.asyncio
async def test_github_service_issues_labeled_pr_pilot(
    test_session: AsyncSession,
    mock_github_client: GitHubClient,
    test_settings: Settings,
) -> None:
    service = GitHubService(
        session=test_session,
        github_client=mock_github_client,
        settings=test_settings,
    )

    payload = {
        "action": "labeled",
        "label": {"name": "pr-pilot"},
        "repository": {
            "id": 1234567,
            "name": "demo-repo",
            "full_name": "test-org/demo-repo",
            "clone_url": "https://github.com/test-org/demo-repo.git",
            "default_branch": "main",
            "owner": {"login": "test-org"},
        },
        "installation": {"id": 888999},
        "issue": {
            "number": 101,
            "title": "Fix memory leak in buffer",
            "body": "Detailed description of the issue",
            "user": {"login": "dev_user"},
        },
    }
    payload_bytes = json.dumps(payload).encode("utf-8")
    sig = _sign_payload(payload_bytes, "test-webhook-secret")
    delivery_id = str(uuid4())

    res = await service.handle_webhook(
        delivery_id=delivery_id,
        event="issues",
        raw_payload=payload_bytes,
        signature_header=sig,
    )

    assert res["status"] == "accepted"
    assert res["event"] == "issues"
    assert "task_id" in res

    # 1. Verify Repository persisted
    repo_repo = RepositoryRepository(test_session)
    repo = await repo_repo.get_by_full_name("test-org/demo-repo")
    assert repo is not None
    assert repo.github_repo_id == 1234567
    assert repo.installation_id == 888999

    # 2. Verify Task persisted
    task_repo = TaskRepository(test_session)
    task = await task_repo.get_by_id(res["task_id"])
    assert task is not None
    assert task.title == "Fix memory leak in buffer"
    assert task.issue_number == 101
    assert task.repo_id == "test-org/demo-repo"


@pytest.mark.asyncio
async def test_github_service_issues_labeled_other_label_ignored(
    test_session: AsyncSession,
    mock_github_client: GitHubClient,
    test_settings: Settings,
) -> None:
    service = GitHubService(
        session=test_session,
        github_client=mock_github_client,
        settings=test_settings,
    )

    payload = {
        "action": "labeled",
        "label": {"name": "documentation"},
        "repository": {"id": 1234567, "name": "demo-repo", "owner": {"login": "test-org"}},
        "issue": {"number": 101, "title": "Docs update"},
    }
    payload_bytes = json.dumps(payload).encode("utf-8")
    sig = _sign_payload(payload_bytes, "test-webhook-secret")
    delivery_id = str(uuid4())

    res = await service.handle_webhook(
        delivery_id=delivery_id,
        event="issues",
        raw_payload=payload_bytes,
        signature_header=sig,
    )

    assert res["status"] == "ignored"

    # Verify no tasks created
    task_repo = TaskRepository(test_session)
    tasks = await task_repo.list()
    assert len(tasks) == 0


@pytest.mark.asyncio
async def test_github_service_unsupported_event_ignored(
    test_session: AsyncSession,
    mock_github_client: GitHubClient,
    test_settings: Settings,
) -> None:
    service = GitHubService(
        session=test_session,
        github_client=mock_github_client,
        settings=test_settings,
    )

    payload = {"action": "created", "starred_at": "2026-09-30T00:00:00Z"}
    payload_bytes = json.dumps(payload).encode("utf-8")
    sig = _sign_payload(payload_bytes, "test-webhook-secret")
    delivery_id = str(uuid4())

    res = await service.handle_webhook(
        delivery_id=delivery_id,
        event="star",
        raw_payload=payload_bytes,
        signature_header=sig,
    )

    assert res["status"] == "ignored"
    assert res["event"] == "star"


@pytest.mark.asyncio
async def test_github_service_prepare_repository_workspace(
    test_session: AsyncSession,
    mock_github_client: GitHubClient,
    test_settings: Settings,
) -> None:
    repo_repo = RepositoryRepository(test_session)
    await repo_repo.upsert(
        github_repo_id=123,
        owner="owner",
        name="repo",
        full_name="owner/repo",
        clone_url="https://github.com/owner/repo.git",
        default_branch="main",
        installation_id=456,
        is_active=True,
    )

    git_manager = AsyncMock()
    workspace_manager = MagicMock()
    workspace_manager.create_workspace.return_value = Path("/tmp/workspaces/run-123")
    workspace_manager.get_repo_path.return_value = Path("/tmp/workspaces/run-123/repo")

    service = GitHubService(
        session=test_session,
        github_client=mock_github_client,
        git_manager=git_manager,
        workspace_manager=workspace_manager,
        settings=test_settings,
    )

    run_id = uuid4()
    ws_path = await service.prepare_repository_workspace(run_id, "owner/repo")
    assert ws_path == Path("/tmp/workspaces/run-123")
    assert workspace_manager.create_workspace.called
    assert git_manager.clone.called
    assert workspace_manager.sync_sandbox_view.called


@pytest.mark.asyncio
async def test_github_service_get_or_sync_repository(
    test_session: AsyncSession,
    mock_github_client: GitHubClient,
    test_settings: Settings,
) -> None:
    mock_github_client.get_repository = AsyncMock(  # type: ignore[method-assign]
        return_value={
            "id": 888777,
            "name": "synced-repo",
            "full_name": "sync-org/synced-repo",
            "clone_url": "https://github.com/sync-org/synced-repo.git",
            "default_branch": "main",
        }
    )

    service = GitHubService(
        session=test_session,
        github_client=mock_github_client,
        settings=test_settings,
    )

    repo = await service.get_or_sync_repository(999, "sync-org", "synced-repo")
    assert repo.github_repo_id == 888777
    assert repo.full_name == "sync-org/synced-repo"

    # Verify persisted in database
    repo_repo = RepositoryRepository(test_session)
    persisted = await repo_repo.get_by_full_name("sync-org/synced-repo")
    assert persisted is not None
    assert persisted.id == repo.id


@pytest.mark.asyncio
async def test_github_service_installation_events(
    test_session: AsyncSession,
    mock_github_client: GitHubClient,
    test_settings: Settings,
) -> None:
    service = GitHubService(
        session=test_session,
        github_client=mock_github_client,
        settings=test_settings,
    )

    payload = {
        "action": "created",
        "installation": {"id": 112233},
        "repositories": [
            {"id": 1001, "full_name": "org/repo-one"},
            {"id": 1002, "full_name": "org/repo-two"},
        ],
    }
    payload_bytes = json.dumps(payload).encode("utf-8")
    sig = _sign_payload(payload_bytes, "test-webhook-secret")
    delivery_id = str(uuid4())

    res = await service.handle_webhook(
        delivery_id=delivery_id,
        event="installation",
        raw_payload=payload_bytes,
        signature_header=sig,
    )

    assert res["status"] == "processed"
    assert res["event"] == "installation"

    repo_repo = RepositoryRepository(test_session)
    r1 = await repo_repo.get_by_full_name("org/repo-one")
    r2 = await repo_repo.get_by_full_name("org/repo-two")
    assert r1 is not None
    assert r2 is not None
    assert r1.is_active is True
    assert r2.is_active is True
