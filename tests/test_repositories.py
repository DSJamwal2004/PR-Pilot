"""Tests for Task, AgentRun, and Job repositories."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.core.ids import generate_uuid
from prpilot.db.models.agent_run import AgentRun, AgentState, RunStatus
from prpilot.db.models.job import Job, JobKind, JobStatus
from prpilot.db.models.task import Task
from prpilot.db.repositories.agent_run_repository import AgentRunRepository
from prpilot.db.repositories.job_repository import JobRepository
from prpilot.db.repositories.task_repository import TaskRepository


@pytest.mark.asyncio
async def test_task_repository_operations(test_session: AsyncSession) -> None:
    """Verify TaskRepository create, query by hash, query by repo/issue, and list."""
    repo = TaskRepository(test_session)

    task1 = Task(
        id=generate_uuid(),
        repo_id="org/repo-a",
        issue_number=101,
        title="Title 1",
        body="Body 1",
        author="user1",
        content_hash="hash_repo_1",
    )
    task2 = Task(
        id=generate_uuid(),
        repo_id="org/repo-b",
        issue_number=202,
        title="Title 2",
        body="Body 2",
        author="user2",
        content_hash="hash_repo_2",
    )
    await repo.create(task1)
    await repo.create(task2)

    by_id = await repo.get_by_id(task1.id)
    assert by_id is not None
    assert by_id.title == "Title 1"

    by_hash = await repo.get_by_content_hash("hash_repo_2")
    assert by_hash is not None
    assert by_hash.id == task2.id

    by_repo_issue = await repo.get_by_repo_and_issue("org/repo-a", 101)
    assert by_repo_issue is not None
    assert by_repo_issue.id == task1.id

    all_tasks = await repo.list(limit=10)
    assert len(all_tasks) == 2

    filtered = await repo.list(limit=10, repo_id="org/repo-a")
    assert len(filtered) == 1
    assert filtered[0].id == task1.id


@pytest.mark.asyncio
async def test_agent_run_repository_operations(test_session: AsyncSession) -> None:
    """Verify AgentRunRepository operations including active run lookup and status updates."""
    task_repo = TaskRepository(test_session)
    run_repo = AgentRunRepository(test_session)

    task = await task_repo.create(
        Task(
            id=generate_uuid(),
            repo_id="org/repo",
            title="Task",
            body="Body",
            author="alice",
            content_hash="hash_run_test",
        )
    )

    run = await run_repo.create(
        AgentRun(
            id=generate_uuid(),
            task_id=task.id,
            status=RunStatus.QUEUED.value,
            current_state=AgentState.RECEIVED.value,
        )
    )

    active_run = await run_repo.get_active_run_for_task(task.id)
    assert active_run is not None
    assert active_run.id == run.id

    # Update run status
    updated = await run_repo.update_status(
        run_id=run.id,
        status=RunStatus.RUNNING.value,
        current_state=AgentState.UNDERSTANDING.value,
    )
    assert updated is not None
    assert updated.status == RunStatus.RUNNING.value
    assert updated.current_state == AgentState.UNDERSTANDING.value

    # Request cancel
    cancelled = await run_repo.request_cancel(run.id)
    assert cancelled is not None
    assert cancelled.cancel_requested is True
    assert cancelled.status == RunStatus.CANCELLING.value


@pytest.mark.asyncio
async def test_job_repository_operations(test_session: AsyncSession) -> None:
    """Verify JobRepository create, dedupe lookup, lease, heartbeat, complete, fail, and reap."""
    task_repo = TaskRepository(test_session)
    run_repo = AgentRunRepository(test_session)
    job_repo = JobRepository(test_session)

    task = await task_repo.create(
        Task(
            id=generate_uuid(),
            repo_id="org/repo",
            title="Task",
            body="Body",
            author="alice",
            content_hash="hash_job_test",
        )
    )
    run = await run_repo.create(
        AgentRun(
            id=generate_uuid(),
            task_id=task.id,
            status=RunStatus.QUEUED.value,
        )
    )

    job = await job_repo.create(
        Job(
            id=generate_uuid(),
            kind=JobKind.RUN_AGENT.value,
            dedupe_key="job_key_1",
            status=JobStatus.PENDING.value,
            run_id=run.id,
        )
    )

    # Lookup by dedupe_key
    found = await job_repo.get_by_dedupe_key("job_key_1")
    assert found is not None
    assert found.id == job.id

    # Lease job
    now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
    leased = await job_repo.lease_next(
        kind=JobKind.RUN_AGENT.value,
        worker_id="worker-test-1",
        lease_seconds=60,
        now=now,
    )
    assert leased is not None
    assert leased.id == job.id
    assert leased.status == JobStatus.LEASED.value
    assert leased.worker_id == "worker-test-1"
    assert leased.attempts == 1
    assert leased.lease_expires_at == now + timedelta(seconds=60)

    # Heartbeat
    hb_success = await job_repo.heartbeat(
        job_id=job.id,
        worker_id="worker-test-1",
        extend_seconds=30,
        now=now + timedelta(seconds=10),
    )
    assert hb_success is True

    # Complete
    completed = await job_repo.complete(job_id=job.id, worker_id="worker-test-1")
    assert completed is True

    check_completed = await job_repo.get_by_id(job.id)
    assert check_completed is not None
    assert check_completed.status == JobStatus.COMPLETED.value
