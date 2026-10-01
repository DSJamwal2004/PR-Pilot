"""PR-Pilot database package."""

from prpilot.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from prpilot.db.models import (
    ACTIVE_RUN_STATUSES,
    TERMINAL_RUN_STATUSES,
    AgentRun,
    AgentState,
    Job,
    JobKind,
    JobStatus,
    RunStatus,
    Task,
)
from prpilot.db.queue import JobQueue, PostgresJobQueue
from prpilot.db.repositories import (
    AgentRunRepository,
    BaseRepository,
    JobRepository,
    TaskRepository,
)
from prpilot.db.session import (
    DatabaseManager,
    create_async_db_engine,
    create_session_factory,
    db_manager,
    get_db_session,
)

__all__ = [
    "ACTIVE_RUN_STATUSES",
    "TERMINAL_RUN_STATUSES",
    "AgentRun",
    "AgentRunRepository",
    "AgentState",
    "Base",
    "BaseRepository",
    "DatabaseManager",
    "Job",
    "JobKind",
    "JobQueue",
    "JobRepository",
    "JobStatus",
    "PostgresJobQueue",
    "RunStatus",
    "Task",
    "TaskRepository",
    "TimestampMixin",
    "UUIDPrimaryKeyMixin",
    "create_async_db_engine",
    "create_session_factory",
    "db_manager",
    "get_db_session",
]
