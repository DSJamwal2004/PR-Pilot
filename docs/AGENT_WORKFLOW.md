# PR-Pilot — Agent Workflow (State Machine)
> **Purpose:** Authoritative definition of states, transitions, retries, timeouts, gates and failure handling.
> **Authority:** Level 6. **Status:** Baseline v1.0. INV-10: transitions outside this document are forbidden.

## 1. Workflow diagram (Diagram 2)
```mermaid
stateDiagram-v2
  [*] --> RECEIVED
  RECEIVED --> UNDERSTANDING
  UNDERSTANDING --> REPOSITORY_ANALYSIS
  UNDERSTANDING --> ESCALATED: issue too ambiguous
  REPOSITORY_ANALYSIS --> CONTEXT_RETRIEVAL
  REPOSITORY_ANALYSIS --> REJECTED: unsupported repo
  CONTEXT_RETRIEVAL --> PLANNING
  PLANNING --> AWAITING_PLAN_APPROVAL: policy requires
  PLANNING --> IMPLEMENTATION: auto-approved
  AWAITING_PLAN_APPROVAL --> IMPLEMENTATION: approved
  AWAITING_PLAN_APPROVAL --> REJECTED: rejected
  AWAITING_PLAN_APPROVAL --> CANCELLED: expired
  IMPLEMENTATION --> TESTING
  TESTING --> CODE_REVIEW: tests pass
  TESTING --> FAILURE_ANALYSIS: tests fail
  FAILURE_ANALYSIS --> ITERATION
  ITERATION --> IMPLEMENTATION: iterations left
  ITERATION --> ESCALATED: exhausted
  CODE_REVIEW --> IMPLEMENTATION: blocking finding (once)
  CODE_REVIEW --> AWAITING_SENSITIVE_APPROVAL: sensitive paths
  CODE_REVIEW --> COMMITTING: clean
  AWAITING_SENSITIVE_APPROVAL --> COMMITTING: approved
  AWAITING_SENSITIVE_APPROVAL --> REJECTED: rejected
  COMMITTING --> PR_CREATION
  PR_CREATION --> COMPLETED
  RECEIVED --> FAILED
  UNDERSTANDING --> FAILED
  REPOSITORY_ANALYSIS --> FAILED
  CONTEXT_RETRIEVAL --> FAILED
  PLANNING --> FAILED
  IMPLEMENTATION --> FAILED
  TESTING --> FAILED
  COMMITTING --> FAILED
  PR_CREATION --> FAILED
  COMPLETED --> [*]
  FAILED --> [*]
  ESCALATED --> [*]
  REJECTED --> [*]
  CANCELLED --> [*]
```
Any non-terminal state → `CANCELLED` (user cancel) or `TIMED_OUT` (deadline). Omitted from diagram for readability but legal.

## 2. Terminal states → run.status
`COMPLETED→succeeded`, `FAILED→failed` (system error), `ESCALATED→escalated` (agent could not solve; issue comment with report; optional draft PR if `draft_pr_on_escalation=true`), `REJECTED→cancelled` (human/policy rejected), `CANCELLED→cancelled`, `TIMED_OUT→timed_out`.

## 3. Transition table (source of truth)
| From | Condition | To |
|---|---|---|
| RECEIVED | job leased | UNDERSTANDING |
| UNDERSTANDING | understanding valid & actionable | REPOSITORY_ANALYSIS |
| UNDERSTANDING | `ambiguity=blocking` | ESCALATED (comment asks clarifying questions) |
| REPOSITORY_ANALYSIS | supported profile, baseline done (even if failing) | CONTEXT_RETRIEVAL |
| REPOSITORY_ANALYSIS | unsupported / too large | REJECTED |
| CONTEXT_RETRIEVAL | pack built | PLANNING |
| PLANNING | plan valid; `approval_required(plan)` | AWAITING_PLAN_APPROVAL |
| PLANNING | plan valid; not required | IMPLEMENTATION |
| AWAITING_PLAN_APPROVAL | approved / rejected / expired | IMPLEMENTATION / REJECTED / CANCELLED |
| IMPLEMENTATION | change produced (non-empty diff) | TESTING |
| IMPLEMENTATION | no diff after tool loop | ITERATION (counts as iteration) |
| TESTING | all targeted + baseline-passing tests pass | CODE_REVIEW |
| TESTING | any failure/error/timeout in tests | FAILURE_ANALYSIS |
| FAILURE_ANALYSIS | analysis produced | ITERATION |
| ITERATION | `iteration < max_iterations` | IMPLEMENTATION |
| ITERATION | exhausted / budget hit | ESCALATED |
| CODE_REVIEW | blocking finding & `review_rework_used=false` | IMPLEMENTATION |
| CODE_REVIEW | blocking finding & rework used | ESCALATED |
| CODE_REVIEW | sensitive paths touched | AWAITING_SENSITIVE_APPROVAL |
| CODE_REVIEW | clean | COMMITTING |
| COMMITTING | commit pushed to `pr-pilot/*` | PR_CREATION |
| PR_CREATION | PR exists | COMPLETED |

## 4. State specifications
Common to all: every entry/exit emits `state_entered/state_exited` run events, updates `agent_runs.current_state`, opens an OTel span `state.<NAME>`, checks cancel/deadline/budget first. Timeouts fire `TimeoutError`(retryable once unless stated).

**RECEIVED** — Purpose: run accepted. In: run_id. Out: validated run context. Component: worker bootstrap. Tools: none. Retries: none. Failure: run row missing → FAILED. Timeout: 10s. Persisted: status=running, started_at.

**UNDERSTANDING** — Purpose: convert issue into structured task. In: issue snapshot. Out: `Understanding`. Component: Understander (LLMGateway). Tools: `github.get_issue`, `github.list_issue_comments`. Transitions: see §3. Retries: LLM transient ×3; invalid schema repair ×2. Failure: `LLMError`, `ValidationError` → FAILED. Timeout: 60s. Persisted: understanding JSON. Observability: llm span, token counts, ambiguity flag metric.

**REPOSITORY_ANALYSIS** — Purpose: clone, profile, prepare env, run baseline tests. In: repo, base_sha. Out: `repo_profile`, baseline test run. Component: GitManager, RepoContextEngine, SandboxExecutor. Tools: `git.clone`, `repo.analyze`, `sandbox.prepare_env`, `sandbox.run_tests`. Retries: clone ×3 (backoff), sandbox start ×2. Failure: `RepositoryError(UNSUPPORTED|TOO_LARGE)` → REJECTED; baseline crash is *not* failure (recorded). Timeout: clone 120s, prepare 300s, baseline 300s. Persisted: profile, execution rows, artifacts. Observability: clone duration, repo size, baseline results.

**CONTEXT_RETRIEVAL** — Purpose: build budgeted context pack. Out: `context_pack` artifact. Component: RepoContextEngine (deterministic; optional LLM rerank). Tools: `repo.search_text`, `repo.find_symbols`, `repo.get_tree`. Retries: none (deterministic). Failure: `RetrievalError` → proceed with degraded pack (tree + issue-path hints) and flag; hard failure only if workspace missing. Timeout: 120s. Persisted: pack manifest (files, scores, reasons).

**PLANNING** — Purpose: produce plan and risk level. Out: `Plan`, `risk_level` (deterministic classifier overrides LLM if higher). Component: Planner + PolicyEngine. Tools: `repo.*`, `fs.read`. Retries: as UNDERSTANDING. Failure: invalid plan after repairs → ESCALATED. Timeout: 120s. Persisted: `plans` row.

**AWAITING_PLAN_APPROVAL** — Purpose: human gate. In: plan. Out: decision. Component: ApprovalService + `interrupt`. Tools: none. Retries: n/a. Timeout: 7 days → CANCELLED(`APPROVAL_EXPIRED`). Persisted: `approvals` row (payload hash), status waiting_approval. Observability: approval latency metric.

**IMPLEMENTATION** — Purpose: edit code/tests to satisfy plan. In: plan, context, previous failure analysis. Out: `code_changes` row (patch from `git diff` of `repo/`). Component: Implementer tool loop. Tools: `repo.*`, `fs.*`, `sandbox.run_command`(allowlist). Limits: ≤25 tool calls/iteration; path jail; max diff 800 changed lines (config) else escalate. Retries: LLM transient ×3. Failure: `SecurityViolation` → FAILED(BLOCKED); repeated invalid tool calls (>5) → ITERATION. Timeout: 300s per iteration. Persisted: patch, tool invocations, file list.

**TESTING** — Purpose: verify change in sandbox. In: `repo/` state. Out: `test_runs` + `sandbox_executions`, artifacts (junit, logs). Component: Test Runner via SandboxExecutor. Tools: `sandbox.sync_workspace`, `sandbox.run_tests`. Rules: run targeted tests first, then full suite (or configured subset); compare with baseline; rerun failing tests once to flag flakiness. Retries: Docker infra error ×2 (not test failures). Failure: `SandboxError` persistent → FAILED. Timeout: 300s/exec, 600s total. Persisted: results parsed; raw logs as artifacts (redacted).

**FAILURE_ANALYSIS** — Purpose: classify failure & propose next action. Out: `FailureAnalysis`. Tools: `fs.read`, `repo.*`. Timeout: 90s. If category=`env` or `unrelated` (pre-existing failure in baseline) → recorded as limitation, not iterated.

**ITERATION** — Purpose: deterministic router incrementing `iteration`, checking budgets. No LLM. Timeout: 5s.

**CODE_REVIEW** — Purpose: pre-commit quality/safety gate. Deterministic checks: diff size, sensitive paths, secret scan on added lines, added `skip/xfail/noqa`, removed assertions/tests, new dependencies/lockfile edits, files outside plan, binary additions. Then LLM Reviewer pass. Out: `ReviewReport`, `risk_level` final. Retries: LLM ×3. Timeout: 120s.

**AWAITING_SENSITIVE_APPROVAL** — same mechanics as plan approval; payload = list of sensitive files + diff hash.

**COMMITTING** — Purpose: create commit + push. Component: GitManager (system principal). Rules: branch `pr-pilot/issue-{n}-{run8}`; commit author `pr-pilot[bot]`; message template; trailer `PR-Pilot-Run: {run_id}`; refuse any other ref; if branch exists with same tree hash → reuse (idempotent). Retries: push ×3 backoff. Failure: `GitError` non-fast-forward → FAILED. Timeout: 60s. Persisted: `commits` row.

**PR_CREATION** — Purpose: open PR (draft if risk HIGH or tests not fully green), labels, comment on issue. Component: PR Generator + GitHubClient. Idempotency: search PR by head branch first; comments carry hidden marker `<!-- pr-pilot:run:{id} -->`. Retries: 5 with Retry-After. Timeout: 60s. Persisted: `pull_requests` row.

**COMPLETED** — set status succeeded, final metrics, cleanup workspace, kill leftover containers.

## 5. Failure & recovery flow (Diagram 8)
```mermaid
flowchart TD
  E[Exception in node] --> C{Classify error}
  C -->|retryable| R[RetryPolicy w/ backoff]
  R -->|success| N[Continue]
  R -->|exhausted| F
  C -->|user-action-required| A[Create approval / issue comment] --> W[waiting_approval or ESCALATED]
  C -->|security violation| S[FAILED-BLOCKED + audit + admin alert]
  C -->|system failure| F[FAILED + cleanup]
  X[Worker crash] --> L[Lease expires] --> Q[Reaper requeues] --> K[Resume from checkpoint] --> N
```

## 6. Approval flow (Diagram 9)
```mermaid
flowchart TD
  P[Plan / diff / command produced] --> Cl[Deterministic risk + policy classification]
  Cl -->|no approval| Go[Proceed]
  Cl -->|requires approval| Ap[Create approval bound to payload hash]
  Ap --> Int[LangGraph interrupt; worker released; notify via issue comment + dashboard]
  Int --> D{Human decision via API}
  D -->|approve; role>=approver| Res[Resume job] --> Chk{payload hash unchanged?}
  Chk -->|yes| Go
  Chk -->|no| Ap
  D -->|reject| Rej[REJECTED + audit]
  D -->|no decision 7d| Exp[CANCELLED APPROVAL_EXPIRED]
```
Approval matrix: see PROJECT_BIBLE §4.4 and SECURITY_THREAT_MODEL §4.

## 7. Risk classification (deterministic, `review/risk.py`)
HIGH: touches `.github/workflows/**`, `Dockerfile*`, `docker-compose*`, dependency manifests/lockfiles, auth/security paths (`**/auth/**`, `**/security/**`, `**/crypto/**`), migrations, `*.env*`, `setup.py`/build scripts, or diff > 400 lines. MEDIUM: > 100 lines, or > 5 files, or deletes tests. LOW: otherwise. Repo policy may add patterns (tighten-only). LLM-stated risk can only raise, never lower.
