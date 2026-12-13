"""Pydantic schemas for Webhook requests and responses."""

from uuid import UUID

from pydantic import BaseModel


class WebhookResponse(BaseModel):
    """Schema returned after processing a webhook event."""

    status: str
    delivery_id: str
    event: str
    message: str | None = None
    task_id: UUID | None = None
    review_id: UUID | None = None
