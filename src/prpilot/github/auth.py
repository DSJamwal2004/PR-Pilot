"""GitHub App authentication and installation token manager."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import jwt
import structlog

from prpilot.core.config import Settings, get_settings
from prpilot.core.errors import GitHubAuthError

logger = structlog.get_logger(__name__)


class GitHubAppAuth:
    """Handles GitHub App JWT signing and installation token lifecycle management."""

    def __init__(
        self,
        app_id: str | int | None = None,
        private_key: str | None = None,
        private_key_path: str | Path | None = None,
        base_url: str | None = None,
        settings: Settings | None = None,
    ) -> None:
        cfg = settings or get_settings()
        self.app_id = str(app_id or cfg.github_app_id or "")
        self.base_url = (base_url or cfg.github_api_url).rstrip("/")
        self._private_key_pem: str | None = None

        if private_key:
            self._private_key_pem = private_key
        elif cfg.github_app_private_key is not None:
            self._private_key_pem = cfg.github_app_private_key.get_secret_value().replace(
                "\\n", "\n"
            )
        else:
            resolved_path = private_key_path or cfg.github_app_private_key_path
            if resolved_path:
                path = Path(resolved_path)
                if path.exists():
                    self._private_key_pem = path.read_text(encoding="utf-8")

        # In-memory token cache: installation_id -> (token, expires_at)
        self._token_cache: dict[int, tuple[str, datetime]] = {}
        self._lock = asyncio.Lock()

    def is_configured(self) -> bool:
        """Check if required credentials are configured."""
        return bool(self.app_id and self._private_key_pem)

    def _get_private_key(self) -> str:
        if not self._private_key_pem:
            raise GitHubAuthError(
                "GitHub App private key is not configured.",
                {"app_id": self.app_id},
            )
        return self._private_key_pem

    def create_jwt(self) -> str:
        """Create an RS256-signed JWT for authenticating as the GitHub App.

        Valid for 9 minutes (540 seconds) with 60 seconds clock skew allowance.
        """
        if not self.app_id:
            raise GitHubAuthError("GitHub App ID is not configured.")

        pem = self._get_private_key()
        now = datetime.now(UTC)
        iat = int((now - timedelta(seconds=60)).timestamp())
        exp = int((now + timedelta(seconds=540)).timestamp())

        payload = {
            "iss": self.app_id,
            "iat": iat,
            "exp": exp,
        }

        try:
            token = jwt.encode(payload, pem, algorithm="RS256")
            logger.debug("github.auth.jwt_generated", app_id=self.app_id)
            return token
        except Exception as e:
            raise GitHubAuthError(f"Failed to generate GitHub App JWT: {e}") from e

    async def get_installation_token(
        self,
        installation_id: int,
        client: httpx.AsyncClient | None = None,
    ) -> str:
        """Obtain a valid installation token, reusing cache if valid for > 5 minutes."""
        now = datetime.now(UTC)

        async with self._lock:
            cached = self._token_cache.get(installation_id)
            if cached:
                token, expires_at = cached
                # Reuse if valid for at least another 5 minutes
                if expires_at > now + timedelta(minutes=5):
                    return token

            # Generate JWT and request new token
            app_jwt = self.create_jwt()
            headers = {
                "Authorization": f"Bearer {app_jwt}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            }
            url = f"{self.base_url}/app/installations/{installation_id}/access_tokens"

            owns_client = client is None
            http_client = client or httpx.AsyncClient(timeout=15.0)
            try:
                response = await http_client.post(url, headers=headers)
                if response.status_code == 404:
                    raise GitHubAuthError(
                        f"GitHub App installation {installation_id} was not found.",
                        {"installation_id": installation_id, "status_code": 404},
                    )
                if response.status_code != 201:
                    raise GitHubAuthError(
                        f"GitHub API returned {response.status_code} while acquiring "
                        "installation token.",
                        {"installation_id": installation_id, "status_code": response.status_code},
                    )

                data: dict[str, Any] = response.json()
                token = str(data["token"])
                expires_at_str = str(data["expires_at"])
                expires_at = datetime.fromisoformat(expires_at_str.replace("Z", "+00:00"))

                self._token_cache[installation_id] = (token, expires_at)
                logger.info(
                    "github.auth.token_acquired",
                    installation_id=installation_id,
                    expires_at=expires_at.isoformat(),
                )
                return token
            except httpx.RequestError as exc:
                raise GitHubAuthError(
                    f"Network error contacting GitHub API: {exc}",
                    {"installation_id": installation_id},
                ) from exc
            finally:
                if owns_client:
                    await http_client.aclose()
