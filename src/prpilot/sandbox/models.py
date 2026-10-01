import logging

from pydantic import BaseModel

logger = logging.getLogger(__name__)


class SandboxProfile(BaseModel):
    image: str = "prpilot/sandbox-python:3.12"
    cpus: float = 1.0
    memory: str = "1g"
    memory_swap: str = "1g"
    pids_limit: int = 256
    exec_timeout: int = 300
    tmpfs_size: str = "256m"


class ExecResult(BaseModel):
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False
    oom_killed: bool = False


class SandboxError(Exception):
    pass
