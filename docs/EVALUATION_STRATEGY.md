# PR-Pilot Evaluation Strategy

## 1. Overview
The evaluation strategy aims to verify that PR-Pilot resolves realistic software bugs safely and autonomously by comparing its performance against established baselines on a controlled benchmark set.

## 2. Benchmark Set Construction
A targeted subset of issues will be used to benchmark the system:
1. **Simple Bug Fix (Demo)**: A single logic flaw with a failing test case provided.
2. **Missing Test Case (Demo)**: The requirement is to write a regression test exposing a known bug.
3. **Medium Complexity**: An issue requiring modification across two interconnected files.

Each benchmark entry defines:
- **Repository URL**
- **Issue Description**
- **Expected Behavior**
- **Expected Tests**
- **Difficulty Category**

## 3. Measured Metrics
To gauge performance, the harness tracks:
1. **Task Completion**: Binary success state (did it mergeable PR get created?).
2. **Test Success**: Did the sandbox confirm all tests green?
3. **Correct File Modification**: Did it modify the right files?
4. **Unnecessary Modification**: Did it change unrelated logic?
5. **Number of Iterations**: How many fix loops were triggered?
6. **Execution Duration**: Total wall-clock time from ingest to terminal state.
7. **Human Interventions**: Count of approval pauses triggered.
8. **Tool Invocations**: Rate of MCP filesystem/sandbox API hits.
9. **Escalations**: Tasks correctly flagged as ambiguous or unsolvable.
10. **PR Creation Success**: Valid payload transmission to GitHub.

## 4. Evaluation Harness Design
A small Python CLI wrapper runs evaluations:
- Ingests a JSON array of issue definitions.
- Spoofs Webhook payloads to `FastAPI` (or invokes `create_task`).
- Triggers a background `Worker`.
- Polls `AgentRun` table for terminal statuses.
- Serializes `run_id`, duration, iteration counts, and terminal errors to a structured CSV.

## 5. Baseline Comparison
- **Baseline 1 (Human Developer):** Manual task resolution time based on historical GitHub data (where available).
- **Baseline 2 (Agent without Context Engine):** Agent operating without `PythonSymbolIndexer` context mapping.
- **Experimental (PR-Pilot):** Full agent with Sandbox and Context Engine enabled.

Comparisons center strictly on **iteration efficiency** (Sandbox feedback loop impact) and **time-to-resolution**. No subjective or sweeping claims of generic reasoning superiority will be made.
