"""FastAPI dependency injection providers."""

from __future__ import annotations

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.core.config import Settings, get_settings
from prpilot.core.errors import ConfigurationError
from prpilot.db.session import get_db_session
from prpilot.git.manager import GitManager
from prpilot.git.workspace import WorkspaceManager
from prpilot.github.auth import GitHubAppAuth
from prpilot.github.client import GitHubClient
from prpilot.services.github_service import GitHubService
from prpilot.services.publish_service import PublishService
from prpilot.services.review_service import ReviewService
from prpilot.services.task_service import TaskService

# One client per process so installation tokens (valid ~1h) are cached across requests.
_github_client: GitHubClient | None = None


async def get_task_service(
    session: AsyncSession = Depends(get_db_session),
) -> TaskService:
    """Dependency injecting TaskService backed by active db session."""
    return TaskService(session=session)


def get_optional_github_client(
    settings: Settings = Depends(get_settings),
) -> GitHubClient | None:
    """The shared GitHub App client, or None when the app is not configured."""
    global _github_client
    if _github_client is None:
        auth = GitHubAppAuth(settings=settings) if settings.github_app_configured else None
        _github_client = GitHubClient(
            auth=auth, base_url=settings.github_api_url, web_url=settings.github_web_url
        )
    if _github_client.auth is None:
        return None
    return _github_client


def get_oauth_client(settings: Settings = Depends(get_settings)) -> GitHubClient:
    """Client for user-token calls (OAuth); needs no App credentials."""
    return GitHubClient(
        auth=None, base_url=settings.github_api_url, web_url=settings.github_web_url
    )


def get_github_client(
    client: GitHubClient | None = Depends(get_optional_github_client),
) -> GitHubClient:
    if client is None:
        raise ConfigurationError("The GitHub App is not configured on this server.")
    return client


def get_git_manager() -> GitManager:
    """Dependency injecting GitManager."""
    return GitManager()


def get_workspace_manager(
    settings: Settings = Depends(get_settings),
) -> WorkspaceManager:
    """Dependency injecting WorkspaceManager."""
    return WorkspaceManager(workspaces_root=settings.workspaces_root)


async def get_github_service(
    session: AsyncSession = Depends(get_db_session),
    client: GitHubClient | None = Depends(get_optional_github_client),
    git_manager: GitManager = Depends(get_git_manager),
    workspace_manager: WorkspaceManager = Depends(get_workspace_manager),
    settings: Settings = Depends(get_settings),
) -> GitHubService:
    """Dependency injecting GitHubService backed by active db session."""
    return GitHubService(
        session=session,
        github_client=client,
        git_manager=git_manager,
        workspace_manager=workspace_manager,
        settings=settings,
    )


async def get_review_service(
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ReviewService:
    return ReviewService(session, settings)


async def get_publish_service(
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    client: GitHubClient | None = Depends(get_optional_github_client),
) -> PublishService:
    return PublishService(session, settings, client)
