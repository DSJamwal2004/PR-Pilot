"""Repository model representing a GitHub repository registered with PR-Pilot."""

from typing import Any
from uuid import UUID

from sqlalchemy import JSON, BigInteger, Boolean, String
from sqlalchemy.orm import Mapped, mapped_column

from prpilot.core.ids import generate_uuid
from prpilot.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Repository(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A tracked GitHub repository."""

    __tablename__ = "repositories"

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=generate_uuid,
        index=True,
    )
    github_repo_id: Mapped[int] = mapped_column(
        BigInteger,
        unique=True,
        nullable=False,
        index=True,
        comment="GitHub internal repository ID",
    )
    owner: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        index=True,
        comment="Repository owner login",
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        index=True,
        comment="Repository short name",
    )
    full_name: Mapped[str] = mapped_column(
        String(510),
        unique=True,
        nullable=False,
        index=True,
        comment="Repository full name, e.g. owner/repo",
    )
    clone_url: Mapped[str] = mapped_column(
        String(1024),
        nullable=False,
        comment="Git HTTPS clone URL",
    )
    default_branch: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        default="main",
        comment="Default branch name",
    )
    installation_id: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        index=True,
        comment="GitHub App installation ID",
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        comment="Whether the repository is actively enabled in PR-Pilot",
    )

    review_settings: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        comment="Repository-level review configuration (admin-managed)",
    )

    def __repr__(self) -> str:
        return f"<Repository id={self.id} full_name={self.full_name}>"
