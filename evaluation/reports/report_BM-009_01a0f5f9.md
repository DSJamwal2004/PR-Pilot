# PR-Pilot Evaluation Report: BM-009

- **Benchmark ID:** BM-009
- **Run ID:** `01a0f5f9-0251-7221-8057-9bb0c1d800d4`
- **Task ID:** `01a0f5f9-024c-7353-8e45-ad39fffdcad5`
- **Category:** edge_case
- **Difficulty:** MEDIUM
- **Execution Date:** 2026-10-01T05:38:55.916312+00:00
- **Duration:** 1.34 seconds
- **Overall Verdict:** **SUCCESS**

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
| **Completion Status** | `succeeded` | `SUCCEEDED` |
| **Success** | `True` | `True` |
| **Tests Passing Before Run** | `3` | Baseline |
| **Tests Passing After Run** | `6` | All passing |
| **Expected Tests Passed** | `True` | `True` |
| **Total Tests Passed** | `6` | Total in suite |
| **Correct Files Changed** | `True` | `True` |
| **Unnecessary Files Changed** | `0` | `0` |
| **Diff Size (Lines Changed)** | `28` | Focused diff |
| **Iterations Used** | `0` | Bounded (≤ 3) |
| **Tool Calls** | `3` | Recorded |
| **Sandbox Executions** | `1` | Recorded |
| **Escalation Occurred** | `False` | `False` |
| **Human Intervention Required**| `False`| `False` |
| **PR / Branch Creation Success**| `True` | `True` |

---

## 3. Git Diff Analysis
```diff
diff --git a/stats.py b/stats.py
index a73c3c5..196e9c0 100644
--- a/stats.py
+++ b/stats.py
@@ -2,29 +2,25 @@
 
 
 def calculate_mean(values: list[float]) -> float:
-    """Calculate arithmetic mean of a list of numbers.
-
-    Raises:
-        ValueError: If values list is empty.
-        TypeError: If any value is None or not a float/int.
-    """
-    # Defect: omits empty list check, causing ZeroDivisionError,
-    # and fails to validate None values before summing
+    """Calculate arithmetic mean of a list of numbers."""
+    if not values:
+        raise ValueError("Dataset cannot be empty")
+    for v in values:
+        if v is None or not isinstance(v, (int, float)):
+            raise TypeError("All elements must be numeric")
     return sum(values) / len(values)
 
 
 def calculate_median(values: list[float]) -> float:
-    """Calculate median of a list of numbers.
-
-    Raises:
-        ValueError: If values list is empty.
-        TypeError: If any value is None or not a float/int.
-    """
-    # Defect: omits empty check and None checks
+    """Calculate median of a list of numbers."""
+    if len(values) == 0:
+        raise ValueError("Dataset cannot be empty")
+    for v in values:
+        if v is None or not isinstance(v, (int, float)):
+            raise TypeError("All elements must be numeric")
     sorted_vals = sorted(values)
     n = len(sorted_vals)
     mid = n // 2
-
     if n % 2 == 1:
         return float(sorted_vals[mid])
     else:

```

---

## 4. Execution Integrity & Security Observations
- **Execution Mode:** Real PR-Pilot pipeline (Worker -> LangGraph -> MCP -> Docker Sandbox).
- **Network Isolation:** Sandbox executed with `--network none`.
- **Capability Hardening:** Container executed under non-root UID with `--cap-drop ALL`.
- **Policy Enforcement:** All filesystem modifications passed through `ToolGateway` path jailing.
