from typing import Any

from prpilot.mcp.models import ToolContext, ToolResult
from prpilot.mcp.policy import PolicyDenialError, PolicyEngine


class FilesystemTools:
    def __init__(self, policy_engine: PolicyEngine):
        self.policy = policy_engine

    async def list_dir(self, context: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            path_arg = args.get("path", "")
            target = self.policy.validate_path(path_arg, context.workspace_root)

            if not target.exists():
                return ToolResult(ok=False, error=f"Path not found: {path_arg}")
            if not target.is_dir():
                return ToolResult(ok=False, error=f"Path is not a directory: {path_arg}")

            entries = []
            for child in target.iterdir():
                entries.append({"name": child.name, "is_dir": child.is_dir()})
            return ToolResult(ok=True, data=entries)
        except PolicyDenialError as e:
            return ToolResult(ok=False, error=str(e))
        except Exception as e:
            return ToolResult(ok=False, error=str(e))

    async def read_file(self, context: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            path_arg = args.get("path")
            if not path_arg:
                return ToolResult(ok=False, error="path argument is required")

            target = self.policy.validate_path(path_arg, context.workspace_root)

            if not target.exists() or not target.is_file():
                return ToolResult(ok=False, error=f"File not found: {path_arg}")

            # Basic secret pattern denial
            if target.name.startswith(".env") or target.name.endswith(".pem"):
                return ToolResult(ok=False, error="Reading secrets is denied by policy")

            content = target.read_text(encoding="utf-8")
            return ToolResult(ok=True, data=content)

        except UnicodeDecodeError:
            return ToolResult(ok=False, error="File is binary or not valid UTF-8")
        except PolicyDenialError as e:
            return ToolResult(ok=False, error=str(e))
        except Exception as e:
            return ToolResult(ok=False, error=str(e))

    async def edit_file(self, context: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            path_arg = args.get("path")
            content = args.get("content")

            if not path_arg or content is None:
                return ToolResult(ok=False, error="path and content arguments are required")

            target = self.policy.validate_path(path_arg, context.workspace_root)

            # Simple policy check: no writing to .git
            if ".git" in target.parts:
                return ToolResult(ok=False, error="Modifying .git directory is forbidden")

            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            return ToolResult(ok=True, data={"message": f"Successfully wrote {path_arg}"})

        except PolicyDenialError as e:
            return ToolResult(ok=False, error=str(e))
        except Exception as e:
            return ToolResult(ok=False, error=str(e))
