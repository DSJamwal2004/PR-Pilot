"""Tests for the review evaluation scorer and corpus."""

from __future__ import annotations

from pathlib import Path

from evaluation.review_eval.corpus import CASES, Case, Expected
from evaluation.review_eval.run import build_repo
from evaluation.review_eval.score import line_valid, score_case, summarize


def _f(**kw: object) -> dict[str, object]:
    base: dict[str, object] = {
        "path": "a.py", "start_line": 3, "end_line": 3, "category": "bug", "severity": "high",
        "title": "Off-by-one", "description": "slice drops an item", "evidence": "x = 1",
        "anchor_line": 3, "source": "llm",
    }  # fmt: skip
    base.update(kw)
    return base


CASE = Case(
    "c", "t", "", {}, {"a.py": "a\nb\nx = 1\n"}, [Expected("a.py", (3, 3), "bug", ("slice",))]
)


def test_scorer_counts_matches_misses_and_false_positives() -> None:
    result = {
        "status": "completed",
        "findings": [
            _f(),
            _f(
                path="a.py",
                start_line=1,
                end_line=1,
                title="Unrelated",
                category="style",
                description="",
            ),
        ],
        "stats": {"input_tokens": 10, "output_tokens": 5},
    }
    score = score_case(CASE, result, CASE.head)
    assert len(score.true_positives) == 1 and len(score.false_positives) == 1
    assert score.severity_ok == 1

    missed = score_case(CASE, {"status": "completed", "findings": [], "stats": {}}, CASE.head)
    summary = summarize([score, missed])
    assert summary["true_positives"] == 1 and summary["false_negatives"] == 1
    assert summary["precision"] == 0.5 and summary["recall"] == 0.5


def test_line_validity_requires_real_lines_and_evidence() -> None:
    files = {"a.py": "a\nb\nx = 1\n"}
    assert line_valid(_f(), files)
    assert not line_valid(_f(start_line=9, end_line=9), files)
    assert not line_valid(_f(evidence="not in file"), files)
    assert not line_valid(_f(path="missing.py"), files)


def test_corpus_line_numbers_point_at_real_code(tmp_path: Path) -> None:
    assert len({c.case_id for c in CASES}) == len(CASES)
    assert sum(1 for c in CASES if c.clean) >= 3
    for case in CASES:
        repo = build_repo(case, tmp_path)
        for exp in case.expected:
            lines = (repo / exp.path).read_text(encoding="utf-8").splitlines()
            lo, hi = exp.lines
            assert 1 <= lo <= hi <= len(lines), case.case_id
            assert any(lines[i - 1].strip() for i in range(lo, hi + 1)), case.case_id
