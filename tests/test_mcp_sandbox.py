from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from prpilot.mcp.gateway import ToolGateway
from prpilot.mcp.models import Principal, ToolContext, ToolDefinition, ToolTier
from prpilot.mcp.policy import PolicyEngine
from prpilot.mcp.registry import ToolRegistry
from prpilot.mcp.tools.sandbox import SandboxTools
from prpilot.sandbox.models import ExecResult, SandboxProfile


@pytest.fixture
def sandbox_tools() -> SandboxTools:
    profile = SandboxProfile(image="python:3.12")
    return SandboxTools(profile)


@pytest.fixture
def policy_engine() -> PolicyEngine:
    return PolicyEngine()


@pytest.fixture
def registry() -> ToolRegistry:
    return ToolRegistry()


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "workspace"
    ws.mkdir()
    return ws


@pytest.mark.asyncio
async def test_sandbox_run_command_allowed(
    registry: ToolRegistry,
    policy_engine: PolicyEngine,
    sandbox_tools: SandboxTools,
    workspace: Path,
):
    tool = ToolDefinition(
        name="sandbox.run_command",
        description="Run command",
        schema_params={"argv": "list"},
        tier=ToolTier.EXEC_SANDBOX,
        llm_exposed=True,
        handler=sandbox_tools.run_command,
    )
    registry.register(tool)
    gateway = ToolGateway(registry, policy_engine)
    context = ToolContext(run_id="1", workspace_root=str(workspace))

    mock_exec_result = ExecResult(
        exit_code=0, stdout="success", stderr="", timed_out=False, oom_killed=False
    )

    with patch("prpilot.mcp.tools.sandbox.SandboxExecutor.run", new_callable=AsyncMock) as mock_run:
        mock_run.return_value = mock_exec_result

        result = await gateway.invoke(
            principal=Principal.LLM_AGENT,
            tool_name="sandbox.run_command",
            args={"argv": ["python", "--version"]},
            context=context,
        )

        assert result.ok is True

        import json

        data = json.loads(result.data)
        assert data["exit_code"] == 0
        assert data["stdout"] == "success"
        mock_run.assert_called_once()


@pytest.mark.asyncio
async def test_sandbox_run_command_denied_allowlist(
    registry: ToolRegistry,
    policy_engine: PolicyEngine,
    sandbox_tools: SandboxTools,
    workspace: Path,
):
    tool = ToolDefinition(
        name="sandbox.run_command",
        description="Run command",
        schema_params={"argv": "list"},
        tier=ToolTier.EXEC_SANDBOX,
        llm_exposed=True,
        handler=sandbox_tools.run_command,
    )
    registry.register(tool)
    gateway = ToolGateway(registry, policy_engine)
    context = ToolContext(run_id="1", workspace_root=str(workspace))

    result = await gateway.invoke(
        principal=Principal.LLM_AGENT,
        tool_name="sandbox.run_command",
        args={"argv": ["curl", "http://evil.com"]},
        context=context,
    )

    assert result.ok is False
    assert "not in allowlist" in result.error
