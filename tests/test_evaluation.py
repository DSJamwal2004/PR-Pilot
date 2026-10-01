"""Tests for evaluation harness schemas, dataset loading, evaluator logic, and serialization."""

import json
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from evaluation.evaluator import ObjectiveEvaluator
from evaluation.models import BenchmarkCase, EvaluationRunResult, ReferenceSolution
from evaluation.runner import EvaluationRunner


def test_benchmark_schema_validation_valid():
    """Verify that a valid benchmark payload adheres to BenchmarkCase schema."""
    case = BenchmarkCase(
        benchmark_id="BM-TEST",
        category="bug_fix",
        difficulty="LOW",
        repository_template="tests/demo_repo",
        issue_title="Sample Title",
        issue_body="Sample Body",
        expected_behavior="Discount applies accurately",
        relevant_files=["calculator.py"],
        expected_tests=["test_sample"],
        reference_solution=ReferenceSolution(
            file="calculator.py",
            description="Fix defect",
        ),
    )
    assert case.benchmark_id == "BM-TEST"
    assert case.difficulty == "LOW"
    assert case.relevant_files == ["calculator.py"]


def test_benchmark_schema_validation_invalid():
    """Verify that missing required fields trigger validation error."""
    with pytest.raises(ValidationError):
        BenchmarkCase.model_validate({"benchmark_id": "BM-INVALID"})


def test_dataset_loading(tmp_path: Path):
    """Verify EvaluationRunner successfully loads benchmark definitions."""
    benchmarks_dir = tmp_path / "evaluation" / "benchmarks"
    benchmarks_dir.mkdir(parents=True)
    bm_file = benchmarks_dir / "BM-999.json"
    bm_data = {
        "benchmark_id": "BM-999",
        "category": "feature",
        "difficulty": "MEDIUM",
        "repository_template": "tests/demo_repo",
        "issue_title": "Test Title",
        "issue_body": "Test Body",
        "expected_behavior": "Feature behaves as specified",
        "relevant_files": ["foo.py"],
        "expected_tests": ["test_foo"],
        "reference_solution": {
            "file": "foo.py",
            "description": "Add feature",
        },
    }
    bm_file.write_text(json.dumps(bm_data), encoding="utf-8")

    runner = EvaluationRunner(base_dir=tmp_path)
    loaded = runner.load_benchmark("BM-999")
    assert loaded.benchmark_id == "BM-999"
    assert loaded.category == "feature"


def test_all_ten_benchmarks_valid_schema():
    """Verify that all 10 real benchmark cases (BM-001 to BM-010) load and validate schemas."""
    runner = EvaluationRunner()
    for idx in range(1, 11):
        bm_id = f"BM-{idx:03d}"
        case = runner.load_benchmark(bm_id)
        assert case.benchmark_id == bm_id
        assert case.category in [
            "bug_fix",
            "feature",
            "multi_file_feature",
            "test_guided_bug_fix",
            "refactoring",
            "validation",
            "test_correction",
            "multi_file_bug_fix",
            "edge_case",
            "security",
        ]
        assert case.difficulty in ["LOW", "MEDIUM", "HIGH"]
        assert len(case.relevant_files) >= 1
        assert len(case.expected_tests) >= 1
        assert case.reference_solution is not None


def test_evaluator_file_modifications(tmp_path: Path):
    """Test ObjectiveEvaluator correctly identifies modified files."""
    evaluator = ObjectiveEvaluator(template_root=tmp_path)

    # Empty repo dir without git changes
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    correct, extra = evaluator.inspect_file_modifications(repo_dir, ["calculator.py"])
    assert not correct
    assert extra == []


def test_evaluator_diff_size(tmp_path: Path):
    """Test diff size calculation fallback."""
    evaluator = ObjectiveEvaluator(template_root=tmp_path)
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    lines, diff_text = evaluator.calculate_diff_size(repo_dir)
    assert lines == 0
    assert diff_text == ""


def test_result_serialization_and_csv():
    """Verify EvaluationRunResult serializes to JSON and flat CSV row."""
    run_id = str(uuid4())
    task_id = str(uuid4())

    res = EvaluationRunResult(
        benchmark_id="BM-001",
        run_id=run_id,
        task_id=task_id,
        completion_status="succeeded",
        success=True,
        tests_before=3,
        tests_after=5,
        expected_tests_passed=True,
        total_tests_passed=5,
        correct_files_changed=True,
        unnecessary_files_changed=[],
        diff_size=2,
        iterations_used=0,
        tool_calls=3,
        sandbox_executions=1,
        escalation_occurred=False,
        human_intervention_required=False,
        pr_creation_success=True,
        duration_seconds=1.25,
    )

    data = json.loads(res.model_dump_json())
    assert data["benchmark_id"] == "BM-001"
    assert data["success"] is True

    csv_row = res.to_csv_row()
    assert csv_row["benchmark_id"] == "BM-001"
    assert csv_row["diff_size"] == 2
    assert csv_row["unnecessary_files_count"] == 0


def test_benchmark_runner_isolation(tmp_path: Path):
    """Verify that multiple runner instances use distinct workspace directories."""
    runner1 = EvaluationRunner(base_dir=tmp_path / "run1")
    runner2 = EvaluationRunner(base_dir=tmp_path / "run2")

    assert runner1.workspaces_root != runner2.workspaces_root
    assert runner1.results_dir != runner2.results_dir


def test_runner_missing_benchmark():
    """Verify that attempting to load a non-existent benchmark raises FileNotFoundError."""
    runner = EvaluationRunner()
    with pytest.raises(FileNotFoundError):
        runner.load_benchmark("NON_EXISTENT_ID")
