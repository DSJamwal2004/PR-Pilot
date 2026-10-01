"""Opt-in live integration tests with real GitHub App and repository.

These tests execute ONLY when PRPILOT_LIVE_GITHUB_TEST=1 is explicitly set in
the environment and valid GitHub App credentials are provided.

To run:
    $env:PRPILOT_LIVE_GITHUB_TEST="1"
    $env:PRPILOT_GITHUB_APP_ID="123456"
    $env:PRPILOT_GITHUB_APP_PRIVATE_KEY_PATH="./secrets/github-private-key.pem"
    uv run pytest tests/e2e/test_live_github.py
"""

import os
from pathlib import Path

import pytest

from prpilot.core.config import Settings
from prpilot.core.ids import generate_uuid
from prpilot.git.manager import GitManager
from prpilot.git.workspace import WorkspaceManager
from prpilot.github.auth import GitHubAppAuth
from prpilot.github.client import GitHubClient

LIVE_ENABLED = os.getenv("PRPILOT_LIVE_GITHUB_TEST") == "1"


@pytest.mark.skipif(
    not LIVE_ENABLED,
    reason=(
        "Live GitHub integration tests disabled by default. "
        "Set PRPILOT_LIVE_GITHUB_TEST=1 to enable."
    ),
)
@pytest.mark.asyncio
async def test_live_github_installation_auth_and_read(tmp_path: Path) -> None:
    """Verify live authentication with real GitHub App and fetch test repository metadata."""
    settings = Settings()
    if not settings.github_app_id or not settings.github_app_private_key_path:
        pytest.skip("Missing PRPILOT_GITHUB_APP_ID or PRPILOT_GITHUB_APP_PRIVATE_KEY_PATH.")

    auth = GitHubAppAuth(settings=settings)
    jwt_token = auth.generate_jwt()
    assert jwt_token is not None
    assert len(jwt_token.split(".")) == 3  # Valid JWT format

    client = GitHubClient(auth=auth)

    # Fetch installations
    installations = await client.list_installations()
    assert isinstance(installations, list)

    if not installations:
        pytest.skip("GitHub App is not installed on any repositories.")

    installation_id = int(installations[0]["id"])
    token = await auth.get_installation_token(installation_id)
    assert token.token is not None
    assert len(token.token) > 0

    # Ensure token does not get logged or exposed in representation
    assert token.token not in repr(token)

    # Test cloning a non-sensitive test repo into a temporary workspace
    workspace_manager = WorkspaceManager(workspaces_root=tmp_path / "live_workspaces")
    run_id = generate_uuid()
    workspace_path = workspace_manager.create_workspace(run_id)
    repo_target = workspace_manager.get_repo_path(run_id)

    git_manager = GitManager()
    try:
        # Query installation repos
        repos = await client.list_installation_repositories(installation_id)
        if repos and repos.get("repositories"):
            test_repo = repos["repositories"][0]
            clone_url = str(test_repo["clone_url"])

            await git_manager.clone(
                clone_url=clone_url,
                target_dir=repo_target,
                token=token,
            )
            assert (repo_target / ".git").exists()
    finally:
        # Deterministic cleanup
        workspace_manager.cleanup_workspace(run_id)
        assert not workspace_path.exists()
