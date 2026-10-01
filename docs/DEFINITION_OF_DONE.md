# Definition of Done

**Authority:** Level 10.

A feature, milestone, or task is NOT complete until all of the following criteria are met.

## 1. Code Quality
- [ ] Code is fully typed. `mypy --strict` passes.
- [ ] Code is formatted and linted (`ruff check`, `ruff format`).
- [ ] No magic numbers or hardcoded secrets.
- [ ] No `shell=True` or broad `except` blocks without explicit justification comments.
- [ ] Import boundaries are respected (verified by `import-linter`).

## 2. Testing
- [ ] Unit tests are written for all deterministic business logic.
- [ ] Integration tests are written for database queries, API endpoints, and integrations.
- [ ] Coverage for the module/feature is ≥ 80%.
- [ ] Sandbox security tests pass if execution components were modified.
- [ ] No tests were skipped or deleted to force success.

## 3. Security
- [ ] Feature complies with all architectural invariants (INV-01 to INV-15).
- [ ] New tool integrations default to DENY in the policy engine.
- [ ] Input data is treated as untrusted and properly validated/sanitized.

## 4. Documentation
- [ ] API endpoints are documented with OpenAPI schemas (via FastAPI/Pydantic).
- [ ] High-level architecture changes have a corresponding ADR.
- [ ] Any state machine changes are reflected in `AGENT_WORKFLOW.md`.
- [ ] Any schema changes are reflected in database migration files and documentation.

## 5. Observability
- [ ] Critical intent, action, and result steps emit structured audit logs.
- [ ] Failures emit typed Error variants that are observable and retryable where appropriate.
- [ ] OTel spans are wrapped around meaningful operational units (e.g., node entry, external API call).
