"""Review worker: queue leasing, execution, retries and failure handling."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from support.seeded import git, make_seeded_repo, scripted_responder

from prpilot.core.config import Settings
from prpilot.core.errors import GitError, LLMError, LLMUnavailableError
from prpilot.db.models.job import Job, JobStatus
from prpilot.db.models.repository import Repository
from prpilot.db.models.review import LLMCall, Review, ReviewFinding, UserSession
from prpilot.llm.base import LLMRequest
from prpilot.llm.scripted import ScriptedProvider
from prpilot.review.source import ReviewSnapshot, snapshot_from_local
from prpilot.services.auth_service import AuthService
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


def _failing_provider(error: LLMError) -> ScriptedProvider:
    def respond(request: LLMRequest) -> str:
        raise error

    return ScriptedProvider(respond)


async def test_busy_model_requeues_the_review_then_recovers(
    tmp_path: Path, factory: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    repo_dir = make_seeded_repo(tmp_path / "repo")
    review_id = await _queue_review(factory, settings, repo_dir)
    providers = [
        _failing_provider(LLMUnavailableError("503 high demand")),
        ScriptedProvider(scripted_responder),
    ]
    executor = ReviewExecutor(
        factory, settings, lambda: providers.pop(0), snapshot_loader=_local_loader(repo_dir)
    )
    worker = ReviewWorker(factory, executor, settings, worker_id="w1")

    assert await worker.run_once() is True
    async with factory() as session:
        review = await session.get(Review, review_id)
        job = (await session.execute(select(Job))).scalar_one()
        assert review is not None and review.status == "queued"
        assert "Will retry automatically" in (review.error or "")
        assert job.status == JobStatus.PENDING.value
        assert (await session.execute(select(ReviewFinding))).scalars().all() == []
        job.available_at = None
        await session.commit()

    assert await worker.run_once() is True
    async with factory() as session:
        review = await session.get(Review, review_id)
        assert review is not None and review.status == "completed" and review.error is None


async def test_busy_model_on_the_last_attempt_keeps_static_findings(
    tmp_path: Path, factory: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    repo_dir = make_seeded_repo(tmp_path / "repo")
    review_id = await _queue_review(factory, settings, repo_dir)
    async with factory() as session:
        job = (await session.execute(select(Job))).scalar_one()
        job.attempts = job.max_attempts - 1
        await session.commit()
    provider = _failing_provider(LLMUnavailableError("503 high demand"))
    executor = ReviewExecutor(
        factory, settings, lambda: provider, snapshot_loader=_local_loader(repo_dir)
    )
    assert await ReviewWorker(factory, executor, settings).run_once() is True
    async with factory() as session:
        review = await session.get(Review, review_id)
        assert review is not None and review.status == "failed"
        assert "unavailable" in (review.error or "")
        assert (await session.execute(select(ReviewFinding))).scalars().all()


async def test_permanent_model_error_fails_without_retry(
    tmp_path: Path, factory: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    repo_dir = make_seeded_repo(tmp_path / "repo")
    review_id = await _queue_review(factory, settings, repo_dir)
    provider = _failing_provider(LLMError("authentication failed"))
    executor = ReviewExecutor(
        factory, settings, lambda: provider, snapshot_loader=_local_loader(repo_dir)
    )
    worker = ReviewWorker(factory, executor, settings)
    assert await worker.run_once() is True
    async with factory() as session:
        review = await session.get(Review, review_id)
        assert review is not None and review.status == "failed"
    assert await worker.run_once() is False


# ------------------------------------------------------------ worker housekeeping


async def test_review_over_the_time_limit_fails_with_a_reason(
    tmp_path: Path, factory: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    review_id = await _queue_review(factory, settings, make_seeded_repo(tmp_path / "repo"))

    async def slow(review: Review, repo: Repository, workdir: Path) -> ReviewSnapshot:
        await asyncio.sleep(30)
        raise AssertionError("not reached")

    limited = settings.model_copy(update={"review_job_timeout_seconds": 0.05})
    executor = ReviewExecutor(factory, limited, lambda: ScriptedProvider(), snapshot_loader=slow)
    assert await ReviewWorker(factory, executor, limited).run_once() is True
    async with factory() as session:
        review = await session.get(Review, review_id)
        assert review is not None and review.status == "failed"
        assert "time limit" in (review.error or "")


async def test_expired_leases_are_requeued_then_given_up(
    tmp_path: Path, factory: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    """A worker that died mid-review must not leave the review stuck forever."""
    review_id = await _queue_review(factory, settings, make_seeded_repo(tmp_path / "repo"))
    executor = ReviewExecutor(factory, settings, lambda: ScriptedProvider())
    worker = ReviewWorker(factory, executor, settings, worker_id="w1")

    async def die_while_holding_the_lease(attempts: int | None = None) -> None:
        assert await worker._lease() is not None
        async with factory() as session:
            job = (await session.execute(select(Job))).scalar_one()
            job.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
            job.attempts = attempts or job.attempts
            await session.commit()

    await die_while_holding_the_lease()
    await worker.reap()
    async with factory() as session:
        assert (await session.execute(select(Job))).scalar_one().status == JobStatus.PENDING.value

    await die_while_holding_the_lease(attempts=3)
    await worker.reap()
    async with factory() as session:
        review = await session.get(Review, review_id)
        assert review is not None and review.status == "failed"
        assert "lease expired" in (review.error or "")


async def test_run_forever_processes_survives_errors_and_stops(
    tmp_path: Path,
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo_dir = make_seeded_repo(tmp_path / "repo")
    review_id = await _queue_review(factory, settings, repo_dir)
    async with factory() as session:  # an old session to be cleaned up
        user = await AuthService(session, settings).get_or_create_local_user("dana", admin=False)
        for days in (-30, 30):
            session.add(
                UserSession(
                    user_id=user.id,
                    token_hash=f"hash{days}",
                    csrf_token="c",
                    expires_at=datetime.now(UTC) + timedelta(days=days),
                )
            )
        await session.commit()
    executor = ReviewExecutor(
        factory,
        settings,
        lambda: ScriptedProvider(scripted_responder),
        snapshot_loader=_local_loader(repo_dir),
    )
    fast = settings.model_copy(update={"worker_poll_interval_seconds": 0.01})
    worker = ReviewWorker(factory, executor, fast)
    monkeypatch.setattr("prpilot.worker.review_worker.ERROR_PAUSE_SECONDS", 0.01)
    real, calls = worker.run_once, 0

    async def flaky_once() -> bool:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("database went away")
        busy = await real()
        if not busy:
            worker.stop()
        return busy

    monkeypatch.setattr(worker, "run_once", flaky_once)
    await asyncio.wait_for(worker.run_forever(), 30)
    async with factory() as session:
        review = await session.get(Review, review_id)
        assert review is not None and review.status == "completed"
        left = (await session.execute(select(UserSession.token_hash))).scalars().all()
        assert left == ["hash30"]


async def test_workspace_is_removed_when_the_fetch_fails(
    tmp_path: Path, factory: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    await _queue_review(factory, settings, make_seeded_repo(tmp_path / "repo"))
    seen: list[Path] = []

    async def partial_clone(review: Review, repo: Repository, workdir: Path) -> ReviewSnapshot:
        (workdir / "objects").mkdir(parents=True)
        pack = workdir / "objects" / "pack"
        pack.write_text("x", encoding="utf-8")
        pack.chmod(0o444)  # git marks objects read-only
        seen.append(workdir)
        raise GitError("connection reset")

    local = settings.model_copy(update={"workspaces_root": tmp_path / "ws"})
    executor = ReviewExecutor(
        factory, local, lambda: ScriptedProvider(), snapshot_loader=partial_clone
    )
    assert await ReviewWorker(factory, executor, local).run_once() is True
    assert seen and not seen[0].exists()


async def test_worker_entrypoint_wires_and_shuts_down(
    monkeypatch: pytest.MonkeyPatch, factory: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    from prpilot.worker import main as entry

    started: list[ReviewWorker] = []

    async def run_forever(self: ReviewWorker) -> None:
        started.append(self)

    closed: list[bool] = []

    class Manager:
        session_factory = factory

        async def close(self) -> None:
            closed.append(True)

    monkeypatch.setattr(entry, "get_settings", lambda: settings)
    monkeypatch.setattr(entry, "configure_logging", lambda s: None)
    monkeypatch.setattr(entry, "db_manager", Manager())
    monkeypatch.setattr(ReviewWorker, "run_forever", run_forever)
    await entry.main()
    assert len(started) == 1 and closed == [True]
    assert started[0].executor.after_review is not None
    assert started[0].executor.github_client is None  # App not configured in these settings
