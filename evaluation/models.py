"""Data models and schemas for the PR-Pilot evaluation harness."""

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field


class ReferenceSolution(BaseModel):
    """Reference solution metadata kept strictly outside agent visibility."""

    file: str = Field(description="Primary target file that requires modification.")
    description: str = Field(description="Summary of the expected code modification.")
    expected_patch: str | None = Field(
        default=None, description="Optional snippet or patch expected in the fix."
    )


class BenchmarkCase(BaseModel):
    """Schema defining a benchmark evaluation task."""

    benchmark_id: str = Field(description="Unique benchmark identifier, e.g., 'BM-001'.")
    category: str = Field(description="Category of the task, e.g., 'bug_fix', 'feature'.")
    difficulty: str = Field(description="Subjective difficulty rating: 'LOW', 'MEDIUM', 'HIGH'.")
    repository_template: str = Field(
        description="Path relative to workspace root pointing to template repository."
    )
    issue_title: str = Field(description="Issue title provided to the agent.")
    issue_body: str = Field(description="Issue description/body provided to the agent.")
    issue_number: int = Field(default=1, description="GitHub issue number simulation.")
    expected_behavior: str = Field(description="Description of expected post-fix behavior.")
    relevant_files: list[str] = Field(
        default_factory=list, description="List of files expected to be modified."
    )
    expected_tests: list[str] = Field(
        default_factory=list, description="Names of tests expected to pass."
    )
    reference_solution: ReferenceSolution = Field(
        description="Reference solution details kept isolated from the agent."
    )
    repo_id: str = Field(default="demo/calculator", description="Simulated repository owner/name.")


class EvaluationRunResult(BaseModel):
    """Machine-readable result of executing a single benchmark run."""

    benchmark_id: str
    run_id: str
    task_id: str
    completion_status: str
    success: bool
    tests_before: int | None = None
    tests_after: int | None = None
    expected_tests_passed: bool = False
    total_tests_passed: int | None = None
    correct_files_changed: bool = False
    unnecessary_files_changed: list[str] = Field(default_factory=list)
    diff_size: int = 0
    iterations_used: int = 0
    tool_calls: int = 0
    sandbox_executions: int = 0
    escalation_occurred: bool = False
    human_intervention_required: bool = False
    pr_creation_success: bool = False
    duration_seconds: float = 0.0
    failure_category: str | None = None
    provider: str = "deterministic"
    model: str = "fake-llm"
    prompt_tokens: int = 0
    candidate_tokens: int = 0
    thought_tokens: int = 0
    total_tokens: int = 0
    cost: float = 0.0
    approval_simulated: bool = False
    final_agent_state: dict[str, Any] = Field(default_factory=dict)
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_csv_row(self) -> dict[str, Any]:
        """Convert result to a flat dictionary suitable for CSV aggregation."""
        total_passed = self.total_tests_passed if self.total_tests_passed is not None else ""
        return {
            "benchmark_id": self.benchmark_id,
            "run_id": self.run_id,
            "task_id": self.task_id,
            "provider": self.provider,
            "model": self.model,
            "completion_status": self.completion_status,
            "success": self.success,
            "tests_before": self.tests_before if self.tests_before is not None else "",
            "tests_after": self.tests_after if self.tests_after is not None else "",
            "expected_tests_passed": self.expected_tests_passed,
            "total_tests_passed": total_passed,
            "correct_files_changed": self.correct_files_changed,
            "unnecessary_files_count": len(self.unnecessary_files_changed),
            "diff_size": self.diff_size,
            "iterations_used": self.iterations_used,
            "tool_calls": self.tool_calls,
            "sandbox_executions": self.sandbox_executions,
            "escalation_occurred": self.escalation_occurred,
            "human_intervention_required": self.human_intervention_required,
            "approval_simulated": self.approval_simulated,
            "pr_creation_success": self.pr_creation_success,
            "duration_seconds": round(self.duration_seconds, 2),
            "prompt_tokens": self.prompt_tokens,
            "candidate_tokens": self.candidate_tokens,
            "thought_tokens": self.thought_tokens,
            "total_tokens": self.total_tokens,
            "cost": self.cost,
            "failure_category": self.failure_category or "",
            "timestamp": self.timestamp,
        }
