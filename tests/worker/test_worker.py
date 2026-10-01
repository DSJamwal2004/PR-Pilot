import asyncio
import uuid
from unittest.mock import AsyncMock

import pytest

from prpilot.db.models.agent_run import AgentRun, RunStatus
from prpilot.db.models.job import Job, JobKind, JobStatus
from prpilot.worker.worker import Worker


@pytest.fixture
def mock_job_queue():
    queue = AsyncMock()
    queue.lease.return_value = None
    queue.heartbeat.return_value = True
    queue.complete.return_value = True
    queue.fail.return_value = True
    return queue


@pytest.fixture
def mock_run_repo():
    repo = AsyncMock()
    return repo


@pytest.fixture
def mock_graph_app():
    app = AsyncMock()
    app.ainvoke.return_value = {"understanding": {"task_type": "feature"}}
    return app


@pytest.fixture
def dummy_job():
    return Job(
        id=uuid.uuid4(),
        kind=JobKind.RUN_AGENT.value,
        run_id=uuid.uuid4(),
        dedupe_key="test",
        status=JobStatus.LEASED.value,
        worker_id="test-worker",
    )


@pytest.fixture
def dummy_run(dummy_job):
    return AgentRun(
        id=dummy_job.run_id,
        task_id=uuid.uuid4(),
        status=RunStatus.QUEUED.value,
        current_state="RECEIVED",
    )


@pytest.mark.asyncio
async def test_worker_start_stop(mock_job_queue, mock_run_repo, mock_graph_app):
    worker = Worker(
        job_queue=mock_job_queue,
        agent_run_repo=mock_run_repo,
        graph_app=mock_graph_app,
        worker_id="test-worker",
        lease_seconds=10,
    )

    # Run start as a task
    task = asyncio.create_task(worker.start())

    # Wait for loop to start
    await asyncio.sleep(0.1)

    # Stop the worker
    await worker.stop()
    await task

    assert not worker.is_running
    mock_job_queue.lease.assert_called()


@pytest.mark.asyncio
async def test_worker_process_job_success(
    mock_job_queue, mock_run_repo, mock_graph_app, dummy_job, dummy_run
):
    mock_run_repo.get_by_id.return_value = dummy_run

    worker = Worker(
        job_queue=mock_job_queue,
        agent_run_repo=mock_run_repo,
        graph_app=mock_graph_app,
        worker_id="test-worker",
    )

    await worker.process_job(dummy_job)

    # Assert run was loaded
    mock_run_repo.get_by_id.assert_called_once_with(dummy_job.run_id)

    # Assert graph was invoked
    mock_graph_app.ainvoke.assert_called_once()

    # Assert run status updated to SUCCEEDED
    assert dummy_run.status == RunStatus.SUCCEEDED.value

    # Assert job completed
    mock_job_queue.complete.assert_called_once_with(dummy_job.id, "test-worker")


@pytest.mark.asyncio
async def test_worker_process_job_not_found(
    mock_job_queue, mock_run_repo, mock_graph_app, dummy_job
):
    mock_run_repo.get_by_id.return_value = None

    worker = Worker(
        job_queue=mock_job_queue,
        agent_run_repo=mock_run_repo,
        graph_app=mock_graph_app,
        worker_id="test-worker",
    )

    await worker.process_job(dummy_job)

    # Graph not invoked
    mock_graph_app.ainvoke.assert_not_called()

    # Job should be failed
    mock_job_queue.fail.assert_called_once_with(dummy_job.id, "test-worker")
    assert (
        dummy_job.attempts == dummy_job.max_attempts
    )  # Forced to max attempts since non-retryable


@pytest.mark.asyncio
async def test_worker_process_job_retryable_error(
    mock_job_queue, mock_run_repo, mock_graph_app, dummy_job, dummy_run
):
    mock_run_repo.get_by_id.return_value = dummy_run
    mock_graph_app.ainvoke.side_effect = Exception("Transient failure")

    worker = Worker(
        job_queue=mock_job_queue,
        agent_run_repo=mock_run_repo,
        graph_app=mock_graph_app,
        worker_id="test-worker",
    )

    await worker.process_job(dummy_job)

    # Job failed (but not max attempts forced)
    mock_job_queue.fail.assert_called_once_with(dummy_job.id, "test-worker")


@pytest.mark.asyncio
async def test_worker_process_job_already_terminal(
    mock_job_queue, mock_run_repo, mock_graph_app, dummy_job, dummy_run
):
    dummy_run.status = RunStatus.SUCCEEDED.value
    mock_run_repo.get_by_id.return_value = dummy_run

    worker = Worker(
        job_queue=mock_job_queue,
        agent_run_repo=mock_run_repo,
        graph_app=mock_graph_app,
        worker_id="test-worker",
    )

    await worker.process_job(dummy_job)

    # Should complete without invoking graph
    mock_graph_app.ainvoke.assert_not_called()
    mock_job_queue.complete.assert_called_once_with(dummy_job.id, "test-worker")


@pytest.mark.asyncio
async def test_worker_process_job_approval_pause(
    mock_job_queue, mock_run_repo, mock_graph_app, dummy_job, dummy_run
):
    mock_run_repo.get_by_id.return_value = dummy_run
    mock_graph_app.ainvoke.return_value = {"pending_approval_id": uuid.uuid4()}

    worker = Worker(
        job_queue=mock_job_queue,
        agent_run_repo=mock_run_repo,
        graph_app=mock_graph_app,
        worker_id="test-worker",
    )

    await worker.process_job(dummy_job)

    assert dummy_run.status == RunStatus.WAITING_APPROVAL.value
    mock_job_queue.complete.assert_called_once_with(dummy_job.id, "test-worker")
