"""Tests for core database models and relationships."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.core.ids import generate_uuid
from prpilot.db.models.agent_run import (
    AgentRun,
    AgentState,
    RunStatus,
)
from prpilot.db.models.job import Job, JobKind
from prpilot.db.models.task import Task


@pytest.mark.asyncio
async def test_task_creation_and_defaults(test_session: AsyncSession) -> None:
    """Verify Task model persistence, UUID primary key, and timestamps."""
    task = Task(
        id=generate_uuid(),
        repo_id="octocat/Hello-World",
        issue_number=42,
        title="Fix bug in parsing",
        body="Detailed description",
        author="octocat",
        content_hash="dummy_hash_123",
        base_sha="abcdef1234567890",
    )
    test_session.add(task)
    await test_session.flush()

    fetched = await test_session.get(Task, task.id)
    assert fetched is not None
    assert fetched.id == task.id
    assert fetched.repo_id == "octocat/Hello-World"
    assert fetched.issue_number == 42
    assert fetched.title == "Fix bug in parsing"
    assert fetched.created_at is not None
    assert fetched.updated_at is not None


@pytest.mark.asyncio
async def test_agent_run_lifecycle_and_properties(test_session: AsyncSession) -> None:
    """Verify AgentRun status properties, active vs terminal state."""
    task = Task(
        id=generate_uuid(),
        repo_id="octocat/Hello-World",
        title="Test Task",
        body="Body",
        author="alice",
        content_hash="hash1",
    )
    test_session.add(task)
    await test_session.flush()

    run = AgentRun(
        id=generate_uuid(),
        task_id=task.id,
        status=RunStatus.QUEUED.value,
        current_state=AgentState.RECEIVED.value,
    )
    test_session.add(run)
    await test_session.flush()

    assert run.is_active is True
    assert run.is_terminal is False

    run.status = RunStatus.RUNNING.value
    assert run.is_active is True

    run.status = RunStatus.SUCCEEDED.value
    assert run.is_active is False
    assert run.is_terminal is True


@pytest.mark.asyncio
async def test_cascade_delete_task_deletes_runs_and_jobs(test_session: AsyncSession) -> None:
    """Verify cascading delete deletes related AgentRuns and Jobs when Task is deleted."""
    task = Task(
        id=generate_uuid(),
        repo_id="owner/repo",
        title="Cascade Test",
        body="Body",
        author="bob",
        content_hash="hash_cascade",
    )
    test_session.add(task)
    await test_session.flush()

    run = AgentRun(
        id=generate_uuid(),
        task_id=task.id,
        status=RunStatus.QUEUED.value,
    )
    test_session.add(run)
    await test_session.flush()

    job = Job(
        id=generate_uuid(),
        kind=JobKind.RUN_AGENT.value,
        dedupe_key="cascade_job_1",
        run_id=run.id,
    )
    test_session.add(job)
    await test_session.flush()

    # Delete task
    await test_session.delete(task)
    await test_session.flush()

    # Verify run and job were cascaded
    run_check = await test_session.get(AgentRun, run.id)
    assert run_check is None

    job_check = await test_session.get(Job, job.id)
    assert job_check is None
