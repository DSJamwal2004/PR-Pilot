"""Tests for database engine creation, session factory, and DatabaseManager."""

from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.core.config import Settings
from prpilot.db.session import (
    DatabaseManager,
    create_async_db_engine,
    create_session_factory,
    get_db_session,
)


@pytest.mark.asyncio
async def test_create_async_db_engine_sqlite_in_memory() -> None:
    """Verify engine creation for SQLite in-memory."""
    engine = create_async_db_engine("sqlite+aiosqlite:///:memory:")
    assert engine is not None
    await engine.dispose()


@pytest.mark.asyncio
async def test_create_async_db_engine_sqlite_file(tmp_path: Path) -> None:
    """Verify engine creation for SQLite file-based."""
    db_file = tmp_path / "test_file.db"
    engine = create_async_db_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}")
    assert engine is not None
    await engine.dispose()


def test_create_async_db_engine_postgres_config() -> None:
    """Verify configuration parameters for PostgreSQL engine."""
    custom_settings = Settings(
        database_url="postgresql+psycopg://user:pass@localhost:5432/testdb",
        db_pool_size=5,
        db_max_overflow=10,
        db_pool_timeout=15,
    )
    engine = create_async_db_engine(settings=custom_settings)
    assert engine is not None
    assert engine.url.database == "testdb"
    factory = create_session_factory(engine)
    assert factory is not None


@pytest.mark.asyncio
async def test_database_manager_lifecycle() -> None:
    """Verify DatabaseManager engine caching and connection disposal."""
    manager = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    engine = manager.engine
    assert engine is not None
    assert manager.engine is engine  # cached

    factory = manager.session_factory
    assert factory is not None

    await manager.close()
    assert manager._engine is None


@pytest.mark.asyncio
async def test_get_db_session_yields_session() -> None:
    """Verify get_db_session yields an AsyncSession."""
    manager = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    # Temporarily point global manager engine
    from prpilot.db import session as session_module

    original_manager = session_module.db_manager
    session_module.db_manager = manager
    try:
        session_gen = get_db_session()
        session = await anext(session_gen)
        assert isinstance(session, AsyncSession)
        try:
            await anext(session_gen)
        except StopAsyncIteration:
            pass
    finally:
        session_module.db_manager = original_manager
        await manager.close()
