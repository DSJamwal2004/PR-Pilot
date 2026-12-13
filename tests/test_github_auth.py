"""Tests for GitHub App authentication and installation token acquisition."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from prpilot.core.config import Settings
from prpilot.core.errors import GitHubAuthError
from prpilot.github.auth import GitHubAppAuth


@pytest.fixture
def rsa_private_key_pem() -> str:
    """Generate a temporary 2048-bit RSA private key in PEM format."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")


def test_github_app_auth_jwt_generation(rsa_private_key_pem: str) -> None:
    auth = GitHubAppAuth(app_id="123456", private_key=rsa_private_key_pem)
    assert auth.is_configured() is True

    token = auth.create_jwt()
    assert isinstance(token, str)

    # Decode and verify claims
    decoded = jwt.decode(token, options={"verify_signature": False})
    assert decoded["iss"] == "123456"
    assert "iat" in decoded
    assert "exp" in decoded
    assert decoded["exp"] > decoded["iat"]


def test_github_app_auth_unconfigured() -> None:
    settings = Settings(github_app_id=None, github_app_private_key_path=None)
    auth = GitHubAppAuth(settings=settings)
    assert auth.is_configured() is False

    with pytest.raises(GitHubAuthError, match="GitHub App ID is not configured"):
        auth.create_jwt()


def test_github_app_auth_missing_private_key() -> None:
    # Isolated settings: a developer's .env may configure a real App key.
    auth = GitHubAppAuth(app_id="12345", settings=Settings(_env_file=None))  # type: ignore[call-arg]
    with pytest.raises(GitHubAuthError, match="private key is not configured"):
        auth.create_jwt()


@pytest.mark.asyncio
async def test_get_installation_token_success_and_caching(rsa_private_key_pem: str) -> None:
    auth = GitHubAppAuth(app_id="123456", private_key=rsa_private_key_pem)

    mock_response = httpx.Response(
        status_code=201,
        json={
            "token": "ghs_test_token_12345",
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "permissions": {"issues": "write"},
        },
    )

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_response

        # 1. First call: acquires token from GitHub
        token1 = await auth.get_installation_token(installation_id=98765)
        assert token1 == "ghs_test_token_12345"
        assert mock_post.call_count == 1

        # 2. Second call: should use cached token
        token2 = await auth.get_installation_token(installation_id=98765)
        assert token2 == "ghs_test_token_12345"
        assert mock_post.call_count == 1  # No additional HTTP request made


@pytest.mark.asyncio
async def test_get_installation_token_404_error(rsa_private_key_pem: str) -> None:
    auth = GitHubAppAuth(app_id="123456", private_key=rsa_private_key_pem)

    mock_response = httpx.Response(status_code=404, json={"message": "Not Found"})

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_response

        with pytest.raises(GitHubAuthError, match="installation 98765 was not found"):
            await auth.get_installation_token(installation_id=98765)


@pytest.mark.asyncio
async def test_get_installation_token_network_error(rsa_private_key_pem: str) -> None:
    auth = GitHubAppAuth(app_id="123456", private_key=rsa_private_key_pem)

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.side_effect = httpx.ConnectError("Network connection refused")

        with pytest.raises(GitHubAuthError, match="Network error contacting GitHub API"):
            await auth.get_installation_token(installation_id=98765)
