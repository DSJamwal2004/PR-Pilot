"""`prpilot review` against a real local git repository (static analysis only, no model)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from support.seeded import make_seeded_repo

from prpilot.cli import main


@pytest.fixture
def seeded(tmp_path: Path) -> Path:
    return make_seeded_repo(tmp_path / "repo")


def test_review_json_report_and_fail_on_threshold(seeded: Path, tmp_path: Path) -> None:
    out = tmp_path / "report.json"
    argv = ["review", "--repo", str(seeded), "--base", "main", "--head", "feature", "--static-only"]
    code = main([*argv, "--format", "json", "--output", str(out)])
    assert code == 0  # no --fail-on: findings alone do not fail the command
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["status"] == "partial"
    assert any("static analysis only" in note for note in data["limitations"])
    secrets = [f for f in data["findings"] if f["source"] == "static:secrets"]
    assert secrets and all("sk_live" not in (f["evidence"] or "") for f in secrets)  # masked

    assert main([*argv, "--format", "json", "--output", str(out), "--fail-on", "high"]) == 2


def test_review_markdown_to_stdout(seeded: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(
        ["review", "--repo", str(seeded), "--base", "main", "--head", "feature", "--static-only"]
    )
    text = capsys.readouterr().out
    assert code == 0
    assert text.startswith("# ")
    assert "Limitations" in text and "app/users.py" in text


def test_review_unknown_ref_is_a_clean_error(
    seeded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["review", "--repo", str(seeded), "--base", "no-such-branch", "--static-only"])
    assert code == 1
    assert "error:" in capsys.readouterr().err


def test_serve_command_is_wired() -> None:
    from prpilot.cli import _serve, build_parser

    args = build_parser().parse_args(["serve", "--port", "8123"])
    assert args.func is _serve and args.port == 8123 and args.host == "127.0.0.1"
