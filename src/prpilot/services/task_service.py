"""Task and Run lifecycle service enforcing transactional invariants."""

import hashlib
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.core.errors import (
    ConflictError,
    EntityNotFoundError,
    InvalidStateTransitionError,
)
from prpilot.core.ids import generate_uuid
from prpilot.db.models.agent_run import AgentRun, AgentState, RunStatus
from prpilot.db.models.job import Job, JobKind, JobStatus
from prpilot.db.models.task import Task
from prpilot.db.repositories.agent_run_repository import AgentRunRepository
from prpilot.db.repositories.job_repository import JobRepository
from prpilot.db.repositories.task_repository import TaskRepository
from prpilot.schemas.task import TaskCreate


def compute_content_hash(title: str, body: str) -> str:
    """Compute deterministic SHA-256 hash of task content for immutable snapshotting."""
    content = f"{title.strip()}\n{body.strip()}".encode()
    return hashlib.sha256(content).hexdigest()


class TaskService:
    """Service orchestrating task creation, runs, and job enqueueing."""

    def __init__(
        self,
        session: AsyncSession,
        task_repository: TaskRepository | None = None,
        run_repository: AgentRunRepository | None = None,
        job_repository: JobRepository | None = None,
    ) -> None:
        self.session = session
        self.tasks = task_repository or TaskRepository(session)
        self.runs = run_repository or AgentRunRepository(session)
        self.jobs = job_repository or JobRepository(session)

    async def create_task(
        self,
        cmd: TaskCreate,
    ) -> tuple[Task, AgentRun, Job]:
        """Create a Task, an initial AgentRun, and enqueue a Job transactionally.

        Guarantees idempotency when dedupe_key is provided (SYSTEM_DESIGN.md §2).
        """
        content_hash = compute_content_hash(cmd.title, cmd.body)
        dedupe_key = cmd.dedupe_key or f"task_create:{cmd.repo_id}:{content_hash}"

        # 1. Check idempotency if dedupe_key already exists
        existing_job = await self.jobs.get_by_dedupe_key(dedupe_key)
        if existing_job is not None and existing_job.run_id is not None:
            existing_run = await self.runs.get_by_id(existing_job.run_id)
            if existing_run is not None:
                existing_task = await self.tasks.get_by_id(existing_run.task_id)
                if existing_task is not None:
                    return existing_task, existing_run, existing_job

        # 2. Check if a task with the exact same content_hash exists for repo
        task: Task | None = None
        if cmd.issue_number is not None:
            task = await self.tasks.get_by_repo_and_issue(cmd.repo_id, cmd.issue_number)

        if task is None:
            task = Task(
                id=generate_uuid(),
                repo_id=cmd.repo_id,
                issue_number=cmd.issue_number,
                title=cmd.title,
                body=cmd.body,
                author=cmd.author,
                content_hash=content_hash,
                base_sha=cmd.base_sha,
            )
            await self.tasks.create(task)

        # 3. Verify no active run exists for this task
        active_run = await self.runs.get_active_run_for_task(task.id)
        if active_run is not None:
            raise ConflictError(
                f"Task '{task.id}' already has active run '{active_run.id}' "
                f"with status '{active_run.status}'."
            )

        # 4. Create initial AgentRun in 'queued' status
        run = AgentRun(
            id=generate_uuid(),
            task_id=task.id,
            status=RunStatus.QUEUED.value,
            current_state=AgentState.RECEIVED.value,
            cancel_requested=False,
        )
        await self.runs.create(run)

        # 5. Enqueue corresponding Job
        job = Job(
            id=generate_uuid(),
            kind=JobKind.RUN_AGENT.value,
            dedupe_key=dedupe_key,
            status=JobStatus.PENDING.value,
            run_id=run.id,
            payload={
                "task_id": str(task.id),
                "run_id": str(run.id),
                "repo_id": task.repo_id,
                "base_sha": task.base_sha,
            },
        )
        await self.jobs.create(job)

        await self.session.flush()
        return task, run, job

    async def get_task(self, task_id: UUID) -> Task:
        """Retrieve a task by ID or raise EntityNotFoundError."""
        task = await self.tasks.get_by_id(task_id)
        if task is None:
            raise EntityNotFoundError("Task", task_id)
        return task

    async def list_tasks(
        self,
        limit: int = 50,
        offset: int = 0,
        repo_id: str | None = None,
    ) -> list[Task]:
        """List tasks with pagination and optional repository filter."""
        return await self.tasks.list(limit=limit, offset=offset, repo_id=repo_id)

    async def create_run(
        self,
        task_id: UUID,
        dedupe_key: str | None = None,
    ) -> tuple[AgentRun, Job]:
        """Trigger a new execution run on an existing task."""
        task = await self.get_task(task_id)

        # 1. Enforce max 1 active run per task (INV-05 / SYSTEM_DESIGN.md §2)
        active_run = await self.runs.get_active_run_for_task(task.id)
        if active_run is not None:
            raise ConflictError(
                f"Task '{task.id}' already has active run '{active_run.id}' "
                f"with status '{active_run.status}'."
            )

        run_id = generate_uuid()
        resolved_dedupe_key = dedupe_key or f"manual_run:{run_id}"

        # 2. Check dedupe_key idempotency
        existing_job = await self.jobs.get_by_dedupe_key(resolved_dedupe_key)
        if existing_job is not None and existing_job.run_id is not None:
            existing_run = await self.runs.get_by_id(existing_job.run_id)
            if existing_run is not None:
                return existing_run, existing_job

        # 3. Create AgentRun
        run = AgentRun(
            id=run_id,
            task_id=task.id,
            status=RunStatus.QUEUED.value,
            current_state=AgentState.RECEIVED.value,
            cancel_requested=False,
        )
        await self.runs.create(run)

        # 4. Enqueue Job
        job = Job(
            id=generate_uuid(),
            kind=JobKind.RUN_AGENT.value,
            dedupe_key=resolved_dedupe_key,
            status=JobStatus.PENDING.value,
            run_id=run.id,
            payload={
                "task_id": str(task.id),
                "run_id": str(run.id),
                "repo_id": task.repo_id,
                "base_sha": task.base_sha,
            },
        )
        await self.jobs.create(job)

        await self.session.flush()
        return run, job

    async def get_run(self, run_id: UUID) -> AgentRun:
        """Retrieve an agent run by ID or raise EntityNotFoundError."""
        run = await self.runs.get_by_id(run_id)
        if run is None:
            raise EntityNotFoundError("AgentRun", run_id)
        return run

    async def list_runs_for_task(self, task_id: UUID) -> list[AgentRun]:
        """List all runs for a task or raise EntityNotFoundError if task missing."""
        await self.get_task(task_id)  # verify existence
        return await self.runs.list_by_task_id(task_id)

    async def cancel_run(
        self,
        run_id: UUID,
        reason: str | None = None,
    ) -> AgentRun:
        """Request cancellation of an active run (SYSTEM_DESIGN.md §2)."""
        run = await self.get_run(run_id)

        if run.is_terminal:
            raise InvalidStateTransitionError(
                f"Cannot cancel run '{run_id}' with terminal status '{run.status}'."
            )

        updated_run = await self.runs.request_cancel(run_id)
        if updated_run is None:
            raise EntityNotFoundError("AgentRun", run_id)

        if reason:
            updated_run.error_message = f"Cancelled by user: {reason}"

        await self.session.flush()
        return updated_run

    async def get_job(self, job_id: UUID) -> Job:
        """Retrieve a job by ID or raise EntityNotFoundError."""
        job = await self.jobs.get_by_id(job_id)
        if job is None:
            raise EntityNotFoundError("Job", job_id)
        return job
