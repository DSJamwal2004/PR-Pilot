"""Jobs API endpoints for queue visibility."""

from uuid import UUID

from fastapi import APIRouter, Depends, status

from prpilot.api.dependencies import get_task_service
from prpilot.schemas.job import JobResponse
from prpilot.services.task_service import TaskService

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get(
    "/{job_id}",
    status_code=status.HTTP_200_OK,
    response_model=JobResponse,
    summary="Get queue job details",
)
async def get_job(
    job_id: UUID,
    service: TaskService = Depends(get_task_service),
) -> JobResponse:
    """Retrieve single background job by ID."""
    job = await service.get_job(job_id)
    return JobResponse.model_validate(job)
