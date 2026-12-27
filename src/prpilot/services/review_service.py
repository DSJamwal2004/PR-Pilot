"""Review lifecycle: request → (worker) execute → persist → optional auto-publish."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from prpilot.core.config import Settings
from prpilot.core.errors import (
    ConflictError,
    GitError,
    GitHubAuthError,
    GitHubError,
    GitHubRateLimitError,
    InvalidStateTransitionError,
    LLMError,
    PRPilotError,
    RepositoryNotFoundError,
)
from prpilot.core.fs import remove_tree
from prpilot.core.ids import generate_uuid
from prpilot.db.models.job import Job, JobKind, JobStatus
from prpilot.db.models.repository import Repository
from prpilot.db.models.review import (
    ACTIVE_REVIEW_STATUSES,
    FindingStatus,
    LLMCall,
    PullRequest,
    Review,
    ReviewFileRecord,
    ReviewFinding,
    ReviewStatus,
)
from prpilot.github.client import GitHubClient
from prpilot.llm.base import LLMProvider
from prpilot.review.config import (
    REPO_CONFIG_FILENAMES,
    RepoConfigError,
    parse_repo_config,
    resolve_settings,
)
from prpilot.review.pipeline import ReviewOutcome, ReviewPipeline
from prpilot.review.source import ReviewSnapshot, snapshot_from_github
from prpilot.services.audit import record_audit

logger = structlog.get_logger(__name__)

TERMINAL_REVIEW_STATUSES = {
    ReviewStatus.COMPLETED.value,
    ReviewStatus.PARTIAL.value,
    ReviewStatus.FAILED.value,
    ReviewStatus.CANCELLED.value,
}


def _now() -> datetime:
    return datetime.now(UTC)


def to_ranges(lines: set[int]) -> list[list[int]]:
    ranges: list[list[int]] = []
    for n in sorted(lines):
        if ranges and n == ranges[-1][1] + 1:
            ranges[-1][1] = n
        else:
            ranges.append([n, n])
    return ranges


def from_ranges(ranges: list[list[int]]) -> set[int]:
    return {n for start, end in ranges for n in range(start, end + 1)}


async def upsert_pull_request(
    session: AsyncSession, repository_id: UUID, data: dict[str, Any]
) -> PullRequest:
    number = int(data["number"])
    result = await session.execute(
        select(PullRequest).where(
            PullRequest.repository_id == repository_id, PullRequest.number == number
        )
    )
    pr = result.scalar_one_or_none()
    if pr is None:
        pr = PullRequest(id=generate_uuid(), repository_id=repository_id, number=number)
        session.add(pr)
    pr.title = str(data.get("title") or "")[:1024]
    pr.author = str((data.get("user") or {}).get("login", ""))
    pr.state = "merged" if data.get("merged_at") else str(data.get("state", "open"))
    pr.draft = bool(data.get("draft", False))
    pr.base_ref = str((data.get("base") or {}).get("ref", ""))
    pr.head_ref = str((data.get("head") or {}).get("ref", ""))
    pr.base_sha = str((data.get("base") or {}).get("sha", ""))
    pr.head_sha = str((data.get("head") or {}).get("sha", ""))
    pr.html_url = str(data.get("html_url", ""))
    pr.synced_at = _now()
    await session.flush()
    return pr


class ReviewService:
    """Request-path operations (called from API and webhook handlers)."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings

    async def active_review_for(
        self, repository_id: UUID, pr_number: int, head_sha: str
    ) -> Review | None:
        result = await self.session.execute(
            select(Review).where(
                Review.repository_id == repository_id,
                Review.pr_number == pr_number,
                Review.head_sha == head_sha,
                Review.status.in_(ACTIVE_REVIEW_STATUSES),
            )
        )
        return result.scalar_one_or_none()

    async def request_review(
        self,
        repo: Repository,
        pr_data: dict[str, Any],
        *,
        trigger: str,
        user_id: UUID | None,
    ) -> tuple[Review, bool]:
        """Create a queued review for the PR's current head. Idempotent per head SHA."""
        head_sha = str(pr_data["head"]["sha"])
        number = int(pr_data["number"])
        existing = await self.active_review_for(repo.id, number, head_sha)
        if existing is not None:
            return existing, False

        pr = await upsert_pull_request(self.session, repo.id, pr_data)
        review = Review(
            id=generate_uuid(),
            repository_id=repo.id,
            pull_request_id=pr.id,
            pr_number=number,
            head_sha=head_sha,
            base_sha=str(pr_data["base"]["sha"]),
            status=ReviewStatus.QUEUED.value,
            trigger=trigger,
            requested_by_id=user_id,
            progress={"stage": "queued", "done": 0, "total": 0},
        )
        try:
            async with self.session.begin_nested():
                self.session.add(review)
                await self.session.flush()
                self.session.add(
                    Job(
                        id=generate_uuid(),
                        kind=JobKind.REVIEW_PR.value,
                        dedupe_key=f"review:{review.id}",
                        status=JobStatus.PENDING.value,
                        review_id=review.id,
                        payload={"review_id": str(review.id)},
                        max_attempts=3,
                    )
                )
                await self.session.flush()
        except IntegrityError:
            # A concurrent request created the review for this head first.
            raced = await self.active_review_for(repo.id, number, head_sha)
            if raced is None:
                raise
            return raced, False
        await record_audit(
            self.session,
            action="review.requested",
            target_type="review",
            target_id=str(review.id),
            actor_user_id=user_id,
            details={
                "repo": repo.full_name,
                "pr": number,
                "head_sha": head_sha,
                "trigger": trigger,
            },
        )
        return review, True

    async def cancel(self, review: Review, user_id: UUID | None, reason: str = "") -> Review:
        if review.status in TERMINAL_REVIEW_STATUSES:
            raise InvalidStateTransitionError(f"Review is already {review.status}.")
        review.cancel_requested = True
        if review.status == ReviewStatus.QUEUED.value:
            review.status = ReviewStatus.CANCELLED.value
            review.finished_at = _now()
            await self.session.execute(
                delete(Job).where(Job.review_id == review.id, Job.status == JobStatus.PENDING.value)
            )
        await record_audit(
            self.session,
            action="review.cancelled",
            target_type="review",
            target_id=str(review.id),
            actor_user_id=user_id,
            details={"reason": reason[:300]},
        )
        await self.session.flush()
        return review

    async def cancel_active_for_pr(self, repository_id: UUID, pr_number: int) -> int:
        result = await self.session.execute(
            select(Review).where(
                Review.repository_id == repository_id,
                Review.pr_number == pr_number,
                Review.status.in_(ACTIVE_REVIEW_STATUSES),
            )
        )
        reviews = list(result.scalars().all())
        for review in reviews:
            await self.cancel(review, None, "pull request closed")
        return len(reviews)

    async def set_finding_status(
        self, finding: ReviewFinding, status: FindingStatus, reason: str, user_id: UUID
    ) -> ReviewFinding:
        finding.status = status.value
        finding.status_reason = reason[:500] or None
        finding.status_changed_by_id = user_id
        await record_audit(
            self.session,
            action=f"finding.{status.value}",
            target_type="finding",
            target_id=str(finding.id),
            actor_user_id=user_id,
            details={
                "review_id": str(finding.review_id),
                "severity": finding.severity,
                "reason": finding.status_reason,
            },
        )
        await self.session.flush()
        return finding


# ---------------------------------------------------------------------------
# Execution (worker side)
# ---------------------------------------------------------------------------


class RetryableReviewError(PRPilotError):
    """Transient failure: the job should be retried later."""


SnapshotLoader = Callable[[Review, Repository, Path], Awaitable[ReviewSnapshot]]
PostReviewHook = Callable[[UUID], Awaitable[None]]


class ReviewExecutor:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        provider_factory: Callable[[], LLMProvider],
        github_client: GitHubClient | None = None,
        snapshot_loader: SnapshotLoader | None = None,
        after_review: PostReviewHook | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.provider_factory = provider_factory
        self.github_client = github_client
        self.snapshot_loader = snapshot_loader or self._load_from_github
        self.after_review = after_review

    async def _load_from_github(
        self, review: Review, repo: Repository, workdir: Path
    ) -> ReviewSnapshot:
        if self.github_client is None:
            raise GitHubAuthError("GitHub App is not configured; cannot fetch pull requests.")
        snapshot, _ = await snapshot_from_github(
            self.github_client,
            repo.installation_id,
            repo.owner,
            repo.name,
            review.pr_number,
            workdir,
            expected_head_sha=review.head_sha,
        )
        return snapshot

    async def _update(self, review_id: UUID, **fields: Any) -> None:
        async with self.session_factory() as session:
            review = await session.get(Review, review_id)
            if review is not None:
                for key, value in fields.items():
                    setattr(review, key, value)
                await session.commit()

    async def _is_cancelled(self, review_id: UUID) -> bool:
        async with self.session_factory() as session:
            result = await session.execute(
                select(Review.cancel_requested).where(Review.id == review_id)
            )
            return bool(result.scalar_one_or_none())

    async def execute(self, review_id: UUID, *, final_attempt: bool = True) -> str:
        """Run one review. With ``final_attempt=False`` a review that failed only because the
        model was unavailable raises :class:`RetryableReviewError` instead of being saved."""
        async with self.session_factory() as session:
            review = await session.get(Review, review_id)
            if review is None:
                raise RepositoryNotFoundError(f"Review {review_id} not found")
            if review.status in TERMINAL_REVIEW_STATUSES:
                return review.status
            repo = await session.get(Repository, review.repository_id)
            if repo is None:
                raise RepositoryNotFoundError("Repository for review not found")
            if review.cancel_requested:
                review.status = ReviewStatus.CANCELLED.value
                review.finished_at = _now()
                await session.commit()
                return review.status
            review.status = ReviewStatus.PROCESSING.value
            review.started_at = review.started_at or _now()
            review.error = None
            review.progress = {"stage": "fetching", "done": 0, "total": 0}
            repo_settings = dict(repo.review_settings or {})
            await session.commit()
            # Detach (attributes stay loaded: expire_on_commit=False) for use after close.
            session.expunge_all()

        workdir = self.settings.workspaces_root / "reviews" / str(review_id)
        snapshot: ReviewSnapshot | None = None
        try:
            try:
                snapshot = await self.snapshot_loader(review, repo, workdir)
            except GitHubRateLimitError as exc:
                raise RetryableReviewError(f"GitHub rate limited: {exc.message}") from exc
            except GitHubAuthError as exc:
                return await self._fail(review_id, f"GitHub access failed: {exc.message}")
            except (GitHubError, GitError) as exc:
                raise RetryableReviewError(
                    f"Could not fetch the pull request: {exc.message}"
                ) from exc

            file_overrides: dict[str, Any] | None = None
            config_notes: list[str] = []
            for name in REPO_CONFIG_FILENAMES:
                text = await snapshot.read_base(name, 64_000)
                if text is None:
                    continue
                try:
                    file_overrides = parse_repo_config(text)
                    config_notes.append(f"Applied {name} from the base commit.")
                except RepoConfigError as exc:
                    config_notes.append(f"{name} ignored: {exc}")
                break
            review_settings, notes = resolve_settings(repo_settings, file_overrides)
            config_notes += notes

            try:
                provider = self.provider_factory()
            except PRPilotError as exc:
                return await self._fail(review_id, f"LLM provider misconfigured: {exc.message}")

            pipeline = ReviewPipeline(provider, self.settings, review_settings)
            pipeline.limitations.extend(n for n in config_notes if "ignored" in n)

            async def progress(stage: str, done: int, total: int) -> None:
                await self._update(
                    review_id, progress={"stage": stage, "done": done, "total": total}
                )

            try:
                outcome = await pipeline.run(
                    snapshot, progress=progress, is_cancelled=lambda: self._is_cancelled(review_id)
                )
            except LLMError as exc:
                return await self._fail(review_id, f"LLM error: {exc.message}")
            if outcome.transient_error and not final_attempt:
                raise RetryableReviewError(f"Model unavailable: {outcome.transient_error}")

            await self._persist(
                review_id, snapshot, outcome, review_settings.model_dump(), config_notes
            )
        finally:
            if snapshot is not None:
                snapshot.cleanup()
            remove_tree(workdir)  # also covers a clone that failed or timed out part-way

        if self.after_review is not None and outcome.status in ("completed", "partial"):
            try:
                await self.after_review(review_id)
            except Exception as exc:  # auto-publish problems never fail the review
                logger.error("review.after_hook_failed", review_id=str(review_id), error=str(exc))
        return outcome.status

    async def _fail(self, review_id: UUID, message: str) -> str:
        await self._update(
            review_id,
            status=ReviewStatus.FAILED.value,
            error=message[:2000],
            finished_at=_now(),
            progress={"stage": "failed", "done": 0, "total": 0},
        )
        return ReviewStatus.FAILED.value

    async def mark_waiting(self, review_id: UUID, message: str) -> None:
        """Back to queued while the job waits for its next attempt; the reason stays visible."""
        await self._update(
            review_id,
            status=ReviewStatus.QUEUED.value,
            error=f"Will retry automatically: {message}"[:2000],
            progress={"stage": "queued", "done": 0, "total": 0},
        )

    async def mark_failed(self, review_id: UUID, message: str) -> None:
        await self._fail(review_id, message)

    async def _persist(
        self,
        review_id: UUID,
        snapshot: ReviewSnapshot,
        outcome: ReviewOutcome,
        settings_snapshot: dict[str, Any],
        config_notes: list[str],
    ) -> None:
        async with self.session_factory() as session:
            review = await session.get(Review, review_id)
            if review is None:
                return
            review.base_sha = snapshot.base_sha
            review.merge_base_sha = snapshot.merge_base_sha
            review.status = outcome.status
            review.summary = outcome.analysis.model_dump() if outcome.analysis else None
            review.overall_risk = outcome.overall_risk
            review.stats = {**outcome.stats, "config_notes": config_notes}
            review.limitations = outcome.limitations
            review.test_suggestions = [t.model_dump() for t in outcome.test_suggestions]
            review.settings_snapshot = settings_snapshot
            review.error = outcome.error
            review.finished_at = _now()
            review.progress = {"stage": outcome.status, "done": 1, "total": 1}

            for rf in outcome.files:
                session.add(
                    ReviewFileRecord(
                        review_id=review_id,
                        path=rf.path,
                        old_path=rf.diff.old_path,
                        change=rf.diff.status.value,
                        kind=rf.cls.kind.value,
                        language=rf.cls.language,
                        additions=rf.diff.additions,
                        deletions=rf.diff.deletions,
                        state=rf.state,
                        skip_reason=rf.skip_reason,
                        commentable_ranges=to_ranges(rf.commentable),
                    )
                )
            seen: set[str] = set()
            for f in outcome.findings:
                fingerprint = f.fingerprint
                suffix = 1
                while fingerprint in seen:
                    suffix += 1
                    fingerprint = f"{f.fingerprint[:30]}-{suffix}"
                seen.add(fingerprint)
                session.add(
                    ReviewFinding(
                        review_id=review_id,
                        fingerprint=fingerprint,
                        source=f.source.value,
                        category=f.category,
                        severity=f.severity,
                        confidence=f.confidence,
                        verification=f.verification.value,
                        verification_note=f.verification_note,
                        path=f.path,
                        start_line=f.start_line,
                        end_line=f.end_line,
                        anchor_line=f.anchor_line,
                        title=f.title[:300],
                        description=f.description,
                        impact=f.impact,
                        suggestion=f.suggestion,
                        suggested_code=f.suggested_code,
                        evidence=f.evidence,
                        rule_id=f.rule_id,
                        introduced_by_change=f.introduced_by_change,
                        is_style=f.is_style,
                        notes=f.validation_notes,
                        code_context=f.code_context,
                    )
                )
            for call in outcome.llm_calls:
                session.add(
                    LLMCall(
                        review_id=review_id,
                        stage=call.stage,
                        provider=call.provider,
                        model=call.model,
                        input_tokens=call.input_tokens,
                        output_tokens=call.output_tokens,
                        latency_ms=call.latency_ms,
                        ok=call.ok,
                        error=call.error,
                    )
                )
            await session.commit()
        logger.info(
            "review.persisted",
            review_id=str(review_id),
            status=outcome.status,
            findings=len(outcome.findings),
        )


def assert_publishable(review: Review) -> None:
    if review.status not in (ReviewStatus.COMPLETED.value, ReviewStatus.PARTIAL.value):
        raise ConflictError(
            f"Only completed or partial reviews can be published (is {review.status})."
        )
