"""Workspace management for isolated host repository checkouts and sandbox views."""

import os
import shutil
import stat
from pathlib import Path
from uuid import UUID

import structlog

from prpilot.core.config import get_settings
from prpilot.core.errors import WorkspaceError

logger = structlog.get_logger(__name__)


def _handle_remove_readonly(func: object, path: str, exc_info: object) -> None:
    """Error handler for shutil.rmtree on Windows when encountering read-only files."""
    try:
        os.chmod(path, stat.S_IWRITE)
        os.unlink(path)
    except Exception:
        pass


class WorkspaceManager:
    """Manages the per-run isolated filesystem workspace lifecycle.

    Directory structure:
    $WORKSPACES_ROOT/{run_id}/
      repo/            # host-only checkout with .git
      sandbox_view/    # clean copy of repo/ without .git
      out/             # sandbox output directory (mounted into sandbox)
    """

    def __init__(self, workspaces_root: Path | None = None) -> None:
        self.workspaces_root = (workspaces_root or get_settings().workspaces_root).resolve()

    def get_workspace_path(self, run_id: UUID) -> Path:
        """Return the root path for a run workspace."""
        return self.workspaces_root / str(run_id)

    def get_repo_path(self, run_id: UUID) -> Path:
        """Return the path for the host-side git repository checkout."""
        return self.get_workspace_path(run_id) / "repo"

    def get_sandbox_view_path(self, run_id: UUID) -> Path:
        """Return the path for the sanitized sandbox workspace copy."""
        return self.get_workspace_path(run_id) / "sandbox_view"

    def get_out_path(self, run_id: UUID) -> Path:
        """Return the path for sandbox output artifacts."""
        return self.get_workspace_path(run_id) / "out"

    def create_workspace(self, run_id: UUID) -> Path:
        """Create the isolated directory structure for a specific run.

        Sets restrictive permissions (0700) where supported.
        """
        workspace_path = self.get_workspace_path(run_id)
        repo_path = self.get_repo_path(run_id)
        sandbox_view_path = self.get_sandbox_view_path(run_id)
        out_path = self.get_out_path(run_id)

        try:
            workspace_path.mkdir(parents=True, exist_ok=True)
            if hasattr(os, "chmod") and os.name != "nt":
                workspace_path.chmod(0o700)

            repo_path.mkdir(parents=True, exist_ok=True)
            sandbox_view_path.mkdir(parents=True, exist_ok=True)
            out_path.mkdir(parents=True, exist_ok=True)

            logger.info("workspace.created", run_id=str(run_id), path=str(workspace_path))
            return workspace_path
        except Exception as exc:
            raise WorkspaceError(
                f"Failed to create workspace for run {run_id}: {exc}",
                {"run_id": str(run_id), "path": str(workspace_path)},
            ) from exc

    def sync_sandbox_view(self, run_id: UUID) -> Path:
        """Synchronize the sandbox_view directory from repo/ excluding .git.

        This provides a fresh, disposable copy of the workspace without
        any git metadata or hooks.
        """
        repo_path = self.get_repo_path(run_id)
        sandbox_view_path = self.get_sandbox_view_path(run_id)

        if not repo_path.exists():
            raise WorkspaceError(
                f"Cannot sync sandbox_view; repo directory does not exist: {repo_path}",
                {"run_id": str(run_id)},
            )

        try:
            # Clean existing sandbox_view
            if sandbox_view_path.exists():
                shutil.rmtree(sandbox_view_path, onerror=_handle_remove_readonly)
            sandbox_view_path.mkdir(parents=True, exist_ok=True)

            # Copy tree excluding .git
            def _ignore_git(src: str, names: list[str]) -> set[str]:
                ignored = set()
                if ".git" in names:
                    ignored.add(".git")
                return ignored

            for item in repo_path.iterdir():
                if item.name == ".git":
                    continue
                dest = sandbox_view_path / item.name
                if item.is_dir():
                    shutil.copytree(item, dest, ignore=_ignore_git, dirs_exist_ok=True)
                else:
                    shutil.copy2(item, dest)

            logger.debug("workspace.sandbox_view_synced", run_id=str(run_id))
            return sandbox_view_path
        except Exception as exc:
            raise WorkspaceError(
                f"Failed to synchronize sandbox_view for run {run_id}: {exc}",
                {"run_id": str(run_id)},
            ) from exc

    def cleanup_workspace(self, run_id: UUID) -> None:
        """Deterministically remove the workspace directory tree."""
        workspace_path = self.get_workspace_path(run_id)
        if workspace_path.exists():
            try:
                shutil.rmtree(workspace_path, onerror=_handle_remove_readonly)
                logger.info("workspace.cleaned", run_id=str(run_id), path=str(workspace_path))
            except Exception as exc:
                logger.error(
                    "workspace.cleanup_failed",
                    run_id=str(run_id),
                    path=str(workspace_path),
                    error=str(exc),
                )
                raise WorkspaceError(
                    f"Failed to cleanup workspace for run {run_id}: {exc}",
                    {"run_id": str(run_id), "path": str(workspace_path)},
                ) from exc
