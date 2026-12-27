"""Background worker that executes queued review jobs.

Each queue operation runs in its own short transaction that is committed immediately, so
leases are visible to other workers and ``FOR UPDATE SKIP LOCKED`` locks are released.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
import uuid
from datetime import UTC, datetime

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from prpilot.core.config import Settings
from prpilot.db.models.job import Job, JobKind, JobStatus
from prpilot.db.repositories.job_repository import JobRepository
from prpilot.services.auth_service import AuthService
from prpilot.services.review_service import RetryableReviewError, ReviewExecutor

logger = structlog.get_logger(__name__)

ERROR_PAUSE_SECONDS = 2.0
PURGE_INTERVAL_SECONDS = 3600.0


def _now() -> datetime:
    return datetime.now(UTC)


class ReviewWorker:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        executor: ReviewExecutor,
        settings: Settings,
        worker_id: str | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.executor = executor
        self.settings = settings
        self.worker_id = worker_id or f"review-worker-{uuid.uuid4().hex[:8]}"
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    async def _lease(self) -> Job | None:
        async with self.session_factory() as session:
            job = await JobRepository(session).lease_next(
                kind=JobKind.REVIEW_PR.value,
                worker_id=self.worker_id,
                lease_seconds=self.settings.worker_lease_seconds,
                now=_now(),
            )
            await session.commit()
            if job is not None:
                session.expunge(job)
            return job

    async def _heartbeat(self, job_id: uuid.UUID) -> None:
        interval = max(5, self.settings.worker_lease_seconds // 3)
        while True:
            await asyncio.sleep(interval)
            async with self.session_factory() as session:
                ok = await JobRepository(session).heartbeat(
                    job_id, self.worker_id, self.settings.worker_lease_seconds, _now()
                )
                await session.commit()
            if not ok:
                logger.warning("worker.heartbeat_lost", job_id=str(job_id))
                return

    async def _finish(self, job_id: uuid.UUID, *, retry_error: str | None = None) -> str:
        async with self.session_factory() as session:
            repo = JobRepository(session)
            if retry_error is None:
                await repo.complete(job_id, self.worker_id)
                state = JobStatus.COMPLETED.value
            else:
                job = await repo.get_by_id(job_id)
                delay = 30.0 * (2 ** max(0, (job.attempts if job else 1) - 1))
                await repo.retry_later(job_id, self.worker_id, _now(), delay, retry_error)
                state = job.status if job else JobStatus.DEAD.value
            await session.commit()
            return state

    async def process(self, job: Job) -> None:
        if job.review_id is None:
            await self._finish(job.id)
            return
        structlog.contextvars.bind_contextvars(job_id=str(job.id), review_id=str(job.review_id))
        heartbeat = asyncio.create_task(self._heartbeat(job.id))
        try:
            status = await asyncio.wait_for(
                self.executor.execute(
                    job.review_id, final_attempt=job.attempts >= job.max_attempts
                ),
                timeout=self.settings.review_job_timeout_seconds,
            )
            await self._finish(job.id)
            logger.info("worker.review_done", status=status)
        except RetryableReviewError as exc:
            state = await self._finish(job.id, retry_error=exc.message)
            if state == JobStatus.DEAD.value:
                await self.executor.mark_failed(
                    job.review_id, f"Gave up after {job.attempts} attempts: {exc.message}"
                )
            else:
                await self.executor.mark_waiting(job.review_id, exc.message)
                logger.warning("worker.review_retry", error=exc.message)
        except TimeoutError:
            await self._finish(job.id)
            await self.executor.mark_failed(
                job.review_id,
                f"Review exceeded the {self.settings.review_job_timeout_seconds}s time limit.",
            )
        except Exception as exc:
            logger.exception("worker.review_crashed")
            await self._finish(job.id)
            await self.executor.mark_failed(job.review_id, f"Internal error: {type(exc).__name__}")
        finally:
            heartbeat.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await heartbeat
            structlog.contextvars.clear_contextvars()

    async def reap(self) -> None:
        async with self.session_factory() as session:
            jobs = await JobRepository(session).reap_expired(_now())
            dead = [j.review_id for j in jobs if j.status == JobStatus.DEAD.value and j.review_id]
            await session.commit()
        for review_id in dead:
            await self.executor.mark_failed(review_id, "Worker lease expired too many times.")

    async def purge(self) -> None:
        """Delete sign-in sessions that expired over a week ago."""
        async with self.session_factory() as session:
            removed = await AuthService(session, self.settings).purge_expired_sessions()
            await session.commit()
        if removed:
            logger.info("worker.sessions_purged", count=removed)

    async def run_once(self) -> bool:
        """Lease and process one job. Returns False when the queue was empty."""
        job = await self._lease()
        if job is None:
            return False
        await self.process(job)
        return True

    async def run_forever(self) -> None:
        logger.info("worker.started", worker_id=self.worker_id)
        iterations = 0
        next_purge = time.monotonic()
        while not self._stop.is_set():
            try:
                if iterations % 60 == 0:
                    await self.reap()
                iterations += 1
                if time.monotonic() >= next_purge:
                    next_purge = time.monotonic() + PURGE_INTERVAL_SECONDS
                    await self.purge()
                if not await self.run_once():
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(
                            self._stop.wait(), self.settings.worker_poll_interval_seconds
                        )
            except Exception:
                logger.exception("worker.loop_error")
                await asyncio.sleep(ERROR_PAUSE_SECONDS)
        logger.info("worker.stopped", worker_id=self.worker_id)
