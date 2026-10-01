# PR-Pilot Final Verification Matrix

This matrix classifies the testing boundary for each major PR-Pilot subsystem.

| Component | Status | Description |
|-----------|--------|-------------|
| **PostgreSQL** | END-TO-END TESTED | Full Alembic migrations applied and verified in end-to-end integration tests using local dev database. |
| **Worker** | END-TO-END TESTED | E2E lifecycle tests launch worker to process tasks through the job queue in background tasks. |
| **LangGraph Agent** | UNIT TESTED | Workflow structure unit tested with Fake LLM boundaries. Bounded execution tested. |
| **Context Engine** | UNIT TESTED | File scanning, Ripgrep search, and AST indexing unit tested against local fixtures. |
| **MCP Policy Engine** | UNIT TESTED | Path traversal, allowed execution, and default-deny policies fully unit tested. |
| **Docker Sandbox** | END-TO-END TESTED | Actual Docker containers spawned in E2E tests for test execution. (Fails gracefully if Docker daemon missing). |
| **Git Manager** | INTEGRATION TESTED | Host-side clone, hardened checkout, branch creation, commit, and push operations integration tested against local filesystem. |
| **GitHub Authentication** | UNIT TESTED | JWT generation, installation token caching, and signature validation tested via mocks and specific mock payloads. |
| **GitHub Webhooks** | END-TO-END TESTED | E2E task lifecycle verifies FastAPI webhook ingest to task creation. |
| **Commit Creation** | UNIT TESTED | The `GitManager.commit` and `commit` graph node have been successfully verified functionally. |
| **Push Branch** | UNIT TESTED | The `GitManager.push` and `commit` graph node properly orchestrate pushing with authentication. |
| **Pull Request Creation** | MOCKED / LIVE OPT-IN | `open_pr` node implemented to use `create_pull_request` against live GitHub. Mocked via exception pass in offline tests. E2E live GitHub tests handle this when credentials provided. |

## Legend
- **UNIT TESTED**: Component tested in isolation with mocked boundaries.
- **INTEGRATION TESTED**: Component tested with external dependencies (e.g., real files, real database).
- **END-TO-END TESTED**: Verified across the full stack from webhook to terminal task state.
- **LIVE EXTERNAL TESTED**: Verified against production external APIs (GitHub).
- **MOCKED**: Hardcoded or simulated external behavior.
