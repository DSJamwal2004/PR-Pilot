import uuid
from typing import Any

from prpilot.mcp.models import ToolContext, ToolResult
from prpilot.sandbox.executor import SandboxExecutor
from prpilot.sandbox.models import SandboxProfile


class SandboxTools:
    def __init__(self, profile: SandboxProfile):
        self.profile = profile

    async def run_tests(self, context: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            # We assume a fixed test command like pytest for MVP
            selector = args.get("selector", "")

            # Simple validation to prevent command injection via selector
            if "&&" in selector or ";" in selector or "|" in selector:
                return ToolResult(ok=False, error="Invalid selector characters")

            argv = ["python", "-m", "pytest"]
            if selector:
                argv.append(selector)

            exec_id = str(uuid.uuid4())
            executor = SandboxExecutor(run_id=context.run_id, exec_id=exec_id)

            # out_dir could be constructed from workspace_root logic or passed in context
            # For this MVP abstraction, let's assume out_dir is sibling to workspace_root
            from pathlib import Path

            ws = Path(context.workspace_root)
            out_dir = ws.parent / "out"
            out_dir.mkdir(parents=True, exist_ok=True)

            result = await executor.run(
                profile=self.profile, argv=argv, workspace_dir=str(ws), out_dir=str(out_dir)
            )

            return ToolResult(
                ok=(result.exit_code == 0),
                data={
                    "exit_code": result.exit_code,
                    "stdout": result.stdout,
                    "stderr": result.stderr,
                    "timed_out": result.timed_out,
                    "oom_killed": result.oom_killed,
                },
            )
        except Exception as e:
            return ToolResult(ok=False, error=str(e))

    async def run_command(self, context: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            argv = args.get("argv", [])
            if not isinstance(argv, list) or not argv:
                return ToolResult(ok=False, error="argv must be a non-empty list of strings")

            # Allowlist check
            allowed_cmds = {"python", "ruff", "mypy"}
            if argv[0] not in allowed_cmds:
                return ToolResult(
                    ok=False, error=f"Command {argv[0]} not in allowlist: {allowed_cmds}"
                )

            exec_id = str(uuid.uuid4())
            executor = SandboxExecutor(run_id=context.run_id, exec_id=exec_id)

            from pathlib import Path

            ws = Path(context.workspace_root)
            out_dir = ws.parent / "out"
            out_dir.mkdir(parents=True, exist_ok=True)

            result = await executor.run(
                profile=self.profile, argv=argv, workspace_dir=str(ws), out_dir=str(out_dir)
            )

            return ToolResult(
                ok=(result.exit_code == 0),
                data={
                    "exit_code": result.exit_code,
                    "stdout": result.stdout,
                    "stderr": result.stderr,
                    "timed_out": result.timed_out,
                },
            )
        except Exception as e:
            return ToolResult(ok=False, error=str(e))
