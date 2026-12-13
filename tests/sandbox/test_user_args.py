"""Which user the sandbox container runs as (no Docker needed)."""

import pytest

from prpilot.sandbox import executor


def _posix(monkeypatch: pytest.MonkeyPatch, uid: int, gid: int) -> None:
    monkeypatch.setattr(executor.sys, "platform", "linux")
    monkeypatch.setattr(executor.os, "getuid", lambda: uid, raising=False)
    monkeypatch.setattr(executor.os, "getgid", lambda: gid, raising=False)


def test_linux_worker_runs_container_as_its_own_user(monkeypatch: pytest.MonkeyPatch) -> None:
    _posix(monkeypatch, 1001, 118)
    assert executor.container_user_args() == ["--user", "1001:118"]


def test_root_worker_keeps_the_image_non_root_user(monkeypatch: pytest.MonkeyPatch) -> None:
    _posix(monkeypatch, 0, 0)
    assert executor.container_user_args() == []


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_docker_desktop_platforms_keep_the_image_user(
    monkeypatch: pytest.MonkeyPatch, platform: str
) -> None:
    monkeypatch.setattr(executor.sys, "platform", platform)
    assert executor.container_user_args() == []


async def test_user_args_come_before_the_image(monkeypatch: pytest.MonkeyPatch) -> None:
    _posix(monkeypatch, 1001, 118)
    seen: list[str] = []

    class _Proc:
        returncode = 0

        async def communicate(self) -> tuple[bytes, bytes]:
            return b"", b""

    async def fake_exec(*args: str, **_: object) -> _Proc:
        seen.extend(args)
        return _Proc()

    monkeypatch.setattr(executor.asyncio, "create_subprocess_exec", fake_exec)
    profile = executor.SandboxProfile(image="img:1")
    await executor.SandboxExecutor("r", "e").run(profile, ["python", "-V"], "/ws", "/out")
    image_at = seen.index("img:1")
    assert seen[image_at - 2 : image_at] == ["--user", "1001:118"]
    assert "--cap-drop" in seen and "--read-only" in seen
