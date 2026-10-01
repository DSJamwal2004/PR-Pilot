"""Pydantic schemas for AgentRun entities."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from prpilot.schemas.job import JobResponse


class AgentRunCreate(BaseModel):
    """Schema for triggering a new run on an existing task."""

    dedupe_key: str | None = Field(
        default=None,
        description="Optional idempotency deduplication key",
    )


class AgentRunResponse(BaseModel):
    """Schema representing an agent run."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    task_id: UUID
    status: str
    current_state: str
    cancel_requested: bool
    error_message: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class AgentRunWithJobResponse(BaseModel):
    """Schema for run creation endpoint returning run and enqueued job."""

    run: AgentRunResponse
    job: JobResponse


class CancelRunRequest(BaseModel):
    """Schema for requesting cancellation of an active run."""

    reason: str | None = Field(
        default=None,
        description="Optional reason for cancellation",
    )
