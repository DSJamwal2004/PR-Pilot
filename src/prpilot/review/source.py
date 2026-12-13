"""Review sources: materialise a PR (or local branch comparison) as a ReviewSnapshot.

Both sources compute the diff with git between the **merge base** and the head commit,
which matches GitHub's three-dot PR diff semantics. Repository code is only ever read
(``git cat-file`` / ``git grep``), never executed or checked out with hooks.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import structlog

from prpilot.core.errors import GitError, ReviewError
from prpilot.github.client import GitHubClient
from prpilot.review.diff import FileDiff, FileStatus, parse_unified_diff
from prpilot.review.gitio import GitRepo, auth_env, is_sha, validate_ref
from prpilot.review.models import Commit, PRInfo

logger = structlog.get_logger(__name__)

# Submodule pointer changes are excluded from the textual diff and listed separately
# (see ``_submodule_changes``): with a gitlink in the same diff, Git for Windows run
# without its system config renders other files as whole-file rewrites, which would make
# every unchanged line look "added" to the analysers and the model.
DIFF_ARGS = (
    "diff",
    "--no-color",
    "--no-ext-diff",
    "--find-renames",
    "-U3",
    "--no-textconv",
    "--ignore-submodules=all",
)
GITLINK_MODE = "160000"
_RAW_STATUS = {
    "A": FileStatus.ADDED,
    "D": FileStatus.DELETED,
    "M": FileStatus.MODIFIED,
    "T": FileStatus.MODIFIED,
}


@dataclass
class ReviewSnapshot:
    """Everything the pipeline needs about one PR revision."""

    repo: GitRepo
    base_sha: str
    head_sha: str
    merge_base_sha: str
    pr: PRInfo
    files: list[FileDiff]
    # path -> lines GitHub considers part of the PR diff (from API "patch"), when known
    github_commentable: dict[str, set[int]] = field(default_factory=dict)
    # Paths GitHub reports but whose patch it omitted (too large) — informational.
    notes: list[str] = field(default_factory=list)
    cleanup_dir: Path | None = None

    async def read_head(self, path: str, max_bytes: int) -> str | None:
        return await self.repo.show_file(self.head_sha, path, max_bytes)

    async def read_base(self, path: str, max_bytes: int) -> str | None:
        return await self.repo.show_file(self.merge_base_sha, path, max_bytes)

    def cleanup(self) -> None:
        if self.cleanup_dir and self.cleanup_dir.exists():
            shutil.rmtree(self.cleanup_dir, ignore_errors=True)


async def _diff_and_commits(
    repo: GitRepo, merge_base: str, head: str
) -> tuple[list[FileDiff], list[Commit]]:
    diff_text = await repo.run(*DIFF_ARGS, merge_base, head, "--", timeout=300)
    files = parse_unified_diff(diff_text)
    files.extend(await _submodule_changes(repo, merge_base, head))
    return files, []


async def _submodule_changes(repo: GitRepo, base: str, head: str) -> list[FileDiff]:
    """Submodule (gitlink) entries the PR adds, removes or repoints, without hunks.

    ``--raw`` output lists modes and object ids only, so it is not affected by the
    rendering problem the textual diff avoids with ``--ignore-submodules=all``.
    """
    raw = await repo.run(
        "diff",
        "--raw",
        "-z",
        "--no-renames",
        "--no-abbrev",
        "--ignore-submodules=none",
        base,
        head,
        "--",
        timeout=300,
    )
    parts = raw.split("\0")
    changes: list[FileDiff] = []
    for meta, path in zip(parts[0::2], parts[1::2], strict=False):
        fields = meta.lstrip(":").split()
        if len(fields) < 5 or not path:
            continue
        old_mode, new_mode, status = fields[0], fields[1], fields[4][:1]
        if GITLINK_MODE not in (old_mode, new_mode) or status not in _RAW_STATUS:
            continue
        changes.append(
            FileDiff(
                path=path,
                old_path=None,
                status=_RAW_STATUS[status],
                old_mode=None if old_mode == "000000" else old_mode,
                new_mode=None if new_mode == "000000" else new_mode,
            )
        )
    return changes


async def snapshot_from_local(
    repo_path: Path,
    base_ref: str,
    head_ref: str,
    title: str | None = None,
    body: str = "",
) -> ReviewSnapshot:
    """Review ``head_ref`` against ``base_ref`` in an existing local repository."""
    repo = GitRepo(repo_path)
    if not (repo_path / ".git").exists() and not (repo_path / "HEAD").exists():
        raise ReviewError(f"{repo_path} is not a git repository.")
    base_sha = (
        await repo.run("rev-parse", "--verify", validate_ref(base_ref) + "^{commit}")
    ).strip()
    head_sha = (
        await repo.run("rev-parse", "--verify", validate_ref(head_ref) + "^{commit}")
    ).strip()
    merge_base = (await repo.run("merge-base", base_sha, head_sha)).strip()
    files, _ = await _diff_and_commits(repo, merge_base, head_sha)

    log = await repo.run(
        "log", "--no-merges", "--format=%H%x1f%an%x1f%B%x1e", f"{merge_base}..{head_sha}"
    )
    commits = []
    for entry in log.split("\x1e"):
        parts = entry.strip().split("\x1f")
        if len(parts) == 3:
            commits.append(Commit(sha=parts[0], author=parts[1], message=parts[2].strip()))
    pr = PRInfo(
        title=title or (commits[-1].message.splitlines()[0] if commits else head_ref),
        body=body,
        author=commits[0].author if commits else "",
        base_ref=base_ref,
        head_ref=head_ref,
        commits=commits,
    )
    return ReviewSnapshot(
        repo=repo,
        base_sha=base_sha,
        head_sha=head_sha,
        merge_base_sha=merge_base,
        pr=pr,
        files=files,
    )


def _commentable_from_patch(patch: str) -> set[int]:
    lines: set[int] = set()
    parsed = parse_unified_diff("diff --git a/x b/x\n--- a/x\n+++ b/x\n" + patch + "\n")
    if parsed:
        lines = parsed[0].commentable_lines
    return lines


async def snapshot_from_github(
    client: GitHubClient,
    installation_id: int,
    owner: str,
    name: str,
    number: int,
    workdir: Path,
    expected_head_sha: str | None = None,
) -> tuple[ReviewSnapshot, dict[str, Any]]:
    """Fetch PR metadata via REST and the exact base/head trees via ``git fetch``."""
    pr_data = await client.get_pull_request(installation_id, owner, name, number)
    current_head = str(pr_data["head"]["sha"])
    base_sha = str(pr_data["base"]["sha"])
    # A review is pinned to the head SHA it was requested for. If the branch moved since,
    # review that exact commit anyway (its findings are published against it as commit_id)
    # and derive commentable lines from our own diff, since GitHub's file list describes
    # the newer head.
    head_sha = expected_head_sha or current_head
    head_moved = head_sha != current_head
    if head_moved:
        logger.info("review.head_moved", expected=head_sha, actual=current_head)
    if not (is_sha(head_sha) and is_sha(base_sha)):
        raise ReviewError("GitHub returned an invalid commit SHA.")

    compare = await client.compare(installation_id, owner, name, base_sha, head_sha)
    merge_base = str(compare.get("merge_base_commit", {}).get("sha") or base_sha)

    api_files = (
        [] if head_moved else await client.list_pull_files(installation_id, owner, name, number)
    )
    api_commits = await client.list_pull_commits(installation_id, owner, name, number)

    token = await client.get_installation_token(installation_id)
    clone_url = str(pr_data["base"]["repo"]["clone_url"])
    workdir.mkdir(parents=True, exist_ok=True)
    repo = GitRepo(workdir, timeout=600)
    await repo.run("init", "--quiet", "--bare", ".")
    env = auth_env(token)
    try:
        # GitHub allows fetching reachable commits by SHA. The PR head lives in the base
        # repository under refs/pull/N/head, which also covers forks.
        await repo.run(
            "fetch", "--quiet", "--no-tags", "--depth=1", clone_url,
            merge_base, head_sha, env_extra=env, timeout=600,
        )  # fmt: skip
    except GitError:
        await repo.run(
            "fetch", "--quiet", "--no-tags", "--depth=50", clone_url,
            f"+refs/pull/{number}/head:refs/remotes/pr/head", env_extra=env, timeout=600,
        )  # fmt: skip
        await repo.run(
            "fetch", "--quiet", "--no-tags", "--depth=1", clone_url, merge_base,
            env_extra=env, timeout=600,
        )  # fmt: skip

    files, _ = await _diff_and_commits(repo, merge_base, head_sha)

    commentable: dict[str, set[int]] = {}
    notes: list[str] = []
    for f in api_files:
        patch = f.get("patch")
        if patch:
            commentable[str(f["filename"])] = _commentable_from_patch(str(patch))
        elif f.get("status") != "removed" and int(f.get("changes", 0)) > 0:
            commentable[str(f["filename"])] = set()
            notes.append(
                f"GitHub omitted the diff for {f['filename']} (too large); "
                "findings there are reported in the summary only."
            )
    if head_moved:
        notes.append(
            f"The pull request moved to {current_head[:12]} after this review was requested; "
            f"this review covers {head_sha[:12]}."
        )
    if len(api_files) >= 3000:
        notes.append("GitHub lists at most 3000 files per PR; the git diff was used instead.")

    commits = [
        Commit(
            sha=str(c["sha"]),
            message=str(c.get("commit", {}).get("message", "")),
            author=str((c.get("author") or {}).get("login", "")),
        )
        for c in api_commits
    ]
    pr = PRInfo(
        number=number,
        title=str(pr_data.get("title") or ""),
        body=str(pr_data.get("body") or ""),
        author=str((pr_data.get("user") or {}).get("login", "")),
        base_ref=str(pr_data["base"]["ref"]),
        head_ref=str(pr_data["head"]["ref"]),
        commits=commits,
        labels=[str(label.get("name")) for label in pr_data.get("labels", [])],
    )
    snapshot = ReviewSnapshot(
        repo=repo,
        base_sha=base_sha,
        head_sha=head_sha,
        merge_base_sha=merge_base,
        pr=pr,
        files=files,
        github_commentable=commentable,
        notes=notes,
        cleanup_dir=workdir,
    )
    return snapshot, pr_data
