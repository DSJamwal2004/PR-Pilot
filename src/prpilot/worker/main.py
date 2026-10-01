"""CLI Entrypoint for the PR-Pilot Orchestration Worker."""

import asyncio
import logging
import sys

from prpilot.agent.workflow import create_agent_workflow
from prpilot.core.config import get_settings
from prpilot.db.queue import PostgresJobQueue
from prpilot.db.repositories.agent_run_repository import AgentRunRepository
from prpilot.db.repositories.job_repository import JobRepository
from prpilot.db.repositories.repository_repository import RepositoryRepository
from prpilot.db.repositories.task_repository import TaskRepository
from prpilot.db.session import db_manager
from prpilot.git.manager import GitManager
from prpilot.git.workspace import WorkspaceManager
from prpilot.github.auth import GitHubAppAuth
from prpilot.github.client import GitHubClient
from prpilot.mcp.factory import create_default_tool_gateway
from prpilot.worker.worker import Worker

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


async def main() -> None:
    settings = get_settings()
    settings.validate_runtime()

    async with db_manager.session_factory() as session:
        job_repo = JobRepository(session)
        task_repo = TaskRepository(session)
        repo_repo = RepositoryRepository(session)
        agent_run_repo = AgentRunRepository(session)
        job_queue = PostgresJobQueue(job_repo)

    workspace_manager = WorkspaceManager(settings.workspaces_root)
    tool_gateway = create_default_tool_gateway()
    graph_app = create_agent_workflow().compile()

    git_manager = GitManager()
    github_auth = GitHubAppAuth(
        app_id=settings.github_app_id,
        private_key_path=settings.github_app_private_key_path,
    )
    github_client = GitHubClient(auth=github_auth)

    worker = Worker(
        job_queue=job_queue,
        agent_run_repo=agent_run_repo,
        graph_app=graph_app,
        workspace_manager=workspace_manager,
        tool_gateway=tool_gateway,
        task_repo=task_repo,
        repo_repo=repo_repo,
        git_manager=git_manager,
        github_client=github_client,
    )

    try:
        logger.info("Starting PR-Pilot Worker...")
        await worker.start()
    except asyncio.CancelledError:
        logger.info("Worker cancelled.")
    finally:
        logger.info("Shutting down worker...")
        await worker.stop()
        await db_manager.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Worker stopped by user.")
    except Exception as e:
        logger.error(f"Worker crashed: {e}")
        sys.exit(1)
