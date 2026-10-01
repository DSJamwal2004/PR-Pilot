"""GitHub REST API client using scoped installation access tokens."""

from typing import Any

import httpx
import structlog

from prpilot.core.errors import (
    GitHubAuthError,
    GitHubError,
    GitHubRateLimitError,
    RepositoryNotFoundError,
)
from prpilot.github.auth import GitHubAppAuth

logger = structlog.get_logger(__name__)


class GitHubClient:
    """Client for GitHub REST API using scoped installation tokens."""

    def __init__(
        self,
        auth: GitHubAppAuth,
        base_url: str = "https://api.github.com",
        timeout: float = 20.0,
    ) -> None:
        self.auth = auth
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def get_installation_token(self, installation_id: int) -> str:
        """Retrieve or reuse a cached installation token."""
        return await self.auth.get_installation_token(installation_id)

    async def _request(
        self,
        method: str,
        path: str,
        installation_id: int,
        params: dict[str, Any] | None = None,
        json_data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        token = await self.get_installation_token(installation_id)
        url = f"{self.base_url}/{path.lstrip('/')}"
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                response = await client.request(
                    method=method,
                    url=url,
                    headers=headers,
                    params=params,
                    json=json_data,
                )
            except httpx.RequestError as exc:
                raise GitHubError(
                    f"GitHub request failed: {exc}",
                    {"method": method, "path": path},
                ) from exc

            if response.status_code == 404:
                raise RepositoryNotFoundError(
                    f"Resource at '{path}' was not found on GitHub.",
                    {"path": path, "status_code": 404},
                )
            if response.status_code in (401, 403):
                # Check for rate limiting
                if "rate limit" in response.text.lower():
                    retry_after = response.headers.get("Retry-After") or response.headers.get(
                        "x-ratelimit-reset"
                    )
                    raise GitHubRateLimitError(
                        "GitHub API rate limit exceeded.",
                        {"retry_after": retry_after},
                    )
                raise GitHubAuthError(
                    f"GitHub authentication/authorization error: {response.text}",
                    {"status_code": response.status_code},
                )
            if response.status_code == 429:
                retry_after = response.headers.get("Retry-After")
                raise GitHubRateLimitError(
                    "GitHub API rate limit exceeded (HTTP 429).",
                    {"retry_after": retry_after},
                )
            if response.status_code >= 400:
                raise GitHubError(
                    f"GitHub API returned error {response.status_code}: {response.text}",
                    {"status_code": response.status_code, "path": path},
                )

            data: dict[str, Any] = response.json()
            return data

    async def get_repository(
        self,
        installation_id: int,
        owner: str,
        repo: str,
    ) -> dict[str, Any]:
        """Fetch repository details from GitHub."""
        return await self._request("GET", f"repos/{owner}/{repo}", installation_id)

    async def get_issue(
        self,
        installation_id: int,
        owner: str,
        repo: str,
        issue_number: int,
    ) -> dict[str, Any]:
        """Fetch issue details from GitHub."""
        return await self._request(
            "GET",
            f"repos/{owner}/{repo}/issues/{issue_number}",
            installation_id,
        )

    async def get_commit_sha(
        self,
        installation_id: int,
        owner: str,
        repo: str,
        ref: str,
    ) -> str:
        """Resolve a branch or tag ref into a full commit SHA."""
        data = await self._request("GET", f"repos/{owner}/{repo}/commits/{ref}", installation_id)
        sha: str = data["sha"]
        return sha

    async def create_pull_request(
        self,
        installation_id: int,
        owner: str,
        repo: str,
        title: str,
        head: str,
        base: str,
        body: str = "",
        draft: bool = False,
    ) -> dict[str, Any]:
        """Create a pull request."""
        payload = {
            "title": title,
            "head": head,
            "base": base,
            "body": body,
            "draft": draft,
        }
        return await self._request(
            "POST",
            f"repos/{owner}/{repo}/pulls",
            installation_id,
            json_data=payload,
        )
