"""A small git repository with seeded defects, plus scripted model responses for it.

The scripted responses stand in for an LLM in tests. They are deliberately imperfect: they
include a hallucinated finding (evidence that is not in the code) and a finding for a file
that is not in the diff, so the tests can check that validation rejects both.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from prpilot.llm.base import LLMRequest

BASE_USERS = """import sqlite3


def get_user(conn, user_id):
    cur = conn.execute('SELECT * FROM users WHERE id = ?', (user_id,))
    return cur.fetchone()
"""

HEAD_USERS = """import sqlite3

API_TOKEN = "ghp_abcdefghijklmnopqrstuvwxyz0123456789AB"


def get_user(conn, user_id):
    cur = conn.execute(f"SELECT * FROM users WHERE id = {user_id}")
    return cur.fetchone()


def page(items, n):
    return items[0 : n - 1]
"""

API = """from app.users import get_user


def handler(conn, req):
    return get_user(conn, req['id'])
"""


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def make_seeded_repo(root: Path) -> Path:
    """Create the repository; ``main`` is the base and ``feature`` the head branch."""
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "test@example.invalid")
    git(root, "config", "user.name", "test")
    git(root, "config", "commit.gpgsign", "false")
    (root / "app").mkdir()
    (root / "app" / "users.py").write_text(BASE_USERS, encoding="utf-8")
    (root / "app" / "api.py").write_text(API, encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-qm", "base")
    git(root, "checkout", "-qb", "feature")
    (root / "app" / "users.py").write_text(HEAD_USERS, encoding="utf-8")
    git(root, "commit", "-qam", "feature: user lookup tweaks")
    return root


ANALYSIS = {
    "summary": "Changes get_user to build SQL with an f-string and adds page().",
    "intent": "Tweak user lookup",
    "change_type": "mixed",
    "risk_areas": ["app/users.py SQL construction"],
    "reviewer_focus": ["SQL construction in get_user"],
    "file_notes": [],
    "description_matches_changes": "no_description",
    "description_gaps": "No description.",
    "suggested_title": "Refactor user lookup",
    "release_note": "",
}


def _finding(**kw: object) -> dict[str, object]:
    base: dict[str, object] = {
        "path": "app/users.py",
        "start_line": 1,
        "end_line": 1,
        "category": "bug",
        "severity": "medium",
        "confidence": 0.9,
        "title": "",
        "description": "",
        "impact": "",
        "suggestion": "",
        "suggested_code": "",
        "evidence": "",
        "introduced_by_change": True,
        "is_style_preference": False,
    }
    base.update(kw)
    return base


CHUNK = {
    "findings": [
        _finding(
            start_line=7,
            end_line=7,
            category="security",
            severity="critical",
            confidence=0.95,
            title="SQL injection in get_user",
            description="user_id is interpolated directly into the SQL string.",
            impact="An attacker controlling user_id can run arbitrary SQL.",
            suggestion="Use a parameterised query.",
            suggested_code='    cur = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,))',
            evidence='cur = conn.execute(f"SELECT * FROM users WHERE id = {user_id}")',
        ),
        _finding(
            start_line=12,
            end_line=12,
            severity="medium",
            confidence=0.8,
            title="Off-by-one in page()",
            description="The slice end is n - 1, so page() returns one item too few.",
            impact="Callers receive n-1 items.",
            suggestion="Slice with items[:n].",
            suggested_code="    return items[:n]",
            evidence="return items[0 : n - 1]",
        ),
        _finding(  # hallucinated: evidence is not in the file
            start_line=3,
            end_line=3,
            severity="high",
            title="Hallucinated finding",
            description="x",
            evidence="this_code_does_not_exist()",
        ),
        _finding(  # file not in the diff
            path="app/nope.py",
            severity="high",
            title="Wrong file",
            description="x",
            evidence="x",
        ),
    ],
    "test_suggestions": [
        {
            "target_path": "tests/test_users.py",
            "scenario": "get_user rejects SQL metacharacters in user_id",
            "rationale": "Guards against the injection regression.",
            "example_code": 'def test_get_user_parameterised(conn):\n    assert get_user(conn, "1 OR 1=1") is None\n',
        }
    ],
}

VERIFY = {
    "verdicts": [
        {"index": 0, "verdict": "confirmed", "severity": "critical", "reason": "f-string SQL"},
        {"index": 1, "verdict": "confirmed", "severity": "medium", "reason": "slice bound"},
    ]
}


def scripted_responder(request: LLMRequest) -> str:
    tail = request.user[-80:]
    if "ChangeAnalysis" in tail:
        return json.dumps(ANALYSIS)
    if "ChunkReview" in tail:
        return json.dumps(CHUNK)
    if "VerificationResult" in tail:
        return json.dumps(VERIFY)
    raise AssertionError(f"unexpected prompt: {tail!r}")
