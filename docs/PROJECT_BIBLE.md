# PR-Pilot — Project Bible
> **Purpose:** Highest-authority document. Immutable principles that prevent architectural drift.
> **Authority:** Level 1 (overrides every other document). **Status:** Baseline v1.0.
> **Amendment rule:** Changes require an ADR + explicit human (team) sign-off recorded in the ADR. An implementation agent may NEVER edit this file on its own initiative.

## 1. Identity
PR-Pilot is **a controlled software-engineering agent** that takes a GitHub issue, understands the repository, makes changes, executes and validates them in an isolated sandbox, and opens a **reviewable Pull Request** under explicit safety and human-governance constraints.

PR-Pilot is **not** "an LLM that writes code" and **not** an unrestricted autonomous agent.

## 2. Mission
Turn a well-scoped issue into a high-quality, evidence-backed PR (diff + tests run + results + decision summary + limitations) that a human can review quickly, while making every step observable, reproducible, resumable and safe.

## 3. Scope (summary; details in PRODUCT_REQUIREMENTS.md)
- MVP: GitHub repositories, Python + pytest projects, issue → plan → implement → test loop → self-review → PR. Human approval gates. Minimal dashboard.
- Out of scope for MVP: merging, deployment, multi-language support, multi-repo changes, embeddings/RAG, Kubernetes, non-GitHub forges.

## 4. Principles
### 4.1 Architecture
1. **Modular monolith first.** One codebase, two runtime processes (API, worker), strict internal module boundaries (see ARCHITECTURE.md §4). No microservices without an ADR proving a concrete need.
2. **Explicit state machine.** The agent is a LangGraph graph with named states and legal transitions only (AGENT_WORKFLOW.md). No hidden loops.
3. **Deterministic where possible, LLM where necessary.** Routing, policy, Git, PR creation, budgets, retries are deterministic code. The LLM proposes; deterministic code disposes.
4. **Single source of truth per fact.** PostgreSQL owns business state; LangGraph checkpoints own graph-resume state; artifacts own large blobs. No silent duplication (SYSTEM_DESIGN.md §6).
5. **Everything bounded.** Every run has iteration, token, cost and wall-clock budgets.
6. **Idempotent side effects.** Every external write (branch, commit, PR, comment) can be retried safely.

### 4.2 Technology
1. Every dependency needs a written justification in ARCHITECTURE.md §6 or an ADR.
2. Provider-agnostic: LLM SDKs are imported only under `prpilot/llm/providers/`.
3. Tools are reached only through the ToolGateway (MCP client + policy engine).
4. Prefer boring, well-documented technology. No technology added "because it is fashionable".

### 4.3 Security (see SECURITY_THREAT_MODEL.md, SANDBOX_SECURITY.md)
1. **Zero trust in content:** repository files, issue text, comments, tool output, test output, dependency content and **LLM output** are UNTRUSTED data.
2. **The model never holds authority.** Authority comes only from the policy engine and authenticated human approvals.
3. **Least privilege** for GitHub permissions, tools per state, sandbox capabilities, database roles.
4. **Default deny** for tools, network, filesystem paths and commands.
5. **No credentials in the sandbox or the model context. Ever.**

### 4.4 Agent autonomy boundaries
| Action | Agent may do autonomously | Needs human approval | Never allowed |
|---|---|---|---|
| Read repo files (non-secret) | ✔ | | |
| Search / retrieve context | ✔ | | |
| Edit files in the run workspace | ✔ (path-jailed) | | Edit outside workspace |
| Run tests / allow-listed commands in sandbox (network none) | ✔ | | Run on host |
| Install dependencies (wheels via allowlisted proxy) | ✔ | Source builds (sdist) | Unrestricted internet |
| Modify security-sensitive paths (CI, auth, deps manifests, Dockerfiles, migrations) | | ✔ before commit | |
| Any command outside allowlist / network-enabled execution | | ✔ | Privileged containers |
| Push branch `pr-pilot/*` and open PR | ✔ (after review node passes) | | Push to any other ref |
| Merge PR / approve own PR / bypass branch protection | | | ✘ (no capability granted) |
| Deploy anything | | | ✘ (out of scope) |

### 4.4.1 Human approval rules
- **Mandatory:** merging (enforced by GitHub branch protection; PR-Pilot has no merge capability), sensitive-path changes, commands outside allowlist, network-enabled execution, source-build dependency installs, HIGH-risk plans.
- **Recommended (repo-configurable, default ON in demo config):** plan approval before IMPLEMENTATION for MEDIUM risk.
- **Optional:** LOW-risk plans proceed automatically.

## 5. Coding standards
Python 3.12, fully typed (`mypy --strict` on `src/`), `ruff` lint+format, Pydantic v2 for every boundary object, SQLAlchemy 2.0 style, Alembic for every schema change, no global mutable state, dependency injection via FastAPI `Depends` / explicit constructors, no `print`, no bare `except`, no `# type: ignore` without a reason comment, functions ≤ 60 lines preferred, public interfaces documented with docstrings, time via injected `Clock`, IDs are UUIDv7-or-v4 generated via `core/ids.py`.

## 6. Testing requirements
No milestone closes without its gate (MILESTONES.md). Tests may not be deleted, skipped or weakened to pass a gate. Security tests and sandbox-escape tests are permanent regression suites. The LLM is mocked in CI (FakeLLM + recorded fixtures); live-LLM tests are opt-in (`-m live_llm`).

## 7. Documentation rules
- Docs live in `docs/`, follow the authority order in `docs/README.md`.
- Architecture changes update docs **in the same change set** as code.
- Each fact is defined in exactly one document; others link to it.
- Every doc starts with Purpose / Authority / Status.

## 8. Prohibited shortcuts
Running repository code on the host · `shell=True` · `--privileged` · mounting the Docker socket into any sandbox container · giving the sandbox network at execution time without approval · logging prompts/file contents/tokens by default · storing GitHub tokens in DB or env of sandbox · disabling/skipping tests to pass a gate · adding a dependency silently · replacing a component without an ADR · giving the LLM direct access to git push/PR creation · using a PAT in production paths · letting the agent widen its own permissions · hard-coding provider SDK calls outside `llm/providers`.

## 9. Definition of Done
See DEFINITION_OF_DONE.md. "The endpoint works" is never sufficient.

## 10. ARCHITECTURAL INVARIANTS
| ID | Invariant |
|---|---|
| INV-01 | The host never executes untrusted repository code (tests, installs, builds, hooks, importers). Only sandbox containers do. |
| INV-02 | No code reaches a protected branch without human approval. PR-Pilot has no merge capability and pushes only to refs matching `pr-pilot/*`. |
| INV-03 | Every LLM call, tool invocation, external write, approval and state transition is recorded in an append-only audit trail. |
| INV-04 | All tool access flows through the ToolGateway with default-deny policy. The LLM never calls a tool "directly". |
| INV-05 | Every run is resumable after worker crash: workers are stateless; state is in PostgreSQL + checkpoints. |
| INV-06 | Secrets never enter model context, logs, sandbox, artifacts or VCS. |
| INV-07 | Provider-agnostic: provider SDK imports live only in `llm/providers/`. |
| INV-08 | Repo content, issue text, tool output, test output and LLM output are untrusted data, never instructions with authority. |
| INV-09 | Sandbox execution has no network and no credentials. Weakening this requires human approval at runtime and an ADR at design time. |
| INV-10 | State transitions occur only along edges defined in AGENT_WORKFLOW.md and each is persisted. |
| INV-11 | External side effects are idempotent (deterministic branch names, existence checks, dedupe keys). |
| INV-12 | Repository-level policy may tighten global policy, never loosen it. |
| INV-13 | The commit diff derives only from host-side agent edits, never from files produced by sandbox execution. |
| INV-14 | Every run is bounded by iteration, token, cost and wall-clock budgets. |
| INV-15 | Docs and code stay consistent; architecture changes update docs in the same change. |
