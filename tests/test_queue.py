"""Tests for PostgresJobQueue service."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.core.ids import generate_uuid
from prpilot.core.time import MockClock
from prpilot.db.models.agent_run import AgentRun, RunStatus
from prpilot.db.models.job import JobKind, JobStatus
from prpilot.db.models.task import Task
from prpilot.db.queue import PostgresJobQueue
from prpilot.db.repositories.agent_run_repository import AgentRunRepository
from prpilot.db.repositories.job_repository import JobRepository
from prpilot.db.repositories.task_repository import TaskRepository


@pytest.mark.asyncio
async def test_job_queue_enqueue_idempotency(
    test_session: AsyncSession,
    mock_clock: MockClock,
) -> None:
    """Verify enqueuing with identical dedupe_key returns the existing job."""
    task_repo = TaskRepository(test_session)
    run_repo = AgentRunRepository(test_session)
    job_repo = JobRepository(test_session)
    queue = PostgresJobQueue(job_repo, clock=mock_clock)

    task = await task_repo.create(
        Task(
            id=generate_uuid(),
            repo_id="org/repo",
            title="Task",
            body="Body",
            author="alice",
            content_hash="hash_q_1",
        )
    )
    run = await run_repo.create(
        AgentRun(
            id=generate_uuid(),
            task_id=task.id,
            status=RunStatus.QUEUED.value,
        )
    )

    job1 = await queue.enqueue(
        kind=JobKind.RUN_AGENT.value,
        run_id=run.id,
        dedupe_key="dedupe_100",
        payload={"foo": "bar"},
    )
    assert job1 is not None

    # Re-enqueue with same dedupe_key
    job2 = await queue.enqueue(
        kind=JobKind.RUN_AGENT.value,
        run_id=run.id,
        dedupe_key="dedupe_100",
        payload={"ignored": "different"},
    )
    assert job2.id == job1.id


@pytest.mark.asyncio
async def test_job_queue_leasing_and_reaping(
    test_session: AsyncSession,
    mock_clock: MockClock,
) -> None:
    """Verify lease expiration and reaping of abandoned jobs."""
    task_repo = TaskRepository(test_session)
    run_repo = AgentRunRepository(test_session)
    job_repo = JobRepository(test_session)
    queue = PostgresJobQueue(job_repo, clock=mock_clock)

    task = await task_repo.create(
        Task(
            id=generate_uuid(),
            repo_id="org/repo",
            title="Task",
            body="Body",
            author="alice",
            content_hash="hash_q_2",
        )
    )
    run = await run_repo.create(
        AgentRun(
            id=generate_uuid(),
            task_id=task.id,
            status=RunStatus.QUEUED.value,
        )
    )

    job = await queue.enqueue(
        kind=JobKind.RUN_AGENT.value,
        run_id=run.id,
        dedupe_key="dedupe_reap_1",
    )

    # Lease job
    leased = await queue.lease(
        kind=JobKind.RUN_AGENT.value,
        worker_id="worker-A",
        lease_seconds=30,
    )
    assert leased is not None
    assert leased.status == JobStatus.LEASED.value

    # Reaping before expiration returns nothing
    reaped = await queue.reap()
    assert len(reaped) == 0

    # Advance clock past lease expiration
    mock_clock.advance(35)

    # Reap expired lease: should reset to pending
    reaped = await queue.reap()
    assert len(reaped) == 1
    assert reaped[0].id == job.id
    assert reaped[0].status == JobStatus.PENDING.value
    assert reaped[0].worker_id is None
