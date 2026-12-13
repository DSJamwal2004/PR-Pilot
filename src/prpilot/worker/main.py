"""Entrypoint for PR-Pilot background workers.

Runs the review worker always, and the legacy issue-to-PR agent worker only when
``PRPILOT_ENABLE_ISSUE_AGENT`` is set.
"""

from __future__ import annotations

import asyncio
import contextlib
import signal
import sys
import uuid
from typing import Any

import structlog

from prpilot.core.aio import run as run_async
from prpilot.core.config import Settings, get_settings
from prpilot.core.logging import configure_logging
from prpilot.db.session import db_manager
from prpilot.github.auth import GitHubAppAuth
from prpilot.github.client import GitHubClient
from prpilot.llm import create_provider
from prpilot.services.publish_service import auto_publish
from prpilot.services.review_service import ReviewExecutor
from prpilot.worker.review_worker import ReviewWorker

logger = structlog.get_logger(__name__)


def build_github_client(settings: Settings) -> GitHubClient | None:
    if not settings.github_app_configured:
        logger.warning("worker.github_not_configured")
        return None
    auth = GitHubAppAuth(settings=settings)
    return GitHubClient(
        auth=auth, base_url=settings.github_api_url, web_url=settings.github_web_url
    )


async def _legacy_agent_worker(settings: Settings, github_client: GitHubClient | None) -> Any:
    from prpilot.agent.workflow import create_agent_workflow
    from prpilot.db.queue import PostgresJobQueue
    from prpilot.db.repositories.agent_run_repository import AgentRunRepository
    from prpilot.db.repositories.job_repository import JobRepository
    from prpilot.db.repositories.repository_repository import RepositoryRepository
    from prpilot.db.repositories.task_repository import TaskRepository
    from prpilot.git.manager import GitManager
    from prpilot.git.workspace import WorkspaceManager
    from prpilot.mcp.factory import create_default_tool_gateway
    from prpilot.worker.worker import Worker

    session = db_manager.session_factory()
    return Worker(
        job_queue=PostgresJobQueue(JobRepository(session)),
        agent_run_repo=AgentRunRepository(session),
        graph_app=create_agent_workflow().compile(),
        workspace_manager=WorkspaceManager(settings.workspaces_root),
        tool_gateway=create_default_tool_gateway(),
        task_repo=TaskRepository(session),
        repo_repo=RepositoryRepository(session),
        git_manager=GitManager(),
        github_client=github_client,
        commit=session.commit,
    )


async def main() -> None:
    settings = get_settings()
    configure_logging(settings)
    settings.validate_runtime()

    github_client = build_github_client(settings)

    async def after_review(review_id: uuid.UUID) -> None:
        result = await auto_publish(db_manager.session_factory, settings, github_client, review_id)
        logger.info("worker.after_review", review_id=str(review_id), publish=result)

    executor = ReviewExecutor(
        session_factory=db_manager.session_factory,
        settings=settings,
        provider_factory=lambda: create_provider(settings),
        github_client=github_client,
        after_review=after_review,
    )
    review_worker = ReviewWorker(db_manager.session_factory, executor, settings)
    tasks = [asyncio.create_task(review_worker.run_forever(), name="review-worker")]

    legacy = None
    if settings.enable_issue_agent:
        legacy = await _legacy_agent_worker(settings, github_client)
        tasks.append(asyncio.create_task(legacy.start(), name="agent-worker"))

    loop = asyncio.get_running_loop()

    def _shutdown() -> None:
        review_worker.stop()
        if legacy is not None:
            loop.create_task(legacy.stop())

    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):  # Windows has no add_signal_handler
            loop.add_signal_handler(sig, _shutdown)

    try:
        await asyncio.gather(*tasks)
    finally:
        await db_manager.close()


def run() -> None:
    try:
        run_async(main())
    except KeyboardInterrupt:
        pass
    except Exception as exc:  # pragma: no cover - top-level crash reporting
        logger.error("worker.crashed", error=str(exc))
        sys.exit(1)


if __name__ == "__main__":
    run()
