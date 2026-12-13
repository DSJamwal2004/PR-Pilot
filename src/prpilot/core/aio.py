"""Event-loop helpers."""

from __future__ import annotations

import asyncio
import selectors
import subprocess
import sys
from collections.abc import Coroutine
from typing import Any


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    """``asyncio.run`` that works with psycopg's async driver on Windows.

    psycopg cannot use the default ProactorEventLoop, so a selector loop is used there.
    """
    if sys.platform == "win32":
        return asyncio.run(
            coro, loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())
        )
    return asyncio.run(coro)


async def run_process(
    cmd: list[str],
    *,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
    timeout: float,
) -> tuple[int, bytes, bytes]:
    """Run a subprocess in a worker thread; returns (returncode, stdout, stderr).

    Thread-based so it works on every event loop, including the selector loop used on
    Windows (which has no asyncio subprocess support). Raises ``TimeoutError`` after
    ``timeout`` seconds; the child is killed by ``subprocess.run``.
    """
    try:
        done = await asyncio.to_thread(
            subprocess.run,
            cmd,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(f"{cmd[0]} timed out after {timeout}s") from exc
    return done.returncode, done.stdout, done.stderr
