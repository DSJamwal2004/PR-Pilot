import asyncio
import os
import tempfile

import pytest

from prpilot.sandbox.executor import SandboxExecutor
from prpilot.sandbox.models import SandboxProfile


@pytest.fixture
def workspace_dirs():
    with tempfile.TemporaryDirectory() as workspace_dir:
        with tempfile.TemporaryDirectory() as out_dir:
            yield workspace_dir, out_dir


@pytest.fixture
def profile():
    return SandboxProfile(
        image="prpilot/sandbox-python:3.12",
        cpus=0.5,
        memory="100m",
        memory_swap="100m",
        pids_limit=50,
        exec_timeout=5,
    )


@pytest.fixture
def executor():
    return SandboxExecutor(run_id="test_run", exec_id="test_exec")


@pytest.mark.asyncio
async def test_sandbox_basic_execution(executor, profile, workspace_dirs):
    workspace, out = workspace_dirs
    result = await executor.run(profile, ["python", "-c", "print('hello world')"], workspace, out)
    assert result.exit_code == 0
    assert "hello world" in result.stdout


@pytest.mark.asyncio
async def test_sandbox_network_none(executor, profile, workspace_dirs):
    workspace, out = workspace_dirs
    # Trying to curl or ping should fail since network is none
    result = await executor.run(
        profile,
        ["python", "-c", "import urllib.request; urllib.request.urlopen('http://google.com')"],
        workspace,
        out,
    )
    assert result.exit_code != 0
    assert (
        "Temporary failure in name resolution" in result.stderr
        or "Name or service not known" in result.stderr
        or "unknown url type" in result.stderr
        or "URLError" in result.stderr
    )


@pytest.mark.asyncio
async def test_sandbox_timeout(executor, profile, workspace_dirs):
    workspace, out = workspace_dirs
    # Profile timeout is 5s, sleep for 10s
    result = await executor.run(
        profile, ["python", "-c", "import time; time.sleep(10)"], workspace, out
    )
    assert result.timed_out is True
    assert result.exit_code == -1


@pytest.mark.asyncio
async def test_sandbox_memory_limit(executor, profile, workspace_dirs):
    workspace, out = workspace_dirs
    # Allocate a huge list to trigger OOM
    result = await executor.run(
        profile, ["python", "-c", "a = ['x' * 1024 * 1024 for _ in range(200)]"], workspace, out
    )
    assert result.exit_code == 137
    assert result.oom_killed is True


@pytest.mark.asyncio
async def test_sandbox_readonly_fs(executor, profile, workspace_dirs):
    workspace, out = workspace_dirs
    # Try to write to root filesystem
    result = await executor.run(
        profile,
        ["python", "-c", "with open('/bin/test.txt', 'w') as f: f.write('test')"],
        workspace,
        out,
    )
    assert result.exit_code != 0
    assert "Read-only file system" in result.stderr


@pytest.mark.asyncio
async def test_sandbox_mounts_writable(executor, profile, workspace_dirs):
    workspace, out = workspace_dirs
    # Try to write to workspace and out mounts
    result = await executor.run(
        profile,
        [
            "python",
            "-c",
            "with open('/workspace/test1.txt', 'w') as f: f.write('1')\n"
            "with open('/out/test2.txt', 'w') as f: f.write('2')",
        ],
        workspace,
        out,
    )
    assert result.exit_code == 0
    assert os.path.exists(os.path.join(workspace, "test1.txt"))
    assert os.path.exists(os.path.join(out, "test2.txt"))


@pytest.mark.asyncio
async def test_sandbox_pids_limit(executor, profile, workspace_dirs):
    workspace, out = workspace_dirs
    # Fork bomb attempt. PIDs limit is 50.
    fork_script = """
import os
import time
import sys
processes = []
try:
    for i in range(100):
        pid = os.fork()
        if pid == 0:
            time.sleep(10)
            sys.exit(0)
        else:
            processes.append(pid)
except BlockingIOError:
    print("Resource temporarily unavailable", file=sys.stderr)
    sys.exit(1)
except OSError as e:
    print(f"OS Error: {e}", file=sys.stderr)
    sys.exit(1)
for p in processes:
    os.waitpid(p, 0)
    """
    result = await executor.run(profile, ["python", "-c", fork_script], workspace, out)
    assert result.exit_code != 0
    assert "Resource temporarily unavailable" in result.stderr or "OS Error" in result.stderr


@pytest.mark.asyncio
async def test_sandbox_cancellation(executor, profile, workspace_dirs):
    workspace, out = workspace_dirs

    # Start a long-running process
    task = asyncio.create_task(
        executor.run(profile, ["python", "-c", "import time; time.sleep(10)"], workspace, out)
    )

    # Wait a bit for it to start, then cancel
    await asyncio.sleep(0.5)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    # Verify the container is actually removed
    import subprocess

    check = subprocess.run(
        [
            "docker",
            "ps",
            "-a",
            "--filter",
            f"name={executor.container_name}",
            "--format",
            "{{.Names}}",
        ],
        capture_output=True,
        text=True,
    )
    assert executor.container_name not in check.stdout
