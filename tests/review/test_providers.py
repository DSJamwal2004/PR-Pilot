"""LLM provider adapters, exercised through the real SDK clients over a mocked HTTP transport.

These verify the exact request each adapter puts on the wire and how responses and errors are
mapped. No network access and no paid API usage.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import anthropic
import httpx
import httpx2  # the Anthropic SDK's HTTP stack
import openai
import pytest

from prpilot.core.config import Settings
from prpilot.core.errors import (
    TRANSIENT_LLM_ERRORS,
    ConfigurationError,
    LLMError,
    LLMRateLimitError,
    LLMRefusalError,
    LLMUnavailableError,
)
from prpilot.llm import create_provider
from prpilot.llm.anthropic_provider import AnthropicProvider
from prpilot.llm.base import LLMRequest
from prpilot.llm.openai_compat import OpenAICompatibleProvider

SCHEMA = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
    "additionalProperties": False,
}
REQUEST = LLMRequest(
    system="sys", user="usr", json_schema=SCHEMA, schema_name="verdict", max_output_tokens=900
)


def _transport(
    captured: list[httpx.Request], respond: Callable[[httpx.Request], httpx.Response]
) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return respond(request)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _anthropic(captured: list[Any], respond: Callable[[Any], Any], **kw: Any) -> AnthropicProvider:
    def handler(request: httpx2.Request) -> httpx2.Response:
        captured.append(request)
        status, payload = respond(request)
        return httpx2.Response(status, json=payload)

    client = anthropic.AsyncAnthropic(
        api_key="test-key", base_url="http://anthropic.test", max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
    )  # fmt: skip
    return AnthropicProvider(model="claude-opus-5-5", client=client, **kw)


def _message(
    stop_reason: str = "end_turn", text: str = '{"ok": true}', **extra: Any
) -> dict[str, Any]:
    return {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
        "content": [{"type": "text", "text": text}], "stop_reason": stop_reason,
        "stop_sequence": None, "usage": {"input_tokens": 120, "output_tokens": 15}, **extra,
    }  # fmt: skip


async def test_anthropic_request_shape_and_response_mapping() -> None:
    captured: list[httpx.Request] = []
    provider = _anthropic(captured, lambda r: (200, _message()))
    resp = await provider.complete(REQUEST)

    body = json.loads(captured[0].content)
    assert captured[0].url.path == "/v1/messages"
    assert captured[0].headers["anthropic-beta"] == "server-side-fallback-2026-07-01"
    assert body["fallbacks"] == "default"
    assert body["model"] == "claude-opus-5-5" and body["max_tokens"] == 900
    assert body["system"] == "sys"
    assert body["messages"] == [{"role": "user", "content": "usr"}]
    assert body["output_config"] == {
        "effort": "medium",
        "format": {"type": "json_schema", "schema": SCHEMA},
    }
    assert "tools" not in body  # the reviewer model is never given tools
    assert "thinking" not in body and "temperature" not in body
    assert resp.text == '{"ok": true}'
    assert (resp.input_tokens, resp.output_tokens, resp.provider) == (120, 15, "anthropic")


async def test_anthropic_without_fallback_uses_plain_messages_endpoint() -> None:
    captured: list[httpx.Request] = []
    provider = _anthropic(
        captured, lambda r: (200, _message()), refusal_fallback=False, effort=None
    )
    await provider.complete(LLMRequest(system="s", user="u"))
    body = json.loads(captured[0].content)
    assert "anthropic-beta" not in captured[0].headers
    assert "fallbacks" not in body and "output_config" not in body


async def test_anthropic_refusal_and_errors_are_typed() -> None:
    refusal = _message(
        stop_reason="refusal", text="", stop_details={"type": "refusal", "category": "cyber"}
    )
    provider = _anthropic([], lambda r: (200, refusal))
    with pytest.raises(LLMRefusalError):
        await provider.complete(REQUEST)

    err = {"type": "error", "error": {"type": "rate_limit_error", "message": "slow down"}}
    provider = _anthropic([], lambda r: (429, err))
    with pytest.raises(LLMRateLimitError):
        await provider.complete(REQUEST)

    err = {"type": "error", "error": {"type": "authentication_error", "message": "bad key"}}
    provider = _anthropic([], lambda r: (401, err))
    with pytest.raises(LLMError, match="authentication failed"):
        await provider.complete(REQUEST)


def _openai(
    captured: list[httpx.Request],
    respond: Callable[[httpx.Request], httpx.Response],
    json_mode: str = "json_schema",
) -> OpenAICompatibleProvider:
    client = openai.AsyncOpenAI(
        api_key="test-key", base_url="http://llm.test/v1", max_retries=0,
        http_client=_transport(captured, respond),
    )  # fmt: skip
    return OpenAICompatibleProvider(model="local-model", client=client, json_mode=json_mode)


def _completion(content: str | None = '{"ok": true}', refusal: str | None = None) -> dict[str, Any]:
    return {
        "id": "c1", "object": "chat.completion", "created": 0, "model": "local-model",
        "choices": [{
            "index": 0, "finish_reason": "stop",
            "message": {"role": "assistant", "content": content, "refusal": refusal},
        }],
        "usage": {"prompt_tokens": 50, "completion_tokens": 7, "total_tokens": 57},
    }  # fmt: skip


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        (
            "json_schema",
            {
                "type": "json_schema",
                "json_schema": {"name": "verdict", "schema": SCHEMA, "strict": True},
            },
        ),
        ("json_object", {"type": "json_object"}),
        ("none", None),
    ],
)
async def test_openai_compatible_request_shape(mode: str, expected: dict[str, Any] | None) -> None:
    captured: list[httpx.Request] = []
    provider = _openai(captured, lambda r: httpx.Response(200, json=_completion()), json_mode=mode)
    resp = await provider.complete(REQUEST)
    body = json.loads(captured[0].content)
    assert captured[0].url.path == "/v1/chat/completions"
    assert body["messages"] == [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "usr"},
    ]
    assert body.get("response_format") == expected
    assert "tools" not in body
    assert (resp.text, resp.input_tokens, resp.output_tokens) == ('{"ok": true}', 50, 7)


async def test_openai_compatible_refusal_and_errors() -> None:
    provider = _openai(
        [], lambda r: httpx.Response(200, json=_completion(content=None, refusal="no"))
    )
    with pytest.raises(LLMError, match="refused"):
        await provider.complete(REQUEST)
    provider = _openai([], lambda r: httpx.Response(429, json={"error": {"message": "slow"}}))
    with pytest.raises(LLMRateLimitError):
        await provider.complete(REQUEST)
    provider = _openai([], lambda r: httpx.Response(500, json={"error": {"message": "boom"}}))
    with pytest.raises(LLMError, match="500"):
        await provider.complete(REQUEST)


def test_create_provider_from_settings() -> None:
    base = {"_env_file": None, "llm_api_key": "k"}
    assert isinstance(create_provider(Settings(**base)), AnthropicProvider)  # type: ignore[arg-type]
    compat = Settings(
        **base, llm_provider="openai_compatible", llm_base_url="http://127.0.0.1:11434/v1"
    )  # type: ignore[arg-type]
    assert isinstance(create_provider(compat), OpenAICompatibleProvider)
    with pytest.raises(ConfigurationError):
        create_provider(Settings(**base, llm_provider="scripted"))  # type: ignore[arg-type]


# ------------------------------------------------------------ transient errors


@pytest.mark.parametrize("status", [500, 503])
async def test_openai_compatible_5xx_is_transient(status: int) -> None:
    provider = OpenAICompatibleProvider(
        model="m",
        client=openai.AsyncOpenAI(
            api_key="k",
            base_url="http://llm.test/v1",
            max_retries=0,
            http_client=_transport([], lambda r: httpx.Response(status, json={"error": "busy"})),
        ),
    )
    with pytest.raises(LLMUnavailableError):
        await provider.complete(REQUEST)


async def test_openai_compatible_unreachable_is_transient_but_bad_request_is_not() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    def client(respond: Callable[[httpx.Request], httpx.Response]) -> OpenAICompatibleProvider:
        sdk = openai.AsyncOpenAI(
            api_key="k",
            base_url="http://llm.test/v1",
            max_retries=0,
            http_client=_transport([], respond),
        )
        return OpenAICompatibleProvider(model="m", client=sdk)

    with pytest.raises(LLMUnavailableError):
        await client(refuse).complete(REQUEST)
    with pytest.raises(LLMError) as bad:
        await client(lambda r: httpx.Response(400, json={"error": "bad"})).complete(REQUEST)
    assert not isinstance(bad.value, TRANSIENT_LLM_ERRORS)


async def test_anthropic_overloaded_is_transient() -> None:
    provider = _anthropic(
        [],
        lambda r: (
            529,
            {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}},
        ),
    )
    with pytest.raises(LLMUnavailableError):
        await provider.complete(REQUEST)


GEMINI_429 = [
    {
        "error": {
            "code": 429,
            "message": "You exceeded your current quota.\nPlease retry in 28.49184438s.",
            "status": "RESOURCE_EXHAUSTED",
            "details": [
                {
                    "violations": [
                        {"quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"}
                    ]
                },
                {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "28s"},
            ],
        }
    }
]


def _rate_limited(
    replies: list[httpx.Response], waits: list[float]
) -> tuple[OpenAICompatibleProvider, list[httpx.Request]]:
    captured: list[httpx.Request] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    sdk = openai.AsyncOpenAI(
        api_key="k",
        base_url="http://llm.test/v1",
        max_retries=0,
        http_client=_transport(captured, lambda r: replies.pop(0)),
    )
    return OpenAICompatibleProvider(model="m", client=sdk, sleep=sleep), captured


async def test_waits_as_long_as_the_provider_asks_then_succeeds() -> None:
    ok = {"model": "m", "choices": [{"index": 0, "message": {"content": "{}"}}]}
    waits: list[float] = []
    provider, captured = _rate_limited(
        [httpx.Response(429, json=GEMINI_429), httpx.Response(200, json=ok)], waits
    )
    assert (await provider.complete(REQUEST)).text == "{}"
    assert len(captured) == 2 and waits == [pytest.approx(29.5, abs=0.5)]


async def test_rate_limit_waits_are_bounded_and_the_message_is_readable() -> None:
    waits: list[float] = []
    provider, captured = _rate_limited(
        [httpx.Response(429, json=GEMINI_429) for _ in range(5)], waits
    )
    with pytest.raises(LLMRateLimitError) as err:
        await provider.complete(REQUEST)
    assert len(captured) == 3 and len(waits) == 2
    assert err.value.message == "Provider rate limit: You exceeded your current quota."


async def test_daily_quota_is_not_waited_for() -> None:
    daily = json.loads(json.dumps(GEMINI_429).replace("PerMinute", "PerDay"))
    waits: list[float] = []
    provider, captured = _rate_limited([httpx.Response(429, json=daily)], waits)
    with pytest.raises(LLMRateLimitError):
        await provider.complete(REQUEST)
    assert waits == [] and len(captured) == 1


# ------------------------------------------------------------ reasoning effort


async def test_effort_is_sent_and_dropped_for_models_that_reject_it() -> None:
    captured: list[dict[str, Any]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        captured.append(body)
        if "reasoning_effort" in body and body["model"] == "plain":
            error = {"error": {"message": "Unrecognized argument: reasoning_effort"}}
            return httpx.Response(400, json=error)
        return httpx.Response(200, json=_completion())

    client = openai.AsyncOpenAI(
        api_key="k",
        base_url="http://llm.test/v1",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)),
        max_retries=0,
    )
    provider = OpenAICompatibleProvider(model="thinker", client=client, effort="max")
    await provider.complete(REQUEST)
    assert captured[-1]["reasoning_effort"] == "high"

    for _ in range(2):  # rejected once, then remembered
        await provider.complete(replace(REQUEST, model="plain"))
    assert ["reasoning_effort" in c for c in captured[1:]] == [True, False, False]


def test_effort_setting_reaches_openai_compatible_providers() -> None:
    settings = Settings(_env_file=None, llm_provider="openai_compatible", llm_effort="high")  # type: ignore[call-arg]
    provider = create_provider(settings)
    assert isinstance(provider, OpenAICompatibleProvider) and provider.effort == "high"


async def test_thinking_tokens_reported_only_in_the_total_are_counted() -> None:
    reply = _completion()
    reply["usage"] = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 215}
    result = await _openai([], lambda r: httpx.Response(200, json=reply)).complete(REQUEST)
    assert (result.input_tokens, result.output_tokens) == (10, 205)
