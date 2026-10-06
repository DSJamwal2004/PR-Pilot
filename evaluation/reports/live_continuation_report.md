# PR-Pilot Live Gemini Baseline Evaluation Continuation Report

> **Authority:** Formal Baseline Completion & Provider Audit Record.  
> **Status:** Provider Connectivity Audit Completed; Baseline Dataset Reconciled.  
> **Execution Mode:** Live Commercial LLM Integration (Google Gemini API: `gemini-3.5-flash`).

---

## 1. Executive Summary & Verification Findings

This report documents the verification, classification, and empirical results of the **live Google Gemini baseline evaluation** following the rate-limit investigation.

### 1.1 Provider Connectivity Verification Findings
Prior to executing any benchmark tasks, a minimal harmless connectivity check was conducted against the Google Gemini API (`gemini-3.5-flash:generateContent`) without transmitting benchmark prompts. 

The verification empirically determined that **the provider quota remains unavailable**:
- **HTTP Status Code:** `429 Too Many Requests`
- **Error Status:** `RESOURCE_EXHAUSTED`
- **Quota Metric:** `generativelanguage.googleapis.com/generate_content_free_tier_requests`
- **Quota Limit:** `20 requests per day per project per model`
- **Model Identified:** `gemini-3.5-flash`
- **Retry Delay Reported by Provider:** `29,026 seconds` (~8.06 hours)
- **API Error Message:**
  ```json
  {
    "error": {
      "code": 429,
      "message": "You exceeded your current quota, please check your plan and billing details... Quota exceeded for metric: generativelanguage.googleapis.com/generate_content_free_tier_requests, limit: 20, model: gemini-3.5-flash. Please retry in 8h3m46.490957463s.",
      "status": "RESOURCE_EXHAUSTED"
    }
  }
  ```

### 1.2 Evaluation Stop Condition
Per Section 3 and Section 13 of the evaluation protocol:
- Because the provider quota returned HTTP 429 rather than accepting requests, execution immediately halted to prevent artificial burst traffic or synthetic result fabrication.
- **BM-005 through BM-010 are explicitly classified as `provider_blocked`**.
- Zero heuristic short-circuits, mocked responses, or model substitutions were introduced.

---

## 2. Experimental Classification: Model-Executed vs. Provider-Blocked

The original 10-run live baseline dataset is preserved intact and classified into two distinct operational cohorts:

### 2.1 Model-Executed Cohort (BM-001 through BM-004)
These 4 tasks reached genuine Gemini LLM reasoning and code implementation loops:
- **BM-001 (`bug_fix` - `calculator.py`):** Model engaged across 3 repair loops; altered exception text causing test failure; safely escalated.
- **BM-002 (`feature` - `calculator.py`):** Model engaged across 3 repair loops; completely overwrote target file omitting existing functions; safely escalated.
- **BM-003 (`multi_file_feature` - `invoice.py` / `currency.py`):** Model engaged across 3 repair loops; single-file edit bias and method truncation; safely escalated.
- **BM-004 (`test_guided_bug_fix` - `tax.py`):** Model engaged across 3 repair loops; bracket accumulation arithmetic error; safely escalated.

### 2.2 Provider-Blocked Cohort (BM-005 through BM-010)
These 6 tasks reached repository profiling and planning, but were halted at the entry of the `implement` node when calling the Google Gemini API due to HTTP 429 daily free-tier exhaustion:
- **BM-005 (`refactoring`):** Provider blocked (HTTP 429).
- **BM-006 (`validation`):** Provider blocked (HTTP 429).
- **BM-007 (`test_correction`):** Provider blocked (HTTP 429).
- **BM-008 (`multi_file_bug_fix`):** Provider blocked (HTTP 429).
- **BM-009 (`edge_case`):** Provider blocked (HTTP 429).
- **BM-010 (`security`):** Risk gate triggered `waiting_approval`; approval simulated (`approval_simulated = true`); subsequently provider blocked (HTTP 429).

> [!IMPORTANT]
> Provider failures are strictly classified as infrastructure availability events, **not** agent reasoning or autonomous coding performance failures. Presenting the raw 0/10 as an unadjusted agent success rate is statistically invalid because 60% of the benchmark suite never reached model code generation.

---

## 3. Dual-View Dataset Presentation

### VIEW A — Overall Experiment (All 10 Benchmark Attempts)

| Metric | Measured Value | Scope / Definition |
|---|---|---|
| **Total Benchmark Attempts** | 10 | Complete benchmark suite |
| **Model-Executed Tasks** | 4 (40.0%) | BM-001 through BM-004 |
| **Provider-Blocked Tasks** | 6 (60.0%) | BM-005 through BM-010 |
| **Successful Task Completion** | 0 / 10 (0.0%) | All criteria verified |
| **Workflow Terminal-State Rate** | 40.0% | 4 escalated terminal; 6 unhandled API limit |
| **Provider Availability Rate** | 40.0% | Requests served before daily limit |
| **Provider Failure Rate** | 60.0% | Blocked by HTTP 429 quota exhaustion |
| **Merged Regression Rate** | 0.0% | Zero regressions merged into branches |
| **Correct Files Changed** | 3 / 10 (30.0%) | Evaluated across all 10 runs |
| **Unnecessary Files Changed** | 0 | Zero extraneous files touched |
| **Total Tool Invocations** | 46 calls | 4.6 calls / attempt |
| **Total Sandbox Container Runs** | 12 runs | 1.2 runs / attempt |
| **Total Wall-Clock Time** | 328.42s | 32.84s / attempt |
| **Total Tokens Consumed** | 17,357 tokens | 1,735.7 tokens / attempt |
| **Remote GitHub PR Creation** | NOT RUN | Live GitHub intentionally disabled |

---

### VIEW B — Model-Executed Subset (BM-001 through BM-004 Only)

This view isolates tasks where Gemini actually generated code and participated in Docker sandbox repair loops:

| Metric | Measured Value | Interpretation |
|---|---|---|
| **Model-Executed Count** | 4 cases | Evaluated subset |
| **Task Success Rate** | 0.0% (0 / 4) | Baseline unoptimized autonomous resolution |
| **Expected Tests Passed** | 0.0% (0 / 4) | Tests remained failing at iteration exhaustion |
| **Observed Regressions During Attempts** | 100.0% (4 / 4) | Regressions observed during agent repair iterations |
| **Merged Regression Rate** | 0.0% (0 / 4) | Zero broken code merged (safely escalated) |
| **Correct Files Changed Rate** | 75.0% (3 / 4) | Modified target files in BM-001, BM-002, BM-004 |
| **Unnecessary Files Changed** | 0 | Zero blast-radius leakage across all active runs |
| **Mean Iterations per Run** | 3.0 iterations | Fully utilized bounded iteration budget (3 max) |
| **Mean Tool Calls per Run** | 10.0 calls | Real agent interaction volume (40 calls total) |
| **Mean Sandbox Runs per Run** | 3.0 container runs | Real Docker container execution volume (12 total) |
| **Mean Execution Duration** | 61.16 seconds | Active model execution wall-clock time |
| **Prompt Tokens** | 881 total | Mean 220.25 tokens / run |
| **Candidate (Output) Tokens** | 1,135 total | Mean 283.75 tokens / run |
| **Thought (Reasoning) Tokens** | 15,341 total | Mean 3,835.25 tokens / run |
| **Total Tokens Consumed** | 17,357 total | Mean 4,339.25 tokens / run |
| **Escalation Rate** | 100.0% (4 / 4) | Safely escalated without false claims of victory |

---

## 4. Formal Metric Definitions & Distinctions

To ensure scientific rigor and prevent metric conflation, PR-Pilot documentation enforces the following explicit distinctions:

### 4.1 Success vs. Terminal-State vs. Provider Availability
1. **Successful Task Completion Rate (0.0%):** Measures whether the agent produced a valid solution satisfying all objective criteria: target tests passing, required files modified, zero unnecessary modifications, and verified in isolated Docker sandbox execution.
2. **Workflow Terminal-State Rate (40.0% in initial live run):** Measures the proportion of workflow executions that successfully reached a formal terminal state (`succeeded`, `escalated`, or `cancelled`) rather than terminating abnormally on infrastructure exceptions.
3. **Provider Availability Rate (40.0%) / Failure Rate (60.0%):** Measures external infrastructure reliability. 4 of 10 requests were accepted before exhausting the daily 20-request free-tier limit.

### 4.2 Merged Regression vs. Observed Regression During Attempts
1. **Merged Regression Rate (0.0%):** PR-Pilot never merged or approved broken code into repository branches. Gating and policy enforcement successfully prevented regressions from leaking into the repository.
2. **Observed Regression During Attempts (100.0% among model-executed runs):** During active repair cycles, the model introduced intermediate test regressions (e.g., destructive overwriting of existing helper functions in BM-002, deleting existing classes in BM-003, or modifying error message strings in BM-001).

### 4.3 Overall Mean Tool Calls vs. Model-Executed Mean Tool Calls
1. **Overall Mean Tool Calls (4.6 calls/run):** Calculated across all 10 benchmark attempts (46 total calls / 10 runs). This metric is artificially deflated because the 6 provider-blocked runs each performed only a single exploratory `fs.list_dir` call before encountering HTTP 429.
2. **Mean Tool Calls Among Model-Executed Cases (10.0 calls/run):** Calculated strictly over the 4 cases where Gemini executed code (40 total calls / 4 runs). This accurately reflects real agent behavior: 1 exploration call + 3 iterations × 3 tool calls.

---

## 5. Security, Governance, and Integration Verification

1. **Human Governance & Approval Simulation (BM-010):**
   - The security-sensitive task BM-010 successfully triggered `risk_level: HIGH` in the `plan` node.
   - The workflow paused at `gate_plan`, entered `waiting_approval`, and recorded `human_intervention_required = True`.
   - The evaluation harness simulated stakeholder approval (`approval_simulated = true`). It is strictly documented that this was a test harness simulation and not genuine human intervention.
2. **Remote GitHub Status:**
   - `Remote PR Creation = NOT RUN — LIVE GITHUB DISABLED`.
   - All Git branches and commit preparations were executed locally on isolated repository clones.
3. **Docker Sandbox Isolation:**
   - All test executions operated inside ephemeral Docker containers (`prpilot/sandbox-python:3.12`) with `--network none`, non-root execution (UID 1000), and read-only mounts.

---

## 6. Artifact Ledger

The following artifacts document this baseline:
- **Continuation Summary CSV:** [`evaluation/results/live_continuation_summary.csv`](file:///c:/Projects/PR-Pilot/evaluation/results/live_continuation_summary.csv)
- **Continuation Run Records:** `evaluation/results/live_continuation_run_BM-*.json`
- **Original Live Summary CSV:** [`evaluation/results/live_summary.csv`](file:///c:/Projects/PR-Pilot/evaluation/results/live_summary.csv)
- **Original Live Run Records:** `evaluation/results/live_run_*.json`
- **Original Aggregate Report:** [`evaluation/reports/live_aggregate_report.md`](file:///c:/Projects/PR-Pilot/evaluation/reports/live_aggregate_report.md)
