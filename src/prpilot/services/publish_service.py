"""Controlled publishing of reviews to GitHub (preview → explicit approval → post)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from prpilot.core.config import Settings
from prpilot.core.errors import ConflictError, GitHubError, PublishError
from prpilot.db.models.repository import Repository
from prpilot.db.models.review import Publication, Review, ReviewFileRecord
from prpilot.github.client import GitHubClient
from prpilot.review.config import PublishMode, ReviewSettings
from prpilot.review.publish import FindingView, PublishPlan, build_publish_plan
from prpilot.services.audit import record_audit
from prpilot.services.review_service import assert_publishable, from_ranges

logger = structlog.get_logger(__name__)


@dataclass
class Preview:
    plan: PublishPlan
    head_sha: str
    current_head_sha: str | None
    stale: bool
    already_published: Publication | None


def finding_views(review: Review) -> list[FindingView]:
    return [
        FindingView(
            id=str(f.id),
            path=f.path,
            start_line=f.start_line,
            end_line=f.end_line,
            anchor_line=f.anchor_line,
            severity=f.severity,
            category=f.category,
            confidence=f.confidence,
            verification=f.verification,
            title=f.title,
            description=f.description,
            impact=f.impact,
            suggestion=f.suggestion,
            suggested_code=f.suggested_code,
            source=f.source,
            status=f.status,
        )
        for f in review.findings
    ]


class PublishService:
    def __init__(
        self, session: AsyncSession, settings: Settings, github_client: GitHubClient | None
    ) -> None:
        self.session = session
        self.settings = settings
        self.client = github_client

    def _review_url(self, review: Review) -> str:
        return f"{self.settings.public_base_url.rstrip('/')}/app/#/reviews/{review.id}"

    async def _commentable(self, review: Review) -> dict[str, set[int]]:
        result = await self.session.execute(
            select(ReviewFileRecord).where(ReviewFileRecord.review_id == review.id)
        )
        return {f.path: from_ranges(f.commentable_ranges) for f in result.scalars().all()}

    async def _existing(self, review: Review, mode: str) -> Publication | None:
        result = await self.session.execute(
            select(Publication).where(Publication.idempotency_key == f"{review.id}:{mode}")
        )
        return result.scalar_one_or_none()

    async def preview(self, review: Review, repo: Repository, include_inline: bool) -> Preview:
        assert_publishable(review)
        settings = ReviewSettings.model_validate(review.settings_snapshot or {})
        plan = build_publish_plan(
            head_sha=review.head_sha,
            overall_risk=review.overall_risk,
            summary=review.summary,
            findings=finding_views(review),
            test_suggestions=review.test_suggestions,
            limitations=review.limitations,
            stats=review.stats,
            settings=settings,
            commentable=await self._commentable(review),
            include_inline=include_inline,
            review_url=self._review_url(review),
        )
        current: str | None = None
        if self.client is not None:
            pr = await self.client.get_pull_request(
                repo.installation_id, repo.owner, repo.name, review.pr_number
            )
            current = str(pr["head"]["sha"])
        mode = "review" if include_inline else "summary"
        return Preview(
            plan=plan,
            head_sha=review.head_sha,
            current_head_sha=current,
            stale=current is not None and current != review.head_sha,
            already_published=await self._existing(review, mode),
        )

    async def publish(
        self,
        review: Review,
        repo: Repository,
        *,
        user_id: UUID | None,
        include_inline: bool,
        allow_stale: bool = False,
        ip: str | None = None,
    ) -> Publication:
        if self.client is None:
            raise PublishError("GitHub App is not configured; cannot publish.")
        preview = await self.preview(review, repo, include_inline)
        existing = preview.already_published
        if existing is not None and existing.status == "published":
            raise ConflictError(
                "This review was already published.",
                {"publication_id": str(existing.id), "url": existing.html_url},
            )
        if preview.stale and not allow_stale:
            raise ConflictError(
                "The pull request has new commits since this review. Re-run the review, or "
                "publish anyway with allow_stale=true (comments will be marked outdated).",
                {"reviewed": review.head_sha, "current": preview.current_head_sha},
            )
        mode = "review" if include_inline else "summary"
        publication = existing or Publication(
            review_id=review.id,
            user_id=user_id,
            mode=mode,
            commit_id=review.head_sha,
            idempotency_key=f"{review.id}:{mode}",
        )
        publication.user_id = user_id
        publication.status = "pending"
        publication.error = None
        self.session.add(publication)
        await self.session.flush()

        plan = preview.plan
        comments = plan.comments
        try:
            response = await self.client.create_review(
                repo.installation_id,
                repo.owner,
                repo.name,
                review.pr_number,
                commit_id=review.head_sha,
                body=plan.body,
                comments=comments,
            )
        except GitHubError as exc:
            status = exc.details.get("status_code") if exc.details else None
            if comments and status == 422:
                # A comment position was rejected; fall back to a summary-only review.
                logger.warning("publish.inline_rejected", review_id=str(review.id))
                fallback = build_publish_plan(
                    head_sha=review.head_sha,
                    overall_risk=review.overall_risk,
                    summary=review.summary,
                    findings=finding_views(review),
                    test_suggestions=review.test_suggestions,
                    limitations=review.limitations
                    + ["GitHub rejected inline positions; all findings are listed here."],
                    stats=review.stats,
                    settings=ReviewSettings.model_validate(review.settings_snapshot or {}),
                    commentable=None,
                    include_inline=False,
                    review_url=self._review_url(review),
                )
                comments = []
                plan = fallback
                try:
                    response = await self.client.create_review(
                        repo.installation_id,
                        repo.owner,
                        repo.name,
                        review.pr_number,
                        commit_id=review.head_sha,
                        body=plan.body,
                        comments=[],
                    )
                except GitHubError as exc2:
                    return await self._failed(publication, review, user_id, exc2, ip)
            else:
                return await self._failed(publication, review, user_id, exc, ip)

        publication.status = "published"
        publication.github_id = int(response.get("id", 0)) or None
        publication.html_url = str(response.get("html_url", "")) or None
        publication.finding_ids = plan.inline_finding_ids + plan.summary_only_finding_ids
        publication.inline_count = len(comments)
        await record_audit(
            self.session,
            action="review.published",
            target_type="review",
            target_id=str(review.id),
            actor_user_id=user_id,
            details={
                "repo": repo.full_name,
                "pr": review.pr_number,
                "commit_id": review.head_sha,
                "inline_comments": len(comments),
                "github_review_id": publication.github_id,
                "automatic": user_id is None,
            },
            ip=ip,
        )
        await self.session.flush()
        return publication

    async def _failed(
        self,
        publication: Publication,
        review: Review,
        user_id: UUID | None,
        exc: GitHubError,
        ip: str | None,
    ) -> Publication:
        publication.status = "failed"
        publication.error = exc.message[:1000]
        await record_audit(
            self.session,
            action="review.publish_failed",
            target_type="review",
            target_id=str(review.id),
            actor_user_id=user_id,
            details={"error": exc.message[:300]},
            ip=ip,
        )
        # Persist the failure record and audit event even though the request errors out.
        await self.session.commit()
        raise PublishError(f"GitHub rejected the review: {exc.message}")


def plan_to_dict(preview: Preview) -> dict[str, Any]:
    return {
        "body": preview.plan.body,
        "comments": preview.plan.comments,
        "inline_finding_ids": preview.plan.inline_finding_ids,
        "summary_only_finding_ids": preview.plan.summary_only_finding_ids,
        "excluded_finding_ids": preview.plan.excluded_finding_ids,
        "head_sha": preview.head_sha,
        "current_head_sha": preview.current_head_sha,
        "stale": preview.stale,
        "already_published": (
            {
                "id": str(preview.already_published.id),
                "status": preview.already_published.status,
                "url": preview.already_published.html_url,
            }
            if preview.already_published
            else None
        ),
    }


async def auto_publish(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    client: GitHubClient | None,
    review_id: UUID,
) -> str:
    """Publish a finished review when its repository opted in (``publish_mode``).

    Repository administrators choose the mode; it is never read from the repository's
    own ``.prpilot.yml``, so a pull request cannot turn publishing on for itself. The
    review is always posted with event COMMENT. Returns what was done, for logging.
    """
    async with session_factory() as session:
        review = await session.get(Review, review_id)
        if review is None:
            return "missing"
        repo = await session.get(Repository, review.repository_id)
        if repo is None:
            return "missing"
        mode = ReviewSettings.model_validate(repo.review_settings or {}).publish_mode
        if mode == PublishMode.MANUAL or client is None:
            return "manual"
        include_inline = mode == PublishMode.AUTO_REVIEW
        try:
            await PublishService(session, settings, client).publish(
                review, repo, user_id=None, include_inline=include_inline
            )
        except (ConflictError, PublishError) as exc:
            logger.warning(
                "review.auto_publish_skipped", review_id=str(review_id), reason=exc.message
            )
            return "skipped"
        await session.commit()
        return "published"
