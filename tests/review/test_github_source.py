"""``snapshot_from_github`` against a real git remote; only the REST API is faked."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from support.seeded import git, make_seeded_repo

from prpilot.core.errors import GitError, ReviewError
from prpilot.review.gitio import GitRepo, auth_env, validate_ref
from prpilot.review.source import ReviewSnapshot, snapshot_from_github


class FakeClient:
    def __init__(self, remote: Path) -> None:
        self.remote = remote
        self.head = git(remote, "rev-parse", "feature")
        self.base = git(remote, "rev-parse", "main")
        git(remote, "update-ref", "refs/pull/7/head", self.head)
        self.files: list[dict[str, Any]] = [
            {
                "filename": "app/users.py",
                "status": "modified",
                "changes": 9,
                "patch": "@@ -1,2 +1,3 @@\n import sqlite3\n \n+API_TOKEN = 1",
            }
        ]
        self.files_requested = False

    async def get_pull_request(self, *_: Any) -> dict[str, Any]:
        return {
            "title": "Add lookup",
            "body": None,
            "user": {"login": "dev"},
            "head": {"sha": self.head, "ref": "feature"},
            "base": {
                "sha": self.base,
                "ref": "main",
                "repo": {"clone_url": self.remote.as_uri()},
            },
            "labels": [{"name": "bug"}],
        }

    async def compare(self, *_: Any) -> dict[str, Any]:
        return {"merge_base_commit": {"sha": self.base}}

    async def list_pull_files(self, *_: Any) -> list[dict[str, Any]]:
        self.files_requested = True
        return self.files

    async def list_pull_commits(self, *_: Any) -> list[dict[str, Any]]:
        return [{"sha": self.head, "commit": {"message": "feat"}, "author": None}]

    async def get_installation_token(self, *_: Any) -> str:
        return "ghs_secret_token"


@pytest.fixture
def client(tmp_path: Path) -> FakeClient:
    return FakeClient(make_seeded_repo(tmp_path / "remote"))


async def _load(client: FakeClient, workdir: Path, **kw: Any) -> ReviewSnapshot:
    snapshot, _ = await snapshot_from_github(client, 1, "acme", "app", 7, workdir, **kw)  # type: ignore[arg-type]
    return snapshot


async def test_fetches_the_exact_commits_and_metadata(client: FakeClient, tmp_path: Path) -> None:
    workdir = tmp_path / "work"
    snapshot = await _load(client, workdir)
    assert (snapshot.head_sha, snapshot.merge_base_sha) == (client.head, client.base)
    assert "app/users.py" in {f.path for f in snapshot.files}
    assert "API_TOKEN" in (await snapshot.read_head("app/users.py", 10_000) or "")
    assert "API_TOKEN" not in (await snapshot.read_base("app/users.py", 10_000) or "")
    assert snapshot.pr.title == "Add lookup" and snapshot.pr.body == ""
    assert snapshot.pr.labels == ["bug"] and snapshot.pr.commits[0].author == ""
    assert snapshot.github_commentable["app/users.py"] == {1, 2, 3}
    # The token must not be left behind in the clone's configuration.
    assert "ghs_secret_token" not in (workdir / "config").read_text(encoding="utf-8")


async def test_cleanup_removes_the_clone(client: FakeClient, tmp_path: Path) -> None:
    workdir = tmp_path / "work"
    snapshot = await _load(client, workdir)
    assert workdir.exists()
    snapshot.cleanup()
    assert not workdir.exists()


async def test_moved_pull_request_is_reviewed_at_the_requested_commit(
    client: FakeClient, tmp_path: Path
) -> None:
    requested = client.head
    git(client.remote, "checkout", "-q", "feature")
    git(client.remote, "commit", "-q", "--allow-empty", "-m", "newer")
    client.head = git(client.remote, "rev-parse", "feature")
    snapshot = await _load(client, tmp_path / "work", expected_head_sha=requested)
    assert snapshot.head_sha == requested
    assert not client.files_requested and snapshot.github_commentable == {}
    assert any("moved to" in note for note in snapshot.notes)


async def test_omitted_patch_is_reported(client: FakeClient, tmp_path: Path) -> None:
    client.files = [{"filename": "app/users.py", "status": "modified", "changes": 9000}]
    snapshot = await _load(client, tmp_path / "work")
    assert snapshot.github_commentable == {"app/users.py": set()}
    assert any("GitHub omitted the diff for app/users.py" in n for n in snapshot.notes)


async def test_falls_back_to_the_pull_ref_when_commits_cannot_be_fetched_directly(
    client: FakeClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, fetches = GitRepo.run, []

    async def run(self: GitRepo, *args: str, **kw: Any) -> str:
        if args[0] == "fetch":
            fetches.append(args)
            if len(fetches) == 1:
                raise GitError("Server does not allow request for unadvertised object")
        return await real(self, *args, **kw)

    monkeypatch.setattr(GitRepo, "run", run)
    snapshot = await _load(client, tmp_path / "work")
    assert len(fetches) == 3 and "+refs/pull/7/head:refs/remotes/pr/head" in fetches[1]
    assert "app/users.py" in {f.path for f in snapshot.files}


async def test_invalid_sha_from_the_api_is_rejected(client: FakeClient, tmp_path: Path) -> None:
    client.head = "--upload-pack=evil"
    with pytest.raises(ReviewError, match="invalid commit SHA"):
        await _load(client, tmp_path / "work")


@pytest.mark.parametrize("ref", ["", "--output=x", "a..b", "x; rm -rf /", "a b"])
def test_dangerous_refs_are_rejected(ref: str) -> None:
    with pytest.raises(GitError):
        validate_ref(ref)


def test_token_is_passed_by_environment_only() -> None:
    env = auth_env("tok")
    assert env["GIT_CONFIG_KEY_0"] == "http.extraheader" and "tok" not in env["GIT_CONFIG_VALUE_0"]
    assert auth_env(None) == {}
