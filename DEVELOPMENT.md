# PR-Pilot Development Guide

This guide details local development workflows, service lifecycles, and verification commands for PR-Pilot.

---

## Prerequisites

- **Python 3.12+**
- **uv** (fast Python package manager)
- **Docker Engine** (running locally with permissions to run containers)
- **Git**

---

## Quickstart

### 1. Installation

```bash
# Sync all dependencies including dev tools
uv sync
```

### 2. Local Infrastructure

Start PostgreSQL 16 using Docker Compose:

```bash
docker compose up -d postgres
```

Verify PostgreSQL is running:

```bash
docker compose ps
```

### 3. Environment Configuration

Copy the sample environment file:

```bash
cp .env.example .env
```

Key environment settings:
- `DATABASE_URL`: Defaults to `postgresql+psycopg://prpilot:prpilot_dev@localhost:5432/prpilot`
- `SANDBOX_IMAGE`: Defaults to `prpilot/sandbox-python:3.12`
- `WORKSPACE_BASE_DIR`: Base directory on host for temporary checkouts (`/tmp/prpilot/workspaces`)
- `SANDBOX_WORKSPACE_BASE_DIR`: Path as seen by the Docker daemon (identical on Linux/macOS)

### 4. Build Sandbox Container Image

Build the hardened sandbox image required for executing tests inside containers:

```bash
docker build -t prpilot/sandbox-python:3.12 infra/sandbox-images
```

### 5. Apply Database Migrations

```bash
uv run alembic upgrade head
```

### 6. Start Services

**Terminal 1 — API Server:**
```bash
uv run uvicorn prpilot.main:app --host 0.0.0.0 --port 8000 --reload
```

**Terminal 2 — Background Worker:**
```bash
uv run python -m prpilot.worker.worker
```

---

## Code Quality & Verification Standards

All PRs must satisfy the following checks before merging:

### 1. Code Formatting & Linting

```bash
uv run ruff check .
uv run ruff format --check .
```

To auto-format:
```bash
uv run ruff format .
```

### 2. Strict Type Checking

```bash
uv run mypy --strict src/
```

### 3. Architecture Boundary Checks

Ensure layered boundaries are respected (Core has no dependencies above it, Database layer has no agent dependencies):

```bash
uv run lint-imports
```

### 4. Automated Testing

```bash
# Run all tests with code coverage
uv run pytest --cov=prpilot

# Run only E2E tests
uv run pytest tests/e2e/

# Run Docker sandbox security tests
uv run pytest tests/sandbox/test_security.py
```

---

## Demo Fixture Repository

A standalone git repository fixture is available at `tests/demo_repo/`:
- Contains `calculator.py` with an intentional defect in discount calculation.
- Contains `test_calculator.py` testing standard and full discount scenarios.
- Used by end-to-end integration tests (`tests/e2e/test_e2e_lifecycle.py`) to verify that PR-Pilot inspects context, modifies files via MCP, and runs tests inside Docker to confirm resolution.

---

## Live GitHub Integration (Opt-In)

By default, all tests run locally with mocked GitHub API responses to prevent rate limiting and external dependency in CI.

To run end-to-end against a real GitHub repository:
1. Set the following variables in `.env`:
   ```bash
   PRPILOT_LIVE_GITHUB_TEST=1
   GITHUB_APP_ID=your-app-id
   GITHUB_APP_PRIVATE_KEY_PATH=/path/to/key.pem
   GITHUB_INSTALLATION_ID=your-installation-id
   PRPILOT_TEST_REPO_OWNER=your-org
   PRPILOT_TEST_REPO_NAME=your-repo
   ```
2. Run:
   ```bash
   uv run pytest tests/e2e/test_live_github.py
   ```
