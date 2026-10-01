"""Base generic repository for database operations."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.db.base import Base


class BaseRepository[ModelT: Base]:
    """Generic base repository providing standard CRUD operations."""

    def __init__(self, session: AsyncSession, model_cls: type[ModelT]) -> None:
        self.session = session
        self.model_cls = model_cls

    async def get_by_id(self, entity_id: UUID) -> ModelT | None:
        """Fetch an entity by its UUID primary key."""
        result = await self.session.execute(
            select(self.model_cls).where(self.model_cls.id == entity_id)  # type: ignore[attr-defined]
        )
        return result.scalar_one_or_none()

    async def add(self, entity: ModelT) -> ModelT:
        """Add an entity to the session."""
        self.session.add(entity)
        await self.session.flush()
        return entity

    async def delete(self, entity: ModelT) -> None:
        """Delete an entity from the session."""
        await self.session.delete(entity)
        await self.session.flush()

    async def flush(self) -> None:
        """Flush the current session state."""
        await self.session.flush()
