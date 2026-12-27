"""Anthropic Messages API provider (official SDK)."""

from __future__ import annotations

import time
from typing import Any

import anthropic

from prpilot.core.errors import (
    LLMError,
    LLMRateLimitError,
    LLMRefusalError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from prpilot.llm.base import LLMRequest, LLMResponse

_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicProvider:
    """Calls Claude through the Messages API with JSON-schema structured output."""

    name = "anthropic"

    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        base_url: str | None = None,
        effort: str | None = "medium",
        timeout_seconds: float = 300.0,
        refusal_fallback: bool = True,
        client: anthropic.AsyncAnthropic | None = None,
    ) -> None:
        self.default_model = model
        self.effort = effort
        self.refusal_fallback = refusal_fallback
        kwargs: dict[str, Any] = {"timeout": timeout_seconds, "max_retries": 3}
        if api_key:
            kwargs["api_key"] = api_key
        if base_url:
            kwargs["base_url"] = base_url
        self._client = client or anthropic.AsyncAnthropic(**kwargs)

    async def complete(self, request: LLMRequest) -> LLMResponse:
        model = request.model or self.default_model
        output_config: dict[str, Any] = {}
        if self.effort:
            output_config["effort"] = self.effort
        if request.json_schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": request.json_schema}

        params: dict[str, Any] = {
            "model": model,
            "max_tokens": request.max_output_tokens,
            "system": request.system,
            "messages": [{"role": "user", "content": request.user}],
        }
        if output_config:
            params["output_config"] = output_config

        started = time.monotonic()
        try:
            if self.refusal_fallback:
                message: Any = await self._client.beta.messages.create(
                    betas=[_FALLBACK_BETA], fallbacks="default", **params
                )
            else:
                message = await self._client.messages.create(**params)
        except anthropic.RateLimitError as exc:
            raise LLMRateLimitError(f"Anthropic rate limit: {exc.message}") from exc
        except anthropic.APITimeoutError as exc:
            raise LLMTimeoutError("Anthropic request timed out.") from exc
        except anthropic.AuthenticationError as exc:
            raise LLMError("Anthropic authentication failed (check PRPILOT_LLM_API_KEY).") from exc
        except anthropic.BadRequestError as exc:
            raise LLMError(f"Anthropic rejected the request: {exc.message}") from exc
        except anthropic.APIStatusError as exc:
            # 5xx (e.g. 503 "high demand", 529 overloaded) is the provider's problem, not ours.
            error = LLMUnavailableError if exc.status_code >= 500 else LLMError
            raise error(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMUnavailableError(f"Could not reach Anthropic API: {exc}") from exc
        latency_ms = int((time.monotonic() - started) * 1000)

        if message.stop_reason == "refusal":
            details = getattr(message, "stop_details", None)
            category = getattr(details, "category", None) if details else None
            raise LLMRefusalError(
                "The model declined to complete the review request.",
                {"category": category},
            )

        text = "".join(
            block.text for block in message.content if getattr(block, "type", None) == "text"
        )
        usage = message.usage
        return LLMResponse(
            text=text,
            model=str(message.model),
            provider=self.name,
            input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
            output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
            latency_ms=latency_ms,
            stop_reason=message.stop_reason,
            raw_meta={"request_id": getattr(message, "_request_id", None)},
        )
