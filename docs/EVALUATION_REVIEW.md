# PR-Pilot Evaluation Review & Benchmark Specification

> **Authority:** Capstone Evaluation Contract.  
> **Status:** Active / Verified Baseline.

---

## 1. Overview & Evaluation Architecture

The PR-Pilot Evaluation Harness provides an objective, reproducible benchmark environment to measure PR-Pilot as an autonomous software-engineering agent. 

A foundational requirement of the evaluation harness is that **it must exercise the real, end-to-end PR-Pilot system without architectural bypasses or fake execution paths**:

```
Benchmark Task Definition
          ↓
  Evaluation Runner
          ↓
  TaskService (Ingestion & DB Transaction)
          ↓
  PostgresJobQueue (Lease & SKIP LOCKED)
          ↓
  Worker Daemon
          ↓
  LangGraph Agent (18 State Machine Nodes & Checkpoints)
          ↓
  Repository Context Engine (AST Indexing & Ripgrep Search)
          ↓
  MCP ToolGateway (Policy Engine & Canonical Path Jailing)
          ↓
  Docker Sandbox Execution (Network None, Cap Drop ALL)
          ↓
  GitManager (Hardened Git Checkout, Commit & Push)
          ↓
  Objective Evaluator (Diff, State & Test Verification)
          ↓
  Evaluation Artifacts (JSON, CSV & Markdown Reports)
```

---

## 2. Benchmark Design & Dataset Structure

Each benchmark case is formally defined in a machine-readable JSON format (`evaluation/benchmarks/<ID>.json`) adhering to the `BenchmarkCase` Pydantic schema:

- **`benchmark_id`**: Canonical identifier (e.g., `BM-001`).
- **`category`**: Software engineering category (`bug_fix`, `feature`, `test`, `multi_file`).
- **`difficulty`**: Subjective difficulty rating (`LOW`, `MEDIUM`, `HIGH`).
- **`repository_template`**: File path to the template repository representing the initial state.
- **`issue_title` / `issue_body`**: The exact task prompt presented to the agent.
- **`relevant_files`**: List of files expected to be modified to resolve the task.
- **`expected_tests`**: Specific tests expected to transition to passing.
- **`reference_solution`**: Isolated metadata detailing the target modification. **Reference solutions are kept strictly isolated and never exposed to the agent context or prompts.**

---

## 3. Execution Flow & Lifecycle

For each benchmark task, the `EvaluationRunner` coordinates the following lifecycle:

1. **Benchmark Ingestion**: Reads and validates the benchmark metadata schema.
2. **Isolated Workspace Provisioning**:
   - Creates a unique workspace directory `$WORKSPACES_ROOT/{run_id}/`.
   - Seeds `repo/` from the benchmark template and initializes a clean Git history.
   - Mirrors repository code to `sandbox_view/` excluding `.git`.
3. **Pre-Run Baseline Measurement**:
   - Executes the test suite in the Docker sandbox on `sandbox_view/` before the agent runs.
   - Records `tests_before` (number of passing tests in initial broken state).
4. **Real Ingestion & Queueing**:
   - Calls `TaskService.create_task()` to create the `Task`, initial `AgentRun`, and queue `Job`.
5. **Worker & Agent Execution**:
   - A dedicated `Worker` leases the job via `PostgresJobQueue.lease()`.
   - The compiled LangGraph agent executes all lifecycle nodes (`receive` → `understand` → `analyze_repo` → `retrieve_context` → `plan` → `gate_plan` → `implement` → `test` → `review` → `gate_sensitive` → `commit` → `open_pr` → `complete`).
   - All code edits occur through `ToolGateway` (`fs.edit_file`) and all test executions occur through `SandboxTools` (`sandbox.run_tests`) inside Docker.
6. **Post-Run State Collection**:
   - Retrieves the persisted `AgentRun` record and LangGraph checkpoint state.
7. **Objective Evaluation**:
   - `ObjectiveEvaluator` computes git diff, verifies target file modifications, detects unnecessary file changes, and executes a post-run test check in the Docker sandbox.
8. **Artifact Generation**:
   - Writes detailed JSON results to `evaluation/results/run_<run_id>.json`.
   - Appends a summary row to `evaluation/results/summary.csv`.
   - Generates a human-readable Markdown report in `evaluation/reports/report_<benchmark_id>_<run_id[:8]>.md`.

---

## 4. Quantitative Metric Definitions

The evaluation harness records the following metrics for every execution:

| Metric | Type | Source | Definition |
|---|---|---|---|
| `benchmark_id` | `str` | Benchmark metadata | Identifier of the evaluated task. |
| `run_id` | `UUID` | `AgentRun.id` | Unique ID of the execution run. |
| `task_id` | `UUID` | `Task.id` | Unique ID of the ingested task. |
| `completion_status` | `str` | `AgentRun.status` | Terminal database state (`succeeded`, `failed`, `escalated`, `cancelled`). |
| `success` | `bool` | `ObjectiveEvaluator` | `True` only if run succeeded, post-tests passed, correct files changed, and no extra files were modified. |
| `tests_before` | `int` | Sandbox baseline | Number of tests passing prior to agent modification. |
| `tests_after` | `int` | Sandbox post-check | Number of tests passing after agent modification. |
| `expected_tests_passed`| `bool` | Sandbox post-check | Whether target regression tests passed. |
| `total_tests_passed` | `int` | Sandbox post-check | Total tests passing across the entire suite. |
| `correct_files_changed`| `bool` | Git status/diff | Whether all files in `relevant_files` were modified. |
| `unnecessary_files_changed`| `list[str]` | Git status/diff | Files modified outside `relevant_files`. |
| `diff_size` | `int` | Git diff | Net lines changed (added + deleted lines in git diff). |
| `iterations_used` | `int` | Graph state | Count of repair/fix iterations executed. |
| `tool_calls` | `int` | `InstrumentedToolGateway` | Total tool invocations routed through `ToolGateway`. |
| `sandbox_executions` | `int` | `InstrumentedToolGateway` | Total container executions (`sandbox.*` tools). |
| `escalation_occurred` | `bool` | Run state | `True` if task escalated due to ambiguity or iteration exhaustion. |
| `human_intervention_required` | `bool` | Graph state | `True` if an approval interrupt was paused for operator input. |
| `pr_creation_success` | `bool` | Graph / GitManager | `True` if git branch created, commit pushed, and PR prepared. |
| `duration_seconds` | `float` | Timer | Total wall-clock execution duration in seconds. |
| `failure_category` | `str?`| Error classification | Category of failure if task did not succeed. |

---

## 5. Validation Methodology

The evaluation harness strictly relies on **deterministic, objective validators**:
- **No LLM Judging:** Evaluation does not ask an LLM whether the code "looks good." Success is measured through physical sandbox test execution and deterministic Git diff inspection.
- **Pre/Post Regression Delta:** Baseline test counts are captured before execution and compared against post-execution counts.
- **Blast Radius Verification:** Modification of files outside `relevant_files` is flagged as an unnecessary change and impacts the overall `success` verdict.

---

## 6. Run Isolation Model

Cross-run contamination is strictly prevented:
- **Filesystem Isolation:** Every run operates in a unique directory tree (`$WORKSPACES_ROOT/{run_id}/`) containing separate `repo/`, `sandbox_view/`, and `out/` partitions.
- **Database Isolation:** Evaluation runs utilize dedicated, in-memory transactional database sessions with freshly applied metadata schemas.
- **Container Isolation:** Every sandbox run generates an ephemeral Docker container (`prpilot-{run_id}-{exec_id}`) destroyed automatically upon command completion.

---

## 7. Security Considerations

The evaluation harness adheres to all system architectural invariants:
- Untrusted repository code is **never** executed on the host. Pre-run and post-run tests are executed solely inside `prpilot/sandbox-python:3.12` Docker containers.
- Sandbox runs enforce `--network none`, `--cap-drop ALL`, and read-only root filesystems.
- The evaluation harness does not bypass `PolicyEngine` or `ToolGateway`.

---

## 8. Known Instrumentation Gaps & Limitations

1. **Token Accounting:** Per-node prompt token counts are estimated via `ContextPacker` but live LLM provider token headers depend on live API billing responses.
2. **Live GitHub Opt-In:** Evaluation runs by default against local template fixtures. Live GitHub PR posting (`GitHubClient.create_pull_request`) remains an opt-in test requiring live GitHub App credentials.
3. **Ecosystem Scope:** Currently focused on Python/pytest suites per the MVP baseline.

---

## 9. Reproducibility Instructions

To execute the benchmark evaluation:

```bash
# Ensure Docker is running
docker info

# Execute single benchmark (e.g. BM-001 or BM-002)
uv run python -m evaluation.scripts.run_benchmark --benchmark BM-001

# Execute the full 10-case aggregate evaluation suite
uv run python -m evaluation.scripts.run_benchmark --all
```

All machine-readable results are appended to `evaluation/results/summary.csv`, individual run JSON records are stored in `evaluation/results/run_<run_id>.json`, and the consolidated aggregate report is generated at `evaluation/reports/aggregate_report.md`.

---

## 10. Live LLM Gateway Architecture: Google Gemini API

To address the findings of the Evaluation Integrity Audit, the live LLM integration was migrated to the official Google Gemini API via `LiveGeminiGateway` in `src/prpilot/agent/llm.py`:

- **Provider:** Google Gemini REST API (`https://generativelanguage.googleapis.com/v1beta/models/<model>:generateContent`).
- **Default Live Model:** `gemini-3.5-flash` (configurable via `PRPILOT_GEMINI_MODEL`).
- **Authentication:** Read strictly from `GEMINI_API_KEY` environment variable. Never printed, logged, or exposed in commits.
- **Resilience:** Implements exponential backoff on HTTP 429 (rate limit) and HTTP 503 (transient overload).
- **Tool Interoperability:** Uses MCP `ToolGateway` with path jailing for filesystem reading and editing.
- **Verification Status:** Full 10-case baseline suite (`BM-001` through `BM-010`) executed in live mode. Output recorded in `evaluation/results/live_summary.csv`, `evaluation/results/live_continuation_summary.csv`, `evaluation/reports/live_aggregate_report.md`, and `evaluation/reports/live_continuation_report.md`.
- **Integrity & Cohort Findings:** Confirmed zero simulation. All code modifications, tool executions, and sandbox test runs were driven dynamically. In cases where tests failed, the system safely escalated after iteration exhaustion without false claims of success:
  - **Model-Executed Cohort (BM-001 through BM-004):** Reached live model implementation. Exhausted iteration limits and safely escalated. Produced 17,357 total tokens (including 15,341 thought tokens) and 40 tool calls across 12 sandbox test executions. Zero breaking changes were merged to repository branches.
  - **Provider-Blocked Cohort (BM-005 through BM-010):** Halted in the `implement` node due to Google Gemini free-tier daily quota exhaustion (`generativelanguage.googleapis.com/generate_content_free_tier_requests`, limit: 20/day, HTTP 429 RESOURCE_EXHAUSTED). Provider availability failures are categorized as infrastructure limitations, not agent reasoning defects.
- **Reporting Views:** Preserved historical data across **VIEW A** (Overall Suite: 10 attempts, 4 completed by model, 6 provider-blocked, 0 merged regressions, 4 escalations) and **VIEW B** (Model-Executed Subset: 4 cases, 0% task success rate, 100% escalation rate, 75% correct files changed, 0% unnecessary files changed, 10.0 mean tool calls/run).



