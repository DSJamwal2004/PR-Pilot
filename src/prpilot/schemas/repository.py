"""Pydantic schemas for Repository entities."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class RepositoryResponse(BaseModel):
    """Schema representing a tracked GitHub repository."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    github_repo_id: int
    owner: str
    name: str
    full_name: str
    clone_url: str
    default_branch: str
    installation_id: int
    is_active: bool
    created_at: datetime
    updated_at: datetime
