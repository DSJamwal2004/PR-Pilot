"""Common Pydantic schemas for API responses."""

from typing import Any

from pydantic import BaseModel, ConfigDict


class ErrorResponse(BaseModel):
    """Standardized API error response format (INV-06 / ERROR_HANDLING.md)."""

    model_config = ConfigDict(extra="forbid")

    error: str
    message: str
    details: dict[str, Any] | None = None
