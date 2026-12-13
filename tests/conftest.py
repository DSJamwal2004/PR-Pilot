"""Shared test fixtures for PR-Pilot."""

from collections.abc import AsyncGenerator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from prpilot.api.dependencies import get_task_service
from prpilot.api.security import get_optional_principal
from prpilot.core.time import MockClock
from prpilot.db.base import Base
from prpilot.db.models.review import User
from prpilot.db.session import get_db_session
from prpilot.main import app
from prpilot.services.auth_service import Principal
from prpilot.services.task_service import TaskService


@pytest.fixture
def mock_clock() -> MockClock:
    """Return a mock clock set to 2026-01-01 12:00:00 UTC."""
    return MockClock()


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def mock_docker(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mock Docker daemon availability for all tests."""

    class MockDockerClient:
        def ping(self):
            return True

        @property
        def images(self):
            class MockImages:
                def get(self, name):
                    return True

            return MockImages()

    try:
        import docker

        monkeypatch.setattr(docker, "from_env", lambda: MockDockerClient())
    except ImportError:
        pass


@pytest.fixture
async def test_engine() -> AsyncGenerator[AsyncEngine, None]:
    """Create an isolated in-memory SQLite database engine for testing."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield engine

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)

    await engine.dispose()


@pytest.fixture
async def test_session(test_engine: AsyncEngine) -> AsyncGenerator[AsyncSession, None]:
    """Yield an isolated transactional database session."""
    session_factory = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
        autocommit=False,
    )

    async with session_factory() as session:
        yield session
        await session.rollback()


@pytest.fixture
async def client(test_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """HTTP client acting as an administrator (for the legacy agent API tests).

    Tests of authentication and authorisation use the ``api`` fixtures in
    tests/api/conftest.py, which do not bypass authentication.
    """

    async def override_get_db_session() -> AsyncGenerator[AsyncSession, None]:
        yield test_session

    async def override_get_task_service() -> TaskService:
        return TaskService(session=test_session)

    app.dependency_overrides[get_db_session] = override_get_db_session
    app.dependency_overrides[get_task_service] = override_get_task_service
    admin = Principal(user=User(login="test-admin", is_admin=True, is_active=True), via="token")
    app.dependency_overrides[get_optional_principal] = lambda: admin

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac

    app.dependency_overrides.clear()
