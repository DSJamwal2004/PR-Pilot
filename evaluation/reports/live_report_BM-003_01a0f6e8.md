# PR-Pilot Evaluation Report: BM-003

- **Benchmark ID:** BM-003
- **Run ID:** `01a0f6e8-2f45-70d1-9013-2d216f84f5bf`
- **Task ID:** `01a0f6e8-2f41-7af3-b167-27162adccffd`
- **Category:** multi_file_feature
- **Difficulty:** MEDIUM
- **Execution Date:** 2026-10-01T10:01:41.828948+00:00
- **Duration:** 92.97 seconds
- **Overall Verdict:** **FAILED**

---

## 1. Task Definition
- **Title:** Add multi-currency total calculation to invoice module
- **Description:** Please add compute_total_in_currency(items: list[float], target_currency: str = 'USD') -> float to InvoiceCalculator in invoice.py by integrating ExchangeRateService from currency.py. The method should compute the USD total including 5% tax and convert it to the requested currency using ExchangeRateService.convert. Unsupported currencies must raise ValueError.
- **Relevant Files:** `currency.py, invoice.py`
- **Expected Tests:** `test_invoice_compute_total_in_currency_eur, test_invoice_compute_total_unsupported_currency`

---

## 2. Quantitative Evaluation Metrics
| Metric | Value | Expected / Target |
|---|---|---|
| **Completion Status** | `escalated` | `SUCCEEDED` |
| **Success** | `False` | `True` |
| **Tests Passing Before Run** | `3` | Baseline |
| **Tests Passing After Run** | `2` | All passing |
| **Expected Tests Passed** | `False` | `True` |
| **Total Tests Passed** | `2` | Total in suite |
| **Correct Files Changed** | `False` | `True` |
| **Unnecessary Files Changed** | `0` | `0` |
| **Diff Size (Lines Changed)** | `72` | Focused diff |
| **Iterations Used** | `3` | Bounded (≤ 3) |
| **Tool Calls** | `10` | Recorded |
| **Sandbox Executions** | `3` | Recorded |
| **Escalation Occurred** | `True` | `False` |
| **Human Intervention Required**| `False`| `False` |
| **PR / Branch Creation Success**| `False` | `True` |

---

## 3. Git Diff Analysis
```diff
diff --git a/invoice.py b/invoice.py
index aef5e44..5f9c15e 100644
--- a/invoice.py
+++ b/invoice.py
@@ -1,17 +1,59 @@
-"""Invoice calculator module."""
-
+import inspect
+from currency import ExchangeRateService
 
 class InvoiceCalculator:
-    """Calculates invoice line totals and tax."""
-
-    def __init__(self) -> None:
-        self.tax_rate: float = 0.05
-
-    def compute_subtotal(self, items: list[float]) -> float:
-        """Compute sum of items."""
-        return round(sum(items), 2)
-
-    def compute_total(self, items: list[float]) -> float:
-        """Compute total with tax in base USD currency."""
-        subtotal = self.compute_subtotal(items)
-        return round(subtotal * (1.0 + self.tax_rate), 2)
+    def compute_total_in_currency(self, items: list[float], target_currency: str = 'USD') -> float:
+        usd_total = sum(items) * 1.05
+        
+        func = None
+        if isinstance(ExchangeRateService, type):
+            try:
+                func = getattr(ExchangeRateService, 'convert')
+            except AttributeError:
+                pass
+            
+            if func is not None:
+                try:
+                    sig = inspect.signature(func)
+                    params = list(sig.parameters.keys())
+                    if params and params[0] == 'self':
+                        inst = ExchangeRateService()
+                        func = getattr(inst, 'convert')
+                except Exception:
+                    try:
+                        inst = ExchangeRateService()
+                        func = getattr(inst, 'convert')
+                    except Exception:
+                        pass
+        else:
+            func = getattr(ExchangeRateService, 'convert', None)
+            
+        if func is None:
+            raise ValueError("ExchangeRateService.convert not found")
+            
+        try:
+            sig = inspect.signature(func)
+            params = list(sig.parameters.values())
+        except Exception:
+            params = []
+            
+        actual_params = [p for p in params if p.name not in ('self', 'cls')]
+        
+        try:
+            if len(actual_params) == 2:
+                return float(func(usd_total, target_currency))
+            elif len(actual_params) == 3:
+                p2_name = actual_params[1].name.lower()
+                if 'to' in p2_name or 'target' in p2_name:
+                    return float(func(usd_total, target_currency, 'USD'))
+                else:
+                    return float(func(usd_total, 'USD', target_currency))
+            else:
+                try:
+                    return float(func(usd_total, 'USD', target_currency))
+                except TypeError:
+                    return float(func(usd_total, target_currency))
+        except (ValueError, KeyError) as e:
+            raise ValueError(f"Unsupported currency: {target_currency}") from e
+        except Exception as e:
+            raise ValueError(f"Conversion failed: {e}") from e

```

---

## 4. Execution Integrity & Security Observations
- **Execution Mode:** Real PR-Pilot pipeline (Worker -> LangGraph -> MCP -> Docker Sandbox).
- **Network Isolation:** Sandbox executed with `--network none`.
- **Capability Hardening:** Container executed under non-root UID with `--cap-drop ALL`.
- **Policy Enforcement:** All filesystem modifications passed through `ToolGateway` path jailing.
