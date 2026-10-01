"""Repository for AgentRun entities."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.db.models.agent_run import ACTIVE_RUN_STATUSES, AgentRun, RunStatus
from prpilot.db.repositories.base import BaseRepository


class AgentRunRepository(BaseRepository[AgentRun]):
    """Data access repository for AgentRuns."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, AgentRun)

    async def get_active_run_for_task(self, task_id: UUID) -> AgentRun | None:
        """Find any currently active run for the given task."""
        result = await self.session.execute(
            select(AgentRun).where(
                AgentRun.task_id == task_id,
                AgentRun.status.in_(ACTIVE_RUN_STATUSES),
            )
        )
        return result.scalar_one_or_none()

    async def list_by_task_id(self, task_id: UUID) -> list[AgentRun]:
        """List all runs for a specific task ordered by creation time descending."""
        result = await self.session.execute(
            select(AgentRun).where(AgentRun.task_id == task_id).order_by(AgentRun.created_at.desc())
        )
        return list(result.scalars().all())

    async def create(self, run: AgentRun) -> AgentRun:
        """Persist a new agent run."""
        return await self.add(run)

    async def update_status(
        self,
        run_id: UUID,
        status: str,
        current_state: str | None = None,
        error_message: str | None = None,
        started_at: datetime | None = None,
        finished_at: datetime | None = None,
    ) -> AgentRun | None:
        """Update run status, state and timestamps."""
        run = await self.get_by_id(run_id)
        if run is None:
            return None

        run.status = status
        if current_state is not None:
            run.current_state = current_state
        if error_message is not None:
            run.error_message = error_message
        if started_at is not None:
            run.started_at = started_at
        if finished_at is not None:
            run.finished_at = finished_at

        await self.flush()
        return run

    async def request_cancel(self, run_id: UUID) -> AgentRun | None:
        """Flag cancellation on an active agent run (SYSTEM_DESIGN.md §2)."""
        run = await self.get_by_id(run_id)
        if run is None:
            return None

        run.cancel_requested = True
        run.status = RunStatus.CANCELLING.value
        await self.flush()
        return run
