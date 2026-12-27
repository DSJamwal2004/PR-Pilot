# PR-Pilot: Project Status

_Last updated: 2026-12-27. Runs locally against real GitHub pull requests; not deployed._

## Capabilities

| Capability | Status | Verified by |
|---|---|---|
| Review engine (diff parsing, classification, static analysis, context, LLM analysis, chunked review, verification, deterministic validation, dedupe, risk) | Working | Unit, pipeline and CLI tests on real git repositories; LLM stages with scripted responses |
| Evidence-traceable findings (severity, file, lines, explanation, impact, fix, evidence) | Working | Validator rejects ungrounded findings (tests); static eval line validity 1.00 |
| PR summary, test suggestions, per-file notes | Working (scripted model) | Pipeline tests |
| Static analysis (secrets, Ruff bandit and bugbear rules, AST pattern checks, injection markers) | Working | Unit tests; static eval precision 1.00, recall 0.93 |
| LLM providers: Anthropic and OpenAI-compatible (OpenAI, Gemini, Ollama, vLLM) | Gemini working live; the others tested over mocked HTTP only | Live evaluation and PR reviews; `tests/review/test_providers.py` |
| Busy or rate-limited models: waits as asked, optional fallback model, automatic retry | Working | Provider, fallback and worker tests; live review during a Gemini outage |
| GitHub App: webhooks, PR ingestion, installation sync | Ingestion and sync working live; webhooks only with test payloads | PR #5 trial; signed-webhook and recorded-API tests |
| Publishing: preview → confirm → COMMENT review, stale-head guard, idempotent, auto-publish modes | Manual publishing working live | Published to PR #5; API tests that record the exact payload |
| Auth: GitHub OAuth, sessions + CSRF, API tokens, repo-scoped access, admin roles, audit log | Working | API tests incl. OAuth flow; live API on the production container stack |
| Team configuration (`.prpilot.yml` tighten-only; admin repo settings) | Working | Unit and API tests |
| Web UI (`/app`): dashboard with severity/status charts, reviews, review detail (verdict banner, collapsible findings with the surrounding code, severity chips, grouping, search, keyboard triage, inline dismiss reasons), summary, tests, files, publish stepper, repositories, PRs, settings, tokens, audit; light and dark themes | Working | Every page clicked through signed-in in a browser at desktop width, in both themes; no CSP violations; 13 automated browser tests |
| Finding code context: each finding stores a line-numbered, secret-redacted excerpt of the code around it (migration `b5c1e2f3a4d6`) | Working | `test_findings_carry_redacted_code_context`; migration round-trips on Postgres |
| CLI (`prpilot review`, `create-admin`, `create-token`, `grant`) | Working | CLI tests; `create-admin` run inside the production container |
| Worker and queue (queued / processing / completed / failed / partial / cancelled; retries, timeouts, leases) | Working | Worker tests; Postgres concurrency test; worker container started |
| Evaluation harness (16 seeded PRs, plus real PRs from Qodo's PR-Review-Bench) | Working | Static baseline and live Gemini runs recorded |
| Bug-finding quality on real PRs (`gemini-3.5-flash-lite`, 13 held-out PRs) | 33% of bugs with default settings, 50% with high effort and two passes | TEST_REPORT.md § 3.3; one run per setup |
| Deployment (image, production compose, CI) | Verified locally | DEPLOYMENT.md § 6 |
| Legacy issue agent | Fixed (no fabricated results; worker commits), **disabled by default** | Existing suites pass |

Quality gates (details in TEST_REPORT.md):
- 317 tests passing, 1 opt-in test skipped.
- Coverage 89%.
- `mypy --strict` clean on 117 files; ruff clean; 5 of 5 import contracts kept.

## What is needed from the owner

1. **A hosting target** (VM or container platform, DNS, TLS), if reviews should start automatically when a PR opens. Webhooks need a public HTTPS address.
2. **GitHub OAuth credentials**, only if other people will sign in.

## Known limitations

- **Many bugs are missed.** At least half on real pull requests with the model measured so far. A clean review does not mean a clean change.
- **Python-first static analysis.** Ruff covers Python. Other languages get secret and injection-marker scanning plus the LLM review.
- **Request-size limit.** It is enforced by `Content-Length`; set a proxy body limit (R-19).
- **Single context retrieval strategy.** It is symbol- and enclosing-scope-based, with no embeddings index.
- **Renamed API route.** `/api/v1/repositories/{owner}/{repo}` is now `/by-name/{owner}/{repo}`.
- **The `docs/` folder** describes the legacy agent and has not been rewritten.

See `IMPLEMENTATION_PLAN.md` for the original plan, and `TEST_REPORT.md` and `RISK_REGISTER.md` for details.
