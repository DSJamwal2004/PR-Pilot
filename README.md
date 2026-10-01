# PR-Pilot

PR-Pilot is a controlled, deterministic AI software engineering agent that automatically triages, plans, and implements fixes for GitHub issues, generating a reviewable Pull Request.

---

## Architecture & Subsystems

```
                                      [ GitHub Webhook ] / [ REST API ]
                                                      |
                                                      v
                                            [ FastAPI Ingestion ]
                                                      |
                                                      v
                                        [ PostgreSQL Job Queue ]
                                                      |
                                                      v
                                            [ Background Worker ]
                                                      |
                                                      v
                                            [ LangGraph Engine ]
                                          /          |         \
                                         v           v          v
                                  Context Engine   LLM Gateway  ToolGateway (MCP)
                                  (Ripgrep/AST)    (Provider)   (Policy Engine)
                                                                 /            \
                                                      Filesystem Tools   Sandbox Tools
                                                      (Scoped paths)     (Docker /tmp/out)
```

1. **Safety First**: Untrusted repository code is *never* executed on the host. All test and command execution happens in a hardened, network-isolated Docker sandbox (`prpilot/sandbox-python:3.12`) with drop-all capabilities, read-only rootfs, and non-root UID.
2. **Human in the Loop**: The agent cannot merge PRs or directly push to protected branches. Sensitive operations and high-risk plans trigger an approval interrupt (`WAITING_APPROVAL`) that requires explicit operator resumption.
3. **Deterministic Orchestration**: The agent is driven by a deterministic LangGraph state machine; the LLM is only used for reasoning within bounded iterations, not for arbitrary control flow.
4. **Strict Architectural Integrity**: Verified via `import-linter` (contracts between API, Core, DB, Git, MCP, and Agent).

---

## Local Development Topology

PR-Pilot requires:
- **Python 3.12+** (managed via `uv`)
- **Docker Engine** (for isolated sandbox test execution and PostgreSQL)
- **PostgreSQL 16** (available via included `docker-compose.yml`)

### 1. Environment Setup

```bash
# Clone the repository
git clone https://github.com/your-org/PR-Pilot.git
cd PR-Pilot

# Create virtual environment & install dependencies
uv sync

# Configure environment variables
cp .env.example .env
```

### 2. Start PostgreSQL & Apply Migrations

```bash
# Start local PostgreSQL 16 container
docker compose up -d postgres

# Run database migrations
uv run alembic upgrade head
```

### 3. Build the Docker Sandbox Image

```bash
docker build -t prpilot/sandbox-python:3.12 infra/sandbox-images
```

### 4. Run the API Server

```bash
uv run uvicorn prpilot.main:app --host 0.0.0.0 --port 8000 --reload
```

Interactive API documentation will be available at `http://localhost:8000/docs`.

### 5. Run the Background Worker

```bash
uv run python -m prpilot.worker.worker
```

---

## Verification & Testing Suite

All tests can be executed locally without live GitHub credentials:

```bash
# Run full test suite with coverage
uv run pytest --cov=prpilot

# Run end-to-end integration suite (API, Worker, Docker sandbox)
uv run pytest tests/e2e/

# Run Docker sandbox security isolation tests
uv run pytest tests/sandbox/test_security.py

# Run static type checking
uv run mypy --strict src/

# Run code style & formatting checks
uv run ruff check .
uv run ruff format --check .

# Run architectural boundary linter
uv run lint-imports
```

---

## Testing Boundaries

| Component | Status | Details |
|---|---|---|
| **PostgreSQL & Queue** | **END-TO-END TESTED** | Transactional `FOR UPDATE SKIP LOCKED` leasing, heartbeats, and reaper recovery tested via Postgres. |
| **Docker Sandbox** | **END-TO-END TESTED** | Real Docker engine container execution with drop-capabilities, read-only rootfs, and network isolation (`--network none`). |
| **LangGraph Agent** | **UNIT TESTED** | Deterministic state transitions, context packing, MCP tool invocation, and human interrupt/resume. |
| **Git & Commit** | **INTEGRATION TESTED** | Host-side clone, checkout, commit, and push operations using `GitManager`. |
| **MCP Policy Engine** | **UNIT TESTED** | Default-deny enforcement, directory traversal prevention, and workspace isolation verified. |
| **GitHub App & PR** | **MOCKED / OPT-IN LIVE** | Mocked with cryptographic HMAC verification in automated CI. Real GitHub API interactions (Commit/PR creation) verified via opt-in `tests/e2e/test_live_github.py` (`PRPILOT_LIVE_GITHUB_TEST=1`). |

---

## Documentation

- [Product Requirements](docs/PRODUCT_REQUIREMENTS.md)
- [System Architecture](docs/ARCHITECTURE.md)
- [Final Architecture Details](docs/FINAL_ARCHITECTURE.md)
- [Agent Workflow](docs/AGENT_WORKFLOW.md)
- [MCP Architecture](docs/MCP_ARCHITECTURE.md)
- [Sandbox Security](docs/SANDBOX_SECURITY.md)
- [Security Summary](docs/SECURITY_SUMMARY.md)
- [Evaluation Strategy](docs/EVALUATION_STRATEGY.md)
- [Final Demonstration Script](docs/FINAL_DEMO_SCRIPT.md)
- [Capstone Final Report](docs/CAPSTONE_FINAL_REPORT.md)
- [Final Verification Report](docs/FINAL_VERIFICATION_REPORT.md)
- [Session State](docs/SESSION_STATE.md)
