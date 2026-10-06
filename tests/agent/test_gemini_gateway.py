import json
import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from prpilot.agent.llm import LiveGeminiGateway
from prpilot.mcp.models import ToolContext


@pytest.fixture
def mock_tool_gateway():
    gateway = AsyncMock()
    # Mock fs.list_dir
    list_res = MagicMock()
    list_res.ok = True
    list_res.data = [{"name": "test.py", "type": "file"}]

    # Mock fs.read_file
    read_res = MagicMock()
    read_res.ok = True
    read_res.data = "print('hello')"

    # Mock fs.edit_file
    edit_res = MagicMock()
    edit_res.ok = True

    async def mock_invoke(principal, tool_name, args, context):
        if tool_name == "fs.list_dir":
            return list_res
        elif tool_name == "fs.read_file":
            return read_res
        elif tool_name == "fs.edit_file":
            return edit_res

    gateway.invoke.side_effect = mock_invoke
    return gateway


@pytest.fixture
def mock_context():
    return ToolContext(
        workspace_dir="/tmp/workspace",
        workspace_root="/tmp/workspace",
        run_id="run-1",
        job_id="job-1",
    )


@pytest.mark.asyncio
async def test_api_key_from_env():
    """Test x-goog-api-key is taken from environment configuration."""
    with patch.dict(os.environ, {"GEMINI_API_KEY": "fake_key"}):
        gateway = LiveGeminiGateway()
        assert gateway.api_key == "fake_key"


@pytest.mark.asyncio
async def test_missing_api_key():
    """Test missing API key raises configuration_error."""
    with patch.dict(os.environ, {}, clear=True):
        with pytest.raises(ValueError, match="configuration_error"):
            LiveGeminiGateway()


@pytest.mark.asyncio
async def test_gemini_request_url_and_success_normalization(mock_tool_gateway, mock_context):
    """Test URL construction and response normalization."""
    env_vars = {"GEMINI_API_KEY": "fake_key", "PRPILOT_GEMINI_MODEL": "gemini-3.1-pro"}
    with patch.dict(os.environ, env_vars):
        gateway = LiveGeminiGateway()

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"text": json.dumps({"path": "test.py", "content": "new content"})}
                        ]
                    }
                }
            ],
            "usageMetadata": {
                "totalTokenCount": 123,
                "promptTokenCount": 50,
                "candidatesTokenCount": 40,
                "thoughtsTokenCount": 33,
            },
        }

        with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
            mock_post.return_value = mock_response

            result = await gateway.generate_implementation(
                "Title", "Body", mock_tool_gateway, mock_context
            )

            # Check URL
            mock_post.assert_called_once()
            args, kwargs = mock_post.call_args
            assert (
                args[0]
                == "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.1-pro:generateContent"
            )

            # Check headers
            headers = kwargs.get("headers", {})
            assert headers.get("x-goog-api-key") == "fake_key"

            # Check result metrics
            assert result["token_usage"] == 123
            assert result["prompt_tokens"] == 50
            assert result["candidate_tokens"] == 40
            assert result["thought_tokens"] == 33
            assert result["provider"] == "google"
            assert result["tool_calls"] == 1
            assert result["cost"] == 0.0


@pytest.mark.asyncio
async def test_401_mapped_to_authentication_error(mock_tool_gateway, mock_context):
    """Test 401 is mapped to authentication_error."""
    with patch.dict(os.environ, {"GEMINI_API_KEY": "fake_key"}):
        gateway = LiveGeminiGateway()
        mock_response = MagicMock()
        mock_response.status_code = 401

        with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
            mock_post.return_value = mock_response
            with pytest.raises(RuntimeError, match="authentication_error"):
                await gateway.generate_implementation("T", "B", mock_tool_gateway, mock_context)


@pytest.mark.asyncio
async def test_429_mapped_to_rate_limit_error(mock_tool_gateway, mock_context):
    """Test 429 is mapped to rate_limit_error."""
    with patch.dict(os.environ, {"GEMINI_API_KEY": "fake_key"}):
        gateway = LiveGeminiGateway()
        mock_response = MagicMock()
        mock_response.status_code = 429

        with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
            mock_post.return_value = mock_response
            with pytest.raises(RuntimeError, match="rate_limit_error"):
                await gateway.generate_implementation("T", "B", mock_tool_gateway, mock_context)


@pytest.mark.asyncio
async def test_provider_failures(mock_tool_gateway, mock_context):
    """Test provider failures propagate correctly."""
    with patch.dict(os.environ, {"GEMINI_API_KEY": "fake_key"}):
        gateway = LiveGeminiGateway()
        mock_response = MagicMock()
        mock_response.status_code = 503

        with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
            mock_post.return_value = mock_response
            with pytest.raises(RuntimeError, match="provider_error"):
                await gateway.generate_implementation("T", "B", mock_tool_gateway, mock_context)


@pytest.mark.asyncio
async def test_missing_candidates(mock_tool_gateway, mock_context):
    """Test missing candidates/content/parts are handled."""
    with patch.dict(os.environ, {"GEMINI_API_KEY": "fake_key"}):
        gateway = LiveGeminiGateway()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"candidates": []}

        with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
            mock_post.return_value = mock_response
            with pytest.raises(RuntimeError, match="malformed_response"):
                await gateway.generate_implementation("T", "B", mock_tool_gateway, mock_context)
