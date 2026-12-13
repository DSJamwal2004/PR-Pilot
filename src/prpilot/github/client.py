"""GitHub REST API client.

* Installation-token (GitHub App) or user-token (OAuth) authentication.
* ``Link``-header pagination with a hard page cap.
* Retries with backoff on network errors, 5xx and secondary rate limits.
* Primary rate-limit detection via ``x-ratelimit-remaining: 0``.
"""

from __future__ import annotations

import asyncio
import re
import time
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

_LINK_NEXT = re.compile(r'<([^>]+)>;\s*rel="next"')
API_VERSION = "2022-11-28"
MAX_RETRY_WAIT_SECONDS = 60.0


class GitHubClient:
    """Client for GitHub REST API."""

    def __init__(
        self,
        auth: GitHubAppAuth | None,
        base_url: str = "https://api.github.com",
        timeout: float = 20.0,
        max_attempts: int = 3,
        retry_base_delay: float = 0.5,
        max_pages: int = 30,
        web_url: str = "https://github.com",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.auth = auth
        self.web_url = web_url.rstrip("/")
        # Injectable for tests (httpx.MockTransport); None uses the real network.
        self.transport = transport
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.retry_base_delay = retry_base_delay
        self.max_pages = max_pages

    async def get_installation_token(self, installation_id: int) -> str:
        """Retrieve or reuse a cached installation token."""
        if self.auth is None:
            raise GitHubAuthError("GitHub App authentication is not configured.")
        return await self.auth.get_installation_token(installation_id)

    # ------------------------------------------------------------------ core

    async def _send(
        self,
        method: str,
        url: str,
        token: str,
        params: dict[str, Any] | None = None,
        json_data: dict[str, Any] | None = None,
        accept: str = "application/vnd.github+json",
    ) -> httpx.Response:
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": accept,
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": "pr-pilot",
        }
        last_exc: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
                try:
                    response = await client.request(
                        method=method, url=url, headers=headers, params=params, json=json_data
                    )
                except httpx.RequestError as exc:
                    last_exc = exc
                    if attempt < self.max_attempts:
                        await asyncio.sleep(self.retry_base_delay * 2 ** (attempt - 1))
                        continue
                    raise GitHubError(
                        f"GitHub request failed: {exc}", {"method": method, "url": url}
                    ) from exc

            wait = self._retry_wait(response)
            if wait is not None and attempt < self.max_attempts:
                logger.warning(
                    "github.retry", status=response.status_code, wait_s=wait, attempt=attempt
                )
                await asyncio.sleep(wait)
                continue
            return response
        raise GitHubError(f"GitHub request failed: {last_exc}")  # pragma: no cover

    def _retry_wait(self, response: httpx.Response) -> float | None:
        """Seconds to wait before retrying, or None when the response is final."""
        status = response.status_code
        if status >= 500:
            return self.retry_base_delay * 2
        if status in (403, 429):
            retry_after = response.headers.get("retry-after")
            if retry_after and retry_after.isdigit():
                wait = float(retry_after)
                return wait if wait <= MAX_RETRY_WAIT_SECONDS else None
            if response.headers.get("x-ratelimit-remaining") == "0":
                reset = response.headers.get("x-ratelimit-reset", "")
                if reset.isdigit():
                    wait = int(reset) - time.time() + 1
                    return max(wait, 0.0) if wait <= MAX_RETRY_WAIT_SECONDS else None
        return None

    @staticmethod
    def _raise_for_status(response: httpx.Response, path: str) -> None:
        status = response.status_code
        if status < 400:
            return
        message = ""
        try:
            body = response.json()
            if isinstance(body, dict):
                message = str(body.get("message", ""))
        except ValueError:
            message = response.text[:200]
        if status == 404:
            raise RepositoryNotFoundError(
                f"Resource at '{path}' was not found on GitHub.",
                {"path": path, "status_code": 404},
            )
        is_rate_limited = status == 429 or (
            status == 403
            and (
                response.headers.get("x-ratelimit-remaining") == "0"
                or "rate limit" in (message or response.text).lower()
            )
        )
        if is_rate_limited:
            raise GitHubRateLimitError(
                "GitHub API rate limit exceeded.",
                {
                    "retry_after": response.headers.get("retry-after")
                    or response.headers.get("x-ratelimit-reset")
                },
            )
        if status in (401, 403):
            raise GitHubAuthError(
                f"GitHub denied access ({status}): {message[:200]}",
                {"status_code": status},
            )
        raise GitHubError(
            f"GitHub API returned error {status}: {message[:200]}",
            {"status_code": status, "path": path},
        )

    async def _token(self, installation_id: int | None, token: str | None) -> str:
        if token:
            return token
        if installation_id is None:
            raise GitHubAuthError("No GitHub credentials supplied for request.")
        return await self.get_installation_token(installation_id)

    async def _request(
        self,
        method: str,
        path: str,
        installation_id: int | None = None,
        params: dict[str, Any] | None = None,
        json_data: dict[str, Any] | None = None,
        *,
        token: str | None = None,
    ) -> Any:
        tok = await self._token(installation_id, token)
        url = f"{self.base_url}/{path.lstrip('/')}"
        response = await self._send(method, url, tok, params=params, json_data=json_data)
        self._raise_for_status(response, path)
        if response.status_code == 204 or not response.content:
            return {}
        return response.json()

    async def _request_text(
        self, path: str, accept: str, installation_id: int | None = None, token: str | None = None
    ) -> str:
        tok = await self._token(installation_id, token)
        url = f"{self.base_url}/{path.lstrip('/')}"
        response = await self._send("GET", url, tok, accept=accept)
        self._raise_for_status(response, path)
        return response.text

    async def paginate(
        self,
        path: str,
        installation_id: int | None = None,
        params: dict[str, Any] | None = None,
        *,
        token: str | None = None,
        items_key: str | None = None,
        max_items: int | None = None,
    ) -> list[Any]:
        """Follow ``Link: rel=next`` pages. Raises if max_pages is hit with more pages left."""
        tok = await self._token(installation_id, token)
        url: str | None = f"{self.base_url}/{path.lstrip('/')}"
        query: dict[str, Any] | None = {"per_page": 100, **(params or {})}
        items: list[Any] = []
        pages = 0
        while url:
            response = await self._send("GET", url, tok, params=query)
            self._raise_for_status(response, path)
            data = response.json()
            page_items = data.get(items_key, []) if items_key else data
            items.extend(page_items)
            pages += 1
            if max_items is not None and len(items) >= max_items:
                return items[:max_items]
            match = _LINK_NEXT.search(response.headers.get("link", ""))
            url = match.group(1) if match else None
            query = None  # the next URL already carries the query string
            if url and pages >= self.max_pages:
                raise GitHubError(
                    f"Pagination limit reached for '{path}' ({pages} pages).",
                    {"path": path, "pages": pages},
                )
        return items

    # ------------------------------------------------------------ endpoints

    async def get_repository(self, installation_id: int, owner: str, repo: str) -> dict[str, Any]:
        result: dict[str, Any] = await self._request(
            "GET", f"repos/{owner}/{repo}", installation_id
        )
        return result

    async def get_issue(
        self, installation_id: int, owner: str, repo: str, issue_number: int
    ) -> dict[str, Any]:
        result: dict[str, Any] = await self._request(
            "GET", f"repos/{owner}/{repo}/issues/{issue_number}", installation_id
        )
        return result

    async def get_commit_sha(self, installation_id: int, owner: str, repo: str, ref: str) -> str:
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
        payload = {"title": title, "head": head, "base": base, "body": body, "draft": draft}
        result: dict[str, Any] = await self._request(
            "POST", f"repos/{owner}/{repo}/pulls", installation_id, json_data=payload
        )
        return result

    async def list_pull_requests(
        self, installation_id: int, owner: str, repo: str, state: str = "open", limit: int = 100
    ) -> list[dict[str, Any]]:
        return await self.paginate(
            f"repos/{owner}/{repo}/pulls",
            installation_id,
            {"state": state, "sort": "updated", "direction": "desc"},
            max_items=limit,
        )

    async def get_pull_request(
        self, installation_id: int, owner: str, repo: str, number: int
    ) -> dict[str, Any]:
        result: dict[str, Any] = await self._request(
            "GET", f"repos/{owner}/{repo}/pulls/{number}", installation_id
        )
        return result

    async def list_pull_files(
        self, installation_id: int, owner: str, repo: str, number: int
    ) -> list[dict[str, Any]]:
        # GitHub returns at most 3000 files for a PR.
        return await self.paginate(f"repos/{owner}/{repo}/pulls/{number}/files", installation_id)

    async def list_pull_commits(
        self, installation_id: int, owner: str, repo: str, number: int
    ) -> list[dict[str, Any]]:
        return await self.paginate(f"repos/{owner}/{repo}/pulls/{number}/commits", installation_id)

    async def compare(
        self, installation_id: int, owner: str, repo: str, base: str, head: str
    ) -> dict[str, Any]:
        result: dict[str, Any] = await self._request(
            "GET",
            f"repos/{owner}/{repo}/compare/{base}...{head}",
            installation_id,
            params={"per_page": 1},
        )
        return result

    async def create_review(
        self,
        installation_id: int,
        owner: str,
        repo: str,
        number: int,
        *,
        commit_id: str,
        body: str,
        comments: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Create a COMMENT review. PR-Pilot never approves or requests changes."""
        payload: dict[str, Any] = {"commit_id": commit_id, "body": body, "event": "COMMENT"}
        if comments:
            payload["comments"] = comments
        result: dict[str, Any] = await self._request(
            "POST",
            f"repos/{owner}/{repo}/pulls/{number}/reviews",
            installation_id,
            json_data=payload,
        )
        return result

    async def create_issue_comment(
        self, installation_id: int, owner: str, repo: str, number: int, body: str
    ) -> dict[str, Any]:
        result: dict[str, Any] = await self._request(
            "POST",
            f"repos/{owner}/{repo}/issues/{number}/comments",
            installation_id,
            json_data={"body": body},
        )
        return result

    async def list_app_installations(self) -> list[dict[str, Any]]:
        """Every installation of this GitHub App (authenticated as the App itself)."""
        if self.auth is None:
            raise GitHubAuthError("The GitHub App is not configured.")
        return await self.paginate("app/installations", token=self.auth.create_jwt())

    async def list_installation_repositories(self, installation_id: int) -> list[dict[str, Any]]:
        return await self.paginate(
            "installation/repositories", installation_id, items_key="repositories"
        )

    # ---------------------------------------------------- user-token calls

    async def exchange_oauth_code(
        self, client_id: str, client_secret: str, code: str, redirect_uri: str
    ) -> dict[str, Any]:
        """Exchange an OAuth authorization code for a user access token."""
        async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
            try:
                response = await client.post(
                    f"{self.web_url}/login/oauth/access_token",
                    data={
                        "client_id": client_id,
                        "client_secret": client_secret,
                        "code": code,
                        "redirect_uri": redirect_uri,
                    },
                    headers={"Accept": "application/json", "User-Agent": "pr-pilot"},
                )
            except httpx.RequestError as exc:
                raise GitHubError("GitHub OAuth token exchange failed (network).") from exc
        try:
            data: dict[str, Any] = response.json()
        except ValueError as exc:
            raise GitHubAuthError("GitHub OAuth token exchange returned invalid JSON.") from exc
        if response.status_code >= 400 or "access_token" not in data:
            # GitHub reports errors like bad_verification_code with HTTP 200.
            raise GitHubAuthError(
                "GitHub OAuth sign-in failed.", {"error": str(data.get("error", "unknown"))}
            )
        return data

    async def get_authenticated_user(self, token: str) -> dict[str, Any]:
        result: dict[str, Any] = await self._request("GET", "user", token=token)
        return result

    async def list_user_installations(self, token: str) -> list[dict[str, Any]]:
        return await self.paginate("user/installations", token=token, items_key="installations")

    async def list_user_installation_repositories(
        self, token: str, installation_id: int
    ) -> list[dict[str, Any]]:
        return await self.paginate(
            f"user/installations/{installation_id}/repositories",
            token=token,
            items_key="repositories",
        )
