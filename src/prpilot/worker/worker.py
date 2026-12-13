"""Orchestration Worker for processing jobs from the queue."""

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import structlog

import prpilot.core.errors
from prpilot.core.time import Clock, default_clock
from prpilot.db.models.agent_run import RunStatus
from prpilot.db.models.job import Job, JobKind
from prpilot.db.queue import JobQueue
from prpilot.db.repositories.agent_run_repository import AgentRunRepository

logger = structlog.get_logger(__name__)


class WorkerError(Exception):
    """Base class for worker errors."""

    pass


class NonRetryableError(WorkerError):
    """An error that should not be retried."""

    pass


class RetryableError(WorkerError):
    """An error that can be retried."""

    pass


class Worker:
    """Background worker for processing jobs and orchestrating agent runs."""

    def __init__(
        self,
        job_queue: JobQueue,
        agent_run_repo: AgentRunRepository,
        graph_app: Any,  # Compiled LangGraph app
        worker_id: str | None = None,
        lease_seconds: int = 60,
        heartbeat_interval: int = 20,
        clock: Clock = default_clock,
        workspace_manager: Any | None = None,
        tool_gateway: Any | None = None,
        llm_gateway: Any | None = None,
        task_repo: Any | None = None,
        repo_repo: Any | None = None,
        git_manager: Any | None = None,
        github_client: Any | None = None,
        commit: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.job_queue = job_queue
        self.agent_run_repo = agent_run_repo
        self.graph_app = graph_app
        self.worker_id = worker_id or f"worker-{uuid.uuid4().hex[:8]}"
        self.lease_seconds = lease_seconds
        self.heartbeat_interval = heartbeat_interval
        self.clock = clock
        self.workspace_manager = workspace_manager
        self.tool_gateway = tool_gateway
        self.llm_gateway = llm_gateway
        self.task_repo = task_repo
        self.repo_repo = repo_repo
        self.git_manager = git_manager
        self.github_client = github_client
        # Persists queue/run state changes. Without it nothing a worker did was ever durable
        # (audit finding C-2); the entrypoint passes the session's commit.
        self._commit = commit

        self.is_running = False
        self._shutdown_event = asyncio.Event()
        self._current_task: asyncio.Task[Any] | None = None

    async def start(self) -> None:
        """Start the worker polling loop."""
        self.is_running = True
        logger.info("Worker started", worker_id=self.worker_id)

        while self.is_running and not self._shutdown_event.is_set():
            try:
                job = await self.job_queue.lease(
                    kind=JobKind.RUN_AGENT.value,
                    worker_id=self.worker_id,
                    lease_seconds=self.lease_seconds,
                )

                if job is None:
                    await self.commit()
                    await asyncio.sleep(1.0)
                    continue
                await self.commit()

                self._current_task = asyncio.create_task(self.process_job(job))
                try:
                    await self._current_task
                finally:
                    self._current_task = None
                    await self.commit()

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Error in worker loop", error=str(e), exc_info=True)
                await asyncio.sleep(1.0)

        logger.info("Worker stopped", worker_id=self.worker_id)

    async def commit(self) -> None:
        if self._commit is not None:
            await self._commit()

    async def stop(self) -> None:
        """Gracefully stop the worker."""
        self.is_running = False
        self._shutdown_event.set()
        if self._current_task and not self._current_task.done():
            self._current_task.cancel()
            try:
                await self._current_task
            except asyncio.CancelledError:
                pass

    async def _heartbeat_loop(self, job_id: uuid.UUID) -> None:
        """Run a heartbeat loop to keep the lease alive."""
        try:
            while True:
                await asyncio.sleep(self.heartbeat_interval)
                success = await self.job_queue.heartbeat(
                    job_id=job_id, worker_id=self.worker_id, extend_seconds=self.lease_seconds
                )
                if not success:
                    logger.warning("Heartbeat failed, lease may be lost", job_id=job_id)
                    # If we can't heartbeat, we should probably abort, but for now we just log
                    break
        except asyncio.CancelledError:
            pass

    async def process_job(self, job: Job) -> None:
        """Process a leased job."""
        import structlog.contextvars

        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            job_id=str(job.id),
            run_id=str(job.run_id),
            worker_id=self.worker_id,
        )

        logger.info("Claimed job")

        heartbeat_task = asyncio.create_task(self._heartbeat_loop(job.id))

        try:
            # 1. Load run
            run = await self.agent_run_repo.get_by_id(job.run_id) if job.run_id else None
            if not run:
                raise NonRetryableError(f"AgentRun {job.run_id} not found")

            if run.status in [
                RunStatus.CANCELLED.value,
                RunStatus.SUCCEEDED.value,
                RunStatus.FAILED.value,
            ]:
                logger.info(
                    "Run already terminal, marking job complete", run_id=run.id, status=run.status
                )
                await self.job_queue.complete(job.id, self.worker_id)
                return

            # Update run to running
            run.status = RunStatus.RUNNING.value
            if run.started_at is None:
                run.started_at = self.clock.now()
            await self.agent_run_repo.flush()

            # Load task details if task_repo available
            task = None
            installation_id = None
            if self.task_repo:
                try:
                    task = await self.task_repo.get_by_id(run.task_id)
                    if task and self.repo_repo:
                        repo_model = await self.repo_repo.get_by_full_name(task.repo_id)
                        if repo_model:
                            installation_id = repo_model.installation_id
                except Exception:
                    pass

            # 2. Invoke graph
            config = {
                "configurable": {
                    "thread_id": str(run.id),
                    "run_id": run.id,
                    "task_id": run.task_id,
                    "workspace_manager": self.workspace_manager,
                    "tool_gateway": self.tool_gateway,
                    "llm_gateway": self.llm_gateway,
                    "task_repo": self.task_repo,
                    "repo_repo": self.repo_repo,
                    "git_manager": self.git_manager,
                    "github_client": self.github_client,
                    "installation_id": installation_id,
                }
            }

            initial_state: dict[str, Any] = {
                "run_id": run.id,
                "task_id": run.task_id,
                "repo_id": task.repo_id if task else None,
                "base_sha": task.base_sha if task else None,
                "issue_ref": {
                    "title": task.title if task else "",
                    "body": task.body if task else "",
                    "issue_number": task.issue_number if task else None,
                }
                if task
                else None,
                "iteration": 0,
                "max_iterations": 3,
            }

            # Check if resuming from an interrupted state
            is_resume = False
            if hasattr(self.graph_app, "aget_state"):
                try:
                    graph_state = await self.graph_app.aget_state(config)
                    if graph_state and graph_state.tasks and graph_state.tasks[0].interrupts:
                        is_resume = True
                except Exception:
                    pass

            # 3. Execution
            try:
                if is_resume:
                    from langgraph.types import Command

                    resume_val = (job.payload or {}).get("resume", True)
                    final_state = await asyncio.wait_for(
                        self.graph_app.ainvoke(Command(resume=resume_val), config),
                        timeout=3600,
                    )
                else:
                    final_state = await asyncio.wait_for(
                        self.graph_app.ainvoke(initial_state, config),
                        timeout=3600,
                    )

                # Check for approval interrupt
                if final_state and (
                    final_state.get("pending_approval_id") or final_state.get("__interrupt__")
                ):
                    run.status = RunStatus.WAITING_APPROVAL.value
                    await self.agent_run_repo.flush()
                    await self.job_queue.complete(job.id, self.worker_id)
                    logger.info(
                        "Run paused waiting for approval",
                        run_id=run.id,
                        approval_id=final_state.get("pending_approval_id"),
                    )
                    return

                # Map terminal status based on graph execution outcome
                if final_state.get("understanding", {}).get("ambiguity") == "blocking":
                    run.status = RunStatus.ESCALATED.value
                    run.error_message = "Escalated: Blocking ambiguity in task description"
                elif final_state.get("repo_profile", {}).get("supported") is False:
                    run.status = RunStatus.CANCELLED.value
                    run.error_message = "Cancelled: Repository profile unsupported"
                elif final_state.get("iteration", 0) >= initial_state.get(
                    "max_iterations", 3
                ) and final_state.get("failure_summary"):
                    run.status = RunStatus.ESCALATED.value
                    run.error_message = (
                        "Escalated: Maximum iterations reached without resolving test failures"
                    )
                else:
                    run.status = RunStatus.SUCCEEDED.value

                run.finished_at = self.clock.now()
                await self.agent_run_repo.flush()

                # 4. Complete job
                await self.job_queue.complete(job.id, self.worker_id)
                logger.info(
                    "Job completed successfully",
                    job_id=job.id,
                    run_id=run.id,
                    final_status=run.status,
                )

            except TimeoutError:
                run.status = RunStatus.TIMED_OUT.value
                run.finished_at = self.clock.now()
                run.error_message = "Execution timed out"
                await self.agent_run_repo.flush()
                await self.job_queue.fail(job.id, self.worker_id)
                logger.error("Job execution timed out", job_id=job.id)

            except prpilot.core.errors.LLMError as e:
                run.status = RunStatus.FAILED.value
                run.finished_at = self.clock.now()
                run.error_message = f"LLM Error: {e}"
                await self.agent_run_repo.flush()
                await self.job_queue.fail(job.id, self.worker_id)
                logger.error("Job failed due to LLM error", job_id=job.id, error=str(e))

            except prpilot.core.errors.GitHubError as e:
                run.status = RunStatus.FAILED.value
                run.finished_at = self.clock.now()
                run.error_message = f"GitHub Error: {e}"
                await self.agent_run_repo.flush()
                await self.job_queue.fail(job.id, self.worker_id)
                logger.error("Job failed due to GitHub error", job_id=job.id, error=str(e))

            except asyncio.CancelledError:
                if self._shutdown_event.is_set():
                    logger.info("Job execution cancelled due to graceful shutdown", job_id=job.id)
                    # Let the lease expire so it can be re-processed by another worker
                    # Do not mark the run as CANCELLED since it was just interrupted
                else:
                    run.status = RunStatus.CANCELLED.value
                    run.finished_at = self.clock.now()
                    await self.agent_run_repo.flush()
                    await self.job_queue.fail(job.id, self.worker_id)
                raise

        except NonRetryableError as e:
            logger.error("Non-retryable error in job", job_id=job.id, error=str(e))
            # Force max attempts to mark dead
            job.attempts = job.max_attempts
            await self.job_queue.fail(job.id, self.worker_id)
        except Exception as e:
            logger.error("Retryable error in job", job_id=job.id, error=str(e), exc_info=True)
            await self.job_queue.fail(job.id, self.worker_id)
        finally:
            heartbeat_task.cancel()
            try:
                await heartbeat_task
            except asyncio.CancelledError:
                pass
