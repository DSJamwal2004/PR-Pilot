"""Read-only git plumbing used by review sources.

Never executes repository code. Credentials are passed through ``GIT_CONFIG_*`` environment
variables (not argv), so they don't appear in the process table.
"""

from __future__ import annotations

import base64
import os
import re
from pathlib import Path

from prpilot.core.aio import run_process
from prpilot.core.errors import GitError, GitTimeoutError

_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,64}$")
_SAFE_REF_RE = re.compile(r"^[A-Za-z0-9._/@{}^~-]+$")


def validate_ref(ref: str) -> str:
    """Reject refs that could be parsed as options or contain shell-ish characters."""
    if not ref or ref.startswith("-") or not _SAFE_REF_RE.match(ref) or ".." in ref:
        raise GitError(f"Invalid git ref: {ref!r}")
    return ref


def is_sha(value: str) -> bool:
    return bool(_SHA_RE.match(value))


def auth_env(token: str | None) -> dict[str, str]:
    """Environment that injects an Authorization header for github.com HTTPS fetches."""
    if not token:
        return {}
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "http.extraheader",
        "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}",
    }


class GitRepo:
    """Thin async wrapper around ``git`` for one repository directory."""

    def __init__(self, path: Path, timeout: float = 120.0) -> None:
        self.path = path
        self.timeout = timeout

    async def run(
        self,
        *args: str,
        env_extra: dict[str, str] | None = None,
        timeout: float | None = None,
        ok_codes: tuple[int, ...] = (0,),
    ) -> str:
        env = {
            **os.environ,
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ASKPASS": "",
            "LC_ALL": "C",
            # Never let repository-level config or hooks influence us.
            "GIT_CONFIG_NOSYSTEM": "1",
        }
        if env_extra:
            env.update(env_extra)
        cmd = [
            "git",
            "-c",
            "core.quotepath=off",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "diff.external=",
            "-c",
            "core.fsmonitor=false",
            *args,
        ]
        try:
            returncode, out, err = await run_process(
                cmd, cwd=str(self.path), env=env, timeout=timeout or self.timeout
            )
        except TimeoutError as exc:
            raise GitTimeoutError(f"git {args[0]} timed out") from exc
        if returncode not in ok_codes:
            message = err.decode("utf-8", errors="replace").strip()
            message = re.sub(r"(?i)authorization: basic \S+", "authorization: [redacted]", message)
            raise GitError(f"git {args[0]} failed: {message[:500]}", {"args": list(args[:3])})
        return out.decode("utf-8", errors="replace")

    async def show_file(self, rev: str, path: str, max_bytes: int) -> str | None:
        """Content of ``path`` at ``rev``; None if absent, binary or larger than max_bytes."""
        try:
            size_out = await self.run("cat-file", "-s", f"{rev}:{path}")
        except GitError:
            return None
        if int(size_out.strip() or 0) > max_bytes:
            return None
        raw = await self.run("cat-file", "blob", f"{rev}:{path}")
        if "\x00" in raw[:8000]:
            return None
        return raw

    async def blob_size(self, rev: str, path: str) -> int | None:
        try:
            return int((await self.run("cat-file", "-s", f"{rev}:{path}")).strip())
        except (GitError, ValueError):
            return None
