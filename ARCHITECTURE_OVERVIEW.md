# PR-Pilot — Architecture Overview

PR-Pilot is a self-hostable AI pull-request review assistant delivered as a GitHub App. It ingests a pull request, works out what changed and how the change fits the codebase, and then runs deterministic analysers and a multi-stage LLM review. Every candidate finding is validated against the real diff. The result is a review that a human previews and chooses to publish.

The original issue-to-PR agent (`prpilot.agent`, `prpilot.sandbox`, `prpilot.mcp`) is retained as an **experimental, disabled-by-default** subsystem. See `ARCHITECTURE_DECISIONS.md` ADR-001.

## 1. Runtime topology

```
           GitHub  ──webhook (HMAC)──►  ┌──────────────────────────┐
             ▲                          │  API  (FastAPI, uvicorn) │◄── Browser SPA (/app)
             │  REST (installation      │  • auth (GitHub OAuth,   │     session cookie + CSRF
             │   token, least priv.)    │    API tokens)           │
             │                          │  • repos / PRs / reviews │◄── CLI / CI (API token)
             │                          │  • publish (preview →    │
             │                          │    approve → post)       │
             │                          └────────────┬─────────────┘
             │                                       │ enqueue (jobs table)
             │                          ┌────────────▼─────────────┐
             └──────────────────────────┤  Worker (asyncio)        │──► LLM provider
                                        │  review pipeline         │    (Anthropic / OpenAI-
                                        └────────────┬─────────────┘     compatible: OpenAI,
                                                     │                   Gemini, Ollama, vLLM)
                                        ┌────────────▼─────────────┐
                                        │  PostgreSQL 16           │
                                        │  users, sessions, repos, │
                                        │  PRs, reviews, findings, │
                                        │  publications, llm_calls,│
                                        │  audit_events, jobs      │
                                        └──────────────────────────┘
```

The API and the worker are the same Python package and the same container image, with different entrypoints. PostgreSQL is both the system of record and the job queue (`FOR UPDATE SKIP LOCKED`), so no Redis or broker is needed.

## 2. Review pipeline (`prpilot.review`)

```
ingest ─► parse diff ─► classify files ─► static analysis ─► context retrieval
                                                                   │
  publish ◄─ persist ◄─ aggregate ◄─ validate ◄─ verify ◄─ LLM review (per chunk)
  (human)                (risk,       (deterministic)  (LLM, 2nd pass)     ▲
                          summary)                                         │
                                                         change analysis ──┘
                                                         (LLM, 1 call)
```

| Stage | Module | Kind | Purpose |
|---|---|---|---|
| Ingest | `review/source.py` | I/O | Fetch PR metadata, commits and file list (paginated) from GitHub. Materialise base and head trees with `git fetch` of the exact SHAs into a per-review workspace. Local mode reads an existing git repo. |
| Diff parsing | `review/diff.py` | Deterministic | Unified diff → files/hunks/lines with old/new line numbers, renames, binary, mode changes. Computes the set of **commentable** right-side lines. |
| Classification | `review/classify.py` | Deterministic | Generated/vendored/lockfile/binary/doc/test/config/dependency detection; exclude globs; language detection. |
| Static analysis | `review/analyzers/` | Deterministic | Ruff (bugbear + bandit rule families, isolated from repo config), secret detection on added lines, prompt-injection marker detection. Only findings on changed lines are kept. |
| Context retrieval | `review/context.py` | Deterministic | Enclosing function/class of each hunk; definitions of symbols referenced by changed lines; call sites of modified functions; related tests; token-budgeted. |
| Change analysis | `review/pipeline.py`, `review/prompts.py` | LLM ×1 | PR intent, summary, risk areas, per-file notes. |
| Review | `review/pipeline.py`, `review/prompts.py` | LLM ×N chunks | Structured findings with evidence quotes, per token-budgeted chunk. |
| Verification | `review/pipeline.py`, `review/prompts.py` | LLM ×N chunks | Independent second pass that confirms or rejects each candidate against the code. |
| Validation | `review/validate.py` | Deterministic | Rejects invalid paths/lines and unfound evidence; re-anchors to commentable lines; caps style severity; dedupes; applies thresholds. |
| Aggregation | `review/pipeline.py` | Deterministic | Overall risk from validated findings, coverage stats, limitations, final status (`completed` vs `partial`). |
| Publishing | `review/publish.py` | I/O (gated) | Renders a GitHub review (summary body + inline comments on commentable lines) pinned to the reviewed `commit_id`. Requires explicit approval. Idempotent per review. Audited. |

**Trust boundary.** Every byte originating from the repository or the PR (code, comments, README, commit messages, PR title/body, `.prpilot.yml` rules) is *data*. It is wrapped in nonce-tagged delimiters, and the LLM has **no tools**: its only output is JSON that is schema-validated and then checked against the diff. Repository guidelines are read from the **base** commit, never the head, so a PR cannot rewrite its own review rules.

## 3. Package layout

```
src/prpilot/
  api/            FastAPI routers, auth dependencies (security.py), error handlers
  core/           settings, errors, logging (secret scrubbing), crypto (security.py), asyncio helpers (aio.py)
  db/             SQLAlchemy models, repositories, session, queue
  github/         App auth (JWT/installation tokens), REST client (pagination, retries)
  llm/            provider abstraction, Anthropic and OpenAI-compatible providers, strict-JSON
                  helper (structured.py), ScriptedProvider for tests
  review/         review engine (pipeline stages above)
  services/       review_service (request/execute), publish_service, auth_service (users,
                  sessions, API tokens, access sync), github_service (webhooks), audit
  web/            static SPA (no build step) served at /app
  worker/         queue worker (review jobs; agent jobs when enabled)
  cli.py          `prpilot` CLI: local review, admin bootstrap, token management
  agent/ mcp/ sandbox/ context/ git/   experimental issue agent (disabled by default)
```

## 4. Security model (summary)

- **Identity:** GitHub OAuth (GitHub App user-to-server flow) for humans; hashed bearer API tokens for automation. Sessions are server-side rows referenced by a signed, `HttpOnly`, `SameSite=Lax` cookie. State-changing requests from the browser require a CSRF header bound to the session.
- **Authorisation:** a user may act on a repository only if a `repository_access` row exists for them. That row is synced from GitHub (`/user/installations/*/repositories`) using their own token, or granted by an admin. Every review, finding and publication query is scoped through the repository.
- **GitHub:** the App requests the minimum permissions: *Pull requests: read & write*, *Contents: read*, *Metadata: read*. Webhooks are HMAC-verified and idempotent. User tokens are encrypted at rest (Fernet).
- **LLM:** no tool access; schema-validated output; untrusted-content isolation; secrets on added lines are redacted before content is sent to the provider.
- **Web:** strict CSP (no inline script), DOM built with `textContent`, security headers, request-size limits, per-user rate limits on expensive endpoints.

See `RISK_REGISTER.md` and `ARCHITECTURE_DECISIONS.md` for details and rationale.
