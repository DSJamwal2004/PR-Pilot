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

## 8. Live Google Gemini API Evaluation (BM-001)

To verify the end-to-end evaluation integrity with a genuine commercial LLM, BM-001 was executed against the official Google Gemini API using `gemini-3.5-flash` with zero mock or simulated responses.

### Live Benchmark Metrics (BM-001)

| Metric | Measured Live Value | Expected / Specification |
|---|---|---|
| **Benchmark ID** | `BM-001` | `BM-001` |
| **Run ID** | `01a0f6da-6385-7990-88db-14a4b6e1c19c` | Generated UUID |
| **LLM Provider & Model** | Google Gemini (`gemini-3.5-flash`) | Live API via `GEMINI_API_KEY` |
| **Completion Status** | `escalated` | `SUCCEEDED` (agent hit max iterations) |
| **Success Verdict** | **`False`** | Objective evaluator evaluation |
| **Tests Before Run** | 3 passed | Baseline test suite |
| **Tests After Run** | 2 passed | Post-execution test suite |
| **Expected Tests Passed**| `False` | Unit assertions caught defect |
| **Correct Files Changed**| `True` (`calculator.py`) | Single-file scoped |
| **Unnecessary Files** | 0 | Policy-jailed workspace |
| **Diff Size** | 34 lines | Generated diff |
| **Iterations Used** | 3 (bounded maximum) | Iteration budget = 3 |
| **Tool Calls** | 10 tool invocations | Real MCP ToolGateway calls |
| **Sandbox Executions** | 3 container runs | `prpilot/sandbox-python:3.12` |
| **Duration** | 47.96 seconds | Real network & container time |
| **Escalation Occurred** | `True` | Escalated on test failure |
| **PR / Branch Prepared** | `False` | Blocked by failed test gate |
| **Gemini Prompt Tokens** | 154 tokens | Measured via `usageMetadata` |
| **Gemini Candidate Tokens**| 178 tokens | Measured via `usageMetadata` |
| **Gemini Total Tokens** | 1371 tokens (including thought tokens) | Measured via `usageMetadata` |

### Integrity Findings & Failure Analysis
- **Zero Simulation:** The live gateway contained no hardcoded heuristics or pre-baked diffs.
- **Genuine Failure Caught by Sandbox:** In `calculator.py`, Gemini generated auxiliary arithmetic functions (`add`, `subtract`, `multiply`, `divide`) and simplified `calculate_discount` to `return price - discount`, altering the exception message from `"Price cannot be negative"` to `"Price and discount must be non-negative"`. 
- **Automated Verification:** The Docker test sandbox (`prpilot/sandbox-python:3.12`) executed `pytest` and properly flagged the assertion mismatch. The LangGraph state machine iterated 3 times attempting resolution, and then escalated according to policy without false claims of success.
