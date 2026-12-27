# PR-Pilot: Test Report

_Run on 2026-12-27, Windows 11, Python 3.12, PostgreSQL 16 (Docker), branch `feat/real-pr-benchmark`._

## 1. Summary

| Gate | Command | Result |
|---|---|---|
| Lint | `uv run ruff check .` | All checks passed |
| Format | `uv run ruff format --check .` | 293 files formatted |
| Types | `uv run mypy --strict src/` | No issues in 117 source files |
| Architecture | `uv run lint-imports --no-cache` | 5 contracts kept, 0 broken |
| Tests | `uv run pytest` with `PRPILOT_TEST_DATABASE_URL` set | **317 passed**, 1 skipped (the opt-in live GitHub test), 0 failed |
| Coverage | `--cov=prpilot` | 89% of statements overall. Earlier reports said 82%; part of the gap was a measurement error (code after a database `await` was counted as not run), fixed with `concurrency = ["thread", "greenlet"]` |
| Migrations | `alembic upgrade head` → `alembic check` → `downgrade -1` → `upgrade head` (Postgres); upgrade on SQLite in tests | No drift between models and migrations |
| Dependency audit | `pip-audit --strict` on the locked runtime set | 0 open; 4 orjson advisories accepted with no upstream fix (R-17) |
| Container | build, production-mode run, full compose stack | See DEPLOYMENT.md § Verification |

Without `PRPILOT_TEST_DATABASE_URL`, the 3 PostgreSQL tests skip themselves, and without Chrome or Edge the 13 browser tests do. CI provides both, so they run there.

## 2. What the tests cover

| Area | Files | Tests | What is proven |
|---|---|---|---|
| Review engine units | `tests/review/test_engine_units.py` | 22 | Diff parsing (renames, binary, no-newline, commentable lines), classification, secret masking, injection markers, validator (bad path/line/evidence → rejected; re-anchoring), dedupe, `.prpilot.yml` may only tighten settings |
| Pipeline end-to-end | `tests/review/test_pipeline.py` | 8 | Real git repo + real analysers + scripted model: true defects kept with evidence; a hallucinated finding and a wrong-file finding rejected; partial status when files are skipped; static-only mode; a second pass adds findings, and if it fails the first pass is kept |
| LLM adapters | `tests/review/test_providers.py` | 15 | Anthropic and OpenAI-compatible adapters through the **real SDK clients** over a mocked transport: exact wire request (structured-output schema, effort, refusal fallback beta, no tools), response/usage mapping, refusal and rate-limit/auth error mapping, settings factory; effort sent to OpenAI-compatible models and dropped if unsupported; thinking tokens counted |
| CLI | `tests/review/test_cli.py` | 4 | `prpilot review` on a real repo: JSON/markdown output, `--fail-on` exit code 2, masked secrets, unknown ref is a clean error |
| Access control | `tests/api/test_access_control.py` | 8 | 401 without auth; foreign repos and reviews are 404; read users cannot act; settings changes are admin-only, validated (422 on bad values) and audited; manual review requests are idempotent and rate-limited |
| Publishing and webhooks | `tests/api/test_publish_and_webhooks.py` | 10 | Preview posts nothing; `confirm` required; only `event: COMMENT`; pinned `commit_id`; second publish 409; dismissed findings excluded; stale head blocked unless allowed; 422 inline → summary-only fallback; GitHub failure recorded; signed `pull_request` webhooks queue, dedupe, supersede (cancel) and close; bad signature 401; auto-publish modes (manual / summary / full) and idempotent retry |
| OAuth sign-in | `tests/api/test_oauth.py` | 2 | Authorize redirect; forged state 401; bad code 502 with no user created; session cookie holds only an opaque token (hash stored); GitHub token encrypted at rest; admin login mapping; access sync incl. revocation; CSRF required for cookie writes; logout |
| Review worker | `tests/worker/test_review_worker.py` | 4 | Queue → lease → full pipeline → persisted findings and LLM-call records; retry with backoff, then `dead` and review `failed`; crash → `failed` with the error surfaced; cancelled review not executed |
| PostgreSQL | `tests/integration/test_postgres.py` | 3 | 6 concurrent workers × 20 jobs: no double lease (`SKIP LOCKED`); 8 racing requests for one PR head → exactly one review and one job (partial unique index); webhook delivery IDs unique |
| Web UI in a real browser | `tests/browser/test_ui.py` | 13 | Real app, headless Chrome or Edge, GitHub faked: sign-in and sign-out, every page free of script and CSP errors, finding text never rendered as markup, filters, keyboard triage saved, publish needs preview and confirmation, stale-head confirmation, read-only users, 360 and 768 px layouts |
| GitHub fetch | `tests/review/test_github_source.py` | 12 | A real `git fetch` from a local remote: exact commits, moved head, pull-ref fallback, invalid SHA rejected, token not stored, clone deleted |
| Busy models | `test_fallback.py`, `test_providers.py`, `test_review_worker.py` | | 5xx and 429 are transient; provider wait times honoured; review requeued, then recovered; fallback disclosed; permanent errors not hidden |
| Production start-up | `tests/test_runtime_validation.py` | 8 | Default, short or missing secrets are refused |
| Evaluation harness | `tests/test_review_eval.py`, `tests/test_external_eval.py` | 6 | Scorer maths for both benchmarks, line-validity check, corpus line numbers point at real code |
| Pre-existing suites | `tests/test_*.py`, `tests/agent`, `tests/e2e`, `tests/sandbox`, `tests/worker/test_worker.py` | 134 | GitHub client/auth/webhooks, queue, repositories, migrations, legacy agent (with sandbox security tests), all still passing after the fixes in ADR-001; plus a new check that git push never puts the token in argv (audit H-4) |

Coverage of the modules that matter most:
- `review/source.py`: 97%. `worker/review_worker.py`: 93%.
- `llm/openai_compat.py`: 96%. `llm/fallback.py`: 97%.
- `services/publish_service.py`: 96%. `api/v1/reviews.py`: 92%. `cli.py`: 90%.
- `worker/main.py`: 63%. The rest wires up the legacy agent.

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

### 3.2 Static checks plus a live model, measured

`python -m evaluation.review_eval.run --mode live` with `gemini-3.5-flash-lite` (Google free tier), 2026-12-27 → `evaluation/review_eval/results/live-gemini-3.5-flash-lite.json`

| Metric | Value |
|---|---|
| Precision | **1.00** (14 TP, 0 FP) |
| Recall | **1.00** (14 of 14) |
| False positives on clean PRs | 0 of 3 |
| Line validity / inline-commentable | 1.00 / 1.00 |
| Failed reviews | 1 of 16 (provider returned 503) |
| Tokens | 38.5k in, 10.2k out for all 16 |

How to read this:
- **It is one run on a small, synthetic set, and it is far too easy.** On real pull requests the same version found 5% to 8% of the bugs (§3.3). Use §3.3 to judge review quality.
- **It scores the whole product, not the model alone.** Of the 14 hits, 11 came from the model and 3 from static checks. In the failed review, the static checks found the defect.
- **The prompt was adjusted on this same set.** An earlier run the same day had 2 false positives, both suggesting error handling where letting the exception propagate was reasonable. The review prompt now rules that out, so the precision figure is not independent evidence.
- **`gemini-3.5-flash`, the configured default, could not be measured.** It returned 503 "high demand" on every attempt that day.

### 3.3 Real pull requests, measured

Dataset: [Qodo/PR-Review-Bench](https://huggingface.co/datasets/Qodo/PR-Review-Bench) (MIT), which injects verified defects into merged pull requests of open-source projects. Harness: `evaluation/review_eval/external.py`. Model: `gemini-3.5-flash-lite`, 2026-12-27. Results: `evaluation/review_eval/results/real-prs-gemini-3.5-flash-lite.json`.

**Prefect, held out** (13 PRs, 40 bugs). The setups were fixed before scoring, and individual findings were never inspected:

| Setup | Bugs found | Findings | Matching no known defect | Tokens in / out |
|---|---|---|---|---|
| Before | 2 (5%) | 3 | 0 | 475k / 9k |
| Default: effort `medium`, 1 pass | **13 (33%)** | 15 | 1 | 500k / 64k |
| Thorough: effort `high`, `PRPILOT_REVIEW_PASSES=2` | **20 (50%)** | 26 | 4 | 910k / 185k |

**Dify, used for tuning** (13 PRs, 38 bugs): 3 bugs (8%) before, 12 (32%) with the thorough setup.

The main cause of the low "before" score: `PRPILOT_LLM_EFFORT` was silently ignored for OpenAI-compatible providers, so Gemini answered almost without thinking. The setting is now sent, the prompt asks for a step-by-step check of each change, and an optional second pass looks for what the first missed.

How to read this:
- **At least half of the bugs are still missed.** PR-Pilot supports a human reviewer; it does not replace one.
- **Each setup ran once.** Counting bugs and rule violations together, the default setup found 13 issues that "before" missed and lost none, which is a clear difference. The thorough setup found 10 more and lost 2, which is less certain.
- **A hit needs** the right file, a place within 10 lines, and an LLM judge's agreement that both describe the same problem. The judge is the same small model and can be wrong.
- **Findings that match no known defect are not all false alarms.** Some may be real problems the dataset does not list.
- **Rule violations are not counted as bugs.** The dataset also has project-rule violations (22 in Prefect), but PR-Pilot was not given the rules. It found 1, 3 and 4 of them.
- **Other models are not measured.**

## 4. Performance and cost

- Static stages: ~0.1 s per small PR (measured above).
- Per-review LLM cost is bounded by `PRPILOT_REVIEW_TOKEN_BUDGET` (default 600k tokens). Every call is recorded in `llm_calls` with tokens and latency. An estimated cost is shown when `PRPILOT_LLM_*_COST_PER_MTOK` is set.
- Live review with `gemini-3.5-flash-lite`: 3 to 13 s per small PR when not rate limited. The free tier allows 15 requests a minute, about 5 small reviews.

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

These checks were manual. The browser tests in §2 now cover the main flows, and found four more bugs, all fixed:
1. `aria-expanded` was wrong when a finding was opened from the keyboard or with "Expand all".
2. After using `j`/`k`, Enter on a focused button toggled the highlighted finding instead of pressing the button.
3. A mistyped token was reported as "Invalid request body or parameters".
4. A review waiting to retry did not say why.

## 6. Live GitHub

Verified on DSJamwal2004/PR-Pilot through a real GitHub App: repository sync, fetching pull requests, and publishing a COMMENT review with 4 inline comments on PR #5 (2026-12-14). On 2026-12-27 the same PR was reviewed again while the main model was overloaded: the fallback model completed the review, all 4 planted defects were found, and the clone was removed.

## 7. Not verified, and why

| Item | Status | Needs |
|---|---|---|
| Webhook delivery from github.com | Signed payloads tested; no real delivery | A public HTTPS address |
| OAuth sign-in against github.com | Tested against a fake | OAuth credentials for the App |
| Live run with an Anthropic model | Adapter tested over mocked HTTP | Paid API access |
| Hosted deployment | Not done | A hosting target |
