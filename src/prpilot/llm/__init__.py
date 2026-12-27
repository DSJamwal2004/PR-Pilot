"""LLM provider abstraction."""

from prpilot.core.config import Settings
from prpilot.core.errors import ConfigurationError
from prpilot.llm.base import LLMProvider, LLMRequest, LLMResponse
from prpilot.llm.structured import complete_structured, strict_json_schema

__all__ = [
    "LLMProvider",
    "LLMRequest",
    "LLMResponse",
    "complete_structured",
    "create_provider",
    "strict_json_schema",
]


def create_provider(settings: Settings) -> LLMProvider:
    """Build the configured provider, with the fallback model when one is set."""
    provider = _create_primary(settings)
    if settings.llm_fallback_model:
        from prpilot.llm.fallback import FallbackProvider

        return FallbackProvider(provider, settings.llm_fallback_model)
    return provider


def _create_primary(settings: Settings) -> LLMProvider:
    api_key = settings.llm_api_key.get_secret_value() if settings.llm_api_key else None
    if settings.llm_provider == "anthropic":
        from prpilot.llm.anthropic_provider import AnthropicProvider

        return AnthropicProvider(
            model=settings.llm_model,
            api_key=api_key,
            base_url=settings.llm_base_url,
            effort=settings.llm_effort,
            timeout_seconds=settings.llm_timeout_seconds,
            refusal_fallback=settings.llm_refusal_fallback,
        )
    if settings.llm_provider == "openai_compatible":
        from prpilot.llm.openai_compat import OpenAICompatibleProvider

        return OpenAICompatibleProvider(
            model=settings.llm_model,
            api_key=api_key,
            base_url=settings.llm_base_url,
            timeout_seconds=settings.llm_timeout_seconds,
            json_mode=settings.llm_json_mode,
            effort=settings.llm_effort,
        )
    raise ConfigurationError(
        f"LLM provider '{settings.llm_provider}' cannot be created from settings "
        "(the scripted provider must be injected by tests)."
    )
