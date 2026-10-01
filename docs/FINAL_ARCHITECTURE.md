# Final System Architecture

## 1. Overall System Architecture
```mermaid
flowchart TD
    GH[GitHub Webhook] -->|HMAC Verified| API(FastAPI App)
    API -->|Create Task| DB[(PostgreSQL)]
    DB -->|Queue Job| JQ[Job Queue]
    JQ -.->|Poll/Lease| W1(Worker Daemon)
    W1 <-->|Read/Write State| DB
    W1 <-->|Invoke| Graph[LangGraph Agent]
    Graph <-->|Context & Tools| MCP[Tool Gateway & Policy]
    MCP <-->|Isolated Execution| Sandbox[Docker Sandbox]
    MCP <-->|File Mutate| Workspace[Safe Git Workspace]
```

## 2. Issue to PR Sequence
```mermaid
sequenceDiagram
    participant GH as GitHub
    participant API as FastAPI
    participant Q as DB Queue
    participant W as Worker
    participant A as Agent
    participant S as Sandbox

    GH->>API: POST /webhook (Issue)
    API->>Q: Insert Job
    W->>Q: Lease Job (SKIP LOCKED)
    W->>A: Invoke Graph(Task)
    A->>A: Analyze & Plan
    A->>S: Run Tests (Baseline)
    A->>A: Implement Fix
    A->>S: Run Tests (Verify)
    S-->>A: Results (Pass/Fail)
    alt Tests Passed
        A->>GH: Commit & Push Branch
        A->>GH: Create Pull Request
    else Tests Failed
        A->>A: Iterate & Fix
    end
    W->>Q: Complete Job
```

## 3. LangGraph State Machine
```mermaid
stateDiagram-v2
    [*] --> receive
    receive --> understand
    understand --> analyze_repo
    analyze_repo --> retrieve_context
    retrieve_context --> plan
    plan --> gate_plan
    
    gate_plan --> implement : LOW risk
    gate_plan --> WAITING_APPROVAL : MEDIUM/HIGH
    WAITING_APPROVAL --> implement : Resumed
    
    implement --> test
    test --> complete : Pass
    test --> analyze_failure : Fail
    
    analyze_failure --> iterate
    iterate --> implement : Iteration < Max
    iterate --> escalate : Max Iterations Reached
    
    complete --> review
    review --> gate_sensitive
    gate_sensitive --> commit
    commit --> open_pr
    open_pr --> [*]
```

## 4. MCP Security Boundary
```mermaid
flowchart LR
    Agent[LLM Agent] -->|Tool Request| TG[Tool Gateway]
    TG -->|Schema Validated| PE[Policy Engine]
    PE -->|Path Verified| FS[Filesystem]
    PE -->|Isolation Enforced| SBox[Docker Sandbox]
    PE --x|Denied| Host[Host OS Access]
```

## 5. Subsystem Integration & Contracts
- **Ingress & API:** FastAPI application handling GitHub webhooks and REST endpoints (`/api/v1/tasks`, `/api/v1/runs`, `/api/v1/jobs`). Enforces HMAC-SHA256 signature verification and webhook idempotency via `webhook_deliveries` table.
- **Worker Daemon & Job Queue:** PostgreSQL `PostgresJobQueue` using `FOR UPDATE SKIP LOCKED` for concurrent, conflict-free job leasing. Workers maintain asynchronous heartbeats (20s interval) to prevent stale locks and support reaper recovery.
- **Workspace Lifecycle (`WorkspaceManager`):** Enforces a tripartite per-run directory structure under `$WORKSPACES_ROOT/{run_id}/`:
  - `repo/`: Host-only checkout with `.git` (source of truth for diffs).
  - `sandbox_view/`: Synchronized mirror of `repo/` strictly excluding `.git`.
  - `out/`: Ephemeral output directory for test results and execution artifacts.
- **Hardened Git Abstraction (`GitManager`):** Host-side Git operations execute with hardened security flags: `-c core.hooksPath=/dev/null`, LFS filter suppression (`filter.lfs.process=`), `-c protocol.file.allow=never`, `-c core.fsmonitor=false`, and `--no-recurse-submodules`. Authentication uses transient `-c http.extraheader` without persisting tokens to disk.
- **Repository Context Engine:** Read-only AST analysis (`PythonSymbolIndexer`) and fast text search (`RepositoryScanner` with ripgrep) aggregated by `ContextPacker` into token-budgeted XML context packages without executing untrusted code.
- **Tool Taxonomy & Policy Engine:** Strict tiering enforced under default-deny:
  - `READ`: Safe workspace/metadata read operations (`fs.read_file`, `fs.list_dir`, `repo.search`).
  - `WRITE_WORKSPACE`: Modifying files inside `sandbox_view/` (`fs.edit_file`).
  - `EXEC_SANDBOX`: Isolated container execution (`sandbox.run_tests`, `sandbox.run_command`).
  - `EXTERNAL_WRITE`: External state changes requiring system authority (`git.push`, `github.create_pull_request`).
  - `PRIVILEGED`: High-risk operations requiring explicit human approval.

## 6. Operational Hardening & Lifecycle
- **Health Endpoints:**
  - `/health/live`: Fast liveness probe verifying basic server responsiveness.
  - `/health/ready`: Deep readiness probe verifying database connectivity and Docker daemon availability.
- **Lifecycle Management:** Worker traps `SIGINT`/`SIGTERM` for graceful shutdown, allowing active LangGraph runs to checkpoint and releasing leased jobs.
- **Startup Validation:** `validate_runtime()` verifies database readiness and Docker daemon availability at startup before accepting traffic.
- **Structured Telemetry:** Cross-cutting correlation IDs (`task_id`, `run_id`, `job_id`, `worker_id`) and dedicated `audit.policy_denial` events for security observability.

