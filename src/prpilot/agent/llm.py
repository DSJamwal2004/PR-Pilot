"""LLM abstraction for the agent workflow."""

from abc import ABC, abstractmethod
from typing import Any, TypeVar

from pydantic import BaseModel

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
