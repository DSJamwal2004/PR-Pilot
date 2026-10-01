"""WebhookDelivery model representing received GitHub webhook events."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from prpilot.core.ids import generate_uuid
from prpilot.db.base import Base, UUIDPrimaryKeyMixin


class WebhookDelivery(Base, UUIDPrimaryKeyMixin):
    """Record of a received GitHub webhook delivery."""

    __tablename__ = "webhook_deliveries"

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=generate_uuid,
        index=True,
    )
    delivery_id: Mapped[str] = mapped_column(
        String(128),
        unique=True,
        nullable=False,
        index=True,
        comment="GitHub delivery GUID from X-GitHub-Delivery header",
    )
    event: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True,
        comment="GitHub event type from X-GitHub-Event header",
    )
    action: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        comment="Payload action if present (e.g. labeled, created)",
    )
    payload_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        comment="SHA-256 hash of raw webhook payload body",
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="processed",
        comment="Status: processed, duplicate, ignored, failed",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<WebhookDelivery delivery_id={self.delivery_id} event={self.event}>"
