# Contributing to PR-Pilot

1. Ensure you have read `docs/PROJECT_BIBLE.md` and `docs/IMPLEMENTATION_AGENT_RULES.md`.
2. Do not introduce new technologies or dependencies without an Architecture Decision Record (ADR).
3. All code must pass `mypy --strict` and `ruff`.
4. Tests must be included for new logic.
5. Do not bypass or disable security sandbox checks for convenience.
6. Documentation in `docs/` must be updated synchronously with code changes if architecture or workflows are modified.
