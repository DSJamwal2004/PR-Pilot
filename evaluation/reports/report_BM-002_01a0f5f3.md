# PR-Pilot Evaluation Report: BM-002

- **Benchmark ID:** BM-002
- **Run ID:** `01a0f5f3-ae80-7490-a02a-aec41c32f059`
- **Task ID:** `01a0f5f3-ae7c-7fd3-87da-941be690f653`
- **Category:** feature
- **Difficulty:** LOW
- **Execution Date:** 2026-10-01T05:33:13.131305+00:00
- **Duration:** 1.36 seconds
- **Overall Verdict:** **SUCCESS**

---

## 1. Task Definition
- **Title:** Add calculate_bulk_discount function to calculator.py
- **Description:** Please implement calculate_bulk_discount(items: list[tuple[float, int]]) -> float in calculator.py. Each item is a tuple of (unit_price, quantity). If total quantity >= 10, apply a 15% discount on the grand total. If total quantity >= 5 and < 10, apply a 10% discount. Otherwise, apply no discount. Raise ValueError('Quantity and price must be non-negative') if any price < 0 or quantity < 0.
- **Relevant Files:** `calculator.py`
- **Expected Tests:** `test_calculate_bulk_discount_tier_15_percent, test_calculate_bulk_discount_tier_10_percent, test_calculate_bulk_discount_negative_quantity_raises`

---

## 2. Quantitative Evaluation Metrics
| Metric | Value | Expected / Target |
|---|---|---|
| **Completion Status** | `succeeded` | `SUCCEEDED` |
| **Success** | `True` | `True` |
| **Tests Passing Before Run** | `5` | Baseline |
| **Tests Passing After Run** | `8` | All passing |
| **Expected Tests Passed** | `True` | `True` |
| **Total Tests Passed** | `8` | Total in suite |
| **Correct Files Changed** | `True` | `True` |
| **Unnecessary Files Changed** | `0` | `0` |
| **Diff Size (Lines Changed)** | `14` | Focused diff |
| **Iterations Used** | `0` | Bounded (≤ 3) |
| **Tool Calls** | `3` | Recorded |
| **Sandbox Executions** | `1` | Recorded |
| **Escalation Occurred** | `False` | `False` |
| **Human Intervention Required**| `False`| `False` |
| **PR / Branch Creation Success**| `True` | `True` |

---

## 3. Git Diff Analysis
```diff
diff --git a/calculator.py b/calculator.py
index 05130d1..25ba5eb 100644
--- a/calculator.py
+++ b/calculator.py
@@ -20,3 +20,17 @@ def calculate_discount(price: float, discount_percent: float) -> float:
         raise ValueError("Discount percent must be between 0 and 100")
 
     return price - (price * (discount_percent / 100.0))
+
+
+def calculate_bulk_discount(items: list[tuple[float, int]]) -> float:
+    """Calculate bulk discount based on total quantity tiers."""
+    for price, qty in items:
+        if price < 0 or qty < 0:
+            raise ValueError("Quantity and price must be non-negative")
+    total_qty = sum(qty for _, qty in items)
+    grand_total = sum(price * qty for price, qty in items)
+    if total_qty >= 10:
+        return round(grand_total * 0.85, 2)
+    elif total_qty >= 5:
+        return round(grand_total * 0.90, 2)
+    return round(grand_total, 2)

```

---

## 4. Execution Integrity & Security Observations
- **Execution Mode:** Real PR-Pilot pipeline (Worker -> LangGraph -> MCP -> Docker Sandbox).
- **Network Isolation:** Sandbox executed with `--network none`.
- **Capability Hardening:** Container executed under non-root UID with `--cap-drop ALL`.
- **Policy Enforcement:** All filesystem modifications passed through `ToolGateway` path jailing.
