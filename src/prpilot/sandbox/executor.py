import asyncio
import logging
import os
import shlex
import sys

from prpilot.sandbox.models import ExecResult, SandboxError, SandboxProfile

logger = logging.getLogger(__name__)


def container_user_args() -> list[str]:
    """``--user`` arguments so the sandbox can write to the host-owned bind mounts.

    On Linux the workspace and output directories belong to the worker's own user (and
    temporary directories are mode 0700), so a container running as the image's fixed
    UID 10001 cannot write to them. Running as the worker's UID:GID keeps the container
    non-root while making the mounts writable. A worker running as root keeps the image's
    non-root user instead: root is never passed through. On Windows and macOS, Docker
    Desktop maps file ownership itself, so the image's user is kept.
    """
    if sys.platform == "win32" or sys.platform == "darwin":
        return []
    uid, gid = os.getuid(), os.getgid()
    if uid == 0:
        return []
    return ["--user", f"{uid}:{gid}"]


class SandboxExecutor:
    """
    Executes commands securely inside a Docker sandbox.
    Follows constraints in SANDBOX_SECURITY.md.
    """

    def __init__(self, run_id: str, exec_id: str):
        self.run_id = run_id
        self.exec_id = exec_id
        self.container_name = f"prpilot-{run_id}-{exec_id}"

    async def run(
        self,
        profile: SandboxProfile,
        argv: list[str],
        workspace_dir: str,
        out_dir: str,
    ) -> ExecResult:
        """
        Run a command in the sandbox.
        """
        # Build docker command following security profile
        docker_cmd = [
            "docker",
            "run",
            "--name",
            self.container_name,
            "--rm",  # Remove container automatically on exit
            "--network",
            "none",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--read-only",
            "--tmpfs",
            f"/tmp:size={profile.tmpfs_size},nosuid",
            "--cpus",
            str(profile.cpus),
            "--memory",
            profile.memory,
            "--memory-swap",
            profile.memory_swap,
            "--pids-limit",
            str(profile.pids_limit),
            "-v",
            f"{workspace_dir}:/workspace:rw",
            "-v",
            f"{out_dir}:/out:rw",
            "--label",
            f"prpilot.run_id={self.run_id}",
            "--label",
            f"prpilot.exec_id={self.exec_id}",
            *container_user_args(),
            profile.image,
        ]

        # Append command
        docker_cmd.extend(argv)

        logger.info(
            f"Starting sandbox container {self.container_name} with command: {shlex.join(argv)}"
        )

        process = await asyncio.create_subprocess_exec(
            *docker_cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )

        try:
            # Wait for completion with timeout
            stdout, stderr = await asyncio.wait_for(
                process.communicate(), timeout=profile.exec_timeout
            )

            out_str = stdout.decode("utf-8", errors="replace") if stdout else ""
            err_str = stderr.decode("utf-8", errors="replace") if stderr else ""

            # Truncate if output is too large (1 MiB cap per stream as per security doc)
            max_size = 1024 * 1024
            if len(out_str) > max_size:
                out_str = out_str[:max_size] + "\n...[TRUNCATED]"
            if len(err_str) > max_size:
                err_str = err_str[:max_size] + "\n...[TRUNCATED]"

            # Check for OOM kill
            # The exit code for OOM in docker is usually 137
            oom_killed = process.returncode == 137

            return ExecResult(
                exit_code=process.returncode or 0,
                stdout=out_str,
                stderr=err_str,
                timed_out=False,
                oom_killed=oom_killed,
            )

        except TimeoutError:
            logger.warning(f"Sandbox container {self.container_name} timed out. Killing.")
            # We must kill and rm the container
            kill_proc = await asyncio.create_subprocess_exec(
                "docker",
                "rm",
                "-f",
                self.container_name,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            await kill_proc.communicate()

            return ExecResult(
                exit_code=-1,
                stdout="",
                stderr="Execution timed out.",
                timed_out=True,
                oom_killed=False,
            )
        except Exception as e:
            logger.error(f"Failed to execute sandbox: {e}")
            # Ensure cleanup
            kill_proc = await asyncio.create_subprocess_exec(
                "docker",
                "rm",
                "-f",
                self.container_name,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            await kill_proc.communicate()
            raise SandboxError(f"Execution failed: {e}")
        except asyncio.CancelledError:
            logger.warning(
                f"Sandbox container {self.container_name} execution cancelled. Cleaning up."
            )
            kill_proc = await asyncio.create_subprocess_exec(
                "docker",
                "rm",
                "-f",
                self.container_name,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            await kill_proc.communicate()
            raise
