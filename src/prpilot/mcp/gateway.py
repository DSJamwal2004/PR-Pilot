import asyncio
import json
import logging
import time
from typing import Any

from prpilot.mcp.models import Principal, ToolContext, ToolDefinition, ToolResult
from prpilot.mcp.policy import PolicyDenialError, PolicyEngine
from prpilot.mcp.registry import ToolRegistry

logger = logging.getLogger(__name__)


class ToolGateway:
    def __init__(self, registry: ToolRegistry, policy_engine: PolicyEngine):
        self.registry = registry
        self.policy_engine = policy_engine

    async def invoke(
        self, principal: Principal, tool_name: str, args: dict[str, Any], context: ToolContext
    ) -> ToolResult:
        start_time = time.time()
        tool = self.registry.get_tool(tool_name)

        # 1. Unknown tool
        if not tool:
            return self._record_audit(
                tool_name=tool_name,
                principal=principal,
                context=context,
                duration_s=time.time() - start_time,
                result=ToolResult(ok=False, error=f"Tool not found: {tool_name}"),
            )

        # 2. Policy Authorization
        try:
            self.policy_engine.authorize(principal, tool, context)
        except PolicyDenialError as e:
            return self._record_audit(
                tool_name=tool_name,
                principal=principal,
                context=context,
                duration_s=time.time() - start_time,
                result=ToolResult(ok=False, error=f"Policy Denial: {e.reason}"),
            )

        # 3. Execution with Timeout
        if not tool.handler:
            return self._record_audit(
                tool_name=tool_name,
                principal=principal,
                context=context,
                duration_s=time.time() - start_time,
                result=ToolResult(ok=False, error="Tool handler not implemented"),
            )

        try:
            # We enforce timeout at the gateway layer
            async with asyncio.timeout(tool.timeout_s):
                result = await tool.handler(context, args)
        except TimeoutError:
            result = ToolResult(ok=False, error=f"Timeout after {tool.timeout_s}s")
        except Exception as e:
            logger.exception(f"Tool {tool_name} failed unexpectedly")
            result = ToolResult(ok=False, error=f"Internal tool error: {str(e)}")

        # 4. Result Sanitization
        sanitized_result = self._sanitize_result(result, tool)

        # 5. Audit Log
        duration = time.time() - start_time
        return self._record_audit(
            tool_name=tool_name,
            principal=principal,
            context=context,
            duration_s=duration,
            result=sanitized_result,
        )

    def _sanitize_result(self, result: ToolResult, tool: ToolDefinition) -> ToolResult:
        # Avoid mutating the original directly if possible, but for MVP modifying is fine
        if result.data is not None:
            # Convert to string to cap size
            if not isinstance(result.data, str):
                try:
                    data_str = json.dumps(result.data)
                except (TypeError, ValueError):
                    data_str = str(result.data)
            else:
                data_str = result.data

            max_bytes = 256 * 1024  # 256KB cap
            encoded = data_str.encode("utf-8", errors="replace")
            if len(encoded) > max_bytes:
                result.data = (
                    encoded[:max_bytes].decode("utf-8", errors="replace")
                    + "\n... (truncated due to size limit)"
                )
                result.truncated = True
            else:
                result.data = data_str

        # Add provenance
        result.provenance = {"tool": tool.name}
        return result

    def _record_audit(
        self,
        tool_name: str,
        principal: Principal,
        context: ToolContext,
        duration_s: float,
        result: ToolResult,
    ) -> ToolResult:
        # In a real system, this inserts into an append-only Audit DB.
        # For Phase 6 MVP, we emit a structured log.
        logger.info(
            "Tool Invocation Audit",
            extra={
                "audit": True,
                "tool_name": tool_name,
                "principal": principal.value,
                "run_id": context.run_id,
                "ok": result.ok,
                "duration_s": round(duration_s, 3),
                "error": result.error,
                "truncated": result.truncated,
                "flags": result.flags,
            },
        )
        return result
