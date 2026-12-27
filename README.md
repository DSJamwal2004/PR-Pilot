# PR-Pilot

PR-Pilot is a self-hosted AI pull-request review assistant delivered as a GitHub App. For each pull request it:

- **Reviews the change** for bugs, security issues, performance, concurrency, error handling, maintainability, regressions and edge cases.
- **Writes a PR summary** (intent, risk areas, per-file notes) and **suggests tests**.
- **Runs static checks** (secret detection, Ruff security and bug rules, AST checks for missing `await`, timing-unsafe secret compares, path traversal and unlocked shared state, prompt-injection markers) alongside the model.
- **Proves every finding against the code.** Each finding carries severity, file, line range, explanation, impact, suggested fix and a quoted evidence snippet. Findings whose evidence is not in the file, or whose lines do not exist, are rejected before anyone sees them.
- **Lets a human decide what is published.** Findings can be triaged, previewed exactly as they will appear on GitHub, and then posted as a `COMMENT` review pinned to the reviewed commit. PR-Pilot never approves, requests changes, merges or closes.

This is an independent project. It is not affiliated with other products that use the PR-Pilot name.

```
GitHub ──signed webhook──► API (FastAPI) ──jobs──► Worker ──► LLM (Anthropic / OpenAI-compatible)
   ▲                         │  ▲                    │
   └── COMMENT review ◄──────┘  └── Browser UI, CLI  └──► PostgreSQL (data + queue)
       (after preview + confirm)
```

Read more:
- `ARCHITECTURE_OVERVIEW.md`: pipeline, trust boundary, package layout.
- `ARCHITECTURE_DECISIONS.md`: the reasons behind each design choice.
- `DEPLOYMENT.md`: GitHub App setup, production, operations.
- `TEST_REPORT.md`: what is tested and the measured evaluation results.
- `PROJECT_STATUS.md`: what works, what is unverified, what is next.
- `RISK_REGISTER.md`: risks and mitigations.

## Quick start (local, about 5 minutes)

Requirements: Python 3.12, [uv](https://docs.astral.sh/uv/), Docker (for PostgreSQL) and git.

```powershell
uv sync --extra dev
docker compose up -d postgres
Copy-Item .env.example .env
```

Edit `.env`: set `PRPILOT_SESSION_SECRET`, and choose an LLM provider (§ LLM providers). Then:

```powershell
uv run alembic upgrade head
```

```powershell
uv run prpilot serve --port 8080
```

`prpilot serve` wraps uvicorn with an event loop psycopg supports on Windows. Plain `uvicorn` fails there with database errors, though it works on Linux and in the container.

In a second terminal:

```powershell
uv run python -m prpilot.worker.main
```

Then bootstrap an admin and open the UI:

```powershell
uv run prpilot create-admin --login your-github-login --days 7
```

Open http://localhost:8080/app/ and sign in with the printed token. GitHub sign-in becomes available once the App's OAuth credentials are configured.

### Review a local branch, no GitHub needed

```powershell
uv run prpilot review --repo . --base main --head HEAD
```

Options:
- `--format json`
- `--output report.md`
- `--fail-on high`: exit code 2 if any finding is at or above that severity, for CI gating.
- `--static-only`: run without any model, at no cost.

## LLM providers

| Provider | Settings |
|---|---|
| Anthropic (default) | `PRPILOT_LLM_PROVIDER=anthropic`, `PRPILOT_LLM_MODEL=claude-opus-5-5`, `PRPILOT_LLM_API_KEY=…` |
| OpenAI, Gemini (OpenAI endpoint), vLLM, LM Studio | `PRPILOT_LLM_PROVIDER=openai_compatible`, `PRPILOT_LLM_BASE_URL=…`, `PRPILOT_LLM_MODEL=…`, `PRPILOT_LLM_API_KEY=…` |
| Ollama (local, free) | `openai_compatible`, `PRPILOT_LLM_BASE_URL=http://127.0.0.1:11434/v1`, `PRPILOT_LLM_JSON_MODE=json_object` |

Two settings trade cost for more bugs found:
- `PRPILOT_LLM_EFFORT`: `low`, `medium` (default) or `high`; Anthropic models also take `xhigh` and `max`. Models that do not support it still work.
- `PRPILOT_REVIEW_PASSES`: `1` (default) to `3`. Later passes ask only for what was missed.

On 13 real pull requests with `gemini-3.5-flash-lite`, the defaults found 33% of the known bugs, and `high` with 2 passes found 50% for about twice the input tokens and three times the output tokens. See [TEST_REPORT.md](TEST_REPORT.md) § 3.3.

`PRPILOT_LLM_VERIFY_MODEL` can point the verification pass at a cheaper model. Spend is capped per review by `PRPILOT_REVIEW_TOKEN_BUDGET`, and every call is recorded with its token counts.

If the model is overloaded or rate limited, PR-Pilot waits as long as the provider asks, and the worker retries the review up to 3 times. `PRPILOT_LLM_FALLBACK_MODEL` (optional, same provider) names a model to use meanwhile; reviews that used it say so.

## Repository configuration (`.prpilot.yml`)

A repository can add review guidance on its **default branch**. Rules are read from the PR's base commit, so a PR cannot change the rules it is reviewed under:

```yaml
review:
  guidelines: |
    We use SQLAlchemy 2 async; flag any sync session usage.
  exclude_paths: ["migrations/**", "**/*.snap"]
  focus: [bug, security, performance, concurrency, error_handling]
  min_confidence: 0.7          # may only raise the threshold set by admins
  rules:
    - id: no-print
      description: Library code must use the logger, never print().
      severity: low
      paths: ["src/**"]
```

Repository files can make a review **stricter, never looser**. Publishing mode, limits and auto-review are admin settings, available in the UI or via `PUT /api/v1/repositories/{id}/settings`.

## Security model, briefly

- The model has **no tools**. PR text and code are wrapped in per-request nonce fences and treated as data. Output is schema-validated and then checked against the diff.
- Sign-in uses GitHub OAuth: server-side sessions, `HttpOnly` cookies, CSRF headers, and GitHub tokens encrypted at rest. API tokens are hashed. Repository access mirrors GitHub, and invisible repositories return 404.
- Webhooks are HMAC-verified and de-duplicated by delivery ID.
- The UI has a strict CSP with no inline script, and renders text only.
- Production startup refuses default or missing secrets. The container runs non-root with a read-only filesystem.

## Development

```powershell
uv run ruff check .
```

```powershell
uv run mypy --strict src/
```

```powershell
uv run lint-imports --no-cache
```

```powershell
uv run pytest
```

To include the PostgreSQL concurrency tests, point them at a **disposable** database. They truncate it.

```powershell
$env:PRPILOT_TEST_DATABASE_URL = "postgresql+psycopg://postgres:postgres@127.0.0.1:55439/prpilot_test"; uv run pytest tests/integration
```

Evaluate the reviewer on the seeded-defect corpus:

```powershell
uv run python -m evaluation.review_eval.run --mode static
```

`--mode live` calls the configured LLM for 16 PRs and may cost money. Results are in [TEST_REPORT.md](TEST_REPORT.md).

To measure it on real pull requests, download the `.jsonl` file of [Qodo/PR-Review-Bench](https://huggingface.co/datasets/Qodo/PR-Review-Bench) into a folder, then run the stages `fetch`, `review` and `judge` in that order (`review` and `judge` call the LLM):

```powershell
uv run python -m evaluation.review_eval.external --data DATA_FOLDER --repo prefect --stage fetch
```

The UI tests in `tests/browser` drive an installed Chrome or Edge, and skip themselves if there is none.

`DEVELOPMENT.md` and `docs/` describe the earlier issue-to-PR agent. It is kept for reference and disabled by default (`PRPILOT_ENABLE_ISSUE_AGENT=false`); see ADR-001.
