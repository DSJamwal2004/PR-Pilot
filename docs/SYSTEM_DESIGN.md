# PR-Pilot — System Design
> **Purpose:** Interfaces between modules, job model, state ownership, configuration, auth, workspace layout.
> **Authority:** Level 4. **Status:** Baseline v1.0.

## 1. Core interfaces (contracts the implementation must expose)
| Interface | Responsibility | Key guarantees |
|---|---|---|
| `TaskService` | Create/cancel tasks and runs; enforce one active run per task | Transactional create of Task+Run+Job; idempotent by `dedupe_key` |
| `JobQueue` | enqueue, lease(kind, worker_id), heartbeat, complete, fail, reap | At-least-once; lease expiry; `SKIP LOCKED` |
| `RunEventBus` | append event (DB), stream to SSE | Events ordered by `seq` per run |
| `LLMGateway.generate(request) → LLMResult` | Provider-agnostic chat + tool-call normalization + structured output validation | Enforces per-run token/cost budget; retries transient errors; records `llm_invocations` |
| `ToolGateway.call(principal, run_ctx, tool, args) → ToolResult` | Validate → policy → audit → MCP → sanitize → audit | Default deny; never raises raw tool output into prompts unwrapped |
| `PolicyEngine.evaluate(principal, state, tool, args) → ALLOW/DENY/REQUIRE_APPROVAL(reason)` | Deterministic rules from `config/policy.yaml` + repo overrides (tighten-only) | Pure function; fully unit-testable |
| `RepoContextEngine` | `analyze(workspace)`, `search(query)`, `symbols(path)`, `pack(signals, budget)` | Deterministic given same repo+query; respects ignore/secret rules |
| `SandboxExecutor.prepare(...)`, `.run(profile, argv, ...)` | Container lifecycle & limits | Never runs on host; always cleans up; returns structured `ExecResult` |
| `GitHubClient` | App JWT → installation token (cached ≤ 50 min), REST calls, retry/backoff | Tokens never persisted |
| `GitManager` | clone, checkout SHA, branch, commit, push (host-side, hardened) | Refuses refs not matching `pr-pilot/*` |
| `ApprovalService` | request/decide/expire approvals bound to payload hash | Only `approver`/`admin` role decides; decision audited |
| `AuditLog.append(event)` | Append-only, hash-chained | Cannot update/delete (DB privileges + trigger) |
| `ArtifactStore.put/get` | Blobs (diffs, logs, junit xml) | Content-addressed (sha256); size caps |

## 2. Job execution model
```
POST/webhook → [tx] Task + AgentRun(status=queued) + Job(kind=run_agent, dedupe_key) → 202
Worker loop: lease job (SKIP LOCKED, lease 60s) → heartbeat every 15s → invoke graph(thread_id=run_id)
  graph returns: finished | interrupted(approval) | failed
  finished → job succeeded; interrupted → job completed, run.status=waiting_approval (no worker held);
  approval decision → enqueue Job(kind=resume_agent) → worker resumes graph via Command(resume=decision)
Reaper (every 30s): jobs with expired lease → attempts+1, requeue; attempts > max_attempts(3) → dead, run.status=failed(SYSTEM_FAILURE)
```
- **Concurrency:** worker concurrency 2 (config); max 1 active run per repository; global cap `MAX_ACTIVE_RUNS`.
- **Cancellation:** API sets `agent_runs.cancel_requested=true` and status `cancelling`; node wrapper checks between nodes and between tool calls; sandbox containers labeled `prpilot.run_id` are killed; run → `cancelled`.
- **Timeouts:** per-node (AGENT_WORKFLOW.md), run wall-clock 45 min (excludes time in `waiting_approval`), approval expiry 7 days → run cancelled with `APPROVAL_EXPIRED`.
- **Duplicate prevention:** partial unique index on `agent_runs(task_id) WHERE status IN active`; `jobs.dedupe_key` unique; webhook `X-GitHub-Delivery` unique; external side effects idempotent (INV-11).
- **Stuck-job recovery:** reaper + LangGraph resume; nodes are idempotent or record intent-before-act.

## 3. Statuses vs states
`agent_runs.status` (coarse, for queries): `queued, running, waiting_approval, cancelling, succeeded, failed, cancelled, timed_out, escalated`.
`agent_runs.current_state` (graph node name, fine): the workflow states in AGENT_WORKFLOW.md. Both persisted on every transition.

## 4. Workspace layout (host, per run)
```
$WORKSPACES_ROOT/{run_id}/
  repo/            # host-only checkout with .git; the ONLY source of the commit diff (INV-13)
  sandbox_view/    # copy of repo/ WITHOUT .git; mounted into sandbox; disposable
  out/             # sandbox writes junit.xml, logs (rw mount); treated as untrusted
```
Before each sandbox run: `sandbox_view` is refreshed from `repo/` (rsync excluding `.git`). Changes made by sandboxed code to `sandbox_view` are discarded. Workspace deleted on terminal state (retain `out/` artifacts in ArtifactStore). Reconstructable from `base_sha` + latest `code_changes.patch`.

## 5. Configuration (typed `Settings`, env prefix `PRPILOT_`)
`DATABASE_URL`, `WORKSPACES_ROOT`, `ARTIFACTS_ROOT`, `GITHUB_APP_ID`, `GITHUB_APP_PRIVATE_KEY_PATH` (file, not env value), `GITHUB_WEBHOOK_SECRET`, `GITHUB_OAUTH_CLIENT_ID/SECRET`, `SESSION_SECRET`, `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY` (per provider), `MAX_ITERATIONS=3`, `RUN_TOKEN_BUDGET`, `RUN_COST_BUDGET_USD`, `RUN_WALLCLOCK_SECONDS=2700`, `SANDBOX_IMAGE`, `SANDBOX_CPUS=1.0`, `SANDBOX_MEMORY=1g`, `SANDBOX_PIDS=256`, `SANDBOX_EXEC_TIMEOUT=300`, `PKG_PROXY_URL`, `POLICY_FILE`, `STORE_PROMPTS=false`, `LOG_LEVEL`, `OTEL_EXPORTER_OTLP_ENDPOINT`. Settings validated at startup (fail fast). `.env.example` committed; real `.env` git-ignored; secrets are never logged (`SecretStr`).

## 6. State ownership (no unjustified duplication)
| Store | Owns | Does NOT own |
|---|---|---|
| PostgreSQL (app schema) | tasks, runs, plans, changes(metadata+patch text ≤ 1MB), executions, approvals, audit, jobs, PR/commit records, users | large logs/blobs |
| PostgreSQL (`langgraph` schema) | graph checkpoints (small: ids, counters, current outputs) | business truth; diffs; logs |
| Filesystem workspaces | transient repo/sandbox_view/out | anything not reconstructable |
| ArtifactStore (volume→S3) | test logs, JUnit XML, full diffs, prompt dumps (if enabled) | metadata (DB keeps sha256+path) |
| Redis (P2) | ephemeral pub/sub, rate-limit counters | anything durable |
**Rule:** the checkpoint stores *references* (ids/hashes), not blobs. DB `agent_runs.current_state` is updated by the node wrapper, not inferred from checkpoints.

## 7. Authentication & authorization
- **Users:** GitHub OAuth (GitHub App "user-to-server" flow). Store `github_user_id`, login; **do not store user OAuth tokens**. Session = signed JWT in httpOnly, SameSite=Lax, Secure cookie (15 min access + refresh via re-auth; CSRF token on unsafe methods).
- **Service:** GitHub App JWT (RS256, 9-min) → installation tokens (1h), cached in memory only.
- **Webhooks:** HMAC-SHA256 `X-Hub-Signature-256` verified over raw body, constant-time; reject missing/invalid (401).
- **RBAC (per repository, synced from GitHub permission at login and on install events):** `viewer` (read), `approver` (write), `admin` (admin). Global role `system_admin` for audit/metrics.
| Capability | viewer | approver | admin |
|---|---|---|---|
| View runs/diffs/tests | ✔ | ✔ | ✔ |
| Create task / cancel run | | ✔ | ✔ |
| Decide approvals | | ✔ | ✔ |
| Edit repo policy (tighten only) | | | ✔ |
| View audit events | | | ✔ |

## 8. Issue → PR sequence (Diagram 3)
```mermaid
sequenceDiagram
  autonumber
  participant Dev as Maintainer
  participant GH as GitHub
  participant API as API
  participant DB as PostgreSQL
  participant W as Worker/LangGraph
  participant TG as ToolGateway
  participant LLM as LLM
  participant SB as Sandbox
  Dev->>GH: label issue "pr-pilot"
  GH->>API: webhook issues.labeled
  API->>API: verify HMAC, dedupe delivery, check sender has write
  API->>DB: Task+Run+Job (tx)
  W->>DB: lease job
  W->>TG: git.clone(base_sha)
  W->>TG: repo.analyze / sandbox.prepare / baseline tests
  TG->>SB: run (network none)
  W->>LLM: understand + plan (untrusted-wrapped context)
  alt risk requires approval
    W->>DB: approval(PLAN) + status waiting_approval
    Dev->>API: POST /approvals/{id}/decision
    API->>DB: enqueue resume job
  end
  loop up to max_iterations
    W->>LLM: implement (tool loop via ToolGateway)
    W->>TG: sandbox.run_tests
    TG->>SB: run
    W->>LLM: failure analysis (if failing)
  end
  W->>W: review (deterministic + LLM)
  W->>TG: git.commit / git.push (system principal, pr-pilot/*)
  W->>TG: github.create_pull_request
  TG->>GH: PR opened
  Dev->>GH: review & merge (human, branch protection)
```

## 9. Repository ingestion
Clone with `--filter=blob:none --depth=50 --no-recurse-submodules` at `base_sha` (default branch HEAD at run creation); LFS smudge disabled; hooks disabled (`core.hooksPath=/dev/null`); `protocol.file.allow=never`; `core.fsmonitor=false`; `safe.directory` set only to the run path. Clone occurs host-side (git is trusted; repo config is untrusted, so hardened flags are mandatory). Max repo size 500 MB (config) else `RepositoryError(TOO_LARGE)`.
