"""Structured (schema-validated) completions on top of any LLMProvider."""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from prpilot.core.errors import LLMStructuredOutputError
from prpilot.llm.base import LLMProvider, LLMRequest, LLMResponse


@dataclass
class StructuredResult[T: BaseModel]:
    value: T
    responses: list[LLMResponse]


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Pydantic schema → strict JSON schema accepted by structured-output APIs.

    Inlines $refs, removes titles/defaults, marks every property required and forbids
    additional properties (required by Anthropic and OpenAI strict modes).
    """
    raw = model.model_json_schema()
    defs: dict[str, Any] = raw.pop("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                name = node["$ref"].split("/")[-1]
                return resolve(copy.deepcopy(defs[name]))
            out: dict[str, Any] = {}
            for key, value in node.items():
                if key in ("title", "default", "examples"):
                    continue
                if key == "properties" and isinstance(value, dict):
                    # Keys here are field names, not schema keywords: a field may be
                    # called "title" or "default" and must be kept.
                    out[key] = {name: resolve(sub) for name, sub in value.items()}
                    continue
                out[key] = resolve(value)
            if out.get("type") == "object" and "properties" in out:
                out["required"] = list(out["properties"].keys())
                out["additionalProperties"] = False
            return out
        if isinstance(node, list):
            return [resolve(item) for item in node]
        return node

    result: dict[str, Any] = resolve(raw)
    return result


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def extract_json(text: str) -> Any:
    """Parse JSON from a model reply, tolerating code fences and leading prose."""
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = _FENCE.sub("", stripped).strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        start = stripped.find("{")
        end = stripped.rfind("}")
        if start != -1 and end > start:
            return json.loads(stripped[start : end + 1])
        raise


async def complete_structured[T: BaseModel](
    provider: LLMProvider,
    *,
    system: str,
    user: str,
    schema: type[T],
    max_output_tokens: int,
    model: str | None = None,
) -> StructuredResult[T]:
    """Ask for JSON matching ``schema``; one repair attempt on invalid output."""
    json_schema = strict_json_schema(schema)
    request = LLMRequest(
        system=system,
        user=user,
        json_schema=json_schema,
        schema_name=schema.__name__,
        max_output_tokens=max_output_tokens,
        model=model,
    )
    responses: list[LLMResponse] = []
    response = await provider.complete(request)
    responses.append(response)
    error: str
    try:
        return StructuredResult(schema.model_validate(extract_json(response.text)), responses)
    except (json.JSONDecodeError, ValidationError) as exc:
        error = str(exc)[:2000]

    repair = LLMRequest(
        system=system,
        user=(
            user
            + "\n\nYour previous reply was not valid JSON for the required schema. "
            + f"Validation error:\n{error}\n\nReply again with ONLY a JSON object that "
            + f"matches this schema:\n{json.dumps(json_schema)}"
        ),
        json_schema=json_schema,
        schema_name=schema.__name__,
        max_output_tokens=max_output_tokens,
        model=model,
    )
    response = await provider.complete(repair)
    responses.append(response)
    try:
        return StructuredResult(schema.model_validate(extract_json(response.text)), responses)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise LLMStructuredOutputError(
            f"Model output did not match {schema.__name__} after repair attempt.",
            {"error": str(exc)[:500]},
        ) from exc
