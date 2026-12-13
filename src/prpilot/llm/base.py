"""Provider-neutral LLM interface used by the review engine.

The review engine never gives the model tools: every call is "system + user text in,
JSON text out". Providers only need to implement :meth:`LLMProvider.complete`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class LLMRequest:
    """A single completion request."""

    system: str
    user: str
    json_schema: dict[str, Any] | None = None
    schema_name: str = "response"
    max_output_tokens: int = 16000
    model: str | None = None  # override the provider's default model


@dataclass
class LLMResponse:
    """Normalised completion result."""

    text: str
    model: str
    provider: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    stop_reason: str | None = None
    raw_meta: dict[str, Any] = field(default_factory=dict)


class LLMProvider(Protocol):
    """Minimal provider contract."""

    name: str
    default_model: str

    async def complete(self, request: LLMRequest) -> LLMResponse:
        """Run one completion. Raises prpilot.core.errors.LLMError subclasses on failure."""
        ...
