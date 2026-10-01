from pathlib import Path

import pytest

from prpilot.mcp.gateway import ToolGateway
from prpilot.mcp.models import Principal, ToolContext, ToolDefinition, ToolResult, ToolTier
from prpilot.mcp.policy import PolicyDenialError, PolicyEngine
from prpilot.mcp.registry import ToolRegistry
from prpilot.mcp.tools.filesystem import FilesystemTools


@pytest.fixture
def policy_engine() -> PolicyEngine:
    return PolicyEngine()


@pytest.fixture
def registry() -> ToolRegistry:
    return ToolRegistry()


@pytest.fixture
def fs_tools(policy_engine: PolicyEngine) -> FilesystemTools:
    return FilesystemTools(policy_engine)


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "workspace"
    ws.mkdir()
    (ws / "hello.txt").write_text("world", encoding="utf-8")
    (ws / ".env").write_text("SECRET=123", encoding="utf-8")
    return ws


def test_policy_engine_default_deny(policy_engine: PolicyEngine):
    tool = ToolDefinition(
        name="test",
        description="test",
        schema_params={},
        tier=ToolTier.EXTERNAL_WRITE,
        llm_exposed=True,
    )
    context = ToolContext(run_id="123", workspace_root="/tmp", approved=False)

    with pytest.raises(PolicyDenialError, match="requires approval"):
        policy_engine.authorize(Principal.LLM_AGENT, tool, context)


def test_policy_engine_path_validation(policy_engine: PolicyEngine, workspace: Path):
    # Valid
    assert (
        policy_engine.validate_path("hello.txt", workspace) == (workspace / "hello.txt").resolve()
    )
    assert (
        policy_engine.validate_path(workspace / "hello.txt", workspace)
        == (workspace / "hello.txt").resolve()
    )

    # Traversal attempt
    with pytest.raises(PolicyDenialError, match="traversal attempt"):
        policy_engine.validate_path("../outside.txt", workspace)

    with pytest.raises(PolicyDenialError, match="traversal attempt"):
        policy_engine.validate_path(workspace.parent / "outside.txt", workspace)


@pytest.mark.asyncio
async def test_gateway_invoke_success(
    registry: ToolRegistry, policy_engine: PolicyEngine, fs_tools: FilesystemTools, workspace: Path
):
    tool = ToolDefinition(
        name="fs.read_file",
        description="Read file",
        schema_params={"path": "string"},
        tier=ToolTier.READ,
        llm_exposed=True,
        handler=fs_tools.read_file,
    )
    registry.register(tool)

    gateway = ToolGateway(registry, policy_engine)
    context = ToolContext(run_id="1", workspace_root=str(workspace))

    result = await gateway.invoke(
        principal=Principal.LLM_AGENT,
        tool_name="fs.read_file",
        args={"path": "hello.txt"},
        context=context,
    )

    assert result.ok is True
    assert result.data == "world"
    assert result.provenance is not None
    assert result.provenance["tool"] == "fs.read_file"


@pytest.mark.asyncio
async def test_gateway_invoke_policy_denial_secrets(
    registry: ToolRegistry, policy_engine: PolicyEngine, fs_tools: FilesystemTools, workspace: Path
):
    tool = ToolDefinition(
        name="fs.read_file",
        description="Read file",
        schema_params={"path": "string"},
        tier=ToolTier.READ,
        llm_exposed=True,
        handler=fs_tools.read_file,
    )
    registry.register(tool)

    gateway = ToolGateway(registry, policy_engine)
    context = ToolContext(run_id="1", workspace_root=str(workspace))

    result = await gateway.invoke(
        principal=Principal.LLM_AGENT,
        tool_name="fs.read_file",
        args={"path": ".env"},
        context=context,
    )

    assert result.ok is False
    assert "policy" in result.error.lower() or "denied" in result.error.lower()


@pytest.mark.asyncio
async def test_gateway_invoke_unregistered_tool(
    registry: ToolRegistry, policy_engine: PolicyEngine
):
    gateway = ToolGateway(registry, policy_engine)
    context = ToolContext(run_id="1", workspace_root="/tmp")

    result = await gateway.invoke(
        principal=Principal.LLM_AGENT, tool_name="unknown", args={}, context=context
    )

    assert result.ok is False
    assert "not found" in result.error.lower()


@pytest.mark.asyncio
async def test_gateway_timeout(registry: ToolRegistry, policy_engine: PolicyEngine):
    import asyncio

    async def slow_handler(ctx, args):
        await asyncio.sleep(2)
        return ToolResult(ok=True)

    tool = ToolDefinition(
        name="slow",
        description="slow",
        schema_params={},
        tier=ToolTier.READ,
        llm_exposed=True,
        timeout_s=1,
        handler=slow_handler,
    )
    registry.register(tool)

    gateway = ToolGateway(registry, policy_engine)
    context = ToolContext(run_id="1", workspace_root="/tmp")

    result = await gateway.invoke(
        principal=Principal.LLM_AGENT, tool_name="slow", args={}, context=context
    )

    assert result.ok is False
    assert "Timeout" in result.error
