"""Tests for GitHub REST API client operations."""

from unittest.mock import AsyncMock, patch

import httpx
import pytest

from prpilot.core.errors import (
    GitHubError,
    GitHubRateLimitError,
    RepositoryNotFoundError,
)
from prpilot.github.auth import GitHubAppAuth
from prpilot.github.client import GitHubClient


@pytest.fixture
def mock_auth() -> GitHubAppAuth:
    auth = GitHubAppAuth(app_id="12345", private_key="dummy_key")
    auth.get_installation_token = AsyncMock(return_value="ghs_mocked_token")  # type: ignore[method-assign]
    return auth


@pytest.mark.asyncio
async def test_github_client_get_repository_success(mock_auth: GitHubAppAuth) -> None:
    client = GitHubClient(auth=mock_auth)

    mock_resp = httpx.Response(
        status_code=200,
        json={
            "id": 999123,
            "name": "Hello-World",
            "full_name": "octocat/Hello-World",
            "default_branch": "main",
            "clone_url": "https://github.com/octocat/Hello-World.git",
        },
    )

    with patch("httpx.AsyncClient.request", new_callable=AsyncMock) as mock_req:
        mock_req.return_value = mock_resp

        repo = await client.get_repository(12345, "octocat", "Hello-World")
        assert repo["id"] == 999123
        assert repo["full_name"] == "octocat/Hello-World"
        assert repo["default_branch"] == "main"


@pytest.mark.asyncio
async def test_github_client_get_issue_success(mock_auth: GitHubAppAuth) -> None:
    client = GitHubClient(auth=mock_auth)

    mock_resp = httpx.Response(
        status_code=200,
        json={
            "number": 42,
            "title": "Bug in parser",
            "body": "Fix the parser bug",
            "user": {"login": "alice"},
        },
    )

    with patch("httpx.AsyncClient.request", new_callable=AsyncMock) as mock_req:
        mock_req.return_value = mock_resp

        issue = await client.get_issue(12345, "octocat", "Hello-World", 42)
        assert issue["number"] == 42
        assert issue["title"] == "Bug in parser"
        assert issue["user"]["login"] == "alice"


@pytest.mark.asyncio
async def test_github_client_get_commit_sha(mock_auth: GitHubAppAuth) -> None:
    client = GitHubClient(auth=mock_auth)

    mock_resp = httpx.Response(
        status_code=200,
        json={"sha": "7fd1a60b01f91b314f59955a4e4d4e80d8edf11d"},
    )

    with patch("httpx.AsyncClient.request", new_callable=AsyncMock) as mock_req:
        mock_req.return_value = mock_resp

        sha = await client.get_commit_sha(12345, "octocat", "Hello-World", "main")
        assert sha == "7fd1a60b01f91b314f59955a4e4d4e80d8edf11d"


@pytest.mark.asyncio
async def test_github_client_not_found(mock_auth: GitHubAppAuth) -> None:
    client = GitHubClient(auth=mock_auth)

    mock_resp = httpx.Response(status_code=404, json={"message": "Not Found"})

    with patch("httpx.AsyncClient.request", new_callable=AsyncMock) as mock_req:
        mock_req.return_value = mock_resp

        with pytest.raises(RepositoryNotFoundError, match="was not found on GitHub"):
            await client.get_repository(12345, "octocat", "NonExistent")


@pytest.mark.asyncio
async def test_github_client_rate_limited(mock_auth: GitHubAppAuth) -> None:
    client = GitHubClient(auth=mock_auth)

    mock_resp = httpx.Response(
        status_code=403,
        text="API rate limit exceeded for installation",
        headers={"x-ratelimit-reset": "1790000000"},
    )

    with patch("httpx.AsyncClient.request", new_callable=AsyncMock) as mock_req:
        mock_req.return_value = mock_resp

        with pytest.raises(GitHubRateLimitError, match="rate limit exceeded"):
            await client.get_repository(12345, "octocat", "Hello-World")


@pytest.mark.asyncio
async def test_github_client_network_failure(mock_auth: GitHubAppAuth) -> None:
    client = GitHubClient(auth=mock_auth)

    with patch("httpx.AsyncClient.request", new_callable=AsyncMock) as mock_req:
        mock_req.side_effect = httpx.ConnectTimeout("Connection timed out")

        with pytest.raises(GitHubError, match="GitHub request failed"):
            await client.get_repository(12345, "octocat", "Hello-World")
