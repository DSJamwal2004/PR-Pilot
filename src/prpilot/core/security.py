"""Token generation/hashing and at-rest encryption helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

from cryptography.fernet import Fernet, InvalidToken

from prpilot.core.config import Settings

API_TOKEN_PREFIX = "prp_"


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str, settings: Settings) -> str:
    """Keyed hash (HMAC-SHA256 with the session secret) for storing bearer secrets."""
    key = settings.session_secret.get_secret_value().encode()
    return hmac.new(key, token.encode(), hashlib.sha256).hexdigest()


def new_api_token() -> tuple[str, str]:
    """Returns (token, display prefix)."""
    token = API_TOKEN_PREFIX + secrets.token_urlsafe(32)
    return token, token[:12]


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def _fernet(settings: Settings) -> Fernet:
    if settings.token_encryption_key is not None:
        return Fernet(settings.token_encryption_key.get_secret_value().encode())
    # Development fallback: derive a key from the session secret.
    digest = hashlib.sha256(
        b"prpilot-token-encryption:" + settings.session_secret.get_secret_value().encode()
    ).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(value: str, settings: Settings) -> str:
    return _fernet(settings).encrypt(value.encode()).decode()


def decrypt(value: str, settings: Settings) -> str | None:
    try:
        return _fernet(settings).decrypt(value.encode()).decode()
    except InvalidToken:
        return None
