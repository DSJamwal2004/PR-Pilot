# Contributing to PR-Pilot

1. Read `ARCHITECTURE_OVERVIEW.md` and `ARCHITECTURE_DECISIONS.md` (`docs/` covers the legacy issue agent).
2. Do not introduce new technologies or dependencies without an entry in `ARCHITECTURE_DECISIONS.md`; check new transitive dependencies (ADR-011).
3. All code must pass `ruff check`, `ruff format --check`, `mypy --strict src/` and `lint-imports`.
4. Tests must be included for new logic.
5. Do not bypass or disable security sandbox checks for convenience.
6. Documentation in `docs/` must be updated synchronously with code changes if architecture or workflows are modified.
