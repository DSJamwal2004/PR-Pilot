"""Ruff-based deterministic analysis of changed Python files.

Ruff only parses code (it never imports or executes it). It runs with ``--isolated`` so the
reviewed repository's own configuration cannot disable rules or point at plugins.
"""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from pathlib import Path

import structlog

from prpilot.core.aio import run_process
from prpilot.review.config import SeverityName

logger = structlog.get_logger(__name__)

SELECT = "F821,F811,F823,F601,F632,F701,F702,F704,F706,E9,B,S,PLE,ASYNC,BLE001,SIM115"
IGNORE = "S101,S311,B905,S603,S607,B028"

# Rule → (category, severity). Prefix matches, most specific first.
RULE_MAP: tuple[tuple[str, str, SeverityName], ...] = (
    ("E9", "bug", "high"),
    ("F821", "bug", "high"),
    ("F823", "bug", "high"),
    ("F7", "bug", "high"),
    ("F632", "bug", "medium"),
    ("F601", "bug", "medium"),
    ("F811", "bug", "low"),
    ("PLE", "bug", "high"),
    ("S608", "security", "high"),
    ("S602", "security", "high"),
    ("S605", "security", "high"),
    ("S604", "security", "high"),
    ("S307", "security", "high"),
    ("S102", "security", "high"),
    ("S105", "security", "high"),
    ("S106", "security", "high"),
    ("S107", "security", "medium"),
    ("S301", "security", "medium"),
    ("S506", "security", "high"),
    ("S501", "security", "high"),
    ("S324", "security", "medium"),
    ("S113", "resource_management", "medium"),
    ("SIM115", "resource_management", "medium"),
    ("S110", "error_handling", "low"),
    ("S112", "error_handling", "low"),
    ("S", "security", "medium"),
    ("ASYNC", "concurrency", "medium"),
    ("BLE001", "error_handling", "low"),
    ("B006", "bug", "medium"),
    ("B008", "bug", "low"),
    ("B012", "error_handling", "medium"),
    ("B904", "error_handling", "low"),
    ("B", "bug", "low"),
)


@dataclass(frozen=True)
class RuffHit:
    path: str
    rule_id: str
    message: str
    line: int
    end_line: int
    category: str
    severity: SeverityName
    url: str | None


def _map_rule(code: str) -> tuple[str, SeverityName]:
    for prefix, category, severity in RULE_MAP:
        if code.startswith(prefix):
            return category, severity
    return "bug", "low"


def ruff_binary() -> str | None:
    try:
        from ruff.__main__ import find_ruff_bin

        return str(find_ruff_bin())
    except Exception:  # pragma: no cover - ruff missing
        return None


async def run_ruff(
    files: dict[str, str], timeout: float = 120.0
) -> tuple[list[RuffHit], str | None]:
    """Lint ``{path: content}``. Returns (hits, error message if the tool could not run)."""
    if not files:
        return [], None
    binary = ruff_binary()
    if binary is None:
        return [], "ruff is not installed; Python static analysis skipped"

    with tempfile.TemporaryDirectory(prefix="prpilot-ruff-") as tmp:
        root = Path(tmp)
        for rel, content in files.items():
            target = (root / rel).resolve()
            if not target.is_relative_to(root.resolve()):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        cmd = [
            binary, "check", "--isolated", "--no-cache", "--output-format", "json",
            "--select", SELECT, "--ignore", IGNORE, "--target-version", "py312",
            "--exit-zero", ".",
        ]  # fmt: skip
        try:
            returncode, out, err = await run_process(cmd, cwd=str(root), timeout=timeout)
        except TimeoutError:
            return [], "ruff timed out"
        if returncode not in (0, 1):
            return [], f"ruff failed: {err.decode(errors='replace')[:300]}"
        try:
            results = json.loads(out.decode() or "[]")
        except json.JSONDecodeError:
            return [], "ruff produced unparseable output"

        hits: list[RuffHit] = []
        for item in results:
            code = str(item.get("code") or "E999")
            try:
                rel = Path(item["filename"]).resolve().relative_to(root.resolve()).as_posix()
            except (KeyError, ValueError):
                continue
            category, severity = _map_rule(code)
            if rel.split("/")[-1].startswith("test_") and code.startswith("S"):
                severity = "low"
            hits.append(
                RuffHit(
                    path=rel,
                    rule_id=code,
                    message=str(item.get("message", "")),
                    line=int(item["location"]["row"]),
                    end_line=int(item.get("end_location", item["location"])["row"]),
                    category=category,
                    severity=severity,
                    url=item.get("url"),
                )
            )
        return hits, None
