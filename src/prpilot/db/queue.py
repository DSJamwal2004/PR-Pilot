"""Job queue service interface and PostgreSQL SKIP LOCKED implementation."""

from typing import Any, Protocol
from uuid import UUID

from prpilot.core.time import Clock, default_clock
from prpilot.db.models.job import Job, JobKind
from prpilot.db.repositories.job_repository import JobRepository


class JobQueue(Protocol):
    """Protocol for job queue operations (SYSTEM_DESIGN.md §1)."""

    async def enqueue(
        self,
        kind: str,
        run_id: UUID,
        dedupe_key: str,
        payload: dict[str, Any] | None = None,
    ) -> Job:
        """Enqueue a new job with idempotency deduplication."""
        ...

    async def lease(
        self,
        kind: str,
        worker_id: str,
        lease_seconds: int = 60,
    ) -> Job | None:
        """Lease the next available job for processing."""
        ...

    async def heartbeat(
        self,
        job_id: UUID,
        worker_id: str,
        extend_seconds: int = 60,
    ) -> bool:
        """Extend lease on an active job."""
        ...

    async def complete(self, job_id: UUID, worker_id: str) -> bool:
        """Mark a job as successfully finished."""
        ...

    async def fail(self, job_id: UUID, worker_id: str) -> bool:
        """Mark a job as failed."""
        ...

    async def reap(self) -> list[Job]:
        """Reap expired leases and return requeued/dead jobs."""
        ...


class PostgresJobQueue:
    """PostgreSQL-backed job queue leveraging FOR UPDATE SKIP LOCKED."""

    def __init__(
        self,
        repository: JobRepository,
        clock: Clock = default_clock,
    ) -> None:
        self.repository = repository
        self.clock = clock

    async def enqueue(
        self,
        kind: str,
        run_id: UUID,
        dedupe_key: str,
        payload: dict[str, Any] | None = None,
    ) -> Job:
        """Enqueue a job idempotently. If dedupe_key already exists, returns existing."""
        existing = await self.repository.get_by_dedupe_key(dedupe_key)
        if existing is not None:
            return existing

        job = Job(
            kind=kind,
            run_id=run_id,
            dedupe_key=dedupe_key,
            payload=payload or {},
        )
        return await self.repository.create(job)

    async def lease(
        self,
        kind: str = JobKind.RUN_AGENT.value,
        worker_id: str = "worker-1",
        lease_seconds: int = 60,
    ) -> Job | None:
        """Lease the next available job."""
        return await self.repository.lease_next(
            kind=kind,
            worker_id=worker_id,
            lease_seconds=lease_seconds,
            now=self.clock.now(),
        )

    async def heartbeat(
        self,
        job_id: UUID,
        worker_id: str,
        extend_seconds: int = 60,
    ) -> bool:
        """Heartbeat to extend the lease."""
        return await self.repository.heartbeat(
            job_id=job_id,
            worker_id=worker_id,
            extend_seconds=extend_seconds,
            now=self.clock.now(),
        )

    async def complete(self, job_id: UUID, worker_id: str) -> bool:
        """Complete the job."""
        return await self.repository.complete(job_id=job_id, worker_id=worker_id)

    async def fail(self, job_id: UUID, worker_id: str) -> bool:
        """Mark the job as failed."""
        return await self.repository.fail(job_id=job_id, worker_id=worker_id)

    async def reap(self) -> list[Job]:
        """Reap expired leases."""
        return await self.repository.reap_expired(now=self.clock.now())
