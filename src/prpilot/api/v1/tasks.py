"""Tasks API endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from prpilot.api.dependencies import get_task_service
from prpilot.schemas.agent_run import AgentRunCreate, AgentRunResponse, AgentRunWithJobResponse
from prpilot.schemas.task import TaskCreate, TaskResponse, TaskWithRunResponse
from prpilot.services.task_service import TaskService

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=TaskWithRunResponse,
    summary="Create a new task and enqueue initial agent run",
)
async def create_task(
    cmd: TaskCreate,
    service: TaskService = Depends(get_task_service),
) -> TaskWithRunResponse:
    """Ingest a new task snapshot and trigger background execution run."""
    task, run, job = await service.create_task(cmd)
    return TaskWithRunResponse(
        task=TaskResponse.model_validate(task),
        run=AgentRunResponse.model_validate(run),
        job=job,  # type: ignore[arg-type]
    )


@router.get(
    "",
    status_code=status.HTTP_200_OK,
    response_model=list[TaskResponse],
    summary="List tasks",
)
async def list_tasks(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    repo_id: str | None = Query(default=None),
    service: TaskService = Depends(get_task_service),
) -> list[TaskResponse]:
    """Retrieve tasks with optional repo filter and pagination."""
    tasks = await service.list_tasks(limit=limit, offset=offset, repo_id=repo_id)
    return [TaskResponse.model_validate(t) for t in tasks]


@router.get(
    "/{task_id}",
    status_code=status.HTTP_200_OK,
    response_model=TaskResponse,
    summary="Get task details",
)
async def get_task(
    task_id: UUID,
    service: TaskService = Depends(get_task_service),
) -> TaskResponse:
    """Retrieve single task by ID."""
    task = await service.get_task(task_id)
    return TaskResponse.model_validate(task)


@router.get(
    "/{task_id}/runs",
    status_code=status.HTTP_200_OK,
    response_model=list[AgentRunResponse],
    summary="List runs for a task",
)
async def list_runs_for_task(
    task_id: UUID,
    service: TaskService = Depends(get_task_service),
) -> list[AgentRunResponse]:
    """Retrieve all execution runs associated with a task."""
    runs = await service.list_runs_for_task(task_id)
    return [AgentRunResponse.model_validate(r) for r in runs]


@router.post(
    "/{task_id}/runs",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=AgentRunWithJobResponse,
    summary="Trigger a new run on a task",
)
async def create_run_for_task(
    task_id: UUID,
    cmd: AgentRunCreate | None = None,
    service: TaskService = Depends(get_task_service),
) -> AgentRunWithJobResponse:
    """Enforce max 1 active run per task and enqueue a new run."""
    dedupe_key = cmd.dedupe_key if cmd else None
    run, job = await service.create_run(task_id=task_id, dedupe_key=dedupe_key)
    return AgentRunWithJobResponse(
        run=AgentRunResponse.model_validate(run),
        job=job,  # type: ignore[arg-type]
    )
