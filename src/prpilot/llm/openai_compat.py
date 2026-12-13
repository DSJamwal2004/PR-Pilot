"""OpenAI-compatible Chat Completions provider.

Covers OpenAI, Google Gemini (OpenAI-compatible endpoint), Ollama, vLLM, LM Studio and
OpenRouter by pointing ``base_url`` at the respective server.
"""

from __future__ import annotations

import time
from typing import Any

import openai

from prpilot.core.errors import LLMError, LLMRateLimitError, LLMTimeoutError
from prpilot.llm.base import LLMRequest, LLMResponse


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
        client: openai.AsyncOpenAI | None = None,
    ) -> None:
        self.default_model = model
        self.json_mode = json_mode
        self._client = client or openai.AsyncOpenAI(
            # Local servers (Ollama) accept any key; the SDK requires a non-empty one.
            api_key=api_key or "not-needed",
            base_url=base_url,
            timeout=timeout_seconds,
            max_retries=3,
        )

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
            completion: Any = await self._client.chat.completions.create(**params)
        except openai.RateLimitError as exc:
            raise LLMRateLimitError(f"Provider rate limit: {exc}") from exc
        except openai.APITimeoutError as exc:
            raise LLMTimeoutError("LLM request timed out.") from exc
        except openai.AuthenticationError as exc:
            raise LLMError("LLM authentication failed (check PRPILOT_LLM_API_KEY).") from exc
        except openai.APIStatusError as exc:
            raise LLMError(f"LLM API error {exc.status_code}: {exc.message}") from exc
        except openai.APIConnectionError as exc:
            raise LLMError(f"Could not reach LLM endpoint: {exc}") from exc
        latency_ms = int((time.monotonic() - started) * 1000)

        if not completion.choices:
            raise LLMError("LLM returned no choices.")
        choice = completion.choices[0]
        refusal = getattr(choice.message, "refusal", None)
        if refusal:
            raise LLMError(f"Model refused: {refusal}")
        usage = getattr(completion, "usage", None)
        return LLMResponse(
            text=choice.message.content or "",
            model=str(getattr(completion, "model", model)),
            provider=self.name,
            input_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
            output_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
            latency_ms=latency_ms,
            stop_reason=getattr(choice, "finish_reason", None),
        )
