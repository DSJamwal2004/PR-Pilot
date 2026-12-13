"""Review worker: queue leasing, execution, retries and failure handling."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from support.seeded import git, make_seeded_repo, scripted_responder

from prpilot.core.config import Settings
from prpilot.db.models.job import Job, JobStatus
from prpilot.db.models.repository import Repository
from prpilot.db.models.review import LLMCall, Review, ReviewFinding
from prpilot.llm.scripted import ScriptedProvider
from prpilot.review.source import ReviewSnapshot, snapshot_from_local
from prpilot.services.review_service import (
    RetryableReviewError,
    ReviewExecutor,
    ReviewService,
)
from prpilot.worker.review_worker import ReviewWorker


@pytest.fixture
def factory(test_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(test_engine, expire_on_commit=False)


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None, llm_provider="scripted")  # type: ignore[call-arg]


async def _queue_review(
    factory: async_sessionmaker[AsyncSession], settings: Settings, repo_dir: Path
) -> Any:
    async with factory() as session:
        repo = Repository(
            github_repo_id=1, owner="acme", name="app", full_name="acme/app",
            clone_url="", default_branch="main", installation_id=1, is_active=True,
        )  # fmt: skip
        session.add(repo)
        await session.flush()
        pr = {
            "number": 3, "title": "t", "user": {"login": "dev"},
            "head": {"sha": git(repo_dir, "rev-parse", "feature"), "ref": "feature"},
            "base": {"sha": git(repo_dir, "rev-parse", "main"), "ref": "main"},
        }  # fmt: skip
        review, created = await ReviewService(session, settings).request_review(
            repo, pr, trigger="manual", user_id=None
        )
        await session.commit()
        assert created
        return review.id


def _local_loader(repo_dir: Path) -> Any:
    async def load(review: Review, repo: Repository, workdir: Path) -> ReviewSnapshot:
        return await snapshot_from_local(repo_dir, "main", "feature")

    return load


async def test_worker_runs_queued_review_to_completion(
    tmp_path: Path, factory: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    repo_dir = make_seeded_repo(tmp_path / "repo")
    review_id = await _queue_review(factory, settings, repo_dir)
    executor = ReviewExecutor(
        factory, settings, lambda: ScriptedProvider(scripted_responder),
        snapshot_loader=_local_loader(repo_dir),
    )  # fmt: skip
    worker = ReviewWorker(factory, executor, settings, worker_id="w1")

    assert await worker.run_once() is True
    assert await worker.run_once() is False  # queue drained

    async with factory() as session:
        review = await session.get(Review, review_id)
        assert review is not None and review.status == "completed"
        assert review.overall_risk == "critical"
        findings = (await session.execute(select(ReviewFinding))).scalars().all()
        assert {f.title for f in findings} >= {"SQL injection in get_user", "Off-by-one in page()"}
        assert all(f.evidence for f in findings)
        assert len((await session.execute(select(LLMCall))).scalars().all()) == 3
        job = (await session.execute(select(Job))).scalar_one()
        assert job.status == JobStatus.COMPLETED.value


async def test_transient_errors_retry_then_fail_the_review(
    tmp_path: Path, factory: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    repo_dir = make_seeded_repo(tmp_path / "repo")
    review_id = await _queue_review(factory, settings, repo_dir)

    async def flaky(review: Review, repo: Repository, workdir: Path) -> ReviewSnapshot:
        raise RetryableReviewError("GitHub rate limited")

    executor = ReviewExecutor(factory, settings, lambda: ScriptedProvider(), snapshot_loader=flaky)
    worker = ReviewWorker(factory, executor, settings, worker_id="w1")

    assert await worker.run_once() is True
    async with factory() as session:
        job = (await session.execute(select(Job))).scalar_one()
        assert job.status == JobStatus.PENDING.value
        assert job.available_at is not None and job.last_error == "GitHub rate limited"
        # Backoff: the job is not leasable again immediately.
    assert await worker.run_once() is False

    async with factory() as session:  # make the backoff elapse, and exhaust attempts
        job = (await session.execute(select(Job))).scalar_one()
        job.available_at = None
        job.attempts = job.max_attempts - 1
        await session.commit()
    assert await worker.run_once() is True

    async with factory() as session:
        job = (await session.execute(select(Job))).scalar_one()
        review = await session.get(Review, review_id)
        assert job.status == JobStatus.DEAD.value
        assert review is not None and review.status == "failed"
        assert "Gave up" in (review.error or "")


async def test_unexpected_crash_marks_review_failed(
    tmp_path: Path, factory: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    repo_dir = make_seeded_repo(tmp_path / "repo")
    review_id = await _queue_review(factory, settings, repo_dir)

    async def broken(review: Review, repo: Repository, workdir: Path) -> ReviewSnapshot:
        raise RuntimeError("boom")

    executor = ReviewExecutor(factory, settings, lambda: ScriptedProvider(), snapshot_loader=broken)
    assert await ReviewWorker(factory, executor, settings).run_once() is True
    async with factory() as session:
        review = await session.get(Review, review_id)
        assert review is not None and review.status == "failed"
        assert review.error  # surfaced, not swallowed


async def test_cancelled_review_is_not_executed(
    tmp_path: Path, factory: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    repo_dir = make_seeded_repo(tmp_path / "repo")
    review_id = await _queue_review(factory, settings, repo_dir)
    async with factory() as session:
        review = await session.get(Review, review_id)
        assert review is not None
        await ReviewService(session, settings).cancel(review, None, "not needed")
        await session.commit()

    provider = ScriptedProvider(scripted_responder)
    executor = ReviewExecutor(
        factory, settings, lambda: provider, snapshot_loader=_local_loader(repo_dir)
    )
    assert await ReviewWorker(factory, executor, settings).run_once() is False  # job removed
    assert provider.requests == []
