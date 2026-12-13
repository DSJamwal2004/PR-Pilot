"""Deterministic provider for automated tests.

This provider is refused in production (see Settings.validate_runtime). It never pretends
to review code: callers must supply the exact responses, which keeps tests honest about
what they exercise (pipeline mechanics, not model quality).
"""

from __future__ import annotations

from collections.abc import Callable

from prpilot.core.errors import LLMError
from prpilot.llm.base import LLMRequest, LLMResponse

Responder = Callable[[LLMRequest], str]


class ScriptedProvider:
    """Returns responses produced by a responder function (or a fixed queue)."""

    name = "scripted"

    def __init__(
        self, responder: Responder | None = None, responses: list[str] | None = None
    ) -> None:
        self.default_model = "scripted"
        self._responder = responder
        self._queue = list(responses or [])
        self.requests: list[LLMRequest] = []

    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        if self._responder is not None:
            text = self._responder(request)
        elif self._queue:
            text = self._queue.pop(0)
        else:
            raise LLMError("ScriptedProvider has no response for this request.")
        return LLMResponse(
            text=text,
            model="scripted",
            provider=self.name,
            input_tokens=len(request.system + request.user) // 4,
            output_tokens=len(text) // 4,
        )
