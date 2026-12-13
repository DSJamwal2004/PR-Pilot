# PR-Pilot: Architecture Decisions

Each record states the decision, the context it was made in, and its consequences. The records cover the pull-request review product built on branch `feat/pr-review-assistant`. The earlier capstone material under `docs/` describes the legacy issue agent.

---

## ADR-001: Pivot to a PR review assistant, and keep the issue agent behind a flag

**Context.** PR-Pilot started as an issue-to-PR coding agent. The audit (`PROJECT_AUDIT.md`) found three problems: the agent fabricated success values on failure (C-3), it never persisted worker state (C-2), and it scored 0/10 on its own live evaluation. The new goal is a review assistant.

**Decision.** Build the review product as new packages (`review`, `llm`, review services, API, `web`, `cli`). Keep the agent code, fix its correctness defects (no fabricated commit SHAs or PR numbers; the worker commits its state), and disable it by default (`PRPILOT_ENABLE_ISSUE_AGENT=false`). Its routes are admin-only and its webhook (`issues`) is ignored while the flag is off.

**Consequences.** Existing work and history are preserved without exposing an unproven agent to users. The agent's dependencies (LangGraph and its transitive orjson) remain in the lockfile; see RISK_REGISTER R-17.

## ADR-002: PostgreSQL is both the system of record and the job queue

**Decision.** Review jobs are rows in `jobs`, leased with `SELECT … FOR UPDATE SKIP LOCKED`. Each lease has an expiry and a heartbeat. Retries use `available_at` and exponential backoff (30 s · 2^(attempt-1)). Jobs go to `dead` after `max_attempts`, and expired leases are reaped.

**Why.** It is one dependency fewer than Redis or a broker, enqueueing is transactional with the review row (no lost or orphaned jobs), and it is enough for review workloads (minutes per job, not thousands per second).

**Verified.** `tests/integration/test_postgres.py` runs six concurrent workers against 20 jobs; no job is handed out twice.

## ADR-003: The LLM has no tools, and its output is data that must be proven against the diff

**Decision.** Every model call is "system plus user text in, JSON out", constrained by a strict JSON schema (provider-native structured output, with one repair retry). Every candidate finding then passes a deterministic validator:
- the path must be in the diff;
- the line range must exist in the head file;
- the quoted evidence must occur in that file;
- the anchor must be moved to a commentable line or marked file-level;
- style severity is capped;
- findings are deduplicated and the confidence threshold applied.

An optional second LLM pass verifies each finding independently.

**Why.** The prompt emphasises that every important finding must be traceable to source evidence. Prompt injection cannot gain authority because there is no authority to gain: the model can only emit JSON, and the code decides what happens to it.

**Consequences.** Hallucinated or misplaced findings are dropped and counted (`stats.rejected`), never shown. The seeded test responder includes a hallucinated finding and a wrong-file finding to prove this (`tests/review/test_pipeline.py`).

## ADR-004: Untrusted content is fenced with per-request nonces, and rules come from the base commit

**Decision.** PR titles, bodies, diffs, file contents and repository guidelines are wrapped in `<untrusted-{nonce}>` tags. The nonce is random per request, so content cannot close the fence. The system prompt states that fenced text is data. `.prpilot.yml` and guideline files are read from the **base** commit, so a PR cannot change the rules it is reviewed under. A repository file may only make the review *stricter* (it cannot lower `min_confidence`, enable publishing, or change limits). A static analyser reports text that addresses AI reviewers as a finding.

**Verified.** The `prompt-injection` evaluation case (RISK_REGISTER R-02) and `tests/review/test_engine_units.py`.

## ADR-005: Publishing is preview → explicit confirm → COMMENT review, pinned and idempotent

**Decision.**
- PR-Pilot only ever posts reviews with `event: COMMENT`. It never approves, requests changes, merges or closes.
- Manual publishing needs a preview and `confirm: true`, and is audited.
- Each review is pinned to the reviewed `commit_id`. A moved head blocks publishing unless the user explicitly allows a stale publish.
- At most one successful publication is recorded per review.
- If GitHub rejects inline positions (422), the publish falls back to a summary-only review.
- Automatic publishing (`auto_summary` / `auto_review`) is a repository setting that only repository admins can change through the API. It is never read from the repository itself.

**Why.** The user's prompt forbids externally consequential actions without authorisation, and forbids approving a PR because a model was positive.

## ADR-006: Authentication uses GitHub OAuth for people and hashed bearer tokens for automation

**Decision.**
- Browser users sign in with the GitHub App's OAuth flow. The `state` is checked in constant time against an `HttpOnly` cookie.
- A server-side session row stores only a hash of the session token. Cookies are `HttpOnly`, `SameSite=Lax`, and `Secure` behind HTTPS.
- Every unsafe method needs an `X-CSRF-Token` header bound to the session.
- GitHub user tokens are Fernet-encrypted at rest.
- API tokens (`prp_…`) are stored as HMAC hashes and expire after 1–365 days.
- Authorisation comes from `repository_access` rows, which are synced from the user's own GitHub view of the App's installations or granted by an admin.
- A repository the user cannot see returns **404**, not 403, so its existence does not leak.

**Consequences.** Rotating `PRPILOT_SESSION_SECRET` invalidates every session and API token (documented in DEPLOYMENT.md).

## ADR-007: Provider-neutral LLM layer with two real adapters

**Decision.** A minimal `LLMProvider.complete(LLMRequest) -> LLMResponse` protocol with these adapters:
- `AnthropicProvider` uses the official SDK, structured output via `output_config.format`, `effort` (default `medium`), and server-side refusal fallback (`fallbacks: "default"`).
- `OpenAICompatibleProvider` serves OpenAI, Gemini's OpenAI endpoint, Ollama, vLLM and LM Studio, with selectable `json_schema` / `json_object` / prompt-only JSON.
- `ScriptedProvider` is for tests only. Production startup rejects it.

**Verified offline.** `tests/review/test_providers.py` drives both adapters through the real SDK clients over a mocked HTTP transport. **Not yet verified live**: see TEST_REPORT.md.

## ADR-008: Bounded, honest coverage

**Decision.** Every changed file ends in an explicit state: `reviewed`, `skipped` (generated, vendored, binary, too large, excluded or over budget, with a reason) or `failed`. Per-review token budgets cap cost. If any reviewable file was not reviewed, the review is `partial` and records the limitation. It is never silently `completed`.

## ADR-009: A dependency-free SPA served by the API

**Decision.** The UI is static HTML, CSS and vanilla JS served at `/app`. It has no build step, no inline script (so a strict CSP is possible), and builds the DOM only through `textContent`.

**Why.** It is one container, the same origin (so no CORS), a minimal supply chain, and a strong XSS posture for rendering attacker-influenced finding text.

## ADR-010: One container image for the API, the worker and migrations

**Decision.**
- A multi-stage `uv` build runs on `python:3.12-slim`.
- It runs as non-root (UID 10001) under `tini`.
- The production compose file runs it with a read-only root filesystem, all capabilities dropped and `no-new-privileges`.
- A one-shot `migrate` service runs `alembic upgrade head`; the API and worker start only after it succeeds.
- Production startup fails if secrets are defaults or missing.

**Verified.** Locally on 2026-12-13 (DEPLOYMENT.md § Verification).

## ADR-011: Treat new, unexplained transitive dependencies as a supply-chain risk

**Context.** While fixing `pip-audit` findings, upgrading `langgraph-sdk` and `langgraph-checkpoint-postgres` to their latest releases pulled in a new package, `meteorjson` 3.13.0. It was published four days earlier and mirrors orjson's version number.

**Decision.** Do not adopt it. Pin to the *minimum* releases that fix the advisories (`langgraph-sdk` 0.4.6, `langgraph-checkpoint-postgres` 3.1.3). The lockfile is checked to contain no `meteorjson`.

**Consequences.** Re-evaluate before upgrading those packages further (RISK_REGISTER R-18).
