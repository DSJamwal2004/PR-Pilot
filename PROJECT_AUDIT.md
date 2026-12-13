# PR-Pilot — Project Audit

**Audit date:** 2026-12-13
**Audited revision:** `7995335` (`main`, clean working tree)
**Method:** Read-only inspection of every tracked source file, migrations, tests, CI, docs and evaluation artefacts. I also ran the existing quality gates (ruff, ruff format, mypy --strict, import-linter, pytest).

Findings are classified **Critical / High / Medium / Low**. Each one is marked:

- **[Verified]**: confirmed by reading the code path end-to-end and/or running it.
- **[Suspected]**: strong indication from the code, not yet reproduced at runtime.

---

## 1. What the project actually is

Despite the name, PR-Pilot at `7995335` is **not a pull-request review assistant**. It is a capstone prototype of an *issue-to-PR coding agent*:

> "A maintainer labels a GitHub issue `pr-pilot`; minutes later a PR appears…" (`docs/PRODUCT_REQUIREMENTS.md` §A)

Flow: GitHub `issues.labeled` webhook → `Task` + `AgentRun` + `Job` rows → Postgres `SKIP LOCKED` queue → worker → LangGraph state machine (understand → plan → implement → sandbox test → commit → open PR).

The requested target product is an AI **PR review** assistant: understand PRs, find defects and security issues, validate findings, and publish reviews to GitHub under human control. **None of that capability exists today.** No code fetches a PR, parses a diff, produces findings, or posts review comments.

| Area | Exists? | Notes |
|---|---|---|
| Backend API (FastAPI) | Yes | tasks/runs/jobs/repositories/webhooks |
| Frontend | **No** | No UI of any kind |
| Authentication / authorisation | **No** | Every endpoint is anonymous |
| PR ingestion / diff parsing | **No** | |
| AI review engine | **No** | |
| Review persistence (reviews, findings) | **No** | |
| GitHub review publishing | **No** | Only `create_pull_request` exists |
| Webhook verification + idempotency | Yes | HMAC-SHA256, constant-time compare, delivery dedupe |
| GitHub App JWT + installation tokens | Yes | Token cache with 5 min refresh margin |
| Postgres job queue | Yes (partly broken) | See C-2 |
| Docker sandbox | Yes | Hardened `docker run` flags |
| Context engine | Partial | Python-only AST indexer, rg/glob scanner, XML packer; output discarded |
| LLM integration | Minimal | Gemini only, one prompt, no structured output, provider abstraction half-implemented |
| Evaluation harness | Yes | 10 issue-fix benchmarks; live result **0/10 resolved** |
| CI | Yes | ruff, mypy, pytest (tests actually use SQLite, not the Postgres service) |
| Deployment config | **No** | No Dockerfile for the app, no prod compose, no IaC |

### Baseline quality gates (run 2026-12-13)

| Gate | Result |
|---|---|
| `pytest` | 133 passed, 1 skipped (SQLite in-memory; Docker mocked) |
| `ruff check` / `ruff format --check` | Clean |
| `mypy --strict src/` | Clean (76 files) |
| `lint-imports` | 3 contracts kept |

The gates are green, but they mostly exercise stubs. A green suite does not mean the product works (see §3).

---

## 2. Critical findings

### C-1 No authentication or authorisation on any API endpoint [Verified]
`src/prpilot/api/v1/*.py` has no auth dependency at all. Anyone who can reach the API can:
- Create tasks for any `repo_id` (`POST /api/v1/tasks`), which enqueue agent runs that clone repos with installation tokens and open PRs.
- Enumerate every tracked repository (`GET /repositories/installations/{id}`).
- Cancel any run.

There is no user model, no session, no tenant boundary. This blocks any multi-user or hosted deployment.

### C-2 Worker never commits its database transaction [Verified]
`worker/main.py` opens one `AsyncSession` and passes it to every repository. Queue leasing (`JobRepository.lease_next`), heartbeats, run status changes and completion all call only `flush()`. The only `commit()` in `src/` is in the FastAPI request dependency (`db/session.py:95`).

On PostgreSQL this has two consequences:
1. No worker-side state change is ever durably persisted. Leases, statuses and completions all live in one never-committed transaction.
2. The `SELECT … FOR UPDATE SKIP LOCKED` row lock stays held for the worker's lifetime.

The tests don't catch this because they share one SQLite session between producer and consumer.

### C-3 Workflow nodes fabricate success [Verified]
`agent/nodes.py`:
- `open_pr` returns `{"pr_number": 1}` when PR creation fails or the client is missing (`except Exception: pass`).
- `commit` returns `commit_sha: "demo-commit-sha"` when dependencies are missing, and silently swallows push failures.
- `understand`, `plan` and `review` are keyword matching (`"bug" in title`, `"security" in body`). They do not use an LLM.
- `retrieve_context` builds a context pack and then discards it (only a token count is kept). Exceptions are swallowed.

A run can therefore be marked `SUCCEEDED` with no PR opened. This violates the "no fake integrations" rule.

### C-4 No PR-review capability [Verified]
This is the core requested feature, and it is entirely absent (see §1).

---

## 3. High findings

### H-1 LLM provider abstraction is incomplete [Verified]
`LiveGeminiGateway.generate_structured` / `generate_text` raise `NotImplementedError`. Only the issue-specific `generate_implementation` works. Settings advertise `openai`/`anthropic` providers, but no implementation exists for either. The Gemini model is read from a raw `os.environ` variable, outside `Settings`. Cost is hard-coded to `0.0`.

### H-2 Untrusted content is concatenated straight into the prompt [Verified]
`LiveGeminiGateway.generate_implementation` interpolates the issue title and body plus every `.py` file into one instruction string, with no delimiting. The model's JSON output is then executed as `fs.edit_file` without schema validation (`json.loads` → tool call). Any file or issue text can steer which file gets overwritten within the workspace. The MCP path jail limits the blast radius to the workspace, but this is a textbook prompt-injection-to-tool path.

### H-3 API readiness and startup require Docker even when not needed [Verified]
`Settings.validate_runtime()` runs at API startup and in `/health/ready`. It requires a reachable Docker daemon and a local sandbox image, so the API cannot start on a PaaS without Docker. A review-only deployment never needs Docker.

### H-4 Git token is passed on the command line [Verified]
`GitManager.clone` and `push` pass `-c http.extraheader=Authorization: Bearer <token>` as argv. The token is visible in the process table (`ps`, `/proc/*/cmdline`) to any local user while git runs.

### H-5 Git HTTP auth scheme likely wrong [Suspected]
GitHub's smart-HTTP endpoint documents Basic auth (`x-access-token:<token>`) for installation tokens. `actions/checkout` uses `AUTHORIZATION: basic …`. The code sends `Bearer`. The opt-in live test (`PRPILOT_LIVE_GITHUB_TEST=1`) was never part of CI, so this path is unverified.

### H-6 GitHub client lacks pagination, retries and rate-limit backoff [Verified]
`GitHubClient._request` returns a single page. A rate-limit is raised immediately, with no retry. Every request builds a new `httpx.AsyncClient` (no connection reuse). Any 401/403 response containing "rate limit" anywhere in the body is classified as a rate limit.

### H-7 CI tests never touch PostgreSQL [Verified]
CI starts a Postgres service and sets `PRPILOT_DATABASE_URL`, but `tests/conftest.py` hard-codes in-memory SQLite. `SKIP LOCKED`, partial unique indexes, transactions and migrations are therefore never exercised against the production database engine.

---

## 4. Medium findings

| ID | Finding | Status |
|---|---|---|
| M-1 | `jobs.run_id` is `NOT NULL` FK to `agent_runs`, so the queue cannot carry any other kind of work without a schema change. | Verified |
| M-2 | Webhook dedupe is check-then-insert. Two concurrent deliveries with the same ID race to the unique constraint → unhandled `IntegrityError` → HTTP 500 (GitHub then retries, which is benign). | Verified |
| M-3 | `installation` webhook sets `default_branch="main"` for every repo regardless of the real default branch. | Verified |
| M-4 | `pyjwt` is imported (`github/auth.py`) but not declared in `pyproject.toml`; it arrives transitively. | Verified |
| M-5 | No CORS, security headers, request-size limit or rate limiting on the API. | Verified |
| M-6 | Worker run timeout is hard-coded to 3600 s and ignores `run_wallclock_seconds`. `max_iterations` is hard-coded to 3 and ignores settings. | Verified |
| M-7 | MCP audit trail is a log line only. It is not persisted, although the docs describe an append-only audit table. | Verified |
| M-8 | `ContextPacker` and `PythonSymbolIndexer` are Python-only and index the whole repository on every run (`rglob`), with no size cap on the indexer. | Verified |
| M-9 | `RepositoryScanner` spawns `rg` with `--hidden`, but there is no file-size cap on reads in the fallback search. | Verified |
| M-10 | Error handler for generic `PRPilotError` returns `exc.details` to clients. Some details include upstream response text (`GitHubError` includes `response.text`), which is an information-disclosure risk. | Suspected |

## 5. Low findings

| ID | Finding | Status |
|---|---|---|
| L-1 | `/health/ready` echoes raw exception strings (DB/Docker error text) to unauthenticated callers. | Verified |
| L-2 | `.env` in the working tree contains real-looking provider keys (`ANTHROPIC_API_KEY`, `GEMINI_API_KEY`). It is git-ignored and was never committed (verified with `git log --all -- .env`), but the keys should be rotated if this machine is shared. | Verified (not committed) |
| L-3 | Docs folder has ~30 overlapping "final" capstone documents with contradictory claims (e.g. "END-TO-END TESTED" vs live 0/10). | Verified |
| L-4 | `verify_gemini.py` is a one-off probe script at repo root. | Verified |
| L-5 | `tests/demo_repo` is a git submodule entry (mode 160000) with no `.gitmodules`, so it is a dangling gitlink. | Verified |
| L-6 | `docker-compose.yml` binds Postgres to `0.0.0.0:5432` with default credentials. | Verified |

---

## 6. What works and is worth keeping

- **Webhook signature verification** (`github/security.py`): correct HMAC-SHA256 over raw bytes with `hmac.compare_digest`, rejects missing or malformed headers.
- **GitHub App JWT and installation-token caching** (`github/auth.py`): correct `iat` back-dating, 9-minute expiry, lock-protected cache.
- **Postgres queue design** (`SKIP LOCKED`, lease, heartbeat, attempts, dead-letter): sound design, broken only by the missing commits (C-2).
- **Sandbox hardening flags**: `--network none`, `--cap-drop ALL`, `--read-only`, `no-new-privileges`, pids and memory limits.
- **MCP policy engine**: path canonicalisation, `.env` denial, default-deny tool exposure.
- **Codebase hygiene**: strict typing, import-linter layering, Alembic migrations with naming conventions.

## 7. Conclusion

The repository is a well-structured skeleton with good infrastructure primitives (queue, webhook verification, GitHub App auth, typed config, migrations). It has no review product on top. The issue-fix agent it does contain is largely heuristic stubs that report fake success. Turning it into the requested product means building the review engine, PR ingestion, review persistence, auth, a UI and controlled publishing. It also means fixing the queue/worker persistence bugs that would affect any background processing.

See `IMPLEMENTATION_PLAN.md` for the plan and `RISK_REGISTER.md` for tracked risks.
