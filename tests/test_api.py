"""Integration tests for PR-Pilot REST API v1 endpoints."""

import pytest
from httpx import AsyncClient

from prpilot.core.ids import generate_uuid


@pytest.mark.asyncio
async def test_health_endpoint(client: AsyncClient) -> None:
    """Verify health endpoint returns 200 and ok status."""
    response = await client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}

    response = await client.get("/health/ready")
    if response.status_code != 200:
        print(response.json())
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_create_task_endpoint_accepted(client: AsyncClient) -> None:
    """Verify POST /api/v1/tasks returns 202 Accepted with task, run, and job."""
    payload = {
        "repo_id": "fastapi/fastapi",
        "issue_number": 999,
        "title": "Support Python 3.12 syntax",
        "body": "Add support for PEP 695 type parameters",
        "author": "contributor",
        "dedupe_key": "api_test_task_1",
    }
    response = await client.post("/api/v1/tasks", json=payload)
    assert response.status_code == 202
    data = response.json()

    assert "task" in data
    assert "run" in data
    assert "job" in data

    assert data["task"]["repo_id"] == "fastapi/fastapi"
    assert data["task"]["issue_number"] == 999
    assert data["run"]["status"] == "queued"
    assert data["job"]["status"] == "pending"


@pytest.mark.asyncio
async def test_create_task_validation_error(client: AsyncClient) -> None:
    """Verify POST /api/v1/tasks returns 422 on invalid payload."""
    payload = {
        "issue_number": 999,
        # missing required repo_id and title
    }
    response = await client.post("/api/v1/tasks", json=payload)
    assert response.status_code == 422
    data = response.json()
    assert data["error"] == "REQUEST_VALIDATION_ERROR"
    assert "details" in data


@pytest.mark.asyncio
async def test_task_get_and_list(client: AsyncClient) -> None:
    """Verify GET /api/v1/tasks and GET /api/v1/tasks/{id}."""
    # Create task
    payload = {
        "repo_id": "octocat/Spoon-Knife",
        "title": "Update fork",
        "dedupe_key": "api_test_task_2",
    }
    create_res = await client.post("/api/v1/tasks", json=payload)
    assert create_res.status_code == 202
    task_id = create_res.json()["task"]["id"]

    # Get by ID
    get_res = await client.get(f"/api/v1/tasks/{task_id}")
    assert get_res.status_code == 200
    assert get_res.json()["id"] == task_id
    assert get_res.json()["title"] == "Update fork"

    # List tasks
    list_res = await client.get("/api/v1/tasks")
    assert list_res.status_code == 200
    tasks = list_res.json()
    assert any(t["id"] == task_id for t in tasks)


@pytest.mark.asyncio
async def test_task_not_found(client: AsyncClient) -> None:
    """Verify GET /api/v1/tasks/{unknown} returns 404 with structured error."""
    unknown_id = str(generate_uuid())
    response = await client.get(f"/api/v1/tasks/{unknown_id}")
    assert response.status_code == 404
    data = response.json()
    assert data["error"] == "NOT_FOUND"
    assert "not found" in data["message"].lower()


@pytest.mark.asyncio
async def test_create_run_conflict_and_cancel_run(client: AsyncClient) -> None:
    """Verify run creation conflict on active run, and run cancellation."""
    # 1. Create a task with initial run
    payload = {
        "repo_id": "test/repo",
        "title": "Task for run lifecycle test",
        "dedupe_key": "api_run_test_1",
    }
    create_res = await client.post("/api/v1/tasks", json=payload)
    task_id = create_res.json()["task"]["id"]
    run_id = create_res.json()["run"]["id"]

    # 2. Attempt to create second run while first is active -> 409 Conflict
    conflict_res = await client.post(f"/api/v1/tasks/{task_id}/runs")
    assert conflict_res.status_code == 409
    assert conflict_res.json()["error"] == "CONFLICT"

    # 3. Get run by ID
    get_run_res = await client.get(f"/api/v1/runs/{run_id}")
    assert get_run_res.status_code == 200
    assert get_run_res.json()["status"] == "queued"

    # 4. Cancel run
    cancel_res = await client.post(
        f"/api/v1/runs/{run_id}/cancel",
        json={"reason": "Stop run"},
    )
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "cancelling"
    assert cancel_res.json()["cancel_requested"] is True


@pytest.mark.asyncio
async def test_get_job_endpoint(client: AsyncClient) -> None:
    """Verify GET /api/v1/jobs/{id} returns job details."""
    payload = {
        "repo_id": "test/repo",
        "title": "Job endpoint test",
        "dedupe_key": "api_job_test_1",
    }
    create_res = await client.post("/api/v1/tasks", json=payload)
    job_id = create_res.json()["job"]["id"]

    job_res = await client.get(f"/api/v1/jobs/{job_id}")
    assert job_res.status_code == 200
    assert job_res.json()["id"] == job_id
    assert job_res.json()["status"] == "pending"
