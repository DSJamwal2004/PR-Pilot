"""LLM abstraction for the agent workflow."""

import asyncio
import os
from abc import ABC, abstractmethod
from typing import Any, TypeVar

from pydantic import BaseModel

from prpilot.mcp.gateway import ToolGateway
from prpilot.mcp.models import Principal, ToolContext

T = TypeVar("T", bound=BaseModel)


class LLMGateway(ABC):
    """Abstract interface for LLM operations.

    This provides a provider-agnostic interface to structured model outputs,
    preventing direct coupling of the agent business logic to specific providers
    like OpenAI or Anthropic.
    """

    @abstractmethod
    async def generate_structured(
        self, prompt: str, schema: type[T], temperature: float = 0.0, **kwargs: Any
    ) -> T:
        """Generate structured output conforming to the provided Pydantic schema."""
        pass

    @abstractmethod
    async def generate_text(self, prompt: str, temperature: float = 0.0, **kwargs: Any) -> str:
        """Generate unstructured text output."""
        pass

    @abstractmethod
    async def generate_implementation(
        self,
        issue_title: str,
        issue_body: str,
        tool_gateway: ToolGateway,
        context: ToolContext,
    ) -> dict[str, Any]:
        """Generate and apply code modifications based on the issue."""
        pass


class FakeLLMGateway(LLMGateway):
    """Fake deterministic LLM gateway for testing."""

    def __init__(self) -> None:
        self.responses: dict[type[BaseModel], BaseModel] = {}
        self.text_responses: list[str] = []

    def queue_structured_response(self, schema: type[T], response: T) -> None:
        """Queue a pre-defined structured response for a schema."""
        self.responses[schema] = response

    def queue_text_response(self, text: str) -> None:
        """Queue a pre-defined text response."""
        self.text_responses.append(text)

    async def generate_structured(
        self, prompt: str, schema: type[T], temperature: float = 0.0, **kwargs: Any
    ) -> T:
        if schema in self.responses:
            return self.responses[schema]  # type: ignore
        raise ValueError(f"No fake response queued for schema {schema.__name__}")

    async def generate_text(self, prompt: str, temperature: float = 0.0, **kwargs: Any) -> str:
        if self.text_responses:
            return self.text_responses.pop(0)
        return "fake text response"

    async def generate_implementation(
        self,
        issue_title: str,
        issue_body: str,
        tool_gateway: ToolGateway,
        context: ToolContext,
    ) -> dict[str, Any]:
        return {
            "token_usage": 0,
            "cost": 0.0,
            "provider": "deterministic",
            "model": "fake-llm",
            "tool_calls": 0,
        }


class LiveGeminiGateway(LLMGateway):
    """Live implementation using the Google Gemini API."""

    def __init__(self, api_key: str | None = None) -> None:

        self.api_key = api_key or os.environ.get("GEMINI_API_KEY")
        if not self.api_key:
            raise ValueError(
                "configuration_error: Live evaluation mode requested but GEMINI_API_KEY is missing."
            )
        self.model = os.environ.get("PRPILOT_GEMINI_MODEL", "gemini-3.5-flash")

    async def generate_structured(
        self, prompt: str, schema: type, temperature: float = 0.0, **kwargs: Any
    ) -> Any:
        raise NotImplementedError("Live structured generation not implemented in basic prototype.")

    async def generate_text(self, prompt: str, temperature: float = 0.0, **kwargs: Any) -> str:
        raise NotImplementedError("Live text generation not implemented in basic prototype.")

    async def generate_implementation(
        self,
        issue_title: str,
        issue_body: str,
        tool_gateway: Any,
        context: Any,
    ) -> dict[str, Any]:
        try:
            import httpx
        except ImportError:
            raise ImportError("The 'httpx' package is required for LiveGeminiGateway.")

        ls_res = await tool_gateway.invoke(
            Principal.LLM_AGENT, "fs.list_dir", {"path": "."}, context
        )
        files_content = ""
        if ls_res.ok and isinstance(ls_res.data, list):
            for file_info in ls_res.data:
                if (
                    isinstance(file_info, dict)
                    and file_info.get("type") == "file"
                    and file_info.get("name", "").endswith(".py")
                ):
                    read_res = await tool_gateway.invoke(
                        Principal.LLM_AGENT, "fs.read_file", {"path": file_info["name"]}, context
                    )
                    if read_res.ok and isinstance(read_res.data, str):
                        files_content += f"\n--- {file_info['name']} ---\n{read_res.data}\n"

        prompt = (
            "You are an autonomous coding agent.\n"
            f"Issue Title: {issue_title}\n"
            f"Issue Body: {issue_body}\n\n"
            f"Context Files:\n{files_content}\n\n"
            "Your task is to fix the issue described.\n"
            "Carefully examine the existing file contents and signatures above.\n"
            "Preserve all existing function signatures, type hints, docstrings, and validations.\n"
            "Only edit the code necessary to resolve the reported defect.\n"
            "You must output the complete updated content of the single file "
            "that needs to be modified.\n"
            'Return a JSON object with two keys: "path" (the filename) '
            'and "content" (the full new content).\n'
            "Only output valid JSON. No markdown formatting, no code blocks, just raw JSON.\n"
        )
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        )
        headers = {
            "x-goog-api-key": str(self.api_key),
            "Content-Type": "application/json",
        }
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"},
        }

        max_attempts = 4
        backoff_seconds = 2.0
        response = None

        async with httpx.AsyncClient() as client:
            for attempt in range(max_attempts):
                try:
                    response = await client.post(url, headers=headers, json=payload, timeout=60.0)
                except httpx.TimeoutException:
                    if attempt == max_attempts - 1:
                        raise RuntimeError("timeout_error")
                    await asyncio.sleep(backoff_seconds)
                    backoff_seconds *= 2
                    continue
                except httpx.RequestError as e:
                    if attempt == max_attempts - 1:
                        raise RuntimeError(f"network_error: {e}")
                    await asyncio.sleep(backoff_seconds)
                    backoff_seconds *= 2
                    continue

                if response.status_code in (429, 503):
                    if attempt < max_attempts - 1:
                        await asyncio.sleep(backoff_seconds)
                        backoff_seconds *= 2
                        continue
                    if response.status_code == 429:
                        raise RuntimeError(f"rate_limit_error: HTTP {response.status_code}")
                    raise RuntimeError(f"provider_error: HTTP {response.status_code}")

                break

        if response is None:
            raise RuntimeError("network_error: no response received")

        if response.status_code in (401, 403):
            raise RuntimeError(f"authentication_error: HTTP {response.status_code}")
        if response.status_code >= 500:
            raise RuntimeError(f"provider_error: HTTP {response.status_code}")
        if response.status_code != 200:
            raise RuntimeError(f"provider_error: HTTP {response.status_code} - {response.text}")

        try:
            data = response.json()
        except ValueError:
            raise RuntimeError("malformed_response: invalid JSON")

        candidates = data.get("candidates", [])
        if not candidates:
            raise RuntimeError("malformed_response: no candidates in response")

        parts = candidates[0].get("content", {}).get("parts", [])
        if not parts:
            raise RuntimeError("malformed_response: no parts in response")

        result_text = parts[0].get("text", "")
        if not result_text:
            raise RuntimeError("malformed_response: empty text in response")

        result_text = result_text.strip()
        if result_text.startswith("```"):
            lines = result_text.splitlines()
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines[-1].startswith("```"):
                lines = lines[:-1]
            result_text = "\n".join(lines).strip()

        usage = data.get("usageMetadata", {})
        token_usage = usage.get("totalTokenCount", 0)
        prompt_tokens = usage.get("promptTokenCount", 0)
        candidate_tokens = usage.get("candidatesTokenCount", 0)
        thought_tokens = usage.get("thoughtsTokenCount", 0)

        import json

        tool_calls = 0
        try:
            edit_cmd = json.loads(result_text)
            await tool_gateway.invoke(Principal.LLM_AGENT, "fs.edit_file", edit_cmd, context)
            tool_calls = 1
        except Exception as e:
            raise RuntimeError(
                f"Failed to parse LLM response: {e}. Output was: {result_text}"
            ) from e

        return {
            "token_usage": token_usage,
            "prompt_tokens": prompt_tokens,
            "candidate_tokens": candidate_tokens,
            "thought_tokens": thought_tokens,
            "cost": 0.0,
            "provider": "google",
            "model": self.model,
            "tool_calls": tool_calls,
        }
