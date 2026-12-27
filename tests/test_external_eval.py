"""The scoring rules used on the external benchmark (no network, no model)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from evaluation.review_eval import external


def test_benchmark_wrapper_is_removed_from_the_pull_request() -> None:
    body = (
        "## Code Review Bench PR #7\n**Original PR Title**: x\n"
        "**Original PR Description**: Adds a cache.\n\n**Original PR URL**: https://example.test"
    )
    assert external.original_text("Code Review Bench PR #7 - feat: cache", body) == (
        "feat: cache",
        "Adds a cache.",
    )


def test_a_match_needs_the_right_file_and_nearby_lines() -> None:
    issue = {"file_path": "a.py", "start_line": 50, "end_line": 52}

    def at(path: str, line: int) -> bool:
        return external.near(issue, {"path": path, "start_line": line, "end_line": line})

    assert at("a.py", 40) and at("a.py", 62)
    assert not at("a.py", 39) and not at("a.py", 63) and not at("b.py", 50)
    # Defects recorded without a location are left to the judge.
    unlocated = {"file_path": None, "start_line": None, "end_line": None}
    assert external.near(unlocated, {"path": "b.py", "start_line": 1, "end_line": 1})


def test_summary_counts_bugs_apart_from_rule_violations(tmp_path: Path) -> None:
    def save(folder: str, data: dict[str, Any]) -> None:
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "app-1.json").write_text(json.dumps(data), encoding="utf-8")

    save("reviews", {"findings": [{}, {}, {}]})
    save("judged", {"matches": [{"defect": 0, "finding": 1}, {"defect": 2, "finding": 1}]})
    issues = [{"rule_name": None}, {}, {"rule_name": "No prints"}]
    summary = external.summarise(tmp_path, "app", [{"number": 1, "issues": issues}])
    assert (summary["bugs"], summary["bugs_found"], summary["bug_recall"]) == (2, 1, 0.5)
    assert (summary["rules"], summary["rules_found"]) == (1, 1)
    assert summary["findings_not_in_ground_truth"] == 2
