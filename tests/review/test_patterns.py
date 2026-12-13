"""Tests for the AST pattern checks (``prpilot.review.analyzers.patterns``)."""

from __future__ import annotations

import textwrap

import pytest

from prpilot.review.analyzers import run_static_analysis
from prpilot.review.analyzers.patterns import scan_source
from prpilot.review.classify import classify_file
from prpilot.review.diff import parse_unified_diff
from prpilot.review.models import FindingSource, ReviewFile


def rules(source: str) -> list[tuple[str, int, int]]:
    return [(h.rule_id, h.line, h.end_line) for h in scan_source(textwrap.dedent(source))]


# ------------------------------------------------------------ unawaited coroutine


def test_flags_async_function_called_without_await() -> None:
    src = """
    async def send_email(to: str) -> None:
        ...


    async def on_signup(email: str) -> str:
        send_email(email)
        return "ok"
    """
    assert rules(src) == [("unawaited-coroutine", 7, 7)]


def test_flags_unawaited_async_method_on_self() -> None:
    src = """
    class Mailer:
        async def send(self) -> None: ...

        async def run(self) -> None:
            self.send()
    """
    assert rules(src) == [("unawaited-coroutine", 6, 6)]


@pytest.mark.parametrize(
    "call",
    [
        "await send_email(email)",
        "task = asyncio.create_task(send_email(email))",
        "return send_email(email)",
        "tasks.append(send_email(email))",
    ],
)
def test_awaited_or_scheduled_coroutines_are_not_flagged(call: str) -> None:
    src = f"""
    import asyncio

    async def send_email(to: str) -> None: ...

    async def on_signup(email: str, tasks: list) -> object:
        {call}
    """
    assert rules(src) == []


def test_sync_function_of_the_same_name_is_ambiguous_and_skipped() -> None:
    src = """
    async def ping() -> None: ...
    def ping() -> None: ...

    def main() -> None:
        ping()
    """
    assert rules(src) == []


# ------------------------------------------------------------ timing-unsafe compare


@pytest.mark.parametrize(
    "expr",
    [
        'token == os.environ["HOOK_TOKEN"]',
        'os.getenv("API_KEY") != supplied',
        'request.headers["X-Signature"] == expected',
        "signature == computed_signature",
        "self.api_key == key",
    ],
)
def test_flags_secret_compared_with_eq(expr: str) -> None:
    src = f"""
    import os

    def verify(token, supplied, request, expected, computed_signature, key, self=None):
        return {expr}
    """
    assert [r for r, *_ in rules(src)] == ["timing-unsafe-secret-compare"]


@pytest.mark.parametrize(
    "expr",
    [
        'token == ""',  # presence check against a literal
        "token is None",
        "secret == INSECURE_DEFAULT_SECRET",  # config check against a module constant
        "UserSession.token_hash == hash_token(raw)",  # ORM column → SQL expression
        "hmac.compare_digest(token, expected_token)",
        "username == other_username",  # not secret-like
        "secret_name == wanted",  # names a secret, is not one
        "token_count == limit",  # "token" is only part of a longer word
    ],
)
def test_non_secret_or_safe_comparisons_are_not_flagged(expr: str) -> None:
    src = f"""
    def f(token, secret, raw, expected_token, username, other_username, token_count, limit,
          secret_name, wanted):
        return {expr}
    """
    assert rules(src) == []


def test_assertions_are_not_flagged() -> None:
    src = """
    def test_hash(stored, cookie):
        assert stored.token_hash != cookie
    """
    assert rules(src) == []


# ------------------------------------------------------------ path traversal


def test_flags_parameter_joined_onto_base_dir_and_read() -> None:
    src = """
    from pathlib import Path

    ROOT = Path('/srv/avatars')


    def read_avatar(filename: str) -> bytes:
        return (ROOT / filename).read_bytes()
    """
    assert rules(src) == [("path-traversal", 8, 8)]


def test_flags_os_path_join_with_open() -> None:
    src = """
    import os

    def load(name):
        with open(os.path.join("/data", name)) as fh:
            return fh.read()
    """
    assert [r for r, *_ in rules(src)] == ["path-traversal"]


@pytest.mark.parametrize(
    "guard",
    [
        "if not target.resolve().is_relative_to(ROOT.resolve()): raise ValueError",
        "filename = os.path.basename(filename)",
    ],
)
def test_validated_paths_are_not_flagged(guard: str) -> None:
    src = f"""
    import os
    from pathlib import Path

    ROOT = Path('/srv')

    def read(filename: str) -> bytes:
        target = ROOT / filename
        {guard}
        return target.read_bytes()
    """
    assert rules(src) == []


def test_join_without_file_access_is_not_flagged() -> None:
    src = """
    from pathlib import Path

    def url_for(name: str) -> str:
        return str(Path("/static") / name)
    """
    assert rules(src) == []


def test_non_string_parameter_is_not_flagged() -> None:
    src = """
    from pathlib import Path

    def read(rel: Path) -> bytes:
        return (Path("/srv") / rel).read_bytes()
    """
    assert rules(src) == []


# ------------------------------------------------------------ lock not held


def test_flags_shared_state_changed_without_the_module_lock() -> None:
    src = """
    import threading

    _lock = threading.Lock()
    counts: dict[str, int] = {}


    def record(key: str) -> None:
        if key not in counts:
            counts[key] = 0
        counts[key] = counts[key] + 1
    """
    assert rules(src) == [("lock-not-held", 10, 11)]


def test_mutation_under_the_lock_is_not_flagged() -> None:
    src = """
    import threading

    _lock = threading.Lock()
    seen: list[str] = []


    def record(key: str) -> None:
        with _lock:
            seen.append(key)
    """
    assert rules(src) == []


def test_module_without_a_lock_is_not_flagged() -> None:
    src = """
    cache: dict[str, int] = {}

    def put(key: str) -> None:
        cache[key] = 1
    """
    assert rules(src) == []


def test_unparsable_source_yields_nothing() -> None:
    assert scan_source("def broken(:\n") == []


# ------------------------------------------------------------ integration


def _review_file(head: str, added_from: int) -> ReviewFile:
    """A file whose lines from ``added_from`` on were added by the PR."""
    lines = head.splitlines()
    old = lines[: added_from - 1]
    new_part = lines[added_from - 1 :]
    hunk = (
        f"@@ -1,{len(old)} +1,{len(lines)} @@\n"
        + "".join(f" {line}\n" for line in old)
        + "".join(f"+{line}\n" for line in new_part)
    )
    diff = parse_unified_diff(f"diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n{hunk}")
    return ReviewFile(diff=diff[0], cls=classify_file("app.py"), head_content=head)


HEAD = textwrap.dedent(
    """\
    async def send(to: str) -> None:
        ...


    def old_caller() -> None:
        send("a")


    def new_caller() -> None:
        send("b")
    """
)


async def test_static_analysis_reports_patterns_only_on_added_lines() -> None:
    result = await run_static_analysis([_review_file(HEAD, added_from=9)])
    found = [f for f in result.findings if f.source == FindingSource.PATTERNS]
    assert [(f.start_line, f.rule_id) for f in found] == [(10, "patterns/unawaited-coroutine")]
    assert found[0].category == "bug" and found[0].severity == "high"
    assert found[0].evidence == 'send("b")'
    assert "pattern-checks" in result.tools_run
