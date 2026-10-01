"""End-to-End test verifying human approval gate pausing and resumption."""

from collections.abc import Callable
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.agent.llm import LLMGateway
from prpilot.core.ids import generate_uuid
from prpilot.db.models.agent_run import AgentRun, RunStatus
from prpilot.db.models.job import JobKind, JobStatus
from prpilot.db.models.task import Task
from prpilot.db.queue import PostgresJobQueue
from prpilot.db.repositories.agent_run_repository import AgentRunRepository
from prpilot.db.repositories.job_repository import JobRepository
from prpilot.db.repositories.task_repository import TaskRepository
from prpilot.git.workspace import WorkspaceManager
from prpilot.mcp.gateway import ToolGateway
from prpilot.worker.worker import Worker


@pytest.mark.asyncio
async def test_human_approval_pause_and_resume_flow(
    test_session: AsyncSession,
    demo_repo_source: Path,
    e2e_workspace_manager: WorkspaceManager,
    e2e_tool_gateway: ToolGateway,
    e2e_llm_gateway: LLMGateway,
    e2e_graph_app: object,
    seed_run_workspace: Callable[[UUID, Path], Path],
) -> None:
    """Verify that high-risk workflows pause at approval gates.

    Workflow resumes cleanly from checkpoint when approved.
    """
    task_repo = TaskRepository(test_session)
    agent_run_repo = AgentRunRepository(test_session)
    job_repo = JobRepository(test_session)
    job_queue = PostgresJobQueue(job_repo)

    # 1. Create a task that triggers high risk policy gate
    task = await task_repo.create(
        Task(
            id=generate_uuid(),
            repo_id="test-org/calculator-demo",
            title="Update sensitive security authentication and pricing rules",
            body="High risk security policy changes required in core logic.",
            author="admin",
            content_hash="hash_approval_1",
        )
    )

    run = await agent_run_repo.create(
        AgentRun(
            id=generate_uuid(),
            task_id=task.id,
            status=RunStatus.QUEUED.value,
        )
    )

    job1 = await job_queue.enqueue(
        kind=JobKind.RUN_AGENT.value,
        run_id=run.id,
        dedupe_key="dedupe_approval_phase1",
    )

    seed_run_workspace(run.id, demo_repo_source)

    worker = Worker(
        job_queue=job_queue,
        agent_run_repo=agent_run_repo,
        graph_app=e2e_graph_app,
        worker_id="test-worker-approval",
        workspace_manager=e2e_workspace_manager,
        tool_gateway=e2e_tool_gateway,
        llm_gateway=e2e_llm_gateway,
        task_repo=task_repo,
    )

    # 2. Worker executes initial phase until approval gate
    leased_job1 = await job_queue.lease(
        kind=JobKind.RUN_AGENT.value, worker_id=worker.worker_id, lease_seconds=60
    )
    assert leased_job1 is not None

    await worker.process_job(leased_job1)
    await test_session.commit()

    # 3. Assert Graph Paused at Approval Gate
    paused_run = await agent_run_repo.get_by_id(run.id)
    assert paused_run is not None
    assert paused_run.status == RunStatus.WAITING_APPROVAL.value

    # Check that checkpoint holds the interrupt state
    thread_config = {"configurable": {"thread_id": str(run.id)}}
    graph_state = await e2e_graph_app.aget_state(thread_config)  # type: ignore[attr-defined]
    assert graph_state is not None
    assert len(graph_state.tasks) > 0
    assert graph_state.tasks[0].interrupts is not None

    # Job 1 was completed (worker released while waiting)
    completed_job1 = await job_repo.get_by_id(job1.id)
    assert completed_job1 is not None
    assert completed_job1.status == JobStatus.COMPLETED.value

    # 4. Human grants approval via API -> enqueues resume job
    await job_queue.enqueue(
        kind=JobKind.RUN_AGENT.value,
        run_id=run.id,
        dedupe_key="dedupe_approval_phase2_resume",
        payload={"resume": True},
    )

    leased_job2 = await job_queue.lease(
        kind=JobKind.RUN_AGENT.value, worker_id=worker.worker_id, lease_seconds=60
    )
    assert leased_job2 is not None

    # 5. Worker processes resume job -> resumes from checkpoint without restarting
    await worker.process_job(leased_job2)
    await test_session.commit()

    # 6. Verify run completed successfully
    final_run = await agent_run_repo.get_by_id(run.id)
    assert final_run is not None
    assert final_run.status == RunStatus.SUCCEEDED.value
    assert final_run.finished_at is not None
