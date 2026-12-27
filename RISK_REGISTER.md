# PR-Pilot: Risk Register

_Updated 2026-12-13. Likelihood (L) and Impact (I) are rated 1–3; Score = L × I, before mitigation. "Mitigated" means the mitigation is implemented **and** covered by a test or a recorded check._

| ID | Risk | L | I | Score | Mitigation | Evidence | Status |
|---|---|---|---|---|---|---|---|
| R-01 | Unauthenticated API lets anyone trigger GitHub actions or read data (audit C-1) | 3 | 3 | 9 | Session and API-token auth on every non-health route; repository-scoped authorisation; legacy task/run/job routes admin-only | `tests/api/test_access_control.py`, `test_oauth.py` | Mitigated |
| R-02 | Prompt injection via PR content manipulates the review or leaks data | 3 | 2 | 6 | Model has no tools; nonce-fenced untrusted blocks; schema validation; evidence grounding; injection-marker analyser; rules read from the base commit; repository files can only tighten settings | Engine unit tests; `prompt-injection` eval case. Live: `gemini-3.5-flash-lite` was not misled in the one injection case (2026-12-27) | Mitigated |
| R-03 | Hallucinated findings (wrong lines, invented code) erode trust | 3 | 2 | 6 | Deterministic validator (path, line, evidence, re-anchoring), verification pass, confidence threshold | `tests/review/test_pipeline.py` rejects seeded hallucinations; static eval line validity 1.00 | Mitigated (live rate unmeasured) |
| R-04 | Comments posted to the wrong PR or commit, duplicated, or without consent | 2 | 3 | 6 | Pinned `commit_id`; stale-head block; one successful publication per review; preview and explicit `confirm`; COMMENT-only; auto-publish is admin-only | `tests/api/test_publish_and_webhooks.py` | Mitigated |
| R-05 | Secrets in diffs sent to a third-party LLM | 2 | 3 | 6 | Secret scanner masks matches before prompting and reports them; local-model option | Unit and CLI tests (masked evidence) | Mitigated |
| R-06 | Worker state never persisted (audit C-2): stuck or lost jobs | 3 | 3 | 9 | Explicit commits per step; leases, heartbeat, reaping, backoff, dead-lettering | `tests/worker/*`, Postgres concurrency test | Mitigated |
| R-07 | Large PRs silently truncated, giving a false sense of coverage | 2 | 2 | 4 | Per-file state with reason; `partial` status and recorded limitations | Pipeline tests | Mitigated |
| R-08 | LLM cost runaway | 2 | 2 | 4 | Per-review token budget, chunk caps, concurrency limit, per-user rate limit, usage recorded per call | Rate-limit API test; budgets unit-tested | Mitigated |
| R-09 | GitHub rate limits during ingestion | 2 | 1 | 2 | Pagination with backoff on 403/429 secondary limits; git fetch for content | `tests/test_github_client.py` | Mitigated |
| R-10 | Webhook forgery or replay | 2 | 3 | 6 | HMAC-SHA256 constant-time verification; race-safe delivery-ID claim | Webhook tests (401, duplicate); Postgres unique-index test | Mitigated |
| R-11 | Token theft from the process list (audit H-4) | 1 | 3 | 3 | Git credentials passed through `GIT_CONFIG_*` environment variables, never argv; stderr redaction | `tests/test_git_manager.py` | Mitigated |
| R-12 | XSS through finding text in the UI or in published markdown | 2 | 2 | 4 | DOM via `textContent`; strict CSP; markdown escapes HTML and neutralises `@mentions` | Publish tests; CSP header verified on the container | Mitigated |
| R-13 | Untrusted repository code executed during review | 1 | 3 | 3 | Pipeline never executes repo code; Ruff run `--isolated`; issue-agent sandbox off by default | Code review; flag default tested | Mitigated |
| R-14 | Live webhook, OAuth and Anthropic paths unverified | 2 | 2 | 4 | Gemini, PR ingestion and publishing verified live; the rest tested over mocked HTTP | TEST_REPORT §§ 6–7 | Partly closed: needs a public address, OAuth credentials or paid API access |
| R-15 | Real API keys present in local `.env` | 1 | 2 | 2 | Git-ignored and never committed; excluded from the Docker context; recommend rotation | `.gitignore`, `.dockerignore` | Accepted |
| R-16 | `PRPILOT_SESSION_SECRET` rotation invalidates all sessions and API tokens | 2 | 1 | 2 | Documented in DEPLOYMENT.md; tokens are cheap to reissue | — | Accepted |
| R-17 | orjson 3.12.0 has 4 advisories (PYSEC-2026-4403..4406) with no fixed release | 2 | 2 | 4 | Reached only through LangGraph (legacy issue agent, disabled by default); the review product never imports it; CI ignores exactly these IDs, so any new advisory fails the build | `pip-audit` run 2026-12-13 | Accepted; re-check when orjson ships a fix |
| R-18 | Supply chain: latest langgraph releases pull in `meteorjson`, a 4-day-old package mirroring orjson's version | 2 | 3 | 6 | Not adopted; pinned to the minimal fixing releases; lockfile checked for it | ADR-011 | Mitigated; review before upgrading LangGraph |
| R-19 | Request-size limit relies on `Content-Length` (chunked uploads not counted) | 1 | 1 | 1 | Reverse proxy body limit recommended; webhook payloads are bounded by GitHub | DEPLOYMENT.md | Accepted |
| R-20 | Legacy agent worker shares one DB session with its heartbeat task | 1 | 2 | 2 | Agent disabled by default; the review worker uses a session per step | — | Accepted while the agent is experimental |
