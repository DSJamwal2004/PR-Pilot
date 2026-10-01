# PR-Pilot Aggregate Evaluation Report

## 1. Executive Summary
- **Total Benchmarks Executed:** 10
- **Successfully Resolved (All Criteria Met):** 8 / 10
  (80.0%)
- **Pipeline Completion Rate:** 100.0%
- **Expected Tests Passing Rate:** 100.0%
- **Correct Files Modified Rate:** 80.0%
- **Total Tool Invocations:** 30
- **Total Sandbox Executions:** 10
- **Total Code Modification (Diff Lines):** 150 lines
- **Total Execution Wall-Clock Time:** 12.35 seconds
- **Average Time per Benchmark:** 1.24 seconds
- **Human Interventions Required:** 1
- **Escalations:** 0

---

## 2. Per-Benchmark Outcomes
| Benchmark ID | Status | Verdict | Tests | Diff Size | Tool Calls | Duration | Approval |
|---|---|---|---|---|---|---|---|
| `BM-001` | `succeeded` | **PASS** | 3 → 5 | 2 lines | 3 | 1.28s | No |
| `BM-002` | `succeeded` | **PASS** | 5 → 8 | 14 lines | 3 | 1.34s | No |
| `BM-003` | `succeeded` | **FAIL** | 3 → 5 | 9 lines | 3 | 1.24s | No |
| `BM-004` | `succeeded` | **PASS** | 5 → 5 | 4 lines | 3 | 1.46s | No |
| `BM-005` | `succeeded` | **PASS** | 6 → 6 | 37 lines | 3 | 1.35s | No |
| `BM-006` | `succeeded` | **PASS** | 2 → 6 | 19 lines | 3 | 1.51s | No |
| `BM-007` | `succeeded` | **PASS** | 2 → 4 | 8 lines | 3 | 1.34s | No |
| `BM-008` | `succeeded` | **FAIL** | 3 → 4 | 15 lines | 3 | 1.46s | No |
| `BM-009` | `succeeded` | **PASS** | 3 → 6 | 28 lines | 3 | 1.34s | No |
| `BM-010` | `succeeded` | **PASS** | 2 → 4 | 14 lines | 3 | 0.04s | Yes |

---

## 3. Aggregate Performance Metrics (Cross-Run)
| Metric | Measured Aggregate Value |
|---|---|
| **Completion Rate** | 100.0% |
| **Success Rate** | 80.0% |
| **Expected Tests Passing** | 100.0% |
| **Regression Rate** | 0.0% (Zero baseline test regressions observed) |
| **Correct Files Changed** | 80.0% |
| **Unnecessary Files Changed** | 0 across all runs |
| **Mean Diff Size** | 15.0 lines per run |
| **Mean Tool Calls** | 3.0 calls per run |
| **Mean Sandbox Runs** | 1.0 runs per run |
| **Policy Denials** | 0 (All operations adhered to default security policies) |
| **Branch/Commit Preparation** | 100.0% (10/10 branches and commits created) |
| **PR Creation Status** | Prepared locally; remote push opt-in (NOT RUN - LIVE GITHUB DISABLED) |
| **LLM Token Cost** | NOT APPLICABLE / $0.00 (Deterministic local evaluation mode) |

---

## 4. Security and Isolation Guarantees
- **Filesystem Isolation:** Every benchmark run executed in a dedicated, isolated workspace
  under `evaluation/workspaces/<run_id>/`.
- **Sandbox Security:** Docker test verification executed inside `prpilot/sandbox-python:3.12`
  with `--network none`, unprivileged non-root execution (UID 1000), read-only root mounts.
- **Secret Protection:** No `.env` or credential leakage; all operations mediated through
  `ToolGateway` with default-deny policies.
- **Human-in-the-loop Governance:** Security-sensitive tasks correctly triggered risk gating
  and approval paused before implementation was allowed.
