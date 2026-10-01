import pytest
from pydantic import BaseModel

from prpilot.agent.llm import FakeLLMGateway


class DummySchema(BaseModel):
    value: str


@pytest.mark.asyncio
async def test_fake_llm_gateway_structured():
    gateway = FakeLLMGateway()

    # Queue a response
    mock_response = DummySchema(value="hello")
    gateway.queue_structured_response(DummySchema, mock_response)

    # Retrieve it
    result = await gateway.generate_structured("prompt", DummySchema)

    assert result == mock_response
    assert result.value == "hello"


@pytest.mark.asyncio
async def test_fake_llm_gateway_structured_missing():
    gateway = FakeLLMGateway()

    with pytest.raises(ValueError, match="No fake response queued"):
        await gateway.generate_structured("prompt", DummySchema)


@pytest.mark.asyncio
async def test_fake_llm_gateway_text():
    gateway = FakeLLMGateway()

    gateway.queue_text_response("mocked text")

    result = await gateway.generate_text("prompt")
    assert result == "mocked text"

    # Defaults to a fake string if empty
    result2 = await gateway.generate_text("prompt")
    assert result2 == "fake text response"
