"""Run the real app in a thread and drive its UI in a real browser.

The app uses a throwaway SQLite file and the in-process GitHub fake from the API tests, so
nothing leaves the machine. An installed browser is used (Chrome or Edge); nothing is
downloaded. Without one the tests skip, unless ``PRPILOT_REQUIRE_BROWSER`` is set (CI).
"""

from __future__ import annotations

import asyncio
import os
import socket
import threading
import time
from collections.abc import AsyncGenerator, Coroutine, Generator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from api.conftest import FakeGitHub, _StaticAuth, api_settings, fake_github
from playwright.sync_api import Browser, Error, Page, sync_playwright
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from prpilot.api.dependencies import get_oauth_client, get_optional_github_client
from prpilot.core.config import Settings, get_settings
from prpilot.db.base import Base
from prpilot.db.session import create_async_db_engine, create_session_factory, get_db_session
from prpilot.github.client import GitHubClient
from prpilot.main import app

__all__ = ["api_settings", "fake_github"]  # fixtures shared with the API tests


def in_new_loop[T](coro: Coroutine[Any, Any, T]) -> T:
    """Run a coroutine off the main thread, where Playwright keeps a loop running."""
    box: list[T] = []
    errors: list[BaseException] = []

    def target() -> None:
        try:
            box.append(asyncio.run(coro))
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=target)
    thread.start()
    thread.join()
    if errors:
        raise errors[0]
    return box[0]


@dataclass
class LiveApp:
    url: str
    factory: async_sessionmaker[AsyncSession]
    settings: Settings
    github: FakeGitHub

    def db(self, work: Any) -> Any:
        """Run ``work(session)`` against the app's database."""

        async def run() -> Any:
            async with self.factory() as session:
                result = await work(session)
                await session.commit()
                return result

        return in_new_loop(run())


@dataclass
class UI:
    """A signed-out page plus everything the browser complained about."""

    page: Page
    app: LiveApp
    problems: list[str] = field(default_factory=list)

    def goto(self, fragment: str) -> None:
        self.page.goto(f"{self.app.url}/app/{fragment}")

    def sign_in(self, headers: dict[str, str]) -> None:
        self.goto("#/login")
        self.page.get_by_label("API token").last.fill(headers["Authorization"].split()[1])
        self.page.get_by_role("button", name="Sign in with token").click()
        self.page.locator("body:not(.signed-out) #user .who").wait_for(state="attached")


@pytest.fixture
def live_app(
    tmp_path: Path, api_settings: Settings, fake_github: FakeGitHub
) -> Generator[LiveApp, None, None]:
    engine = create_async_db_engine(f"sqlite+aiosqlite:///{(tmp_path / 'ui.db').as_posix()}")
    factory = create_session_factory(engine)

    async def create() -> None:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    in_new_loop(create())

    async def override_db() -> AsyncGenerator[AsyncSession, None]:
        async with factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    client = GitHubClient(
        auth=_StaticAuth(),  # type: ignore[arg-type]
        transport=httpx.MockTransport(fake_github),
        retry_base_delay=0,
    )
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_settings] = lambda: api_settings
    app.dependency_overrides[get_optional_github_client] = lambda: client
    app.dependency_overrides[get_oauth_client] = lambda: client

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started:
        if time.monotonic() > deadline or not thread.is_alive():
            raise RuntimeError("the test server did not start")
        time.sleep(0.02)
    try:
        port = sock.getsockname()[1]
        yield LiveApp(f"http://127.0.0.1:{port}", factory, api_settings, fake_github)
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        app.dependency_overrides.clear()


@pytest.fixture(scope="module")
def browser() -> Generator[Browser, None, None]:
    with sync_playwright() as playwright:
        for channel in ("chrome", "msedge"):
            try:
                instance = playwright.chromium.launch(channel=channel)
            except Error:
                continue
            yield instance
            instance.close()
            return
    if os.environ.get("PRPILOT_REQUIRE_BROWSER"):
        pytest.fail("PRPILOT_REQUIRE_BROWSER is set, but neither Chrome nor Edge could start.")
    pytest.skip("no Chrome or Edge installed")


@pytest.fixture
def ui(live_app: LiveApp, browser: Browser) -> Generator[UI, None, None]:
    """Fails the test if the page logged errors (script errors and CSP violations included)."""
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = context.new_page()
    page.set_default_timeout(8000)
    ui = UI(page, live_app)

    def on_console(message: Any) -> None:
        # The browser logs every 4xx fetch; tests that expect one assert on the page instead.
        if message.type == "error" and "Failed to load resource" not in message.text:
            ui.problems.append(message.text)

    page.on("console", on_console)
    page.on("pageerror", lambda exc: ui.problems.append(str(exc)))
    yield ui
    context.close()
    assert ui.problems == []
