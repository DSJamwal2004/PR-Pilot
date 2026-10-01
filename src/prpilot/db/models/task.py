"""Task model representing a unit of engineering work."""

from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from prpilot.core.ids import generate_uuid
from prpilot.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from prpilot.db.models.agent_run import AgentRun


class Task(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A task representing an engineering problem or issue snapshot."""

    __tablename__ = "tasks"

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=generate_uuid,
        index=True,
    )
    repo_id: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        index=True,
        comment="Repository identifier, e.g. 'owner/repo'",
    )
    issue_number: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        index=True,
        comment="GitHub issue number if originated from an issue",
    )
    title: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
        comment="Issue or task title",
    )
    body: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        comment="Issue description or task body",
    )
    author: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        default="",
        comment="Author or submitter of the task",
    )
    content_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True,
        comment="SHA-256 hash of immutable issue snapshot content",
    )
    base_sha: Mapped[str | None] = mapped_column(
        String(40),
        nullable=True,
        comment="Target Git base commit SHA",
    )

    # Relationships
    runs: Mapped[list["AgentRun"]] = relationship(
        "AgentRun",
        back_populates="task",
        cascade="all, delete-orphan",
        order_by="desc(AgentRun.created_at)",
    )

    def __repr__(self) -> str:
        return f"<Task id={self.id} repo_id={self.repo_id} issue_number={self.issue_number}>"
