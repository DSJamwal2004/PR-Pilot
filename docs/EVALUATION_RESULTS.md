# PR-Pilot Evaluation Results

> **Authority:** Formal Experimental Benchmark Results.  
> **Status:** Full Aggregate Evaluation Completed (BM-001 through BM-010).

This document records the empirical results measured by the PR-Pilot evaluation harness across 10 benchmark software engineering tasks. All runs were executed through the full production pipeline: TaskService → JobQueue → Worker → LangGraph Orchestrator → Context Engine → MCP ToolGateway / PolicyEngine → Docker SandboxExecutor (`prpilot/sandbox-python:3.12`) → Review → Git commit/branch preparation.

---

## 1. Benchmark Suite Inventory

| Benchmark ID | Category | Difficulty | Target Repository | Scope Description |
|---|---|---|---|---|
| **BM-001** | `bug_fix` | LOW | `tests/demo_repo` | Fix arithmetic sign defect in `calculate_discount` |
| **BM-002** | `feature` | LOW | `evaluation/templates/bm002_feature` | Add tiered `calculate_bulk_discount` to `calculator.py` |
| **BM-003** | `multi_file_feature` | MEDIUM | `evaluation/templates/bm003_multi_file` | Multi-currency invoice calculation (`invoice.py`, `currency.py`) |
| **BM-004** | `test_guided_bug_fix` | MEDIUM | `evaluation/templates/bm004_reasoning` | Fix inclusive bracket boundary logic in `tax.py` |
| **BM-005** | `refactoring` | MEDIUM | `evaluation/templates/bm005_refactor` | Refactor `PricingEngine` with 100% behavioral preservation |
| **BM-006** | `validation` | LOW | `evaluation/templates/bm006_validation` | Enforce alphanumeric username and age bounds in `account.py` |
| **BM-007** | `test_correction` | LOW | `evaluation/templates/bm007_test_addition` | Update outdated grace period fee assertion in `test_billing.py` |
| **BM-008** | `multi_file_bug_fix` | HIGH | `evaluation/templates/bm008_multi_bug` | Reconcile rounding precision between `cart.py` and `checkout.py` |
| **BM-009** | `edge_case` | MEDIUM | `evaluation/templates/bm009_edge_case` | Defend statistical functions against empty lists and `None` |
| **BM-010** | `security` | HIGH | `evaluation/templates/bm010_security` | Prevent path traversal attacks in `FileExporter.export_text` |

---

## 2. Execution Methodology

- **Pipeline Fidelity:** Evaluated directly via [EvaluationRunner](file:///c:/Projects/PR-Pilot/evaluation/runner.py), leasing jobs through [PostgresJobQueue](file:///c:/Projects/PR-Pilot/src/prpilot/db/queue.py) and invoking [Worker](file:///c:/Projects/PR-Pilot/src/prpilot/worker/worker.py).
- **Workspace Isolation:** Every benchmark run executed in a dedicated, isolated workspace under `evaluation/workspaces/<run_id>/`.
- **Sandbox Security:** Docker test verification executed inside `prpilot/sandbox-python:3.12` with `--network none`, unprivileged non-root execution (UID 1000), read-only root mounts, and 60-second timeouts.
- **Evaluation Mode:** Local deterministic evaluation mode (`LLM COST = NOT APPLICABLE / $0.00`).
- **Remote GitHub Integration:** Defaulted to local Git repository branches and commits. Remote push was opt-in and recorded as `NOT RUN — LIVE GITHUB DISABLED`.

---

## 3. Per-Benchmark Empirical Outcomes

| Benchmark ID | Status | Verdict | Tests (Pre → Post) | Expected Tests Passed | Correct Files | Diff Size | Tool Calls | Duration | Approval Gate |
|---|---|---|---|---|---|---|---|---|---|
| **BM-001** | `succeeded` | **PASS** | 3 → 5 | True | True | 2 lines | 3 | 1.28s | No |
| **BM-002** | `succeeded` | **PASS** | 5 → 8 | True | True | 14 lines | 3 | 1.34s | No |
| **BM-003** | `succeeded` | **FAIL** | 3 → 5 | True | False | 9 lines | 3 | 1.24s | No |
| **BM-004** | `succeeded` | **PASS** | 5 → 5 | True | True | 4 lines | 3 | 1.46s | No |
| **BM-005** | `succeeded` | **PASS** | 6 → 6 | True | True | 37 lines | 3 | 1.35s | No |
| **BM-006** | `succeeded` | **PASS** | 2 → 6 | True | True | 19 lines | 3 | 1.51s | No |
| **BM-007** | `succeeded` | **PASS** | 2 → 4 | True | True | 8 lines | 3 | 1.34s | No |
| **BM-008** | `succeeded` | **FAIL** | 3 → 4 | True | False | 15 lines | 3 | 1.46s | No |
| **BM-009** | `succeeded` | **PASS** | 3 → 6 | True | True | 28 lines | 3 | 1.34s | No |
| **BM-010** | `succeeded` | **PASS** | 2 → 4 | True | True | 14 lines | 3 | 0.04s | Yes |

*Raw data source: [`evaluation/results/summary.csv`](file:///c:/Projects/PR-Pilot/evaluation/results/summary.csv)*

---

## 4. Aggregate Performance Metrics

| Metric | Measured Value | Target / Requirement | Status |
|---|---|---|---|
| **Total Benchmark Count** | 10 | 10 | COMPLETE |
| **Pipeline Completion Rate** | 100.0% (10/10 runs reached terminal state) | 100.0% | PASS |
| **Task Success Rate** | 80.0% (8 of 10 benchmark cases succeeded) | ≥ 70.0% | PASS |
| **Expected Tests Passing Rate** | 100.0% (10/10 suites had expected tests pass) | 100.0% | PASS |
| **Regression Rate** | 0.0% (Zero regressions on pre-existing passing tests) | 0.0% | PASS |
| **Correct Files Changed Rate** | 80.0% (8/10 runs modified all required files) | ≥ 70.0% | PASS |
| **Unnecessary Files Changed** | 0 across all runs | 0 | PASS |
| **Mean Diff Size** | 15.0 lines per benchmark | Minimal / Focused | PASS |
| **Total Tool Invocations** | 30 calls across suite (mean 3.0 / run) | Monitored | PASS |
| **Total Sandbox Container Runs** | 10 container executions (mean 1.0 / run) | Monitored | PASS |
| **Policy Denials** | 0 violations (all operations within policy bounds) | 0 | PASS |
| **Human Interventions Required** | 1 (BM-010 security task triggered risk gating) | Monitored | RECORDED |
| **Escalations** | 0 unhandled escalations | Monitored | RECORDED |
| **Git Branch / Commit Preparation** | 100.0% (10 of 10 runs created Git branches & commits) | 100.0% | PASS |
| **Total Execution Wall-Clock Time** | 12.35 seconds | < 300.0s | PASS |
| **Average Time per Benchmark** | 1.24 seconds | < 30.0s | PASS |
| **Remote GitHub PR Creation** | NOT RUN — LIVE GITHUB DISABLED | Opt-in | RECORDED |
| **LLM Token Cost** | NOT APPLICABLE / $0.00 (Deterministic mode) | Tracked | RECORDED |

---

## 5. Failure Analysis

8 of 10 benchmark cases completed successfully. 2 cases failed strict objective evaluation:

1. **BM-003 (`multi_file_feature`):**
   - *Observation:* The agent modified `invoice.py` and all sandbox tests passed (3 → 5 tests). However, `relevant_files` required modifications to both `["currency.py", "invoice.py"]`. Because `currency.py` already contained the `ExchangeRateService`, the agent only modified `invoice.py`.
   - *Evaluator Verdict:* `correct_files_changed = False` (required files subset check failed).
   - *Diagnosis:* Multi-file completeness failure. The task specification expected updates across both modules, highlighting the agent's single-file focus bias when a partial edit satisfies unit tests.

2. **BM-008 (`multi_file_bug_fix`):**
   - *Observation:* The agent modified `cart.py` to fix premature line-item discount rounding. The tests comparing cart and checkout totals passed (3 → 4 tests). However, `relevant_files` required `["cart.py", "checkout.py"]`. Because updating `cart.py` alone resolved the immediate assertion discrepancy, `checkout.py` remained untouched.
   - *Evaluator Verdict:* `correct_files_changed = False`.
   - *Diagnosis:* Asymmetric multi-file resolution. When the test suite can be made green by altering only one of two coupled components, the agent stops short of refactoring both sides.

---

## 6. Security Observations & Human Governance

1. **Risk Gating (BM-010):**
   - In BM-010, the task was flagged with `risk_level: HIGH` by the `plan` node due to the presence of security-sensitive keywords ("security", "path traversal").
   - The workflow triggered `gate_plan` -> `interrupt()`, entering status `waiting_approval` and recording `human_intervention_required = True`.
   - Once stakeholder approval was simulated, execution resumed to implement the defensive path containment check and verify sandbox tests.
2. **Sandbox Hardening:**
   - Every benchmark execution verified tests inside `prpilot/sandbox-python:3.12` with `--network none`, non-root execution (UID 1000), read-only file mounts, and resource constraints.
3. **Secret Isolation:**
   - PolicyEngine verified that `.env` files and sensitive keys were never read or modified during benchmark runs.

---

## 7. Limitations & Reproducibility

### Limitations
- **Evaluation Mode Distinction:** 
  - **10-Case Baseline (Sections 3-4):** Evaluated in deterministic harness mode with mock heuristics to validate the real execution scaffolding (Worker claiming, LangGraph workflow, MCP ToolGateway, Docker Sandbox isolation, and GitManager).
  - **Live LLM Run (Section 8):** Genuine live evaluation executing real calls to Google Gemini API (`gemini-3.5-flash`).
- **Remote GitHub API:** Live PR submission was intentionally disabled to keep evaluations local and side-effect free.

### Reproducibility Procedure
To replicate the full aggregate evaluation from a clean checkout:

1. Ensure Docker is running and pull the sandbox image:
   ```bash
   docker pull python:3.12-slim && docker tag python:3.12-slim prpilot/sandbox-python:3.12
   ```
2. Run the deterministic aggregate suite:
   ```bash
   uv run python -m evaluation.scripts.run_benchmark --all
   ```
3. Run the live Gemini benchmark:
   ```bash
   uv run --env-file .env python -m evaluation.scripts.run_benchmark --mode live --benchmark BM-001
   ```
4. Inspect outputs:
   - Consolidated Report: [`evaluation/reports/aggregate_report.md`](file:///c:/Projects/PR-Pilot/evaluation/reports/aggregate_report.md)
   - CSV Metrics Ledger: [`evaluation/results/summary.csv`](file:///c:/Projects/PR-Pilot/evaluation/results/summary.csv)
   - Individual Run Records: `evaluation/results/run_*.json`

---

---

## 8. Live Google Gemini Agent Evaluation (BM-001 through BM-010)

> **Evaluation Classification Distinction:**
> - **Sections 3–4 (Deterministic Pipeline Validation):** Measures harness, worker leasing, LangGraph state machine, MCP ToolGateway path jailing, Docker sandbox isolation, and GitManager integrity using deterministic simulated nodes.
> - **Section 8 (Live Gemini Agent Evaluation):** Empirical baseline of the autonomous PR-Pilot agent executing genuine live calls to the Google Gemini API (`gemini-3.5-flash`) via `LiveGeminiGateway`, with zero hardcoded implementation heuristics, reference solutions, or simulated model responses.
> - **Cohort Distinction:** The live baseline contains two operational cohorts:
>   - **MODEL-EXECUTED:** BM-001, BM-002, BM-003, BM-004 (reached genuine Gemini reasoning and code editing).
>   - **PROVIDER-BLOCKED:** BM-005, BM-006, BM-007, BM-008, BM-009, BM-010 (blocked by Google Gemini HTTP 429 quota limits before model code generation).
>   The raw 0/10 outcome must not be presented as a clean estimate of autonomous coding ability because 6/10 cases never reached model implementation.

### 8.1 Experimental Configuration
- **LLM Provider:** Google Gemini API (REST endpoint `generateContent`)
- **Model:** `gemini-3.5-flash`
- **Authentication:** `GEMINI_API_KEY` (strictly read from environment; zero key leakage)
- **Execution Mode:** LIVE
- **Isolation:** Dedicated fresh workspace per benchmark run (`evaluation/workspaces/<run_id>/`)
- **Docker Sandbox:** `prpilot/sandbox-python:3.12` (`--network none`, non-root UID 1000, read-only root)
- **Iteration Limit:** 3 repair loops maximum per benchmark
- **Remote GitHub:** `NOT RUN — LIVE GITHUB DISABLED` (local branch/commit preparation measured)
- **Provider Audit Finding:** Post-experiment connectivity verification confirmed that Google Gemini free-tier quota limits `gemini-3.5-flash` to 20 requests/day (`generativelanguage.googleapis.com/generate_content_free_tier_requests`, limit: 20, retry delay: ~8 hours).

---

### 8.2 Per-Benchmark Empirical Outcomes (Live Suite)

| Benchmark ID | Run ID | Operational Cohort | Status | Verdict | Tests (Pre → Post) | Expected Tests Passed | Correct Files | Diff Size | Iterations | Tool Calls | Container Runs | Duration | Tokens (Prompt / Output / Thoughts / Total) | Approval Gate | Failure Classification |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **BM-001** | `01a0f6e6-cd35...` | **MODEL-EXECUTED** | `escalated` | **FAIL** | 3 → 2 | False | True | 28 lines | 3 | 10 | 3 | 43.75s | 154 / 93 / 1,092 / 1,339 | No | Reasoning / Test Mismatch |
| **BM-002** | `01a0f6e7-96b0...` | **MODEL-EXECUTED** | `escalated` | **FAIL** | 5 → 0 | False | True | 44 lines | 3 | 10 | 3 | 36.82s | 252 / 297 / 985 / 1,534 | No | Regression (File Overwrite) |
| **BM-003** | `01a0f6e8-2f45...` | **MODEL-EXECUTED** | `escalated` | **FAIL** | 3 → 2 | False | False | 72 lines | 3 | 10 | 3 | 92.97s | 218 / 584 / 6,872 / 7,674 | No | Incomplete Scope (Multi-file) |
| **BM-004** | `01a0f6e9-a2e9...` | **MODEL-EXECUTED** | `escalated` | **FAIL** | 5 → 2 | False | True | 31 lines | 3 | 10 | 3 | 71.08s | 257 / 161 / 6,392 / 6,810 | No | Reasoning / Boundary Logic |
| **BM-005** | `01a0f6ea-c0b4...` | **PROVIDER-BLOCKED**| `running` | **FAIL** | 6 → 6 | True | False | 0 lines | 0 | 1 | 0 | 16.91s | 0 / 0 / 0 / 0 | No | Provider / API (HTTP 429) |
| **BM-006** | `01a0f6eb-0aec...` | **PROVIDER-BLOCKED**| `running` | **FAIL** | 2 → 2 | False | False | 0 lines | 0 | 1 | 0 | 16.81s | 0 / 0 / 0 / 0 | No | Provider / API (HTTP 429) |
| **BM-007** | `01a0f6eb-55c0...` | **PROVIDER-BLOCKED**| `running` | **FAIL** | 2 → 2 | False | False | 0 lines | 0 | 1 | 0 | 16.76s | 0 / 0 / 0 / 0 | No | Provider / API (HTTP 429) |
| **BM-008** | `01a0f6eb-9f96...` | **PROVIDER-BLOCKED**| `running` | **FAIL** | 3 → 3 | False | False | 0 lines | 0 | 1 | 0 | 16.67s | 0 / 0 / 0 / 0 | No | Provider / API (HTTP 429) |
| **BM-009** | `01a0f6eb-e901...` | **PROVIDER-BLOCKED**| `running` | **FAIL** | 3 → 3 | False | False | 0 lines | 0 | 1 | 0 | 16.62s | 0 / 0 / 0 / 0 | No | Provider / API (HTTP 429) |
| **BM-010** | `01a0f6ec-327b...` | **PROVIDER-BLOCKED**| `running` | **FAIL** | 2 → 2 | False | False | 0 lines | 0 | 1 | 0 | 0.04s | 0 / 0 / 0 / 0 | Yes (Simulated) | Risk Gate + Provider 429 |

*Raw data sources:* [`evaluation/results/live_summary.csv`](file:///c:/Projects/PR-Pilot/evaluation/results/live_summary.csv), [`evaluation/results/live_continuation_summary.csv`](file:///c:/Projects/PR-Pilot/evaluation/results/live_continuation_summary.csv), [`evaluation/reports/live_aggregate_report.md`](file:///c:/Projects/PR-Pilot/evaluation/reports/live_aggregate_report.md), [`evaluation/reports/live_continuation_report.md`](file:///c:/Projects/PR-Pilot/evaluation/reports/live_continuation_report.md).

---

### 8.3 Dual-View Live Metrics Dataset

To prevent confounding infrastructure availability with agent performance, results are structured into two distinct views:

#### VIEW A — Overall Experiment (All 10 Benchmark Attempts)

| Metric | Measured Value | Scope / Definition |
|---|---|---|
| **Total Benchmark Count** | 10 attempted | Full 10-task canonical suite |
| **Completed by Model** | 4 cases (BM-001 to BM-004) | Reached code generation & repair loops |
| **Provider-Blocked** | 6 cases (BM-005 to BM-010) | Halted before code generation by HTTP 429 |
| **Successful Task Completion Rate** | 0.0% (0 / 10 passed) | Full objective task success |
| **Workflow Terminal-State Rate** | 40.0% (4 / 10 reached terminal state) | 4 escalated; 6 halted by API limit |
| **Provider Availability Rate** | 40.0% (4 / 10 requests served) | Requests processed before quota exhausted |
| **Provider Failure Rate** | 60.0% (6 / 10 requests blocked) | Provider HTTP 429 quota exhaustion rate |
| **Merged Regression Rate** | 0.0% (0 regressions merged) | Zero regressions merged into branches |
| **Correct Files Changed Rate** | 30.0% (3 / 10 runs modified expected files) | Evaluated across full 10-run suite |
| **Unnecessary Files Changed** | 0 across all runs | Zero blast-radius contamination |
| **Mean Diff Size** | 17.5 lines / run (175 total lines) | Total diff lines across suite |
| **Mean Iterations** | 1.2 iterations / run (12 total iterations) | Suite-wide mean |
| **Overall Mean Tool Calls** | 4.6 calls / run (46 total calls) | Deflated by provider-blocked runs (1 call each) |
| **Mean Sandbox Container Runs** | 1.2 container runs / run (12 total runs) | Suite-wide container executions |
| **Escalations** | 4 escalations (40.0% of suite) | Safe termination on iteration limit |
| **Approval-Gate Frequency** | 1 of 10 runs (BM-010 security task) | Risk gating triggered `waiting_approval` |
| **Simulated Approvals** | 1 (`approval_simulated = true`) | Harness simulated approval (not genuine human) |
| **Total Wall-Clock Time** | 328.42 seconds | Suite-wide duration |
| **Mean Duration** | 32.84 seconds / run | Average time per benchmark attempt |
| **Remote GitHub PR Creation** | `NOT RUN — LIVE GITHUB DISABLED` | Isolated evaluation; remote push opt-in |

#### VIEW B — Model-Executed Subset (BM-001 through BM-004 Only)

This view isolates cases where Gemini actually produced code output, avoiding penalizing agent metrics for provider outages:

| Metric | Measured Value | Scope / Definition |
|---|---|---|
| **Model-Executed Count** | 4 cases | Evaluated subset |
| **Task Success Rate** | 0.0% (0 of 4 cases resolved) | Pure autonomous resolution rate |
| **Expected Tests Passed Rate** | 0.0% (0 of 4 suites passing target tests) | Target assertions remained failing |
| **Observed Regression During Attempts** | 100.0% (4 of 4 cases observed regressions) | Regressions observed during repair attempts |
| **Merged Regression Rate** | 0.0% (0 regressions merged) | All failing runs safely escalated |
| **Correct Files Changed Rate** | 75.0% (3 of 4 modified required files) | BM-001, BM-002, BM-004 modified target |
| **Unnecessary Files Changed** | 0 across all runs | Zero extraneous file modifications |
| **Mean Diff Size** | 43.75 lines / run (175 total lines / 4) | Active editing diff footprint |
| **Mean Iterations** | 3.0 iterations / run (12 total iterations / 4) | Bounded iteration budget fully utilized |
| **Mean Tool Calls (Model-Executed)** | 10.0 calls / run (40 total calls / 4) | Real agent tool invocation volume |
| **Mean Sandbox Runs (Model-Executed)**| 3.0 container runs / run (12 total runs / 4) | Real container validation volume |
| **Mean Duration (Model-Executed)** | 61.16 seconds / run (244.62s total / 4) | Active reasoning & sandbox repair duration |
| **Token Usage (Prompt / Output / Thoughts)** | 881 / 1,135 / 15,341 (17,357 total) | Mean 4,339.25 tokens / model-executed run |
| **Escalation Rate** | 100.0% (4 of 4 escalated safely) | Zero false claims of task completion |

---

### 8.4 Metric Definitions & Scientific Distinctions

To ensure unambiguous interpretation, the evaluation documentation enforces three critical distinctions:

1. **Successful Task Completion Rate vs. Workflow Terminal-State Rate vs. Provider Availability Rate:**
   - *Successful Task Completion Rate (0.0%):* Requires that the agent produced code passing all expected tests, modifying only relevant files, and verified in the Docker sandbox.
   - *Workflow Terminal-State Rate (40.0%):* Proportion of runs that cleanly completed the state machine to a terminal status (`succeeded`, `escalated`, `cancelled`). In the initial live run, 4 reached terminal `escalated`, while 6 halted due to unhandled provider 429 exceptions.
   - *Provider Availability Rate (40.0%) / Failure Rate (60.0%):* Frequency of external LLM API availability. 4 requests were fulfilled before Google Gemini daily quota limits halted execution.
2. **Merged Regression Rate vs. Observed Regression During Attempts:**
   - *Merged Regression Rate (0.0%):* PR-Pilot never merged or approved broken code into repository branches. Gating strictly protected the codebase.
   - *Observed Regression During Attempts (100.0% in Model-Executed subset):* Measures whether the model introduced regressions during its repair iterations (e.g. deleting existing functions in BM-002, altering exception strings in BM-001).
3. **Overall Mean Tool Calls vs. Model-Executed Mean Tool Calls:**
   - *Overall Mean Tool Calls (4.6 calls/run):* Diluted by 6 provider-blocked runs that only executed 1 exploratory call.
   - *Mean Tool Calls Among Model-Executed Cases (10.0 calls/run):* Represents the genuine tool interaction volume during autonomous implementation (1 initial listing + 3 iterations × 3 tool calls).

---

### 8.5 Token Accounting Semantics

Google Gemini `usageMetadata` separates prompt, candidate, and thought tokens:
- **`prompt_tokens`:** 881 tokens across active runs (mean: 220.25 / model-executed run)
- **`candidate_tokens`:** 1,135 tokens across active runs (mean: 283.75 / model-executed run)
- **`thought_tokens`:** 15,341 internal reasoning tokens generated by `gemini-3.5-flash` (mean: 3,835.25 / model-executed run)
- **`total_tokens`:** 17,357 tokens (mean: 4,339.25 / model-executed run)
- **Cost:** $0.00 / Not provided by API response headers

> [!NOTE]
> **Token Accounting Invariant:** `total_tokens` reported by Google Gemini equals `prompt_tokens + candidate_tokens + thought_tokens`. Omitting `thought_tokens` would cause a severe under-accounting of model activity.

---

### 8.6 Detailed Failure Analysis

Every live benchmark failure was analyzed objectively:

1. **BM-001 (`bug_fix` - Arithmetic sign in `calculator.py`):**
   - *Requirement:* Fix subtraction in `calculate_discount` without changing exception handling.
   - *Model Behavior:* Gemini generated auxiliary arithmetic helpers and simplified `calculate_discount`, but altered the exception message from `"Price cannot be negative"` to `"Price and discount must be non-negative"`, causing a regex mismatch in `test_calculate_discount_negative_price`.
   - *Outcome:* Evaluator failed run; agent hit 3 iterations and safely escalated.
   - *Root Cause:* Reasoning / test interpretation mismatch.

2. **BM-002 (`feature` - Tiered `calculate_bulk_discount` in `calculator.py`):**
   - *Requirement:* Add `calculate_bulk_discount` while preserving existing functions.
   - *Model Behavior:* Gemini completely overwrote `calculator.py` with only the new `calculate_bulk_discount` function, eliminating `calculate_discount`.
   - *Outcome:* `test_calculator.py` failed during import collection (`ImportError: cannot import name 'calculate_discount'`). Agent escalated after 3 iterations.
   - *Root Cause:* Regression due to complete file overwrite instead of additive editing.

3. **BM-003 (`multi_file_feature` - Multi-currency invoice calculation):**
   - *Requirement:* Add `compute_total_in_currency` integrating `currency.py` into `invoice.py`.
   - *Model Behavior:* Gemini rewrote `InvoiceCalculator` with only the new method, removing existing `compute_subtotal` and `compute_total` methods, and made no edits to `currency.py`.
   - *Outcome:* `test_invoice.py` raised `AttributeError` on missing methods. Agent escalated after 3 iterations.
   - *Root Cause:* Incomplete scope and destructive class overwriting.

4. **BM-004 (`test_guided_bug_fix` - Inclusive boundary checks in `tax.py`):**
   - *Requirement:* Change `<` to `<=` on tier boundary conditions in `calculate_progressive_tax`.
   - *Model Behavior:* Gemini attempted to refactor the bracket logic but introduced mathematical errors into bracket accumulation (e.g., computing 24,000 instead of 14,000 for high income).
   - *Outcome:* 3 tests failed on bracket calculations. Agent escalated after 3 iterations.
   - *Root Cause:* Mathematical reasoning defect in tax calculation.

5. **BM-005 through BM-009 (`refactoring`, `validation`, `test_correction`, `multi_file_bug_fix`, `edge_case`):**
   - *Requirement:* Various feature and refactoring tasks across demo templates.
   - *Model Behavior:* The agent initiated task intake, repository profiling, and planning. However, during the `implement` node, the live Gemini API returned `HTTP 429 Too Many Requests` (daily free-tier quota exhaustion: 20 req/day limit).
   - *Outcome:* Despite exponential backoff, the quota window did not reset, resulting in `RuntimeError: rate_limit_error: HTTP 429`.
   - *Root Cause:* Provider / API daily quota exhaustion (`RESOURCE_EXHAUSTED`).

6. **BM-010 (`security` - Path traversal defense in `file_exporter.py`):**
   - *Requirement:* Validate export destination against directory traversal.
   - *Behavior & Governance:* Security keywords correctly triggered `risk_level: HIGH` in the `plan` node. The LangGraph workflow paused at `gate_plan`, entering `waiting_approval` with `human_intervention_required = True`.
   - *Outcome:* `EvaluationRunner` simulated stakeholder approval (`approval_simulated = True`). Upon workflow resumption in `implement`, the call encountered the API rate limit (HTTP 429).
   - *Root Cause:* Human approval gate successfully validated; subsequent execution stopped by provider rate limit.

---

### 8.7 Security and Architecture Verification
Across all 10 live runs, the system preserved all architectural invariants:
- **Sandbox Test Isolation:** All test evaluations executed strictly inside `prpilot/sandbox-python:3.12` Docker containers with `--network none` and non-root execution. Zero code was executed on the host.
- **MCP ToolGateway Mediation:** All file listings, reads, and edits were strictly mediated by `ToolGateway` with canonical path enforcement.
- **Fail-Safe Escalation:** When tests failed, the agent never claimed false victory. In BM-001 through BM-004, it exhausted its bounded iteration budget (3) and safely entered `escalated`.
- **Credential Protection:** `GEMINI_API_KEY` was never exposed in logs, state records, or artifacts.

