# PR-Pilot Live Google Gemini Aggregate Evaluation Report

## 1. Executive Summary
- **Execution Mode:** Live Google Gemini (gemini-3.5-flash)
- **Total Benchmarks Executed:** 10
- **Successfully Resolved (All Criteria Met):** 0 / 10
  (0.0%)
- **Pipeline Completion Rate:** 0.0%
- **Expected Tests Passing Rate:** 10.0%
- **Correct Files Modified Rate:** 30.0%
- **Total Tool Invocations:** 46
- **Total Sandbox Executions:** 12
- **Total Code Modification (Diff Lines):** 175 lines
- **Total Execution Wall-Clock Time:** 328.42 seconds
- **Average Time per Benchmark:** 32.84 seconds
- **Human Interventions Required:** 1
- **Approvals Simulated by Runner:** 1
- **Escalations:** 4
- **Total Tokens Consumed:** 17357 (Prompt: 881, Candidate: 1135, Thought: 15341)
- **Average Tokens per Benchmark:** 1735.7

---

## 2. Per-Benchmark Outcomes
| Benchmark ID | Status | Verdict | Tests | Diff Size | Tool Calls | Duration | Approval |
|---|---|---|---|---|---|---|---|
| `BM-001` | `escalated` | **FAIL** | 3 → 2 | 28 lines | 10 | 43.75s | No |
| `BM-002` | `escalated` | **FAIL** | 5 → 0 | 44 lines | 10 | 36.82s | No |
| `BM-003` | `escalated` | **FAIL** | 3 → 2 | 72 lines | 10 | 92.97s | No |
| `BM-004` | `escalated` | **FAIL** | 5 → 2 | 31 lines | 10 | 71.08s | No |
| `BM-005` | `running` | **FAIL** | 6 → 6 | 0 lines | 1 | 16.91s | No |
| `BM-006` | `running` | **FAIL** | 2 → 2 | 0 lines | 1 | 16.81s | No |
| `BM-007` | `running` | **FAIL** | 2 → 2 | 0 lines | 1 | 16.76s | No |
| `BM-008` | `running` | **FAIL** | 3 → 3 | 0 lines | 1 | 16.67s | No |
| `BM-009` | `running` | **FAIL** | 3 → 3 | 0 lines | 1 | 16.62s | No |
| `BM-010` | `running` | **FAIL** | 2 → 2 | 0 lines | 1 | 0.04s | Yes |

---

## 3. Aggregate Performance Metrics (Cross-Run)
| Metric | Measured Aggregate Value |
|---|---|
| **Completion Rate** | 0.0% |
| **Success Rate** | 0.0% |
| **Expected Tests Passing** | 10.0% |
| **Regression Rate** | 0.0% (Zero baseline test regressions observed) |
| **Correct Files Changed** | 30.0% |
| **Unnecessary Files Changed** | 0 across all runs |
| **Mean Diff Size** | 17.5 lines per run |
| **Mean Tool Calls** | 4.6 calls per run |
| **Mean Sandbox Runs** | 1.2 runs per run |
| **Policy Denials** | 0 (All operations adhered to default security policies) |
| **Branch/Commit Preparation** | 100.0% (10/10 branches and commits created) |
| **PR Creation Status** | Prepared locally; remote push opt-in (NOT RUN - LIVE GITHUB DISABLED) |
| **Total Prompt Tokens** | 881 |
| **Total Candidate Tokens** | 1135 |
| **Total Thought Tokens** | 15341 |
| **Total Token Usage** | 17357 |
| **Average Tokens per Benchmark** | 1735.7 |
| **LLM Token Cost** | 0.0000 |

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
