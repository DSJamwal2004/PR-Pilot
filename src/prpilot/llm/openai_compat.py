"""OpenAI-compatible Chat Completions provider.

Covers OpenAI, Google Gemini (OpenAI-compatible endpoint), Ollama, vLLM, LM Studio and
OpenRouter by pointing ``base_url`` at the respective server.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any

import openai
import structlog

from prpilot.core.errors import LLMError, LLMRateLimitError, LLMTimeoutError, LLMUnavailableError
from prpilot.llm.base import LLMRequest, LLMResponse

logger = structlog.get_logger(__name__)

MAX_RATE_LIMIT_WAITS = 2
MAX_RATE_LIMIT_WAIT_SECONDS = 65.0  # long enough for a per-minute quota to reset

# Gemini puts the wait in the error body, not in a Retry-After header, so the SDK's own
# short backoff gives up before a per-minute quota resets.
_RETRY_DELAY = re.compile(r"retryDelay\W+(\d+(?:\.\d+)?)s|retry in (\d+(?:\.\d+)?)\s*s", re.I)
_EFFORT_REJECTED = re.compile(r"reasoning|thinking", re.I)
_DAILY_QUOTA = re.compile(r"per[ _-]?day", re.I)
_ERROR_MESSAGE = re.compile(r"""['"]message['"]:\s*(['"])(.+?)\1\s*[,}]""", re.S)


def rate_limit_wait(error_text: str) -> float | None:
    """Seconds the provider asked us to wait, or None when waiting would not help."""
    match = _RETRY_DELAY.search(error_text)
    if match is None or _DAILY_QUOTA.search(error_text):
        return None
    seconds = float(match.group(1) or match.group(2)) + 1.0
    return seconds if seconds <= MAX_RATE_LIMIT_WAIT_SECONDS else None


def short_message(error_text: str) -> str:
    """The provider's own message without the surrounding JSON (shown to users)."""
    match = _ERROR_MESSAGE.search(error_text)
    text = match.group(2) if match else error_text
    return text.replace("\\n", "\n").splitlines()[0][:300] if text else "no details"


class OpenAICompatibleProvider:
    """Calls any server implementing the OpenAI Chat Completions API."""

    name = "openai_compatible"

    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout_seconds: float = 300.0,
        json_mode: str = "json_schema",
        effort: str | None = None,
        client: openai.AsyncOpenAI | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.default_model = model
        self.json_mode = json_mode
        # This API has no level above "high".
        self.effort = "high" if effort in ("xhigh", "max") else effort
        self._no_effort: set[str] = set()  # models that rejected the parameter
        self._sleep = sleep
        self._client = client or openai.AsyncOpenAI(
            # Local servers (Ollama) accept any key; the SDK requires a non-empty one.
            api_key=api_key or "not-needed",
            base_url=base_url,
            timeout=timeout_seconds,
            max_retries=3,
        )

    async def _create(self, params: dict[str, Any]) -> Any:
        waits = 0
        while True:
            if params["model"] in self._no_effort:
                params.pop("reasoning_effort", None)
            try:
                return await self._client.chat.completions.create(**params)
            except openai.BadRequestError as exc:
                # Models that cannot reason (many local ones) reject the parameter.
                if "reasoning_effort" not in params or not _EFFORT_REJECTED.search(str(exc)):
                    raise
                self._no_effort.add(params["model"])
                logger.info("llm.effort_unsupported", model=params["model"])
            except openai.RateLimitError as exc:
                delay = rate_limit_wait(str(exc))
                if delay is None or waits >= MAX_RATE_LIMIT_WAITS:
                    raise
                waits += 1
                logger.info("llm.rate_limited", wait_seconds=round(delay, 1), attempt=waits)
                await self._sleep(delay)

    async def complete(self, request: LLMRequest) -> LLMResponse:
        model = request.model or self.default_model
        params: dict[str, Any] = {
            "model": model,
            "max_tokens": request.max_output_tokens,
            "messages": [
                {"role": "system", "content": request.system},
                {"role": "user", "content": request.user},
            ],
        }
        if self.effort:
            params["reasoning_effort"] = self.effort
        if request.json_schema is not None:
            if self.json_mode == "json_schema":
                params["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": request.schema_name,
                        "schema": request.json_schema,
                        "strict": True,
                    },
                }
            elif self.json_mode == "json_object":
                params["response_format"] = {"type": "json_object"}

        started = time.monotonic()
        try:
            completion: Any = await self._create(params)
        except openai.RateLimitError as exc:
            raise LLMRateLimitError(f"Provider rate limit: {short_message(str(exc))}") from exc
        except openai.APITimeoutError as exc:
            raise LLMTimeoutError("LLM request timed out.") from exc
        except openai.AuthenticationError as exc:
            raise LLMError("LLM authentication failed (check PRPILOT_LLM_API_KEY).") from exc
        except openai.APIStatusError as exc:
            # 5xx (e.g. 503 "high demand", 529 overloaded) is the provider's problem, not ours.
            error = LLMUnavailableError if exc.status_code >= 500 else LLMError
            raise error(f"LLM API error {exc.status_code}: {short_message(exc.message)}") from exc
        except openai.APIConnectionError as exc:
            raise LLMUnavailableError(f"Could not reach LLM endpoint: {exc}") from exc
        latency_ms = int((time.monotonic() - started) * 1000)

        if not completion.choices:
            raise LLMError("LLM returned no choices.")
        choice = completion.choices[0]
        refusal = getattr(choice.message, "refusal", None)
        if refusal:
            raise LLMError(f"Model refused: {refusal}")
        usage = getattr(completion, "usage", None)
        prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
        completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
        # Gemini counts thinking tokens (billed as output) only in the total.
        total_tokens = int(getattr(usage, "total_tokens", 0) or 0)
        return LLMResponse(
            text=choice.message.content or "",
            model=str(getattr(completion, "model", model)),
            provider=self.name,
            input_tokens=prompt_tokens,
            output_tokens=max(completion_tokens, total_tokens - prompt_tokens),
            latency_ms=latency_ms,
            stop_reason=getattr(choice, "finish_reason", None),
        )
