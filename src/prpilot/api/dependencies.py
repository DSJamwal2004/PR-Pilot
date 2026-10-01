"""FastAPI dependency injection providers."""

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.core.config import Settings, get_settings
from prpilot.db.session import get_db_session
from prpilot.git.manager import GitManager
from prpilot.git.workspace import WorkspaceManager
from prpilot.github.auth import GitHubAppAuth
from prpilot.github.client import GitHubClient
from prpilot.services.github_service import GitHubService
from prpilot.services.task_service import TaskService


async def get_task_service(
    session: AsyncSession = Depends(get_db_session),
) -> TaskService:
    """Dependency injecting TaskService backed by active db session."""
    return TaskService(session=session)


def get_github_app_auth(
    settings: Settings = Depends(get_settings),
) -> GitHubAppAuth:
    """Dependency injecting GitHubAppAuth."""
    return GitHubAppAuth(settings=settings)


def get_github_client(
    auth: GitHubAppAuth = Depends(get_github_app_auth),
) -> GitHubClient:
    """Dependency injecting GitHubClient."""
    return GitHubClient(auth=auth)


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
    client: GitHubClient = Depends(get_github_client),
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
