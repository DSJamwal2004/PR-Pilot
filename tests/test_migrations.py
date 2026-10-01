"""Tests verifying Alembic migrations can be applied cleanly."""

from pathlib import Path

from alembic.config import Config
from sqlalchemy import inspect
from sqlalchemy.engine import Engine, create_engine

from alembic import command


def test_alembic_migration_upgrade_and_downgrade(tmp_path: Path) -> None:
    """Verify that Alembic migrations run upgrade to head and downgrade to base."""
    db_file = tmp_path / "migration_test.db"
    async_db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    sync_db_url = f"sqlite:///{db_file.as_posix()}"

    # Setup Alembic Config object
    alembic_cfg = Config("alembic.ini")
    alembic_cfg.set_main_option("sqlalchemy.url", async_db_url)

    # 1. Apply all migrations
    command.upgrade(alembic_cfg, "head")

    # Verify tables exist using synchronous SQLite engine inspection
    engine: Engine = create_engine(sync_db_url)
    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())

    assert "tasks" in table_names
    assert "agent_runs" in table_names
    assert "jobs" in table_names
    assert "repositories" in table_names
    assert "webhook_deliveries" in table_names
    assert "alembic_version" in table_names

    # Verify columns on tasks
    task_columns = {col["name"] for col in inspector.get_columns("tasks")}
    assert {
        "id",
        "repo_id",
        "issue_number",
        "title",
        "body",
        "content_hash",
        "created_at",
    }.issubset(task_columns)

    # Verify columns on repositories
    repo_columns = {col["name"] for col in inspector.get_columns("repositories")}
    assert {
        "id",
        "github_repo_id",
        "owner",
        "name",
        "full_name",
        "clone_url",
        "default_branch",
        "installation_id",
        "is_active",
    }.issubset(repo_columns)

    # 2. Downgrade back to base
    command.downgrade(alembic_cfg, "base")

    inspector_after_downgrade = inspect(engine)
    downgraded_tables = set(inspector_after_downgrade.get_table_names())
    assert "tasks" not in downgraded_tables
    assert "agent_runs" not in downgraded_tables
    assert "jobs" not in downgraded_tables
    assert "repositories" not in downgraded_tables
    assert "webhook_deliveries" not in downgraded_tables

    engine.dispose()
