"""Repository for Task entities."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.db.models.task import Task
from prpilot.db.repositories.base import BaseRepository


class TaskRepository(BaseRepository[Task]):
    """Data access repository for Tasks."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Task)

    async def get_by_content_hash(self, content_hash: str) -> Task | None:
        """Find an existing task by its immutable content hash."""
        result = await self.session.execute(select(Task).where(Task.content_hash == content_hash))
        return result.scalar_one_or_none()

    async def get_by_repo_and_issue(self, repo_id: str, issue_number: int) -> Task | None:
        """Find an existing task by repository identifier and issue number."""
        result = await self.session.execute(
            select(Task).where(
                Task.repo_id == repo_id,
                Task.issue_number == issue_number,
            )
        )
        return result.scalar_one_or_none()

    async def list(
        self,
        limit: int = 50,
        offset: int = 0,
        repo_id: str | None = None,
    ) -> list[Task]:
        """List tasks ordered by creation time descending."""
        query = select(Task)
        if repo_id:
            query = query.where(Task.repo_id == repo_id)
        query = query.order_by(Task.created_at.desc()).limit(limit).offset(offset)
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def create(self, task: Task) -> Task:
        """Persist a new task."""
        return await self.add(task)
