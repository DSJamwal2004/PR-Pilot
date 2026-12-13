"""Import repositories from GitHub App installations."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.db.repositories.repository_repository import RepositoryRepository
from prpilot.github.client import GitHubClient


async def import_installation_repositories(
    session: AsyncSession, client: GitHubClient, installation_id: int
) -> int:
    """Upsert every repository an installation grants; returns how many."""
    repos = RepositoryRepository(session)
    count = 0
    for gh in await client.list_installation_repositories(installation_id):
        existing = await repos.get_by_github_id(int(gh["id"]))
        await repos.upsert(
            github_repo_id=int(gh["id"]),
            owner=str(gh["owner"]["login"]),
            name=str(gh["name"]),
            full_name=str(gh["full_name"]),
            clone_url=str(gh.get("clone_url") or ""),
            default_branch=str(
                gh.get("default_branch") or (existing.default_branch if existing else "main")
            ),
            installation_id=installation_id,
            is_active=True,
        )
        count += 1
    return count


async def import_all_installations(session: AsyncSession, client: GitHubClient) -> int:
    """Import the repositories of every installation of the App; returns how many."""
    count = 0
    for installation in await client.list_app_installations():
        count += await import_installation_repositories(session, client, int(installation["id"]))
    return count
