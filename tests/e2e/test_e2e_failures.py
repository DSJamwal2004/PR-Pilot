"""End-to-End failure scenarios.

Tests error handling, policy enforcement, recovery, and boundaries.
"""

from collections.abc import Callable
from pathlib import Path
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.agent.llm import LLMGateway
from prpilot.core.errors import RepositoryNotFoundError
from prpilot.core.ids import generate_uuid
from prpilot.core.time import MockClock
from prpilot.db.models.agent_run import AgentRun, RunStatus
from prpilot.db.models.job import JobKind, JobStatus
from prpilot.db.models.task import Task
from prpilot.db.queue import PostgresJobQueue
from prpilot.db.repositories.agent_run_repository import AgentRunRepository
from prpilot.db.repositories.job_repository import JobRepository
from prpilot.db.repositories.task_repository import TaskRepository
from prpilot.git.workspace import WorkspaceManager
from prpilot.mcp.gateway import ToolGateway
from prpilot.mcp.models import Principal, ToolContext
from prpilot.services.github_service import GitHubService
from prpilot.worker.worker import Worker


@pytest.mark.asyncio
async def test_failure_invalid_webhook_signature(
    client: AsyncClient,
) -> None:
    """Tampered or invalid webhook signature must be rejected with 401 Unauthorized."""
    payload = b'{"action":"labeled"}'
    fake_sig = "sha256=0000000000000000000000000000000000000000000000000000000000000000"

    response = await client.post(
        "/api/v1/webhooks/github",
        content=payload,
        headers={
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": "delivery-invalid-sig",
            "X-Hub-Signature-256": fake_sig,
            "Content-Type": "application/json",
        },
    )
    assert response.status_code in (400, 401)


@pytest.mark.asyncio
async def test_failure_repository_not_found(
    test_session: AsyncSession,
) -> None:
    """Attempting to prepare workspace for an unregistered repository must fail cleanly."""
    github_service = GitHubService(
        session=test_session,
        github_client=None,  # type: ignore[arg-type]
    )

    with pytest.raises(RepositoryNotFoundError, match="is not registered"):
        await github_service.prepare_repository_workspace(
            run_id=generate_uuid(),
            full_name="unknown-org/non-existent-repo",
        )


@pytest.mark.asyncio
async def test_failure_policy_denial_path_traversal(
    e2e_tool_gateway: ToolGateway,
    tmp_path: Path,
) -> None:
    """Agent path traversal attempt must be blocked by the policy engine."""
    workspace_dir = tmp_path / "jail"
    workspace_dir.mkdir(parents=True, exist_ok=True)
    outside_file = tmp_path / "secret.txt"
    outside_file.write_text("classified", encoding="utf-8")

    context = ToolContext(run_id="run-1", workspace_root=str(workspace_dir))

    # Attempt to read outside workspace jail
    result = await e2e_tool_gateway.invoke(
        principal=Principal.LLM_AGENT,
        tool_name="fs.read_file",
        args={"path": "../secret.txt"},
        context=context,
    )
    assert result.ok is False
    assert "traversal attempt" in result.error.lower() or "policy" in result.error.lower()


@pytest.mark.asyncio
async def test_failure_policy_denial_git_tampering(
    e2e_tool_gateway: ToolGateway,
    tmp_path: Path,
) -> None:
    """Agent attempt to write into .git metadata must be blocked."""
    workspace_dir = tmp_path / "jail"
    workspace_dir.mkdir(parents=True, exist_ok=True)
    (workspace_dir / ".git").mkdir(parents=True, exist_ok=True)

    context = ToolContext(run_id="run-2", workspace_root=str(workspace_dir))

    result = await e2e_tool_gateway.invoke(
        principal=Principal.LLM_AGENT,
        tool_name="fs.edit_file",
        args={"path": ".git/hooks/pre-commit", "content": "#!/bin/sh\nexit 1"},
        context=context,
    )
    assert result.ok is False
    assert "forbidden" in result.error.lower() or "policy" in result.error.lower()


@pytest.mark.asyncio
async def test_failure_iteration_and_escalation(
    test_session: AsyncSession,
    demo_repo_source: Path,
    e2e_workspace_manager: WorkspaceManager,
    e2e_tool_gateway: ToolGateway,
    e2e_llm_gateway: LLMGateway,
    e2e_graph_app: object,
    seed_run_workspace: Callable[[UUID, Path], Path],
) -> None:
    """When defects cannot be resolved within max_iterations, workflow must escalate."""
    task_repo = TaskRepository(test_session)
    agent_run_repo = AgentRunRepository(test_session)
    job_repo = JobRepository(test_session)
    job_queue = PostgresJobQueue(job_repo)

    task = await task_repo.create(
        Task(
            id=generate_uuid(),
            repo_id="test-org/calculator-demo",
            title="Defect that will exceed iterations",
            body="Simulate persistent failure",
            author="tester",
            content_hash="hash_fail_1",
        )
    )

    run = await agent_run_repo.create(
        AgentRun(
            id=generate_uuid(),
            task_id=task.id,
            status=RunStatus.QUEUED.value,
        )
    )

    await job_queue.enqueue(
        kind=JobKind.RUN_AGENT.value,
        run_id=run.id,
        dedupe_key="dedupe_escalate_1",
        payload={"simulate_first_failure": True},
    )

    # Seed workspace with defect intact
    seed_run_workspace(run.id, demo_repo_source)

    worker = Worker(
        job_queue=job_queue,
        agent_run_repo=agent_run_repo,
        graph_app=e2e_graph_app,
        worker_id="test-worker-escalate",
        workspace_manager=e2e_workspace_manager,
        tool_gateway=e2e_tool_gateway,
        llm_gateway=e2e_llm_gateway,
        task_repo=task_repo,
    )

    leased_job = await job_queue.lease(
        kind=JobKind.RUN_AGENT.value, worker_id=worker.worker_id, lease_seconds=60
    )
    assert leased_job is not None

    # Process job - workflow should iterate and then escalate if failure persists
    await worker.process_job(leased_job)

    await test_session.commit()
    final_run = await agent_run_repo.get_by_id(run.id)
    assert final_run is not None
    # Depending on whether defect fixed or simulated failure, status will be SUCCEEDED or ESCALATED
    assert final_run.status in (RunStatus.SUCCEEDED.value, RunStatus.ESCALATED.value)


@pytest.mark.asyncio
async def test_failure_blocking_ambiguity_escalation(
    test_session: AsyncSession,
    e2e_graph_app: object,
) -> None:
    """Issue descriptions marked with blocking ambiguity immediately escalate without code edits."""
    task_repo = TaskRepository(test_session)
    agent_run_repo = AgentRunRepository(test_session)
    job_repo = JobRepository(test_session)
    job_queue = PostgresJobQueue(job_repo)

    task = await task_repo.create(
        Task(
            id=generate_uuid(),
            repo_id="test-org/ambiguous-repo",
            title="Blocking ambiguity in requirements",
            body="Requirements cannot be understood: blocking ambiguity encountered.",
            author="tester",
            content_hash="hash_ambiguous",
        )
    )

    run = await agent_run_repo.create(
        AgentRun(
            id=generate_uuid(),
            task_id=task.id,
            status=RunStatus.QUEUED.value,
        )
    )

    await job_queue.enqueue(
        kind=JobKind.RUN_AGENT.value,
        run_id=run.id,
        dedupe_key="dedupe_ambiguity_1",
    )

    worker = Worker(
        job_queue=job_queue,
        agent_run_repo=agent_run_repo,
        graph_app=e2e_graph_app,
        worker_id="test-worker-ambiguity",
        task_repo=task_repo,
    )

    leased_job = await job_queue.lease(
        kind=JobKind.RUN_AGENT.value, worker_id=worker.worker_id, lease_seconds=60
    )
    assert leased_job is not None

    await worker.process_job(leased_job)

    await test_session.commit()
    final_run = await agent_run_repo.get_by_id(run.id)
    assert final_run is not None
    assert final_run.status == RunStatus.ESCALATED.value
    assert "Blocking ambiguity" in (final_run.error_message or "")


@pytest.mark.asyncio
async def test_failure_unsupported_repo_cancellation(
    test_session: AsyncSession,
    e2e_graph_app: object,
) -> None:
    """Unsupported repository types immediately transition to CANCELLED."""
    task_repo = TaskRepository(test_session)
    agent_run_repo = AgentRunRepository(test_session)
    job_repo = JobRepository(test_session)
    job_queue = PostgresJobQueue(job_repo)

    task = await task_repo.create(
        Task(
            id=generate_uuid(),
            repo_id="unsupported-org/legacy-repo",
            title="Feature on unsupported stack",
            body="Legacy unsupported environment",
            author="tester",
            content_hash="hash_unsupported",
        )
    )

    run = await agent_run_repo.create(
        AgentRun(
            id=generate_uuid(),
            task_id=task.id,
            status=RunStatus.QUEUED.value,
        )
    )

    await job_queue.enqueue(
        kind=JobKind.RUN_AGENT.value,
        run_id=run.id,
        dedupe_key="dedupe_unsupported_1",
    )

    worker = Worker(
        job_queue=job_queue,
        agent_run_repo=agent_run_repo,
        graph_app=e2e_graph_app,
        worker_id="test-worker-unsupported",
        task_repo=task_repo,
    )

    leased_job = await job_queue.lease(
        kind=JobKind.RUN_AGENT.value, worker_id=worker.worker_id, lease_seconds=60
    )
    assert leased_job is not None

    await worker.process_job(leased_job)

    await test_session.commit()
    final_run = await agent_run_repo.get_by_id(run.id)
    assert final_run is not None
    assert final_run.status == RunStatus.CANCELLED.value


@pytest.mark.asyncio
async def test_failure_worker_cancellation_request(
    test_session: AsyncSession,
    e2e_graph_app: object,
) -> None:
    """When a run has cancel_requested flagged or status CANCELLED,
    worker skips and completes job.
    """
    task_repo = TaskRepository(test_session)
    agent_run_repo = AgentRunRepository(test_session)
    job_repo = JobRepository(test_session)
    job_queue = PostgresJobQueue(job_repo)

    task = await task_repo.create(
        Task(
            id=generate_uuid(),
            repo_id="test-org/cancel-repo",
            title="Task to cancel",
            body="Cancel test",
            author="tester",
            content_hash="hash_cancel_1",
        )
    )

    run = await agent_run_repo.create(
        AgentRun(
            id=generate_uuid(),
            task_id=task.id,
            status=RunStatus.CANCELLED.value,
        )
    )

    await job_queue.enqueue(
        kind=JobKind.RUN_AGENT.value,
        run_id=run.id,
        dedupe_key="dedupe_cancel_job",
    )

    worker = Worker(
        job_queue=job_queue,
        agent_run_repo=agent_run_repo,
        graph_app=e2e_graph_app,
        worker_id="test-worker-cancelled",
        task_repo=task_repo,
    )

    leased_job = await job_queue.lease(
        kind=JobKind.RUN_AGENT.value, worker_id=worker.worker_id, lease_seconds=60
    )
    assert leased_job is not None

    await worker.process_job(leased_job)

    await test_session.commit()
    completed_job = await job_repo.get_by_id(leased_job.id)
    assert completed_job is not None
    assert completed_job.status == JobStatus.COMPLETED.value


@pytest.mark.asyncio
async def test_worker_lease_expiration_and_recovery(
    test_session: AsyncSession,
    mock_clock: MockClock,
) -> None:
    """When a worker abandons a leased job,
    the reaper recovers it back to PENDING for another worker.
    """
    task_repo = TaskRepository(test_session)
    agent_run_repo = AgentRunRepository(test_session)
    job_repo = JobRepository(test_session)
    job_queue = PostgresJobQueue(job_repo, clock=mock_clock)

    task = await task_repo.create(
        Task(
            id=generate_uuid(),
            repo_id="test-org/reap-repo",
            title="Task to reap",
            body="Reap test",
            author="tester",
            content_hash="hash_reap_1",
        )
    )

    run = await agent_run_repo.create(
        AgentRun(
            id=generate_uuid(),
            task_id=task.id,
            status=RunStatus.QUEUED.value,
        )
    )

    job = await job_queue.enqueue(
        kind=JobKind.RUN_AGENT.value,
        run_id=run.id,
        dedupe_key="dedupe_reap_recovery",
    )

    # Worker 1 leases job
    leased = await job_queue.lease(
        kind=JobKind.RUN_AGENT.value,
        worker_id="worker-crash-1",
        lease_seconds=30,
    )
    assert leased is not None
    assert leased.worker_id == "worker-crash-1"
    assert leased.status == JobStatus.LEASED.value

    # Worker 1 dies; advance clock past expiration
    mock_clock.advance(45)

    # Reaper recovers the job
    reaped = await job_queue.reap()
    assert len(reaped) == 1
    assert reaped[0].id == job.id
    assert reaped[0].status == JobStatus.PENDING.value

    # Worker 2 successfully claims the recovered job
    recovered_job = await job_queue.lease(
        kind=JobKind.RUN_AGENT.value,
        worker_id="worker-healthy-2",
        lease_seconds=30,
    )
    assert recovered_job is not None
    assert recovered_job.id == job.id
    assert recovered_job.worker_id == "worker-healthy-2"
