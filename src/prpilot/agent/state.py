"""AgentState definitions for LangGraph."""

from typing import Any, Literal, TypedDict
from uuid import UUID


class AgentState(TypedDict, total=False):
    """The graph state for an AgentRun."""

    # Identifiers
    run_id: UUID
    task_id: UUID
    repo_id: UUID | None
    base_sha: str | None

    # Payload
    issue_ref: dict[str, Any] | None
    understanding: dict[str, Any] | None
    repo_profile: dict[str, Any] | None
    baseline: dict[str, Any] | None
    context_pack_id: UUID | None
    plan_id: UUID | None
    risk_level: Literal["LOW", "MEDIUM", "HIGH"] | None

    # Counters and Budgets
    iteration: int
    max_iterations: int

    # State tracking
    current_change_id: UUID | None
    last_test_run_id: UUID | None
    failure_summary: dict[str, Any] | None
    review: dict[str, Any] | None
    pending_approval_id: UUID | None

    budget: dict[str, Any] | None
    cancel_requested: bool
    errors: list[dict[str, Any]]

    # Commit and Pull Request state
    commit_sha: str | None
    branch_name: str | None
    pr_number: int | None
    pushed: bool
    base_branch: str | None

    # LLM execution metrics
    llm_metrics: dict[str, Any] | None
