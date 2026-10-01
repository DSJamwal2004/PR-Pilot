# PR-Pilot Milestones

**Authority:** Level 9. **Status:** Draft.

| Phase | Milestone | Goal | Gates / Requirements |
|---|---|---|---|
| 0 | Bootstrap | Docs and repository architecture reconciled. | `docs/` complete. Skeletons present. |
| 1 | Foundation | Basic API, config, logging, CI/CD, linting. | `pytest` passes, `/health` works, strict typing enabled. |
| 2 | Backend API | Database schema, Tasks/Runs models. | CRUD operations on Tasks/Runs. DB migrations setup. |
| 3 | Sandbox Execution | Docker integration for safe execution. | Sandbox tests pass. No host code execution. |
| 4 | GitHub Integration | App Auth, Webhooks, cloning repo. | Can clone repo, handle webhook events safely. |
| 5 | Repository Context | tree, search, symbol resolution. | Ripgrep + AST symbol extraction working. |
| 6 | MCP Tool Layer | Client/Server stdio integration for tools. | Tools can be invoked via `ToolGateway` with schema validation. |
| 7 | Policy & Auditing | `PolicyEngine`, Audit Logs, RBAC. | Approvals enforce RBAC, audit log records intents/results. |
| 8 | LangGraph Orchestrator | Graph definition, checkpointing setup. | Agent runs and persists state in DB via Postgres Saver. |
| 9 | Implementation Loop | LLM Integration, Patch creation, Iteration. | End-to-end "plan -> edit -> test -> analyze -> edit" loop works. |
| 10 | Git / Branching | Host-side secure git operations. | Commits pushed to `pr-pilot/*` branch without exposing tokens to LLM. |
| 11 | PR Generation | Creation of structured pull requests. | E2E run produces a valid PR on a target repo. |
| 12 | Dashboard | Minimal React UI. | Can view runs, diffs, approve/reject plans. |
| 13 | Hardening & Eval | Full security suite, dataset evaluation. | Zero sandbox escapes, evaluation metrics published. |
