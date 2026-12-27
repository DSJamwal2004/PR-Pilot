"""Production start-up refuses unsafe configuration (``Settings.validate_runtime``)."""

from __future__ import annotations

from typing import Any

import pytest

from prpilot.core.config import Settings
from prpilot.core.errors import ConfigurationError

GOOD: dict[str, Any] = {
    "environment": "production",
    "session_secret": "s" * 40,
    "token_encryption_key": "k" * 44,
    "github_app_id": "1",
    "github_app_private_key": "pem",
    "github_webhook_secret": "w" * 20,
    "llm_provider": "anthropic",
}


def settings(**overrides: Any) -> Settings:
    values = {**GOOD, **overrides}
    return Settings(_env_file=None, **{k: v for k, v in values.items() if v is not None})


def test_complete_production_configuration_is_accepted() -> None:
    settings().validate_runtime()


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"session_secret": None}, "non-default session_secret"),
        ({"session_secret": "short"}, "at least 32"),
        ({"token_encryption_key": None}, "token_encryption_key"),
        ({"llm_provider": "scripted"}, "tests only"),
        ({"github_app_private_key": None}, "no private key"),
        ({"github_webhook_secret": None}, "github_webhook_secret is missing"),
    ],
)
def test_unsafe_production_configuration_is_refused(
    overrides: dict[str, Any], message: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("SESSION_SECRET", "TOKEN_ENCRYPTION_KEY", "GITHUB_WEBHOOK_SECRET"):
        monkeypatch.delenv(f"PRPILOT_{name}", raising=False)
    with pytest.raises(ConfigurationError, match=message):
        settings(**overrides).validate_runtime()


def test_development_needs_none_of_it() -> None:
    Settings(_env_file=None).validate_runtime()  # type: ignore[call-arg]
