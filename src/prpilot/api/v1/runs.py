"""Agent Runs API endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, status

from prpilot.api.dependencies import get_task_service
from prpilot.schemas.agent_run import AgentRunResponse, CancelRunRequest
from prpilot.services.task_service import TaskService

router = APIRouter(prefix="/runs", tags=["runs"])


@router.get(
    "/{run_id}",
    status_code=status.HTTP_200_OK,
    response_model=AgentRunResponse,
    summary="Get agent run details",
)
async def get_run(
    run_id: UUID,
    service: TaskService = Depends(get_task_service),
) -> AgentRunResponse:
    """Retrieve single agent run by ID."""
    run = await service.get_run(run_id)
    return AgentRunResponse.model_validate(run)


@router.post(
    "/{run_id}/cancel",
    status_code=status.HTTP_200_OK,
    response_model=AgentRunResponse,
    summary="Cancel an active agent run",
)
async def cancel_run(
    run_id: UUID,
    req: CancelRunRequest | None = None,
    service: TaskService = Depends(get_task_service),
) -> AgentRunResponse:
    """Flag run as cancelling and mark cancel_requested."""
    reason = req.reason if req else None
    run = await service.cancel_run(run_id, reason=reason)
    return AgentRunResponse.model_validate(run)
