# PR-Pilot — Implementation Plan

> **Status (2026-12-13):** workstreams W1–W8 are implemented. The live-verification items under *Known external blockers* remain open. See `PROJECT_STATUS.md` for current state and `TEST_REPORT.md` for evidence.

Derived from `PROJECT_AUDIT.md` (2026-12-13). The work is ordered so that the most valuable, independently testable capability lands first: the review engine. Each workstream lists its exit criteria. Nothing counts as done until those criteria are met by an executed test.

## Guiding decisions

1. **Pivot, don't discard.** Build the PR review product as the primary capability. Keep the issue-to-PR agent as an experimental module, disabled by default, and remove its fake-success paths.
2. **Reuse what is sound:** settings, error hierarchy, GitHub App auth, webhook HMAC, Postgres queue design, Alembic.
3. **Deterministic first, LLM second.** Diff parsing, line mapping, static analysis, validation and risk scoring are deterministic and unit-testable. LLM stages produce candidates that deterministic code must accept.
4. **Provider-neutral LLM layer** with two concrete adapters: Anthropic Messages API, and OpenAI-compatible Chat Completions (covers OpenAI, Gemini's OpenAI endpoint, Ollama, vLLM, OpenRouter).
5. **No build toolchain for the UI.** A static, CSP-strict vanilla-JS SPA served by FastAPI keeps deployment to one image.
6. **Human-gated publishing.** Nothing is posted to GitHub without an explicit approve action, or a repository policy an admin enabled. PR-Pilot never approves, merges or closes PRs.

## Workstreams

### W1 — Core fixes to shared infrastructure
- Worker uses a fresh session per unit of work and **commits** (fixes C-2). The queue gains a generic `review_id` target (fixes M-1) via a migration.
- Docker/sandbox requirement only when `enable_issue_agent=true` (fixes H-3).
- GitHub client: shared `httpx.AsyncClient`, pagination (`Link` header), retry with backoff on 5xx/secondary rate limits, correct primary rate-limit detection (`x-ratelimit-remaining: 0`), diff media type (fixes H-6).
- Git credentials via `GIT_ASKPASS`-style environment instead of argv, Basic `x-access-token` scheme (fixes H-4/H-5).
- Remove fabricated success in agent nodes (fixes C-3): failures propagate and runs fail honestly.
- Declare `pyjwt`, `cryptography`, `pyyaml` explicitly (fixes M-4).

**Exit:** queue/worker integration test against real PostgreSQL passes; existing tests still pass or are updated to the honest behaviour.

### W2 — Review engine (`prpilot.review`)
- Unified diff parser with line maps and commentable-line sets; property tests on renames, deletions, binary files, no-newline markers, CRLF.
- File classifier and exclude globs.
- Static analysers: ruff (isolated config, B/S/F/E9 families), secret scanner, injection-marker detector.
- Context retriever (enclosing scope, symbol definitions, call sites, related tests) with token budgeting.
- LLM stages: change analysis, chunked review, verification; nonce-delimited untrusted content; JSON-schema-validated output with one repair retry.
- Deterministic validator: path/line validity, evidence-quote grounding, re-anchoring, severity calibration, dedupe, thresholds.
- Aggregation: risk scoring, coverage, limitations, `completed` vs `partial` status.
- Local source (git repo + base/head refs) and GitHub source (API + `git fetch` by SHA).

**Exit:** unit tests for every deterministic stage; pipeline test with a scripted provider proving that hallucinated lines and evidence are rejected; at least one **live** end-to-end review with a real model on the evaluation corpus (requires approved provider usage, see Blockers).

### W3 — Persistence and background processing
- Tables: `users`, `user_sessions`, `api_tokens`, `repository_access`, `pull_requests`, `reviews`, `review_files`, `findings`, `publications`, `llm_calls`, `audit_events`; plus `repositories.review_settings`. Alembic migration.
- Review service: create a review for PR@head_sha, with a dedupe guard (one active review per PR head), cancel, and re-run after a new push.
- Review worker: lease `review_pr` jobs, run the pipeline, persist results transactionally, and set status precisely.

**Exit:** migration upgrade and downgrade on PostgreSQL; worker test drives a queued review to `completed`/`partial`/`failed`.

### W4 — Auth, API and GitHub integration
- GitHub OAuth login (state + PKCE), server-side sessions, CSRF header, logout, API tokens (hashed, prefix-identifiable, revocable).
- Repository access sync from GitHub; admin bootstrap via CLI.
- Endpoints: `me`, repositories (list/sync/settings), pull requests (list from GitHub, get), reviews (create/list/get/cancel), findings (list/dismiss), publish (preview/approve), tokens, health.
- Webhooks: `pull_request` (opened/synchronize/reopened/ready_for_review → auto-review when the repo policy enables it; closed → cancel queued), `installation*` (correct default branch), concurrency-safe delivery dedupe.
- Publishing: GitHub "create a review" with `commit_id` and inline `line`/`side` comments only on commentable lines; summary-only fallback; idempotency; audit event.

**Exit:** API tests for authn/authz (cross-user access denied), webhook forged-signature and duplicate tests, and publish tests against a recorded GitHub API (httpx MockTransport). Live GitHub verification only with an authorised test repo (see Blockers).

### W5 — Frontend (`/app`)
Login, dashboard, repository list and settings (guidelines, focus, thresholds, publish policy), PR list, review workspace (summary, risk, coverage, findings with severity/category filters and code evidence, dismiss), publish preview and approve, API tokens.

**Exit:** browser-driven smoke test of each screen against a running stack; CSP enforced without violations.

### W6 — Quality, evaluation, security testing
- Review-quality evaluation corpus: seeded-defect PRs (logic, off-by-one, null handling, SQLi, XSS, secrets, resource leaks, concurrency, error handling) plus clean controls. Scorer for precision, recall, false-positive rate, line validity, severity agreement and duplicates.
- Security tests: cross-tenant access, forged webhooks, prompt injection in diff, malformed LLM output, secret redaction.

### W7 — Deployment and CI/CD
- Multi-stage `Dockerfile` (non-root, uv), `docker-compose.prod.yml` (api, worker, postgres, migrations job), health checks, structured JSON logs.
- CI: ruff, format, mypy, pytest on real PostgreSQL with migrations, `pip-audit`, Docker build.
- `DEPLOYMENT.md` with provider evaluation and step-by-step GitHub App setup.

**Exit:** image builds; compose stack starts locally; health checks pass; end-to-end review via API on the running stack.

### W8 — Documentation
README, ARCHITECTURE_DECISIONS, TEST_REPORT, DEPLOYMENT, `.env.example`, PROJECT_STATUS (kept current). Superseded capstone docs move to `docs/archive/`.

## Known external blockers (require the owner)

| Blocker | Needed for | What I can do without it |
|---|---|---|
| Approval to spend on an LLM API (keys exist in `.env`) | Live review quality evaluation | Run every deterministic stage for real; run the pipeline with a scripted provider in tests; ship provider adapters ready to use |
| A GitHub App (App ID, private key, webhook secret, OAuth client) and a test repository | Live ingestion, OAuth and publishing | Recorded-API tests; local-repo review mode exercises the full pipeline on real git data |
| A hosting account (and DNS if wanted) | Production deployment | Production image + compose verified locally; provider-specific instructions |
