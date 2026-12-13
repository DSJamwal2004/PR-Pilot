"""Job model representing an asynchronous unit of work for the worker pool."""

from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import JSON, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from prpilot.core.ids import generate_uuid
from prpilot.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from prpilot.db.models.agent_run import AgentRun


class JobKind(StrEnum):
    """Types of background jobs."""

    RUN_AGENT = "run_agent"
    RESUME_AGENT = "resume_agent"
    REVIEW_PR = "review_pr"


class JobStatus(StrEnum):
    """Lifecycle status of a queue job."""

    PENDING = "pending"
    LEASED = "leased"
    COMPLETED = "completed"
    FAILED = "failed"
    DEAD = "dead"


class Job(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """An execution job enqueued for background worker processing."""

    __tablename__ = "jobs"

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=generate_uuid,
        index=True,
    )
    kind: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default=JobKind.RUN_AGENT.value,
        index=True,
        comment="Job category, e.g. run_agent or resume_agent",
    )
    dedupe_key: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        nullable=False,
        index=True,
        comment="Deduplication key ensuring idempotent enqueuing",
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=JobStatus.PENDING.value,
        index=True,
        comment="Current processing status in the queue",
    )
    run_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
        comment="Associated AgentRun ID (issue-agent jobs)",
    )
    review_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("reviews.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
        comment="Associated Review ID (review jobs)",
    )
    worker_id: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        comment="Worker instance identifier holding the current lease",
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        nullable=True,
        index=True,
        comment="Expiration timestamp for worker lease",
    )
    attempts: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        comment="Number of times execution has been attempted",
    )
    max_attempts: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=3,
        comment="Maximum retry attempts before marking dead",
    )
    available_at: Mapped[datetime | None] = mapped_column(
        nullable=True,
        comment="Earliest time a retried job may be leased again (backoff)",
    )
    last_error: Mapped[str | None] = mapped_column(
        String(1000),
        nullable=True,
        comment="Last failure message, for operators",
    )
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(
        nullable=True,
        comment="Timestamp of latest worker heartbeat",
    )
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        comment="Structured payload for job execution",
    )

    # Relationships
    run: Mapped["AgentRun | None"] = relationship(
        "AgentRun",
        back_populates="jobs",
    )

    def __repr__(self) -> str:
        return f"<Job id={self.id} kind={self.kind} status={self.status} run_id={self.run_id}>"
