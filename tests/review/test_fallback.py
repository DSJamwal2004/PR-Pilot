"""The optional fallback model and how reviews disclose it."""

from __future__ import annotations

from pathlib import Path

import pytest
from support.seeded import make_seeded_repo, scripted_responder

from prpilot.core.config import Settings
from prpilot.core.errors import LLMError, LLMRefusalError, LLMUnavailableError
from prpilot.llm import create_provider
from prpilot.llm.base import LLMRequest, LLMResponse
from prpilot.llm.fallback import FALLBACK_FOR, FallbackProvider
from prpilot.review.config import ReviewSettings
from prpilot.review.pipeline import ReviewPipeline
from prpilot.review.source import snapshot_from_local

REQUEST = LLMRequest(system="s", user="u")


class Inner:
    """Primary raises ``error`` (when set); every other model answers."""

    name = "inner"
    default_model = "big"

    def __init__(self, error: LLMError | None) -> None:
        self.error = error
        self.models: list[str] = []

    async def complete(self, request: LLMRequest) -> LLMResponse:
        model = request.model or self.default_model
        self.models.append(model)
        if model == "big" and self.error:
            raise self.error
        text = scripted_responder(request) if "JSON" in request.user else "ok"
        return LLMResponse(text=text, model=model, provider=self.name)


async def test_primary_answers_without_touching_the_fallback() -> None:
    inner = Inner(None)
    response = await FallbackProvider(inner, "small").complete(REQUEST)
    assert inner.models == ["big"]
    assert FALLBACK_FOR not in response.raw_meta


async def test_transient_error_uses_fallback_and_skips_primary_during_cooldown() -> None:
    now = 0.0
    inner = Inner(LLMUnavailableError("busy"))
    provider = FallbackProvider(inner, "small", cooldown_seconds=60, clock=lambda: now)
    first = await provider.complete(REQUEST)
    assert first.model == "small" and first.raw_meta[FALLBACK_FOR] == "big"
    await provider.complete(REQUEST)
    assert inner.models == ["big", "small", "small"]
    now, inner.error = 61.0, None
    assert (await provider.complete(REQUEST)).model == "big"


@pytest.mark.parametrize("error", [LLMError("auth failed"), LLMRefusalError("declined")])
async def test_permanent_errors_are_not_hidden(error: LLMError) -> None:
    inner = Inner(error)
    with pytest.raises(type(error)):
        await FallbackProvider(inner, "small").complete(REQUEST)
    assert inner.models == ["big"]


async def test_review_discloses_the_fallback_model(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, llm_provider="scripted")  # type: ignore[call-arg]
    provider = FallbackProvider(Inner(LLMUnavailableError("busy")), "small")
    snapshot = await snapshot_from_local(make_seeded_repo(tmp_path / "r"), "main", "feature")
    outcome = await ReviewPipeline(provider, settings, ReviewSettings()).run(snapshot)
    assert outcome.status == "completed"
    notes = [n for n in outcome.limitations if "fallback model small" in n]
    assert notes == ["big was unavailable; some steps used the fallback model small."]
    assert {c.model for c in outcome.llm_calls} == {"small"}


def test_create_provider_wraps_only_when_configured() -> None:
    def make(fallback: str | None) -> object:
        return create_provider(
            Settings(  # type: ignore[call-arg]
                _env_file=None,
                llm_provider="openai_compatible",
                llm_model="big",
                llm_api_key="k",
                llm_fallback_model=fallback,
            )
        )

    assert isinstance(make("small"), FallbackProvider)
    assert not isinstance(make(None), FallbackProvider)
    assert not isinstance(make(""), FallbackProvider)
