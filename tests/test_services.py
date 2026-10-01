"""Tests for TaskService orchestrations and transactional invariants."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.core.errors import (
    ConflictError,
    EntityNotFoundError,
    InvalidStateTransitionError,
)
from prpilot.core.ids import generate_uuid
from prpilot.db.models.agent_run import RunStatus
from prpilot.db.models.job import JobKind, JobStatus
from prpilot.schemas.task import TaskCreate
from prpilot.services.task_service import TaskService


@pytest.mark.asyncio
async def test_create_task_transactional_flow(test_session: AsyncSession) -> None:
    """Verify create_task creates Task, AgentRun in 'queued', and Job in 'pending'."""
    service = TaskService(test_session)

    cmd = TaskCreate(
        repo_id="octocat/Hello-World",
        issue_number=1,
        title="Add greeting feature",
        body="Greeting description",
        author="octocat",
        dedupe_key="task_tx_test_1",
    )

    task, run, job = await service.create_task(cmd)

    assert task.id is not None
    assert task.repo_id == "octocat/Hello-World"
    assert task.content_hash is not None

    assert run.id is not None
    assert run.task_id == task.id
    assert run.status == RunStatus.QUEUED.value

    assert job.id is not None
    assert job.run_id == run.id
    assert job.kind == JobKind.RUN_AGENT.value
    assert job.status == JobStatus.PENDING.value
    assert job.dedupe_key == "task_tx_test_1"


@pytest.mark.asyncio
async def test_create_task_idempotency(test_session: AsyncSession) -> None:
    """Verify creating a task with the same dedupe_key returns the existing records."""
    service = TaskService(test_session)

    cmd = TaskCreate(
        repo_id="octocat/Hello-World",
        issue_number=2,
        title="Idempotent issue",
        body="Body",
        author="alice",
        dedupe_key="idempotency_key_xyz",
    )

    task1, run1, job1 = await service.create_task(cmd)
    task2, run2, job2 = await service.create_task(cmd)

    assert task1.id == task2.id
    assert run1.id == run2.id
    assert job1.id == job2.id


@pytest.mark.asyncio
async def test_create_run_enforces_max_one_active_run(test_session: AsyncSession) -> None:
    """Verify that creating a new run while another is active raises ConflictError."""
    service = TaskService(test_session)

    cmd = TaskCreate(
        repo_id="octocat/Hello-World",
        title="Single active run task",
        body="Body",
        author="alice",
    )
    task, run1, job1 = await service.create_task(cmd)

    # Attempting to trigger a second run on the task while run1 is 'queued' (active)
    with pytest.raises(ConflictError) as exc_info:
        await service.create_run(task_id=task.id)

    assert "already has active run" in str(exc_info.value)

    # Transition run1 to a terminal state (succeeded)
    await service.runs.update_status(run1.id, status=RunStatus.SUCCEEDED.value)

    # Now triggering a new run should succeed
    run2, job2 = await service.create_run(task_id=task.id)
    assert run2.id != run1.id
    assert run2.task_id == task.id
    assert run2.status == RunStatus.QUEUED.value


@pytest.mark.asyncio
async def test_cancel_run_workflow(test_session: AsyncSession) -> None:
    """Verify cancelling an active run and rejecting cancellation on terminal runs."""
    service = TaskService(test_session)

    cmd = TaskCreate(
        repo_id="octocat/Hello-World",
        title="Cancel run test",
        body="Body",
        author="alice",
    )
    task, run, job = await service.create_task(cmd)

    cancelled_run = await service.cancel_run(run.id, reason="User cancelled via dashboard")
    assert cancelled_run.cancel_requested is True
    assert cancelled_run.status == RunStatus.CANCELLING.value
    assert "User cancelled via dashboard" in str(cancelled_run.error_message)

    # Transition to terminal status
    await service.runs.update_status(run.id, status=RunStatus.CANCELLED.value)

    # Attempting to cancel already terminal run raises InvalidStateTransitionError
    with pytest.raises(InvalidStateTransitionError):
        await service.cancel_run(run.id)


@pytest.mark.asyncio
async def test_missing_entities_raise_not_found(test_session: AsyncSession) -> None:
    """Verify non-existent UUIDs raise EntityNotFoundError."""
    service = TaskService(test_session)
    random_id = generate_uuid()

    with pytest.raises(EntityNotFoundError):
        await service.get_task(random_id)

    with pytest.raises(EntityNotFoundError):
        await service.get_run(random_id)

    with pytest.raises(EntityNotFoundError):
        await service.cancel_run(random_id)
