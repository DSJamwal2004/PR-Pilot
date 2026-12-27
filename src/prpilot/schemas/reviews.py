"""API schemas for users, repositories, reviews, findings and publishing."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class UserOut(_ORM):
    id: UUID
    login: str
    name: str | None
    avatar_url: str | None
    is_admin: bool


class MeOut(BaseModel):
    user: UserOut
    auth: str
    csrf_token: str | None
    github_oauth_enabled: bool
    github_app_configured: bool


class TokenLoginIn(BaseModel):
    # Any non-empty text: a mistyped token should be reported as invalid (401), not as a
    # malformed request.
    token: str = Field(min_length=1, max_length=200)


class TokenCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    expires_days: int | None = Field(default=90, ge=1, le=365)


class TokenOut(_ORM):
    id: UUID
    name: str
    prefix: str
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime | None
    revoked_at: datetime | None


class TokenCreatedOut(BaseModel):
    token: str = Field(description="Shown once. Store it securely.")
    info: TokenOut


class RepositoryOut(_ORM):
    id: UUID
    full_name: str
    owner: str
    name: str
    default_branch: str
    installation_id: int
    is_active: bool
    permission: str = "read"


class RepoSettingsOut(BaseModel):
    settings: dict[str, Any]
    effective: dict[str, Any]


class PullOut(BaseModel):
    number: int
    title: str
    author: str
    state: str
    draft: bool
    head_sha: str
    base_ref: str
    head_ref: str
    html_url: str
    updated_at: str | None
    latest_review: ReviewBrief | None = None


class ReviewBrief(_ORM):
    id: UUID
    status: str
    head_sha: str
    overall_risk: str | None
    created_at: datetime
    finished_at: datetime | None


class ReviewListItem(_ORM):
    id: UUID
    repository_id: UUID
    repository: str = ""
    pr_number: int
    pr_title: str = ""
    head_sha: str
    status: str
    trigger: str
    overall_risk: str | None
    progress: dict[str, Any]
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    finding_counts: dict[str, int] = Field(default_factory=dict)


class FindingOut(_ORM):
    id: UUID
    fingerprint: str
    source: str
    category: str
    severity: str
    confidence: float
    verification: str
    verification_note: str
    path: str
    start_line: int
    end_line: int
    anchor_line: int | None
    title: str
    description: str
    impact: str
    suggestion: str
    suggested_code: str
    evidence: str
    rule_id: str | None
    introduced_by_change: bool
    is_style: bool
    notes: list[str]
    code_context: list[dict[str, Any]] | None = None
    status: str
    status_reason: str | None


class FileOut(_ORM):
    path: str
    old_path: str | None
    change: str
    kind: str
    language: str | None
    additions: int
    deletions: int
    state: str
    skip_reason: str | None


class PublicationOut(_ORM):
    id: UUID
    mode: str
    commit_id: str
    status: str
    html_url: str | None
    inline_count: int
    error: str | None
    created_at: datetime


class ReviewDetail(ReviewListItem):
    base_sha: str | None
    merge_base_sha: str | None
    summary: dict[str, Any] | None
    stats: dict[str, Any]
    limitations: list[str]
    test_suggestions: list[dict[str, Any]]
    error: str | None
    settings_snapshot: dict[str, Any]
    pr_url: str = ""
    findings: list[FindingOut] = Field(default_factory=list)
    files: list[FileOut] = Field(default_factory=list)
    publications: list[PublicationOut] = Field(default_factory=list)
    usage: dict[str, Any] = Field(default_factory=dict)
    permission: str = "read"


class FindingUpdateIn(BaseModel):
    status: Literal["open", "dismissed", "accepted"]
    reason: str = Field(default="", max_length=500)


class PublishIn(BaseModel):
    inline: bool = True
    allow_stale: bool = False
    confirm: bool = Field(
        default=False, description="Must be true: publishing posts to GitHub on your behalf."
    )


class CancelIn(BaseModel):
    reason: str = Field(default="", max_length=300)


class AuditOut(_ORM):
    id: UUID
    actor_user_id: UUID | None
    action: str
    target_type: str
    target_id: str
    details: dict[str, Any]
    ip: str | None
    created_at: datetime


PullOut.model_rebuild()
