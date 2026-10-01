"""Pydantic schemas for Task entities."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from prpilot.schemas.agent_run import AgentRunResponse
from prpilot.schemas.job import JobResponse


class TaskCreate(BaseModel):
    """Schema for creating a new Task and enqueuing its initial run."""

    repo_id: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Repository identifier in format 'owner/repo'",
        examples=["octocat/Hello-World"],
    )
    issue_number: int | None = Field(
        default=None,
        ge=1,
        description="Optional GitHub issue number",
    )
    title: str = Field(
        ...,
        min_length=1,
        max_length=500,
        description="Task or issue title",
    )
    body: str = Field(
        default="",
        description="Detailed description or issue body",
    )
    author: str = Field(
        default="",
        max_length=255,
        description="Submitter or author of the task",
    )
    base_sha: str | None = Field(
        default=None,
        min_length=7,
        max_length=40,
        description="Git commit SHA to base the work upon",
    )
    dedupe_key: str | None = Field(
        default=None,
        max_length=255,
        description="Optional idempotency key (e.g. delivery ID or run token)",
    )


class TaskResponse(BaseModel):
    """Schema representing a task."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    repo_id: str
    issue_number: int | None = None
    title: str
    body: str
    author: str
    content_hash: str
    base_sha: str | None = None
    created_at: datetime
    updated_at: datetime


class TaskWithRunResponse(BaseModel):
    """Schema returned on task creation, returning the task, initial run, and job."""

    task: TaskResponse
    run: AgentRunResponse
    job: JobResponse
