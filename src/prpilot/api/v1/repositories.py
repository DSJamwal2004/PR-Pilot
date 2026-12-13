"""Repositories: listing, review settings, open pull requests and review requests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.api.dependencies import get_github_client, get_review_service
from prpilot.api.security import (
    authorize_repository,
    client_ip,
    get_principal,
    require_admin,
)
from prpilot.core.config import Settings, get_settings
from prpilot.core.errors import (
    RateLimitExceededError,
    RepositoryNotFoundError,
    ValidationError,
)
from prpilot.db.models.review import Review
from prpilot.db.repositories.repository_repository import RepositoryRepository
from prpilot.db.session import get_db_session
from prpilot.github.client import GitHubClient
from prpilot.review.config import ReviewSettings
from prpilot.schemas.repository import RepositoryResponse
from prpilot.schemas.reviews import (
    PullOut,
    RepoSettingsOut,
    RepositoryOut,
    ReviewBrief,
    ReviewDetail,
)
from prpilot.services.audit import record_audit
from prpilot.services.auth_service import AccessService, Principal
from prpilot.services.review_service import ReviewService

router = APIRouter(prefix="/repositories", tags=["repositories"])


def _repo_out(repo: Any, permission: str) -> RepositoryOut:
    out = RepositoryOut.model_validate(repo)
    out.permission = permission
    return out


@router.get("", response_model=list[RepositoryOut], summary="Repositories you can access")
async def list_repositories(
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[RepositoryOut]:
    rows = await AccessService(session).visible_repositories(principal)
    return [_repo_out(r, p) for r, p in rows]


@router.get(
    "/installations/{installation_id}",
    response_model=list[RepositoryResponse],
    summary="List repositories for an installation (admin)",
)
async def list_repositories_by_installation(
    installation_id: int,
    _admin: Principal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> list[RepositoryResponse]:
    repos = await RepositoryRepository(session).list_by_installation(installation_id)
    return [RepositoryResponse.model_validate(r) for r in repos]


@router.post("/sync-installations", summary="Import repositories from all installations (admin)")
async def sync_installations(
    installation_id: int = Query(..., description="GitHub App installation ID"),
    principal: Principal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
    client: GitHubClient = Depends(get_github_client),
) -> dict[str, int]:
    repos = RepositoryRepository(session)
    count = 0
    for gh in await client.list_installation_repositories(installation_id):
        existing = await repos.get_by_github_id(int(gh["id"]))
        await repos.upsert(
            github_repo_id=int(gh["id"]),
            owner=str(gh["owner"]["login"]),
            name=str(gh["name"]),
            full_name=str(gh["full_name"]),
            clone_url=str(gh.get("clone_url") or ""),
            default_branch=str(
                gh.get("default_branch") or (existing.default_branch if existing else "main")
            ),
            installation_id=installation_id,
            is_active=True,
        )
        count += 1
    await record_audit(
        session, "repositories.synced", "installation", str(installation_id),
        principal.user.id, {"count": count},
    )  # fmt: skip
    return {"repositories": count}


@router.get("/by-name/{owner}/{repo}", response_model=RepositoryOut, summary="Find by name")
async def get_repository_by_name(
    owner: str,
    repo: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_db_session),
) -> RepositoryOut:
    full_name = f"{owner}/{repo}"
    found = await RepositoryRepository(session).get_by_full_name(full_name)
    if not found:
        raise RepositoryNotFoundError(f"Repository '{full_name}' was not found.")
    repository, permission = await authorize_repository(session, principal, found.id, "read")
    return _repo_out(repository, permission)


@router.get("/{repository_id}", response_model=RepositoryOut, summary="Repository details")
async def get_repository(
    repository_id: UUID,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_db_session),
) -> RepositoryOut:
    repo, permission = await authorize_repository(session, principal, repository_id, "read")
    return _repo_out(repo, permission)


@router.get("/{repository_id}/settings", response_model=RepoSettingsOut, summary="Review settings")
async def get_settings_for_repo(
    repository_id: UUID,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_db_session),
) -> RepoSettingsOut:
    repo, _ = await authorize_repository(session, principal, repository_id, "read")
    stored = dict(repo.review_settings or {})
    effective = ReviewSettings.model_validate(stored).model_dump(mode="json")
    return RepoSettingsOut(settings=stored, effective=effective)


@router.put(
    "/{repository_id}/settings",
    response_model=RepoSettingsOut,
    summary="Update review settings (repository admin)",
)
async def update_settings_for_repo(
    repository_id: UUID,
    body: dict[str, Any],
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_db_session),
) -> RepoSettingsOut:
    repo, _ = await authorize_repository(session, principal, repository_id, "admin")
    unknown = set(body) - set(ReviewSettings.model_fields)
    if unknown:
        raise ValidationError(f"Unknown settings: {', '.join(sorted(unknown))}")
    try:
        validated = ReviewSettings.model_validate(body)
    except Exception as exc:  # pydantic.ValidationError
        raise ValidationError("Invalid review settings.", {"error": str(exc)[:1000]}) from exc
    stored = validated.model_dump(mode="json", include=set(body))
    before = dict(repo.review_settings or {})
    repo.review_settings = stored
    await record_audit(
        session, "repository.settings_updated", "repository", str(repo.id),
        principal.user.id, {"before": before, "after": stored}, ip=client_ip(request),
    )  # fmt: skip
    return RepoSettingsOut(settings=stored, effective=validated.model_dump(mode="json"))


@router.get("/{repository_id}/pulls", response_model=list[PullOut], summary="Open pull requests")
async def list_pulls(
    repository_id: UUID,
    state: str = Query("open", pattern="^(open|closed|all)$"),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_db_session),
    client: GitHubClient = Depends(get_github_client),
) -> list[PullOut]:
    repo, _ = await authorize_repository(session, principal, repository_id, "read")
    pulls = await client.list_pull_requests(
        repo.installation_id, repo.owner, repo.name, state=state, limit=100
    )
    numbers = [int(p["number"]) for p in pulls]
    latest: dict[int, Review] = {}
    if numbers:
        rows = await session.execute(
            select(Review)
            .where(Review.repository_id == repo.id, Review.pr_number.in_(numbers))
            .order_by(Review.created_at.asc())
        )
        for row in rows.scalars():
            latest[row.pr_number] = row
    out = []
    for p in pulls:
        review = latest.get(int(p["number"]))
        out.append(
            PullOut(
                number=int(p["number"]),
                title=str(p.get("title") or ""),
                author=str((p.get("user") or {}).get("login", "")),
                state=str(p.get("state") or ""),
                draft=bool(p.get("draft")),
                head_sha=str(p["head"]["sha"]),
                base_ref=str(p["base"]["ref"]),
                head_ref=str(p["head"]["ref"]),
                html_url=str(p.get("html_url") or ""),
                updated_at=p.get("updated_at"),
                latest_review=ReviewBrief.model_validate(review) if review else None,
            )
        )
    return out


@router.post(
    "/{repository_id}/pulls/{number}/reviews",
    response_model=ReviewDetail,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Request an AI review of a pull request",
)
async def request_review(
    repository_id: UUID,
    number: int,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    client: GitHubClient = Depends(get_github_client),
    reviews: ReviewService = Depends(get_review_service),
) -> ReviewDetail:
    from prpilot.api.v1.reviews import review_detail

    repo, permission = await authorize_repository(session, principal, repository_id, "write")
    if not repo.is_active:
        raise ValidationError("This repository is no longer covered by the GitHub App.")

    since = datetime.now(UTC) - timedelta(hours=1)
    recent = await session.scalar(
        select(func.count(Review.id)).where(
            Review.requested_by_id == principal.user.id, Review.created_at >= since
        )
    )
    if (recent or 0) >= settings.review_rate_limit_per_hour:
        raise RateLimitExceededError(
            f"Review limit reached ({settings.review_rate_limit_per_hour} per hour)."
        )

    pr = await client.get_pull_request(repo.installation_id, repo.owner, repo.name, number)
    review, created = await reviews.request_review(
        repo, pr, trigger="manual", user_id=principal.user.id
    )
    # request_review records the review.requested audit event.
    del created, request
    return await review_detail(session, review, repo, permission)
