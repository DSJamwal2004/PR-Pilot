"""Pydantic schemas for Job entities."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class JobResponse(BaseModel):
    """Schema representing a job in the queue."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: str
    dedupe_key: str
    status: str
    run_id: UUID
    worker_id: str | None = None
    lease_expires_at: datetime | None = None
    attempts: int
    max_attempts: int
    created_at: datetime
    updated_at: datetime
