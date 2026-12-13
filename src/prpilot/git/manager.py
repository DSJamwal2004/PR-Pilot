"""Hardened Git operations manager for host-side clone and checkout."""

import asyncio
import base64
import os
import shutil
import stat
from pathlib import Path

import structlog

from prpilot.core.errors import (
    GitCheckoutError,
    GitCloneError,
    GitError,
    GitTimeoutError,
    RepositoryTooLargeError,
)

logger = structlog.get_logger(__name__)


def _handle_remove_readonly(func: object, path: str, exc_info: object) -> None:
    """Error handler for shutil.rmtree on Windows when encountering read-only files."""
    try:
        os.chmod(path, stat.S_IWRITE)
        os.unlink(path)
    except Exception:
        pass


# Maximum allowable repository size on host (500 MB per SYSTEM_DESIGN.md §9)
DEFAULT_MAX_REPO_SIZE_BYTES = 500 * 1024 * 1024

# Base hardened security flags required for EVERY git invocation
BASE_HARDENED_FLAGS = [
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "filter.lfs.smudge=",
    "-c",
    "filter.lfs.clean=",
    "-c",
    "filter.lfs.process=",
    "-c",
    "filter.lfs.required=false",
    "-c",
    "protocol.file.allow=never",
    "-c",
    "core.fsmonitor=false",
]


def _sanitize_git_args(args: list[str]) -> list[str]:
    """Redact sensitive authorization headers from arguments before logging."""
    sanitized: list[str] = []
    for arg in args:
        if "http.extraheader=Authorization:" in arg or "Authorization: Bearer" in arg:
            sanitized.append("-c http.extraheader=Authorization: [REDACTED]")
        else:
            sanitized.append(arg)
    return sanitized


def _get_dir_size_bytes(path: Path) -> int:
    """Calculate total size of directory in bytes."""
    total = 0
    if not path.exists():
        return 0
    for root, _, files in os.walk(path):
        for f in files:
            fp = os.path.join(root, f)
            try:
                total += os.path.getsize(fp)
            except OSError:
                pass
    return total


class GitManager:
    """Provides secure, host-side Git operations with defense-in-depth isolation."""

    def __init__(
        self,
        git_binary: str = "git",
        max_repo_size_bytes: int = DEFAULT_MAX_REPO_SIZE_BYTES,
        allow_file_protocol: bool = False,
    ) -> None:
        self.git_binary = git_binary
        self.max_repo_size_bytes = max_repo_size_bytes
        self.allow_file_protocol = allow_file_protocol

    def _get_hardened_flags(self) -> list[str]:
        file_allow = "always" if self.allow_file_protocol else "never"
        return [
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "filter.lfs.smudge=",
            "-c",
            "filter.lfs.clean=",
            "-c",
            "filter.lfs.process=",
            "-c",
            "filter.lfs.required=false",
            "-c",
            f"protocol.file.allow={file_allow}",
            "-c",
            "core.fsmonitor=false",
        ]

    async def _run_git(
        self,
        args: list[str],
        cwd: Path | None = None,
        timeout: float = 60.0,
        env: dict[str, str] | None = None,
    ) -> tuple[str, str]:
        """Execute git command with security flags, timeout, and cancellation handling."""
        full_args = [self.git_binary, *self._get_hardened_flags(), *args]
        sanitized_args = _sanitize_git_args(full_args)

        logger.debug(
            "git.exec.start",
            cmd=" ".join(sanitized_args),
            cwd=str(cwd) if cwd else None,
        )

        process: asyncio.subprocess.Process | None = None
        try:
            process = await asyncio.create_subprocess_exec(
                *full_args,
                cwd=str(cwd) if cwd else None,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
            )

            stdout_bytes, stderr_bytes = await asyncio.wait_for(
                process.communicate(),
                timeout=timeout,
            )

            stdout = stdout_bytes.decode("utf-8", errors="replace").strip()
            stderr = stderr_bytes.decode("utf-8", errors="replace").strip()

            if process.returncode != 0:
                sanitized_stderr = stderr
                # Redact potential token in stderr
                if "Bearer" in sanitized_stderr or "basic " in sanitized_stderr.lower():
                    sanitized_stderr = "[REDACTED AUTH ERROR]"

                logger.error(
                    "git.exec.failed",
                    returncode=process.returncode,
                    stderr=sanitized_stderr,
                )
                raise GitError(
                    f"Git command failed with exit code {process.returncode}: {sanitized_stderr}",
                    {"returncode": process.returncode, "cmd": sanitized_args},
                )

            return stdout, stderr

        except TimeoutError as exc:
            if process:
                try:
                    process.kill()
                    await process.wait()
                except Exception:
                    pass
            logger.error("git.exec.timeout", timeout=timeout, cmd=sanitized_args)
            raise GitTimeoutError(
                f"Git command timed out after {timeout} seconds.",
                {"timeout": timeout, "cmd": sanitized_args},
            ) from exc

        except asyncio.CancelledError:
            if process:
                try:
                    process.kill()
                    await process.wait()
                except Exception:
                    pass
            raise

    async def clone(
        self,
        clone_url: str,
        target_dir: Path,
        token: str | None = None,
        branch: str | None = None,
        base_sha: str | None = None,
        depth: int = 50,
        timeout: float = 120.0,
    ) -> None:
        """Securely clone a repository into target_dir."""
        logger.info(
            "git.clone.started",
            clone_url=clone_url,
            target_dir=str(target_dir),
            branch=branch,
            base_sha=base_sha,
        )

        args = ["clone", "--no-recurse-submodules"]

        # Pass token securely as extraheader (never written to .git/config)
        if token:
            args.extend(["-c", f"http.extraheader=Authorization: Bearer {token}"])

        if depth > 0 and not base_sha:
            args.extend(["--depth", str(depth)])

        if branch:
            args.extend(["--branch", branch])

        args.extend([clone_url, str(target_dir)])

        try:
            await self._run_git(args, timeout=timeout)
        except GitTimeoutError:
            if target_dir.exists():
                shutil.rmtree(target_dir, onerror=_handle_remove_readonly)
            raise
        except GitError as exc:
            if target_dir.exists():
                shutil.rmtree(target_dir, onerror=_handle_remove_readonly)
            raise GitCloneError(
                f"Failed to clone repository from {clone_url}: {exc.message}",
                exc.details,
            ) from exc

        # If a specific base SHA is requested, checkout that SHA
        if base_sha:
            try:
                await self.checkout(target_dir, base_sha, timeout=30.0)
            except Exception as exc:
                if target_dir.exists():
                    shutil.rmtree(target_dir, onerror=_handle_remove_readonly)
                raise GitCheckoutError(
                    f"Failed to checkout base SHA {base_sha}: {exc}",
                    {"base_sha": base_sha},
                ) from exc

        # Check repository size against threshold
        size_bytes = _get_dir_size_bytes(target_dir)
        if size_bytes > self.max_repo_size_bytes:
            if target_dir.exists():
                shutil.rmtree(target_dir, onerror=_handle_remove_readonly)
            logger.error(
                "git.clone.too_large",
                size_bytes=size_bytes,
                max_bytes=self.max_repo_size_bytes,
            )
            raise RepositoryTooLargeError(
                f"Repository size ({size_bytes} bytes) exceeds maximum allowable size "
                f"({self.max_repo_size_bytes} bytes).",
                {"size_bytes": size_bytes, "max_bytes": self.max_repo_size_bytes},
            )

        logger.info(
            "git.clone.completed",
            target_dir=str(target_dir),
            size_bytes=size_bytes,
        )

    async def checkout(
        self,
        repo_dir: Path,
        ref_or_sha: str,
        timeout: float = 30.0,
    ) -> None:
        """Checkout a specific branch, tag, or commit SHA in repo_dir."""
        args = ["checkout", ref_or_sha]
        try:
            await self._run_git(args, cwd=repo_dir, timeout=timeout)
        except GitError as exc:
            raise GitCheckoutError(
                f"Failed to checkout ref '{ref_or_sha}': {exc.message}",
                exc.details,
            ) from exc

    async def get_head_sha(self, repo_dir: Path, timeout: float = 10.0) -> str:
        """Retrieve the current HEAD commit SHA."""
        stdout, _ = await self._run_git(["rev-parse", "HEAD"], cwd=repo_dir, timeout=timeout)
        return stdout.strip()

    async def create_branch(self, repo_dir: Path, branch_name: str, timeout: float = 30.0) -> None:
        """Create and checkout a new branch."""
        try:
            await self._run_git(["checkout", "-b", branch_name], cwd=repo_dir, timeout=timeout)
        except GitError as exc:
            raise GitCheckoutError(
                f"Failed to create branch '{branch_name}': {exc.message}",
                exc.details,
            ) from exc

    async def add_all(self, repo_dir: Path, timeout: float = 30.0) -> None:
        """Add all modifications to the staging area."""
        await self._run_git(["add", "-A"], cwd=repo_dir, timeout=timeout)

    async def commit(
        self,
        repo_dir: Path,
        message: str,
        author_name: str = "PR-Pilot",
        author_email: str = "pr-pilot@localhost",
        timeout: float = 30.0,
    ) -> None:
        """Commit staged changes."""
        env = {
            "GIT_AUTHOR_NAME": author_name,
            "GIT_AUTHOR_EMAIL": author_email,
            "GIT_COMMITTER_NAME": author_name,
            "GIT_COMMITTER_EMAIL": author_email,
        }
        await self._run_git(["commit", "-m", message], cwd=repo_dir, timeout=timeout, env=env)

    async def push(
        self,
        repo_dir: Path,
        remote: str,
        branch: str,
        token: str,
        timeout: float = 120.0,
    ) -> None:
        """Push branch to remote."""
        args = ["push", "-u", remote, branch]
        env: dict[str, str] | None = None
        if token:
            # GitHub's git-over-HTTPS expects Basic auth with the x-access-token user. The
            # header goes through GIT_CONFIG_* environment variables so the token never
            # appears in the process argument list (audit finding H-4).
            basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
            env = {
                **os.environ,
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_CONFIG_COUNT": "1",
                "GIT_CONFIG_KEY_0": "http.extraheader",
                "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}",
            }
        await self._run_git(args, cwd=repo_dir, timeout=timeout, env=env)
