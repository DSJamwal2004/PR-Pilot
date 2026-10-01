# PR-Pilot — Architecture
> **Purpose:** System structure, component boundaries, technology stack and justification.
> **Authority:** Level 3. **Status:** Baseline v1.0. **Read after:** PROJECT_BIBLE, PRODUCT_REQUIREMENTS.

## 1. Style
Modular monolith, two runtime processes from one codebase (`api`, `worker`), plus **MCP tool servers** (child processes over stdio, first-party only) and **ephemeral sandbox containers**. Boundaries are enforced with `import-linter`, so any module can later be extracted.

**Why not microservices:** one team, one deploy target, no independent scaling need. Extraction candidates if ever needed: sandbox executor, repo-context engine (ADR-001).

## 2. System architecture (Diagram 1)
```mermaid
flowchart LR
  subgraph GH[GitHub]
    GHAPI[REST/GraphQL API]
    WH[Webhooks]
    REPO[(Repository)]
  end
  subgraph Client
    UI[Dashboard SPA]
    Dev[Maintainer]
  end
  subgraph Host[PR-Pilot Host - trusted]
    API[FastAPI API]
    PG[(PostgreSQL)]
    W[Worker: job runner + LangGraph]
    TG[ToolGateway: MCP client + Policy Engine]
    LLMG[LLM Gateway]
    RCE[Repo Context Engine]
    subgraph MCP[MCP servers - stdio child procs]
      FS[fs-server]
      GIT[git-server]
      GHS[github-server]
      SB[sandbox-server]
    end
    ART[(Artifact store: volume)]
    WS[(Run workspaces)]
  end
  subgraph Sandbox[Docker sandbox - untrusted execution]
    P[prepare container: proxy-only egress]
    X[exec container: network none]
  end
  LLM[(LLM provider)]
  Dev --> UI --> API
  WH --> API
  API <--> PG
  W <--> PG
  W --> TG --> MCP
  W --> LLMG --> LLM
  W --> RCE
  FS --> WS
  GIT --> WS
  GIT --> GHAPI
  GHS --> GHAPI
  SB --> P
  SB --> X
  X --- WS
  W --> ART
  GHAPI --- REPO
```

## 3. Component inventory
| # | Component | Class | MVP | Notes |
|---|---|---|---|---|
| 1 | Web/API layer (FastAPI) | Core | ✔ | REST v1, SSE, webhooks |
| 2 | Task Manager | Core | ✔ | Task/run lifecycle service |
| 3 | Agent Orchestrator (LangGraph) | Core | ✔ | Graph, checkpoints |
| 4 | LLM Gateway | Core | ✔ | Provider-agnostic, budgets |
| 5 | Repository Context Engine | Core | ✔ | tree/search/symbols/pack |
| 6 | Retrieval layer (semantic) | Optional | P2 | embeddings behind same interface |
| 7 | Tool Registry | Core | ✔ | Manifest, schema pinning |
| 8 | MCP client layer | Core | ✔ | Part of ToolGateway |
| 9 | GitHub integration | Core | ✔ | App auth, webhooks, PR |
| 10 | Sandbox Executor | Core | ✔ | Docker backend |
| 11 | Test Runner | Core | ✔ | Sandbox profile + JUnit parser |
| 12 | Review/Validation layer | Core | ✔ | Deterministic checks + LLM review |
| 13 | Git/Branch manager | Core | ✔ | host-side hardened git |
| 14 | PR Generator | Core | ✔ | Template renderer |
| 15 | State store (PostgreSQL) | Core | ✔ | Business + checkpoints |
| 16 | Job/queue layer | Core | ✔ | Postgres `SKIP LOCKED` queue |
| 17 | Authentication | Supporting | ✔ | GitHub OAuth (App user flow) |
| 18 | Authorization | Supporting | ✔ | Per-repo RBAC |
| 19 | Audit log | Core | ✔ | append-only, hash-chained |
| 20 | Observability | Supporting | ✔ | structlog, OTel, Prometheus |
| 21 | Configuration | Supporting | ✔ | pydantic-settings |
| 22 | Dashboard | Supporting | ✔ minimal | React+Vite |
| — | Redis | Optional | P2 | SSE fan-out, rate limit |
| — | Object storage (MinIO) | Future | | ArtifactStore interface ready |

## 4. Module layout & dependency rules
```
api → services(tasks, approvals, runs) → db
worker → jobs → agent → {tools.gateway, llm.gateway, repo_context, review, github.pr, artifacts}
tools.gateway → policy, security, observability.audit        (does NOT import servers)
tools.servers.* → sandbox, github, security                    (separate processes)
db, core, security: import nothing above them
```
Contracts (import-linter): `db` cannot import `api/agent`; `agent` cannot import `sandbox` or `github` directly (must go through ToolGateway); provider SDKs only in `llm/providers`; `api` cannot import `agent` internals.

## 5. Key flows (details in SYSTEM_DESIGN.md, DATA_FLOW.md)
1. **Request flow:** webhook/API → validate → Task+AgentRun+Job rows in one transaction → 202.
2. **Agent flow:** worker leases job → LangGraph resumes/starts on `thread_id=run_id` → nodes call ToolGateway/LLMGateway → events + checkpoints persisted.
3. **Tool execution flow:** node → ToolGateway (schema validate → policy → audit(intent) → MCP call w/ timeout → sanitize/redact → audit(result)) → node.
4. **Sandbox flow:** see SANDBOX_SECURITY.md (sync workspace view → prepare → exec → collect /out → destroy).
5. **PR creation flow:** deterministic COMMITTING then PR_CREATION nodes; idempotent (branch/PR existence checks).
6. **Failure/recovery flow:** ERROR_HANDLING.md and AGENT_WORKFLOW.md §5.

## 6. Technology stack, justification and trade-offs
| Tech | Purpose | Why | Alternatives considered | Trade-offs | Phase |
|---|---|---|---|---|---|
| Python 3.12 | Backend + agent | Best LLM/agent ecosystem; team skill | TypeScript | Slower than Go; GIL irrelevant (I/O bound) | M |
| FastAPI + Pydantic v2 | REST, validation, OpenAPI | Typed contracts shared with agent state | Django REST, Flask | Async discipline needed | M |
| SQLAlchemy 2.0 (async, psycopg3) + Alembic | ORM/migrations | One driver for app and LangGraph checkpointer | SQLModel, raw SQL | ORM overhead; keep queries simple | M |
| PostgreSQL 16 | Durable state, queue, checkpoints, JSONB | One datastore keeps ops trivial; ACID for approvals/audit | SQLite (concurrency limits), MongoDB | Queue throughput limited (fine for ≤ dozens of runs) | M |
| LangGraph (+ `langgraph-checkpoint-postgres`) | Explicit graph, checkpoints, interrupts | Maps 1:1 to required state machine; built-in resume/human-in-loop | Hand-rolled FSM, LangChain agents, CrewAI/AutoGen | Framework coupling; pin version; isolate behind `agent/` (ADR-002) | M |
| MCP (official Python SDK, stdio) | Tool integration protocol | Standard schemas/discovery; replaceable tool servers; strong capstone value | Direct function calling | Extra process/serialization; justified by isolation + extensibility (ADR-003) | M (first-party servers only) |
| Docker (docker SDK; rootless recommended) | Sandbox | Ubiquitous, scriptable limits | gVisor, Firecracker, Podman, cloud sandboxes (E2B) | Shared kernel → residual escape risk; gVisor in P2 (ADR-004) | M |
| GitHub App + REST (httpx / `githubkit` or hand-rolled) | Auth, issues, PRs, webhooks | Short-lived scoped tokens, per-repo install (ADR-007) | PAT, OAuth App | Setup complexity | M |
| Git CLI (hardened) | checkout/branch/commit/push | Reliability with real repos | GitPython, dulwich, GitHub Git Data API | Must harden config (hooks off) | M |
| ripgrep | Text search | Fast, safe | grep | External binary | M |
| Python `ast` (+ tree-sitter in P2) | Symbol index | Zero-dep code-aware retrieval for Python | ctags, LSP | Python-only initially | M |
| Postgres queue (`FOR UPDATE SKIP LOCKED`) | Jobs | No extra infra, transactional with run creation | Redis+arq/RQ, Celery | Polling latency ~1s | M (ADR-006) |
| Redis | SSE fan-out, rate limit, cache | Only when needed | — | Extra service | P2 |
| pytest, pytest-asyncio, hypothesis (parsers), respx, testcontainers/compose | Tests | Standard | unittest | — | M |
| structlog, OpenTelemetry, prometheus-client | Observability | Vendor-neutral | Datadog etc. | Collector optional | M |
| pydantic-settings | Typed config | Env-first | dynaconf | — | M |
| React + Vite + TypeScript + TanStack Query | Dashboard | Small SPA | HTMX/Jinja (viable simpler alt) | Node toolchain; keep < 6 screens | M minimal |
| uv, ruff, mypy, import-linter, pre-commit | Tooling | Speed, consistency | poetry, black+flake8 | — | M |
| gitleaks / detect-secrets, bandit, pip-audit, trivy | Security scanning | Gate automation | — | — | M |
| LLM provider abstraction | Swap models | `LLMClient` Protocol; adapters: Gemini, Anthropic/OpenAI (one required), Ollama (dev), FakeLLM (tests) | LiteLLM as library inside adapter allowed by ADR | Lowest-common-denominator features → tool-calling normalized by us | M |

**Challenged choices:** MCP adds overhead but is a stated requirement and yields isolation between agent and privileged tools; Redis removed from MVP; LangGraph kept because interrupt/checkpoint semantics are exactly the requirement; UI kept minimal.

## 7. Deployment units
`api` (uvicorn), `worker` (asyncio job loop; spawns MCP servers; talks to Docker), `postgres`, `ui` (static), optional `pkg-proxy` (allowlist proxy), optional `otel-collector`/`prometheus`/`grafana`. See DEPLOYMENT.md.
