"""Targeted repository context for each changed file.

Rather than sending the repository to the model, gather what a human reviewer would open:

1. The enclosing function/class of every hunk (Python via AST; other languages via a
   line window).
2. Definitions of symbols the added lines call or reference but do not define.
3. Call sites elsewhere in the repo of functions the PR modifies (regression surface).
4. Test files related to the changed module.

Everything is read from the head commit with ``git grep``/``git cat-file``.
"""

from __future__ import annotations

import ast
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import PurePosixPath

import structlog

from prpilot.core.errors import GitError
from prpilot.review.diff import FileDiff, LineKind
from prpilot.review.gitio import GitRepo

logger = structlog.get_logger(__name__)

_CALL_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]{2,})\s*\(")
_TYPE_RE = re.compile(r"\b([A-Z][A-Za-z0-9_]{2,})\b")
_IDENT_OK = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{2,80}$")

_COMMON = {
    # Python builtins and very common names that produce noise
    "print", "len", "range", "str", "int", "float", "bool", "dict", "list", "set", "tuple",
    "isinstance", "issubclass", "getattr", "setattr", "hasattr", "super", "type", "open",
    "enumerate", "zip", "map", "filter", "sorted", "reversed", "min", "max", "sum", "any",
    "all", "abs", "round", "repr", "format", "iter", "next", "self", "cls", "None", "True",
    "False", "Exception", "ValueError", "TypeError", "KeyError", "RuntimeError", "Optional",
    "List", "Dict", "Any", "Union", "Callable", "join", "split", "strip", "append", "extend",
    "items", "keys", "values", "get", "update", "pop", "format", "encode", "decode", "lower",
    "upper", "startswith", "endswith", "replace", "read", "write", "close", "console", "log",
    "require", "then", "catch", "push", "map", "forEach", "length", "toString", "parseInt",
    "JSON", "Object", "Array", "String", "Number", "Promise", "Error", "Math", "Date",
    "fmt", "Println", "Printf", "Sprintf", "Errorf", "make", "new", "return", "if", "for",
    "while", "switch", "await", "async", "function", "def", "class", "lambda", "assert",
}  # fmt: skip

# POSIX ERE (portable across git builds): "def name", "class Name", "func (r *T) Name(" ...
_DEF_PATTERNS = (
    r"(def|class|function|func|interface|type|struct|enum|const|let|var|trait|fn)"
    r"[[:space:]]+{name}([^A-Za-z0-9_]|$)",
    r"func[[:space:]]*\([^)]*\)[[:space:]]*{name}[[:space:]]*\(",
)


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


@dataclass
class FileContext:
    path: str
    sections: list[tuple[str, str]] = field(default_factory=list)  # (title, body)

    def render(self) -> str:
        return "\n\n".join(f"### {title}\n{body}" for title, body in self.sections)

    @property
    def tokens(self) -> int:
        return estimate_tokens(self.render())


def _python_scopes(content: str) -> list[tuple[int, int, str, str]]:
    """(start, end, kind, name) for every def/class in a Python module."""
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return []
    scopes: list[tuple[int, int, str, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            start = min([node.lineno] + [d.lineno for d in node.decorator_list])
            end = getattr(node, "end_lineno", node.lineno) or node.lineno
            kind = "class" if isinstance(node, ast.ClassDef) else "function"
            scopes.append((start, end, kind, node.name))
    return scopes


def changed_new_lines(diff: FileDiff) -> list[int]:
    return sorted(diff.added_lines)


def modified_functions(diff: FileDiff, content: str | None, language: str | None) -> list[str]:
    """Names of functions whose body contains added lines (or whose def was removed/changed)."""
    names: list[str] = []
    if content and language == "python":
        added = set(changed_new_lines(diff))
        for start, end, kind, name in _python_scopes(content):
            if kind == "function" and any(start <= ln <= end for ln in added):
                names.append(name)
    else:
        for hunk in diff.hunks:
            m = re.search(r"([A-Za-z_][A-Za-z0-9_]*)\s*\(", hunk.section)
            if m:
                names.append(m.group(1))
    # removed definitions matter too: callers may now break
    for hunk in diff.hunks:
        for line in hunk.lines:
            if line.kind is LineKind.REMOVED:
                m = re.match(r"\s*(?:async\s+)?(?:def|function|func)\s+([A-Za-z_]\w*)", line.text)
                if m:
                    names.append(m.group(1))
    return list(dict.fromkeys(n for n in names if not n.startswith("__")))


def enclosing_scope_snippets(
    diff: FileDiff, content: str, language: str | None, max_lines: int = 120
) -> list[tuple[str, str]]:
    lines = content.splitlines()
    added = changed_new_lines(diff)
    out: list[tuple[str, str]] = []
    seen: set[tuple[int, int]] = set()
    if language == "python":
        scopes = _python_scopes(content)
        for ln in added:
            containing = [s for s in scopes if s[0] <= ln <= s[1]]
            if not containing:
                continue
            start, end, kind, name = min(containing, key=lambda s: s[1] - s[0])
            if (start, end) in seen:
                continue
            seen.add((start, end))
            if end - start + 1 > max_lines:
                end = start + max_lines - 1
            body = "\n".join(
                f"{i:>6}  {lines[i - 1]}" for i in range(start, min(end, len(lines)) + 1)
            )
            out.append((f"Enclosing {kind} `{name}` (lines {start}-{end}, head version)", body))
    else:
        for hunk in diff.hunks:
            start = max(1, hunk.new_start - 20)
            end = min(len(lines), hunk.new_end + 20)
            if (start, end) in seen or start > end:
                continue
            seen.add((start, end))
            body = "\n".join(f"{i:>6}  {lines[i - 1]}" for i in range(start, end + 1))
            out.append((f"Surrounding code (lines {start}-{end}, head version)", body))
    return out


def referenced_symbols(diff: FileDiff, content: str | None, limit: int = 8) -> list[str]:
    counter: Counter[str] = Counter()
    for text in diff.added_lines.values():
        stripped = text.strip()
        if stripped.startswith(("#", "//", "*", "/*")):
            continue
        counter.update(_CALL_RE.findall(text))
        counter.update(_TYPE_RE.findall(text))
    defined_here: set[str] = set()
    if content:
        defined_here = set(
            re.findall(r"(?:def|class|function|func|const|let|var)\s+([A-Za-z_]\w*)", content)
        )
    return [
        name
        for name, _ in counter.most_common()
        if name not in _COMMON and name not in defined_here and _IDENT_OK.match(name)
    ][:limit]


async def _git_grep(repo: GitRepo, rev: str, args: list[str]) -> list[tuple[str, int, str]]:
    try:
        out = await repo.run(
            "grep", "-n", "-I", "--no-color", *args, rev, ok_codes=(0, 1), timeout=60
        )
    except GitError as exc:
        logger.warning("review.context.grep_failed", error=str(exc))
        return []
    hits: list[tuple[str, int, str]] = []
    prefix = f"{rev}:"
    for line in out.splitlines()[:400]:
        if line.startswith(prefix):
            line = line[len(prefix) :]
        parts = line.split(":", 2)
        if len(parts) == 3 and parts[1].isdigit():
            hits.append((parts[0], int(parts[1]), parts[2]))
    return hits


async def _snippet(repo: GitRepo, rev: str, path: str, line: int, before: int, after: int) -> str:
    content = await repo.show_file(rev, path, 400_000)
    if content is None:
        return ""
    lines = content.splitlines()
    start, end = max(1, line - before), min(len(lines), line + after)
    return "\n".join(f"{i:>6}  {lines[i - 1]}" for i in range(start, end + 1))


async def build_file_context(
    repo: GitRepo,
    head_sha: str,
    diff: FileDiff,
    content: str | None,
    language: str | None,
    all_paths: list[str],
    token_budget: int,
) -> FileContext:
    ctx = FileContext(path=diff.path)
    budget = token_budget

    def add(title: str, body: str) -> bool:
        nonlocal budget
        cost = estimate_tokens(title + body)
        if not body or cost > budget:
            return False
        ctx.sections.append((title, body))
        budget -= cost
        return True

    if content:
        for title, body in enclosing_scope_snippets(diff, content, language):
            add(title, body)

    # Definitions of referenced symbols
    for name in referenced_symbols(diff, content):
        if budget < 300:
            break
        patterns: list[str] = []
        for pattern in _DEF_PATTERNS:
            patterns += ["-e", pattern.format(name=name)]
        hits = await _git_grep(repo, head_sha, ["-E", *patterns])
        hits = [h for h in hits if h[0] != diff.path][:2]
        for path, line, _text in hits:
            snippet = await _snippet(repo, head_sha, path, line, 2, 25)
            add(f"Definition of `{name}` in {path}:{line}", snippet)

    # Callers of modified functions
    for name in modified_functions(diff, content, language)[:5]:
        if budget < 300:
            break
        hits = await _git_grep(repo, head_sha, ["-w", "-F", "-e", f"{name}("])
        if not hits:
            hits = await _git_grep(repo, head_sha, ["-w", "-e", name])
        callers = [h for h in hits if not (h[0] == diff.path)][:4]
        for path, line, _text in callers:
            add(
                f"Call site of `{name}` in {path}:{line}",
                await _snippet(repo, head_sha, path, line, 3, 3),
            )

    # Related tests
    stem = PurePosixPath(diff.path).stem
    if len(stem) >= 3:
        related = [
            p
            for p in all_paths
            if p != diff.path
            and stem in PurePosixPath(p).stem
            and ("test" in p.lower() or "spec" in p.lower())
        ][:2]
        for path in related:
            test_content = await repo.show_file(head_sha, path, 200_000)
            if test_content:
                head = "\n".join(
                    f"{i:>6}  {t}" for i, t in enumerate(test_content.splitlines()[:80], 1)
                )
                add(f"Related test file {path} (first 80 lines)", head)
    return ctx


async def list_paths(repo: GitRepo, rev: str) -> list[str]:
    try:
        out = await repo.run("ls-tree", "-r", "--name-only", rev, timeout=60)
    except GitError:
        return []
    return out.splitlines()[:200_000]
