# PR-Pilot: Test Report

_Run on 2026-12-13, Windows 11, Python 3.12, PostgreSQL 16 (Docker), branch `feat/pr-review-assistant` (uncommitted working tree)._

## 1. Summary

| Gate | Command | Result |
|---|---|---|
| Lint | `uv run ruff check .` | All checks passed |
| Format | `uv run ruff format --check .` | 276 files formatted |
| Types | `uv run mypy --strict src/` | No issues in 113 source files |
| Architecture | `uv run lint-imports --no-cache` | 5 contracts kept, 0 broken |
| Tests | `uv run pytest` with `PRPILOT_TEST_DATABASE_URL` set | **203 passed**, 1 skipped (the opt-in live GitHub test), 0 failed |
| Coverage | `--cov=prpilot` | 82% of statements overall |
| Migrations | `alembic upgrade head` → `alembic check` → `downgrade -1` → `upgrade head` (Postgres); upgrade on SQLite in tests | No drift between models and migrations |
| Dependency audit | `pip-audit --strict` on the locked runtime set | 0 open; 4 orjson advisories accepted with no upstream fix (R-17) |
| Container | build, production-mode run, full compose stack | See DEPLOYMENT.md § Verification |

Without `PRPILOT_TEST_DATABASE_URL`, the 3 PostgreSQL tests skip themselves (the default run reports 200 passed). CI provides the database, so they run there.

## 2. What the tests cover

| Area | Files | Tests | What is proven |
|---|---|---|---|
| Review engine units | `tests/review/test_engine_units.py` | 22 | Diff parsing (renames, binary, no-newline, commentable lines), classification, secret masking, injection markers, validator (bad path/line/evidence → rejected; re-anchoring), dedupe, `.prpilot.yml` may only tighten settings |
| Pipeline end-to-end | `tests/review/test_pipeline.py` | 5 | Real git repo + real analysers + scripted model: true defects kept with evidence; a hallucinated finding and a wrong-file finding rejected; partial status when files are skipped; static-only mode |
| LLM adapters | `tests/review/test_providers.py` | 8 | Anthropic and OpenAI-compatible adapters through the **real SDK clients** over a mocked transport: exact wire request (structured-output schema, effort, refusal fallback beta, no tools), response/usage mapping, refusal and rate-limit/auth error mapping, settings factory |
| CLI | `tests/review/test_cli.py` | 4 | `prpilot review` on a real repo: JSON/markdown output, `--fail-on` exit code 2, masked secrets, unknown ref is a clean error |
| Access control | `tests/api/test_access_control.py` | 8 | 401 without auth; foreign repos and reviews are 404; read users cannot act; settings changes are admin-only, validated (422 on bad values) and audited; manual review requests are idempotent and rate-limited |
| Publishing and webhooks | `tests/api/test_publish_and_webhooks.py` | 10 | Preview posts nothing; `confirm` required; only `event: COMMENT`; pinned `commit_id`; second publish 409; dismissed findings excluded; stale head blocked unless allowed; 422 inline → summary-only fallback; GitHub failure recorded; signed `pull_request` webhooks queue, dedupe, supersede (cancel) and close; bad signature 401; auto-publish modes (manual / summary / full) and idempotent retry |
| OAuth sign-in | `tests/api/test_oauth.py` | 2 | Authorize redirect; forged state 401; bad code 502 with no user created; session cookie holds only an opaque token (hash stored); GitHub token encrypted at rest; admin login mapping; access sync incl. revocation; CSRF required for cookie writes; logout |
| Review worker | `tests/worker/test_review_worker.py` | 4 | Queue → lease → full pipeline → persisted findings and LLM-call records; retry with backoff, then `dead` and review `failed`; crash → `failed` with the error surfaced; cancelled review not executed |
| PostgreSQL | `tests/integration/test_postgres.py` | 3 | 6 concurrent workers × 20 jobs: no double lease (`SKIP LOCKED`); 8 racing requests for one PR head → exactly one review and one job (partial unique index); webhook delivery IDs unique |
| Evaluation harness | `tests/test_review_eval.py` | 3 | Scorer maths, line-validity check, corpus line numbers point at real code |
| Pre-existing suites | `tests/test_*.py`, `tests/agent`, `tests/e2e`, `tests/sandbox`, `tests/worker/test_worker.py` | 134 | GitHub client/auth/webhooks, queue, repositories, migrations, legacy agent (with sandbox security tests), all still passing after the fixes in ADR-001; plus a new check that git push never puts the token in argv (audit H-4) |

Coverage of the modules that matter most:
- `review/*`: 81–100%, except `source.py` at 51%. The GitHub snapshot path needs a real clone; it is covered by local-mode tests and the API fakes.
- `llm/*`: 85–100%.
- `services/publish_service.py`: 85%.
- `api/v1/reviews.py`: 62%.
- `worker/main.py`: 0%. This is process wiring; it was exercised by running the worker container (DEPLOYMENT.md).

## 3. AI review evaluation

The harness is `evaluation/review_eval/`. The corpus has 16 small pull requests, each a real git repository built on the fly:
- 13 PRs seed known defects: SQL and command injection, path traversal, a hard-coded secret, an off-by-one, a missing `await`, a race condition, a resource leak, a swallowed exception, insecure deserialisation, a mutable default, a timing-unsafe compare, and a prompt-injection PR that also hides an SQL injection.
- 3 PRs are clean.

A finding matches when it has the same file, overlaps the defect's lines (±2), and matches the category or a keyword. Line validity means the cited lines exist and the quoted evidence is in the file.

### 3.1 Baseline: static analysis only (no model), measured

`python -m evaluation.review_eval.run --mode static` → `evaluation/review_eval/results/baseline-static.json`

| Metric | Value |
|---|---|
| Precision | **1.00** (13 TP, 0 FP) |
| Recall | **0.93** (13 of 14 seeded defects) |
| False positives on clean PRs | 0 of 3 |
| Line validity / inline-commentable | 1.00 / 1.00 |
| Severity at or above the expected floor | 0.923 |
| Time | 0.1 s per PR |

The first baseline (recall 0.57, 8 of 14) missed path traversal, the off-by-one, the missing `await`, the race condition, the resource leak and the timing-unsafe compare. Two additions closed five of those six:
- Ruff's SIM115 (`open()` without a context manager) now runs, mapped to *resource management*.
- A new AST analyser, `review/analyzers/patterns.py` (source `static:patterns`), checks four patterns: an `async def` called without `await`, a secret-like value compared with `==`, a string parameter joined onto a base directory and used for file access without validation, and module data changed without holding the module's lock. Each rule skips common safe shapes (ORM column comparisons, comparisons with constants or in `assert`, paths checked with `resolve`/`is_relative_to`/`basename`), and none fires on PR-Pilot's own source or tests.

The off-by-one needs to know what the code is meant to do; it stays the LLM stage's job.

Two scorer and engine issues were found and fixed while building this baseline:
- Ruff's S110 (try/except/pass) was mapped to *security*. It is now *error handling*.
- Two static rules firing on the same handler (S110 and BLE001) were reported twice. They are now merged.

### 3.2 LLM review: not yet measured

Running `--mode live` sends all 16 PRs to the configured provider and costs money. The project rules require the owner's approval first, so **no live model run has been made, and no LLM precision or recall is claimed**. The pipeline's LLM behaviour is verified functionally (§2) with scripted responses, not for quality.

A local model is an alternative (Ollama via `openai_compatible`). It needs the `medibot-ollama` container (stopped, belongs to another project) or a new one.

## 4. Performance and cost

- Static stages: ~0.1 s per small PR (measured above).
- Per-review LLM cost is bounded by `PRPILOT_REVIEW_TOKEN_BUDGET` (default 600k tokens). Every call is recorded in `llm_calls` with tokens and latency. An estimated cost is shown when `PRPILOT_LLM_*_COST_PER_MTOK` is set.
- Live latency and cost per review are **not measured** (needs approved live runs).

## 5. Browser walkthrough of the UI (2026-12-13)

I signed in with a local admin token against the dev database and opened every page:
- Dashboard.
- Review detail with each of its tabs: Findings (filters, evidence, triage buttons), Summary, Tests, Files and Publish (preview only, nothing posted).
- Repositories, repository settings and repository PRs. Locally the PR list shows "GitHub App is not configured".
- API tokens and the audit log.

The walkthrough found and fixed five bugs the automated tests could not see:

1. **Windows only: every database request from `uvicorn` returned 500.** On Windows uvicorn uses the Proactor event loop, which psycopg cannot use. The fix is the new `prpilot serve` command (README); a test covers its wiring. Linux and the container were unaffected.
2. A literal `null` was rendered under the review header (`render()` passed empty children through).
3. The publish preview printed `nullnull`. The same code path would have stringified the inline-comment list.
4. Filter labels read "All severitys" / "All categorys".
5. The whole text of critical and high findings was coloured red. Now only the border and badge carry the severity colour.

The UI has no automated browser tests; these checks were manual.

## 6. Not verified, and why

| Item | Status | Needs |
|---|---|---|
| Live LLM review quality, latency and cost | Not run | Approval for paid API usage, or a local model |
| Live GitHub App: real webhook delivery, OAuth against github.com, posting a review on a real PR | Not run (fully exercised against a recorded-API fake) | A GitHub App registration and a test repository |
| Hosted deployment | Not done | A hosting target |
