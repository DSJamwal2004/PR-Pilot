"""Reviews, findings, publishing to GitHub, dashboard and audit log."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.api.dependencies import get_publish_service, get_review_service
from prpilot.api.security import (
    authorize_repository,
    client_ip,
    get_principal,
    require_admin,
)
from prpilot.core.errors import EntityNotFoundError, ValidationError
from prpilot.db.models.repository import Repository
from prpilot.db.models.review import (
    AuditEvent,
    FindingStatus,
    LLMCall,
    Publication,
    PullRequest,
    RepositoryAccess,
    Review,
    ReviewFinding,
)
from prpilot.db.session import get_db_session
from prpilot.schemas.reviews import (
    AuditOut,
    CancelIn,
    FileOut,
    FindingOut,
    FindingUpdateIn,
    PublicationOut,
    PublishIn,
    ReviewDetail,
    ReviewListItem,
)
from prpilot.services.auth_service import Principal
from prpilot.services.publish_service import PublishService, plan_to_dict
from prpilot.services.review_service import ReviewService

router = APIRouter(tags=["reviews"])

SEVERITIES = ("critical", "high", "medium", "low", "info")


def _counts(findings: list[ReviewFinding]) -> dict[str, int]:
    counts = dict.fromkeys(SEVERITIES, 0)
    for f in findings:
        if f.status != FindingStatus.DISMISSED.value:
            counts[f.severity] = counts.get(f.severity, 0) + 1
    return counts


async def _pr_meta(session: AsyncSession, review: Review) -> PullRequest | None:
    if review.pull_request_id is None:
        return None
    return await session.get(PullRequest, review.pull_request_id)


async def review_detail(
    session: AsyncSession, review: Review, repo: Repository, permission: str
) -> ReviewDetail:
    await session.refresh(review, attribute_names=["findings", "files"])
    pr = await _pr_meta(session, review)
    publications = (
        await session.execute(
            select(Publication)
            .where(Publication.review_id == review.id)
            .order_by(Publication.created_at.desc())
        )
    ).scalars()
    usage_row = (
        await session.execute(
            select(
                func.count(LLMCall.id),
                func.coalesce(func.sum(LLMCall.input_tokens), 0),
                func.coalesce(func.sum(LLMCall.output_tokens), 0),
                func.coalesce(func.sum(LLMCall.latency_ms), 0),
            ).where(LLMCall.review_id == review.id)
        )
    ).one()
    findings = sorted(
        review.findings,
        key=lambda f: (SEVERITIES.index(f.severity) if f.severity in SEVERITIES else 9, f.path),
    )
    detail = ReviewDetail.model_validate(
        {
            **{k: getattr(review, k) for k in ReviewDetail.model_fields if hasattr(review, k)},
            "findings": [],
            "files": [],
            "publications": [],
        }
    )
    detail.repository = repo.full_name
    detail.pr_title = pr.title if pr else ""
    detail.pr_url = pr.html_url if pr else ""
    detail.findings = [FindingOut.model_validate(f) for f in findings]
    detail.files = [FileOut.model_validate(f) for f in review.files]
    detail.publications = [PublicationOut.model_validate(p) for p in publications]
    detail.finding_counts = _counts(review.findings)
    detail.usage = {
        "llm_calls": int(usage_row[0]),
        "input_tokens": int(usage_row[1]),
        "output_tokens": int(usage_row[2]),
        "llm_latency_ms": int(usage_row[3]),
    }
    detail.permission = permission
    return detail


async def _load_review(
    session: AsyncSession, principal: Principal, review_id: UUID, required: str
) -> tuple[Review, Repository, str]:
    review = await session.get(Review, review_id)
    if review is None:
        raise EntityNotFoundError("Review", review_id)
    try:
        repo, permission = await authorize_repository(
            session, principal, review.repository_id, required
        )
    except EntityNotFoundError:
        raise EntityNotFoundError("Review", review_id) from None
    return review, repo, permission


def _visible(query: Any, principal: Principal) -> Any:
    if principal.is_admin:
        return query
    return query.join(
        RepositoryAccess,
        (RepositoryAccess.repository_id == Review.repository_id)
        & (RepositoryAccess.user_id == principal.user.id),
    )


@router.get("/reviews", response_model=list[ReviewListItem], summary="List reviews")
async def list_reviews(
    repository_id: UUID | None = None,
    pr_number: int | None = None,
    status: str | None = Query(
        None, pattern="^(queued|processing|completed|partial|failed|cancelled)$"
    ),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[ReviewListItem]:
    query = _visible(select(Review, Repository.full_name), principal).join(
        Repository, Repository.id == Review.repository_id
    )
    if repository_id:
        query = query.where(Review.repository_id == repository_id)
    if pr_number is not None:
        query = query.where(Review.pr_number == pr_number)
    if status:
        query = query.where(Review.status == status)
    query = query.order_by(Review.created_at.desc()).limit(limit).offset(offset)
    rows = (await session.execute(query)).all()

    pr_ids = [r.pull_request_id for r, _ in rows if r.pull_request_id]
    titles: dict[UUID, str] = {}
    if pr_ids:
        for pr in (
            await session.execute(select(PullRequest).where(PullRequest.id.in_(pr_ids)))
        ).scalars():
            titles[pr.id] = pr.title

    out = []
    for review, full_name in rows:
        item = ReviewListItem.model_validate(review)
        item.repository = full_name
        item.pr_title = titles.get(review.pull_request_id, "") if review.pull_request_id else ""
        item.finding_counts = _counts(review.findings)
        out.append(item)
    return out


@router.get("/reviews/{review_id}", response_model=ReviewDetail, summary="Review details")
async def get_review(
    review_id: UUID,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_db_session),
) -> ReviewDetail:
    review, repo, permission = await _load_review(session, principal, review_id, "read")
    return await review_detail(session, review, repo, permission)


@router.post("/reviews/{review_id}/cancel", response_model=ReviewDetail, summary="Cancel")
async def cancel_review(
    review_id: UUID,
    body: CancelIn,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_db_session),
    reviews: ReviewService = Depends(get_review_service),
) -> ReviewDetail:
    review, repo, permission = await _load_review(session, principal, review_id, "write")
    await reviews.cancel(review, principal.user.id, body.reason)
    return await review_detail(session, review, repo, permission)


@router.patch("/findings/{finding_id}", response_model=FindingOut, summary="Triage a finding")
async def update_finding(
    finding_id: UUID,
    body: FindingUpdateIn,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_db_session),
    reviews: ReviewService = Depends(get_review_service),
) -> FindingOut:
    finding = await session.get(ReviewFinding, finding_id)
    if finding is None:
        raise EntityNotFoundError("Finding", finding_id)
    try:
        await _load_review(session, principal, finding.review_id, "write")
    except EntityNotFoundError:
        raise EntityNotFoundError("Finding", finding_id) from None
    await reviews.set_finding_status(
        finding, FindingStatus(body.status), body.reason, principal.user.id
    )
    return FindingOut.model_validate(finding)


@router.get("/reviews/{review_id}/publish-preview", summary="Preview what would be posted")
async def publish_preview(
    review_id: UUID,
    inline: bool = True,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_db_session),
    publisher: PublishService = Depends(get_publish_service),
) -> dict[str, Any]:
    review, repo, _ = await _load_review(session, principal, review_id, "write")
    return plan_to_dict(await publisher.preview(review, repo, include_inline=inline))


@router.post(
    "/reviews/{review_id}/publish",
    response_model=PublicationOut,
    summary="Publish the review to GitHub as a COMMENT review",
    description=(
        "Posts a single pull request review with event COMMENT. PR-Pilot never approves, "
        "requests changes, merges or closes pull requests."
    ),
)
async def publish_review(
    review_id: UUID,
    body: PublishIn,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_db_session),
    publisher: PublishService = Depends(get_publish_service),
) -> PublicationOut:
    if not body.confirm:
        raise ValidationError("Set confirm=true to publish to GitHub.")
    review, repo, _ = await _load_review(session, principal, review_id, "write")
    publication = await publisher.publish(
        review,
        repo,
        user_id=principal.user.id,
        include_inline=body.inline,
        allow_stale=body.allow_stale,
        ip=client_ip(request),
    )
    return PublicationOut.model_validate(publication)


@router.get("/dashboard", summary="Overview counts for repositories you can access")
async def dashboard(
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    by_status: dict[str, int] = dict(
        (
            await session.execute(
                _visible(select(Review.status, func.count(Review.id)), principal).group_by(
                    Review.status
                )
            )
        ).all()
    )
    by_severity: dict[str, int] = dict(
        (
            await session.execute(
                _visible(
                    select(ReviewFinding.severity, func.count(ReviewFinding.id)).join(
                        Review, Review.id == ReviewFinding.review_id
                    ),
                    principal,
                )
                .where(ReviewFinding.status != FindingStatus.DISMISSED.value)
                .group_by(ReviewFinding.severity)
            )
        ).all()
    )
    triage: dict[str, int] = dict(
        (
            await session.execute(
                _visible(
                    select(ReviewFinding.status, func.count(ReviewFinding.id)).join(
                        Review, Review.id == ReviewFinding.review_id
                    ),
                    principal,
                ).group_by(ReviewFinding.status)
            )
        ).all()
    )
    return {
        "reviews_by_status": by_status,
        "open_findings_by_severity": by_severity,
        "findings_by_triage": triage,
    }


@router.get("/audit", response_model=list[AuditOut], summary="Audit log (admin)")
async def audit_log(
    action: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    _admin: Principal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> list[AuditOut]:
    query = select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(limit)
    if action:
        query = query.where(AuditEvent.action == action)
    return [AuditOut.model_validate(e) for e in (await session.execute(query)).scalars()]
