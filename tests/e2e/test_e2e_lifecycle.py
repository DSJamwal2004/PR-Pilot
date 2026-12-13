"""End-to-End tests verifying the complete PR-Pilot application lifecycle.

Flow under test:
GitHub webhook / Direct API
        ↓
   Task creation
        ↓
    Job creation
        ↓
    Worker claim (FOR UPDATE SKIP LOCKED)
        ↓
  Workspace provisioning
        ↓
  LangGraph execution (checkpoints & thread_id)
        ↓
  Repository context engine
        ↓
  Controlled MCP tools (ToolGateway & PolicyEngine)
        ↓
  Docker sandbox test execution
        ↓
     Validation
        ↓
   Final run state & Database consistency
"""

import hashlib
import hmac
import json
import time
from collections.abc import Callable
from pathlib import Path
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.agent.llm import LLMGateway
from prpilot.core.config import Settings
from prpilot.db.models.agent_run import RunStatus
from prpilot.db.models.job import Job, JobKind, JobStatus
from prpilot.db.queue import PostgresJobQueue
from prpilot.db.repositories.agent_run_repository import AgentRunRepository
from prpilot.db.repositories.job_repository import JobRepository
from prpilot.db.repositories.task_repository import TaskRepository
from prpilot.git.workspace import WorkspaceManager
from prpilot.mcp.gateway import ToolGateway
from prpilot.worker.worker import Worker


@pytest.mark.asyncio
async def test_e2e_direct_api_task_lifecycle(
    client: AsyncClient,
    test_session: AsyncSession,
    demo_repo_source: Path,
    e2e_workspace_manager: WorkspaceManager,
    e2e_tool_gateway: ToolGateway,
    e2e_llm_gateway: LLMGateway,
    e2e_graph_app: object,
    seed_run_workspace: Callable[[UUID, Path], Path],
) -> None:
    """Demonstrate end-to-end task creation via API.

    Verifies worker processing, MCP execution, and sandbox verification.
    """
    # 1. API: Create Task
    task_payload = {
        "repo_id": "test-org/calculator-demo",
        "issue_number": 1,
        "title": "Fix calculate_discount addition defect in calculator.py",
        "body": "The calculate_discount function adds discount instead of subtracting.",
        "author": "tester",
    }
    t0 = time.time()
    response = await client.post("/api/v1/tasks", json=task_payload)
    task_creation_duration = time.time() - t0
    assert response.status_code == 202
    data = response.json()

    task_id = UUID(data["task"]["id"])
    run_id = UUID(data["run"]["id"])
    job_id = UUID(data["job"]["id"])

    # 2. Database Consistency Verification
    from prpilot.db.repositories.job_repository import JobRepository

    task_repo = TaskRepository(test_session)
    agent_run_repo = AgentRunRepository(test_session)
    job_repo = JobRepository(test_session)
    job_queue = PostgresJobQueue(job_repo)

    persisted_task = await task_repo.get_by_id(task_id)
    assert persisted_task is not None
    assert persisted_task.repo_id == "test-org/calculator-demo"

    persisted_run = await agent_run_repo.get_by_id(run_id)
    assert persisted_run is not None
    assert persisted_run.status == RunStatus.QUEUED.value

    # 3. Seed repository workspace for this run
    seed_run_workspace(run_id, demo_repo_source)

    # 4. Worker: Claim and Process Job
    worker = Worker(
        job_queue=job_queue,
        agent_run_repo=agent_run_repo,
        graph_app=e2e_graph_app,
        worker_id="test-e2e-worker-1",
        workspace_manager=e2e_workspace_manager,
        tool_gateway=e2e_tool_gateway,
        llm_gateway=e2e_llm_gateway,
        task_repo=task_repo,
    )

    job = await job_queue.lease(
        kind=JobKind.RUN_AGENT.value, worker_id=worker.worker_id, lease_seconds=60
    )
    assert job is not None
    assert job.id == job_id
    assert job.run_id == run_id

    # Execute end-to-end processing
    t1 = time.time()
    await worker.process_job(job)
    total_execution_duration = time.time() - t1

    # 5. Verification of Final Results
    # Refresh records from database
    await test_session.commit()

    completed_run = await agent_run_repo.get_by_id(run_id)
    assert completed_run is not None
    assert completed_run.status == RunStatus.SUCCEEDED.value
    assert completed_run.finished_at is not None

    result = await test_session.execute(select(Job).where(Job.id == job_id))
    completed_job = result.scalar_one()
    assert completed_job.status == JobStatus.COMPLETED.value

    # 6. Verify Workspace File Mutation
    # calculator.py should now have '-' instead of '+'
    calc_file = e2e_workspace_manager.get_repo_path(run_id) / "calculator.py"
    calc_content = calc_file.read_text(encoding="utf-8")
    assert "return price - (price * (discount_percent / 100.0))" in calc_content
    assert "return price + (price * (discount_percent / 100.0))" not in calc_content

    # Metrics recorded
    assert task_creation_duration > 0
    assert total_execution_duration > 0


@pytest.mark.asyncio
async def test_e2e_webhook_to_worker_lifecycle(
    client: AsyncClient,
    test_session: AsyncSession,
    demo_repo_source: Path,
    e2e_workspace_manager: WorkspaceManager,
    e2e_tool_gateway: ToolGateway,
    e2e_llm_gateway: LLMGateway,
    e2e_graph_app: object,
    seed_run_workspace: Callable[[UUID, Path], Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify that a signed GitHub webhook event ingests a task.

    Also ensures that a job is queued, and worker executes it.
    """
    # Configure webhook secret via app dependency override
    secret = "e2e_test_webhook_secret_key"
    test_settings = Settings(github_webhook_secret=secret, enable_issue_agent=True)  # type: ignore[arg-type]
    from prpilot.core.config import get_settings
    from prpilot.main import app

    app.dependency_overrides[get_settings] = lambda: test_settings

    payload_dict = {
        "action": "labeled",
        "label": {"name": "pr-pilot"},
        "repository": {
            "id": 987654,
            "name": "calculator-demo",
            "owner": {"login": "test-org"},
            "full_name": "test-org/calculator-demo",
            "clone_url": "https://github.com/test-org/calculator-demo.git",
            "default_branch": "main",
        },
        "issue": {
            "number": 42,
            "title": "Fix calculate_discount defect",
            "body": "Fix addition bug in calculator",
            "user": {"login": "issue-author"},
        },
        "installation": {"id": 112233},
    }
    raw_payload = json.dumps(payload_dict).encode("utf-8")
    sig = "sha256=" + hmac.new(secret.encode(), raw_payload, hashlib.sha256).hexdigest()

    try:
        # 1. Send Webhook
        delivery_id = "delivery-e2e-12345"
        response = await client.post(
            "/api/v1/webhooks/github",
            content=raw_payload,
            headers={
                "X-GitHub-Event": "issues",
                "X-GitHub-Delivery": delivery_id,
                "X-Hub-Signature-256": sig,
                "Content-Type": "application/json",
            },
        )
        assert response.status_code == 202
        resp_data = response.json()
        assert resp_data["status"] == "accepted"
        task_id = UUID(resp_data["task_id"])

        # 2. Verify Deduplication (duplicate webhook delivery must not recreate work)
        dup_response = await client.post(
            "/api/v1/webhooks/github",
            content=raw_payload,
            headers={
                "X-GitHub-Event": "issues",
                "X-GitHub-Delivery": delivery_id,
                "X-Hub-Signature-256": sig,
                "Content-Type": "application/json",
            },
        )
        assert dup_response.status_code == 202
        assert dup_response.json()["status"] == "duplicate"

        # 3. Locate the created run and job
        agent_run_repo = AgentRunRepository(test_session)
        runs = await agent_run_repo.list_by_task_id(task_id)
        assert len(runs) == 1
        run = runs[0]

        job_repo = JobRepository(test_session)
        job_queue = PostgresJobQueue(job_repo)
        task_repo = TaskRepository(test_session)

        # Seed workspace
        seed_run_workspace(run.id, demo_repo_source)
    finally:
        app.dependency_overrides.pop(get_settings, None)

    # 4. Worker Execution
    worker = Worker(
        job_queue=job_queue,
        agent_run_repo=agent_run_repo,
        graph_app=e2e_graph_app,
        worker_id="test-e2e-worker-webhook",
        workspace_manager=e2e_workspace_manager,
        tool_gateway=e2e_tool_gateway,
        llm_gateway=e2e_llm_gateway,
        task_repo=task_repo,
    )

    job = await job_queue.lease(
        kind=JobKind.RUN_AGENT.value, worker_id=worker.worker_id, lease_seconds=60
    )
    assert job is not None
    assert job.run_id == run.id

    await worker.process_job(job)

    # 5. Verify Terminal State
    await test_session.commit()
    updated_run = await agent_run_repo.get_by_id(run.id)
    assert updated_run is not None
    assert updated_run.status == RunStatus.SUCCEEDED.value
