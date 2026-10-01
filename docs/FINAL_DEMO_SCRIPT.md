# PR-Pilot Final Demonstration Script

This script provides exact, reproducible steps for evaluating PR-Pilot's final capstone demonstration.

## Prerequisites
- Docker Engine running locally.
- Python 3.12+ with `uv` installed.
- (Optional) GitHub App credentials configured in `.env` for live external testing.

## Demonstration Steps

### 1. Start Docker
Ensure Docker Desktop or the Docker Daemon is running.
*(Run `docker info` to verify).*

### 2. Start PostgreSQL
```bash
docker compose up -d db
```

### 3. Apply Migrations
```bash
uv run alembic upgrade head
```

### 4. Start FastAPI
```bash
uv run uvicorn prpilot.main:app --reload --port 8000
```
*(The API is now listening for webhooks and CLI ingest).*

### 5. Start Worker
Open a separate terminal:
```bash
uv run python -m prpilot.worker.main
```

### 6. Prepare Demo Repository
The framework includes a safe local demo repository at `tests/demo_repo`.
If running against a live repository, ensure the App is installed on it.

### 7. Create/Trigger Issue
Post a task manually via the API:
```bash
curl -X POST http://localhost:8000/api/v1/tasks/ \
  -H "Content-Type: application/json" \
  -d '{"repo_id": "demo/calculator", "title": "Fix tax calculation bug", "body": "The tax is being added instead of subtracted in calculator.py"}'
```

### 8. Observe Task Creation
Verify the API responds with a `task_id`.

### 9. Observe Worker
Check the worker terminal logs. You will see it claim the job using `FOR UPDATE SKIP LOCKED`.

### 10. Show Context Retrieval
In the worker logs, observe `RepositoryScanner` and `PythonSymbolIndexer` identifying the `calculator.py` AST.

### 11. Show Agent Plan
Observe the LangGraph `plan` node outputting the planned execution strategy.

### 12. Show Tool/Policy Operation
Watch the worker logs for MCP `fs.edit_file` execution, modifying `calculator.py`.

### 13. Show Sandbox Execution
Observe the worker spawning a short-lived Docker container (`sandbox.run_tests`) to execute `pytest`.

### 14. Show Test Results
Check logs for `failure_summary: None`, indicating tests passed.

### 15. Show Iteration (if applicable)
If tests failed, observe the agent iterating by modifying the code and re-running the sandbox.

### 16. Show Approval Gate (if applicable)
If the risk was HIGH, observe the worker pausing. (In a full E2E demo, trigger the resume via API or CLI).

### 17. Show Commit
Observe `GitManager` safely checking out the repository, creating a branch, and committing changes locally.

### 18. Show PR
If GitHub credentials are provided, observe `GitHubClient` executing `POST /pulls` and logging the resulting PR number.

### 19. Show Audit/Observability
Review the structured JSON lines in the worker stdout logging every path traversal check, tool execution, and state transition.

### 20. Show Final Run State
Verify the database marks the run as `SUCCEEDED`:
```bash
curl http://localhost:8000/api/v1/runs/{run_id}
```

> **Note:** Any step requiring external GitHub credentials (Step 18) will gracefully bypass and log simulated output if the environment is isolated or `.env` lacks valid tokens.
