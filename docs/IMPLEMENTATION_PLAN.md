# PR-Pilot Implementation Plan

**Authority:** Level 8. **Status:** Draft.

This document describes the step-by-step technical implementation path for PR-Pilot based on `MILESTONES.md`.

## Phase 0: Bootstrap (Current)
- Complete docs analysis.
- Create missing documentation.
- Establish repository skeleton.
- Set up pyproject.toml and basic QA configuration.

## Phase 1: Project Foundation
- Implement typed Configuration (Pydantic Settings).
- Implement structured logging (structlog).
- Setup FastAPI with a basic health endpoint.
- Add `mypy --strict`, `ruff`, and `import-linter`.
- Gate: `make check` passes, `/health` returns 200.

## Phase 2: Database and API Foundation
- Add SQLAlchemy 2.0 (async psycopg3) and Alembic.
- Define core models: `Task`, `AgentRun`, `Job`.
- Implement `TaskService` and basic `SKIP LOCKED` job queue.
- Gate: `pytest` with testcontainers database tests pass.

## Phase 3: Sandbox Execution
- Build Docker container `prpilot/sandbox-python:3.12`.
- Implement `SandboxExecutor` (prepare, run, collect).
- Enforce network none, ro mounts, timeouts, memory limits.
- Gate: Complete `tests/sandbox/` security suite passes (fork bomb, OOM, network egress blocked).

## Phase 4: GitHub Integration
- Setup `githubkit` or `httpx` with GitHub App JWT auth.
- Handle `issues.labeled` webhook.
- Implement host-side `GitManager` for cloning repos securely.
- Gate: E2E test webhook -> clone repo into workspace.

## Phase 5: Repository Context Engine
- Implement `fs-server` logic for reading files.
- Implement AST parsing for Python symbols.
- Implement ripgrep bindings.
- Gate: Can retrieve context pack within a specified token budget.

## Phase 6: MCP Tool Layer & Policy Engine
- Setup official MCP Python SDK.
- Implement `ToolGateway` client.
- Implement `PolicyEngine` (deterministic rules).
- Gate: MCP call blocked by policy doesn't run; valid call runs and returns sanitized output.

## Phase 7: LangGraph Agent Orchestrator
- Setup LangGraph with `langgraph-checkpoint-postgres`.
- Implement `AgentState`.
- Define nodes: `understand`, `plan`, `implement`, `test`, `review`.
- Gate: LangGraph state machine transitions correctly match `AGENT_WORKFLOW.md`.

## Phase 8: E2E Loop & Pull Request
- Wire LLM to LangGraph via `LLMGateway`.
- Implement testing loop.
- Implement git push to `pr-pilot/*` branch.
- Gate: Agent can fix a simple bug in a dummy repo and open a PR.

## Phase 9: Hardening, Observability, Dashboard
- OpenTelemetry and Prometheus integration.
- Minimal React + Vite UI.
- Eval harness execution.
