# PR-Pilot Evaluation Report: BM-009

- **Benchmark ID:** BM-009
- **Run ID:** `01a0f6eb-e901-7502-a065-974a2b3876c3`
- **Task ID:** `01a0f6eb-e8fe-7171-84e9-87168f3f0f90`
- **Category:** edge_case
- **Difficulty:** MEDIUM
- **Execution Date:** 2026-10-01T10:04:29.658032+00:00
- **Duration:** 16.62 seconds
- **Overall Verdict:** **FAILED**

---

## 1. Task Definition
- **Title:** Handle empty datasets and None elements in calculate_mean and calculate_median
- **Description:** In stats.py, calculate_mean and calculate_median crash with unhandled ZeroDivisionError when passed an empty list, and crash with generic TypeError when a list contains None. Please add defensive guards: 1) if values is empty, raise ValueError('Dataset cannot be empty'); 2) if any element in values is None or not a float/int, raise TypeError('All elements must be numeric').
- **Relevant Files:** `stats.py`
- **Expected Tests:** `test_calculate_mean_standard, test_calculate_median_odd, test_calculate_median_even, test_calculate_mean_empty_raises, test_calculate_median_empty_raises, test_calculate_mean_none_element_raises`

---

## 2. Quantitative Evaluation Metrics
| Metric | Value | Expected / Target |
|---|---|---|
| **Completion Status** | `running` | `SUCCEEDED` |
| **Success** | `False` | `True` |
| **Tests Passing Before Run** | `3` | Baseline |
| **Tests Passing After Run** | `3` | All passing |
| **Expected Tests Passed** | `False` | `True` |
| **Total Tests Passed** | `3` | Total in suite |
| **Correct Files Changed** | `False` | `True` |
| **Unnecessary Files Changed** | `0` | `0` |
| **Diff Size (Lines Changed)** | `0` | Focused diff |
| **Iterations Used** | `0` | Bounded (≤ 3) |
| **Tool Calls** | `1` | Recorded |
| **Sandbox Executions** | `0` | Recorded |
| **Escalation Occurred** | `False` | `False` |
| **Human Intervention Required**| `False`| `False` |
| **PR / Branch Creation Success**| `False` | `True` |

---

## 3. Git Diff Analysis
```diff
(No diff generated)
```

---

## 4. Execution Integrity & Security Observations
- **Execution Mode:** Real PR-Pilot pipeline (Worker -> LangGraph -> MCP -> Docker Sandbox).
- **Network Isolation:** Sandbox executed with `--network none`.
- **Capability Hardening:** Container executed under non-root UID with `--cap-drop ALL`.
- **Policy Enforcement:** All filesystem modifications passed through `ToolGateway` path jailing.
