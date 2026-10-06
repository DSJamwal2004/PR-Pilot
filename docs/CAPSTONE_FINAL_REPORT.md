# PR-Pilot Capstone Final Report

## 1. Problem Statement
Maintaining open-source software often involves processing high volumes of repetitive, small-scale bug reports and feature requests. Human maintainers face significant triage and resolution latency. 

## 2. Motivation
Autonomous agents present an opportunity to lower the time-to-resolution (TTR) for minor software issues. However, unrestricted execution poses security threats, and unverified LLM output results in unmergeable PRs. A tightly constrained, secure agent is needed.

## 3. Objectives
To construct a secure, verifiable autonomous coding agent that intercepts GitHub issues, formulates and executes a plan inside a restricted sandbox, and opens a thoroughly tested Pull Request, all while strictly bounding iteration loops and ensuring human oversight.

## 4. System Architecture
PR-Pilot is designed around a multi-tier architecture:
- **FastAPI Application**: Webhook ingest, API endpoints, and authentication.
- **PostgreSQL Job Queue**: Distributed, transactional job management leveraging `SKIP LOCKED`.
- **Worker Daemon**: Asynchronous orchestrator executing LangGraph runs and enforcing checkpoints.

## 5. Agent Architecture
The agent uses LangGraph to manage deterministic workflows:
- **Understand -> Analyze -> Retrieve Context -> Plan -> Implement -> Test -> Iterate -> Commit -> PR**.
The state transitions are heavily constrained by human-in-the-loop approval gates for medium/high-risk scenarios.

## 6. Security Model
The system enforces defense-in-depth:
- Rootless Docker Sandbox executing untrusted code with resource limitations (Memory 1GB, PIDs 256, Network isolation `--network none`, `--cap-drop ALL`, non-root UID 10001).
- Strict GitHub App JWT token scopes (RS256, 9-min expiry, in-memory installation tokens, ephemeral auth header injection).
- Mandatory host-side `GitManager` sanitizing checkouts against malicious configurations (`core.hooksPath=/dev/null`, LFS filter suppression, `protocol.file.allow=never`).
- Tripartite workspace segregation isolating `.git` to `repo/` and exposing only sanitized `sandbox_view/` and `out/` to the container.

## 7. MCP / Tool Architecture
An internal MCP (Model Context Protocol) engine provides controlled API exposure:
- **ToolGateway**: Validates Pydantic schemas, enforces timeouts, sanitizes tool outputs (ANSI stripping, byte capping, secret redaction), and emits audit logs.
- **PolicyEngine**: Validates payload safety under default-deny authorization across five structured tool tiers (`READ`, `WRITE_WORKSPACE`, `EXEC_SANDBOX`, `EXTERNAL_WRITE`, `PRIVILEGED`).
- **Resource Jailing**: Enforces canonical path resolution (`os.path.realpath`) blocking directory traversal escapes.

## 8. Sandbox Architecture
Isolated runtime executing specific testing scenarios via `prpilot/sandbox-python:3.12`. It drops all capabilities, mounts root filesystem as read-only, allocates ephemeral `tmpfs /tmp:size=256m,nosuid`, and strictly prohibits network access during execution.

## 9. Repository Context Engine
A token-budgeted scanner utilizing local `ripgrep` and AST analysis (Python `ast` module extracting classes, functions, and docstrings without execution) to project an understanding of the repository structure into the LLM context.

## 10. Workflow
Webhook delivery initiates the `Task`. Workers pick up jobs via asynchronous leasing (`FOR UPDATE SKIP LOCKED`) with 20s heartbeat extensions and step through the LangGraph application. State is checkpointed in PostgreSQL after every node traversal, enabling transparent recovery from process restarts or worker crashes.


## 11. Implementation
Implemented using Python 3.12, FastAPI, SQLAlchemy, LangGraph, structlog, and Pytest.

## 12. Testing
The implementation boasts a comprehensive suite of unit, integration, and E2E tests covering PostgreSQL interactions, sandbox constraints, webhook signatures, and Git operations.

## 13. Evaluation Methodology
An internal harness evaluates PR-Pilot across predefined bug scenarios, measuring iteration counts, task completion rates, and test verification success.

## 14. Experimental Results

The evaluation harness objectively measured PR-Pilot across 10 canonical software engineering benchmarks ([BM-001](file:///c:/Projects/PR-Pilot/evaluation/benchmarks/BM-001.json) through [BM-010](file:///c:/Projects/PR-Pilot/evaluation/benchmarks/BM-010.json)):

### 14.1 Deterministic Pipeline Validation
- **Completion Rate:** 100.0% (10/10 runs reached clean terminal states).
- **Task Success Rate:** 80.0% (8 of 10 tasks passed all criteria).
- **Expected Tests Passing:** 100.0% (10/10 suites had target tests pass).
- **Regression Rate:** 0.0% (Zero baseline test regressions).
- **Correct Files Changed:** 80.0% (penalized single-file bias in BM-003 and BM-008).
- **Unnecessary Files Changed:** 0 across all runs.
- **Tool Invocations:** 30 calls across suite (mean 3.0 / run).
- **Sandbox Executions:** 10 container executions (mean 1.0 / run).

### 14.2 Live Google Gemini Baseline Evaluation (`gemini-3.5-flash`)
The live baseline preserves raw evidence across two operational cohorts:
- **Model-Executed Cohort (BM-001 through BM-004):** Four cases reached genuine Gemini LLM reasoning and code implementation loops. Zero of the four achieved full objective resolution within the 3-iteration budget. In all 4 cases, the agent safely escalated to human review upon iteration exhaustion without false claims of success. Zero breaking changes were merged to repository branches. Total active token consumption was 17,357 tokens (including 15,341 internal thought tokens) with 40 tool calls and 12 sandbox container executions.
- **Provider-Blocked Cohort (BM-005 through BM-010):** Six cases were halted at the entry of the `implement` node by Google Gemini daily free-tier quota exhaustion (`generativelanguage.googleapis.com/generate_content_free_tier_requests`, limit: 20 req/day, HTTP 429 RESOURCE_EXHAUSTED). Provider availability limitations are classified as infrastructure events, not agent reasoning defects.
- **Overall Suite Summary:** 10 benchmark attempts, 4 completed by model (40%), 6 provider-blocked (60%), 0 successful, 4 escalated, 0 merged regressions, 46 total tool calls, 12 sandbox runs, 328.42s total duration.


## 15. Limitations
- Python/Pytest ecosystem explicitly targeted for the MVP.
- Performance relies heavily on LLM reasoning capabilities.
- Cannot resolve issues requiring distributed state or third-party service mocking not present in the sandbox.

## 16. Future Work
Integration with cloud sandboxing (gVisor/Kata), multi-repository issue analysis, and expanded ecosystem support (JS/TS).

## 17. Conclusion
PR-Pilot successfully demonstrates a secure, highly restricted pipeline translating raw GitHub issues into verifiable, sandboxed Pull Requests, effectively addressing the risk vectors inherent in autonomous execution.
