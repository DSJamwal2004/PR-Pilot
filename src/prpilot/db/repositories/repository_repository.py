"""Repository for Repository entities."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.db.models.repository import Repository
from prpilot.db.repositories.base import BaseRepository


class RepositoryRepository(BaseRepository[Repository]):
    """Data access repository for GitHub Repositories."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Repository)

    async def get_by_github_id(self, github_repo_id: int) -> Repository | None:
        """Find repository by its GitHub numerical ID."""
        result = await self.session.execute(
            select(Repository).where(Repository.github_repo_id == github_repo_id)
        )
        return result.scalar_one_or_none()

    async def get_by_full_name(self, full_name: str) -> Repository | None:
        """Find repository by its full name (e.g. 'owner/repo')."""
        result = await self.session.execute(
            select(Repository).where(Repository.full_name == full_name)
        )
        return result.scalar_one_or_none()

    async def list_by_installation(self, installation_id: int) -> list[Repository]:
        """List all active repositories for a GitHub App installation."""
        result = await self.session.execute(
            select(Repository)
            .where(
                Repository.installation_id == installation_id,
                Repository.is_active.is_(True),
            )
            .order_by(Repository.full_name.asc())
        )
        return list(result.scalars().all())

    async def upsert(
        self,
        github_repo_id: int,
        owner: str,
        name: str,
        full_name: str,
        clone_url: str,
        default_branch: str,
        installation_id: int,
        is_active: bool = True,
    ) -> Repository:
        """Create or update repository metadata."""
        existing = await self.get_by_github_id(github_repo_id)
        if existing:
            existing.owner = owner
            existing.name = name
            existing.full_name = full_name
            existing.clone_url = clone_url
            existing.default_branch = default_branch
            existing.installation_id = installation_id
            existing.is_active = is_active
            await self.session.flush()
            return existing

        repo = Repository(
            github_repo_id=github_repo_id,
            owner=owner,
            name=name,
            full_name=full_name,
            clone_url=clone_url,
            default_branch=default_branch,
            installation_id=installation_id,
            is_active=is_active,
        )
        return await self.add(repo)
