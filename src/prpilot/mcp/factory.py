"""Factory functions for assembling the MCP ToolGateway with standard tools."""

from prpilot.core.config import get_settings
from prpilot.mcp.gateway import ToolGateway
from prpilot.mcp.models import ToolDefinition, ToolTier
from prpilot.mcp.policy import PolicyEngine
from prpilot.mcp.registry import ToolRegistry
from prpilot.mcp.tools.filesystem import FilesystemTools
from prpilot.mcp.tools.sandbox import SandboxTools
from prpilot.sandbox.models import SandboxProfile


def create_default_tool_gateway(
    sandbox_profile: SandboxProfile | None = None,
    policy_engine: PolicyEngine | None = None,
) -> ToolGateway:
    """Instantiate and configure ToolGateway with standard filesystem and sandbox tools."""
    engine = policy_engine or PolicyEngine()
    registry = ToolRegistry()

    settings = get_settings()
    profile = sandbox_profile or SandboxProfile(
        image=settings.sandbox_image,
        cpus=settings.sandbox_cpus,
        memory=settings.sandbox_memory,
        pids_limit=settings.sandbox_pids,
        exec_timeout=settings.sandbox_exec_timeout,
    )

    fs_tools = FilesystemTools(engine)
    sandbox_tools = SandboxTools(profile)

    # 1. Filesystem Tools
    registry.register(
        ToolDefinition(
            name="fs.list_dir",
            description="List contents of a directory within the workspace.",
            schema_params={"path": "string"},
            tier=ToolTier.READ,
            llm_exposed=True,
            handler=fs_tools.list_dir,
        )
    )

    registry.register(
        ToolDefinition(
            name="fs.read_file",
            description="Read a text file from the workspace root.",
            schema_params={"path": "string"},
            tier=ToolTier.READ,
            llm_exposed=True,
            handler=fs_tools.read_file,
        )
    )

    registry.register(
        ToolDefinition(
            name="fs.edit_file",
            description="Write or overwrite a file within the workspace root.",
            schema_params={"path": "string", "content": "string"},
            tier=ToolTier.WRITE_WORKSPACE,
            llm_exposed=True,
            handler=fs_tools.edit_file,
        )
    )

    # 2. Sandbox Tools
    registry.register(
        ToolDefinition(
            name="sandbox.run_tests",
            description="Execute automated tests in the secure Docker sandbox.",
            schema_params={"selector": "string"},
            tier=ToolTier.EXEC_SANDBOX,
            llm_exposed=True,
            handler=sandbox_tools.run_tests,
        )
    )

    registry.register(
        ToolDefinition(
            name="sandbox.run_command",
            description="Execute an allowlisted command in the secure Docker sandbox.",
            schema_params={"argv": "list"},
            tier=ToolTier.EXEC_SANDBOX,
            llm_exposed=True,
            handler=sandbox_tools.run_command,
        )
    )

    return ToolGateway(registry=registry, policy_engine=engine)
