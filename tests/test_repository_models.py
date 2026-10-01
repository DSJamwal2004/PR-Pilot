"""Tests for Repository and WebhookDelivery database persistence models."""

from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.db.models.webhook_delivery import WebhookDelivery
from prpilot.db.repositories.repository_repository import RepositoryRepository
from prpilot.db.repositories.webhook_delivery_repository import WebhookDeliveryRepository


@pytest.mark.asyncio
async def test_repository_repository_upsert_and_retrieve(test_session: AsyncSession) -> None:
    repo_repo = RepositoryRepository(test_session)

    # 1. Insert new repository
    r1 = await repo_repo.upsert(
        github_repo_id=111222,
        owner="test-owner",
        name="test-repo",
        full_name="test-owner/test-repo",
        clone_url="https://github.com/test-owner/test-repo.git",
        default_branch="main",
        installation_id=999,
        is_active=True,
    )
    assert r1.id is not None
    assert r1.full_name == "test-owner/test-repo"

    # 2. Retrieve by github_repo_id
    fetched_by_gh_id = await repo_repo.get_by_github_id(111222)
    assert fetched_by_gh_id is not None
    assert fetched_by_gh_id.id == r1.id

    # 3. Retrieve by full_name
    fetched_by_name = await repo_repo.get_by_full_name("test-owner/test-repo")
    assert fetched_by_name is not None
    assert fetched_by_name.id == r1.id

    # 4. Upsert update (e.g. default_branch changed)
    updated = await repo_repo.upsert(
        github_repo_id=111222,
        owner="test-owner",
        name="test-repo",
        full_name="test-owner/test-repo",
        clone_url="https://github.com/test-owner/test-repo.git",
        default_branch="develop",
        installation_id=999,
        is_active=True,
    )
    assert updated.id == r1.id
    assert updated.default_branch == "develop"


@pytest.mark.asyncio
async def test_webhook_delivery_repository_record_and_retrieve(test_session: AsyncSession) -> None:
    deliv_repo = WebhookDeliveryRepository(test_session)
    delivery_id = str(uuid4())

    # Record delivery
    rec = await deliv_repo.record_delivery(
        delivery_id=delivery_id,
        event="issues",
        action="labeled",
        payload_hash="dummy_hash_abc123",
        status="processed",
    )
    assert rec.id is not None
    assert rec.delivery_id == delivery_id
    assert rec.event == "issues"

    # Retrieve delivery
    fetched = await deliv_repo.get_by_delivery_id(delivery_id)
    assert fetched is not None
    assert fetched.id == rec.id
    assert fetched.status == "processed"


@pytest.mark.asyncio
async def test_webhook_delivery_unique_delivery_id_constraint(test_session: AsyncSession) -> None:
    deliv_repo = WebhookDeliveryRepository(test_session)
    delivery_id = str(uuid4())

    await deliv_repo.record_delivery(
        delivery_id=delivery_id,
        event="ping",
        action=None,
        payload_hash="hash1",
        status="processed",
    )
    await test_session.commit()

    # Attempting to record duplicate delivery_id should fail database integrity constraint
    with pytest.raises(IntegrityError):
        test_session.add(
            WebhookDelivery(
                delivery_id=delivery_id,
                event="ping",
                payload_hash="hash2",
                status="processed",
            )
        )
        await test_session.commit()
