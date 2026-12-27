"""Optional second model for when the primary one is overloaded or rate limited.

Only transient errors trigger it. Refusals, bad requests and authentication errors are
raised unchanged: another model would hide a problem the operator needs to see. Every
response produced by the fallback is marked, so the review can disclose it.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import replace

import structlog

from prpilot.core.errors import TRANSIENT_LLM_ERRORS
from prpilot.llm.base import LLMProvider, LLMRequest, LLMResponse

logger = structlog.get_logger(__name__)

FALLBACK_FOR = "fallback_for"  # LLMResponse.raw_meta key: the model that was unavailable


class FallbackProvider:
    """Wraps a provider and re-sends a request to ``fallback_model`` on transient errors."""

    def __init__(
        self,
        inner: LLMProvider,
        fallback_model: str,
        cooldown_seconds: float = 300.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.inner = inner
        self.name = inner.name
        self.default_model = inner.default_model
        self.fallback_model = fallback_model
        self.cooldown_seconds = cooldown_seconds
        self._clock = clock
        self._unavailable_until: dict[str, float] = {}

    async def complete(self, request: LLMRequest) -> LLMResponse:
        model = request.model or self.default_model
        if model == self.fallback_model:
            return await self.inner.complete(request)
        # After a failure, skip the primary for a while instead of waiting on it every call.
        if self._clock() >= self._unavailable_until.get(model, float("-inf")):
            try:
                return await self.inner.complete(request)
            except TRANSIENT_LLM_ERRORS as exc:
                self._unavailable_until[model] = self._clock() + self.cooldown_seconds
                logger.warning(
                    "llm.fallback", model=model, fallback=self.fallback_model, error=exc.message
                )
        response = await self.inner.complete(replace(request, model=self.fallback_model))
        response.raw_meta[FALLBACK_FOR] = model
        return response
