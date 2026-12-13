"""AST pattern checks for defects that Ruff does not report.

Code is only parsed with :mod:`ast`; it is never imported or executed. Each rule aims for
few false positives: when in doubt it stays silent and leaves the case to the model review.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

from prpilot.review.config import SeverityName

# The secret word must end the name (optionally followed by a value-like suffix), so
# ``hook_token`` and ``token_hash`` match while ``token_count`` and ``secret_name`` do not.
_SECRETISH = re.compile(
    r"(?:^|_)(token|secret|signature|sig|password|passwd|api_?key|hmac|digest|mac)"
    r"(?:_(?:hash|value|digest|hex|bytes))?$",
    re.IGNORECASE,
)
_PATH_SAFETY_CALLS = {
    "resolve",
    "is_relative_to",
    "relative_to",
    "basename",
    "realpath",
    "abspath",
    "commonpath",
    "secure_filename",
}
_PATH_SINKS = {
    "open",
    "read_bytes",
    "read_text",
    "write_bytes",
    "write_text",
    "unlink",
    "rmdir",
    "mkdir",
    "iterdir",
    "exists",
    "send_file",
    "FileResponse",
}


@dataclass(frozen=True)
class PatternHit:
    rule_id: str
    line: int
    end_line: int
    category: str
    severity: SeverityName
    confidence: float
    title: str
    description: str
    impact: str
    suggestion: str


def scan_source(source: str) -> list[PatternHit]:
    """Run every pattern rule on one Python file; unparsable code yields nothing."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    hits: list[PatternHit] = []
    hits.extend(_unawaited_coroutines(tree))
    hits.extend(_timing_unsafe_comparisons(tree))
    hits.extend(_path_traversal(tree))
    hits.extend(_unguarded_shared_state(tree))
    return sorted(hits, key=lambda h: (h.line, h.rule_id))


# ------------------------------------------------------------ unawaited coroutine


def _async_names(tree: ast.Module) -> tuple[set[str], dict[str, set[str]]]:
    """Module-level async functions, and async methods per class."""
    functions = {n.name for n in tree.body if isinstance(n, ast.AsyncFunctionDef)}
    methods: dict[str, set[str]] = {}
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            methods[node.name] = {n.name for n in node.body if isinstance(n, ast.AsyncFunctionDef)}
    # A sync definition with the same name (e.g. an overload or re-definition) is ambiguous.
    sync = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    return functions - sync, methods


def _unawaited_coroutines(tree: ast.Module) -> list[PatternHit]:
    functions, methods = _async_names(tree)
    hits: list[PatternHit] = []

    def visit(body: list[ast.stmt], class_methods: set[str]) -> None:
        for stmt in body:
            for node in ast.walk(stmt):
                if not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)):
                    continue
                func = node.value.func
                name: str | None = None
                if isinstance(func, ast.Name) and func.id in functions:
                    name = func.id
                elif (
                    isinstance(func, ast.Attribute)
                    and isinstance(func.value, ast.Name)
                    and func.value.id in ("self", "cls")
                    and func.attr in class_methods
                ):
                    name = f"{func.value.id}.{func.attr}"
                if name is None:
                    continue
                hits.append(
                    PatternHit(
                        rule_id="unawaited-coroutine",
                        line=node.lineno,
                        end_line=node.end_lineno or node.lineno,
                        category="bug",
                        severity="high",
                        confidence=0.9,
                        title=f"Coroutine `{name}()` is called but never awaited",
                        description=(
                            f"`{name}` is defined with `async def`, so calling it only creates "
                            "a coroutine object. Without `await` (or scheduling it as a task) "
                            "its body never runs."
                        ),
                        impact=(
                            "The work silently does not happen; Python only emits a "
                            "'coroutine was never awaited' warning at runtime."
                        ),
                        suggestion=f"Use `await {name}(...)`, or schedule it with "
                        "`asyncio.create_task(...)` and keep a reference to the task.",
                    )
                )

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            visit(node.body, methods.get(node.name, set()))
        else:
            visit([node], set())
    return hits


# ------------------------------------------------------------ timing-unsafe compare


def _secret_label(node: ast.expr) -> str | None:
    """A human label when ``node`` names a secret-like value, else None."""
    if isinstance(node, ast.Name) and _SECRETISH.search(node.id):
        return node.id
    if isinstance(node, ast.Attribute) and _SECRETISH.search(node.attr):
        return node.attr
    key: ast.expr | None = None
    if isinstance(node, ast.Subscript):  # os.environ["HOOK_TOKEN"], headers["X-Signature"]
        key = node.slice
    elif isinstance(node, ast.Call) and node.args:  # os.getenv("API_KEY"), .get("token")
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in ("getenv", "get"):
            key = node.args[0]
    if isinstance(key, ast.Constant) and isinstance(key.value, str):
        if _SECRETISH.search(key.value.replace("-", "_")):
            return key.value
    return None


def _is_exempt_operand(node: ast.expr) -> bool:
    """Operands that make ``==`` something other than a runtime secret check."""
    if isinstance(node, ast.Constant):  # "", None, a fixed value: a presence check
        return True
    if isinstance(node, ast.Name) and node.id.isupper():  # a module constant
        return True
    # Model.column == value builds a SQL expression (SQLAlchemy and similar ORMs).
    return (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id[:1].isupper()
    )


def _timing_unsafe_comparisons(tree: ast.Module) -> list[PatternHit]:
    hits: list[PatternHit] = []
    asserted = {
        id(sub)
        for node in ast.walk(tree)
        if isinstance(node, ast.Assert)
        for sub in ast.walk(node.test)
    }
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare) or len(node.ops) != 1 or id(node) in asserted:
            continue
        if not isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
            continue
        left, right = node.left, node.comparators[0]
        if _is_exempt_operand(left) or _is_exempt_operand(right):
            continue
        labels = [lbl for lbl in (_secret_label(left), _secret_label(right)) if lbl]
        if not labels:
            continue
        hits.append(
            PatternHit(
                rule_id="timing-unsafe-secret-compare",
                line=node.lineno,
                end_line=node.end_lineno or node.lineno,
                category="security",
                severity="medium",
                confidence=0.8,
                title=f"Secret `{labels[0]}` compared with `==`",
                description=(
                    "`==` on strings stops at the first differing character, so the time it "
                    "takes leaks how much of a guessed secret was correct."
                ),
                impact=(
                    "An attacker who can time requests may recover the token or signature "
                    "one character at a time."
                ),
                suggestion="Compare with `hmac.compare_digest(a, b)` (or "
                "`secrets.compare_digest`), which takes constant time.",
            )
        )
    return hits


# ------------------------------------------------------------ path traversal


def _call_name(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def _path_traversal(tree: ast.Module) -> list[PatternHit]:
    hits: list[PatternHit] = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        params = {
            a.arg
            for a in (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs)
            if a.arg not in ("self", "cls")
            and (a.annotation is None or ast.unparse(a.annotation) in ("str", "str | None"))
        }
        if not params:
            continue
        calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call)]
        names = {_call_name(c) for c in calls}
        if names & _PATH_SAFETY_CALLS or not names & _PATH_SINKS:
            continue  # validated somewhere, or the joined path is never used for file I/O
        for node in ast.walk(fn):
            joined: str | None = None
            if (
                isinstance(node, ast.BinOp)
                and isinstance(node.op, ast.Div)
                and isinstance(node.right, ast.Name)
                and node.right.id in params
            ):
                joined = node.right.id
            elif (
                isinstance(node, ast.Call)
                and _call_name(node) == "join"
                and isinstance(node.func, ast.Attribute)
                and ast.unparse(node.func.value) in ("os.path", "path", "posixpath")
            ):
                tail = [a.id for a in node.args[1:] if isinstance(a, ast.Name) and a.id in params]
                joined = tail[0] if tail else None
            if joined is None or not isinstance(node, ast.expr):
                continue
            hits.append(
                PatternHit(
                    rule_id="path-traversal",
                    line=node.lineno,
                    end_line=node.end_lineno or node.lineno,
                    category="security",
                    severity="high",
                    confidence=0.7,
                    title=f"File path built from parameter `{joined}` without validation",
                    description=(
                        f"`{joined}` is joined onto a base directory and used for file access, "
                        "but nothing checks that the result stays inside that directory."
                    ),
                    impact=(
                        "A value such as `../../etc/passwd` (or an absolute path) reads or "
                        "writes files outside the intended directory."
                    ),
                    suggestion="Resolve the joined path and reject it unless "
                    "`path.resolve().is_relative_to(base.resolve())`; or accept only a "
                    "bare file name (`Path(name).name == name`).",
                )
            )
    return hits


# ------------------------------------------------------------ lock not held

_LOCK_FACTORIES = {"Lock", "RLock"}
_MUTATING_METHODS = {
    "append",
    "extend",
    "insert",
    "pop",
    "remove",
    "clear",
    "update",
    "setdefault",
    "popitem",
    "add",
    "discard",
}


def _module_locks_and_state(tree: ast.Module) -> tuple[set[str], set[str]]:
    """Module-level ``threading.Lock()`` names, and other module-level variable names."""
    locks: set[str] = set()
    state: set[str] = set()
    for stmt in tree.body:
        targets: list[ast.expr] = []
        value: ast.expr | None = None
        if isinstance(stmt, ast.Assign):
            targets, value = stmt.targets, stmt.value
        elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
            targets, value = [stmt.target], stmt.value
        for target in targets:
            if not isinstance(target, ast.Name):
                continue
            if isinstance(value, ast.Call) and _call_name(value) in _LOCK_FACTORIES:
                locks.add(target.id)
            elif isinstance(value, (ast.Dict, ast.List, ast.Set, ast.Call)):
                state.add(target.id)
    return locks, state - locks


def _mutated_global(node: ast.AST, state: set[str]) -> bool:
    if isinstance(node, (ast.Assign, ast.AugAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        return any(
            isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name) and t.value.id in state
            for t in targets
        )
    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
        func = node.value.func
        return (
            isinstance(func, ast.Attribute)
            and func.attr in _MUTATING_METHODS
            and isinstance(func.value, ast.Name)
            and func.value.id in state
        )
    return False


def _unguarded_shared_state(tree: ast.Module) -> list[PatternHit]:
    locks, state = _module_locks_and_state(tree)
    if not locks or not state:
        return []
    hits: list[PatternHit] = []
    for fn in tree.body:
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        uses_lock = any(isinstance(n, ast.Name) and n.id in locks for n in ast.walk(fn))
        if uses_lock:
            continue  # acquired somewhere in the function; leave finer checks to review
        lines = sorted(
            n.lineno for n in ast.walk(fn) if isinstance(n, ast.stmt) and _mutated_global(n, state)
        )
        if not lines:
            continue
        lock = sorted(locks)[0]
        hits.append(
            PatternHit(
                rule_id="lock-not-held",
                line=lines[0],
                end_line=lines[-1],
                category="concurrency",
                severity="medium",
                confidence=0.75,
                title=f"`{fn.name}` changes shared state without holding `{lock}`",
                description=(
                    f"This module creates `{lock}` to guard shared state, but `{fn.name}` "
                    "modifies module-level data without acquiring it."
                ),
                impact=(
                    "Concurrent calls can interleave between the read and the write, losing "
                    "updates or leaving the data inconsistent."
                ),
                suggestion=f"Wrap the read-modify-write in `with {lock}:`.",
            )
        )
    return hits
