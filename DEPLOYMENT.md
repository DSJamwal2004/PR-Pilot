# PR-Pilot: Deployment

PR-Pilot runs as one container image with three roles: `migrate` (one-shot), `api` and `worker`, plus PostgreSQL 16. Nothing has been deployed to a hosted environment yet. § 6 lists what was verified locally.

## 1. Register a GitHub App

Settings → Developer settings → GitHub Apps → New GitHub App:

| Field | Value |
|---|---|
| Homepage URL | `https://<your-host>` |
| Callback URL | `https://<your-host>/api/v1/auth/callback` (tick *Request user authorization (OAuth) during installation* off; PR-Pilot runs its own sign-in) |
| Webhook URL | `https://<your-host>/api/v1/webhooks/github` |
| Webhook secret | a long random string → `PRPILOT_GITHUB_WEBHOOK_SECRET` |
| Repository permissions | **Pull requests: Read & write**, **Contents: Read-only**, Metadata: Read-only |
| Subscribe to events | Pull request, Installation (and Installation repositories) |

Then:
- Generate a private key and use it as `PRPILOT_GITHUB_APP_PRIVATE_KEY` (or `_PATH`).
- Copy the App ID, slug, client ID and client secret.
- Install the App only on the repositories PR-Pilot should review.

PR-Pilot never requests write access to code, and it only posts reviews with `event: COMMENT`.

## 2. Configure

```powershell
Copy-Item .env.example .env.production
```

Required in production. Startup fails if any is missing or still a default:

- `POSTGRES_PASSWORD`
- `PRPILOT_SESSION_SECRET`: at least 32 random characters (`python -c "import secrets; print(secrets.token_urlsafe(48))"`)
- `PRPILOT_TOKEN_ENCRYPTION_KEY`: a Fernet key
- `PRPILOT_PUBLIC_BASE_URL`: the external HTTPS URL
- The GitHub App values from § 1, and `PRPILOT_ADMIN_GITHUB_LOGINS` (JSON list)
- The LLM provider: `PRPILOT_LLM_PROVIDER`, `PRPILOT_LLM_MODEL`, `PRPILOT_LLM_API_KEY` (and `PRPILOT_LLM_BASE_URL` for `openai_compatible`)

Keep `.env.production` out of version control. It is git-ignored and excluded from the Docker build context.

Rotating `PRPILOT_SESSION_SECRET` signs everyone out and invalidates every API token, because token hashes are keyed with it. Rotating `PRPILOT_TOKEN_ENCRYPTION_KEY` makes stored GitHub user tokens unreadable, so users must sign in again.

## 3. Run

```powershell
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build
```

- `migrate` runs `alembic upgrade head`. `api` and `worker` start only after it succeeds.
- The API listens on `127.0.0.1:${PRPILOT_HTTP_PORT:-8080}`. Put a TLS-terminating reverse proxy (Caddy, nginx, a cloud load balancer) in front of it and forward `X-Forwarded-Proto`. Cookies are marked `Secure` and HSTS is sent when `PUBLIC_BASE_URL` is `https://`.
- Set a request body limit on the proxy (for example nginx `client_max_body_size 30m;`). PR-Pilot rejects oversized requests by `Content-Length`, but chunked uploads are not counted (RISK_REGISTER R-19).
- Scale review throughput with `docker compose … up -d --scale worker=3`. Workers coordinate through `SKIP LOCKED`.
- Health: `/health/live` (process) and `/health/ready` (database). The image has a `HEALTHCHECK` on `/health/live`.

### Bootstrap the first administrator

Before OAuth is configured, or for automation, create an admin and a token:

```powershell
docker compose -f docker-compose.prod.yml --env-file .env.production exec api prpilot create-admin --login <github-login> --days 7
```

The token is printed once and only its hash is stored. Use it as `Authorization: Bearer prp_…`, or paste it into the UI's token sign-in. Then add repositories:
- An admin calls `POST /api/v1/repositories/sync-installations?installation_id=<id>` (the installation ID is in the App's installation URL).
- Users who sign in with GitHub get access to installation repositories they can see on GitHub.
- `prpilot grant --login … --repo owner/name --permission write` grants access explicitly.

Turn on automatic reviews per repository in its *Settings* page (`auto_review`). Automatic publishing (`publish_mode`) stays `manual` unless an admin changes it.

## 4. Operations

| Task | How |
|---|---|
| Logs | JSON on stdout (`PRPILOT_LOG_JSON=true` in the image). Tokens, keys and `Authorization` values are scrubbed before output. |
| Backups | `docker compose … exec postgres pg_dump -U prpilot prpilot > backup.sql`. Take one before every upgrade. |
| Upgrade | Back up, then `docker compose … up -d --build`. `migrate` applies new migrations before the API and worker restart. Every migration has a tested downgrade. |
| Stuck reviews | Expired job leases are reaped automatically. A job that keeps failing becomes `dead` after its attempts, and its review becomes `failed` with the reason. |
| Costs | Each LLM call is recorded in `llm_calls`. Cap spend per review with `PRPILOT_REVIEW_TOKEN_BUDGET` and per user with `PRPILOT_REVIEW_RATE_LIMIT_PER_HOUR`. |
| Prompt storage | `PRPILOT_STORE_PROMPTS=false` (default) keeps source code out of `llm_calls`. |

## 5. CI/CD

`.github/workflows/ci.yml` runs on pushes and pull requests to `main`:

1. **quality**:
   - ruff, format, `mypy --strict`, import contracts
   - migrations against Postgres 16 (upgrade, `alembic check`, downgrade, upgrade)
   - the full test suite, including the PostgreSQL integration tests
   - the static review evaluation, uploaded as an artifact
2. **audit**: `pip-audit --strict` on the locked runtime dependencies. Only the documented orjson advisories are ignored.
3. **image**: builds the container, checks that it refuses insecure production defaults, and checks that it runs as UID 10001.

There is no automatic deployment step. Publishing an image or deploying needs a registry and target chosen by the owner.

## 6. Verification performed (2026-12-13, local Docker Desktop)

| Check | Result |
|---|---|
| `docker build` | Succeeded |
| Container with insecure default secret, `PRPILOT_ENVIRONMENT=production` | Refused to start: "Production environment requires a secure, non-default session_secret." |
| Container with generated secrets, `--read-only --cap-drop ALL --security-opt no-new-privileges` | `/health/live` 200, `/health/ready` 200; CSP and HSTS headers present on `/app/`; `/api/v1/auth/me` 401 without credentials; runs as UID 10001 |
| `docker compose -f docker-compose.prod.yml` (isolated project, throwaway secrets) | Postgres healthy → `migrate` exited 0 after applying all 3 migrations → API healthy, worker started (warned GitHub not configured) |
| In the stack | `prpilot create-admin` inside the API container; bearer token → `/auth/me` admin, `/dashboard`, `/repositories`, `/audit` 200; bogus token 401; unsigned webhook 422, bad signature 401; root filesystem read-only |
| Teardown | `docker compose … down -v`; throwaway env file and token deleted |

**Not verified:** a hosted deployment behind real TLS and DNS, and GitHub delivering webhooks to it. Both need the owner's hosting account and a GitHub App.
