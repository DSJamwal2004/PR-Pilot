"""Diffs that include a submodule pointer (gitlink) change.

Submodule entries are kept out of the textual diff (on Git for Windows they could make
other files render as whole-file rewrites) and are listed separately, so a review still
reports them instead of silently dropping them.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
from support.seeded import ANALYSIS

from prpilot.core.config import Settings
from prpilot.llm.base import LLMRequest
from prpilot.llm.scripted import ScriptedProvider
from prpilot.review.config import ReviewSettings
from prpilot.review.diff import FileStatus
from prpilot.review.pipeline import ReviewPipeline, outcome_to_json
from prpilot.review.source import snapshot_from_local

GITLINK_SHA = "27fc322b61508a8281379c6ccea74b8cbfac4f2e"
CONFIG = [f"step_{i}: run something {i}" for i in range(40)]
CONFIG.insert(20, "database: postgresql://ci_user:ci_password@localhost:5432/test")


def _git(repo: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    return subprocess.run(
        ["git", *args], cwd=repo, env=env, check=True, capture_output=True, text=True
    ).stdout


def _write(path: Path, lines: list[str]) -> None:
    path.write_bytes(("\n".join(lines) + "\n").encode())


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _write(repo / "ci.yml", CONFIG)
    _git(repo, "add", "ci.yml")
    _git(repo, "update-index", "--add", "--cacheinfo", f"160000,{GITLINK_SHA},vendor/lib")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo / "ci.yml", [*CONFIG[:30], "new_step: build", "other_step: test", *CONFIG[30:]])
    _git(repo, "add", "ci.yml")
    _git(repo, "rm", "-q", "--cached", "vendor/lib")
    # The submodule path becomes an ordinary directory, as when a nested repo is inlined.
    (repo / "vendor" / "lib").mkdir(parents=True)
    _write(repo / "vendor" / "lib" / "util.py", ["def f():", "    return 1"])
    _git(repo, "add", "vendor/lib/util.py")
    _git(repo, "commit", "-q", "-m", "feature")
    return repo


async def test_gitlink_change_is_listed_and_other_files_keep_exact_hunks(repo: Path) -> None:
    snapshot = await snapshot_from_local(repo, "main", "feature")
    try:
        by_path = {f.path: f for f in snapshot.files}
    finally:
        snapshot.cleanup()

    ci = by_path["ci.yml"]
    assert (ci.additions, ci.deletions) == (2, 0)
    assert set(ci.added_lines) == {31, 32}

    sub = by_path["vendor/lib"]
    assert sub.is_submodule
    assert sub.status is FileStatus.DELETED
    assert sub.hunks == []


def _clean_responder(request: LLMRequest) -> str:
    tail = request.user[-80:]
    if "ChangeAnalysis" in tail:
        return json.dumps(ANALYSIS)
    if "ChunkReview" in tail:
        return json.dumps({"findings": [], "test_suggestions": []})
    raise AssertionError(f"unexpected prompt: {tail!r}")


def _settings() -> Settings:
    return Settings(_env_file=None, llm_provider="scripted")  # type: ignore[call-arg]


async def test_unchanged_lines_are_not_flagged(repo: Path) -> None:
    snapshot = await snapshot_from_local(repo, "main", "feature")
    try:
        outcome = await ReviewPipeline(
            ScriptedProvider(responses=[]), _settings(), ReviewSettings()
        ).run_static_only(snapshot)
    finally:
        snapshot.cleanup()
    # The connection string sits on an unchanged line, so it must not be reported.
    assert [f for f in outcome.findings if f.source.value == "static:secrets"] == []


async def test_removed_submodule_does_not_make_the_review_partial(repo: Path) -> None:
    snapshot = await snapshot_from_local(repo, "main", "feature")
    try:
        outcome = await ReviewPipeline(
            ScriptedProvider(_clean_responder), _settings(), ReviewSettings(review_tests=True)
        ).run(snapshot)
    finally:
        snapshot.cleanup()
    data = outcome_to_json(outcome)
    files = {f["path"]: f for f in data["files"]}
    assert files["vendor/lib"]["state"] == "skipped"
    assert files["vendor/lib"]["reason"] == "submodule removed"
    assert not any("vendor/lib" in note for note in data["limitations"])
    assert data["status"] == "completed"


async def test_repointed_submodule_is_reported_and_keeps_the_review_partial(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _write(repo / "app.py", ["def f():", "    return 1"])
    _git(repo, "add", "app.py")
    _git(repo, "update-index", "--add", "--cacheinfo", f"160000,{GITLINK_SHA},libs/core")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo / "app.py", ["def f():", "    return 2"])
    _git(repo, "add", "app.py")
    _git(repo, "update-index", "--cacheinfo", f"160000,{'1' * 40},libs/core")
    _git(repo, "commit", "-q", "-m", "feature")

    snapshot = await snapshot_from_local(repo, "main", "feature")
    try:
        outcome = await ReviewPipeline(
            ScriptedProvider(_clean_responder), _settings(), ReviewSettings()
        ).run(snapshot)
    finally:
        snapshot.cleanup()
    data = outcome_to_json(outcome)
    files = {f["path"]: f for f in data["files"]}
    assert files["libs/core"]["reason"] == "submodule pointer change"
    assert any("libs/core" in note and "submodule" in note for note in data["limitations"])
    assert data["status"] == "partial"
