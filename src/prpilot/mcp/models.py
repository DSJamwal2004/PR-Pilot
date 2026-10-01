import enum
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import BaseModel, Field


class ToolTier(enum.StrEnum):
    READ = "READ"
    WRITE_WORKSPACE = "WRITE_WORKSPACE"
    EXEC_SANDBOX = "EXEC_SANDBOX"
    EXTERNAL_WRITE = "EXTERNAL_WRITE"
    PRIVILEGED = "PRIVILEGED"


class Principal(enum.StrEnum):
    LLM_AGENT = "llm-agent"
    SYSTEM = "system"


class ToolContext(BaseModel):
    run_id: str
    workspace_root: str
    approved: bool = False


class ToolResult(BaseModel):
    ok: bool
    data: Any = None
    error: str | None = None
    truncated: bool = False
    flags: list[str] = Field(default_factory=list)
    provenance: dict[str, Any] | None = None


class ToolDefinition(BaseModel):
    name: str
    description: str
    schema_params: dict[str, Any]
    tier: ToolTier
    llm_exposed: bool
    timeout_s: int = 30
    retryable: bool = False
    requires_approval: bool = False

    handler: Callable[[ToolContext, dict[str, Any]], Awaitable[ToolResult]] | None = None
