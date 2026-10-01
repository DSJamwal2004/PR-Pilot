"""AgentRun model representing an execution attempt of a Task."""

from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from prpilot.core.ids import generate_uuid
from prpilot.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from prpilot.db.models.job import Job
    from prpilot.db.models.task import Task


class RunStatus(StrEnum):
    """Coarse status of an agent run (SYSTEM_DESIGN.md §3)."""

    QUEUED = "queued"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    CANCELLING = "cancelling"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"
    ESCALATED = "escalated"


ACTIVE_RUN_STATUSES: frozenset[str] = frozenset(
    {
        RunStatus.QUEUED.value,
        RunStatus.RUNNING.value,
        RunStatus.WAITING_APPROVAL.value,
        RunStatus.CANCELLING.value,
    }
)

TERMINAL_RUN_STATUSES: frozenset[str] = frozenset(
    {
        RunStatus.SUCCEEDED.value,
        RunStatus.FAILED.value,
        RunStatus.CANCELLED.value,
        RunStatus.TIMED_OUT.value,
        RunStatus.ESCALATED.value,
    }
)


class AgentState(StrEnum):
    """Fine-grained graph workflow states (AGENT_WORKFLOW.md §1)."""

    RECEIVED = "RECEIVED"
    UNDERSTANDING = "UNDERSTANDING"
    REPOSITORY_ANALYSIS = "REPOSITORY_ANALYSIS"
    CONTEXT_RETRIEVAL = "CONTEXT_RETRIEVAL"
    PLANNING = "PLANNING"
    AWAITING_PLAN_APPROVAL = "AWAITING_PLAN_APPROVAL"
    IMPLEMENTATION = "IMPLEMENTATION"
    TESTING = "TESTING"
    FAILURE_ANALYSIS = "FAILURE_ANALYSIS"
    ITERATION = "ITERATION"
    CODE_REVIEW = "CODE_REVIEW"
    AWAITING_SENSITIVE_APPROVAL = "AWAITING_SENSITIVE_APPROVAL"
    COMMITTING = "COMMITTING"
    PR_CREATION = "PR_CREATION"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    ESCALATED = "ESCALATED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    TIMED_OUT = "TIMED_OUT"


class AgentRun(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """An execution run of an engineering task through the agent workflow."""

    __tablename__ = "agent_runs"

    __table_args__ = (
        # Partial unique index enforcing max 1 active run per task (INV-05 / SYSTEM_DESIGN.md §2)
        Index(
            "uq_active_run_per_task",
            "task_id",
            unique=True,
            postgresql_where=text(
                "status IN ('queued', 'running', 'waiting_approval', 'cancelling')"
            ),
            sqlite_where=text("status IN ('queued', 'running', 'waiting_approval', 'cancelling')"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=generate_uuid,
        index=True,
    )
    task_id: Mapped[UUID] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="Associated parent task ID",
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=RunStatus.QUEUED.value,
        index=True,
        comment="Coarse run status for querying",
    )
    current_state: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default=AgentState.RECEIVED.value,
        comment="Fine-grained LangGraph node state",
    )
    cancel_requested: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        comment="Flag signaling that user requested cancellation",
    )
    error_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="Failure reason or escalation summary",
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="Timestamp when execution started",
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="Timestamp when run reached a terminal state",
    )

    # Relationships
    task: Mapped["Task"] = relationship(
        "Task",
        back_populates="runs",
    )
    jobs: Mapped[list["Job"]] = relationship(
        "Job",
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="desc(Job.created_at)",
    )

    @property
    def is_active(self) -> bool:
        """Return True if run is in an active (non-terminal) status."""
        return self.status in ACTIVE_RUN_STATUSES

    @property
    def is_terminal(self) -> bool:
        """Return True if run has reached a terminal status."""
        return self.status in TERMINAL_RUN_STATUSES

    def __repr__(self) -> str:
        return (
            f"<AgentRun id={self.id} task_id={self.task_id} "
            f"status={self.status} state={self.current_state}>"
        )
