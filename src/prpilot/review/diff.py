"""Unified diff parsing with exact line mapping.

Parses the output of ``git diff`` (including ``--find-renames`` headers, binary markers,
mode changes and ``\\ No newline at end of file``) into files → hunks → lines, each line
carrying its old/new line numbers. ``FileDiff.commentable_lines`` is the set of new-side
(RIGHT) line numbers GitHub accepts for inline review comments: added and context lines
that appear inside a hunk.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum

_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")
_DIFF_GIT_RE = re.compile(r'^diff --git (?:"?a/(.+?)"?) (?:"?b/(.+?)"?)$')


class FileStatus(StrEnum):
    ADDED = "added"
    MODIFIED = "modified"
    DELETED = "deleted"
    RENAMED = "renamed"
    COPIED = "copied"


class LineKind(StrEnum):
    ADDED = "+"
    REMOVED = "-"
    CONTEXT = " "


@dataclass(frozen=True)
class DiffLine:
    kind: LineKind
    text: str
    old_no: int | None
    new_no: int | None


@dataclass
class Hunk:
    old_start: int
    old_len: int
    new_start: int
    new_len: int
    section: str
    lines: list[DiffLine] = field(default_factory=list)

    @property
    def new_end(self) -> int:
        return self.new_start + max(self.new_len, 1) - 1

    def render(self, annotate: bool = True) -> str:
        """Render the hunk with new-side line numbers so the model can cite them."""
        out = [f"@@ -{self.old_start},{self.old_len} +{self.new_start},{self.new_len} @@"]
        for line in self.lines:
            if annotate:
                no = line.new_no if line.new_no is not None else ""
                out.append(f"{no!s:>6} {line.kind.value}{line.text}")
            else:
                out.append(f"{line.kind.value}{line.text}")
        return "\n".join(out)


@dataclass
class FileDiff:
    path: str  # new path (old path for deletions)
    old_path: str | None
    status: FileStatus
    is_binary: bool = False
    old_mode: str | None = None
    new_mode: str | None = None
    hunks: list[Hunk] = field(default_factory=list)

    @property
    def is_submodule(self) -> bool:
        """True for a submodule pointer (gitlink, mode 160000) rather than a file."""
        return "160000" in (self.old_mode, self.new_mode)

    @property
    def additions(self) -> int:
        return sum(1 for h in self.hunks for ln in h.lines if ln.kind is LineKind.ADDED)

    @property
    def deletions(self) -> int:
        return sum(1 for h in self.hunks for ln in h.lines if ln.kind is LineKind.REMOVED)

    @property
    def added_lines(self) -> dict[int, str]:
        return {
            ln.new_no: ln.text
            for h in self.hunks
            for ln in h.lines
            if ln.kind is LineKind.ADDED and ln.new_no is not None
        }

    @property
    def commentable_lines(self) -> set[int]:
        return {
            ln.new_no
            for h in self.hunks
            for ln in h.lines
            if ln.kind is not LineKind.REMOVED and ln.new_no is not None
        }

    def hunk_for_line(self, new_line: int) -> Hunk | None:
        for hunk in self.hunks:
            if hunk.new_start <= new_line <= hunk.new_end:
                return hunk
        return None

    def render(self) -> str:
        return "\n".join(h.render() for h in self.hunks)


def _strip_prefix(path: str) -> str:
    path = path.strip()
    if path.startswith('"') and path.endswith('"'):
        path = path[1:-1]
    for prefix in ("a/", "b/"):
        if path.startswith(prefix):
            return path[2:]
    return path


def parse_unified_diff(text: str) -> list[FileDiff]:
    """Parse a multi-file unified diff produced by ``git diff``."""
    files: list[FileDiff] = []
    current: FileDiff | None = None
    hunk: Hunk | None = None
    old_no = new_no = 0
    old_left = new_left = 0

    lines = text.replace("\r\n", "\n").split("\n")
    if lines and lines[-1] == "":
        lines.pop()

    for raw in lines:
        if hunk is not None and (old_left > 0 or new_left > 0):
            if raw.startswith("\\"):
                continue  # "\ No newline at end of file"
            tag, body = (raw[:1], raw[1:]) if raw else (" ", "")
            if tag == "+":
                hunk.lines.append(DiffLine(LineKind.ADDED, body, None, new_no))
                new_no += 1
                new_left -= 1
            elif tag == "-":
                hunk.lines.append(DiffLine(LineKind.REMOVED, body, old_no, None))
                old_no += 1
                old_left -= 1
            else:
                hunk.lines.append(DiffLine(LineKind.CONTEXT, body, old_no, new_no))
                old_no += 1
                new_no += 1
                old_left -= 1
                new_left -= 1
            continue

        if raw.startswith("diff --git "):
            match = _DIFF_GIT_RE.match(raw)
            a_path = b_path = ""
            if match:
                a_path, b_path = match.group(1), match.group(2)
            else:  # paths with spaces and no quotes: split on " b/"
                body = raw[len("diff --git ") :]
                idx = body.find(" b/")
                a_path, b_path = _strip_prefix(body[:idx]), _strip_prefix(body[idx + 1 :])
            current = FileDiff(path=b_path, old_path=a_path, status=FileStatus.MODIFIED)
            files.append(current)
            hunk = None
            continue
        if current is None:
            continue
        if raw.startswith("@@"):
            match = _HUNK_RE.match(raw)
            if not match:
                continue
            o_start, o_len, n_start, n_len, section = match.groups()
            hunk = Hunk(
                old_start=int(o_start),
                old_len=int(o_len) if o_len is not None else 1,
                new_start=int(n_start),
                new_len=int(n_len) if n_len is not None else 1,
                section=section.strip(),
            )
            current.hunks.append(hunk)
            old_no, new_no = hunk.old_start, hunk.new_start
            old_left, new_left = hunk.old_len, hunk.new_len
            continue
        if raw.startswith("\\"):
            continue
        if raw.startswith("new file mode"):
            current.status = FileStatus.ADDED
            current.new_mode = raw.split()[-1]
        elif raw.startswith("deleted file mode"):
            current.status = FileStatus.DELETED
            current.old_mode = raw.split()[-1]
            current.path = current.old_path or current.path
        elif raw.startswith("old mode"):
            current.old_mode = raw.split()[-1]
        elif raw.startswith("new mode"):
            current.new_mode = raw.split()[-1]
        elif raw.startswith("rename from "):
            current.status = FileStatus.RENAMED
            current.old_path = raw[len("rename from ") :]
        elif raw.startswith("rename to "):
            current.status = FileStatus.RENAMED
            current.path = raw[len("rename to ") :]
        elif raw.startswith("copy from "):
            current.status = FileStatus.COPIED
            current.old_path = raw[len("copy from ") :]
        elif raw.startswith("copy to "):
            current.status = FileStatus.COPIED
            current.path = raw[len("copy to ") :]
        elif raw.startswith("Binary files ") or raw.startswith("GIT binary patch"):
            current.is_binary = True
        elif raw.startswith("--- "):
            if raw[4:].strip() == "/dev/null":
                current.status = FileStatus.ADDED
        elif raw.startswith("+++ "):
            target = raw[4:].strip()
            if target == "/dev/null":
                current.status = FileStatus.DELETED
                current.path = current.old_path or current.path
            else:
                current.path = _strip_prefix(target)

    for f in files:
        if f.status is FileStatus.ADDED:
            f.old_path = None
    return files
