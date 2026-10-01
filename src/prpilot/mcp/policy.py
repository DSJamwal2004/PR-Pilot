from pathlib import Path

import structlog

from prpilot.mcp.models import Principal, ToolContext, ToolDefinition, ToolTier

logger = structlog.get_logger(__name__)


class PolicyDenialError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class PolicyEngine:
    """Deterministic policy engine for MCP tool invocations."""

    def authorize(self, principal: Principal, tool: ToolDefinition, context: ToolContext) -> None:
        """
        Determines if the principal can execute the given tool in the current context.
        Raises PolicyDenialError if unauthorized.
        """
        try:
            # 1. LLM exposure check
            if principal == Principal.LLM_AGENT and not tool.llm_exposed:
                raise PolicyDenialError(f"Tool {tool.name} is not exposed to the LLM agent.")

            # 2. Approval check
            if tool.requires_approval or tool.tier in (
                ToolTier.EXTERNAL_WRITE,
                ToolTier.PRIVILEGED,
            ):
                if not context.approved:
                    if principal == Principal.LLM_AGENT:
                        raise PolicyDenialError(
                            f"Tool {tool.name} requires approval which is not granted."
                        )
                    elif tool.tier == ToolTier.PRIVILEGED:
                        raise PolicyDenialError(
                            f"Privileged tool {tool.name} requires explicit approval."
                        )
        except PolicyDenialError as e:
            logger.warning(
                "audit.policy_denial",
                principal=principal.value,
                tool_name=tool.name,
                reason=e.reason,
            )
            raise

    def validate_path(self, target_path: str | Path, allowed_root: str | Path) -> Path:
        """
        Canonicalizes a path and ensures it strictly falls under the allowed_root.
        Defends against directory traversal, symlink escapes, etc.
        """
        root = Path(allowed_root).resolve()

        # Determine if target is absolute. If not, it's relative to root.
        target = Path(target_path)
        if not target.is_absolute():
            target = root / target

        canonical = target.resolve()

        try:
            canonical.relative_to(root)
        except ValueError:
            raise PolicyDenialError(f"Path traversal attempt or escape detected: {target_path}")

        # Security check: Block access to secret files (e.g., .env)
        if any(part.startswith(".env") for part in canonical.parts):
            raise PolicyDenialError(f"Access to environment secret files is denied: {target_path}")

        return canonical
