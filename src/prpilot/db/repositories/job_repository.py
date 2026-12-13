"""Repository for Job queue entities."""

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.db.models.job import Job, JobStatus
from prpilot.db.repositories.base import BaseRepository


class JobRepository(BaseRepository[Job]):
    """Data access repository for Job queue operations."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Job)

    async def get_by_dedupe_key(self, dedupe_key: str) -> Job | None:
        """Find an existing job by its unique deduplication key."""
        result = await self.session.execute(select(Job).where(Job.dedupe_key == dedupe_key))
        return result.scalar_one_or_none()

    async def list_by_run_id(self, run_id: UUID) -> list[Job]:
        """List all jobs associated with a specific agent run."""
        result = await self.session.execute(
            select(Job).where(Job.run_id == run_id).order_by(Job.created_at.desc())
        )
        return list(result.scalars().all())

    async def create(self, job: Job) -> Job:
        """Persist a new job in the queue."""
        return await self.add(job)

    async def lease_next(
        self,
        kind: str,
        worker_id: str,
        lease_seconds: int,
        now: datetime,
    ) -> Job | None:
        """Lease the next available job using FOR UPDATE SKIP LOCKED (SYSTEM_DESIGN.md §2)."""
        # A job is available if it's pending, or leased but expired, and attempts < max_attempts
        available_condition = or_(
            (Job.status == JobStatus.PENDING.value)
            & or_(Job.available_at.is_(None), Job.available_at <= now),
            (Job.status == JobStatus.LEASED.value) & (Job.lease_expires_at <= now),
        )

        query = (
            select(Job)
            .where(
                Job.kind == kind,
                available_condition,
                Job.attempts < Job.max_attempts,
            )
            .order_by(Job.created_at.asc())
            .limit(1)
        )

        # In PostgreSQL we use skip_locked=True. In SQLite, skip_locked is quietly ignored.
        try:
            query = query.with_for_update(skip_locked=True)
        except Exception:
            pass

        result = await self.session.execute(query)
        job = result.scalar_one_or_none()

        if job is None:
            return None

        job.status = JobStatus.LEASED.value
        job.worker_id = worker_id
        job.lease_expires_at = now + timedelta(seconds=lease_seconds)
        job.attempts += 1
        job.last_heartbeat_at = now

        await self.flush()
        return job

    async def heartbeat(
        self,
        job_id: UUID,
        worker_id: str,
        extend_seconds: int,
        now: datetime,
    ) -> bool:
        """Extend lease duration for an actively processed job."""
        job = await self.get_by_id(job_id)
        if job is None or job.status != JobStatus.LEASED.value or job.worker_id != worker_id:
            return False

        job.lease_expires_at = now + timedelta(seconds=extend_seconds)
        job.last_heartbeat_at = now
        await self.flush()
        return True

    async def complete(self, job_id: UUID, worker_id: str) -> bool:
        """Mark a leased job as successfully completed."""
        job = await self.get_by_id(job_id)
        if job is None or job.status != JobStatus.LEASED.value or job.worker_id != worker_id:
            return False

        job.status = JobStatus.COMPLETED.value
        job.lease_expires_at = None
        await self.flush()
        return True

    async def fail(self, job_id: UUID, worker_id: str) -> bool:
        """Mark a leased job as failed."""
        job = await self.get_by_id(job_id)
        if job is None or job.status != JobStatus.LEASED.value or job.worker_id != worker_id:
            return False

        if job.attempts >= job.max_attempts:
            job.status = JobStatus.DEAD.value
        else:
            job.status = JobStatus.FAILED.value
        job.lease_expires_at = None
        await self.flush()
        return True

    async def retry_later(
        self, job_id: UUID, worker_id: str, now: datetime, delay_seconds: float, error: str
    ) -> bool:
        """Release a leased job for another attempt after a backoff, or mark it dead."""
        job = await self.get_by_id(job_id)
        if job is None or job.status != JobStatus.LEASED.value or job.worker_id != worker_id:
            return False
        job.last_error = error[:1000]
        job.lease_expires_at = None
        job.worker_id = None
        if job.attempts >= job.max_attempts:
            job.status = JobStatus.DEAD.value
        else:
            job.status = JobStatus.PENDING.value
            job.available_at = now + timedelta(seconds=delay_seconds)
        await self.flush()
        return True

    async def reap_expired(self, now: datetime) -> list[Job]:
        """Reap jobs whose leases have expired (SYSTEM_DESIGN.md §2)."""
        result = await self.session.execute(
            select(Job).where(
                Job.status == JobStatus.LEASED.value,
                Job.lease_expires_at <= now,
            )
        )
        expired_jobs = list(result.scalars().all())

        for job in expired_jobs:
            if job.attempts >= job.max_attempts:
                job.status = JobStatus.DEAD.value
            else:
                job.status = JobStatus.PENDING.value
                job.worker_id = None
                job.lease_expires_at = None

        if expired_jobs:
            await self.flush()

        return expired_jobs
