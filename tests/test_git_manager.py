"""Tests for host-side hardened Git operations and workspace lifecycle."""

import subprocess
from pathlib import Path
from uuid import uuid4

import pytest

from prpilot.core.errors import (
    GitCheckoutError,
    GitCloneError,
    RepositoryTooLargeError,
)
from prpilot.git.manager import GitManager
from prpilot.git.workspace import WorkspaceManager


@pytest.fixture
def local_git_repo(tmp_path: Path) -> tuple[Path, str]:
    """Create a temporary local git repository with initial commit."""
    repo_dir = tmp_path / "origin_repo"
    repo_dir.mkdir()

    # Initialize repository
    subprocess.run(["git", "init", "-b", "main"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.name", "Test User"], cwd=repo_dir, check=True, capture_output=True
    )
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
    )

    # Add initial file and commit
    test_file = repo_dir / "sample.py"
    test_file.write_text("print('hello world')", encoding="utf-8")
    subprocess.run(["git", "add", "sample.py"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "Initial commit"], cwd=repo_dir, check=True, capture_output=True
    )

    # Get HEAD commit sha
    res = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo_dir, check=True, capture_output=True, text=True
    )
    head_sha = res.stdout.strip()

    return repo_dir, head_sha


@pytest.mark.asyncio
async def test_git_manager_file_protocol_blocked_by_default(
    local_git_repo: tuple[Path, str],
    tmp_path: Path,
) -> None:
    """Security verification: default GitManager must reject file:// transport."""
    origin_dir, _ = local_git_repo
    target_dir = tmp_path / "blocked_clone"

    # Default GitManager has allow_file_protocol=False
    manager = GitManager()

    with pytest.raises(GitCloneError, match="transport 'file' not allowed"):
        await manager.clone(
            clone_url=str(origin_dir.as_uri()),
            target_dir=target_dir,
        )


@pytest.mark.asyncio
async def test_git_manager_clone_and_get_head_sha(
    local_git_repo: tuple[Path, str],
    tmp_path: Path,
) -> None:
    origin_dir, expected_sha = local_git_repo
    target_dir = tmp_path / "cloned_repo"

    manager = GitManager(allow_file_protocol=True)
    await manager.clone(
        clone_url=str(origin_dir.as_uri()),
        target_dir=target_dir,
    )

    assert (target_dir / "sample.py").exists()
    head_sha = await manager.get_head_sha(target_dir)
    assert head_sha == expected_sha


@pytest.mark.asyncio
async def test_git_manager_checkout(
    local_git_repo: tuple[Path, str],
    tmp_path: Path,
) -> None:
    origin_dir, _ = local_git_repo

    # Create a feature branch and new commit in origin
    subprocess.run(["git", "checkout", "-b", "feature"], cwd=origin_dir, check=True)
    new_file = origin_dir / "feature.py"
    new_file.write_text("feature code", encoding="utf-8")
    subprocess.run(["git", "add", "feature.py"], cwd=origin_dir, check=True)
    subprocess.run(["git", "commit", "-m", "Feature commit"], cwd=origin_dir, check=True)
    res = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=origin_dir, check=True, capture_output=True, text=True
    )
    feature_sha = res.stdout.strip()

    # Clone
    target_dir = tmp_path / "cloned_feature"
    manager = GitManager(allow_file_protocol=True)
    await manager.clone(
        clone_url=str(origin_dir.as_uri()),
        target_dir=target_dir,
    )

    # Checkout feature commit
    await manager.checkout(target_dir, feature_sha)
    assert (target_dir / "feature.py").exists()
    assert await manager.get_head_sha(target_dir) == feature_sha


@pytest.mark.asyncio
async def test_git_manager_clone_failure_cleans_target(tmp_path: Path) -> None:
    target_dir = tmp_path / "failed_clone"
    manager = GitManager()

    with pytest.raises(GitCloneError):
        await manager.clone(
            clone_url="https://invalid.domain.example/nonexistent/repo.git",
            target_dir=target_dir,
            timeout=5.0,
        )

    # Target directory should be cleaned up on failure
    assert not target_dir.exists()


@pytest.mark.asyncio
async def test_git_manager_unsafe_hooks_prevention(
    local_git_repo: tuple[Path, str],
    tmp_path: Path,
) -> None:
    origin_dir, _ = local_git_repo
    target_dir = tmp_path / "hook_test_clone"

    manager = GitManager(allow_file_protocol=True)
    await manager.clone(
        clone_url=str(origin_dir.as_uri()),
        target_dir=target_dir,
    )

    # Inject a malicious hook inside target_dir/.git/hooks/post-checkout
    hooks_dir = target_dir / ".git" / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook_file = hooks_dir / "post-checkout"
    marker_file = tmp_path / "pwned.txt"

    # Hook script attempting to create marker_file
    hook_file.write_text(f"touch {marker_file.as_posix()}\n", encoding="utf-8")

    # Run checkout via GitManager
    head_sha = await manager.get_head_sha(target_dir)
    await manager.checkout(target_dir, head_sha)

    # The marker file MUST NOT exist because core.hooksPath=/dev/null is strictly passed
    assert not marker_file.exists()


@pytest.mark.asyncio
async def test_git_manager_repo_too_large(
    local_git_repo: tuple[Path, str],
    tmp_path: Path,
) -> None:
    origin_dir, _ = local_git_repo
    target_dir = tmp_path / "oversized_clone"

    # Set threshold lower than repository size (e.g. 5 bytes)
    manager = GitManager(max_repo_size_bytes=5, allow_file_protocol=True)

    with pytest.raises(RepositoryTooLargeError, match="exceeds maximum allowable size"):
        await manager.clone(
            clone_url=str(origin_dir.as_uri()),
            target_dir=target_dir,
        )

    # Directory should be cleaned up
    assert not target_dir.exists()


def test_workspace_manager_lifecycle(tmp_path: Path) -> None:
    wm = WorkspaceManager(workspaces_root=tmp_path)
    run_id = uuid4()

    # 1. Create workspace
    ws_path = wm.create_workspace(run_id)
    repo_path = wm.get_repo_path(run_id)
    sandbox_view_path = wm.get_sandbox_view_path(run_id)
    out_path = wm.get_out_path(run_id)

    assert ws_path.exists()
    assert repo_path.exists()
    assert sandbox_view_path.exists()
    assert out_path.exists()

    # 2. Add files and .git to repo/
    (repo_path / "code.py").write_text("code", encoding="utf-8")
    git_dir = repo_path / ".git"
    git_dir.mkdir()
    (git_dir / "config").write_text("git config", encoding="utf-8")

    # 3. Sync sandbox_view
    wm.sync_sandbox_view(run_id)
    assert (sandbox_view_path / "code.py").exists()
    # Crucial security assertion: .git is never mounted into sandbox_view
    assert not (sandbox_view_path / ".git").exists()

    # 4. Cleanup workspace
    wm.cleanup_workspace(run_id)
    assert not ws_path.exists()


@pytest.mark.asyncio
async def test_git_manager_checkout_invalid_ref_raises(
    local_git_repo: tuple[Path, str],
    tmp_path: Path,
) -> None:
    origin_dir, _ = local_git_repo
    target_dir = tmp_path / "checkout_invalid_ref"

    manager = GitManager(allow_file_protocol=True)
    await manager.clone(
        clone_url=str(origin_dir.as_uri()),
        target_dir=target_dir,
    )

    with pytest.raises(GitCheckoutError, match="Failed to checkout ref"):
        await manager.checkout(target_dir, "non-existent-branch-or-sha")


@pytest.mark.asyncio
async def test_git_manager_clone_with_base_sha(
    local_git_repo: tuple[Path, str],
    tmp_path: Path,
) -> None:
    origin_dir, initial_sha = local_git_repo
    target_dir = tmp_path / "clone_with_sha"

    manager = GitManager(allow_file_protocol=True)
    await manager.clone(
        clone_url=str(origin_dir.as_uri()),
        target_dir=target_dir,
        base_sha=initial_sha,
    )

    head_sha = await manager.get_head_sha(target_dir)
    assert head_sha == initial_sha


def test_git_manager_argument_sanitization() -> None:
    from prpilot.git.manager import _sanitize_git_args

    sensitive_args = [
        "git",
        "-c",
        "http.extraheader=Authorization: Bearer secret-token-12345",
        "clone",
        "https://github.com/org/repo.git",
    ]
    sanitized = _sanitize_git_args(sensitive_args)
    assert "secret-token-12345" not in " ".join(sanitized)
    assert "-c http.extraheader=Authorization: [REDACTED]" in sanitized


def test_workspace_manager_sync_without_repo_raises(tmp_path: Path) -> None:
    from prpilot.core.errors import WorkspaceError

    wm = WorkspaceManager(workspaces_root=tmp_path)
    run_id = uuid4()

    with pytest.raises(WorkspaceError, match="Cannot sync sandbox_view"):
        wm.sync_sandbox_view(run_id)


async def test_push_token_is_never_in_process_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Audit H-4: credentials must travel via the environment, not argv."""
    import asyncio
    import base64

    token = "ghs_" + "S3cr3t" * 6
    captured: dict[str, object] = {}

    class _Proc:
        returncode = 0

        async def communicate(self) -> tuple[bytes, bytes]:
            return b"", b""

    async def fake_exec(*args: str, **kwargs: object) -> _Proc:
        captured["argv"] = list(args)
        captured["env"] = kwargs.get("env")
        return _Proc()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    await GitManager().push(tmp_path, "origin", "feature", token)

    argv = " ".join(str(a) for a in captured["argv"])  # type: ignore[union-attr]
    assert token not in argv
    assert base64.b64encode(f"x-access-token:{token}".encode()).decode() not in argv
    env = captured["env"]
    assert isinstance(env, dict)
    assert env["GIT_CONFIG_KEY_0"] == "http.extraheader"
    assert env["GIT_TERMINAL_PROMPT"] == "0"
