"""PostgreSQL integration fixtures.

These tests run only when ``PRPILOT_TEST_DATABASE_URL`` points at a *dedicated, disposable*
database (it is migrated and its tables are truncated), for example::

    PRPILOT_TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@127.0.0.1:55439/prpilot_test
"""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import AsyncGenerator

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from alembic import command

URL = os.environ.get("PRPILOT_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(not URL, reason="PRPILOT_TEST_DATABASE_URL not set")


@pytest.fixture(scope="session")
def event_loop_policy() -> asyncio.AbstractEventLoopPolicy:
    # psycopg's async driver cannot use the Windows Proactor loop.
    if sys.platform == "win32":
        return asyncio.WindowsSelectorEventLoopPolicy()  # type: ignore[attr-defined,no-any-return]
    return asyncio.DefaultEventLoopPolicy()


@pytest.fixture(scope="session")
def migrated() -> str:
    if not URL:
        pytest.skip("PRPILOT_TEST_DATABASE_URL not set")
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", URL)
    command.upgrade(cfg, "head")
    return URL


@pytest.fixture
async def pg_engine(migrated: str) -> AsyncGenerator[AsyncEngine, None]:
    engine = create_async_engine(migrated, pool_size=10)
    async with engine.begin() as conn:
        tables = (
            await conn.execute(
                text(
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                    "AND tablename <> 'alembic_version'"
                )
            )
        ).scalars()
        names = ", ".join(f'"{t}"' for t in tables)
        if names:
            await conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    yield engine
    await engine.dispose()


@pytest.fixture
def pg_factory(pg_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(pg_engine, expire_on_commit=False)
