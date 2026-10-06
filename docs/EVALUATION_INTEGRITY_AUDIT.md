# PR-Pilot Evaluation Integrity Audit

> **Authority:** Final verification of the evaluation harness and benchmark results.
> **Scope:** Audit of the evaluation methodology, execution path, and metric validity.

## 1. LLM Execution Integrity

**Observation:** All benchmark results reported an LLM cost of `$0.00`.
**Finding:** The evaluation suite utilizes a deterministic simulation of the LLM agent rather than a live model (such as Anthropic Claude or OpenAI). 
**Evidence:** The `implement` node in `src/prpilot/agent/nodes.py` contains hardcoded heuristic string replacements keyed to specific benchmark identifiers (e.g., checking for the word "bulk" or "currency" in the issue description). It applies pre-computed diffs directly using the `ToolGateway`. 
**Conclusion:** The intelligence of the agent is mocked for deterministic validation. The evaluation measures the *harness and pipeline* integrity rather than the agent's emergent reasoning capabilities.

## 2. Pipeline Execution Integrity

**Observation:** The evaluation harness is claimed to exercise the real production path.
**Finding:** The pipeline execution is genuinely integrated and does not bypass core components.
**Evidence:** `EvaluationRunner.run()` in `evaluation/runner.py` provisions a real `TaskService`, `PostgresJobQueue`, and `Worker`. The worker executes the compiled LangGraph workflow. The deterministic `implement` node correctly invokes `ToolGateway` (e.g., `tool_gateway.invoke(Principal.LLM_AGENT, "fs.edit_file", ...)`), meaning that `PolicyEngine` enforcement and actual filesystem path jailing are tested. The `test` node executes real Docker sandbox validation via `tool_gateway.invoke(..., "sandbox.run_tests", ...)`.
**Conclusion:** High integrity. While the LLM is deterministic, the scaffolding, job leasing, MCP gateway, and Docker sandbox are all exercised using the real implementation.

## 3. Failure Metric Validity (BM-003, BM-008)

**Observation:** BM-003 and BM-008 resulted in `correct_files_changed = False` despite tests passing.
**Finding:** The failures accurately reflect the limitations of single-file bias, as simulated by the deterministic implementation.
**Evidence:** In `nodes.py`, for BM-003 (multi-file feature), the script is hardcoded to only modify `invoice.py`. For BM-008 (multi-file bug fix), it only modifies `cart.py`. The `ObjectiveEvaluator` in `evaluation/evaluator.py` strictly checks if the modified files match the expected `relevant_files` array. Because the simulated agent only touched one file, the evaluator correctly caught the omission and failed the benchmarks.
**Conclusion:** The evaluation metric (`correct_files_changed`) is valid and functioning correctly. It successfully penalized partial implementations that "cheated" the test suite.

## 4. Approval Handling Integrity (BM-010)

**Observation:** BM-010 triggered human intervention due to security concerns.
**Finding:** The risk gating and workflow interruption mechanisms function correctly.
**Evidence:** The `plan` node assigns a `HIGH` risk level when detecting keywords like "security". The `gate_plan` node successfully issues a LangGraph `interrupt()`. The `EvaluationRunner` detects the `waiting_approval` status, simulates stakeholder approval (`leased_job.payload = {"resume": True}`), and resumes the `Worker`. 
**Conclusion:** The approval gating logic works as designed. The results correctly log this as `human_intervention_required = True`.

## 5. PR Creation Metrics

**Observation:** 100% Git Branch / Commit Preparation, but Remote PR Creation is "NOT RUN".
**Finding:** Local Git operations succeed, but remote GitHub operations are bypassed.
**Evidence:** The `commit` node in `nodes.py` executes real `git_manager` commands to branch, add, and commit. However, remote pushes and PR creation via `open_pr` gracefully fail or skip when a valid authenticated `github_client` is not provided (which is the case in the isolated evaluation environment).
**Conclusion:** The claim that GitHub PR creation was disabled is factually accurate. The metrics correctly separate local git preparation from remote API interactions.

## 6. Final Assessment

The evaluation harness accurately and honestly measures the PR-Pilot pipeline. It does not tamper with test metrics or falsely attribute success where the agent (even simulated) failed multi-file completeness. The deterministic LLM strategy is a valid approach for pipeline verification, provided it is documented (which it is).

The evaluation integrity is **CONFIRMED VALID**.

---

## 7. Resolution: Live Google Gemini Gateway Implementation

To validate that the PR-Pilot pipeline functions with a real commercial LLM without heuristic shortcuts:

1. **Replaced Failing Router:** Replaced the failed Agent Router with the official Google Gemini API via `LiveGeminiGateway` in `src/prpilot/agent/llm.py`.
2. **Provider & Model:** Configured for `gemini-3.5-flash` using `GEMINI_API_KEY` (strictly secret and gitignored).
3. **Live Execution (BM-001):** Executed run `01a0f6da-6385-7990-88db-14a4b6e1c19c` without simulation.
4. **Honest Outcome:** Gemini produced a real code modification modifying `calculator.py`. The unit tests executed in the Docker sandbox caught regression failures. The agent boundedly iterated across 3 attempts and safely escalated. 
5. **Conclusion:** End-to-end LLM integration, tool invocation, Docker sandbox test isolation, and policy escalation are verified with genuine commercial LLM execution.

---

## 8. Live Gemini Baseline Audit & Provider Availability Classification

### 8.1 Empirical Cohort Distinction
Following the completion of the full 10-run live Gemini experiment, audit verification identified two distinct operational cohorts:
1. **Model-Executed Tasks (BM-001, BM-002, BM-003, BM-004):**
   - In all four tasks, Gemini generated code via `LiveGeminiGateway` and engaged in bounded repair loops against the Docker sandbox.
   - All 4 runs safely escalated (`completion_status = escalated`) upon exhausting their 3-iteration limit when tests failed.
   - Total model activity: 17,357 tokens (881 prompt, 1,135 candidate, 15,341 internal reasoning/thought tokens), 40 tool calls, and 12 sandbox container executions.
   - Zero breaking changes or regressions were merged to repository branches.
2. **Provider-Blocked Tasks (BM-005, BM-006, BM-007, BM-008, BM-009, BM-010):**
   - Halted in the `implement` node due to `RuntimeError: rate_limit_error: HTTP 429`.
   - The agent never reached model code generation or test execution for these tasks.
   - **Audit Finding:** Categorizing these 6 runs as agent reasoning failures is invalid. They represent external provider availability boundaries.

### 8.2 Provider Rate-Limit Verification Audit
A standalone, non-benchmark connectivity verification probe executed against the Google Gemini API confirmed:
- **Provider Status:** `HTTP 429 Too Many Requests` (`status: RESOURCE_EXHAUSTED`).
- **Quota Metric:** `generativelanguage.googleapis.com/generate_content_free_tier_requests`.
- **Quota Limit:** Exactly 20 requests per day per project for `gemini-3.5-flash`.
- **Reported Retry Delay:** ~29,026 seconds (~8.06 hours).
- **Audit Conclusion:** The provider quota remains legitimately exhausted. In accordance with benchmark safety protocols, execution was terminated rather than generating artificial burst traffic, substituting deterministic mock responses, or fabricating results.

### 8.3 Human Governance & Simulation Integrity
- For BM-010, the security task correctly triggered risk gating (`waiting_approval`, `human_intervention_required = True`).
- The evaluation harness simulated stakeholder approval (`approval_simulated = true`). The audit confirms this is recorded as a simulated intervention and not misrepresented as genuine human review.

### 8.4 GitHub Integration Status
- Remote GitHub operations remained `NOT RUN — LIVE GITHUB DISABLED`. All branch and commit assertions operated strictly on local isolated Git repositories.

