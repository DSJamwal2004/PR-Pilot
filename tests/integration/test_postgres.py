"""Behaviour that only PostgreSQL can demonstrate: row locking and partial unique indexes."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from prpilot.core.config import Settings
from prpilot.db.models.job import Job, JobKind, JobStatus
from prpilot.db.models.repository import Repository
from prpilot.db.models.review import Review
from prpilot.db.models.webhook_delivery import WebhookDelivery
from prpilot.db.repositories.job_repository import JobRepository
from prpilot.services.review_service import ReviewService

from .conftest import URL

pytestmark = pytest.mark.skipif(not URL, reason="PRPILOT_TEST_DATABASE_URL not set")

SETTINGS = Settings(_env_file=None)  # type: ignore[call-arg]


async def _repo(factory: async_sessionmaker[AsyncSession]) -> Repository:
    async with factory() as s:
        repo = Repository(
            github_repo_id=1, owner="acme", name="app", full_name="acme/app", clone_url="",
            default_branch="main", installation_id=1, is_active=True,
        )  # fmt: skip
        s.add(repo)
        await s.commit()
        return repo


def _pr(head: str) -> dict[str, object]:
    return {
        "number": 1, "title": "t", "user": {"login": "d"},
        "head": {"sha": head, "ref": "f"}, "base": {"sha": "0" * 40, "ref": "main"},
    }  # fmt: skip


async def test_concurrent_workers_never_lease_the_same_job(
    pg_factory: async_sessionmaker[AsyncSession],
) -> None:
    repo = await _repo(pg_factory)
    async with pg_factory() as s:
        for i in range(20):
            await ReviewService(s, SETTINGS).request_review(
                repo, _pr(f"{i:040x}"), trigger="manual", user_id=None
            )
        await s.commit()

    async def worker(name: str) -> list[str]:
        leased: list[str] = []
        while True:
            async with pg_factory() as s:
                job = await JobRepository(s).lease_next(
                    JobKind.REVIEW_PR.value, name, 60, datetime.now(UTC)
                )
                await s.commit()
            if job is None:
                return leased
            leased.append(str(job.id))
            await asyncio.sleep(0)

    results = await asyncio.gather(*(worker(f"w{i}") for i in range(6)))
    all_ids = [j for r in results for j in r]
    assert len(all_ids) == 20
    assert len(set(all_ids)) == 20  # SKIP LOCKED: no job handed out twice
    async with pg_factory() as s:
        leased = await s.scalar(
            select(func.count(Job.id)).where(Job.status == JobStatus.LEASED.value)
        )
        assert leased == 20


async def test_only_one_active_review_per_head_under_race(
    pg_factory: async_sessionmaker[AsyncSession],
) -> None:
    repo = await _repo(pg_factory)
    head = "a" * 40

    async def request() -> str:
        async with pg_factory() as s:
            review, _ = await ReviewService(s, SETTINGS).request_review(
                repo, _pr(head), trigger="webhook", user_id=None
            )
            await s.commit()
            return str(review.id)

    ids = await asyncio.gather(*(request() for _ in range(8)), return_exceptions=True)
    successes = {i for i in ids if isinstance(i, str)}
    assert len(successes) == 1, ids
    async with pg_factory() as s:
        count = await s.scalar(select(func.count(Review.id)).where(Review.head_sha == head))
        jobs = await s.scalar(select(func.count(Job.id)))
    assert count == 1 and jobs == 1


async def test_webhook_delivery_ids_are_unique(
    pg_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with pg_factory() as s:
        s.add(WebhookDelivery(delivery_id="d1", event="ping", payload_hash="x", status="processed"))
        await s.commit()
    with pytest.raises(IntegrityError):
        async with pg_factory() as s:
            s.add(
                WebhookDelivery(
                    delivery_id="d1", event="ping", payload_hash="x", status="processed"
                )
            )
            await s.commit()
