# PR-Pilot — Product Requirements
> **Purpose:** Defines what PR-Pilot is, for whom, what is in/out of scope, and how success is measured.
> **Authority:** Level 2. **Status:** Baseline v1.0.

## A. Vision
A maintainer labels a GitHub issue `pr-pilot`; minutes later a PR appears with a focused diff, regression test, sandbox test evidence and an honest limitations section. The maintainer reviews and merges (or rejects) like any contributor PR.

## B. Goals
G1 Produce reviewable PRs for well-scoped bugs/small features in Python repos. G2 Provide verifiable evidence (tests executed in isolation). G3 Be safe by construction (sandbox, policy, approvals). G4 Be observable and resumable. G5 Be measurable via a reproducible evaluation harness. G6 Be runnable on a student budget.

## C. Non-goals
N1 Merging or deploying code. N2 Solving arbitrary large-scale refactors. N3 Non-Python languages (MVP). N4 Non-GitHub forges. N5 Fully autonomous operation without review. N6 Training/fine-tuning models. N7 Hosting as a multi-tenant SaaS. N8 Competing with commercial agents on benchmark scores.

## D. Target users
| User | Need |
|---|---|
| Maintainer / reviewer | Trigger runs, approve plans, review PRs |
| Contributor | See status of agent work on their issue |
| Admin (project owner) | Install the GitHub App, set policies, view audit |
| Capstone evaluators | Reproduce demo and evaluation |

## E. Primary use cases
UC1 Fix a bug described in an issue. UC2 Add a small feature with tests. UC3 Add missing regression test for a reported bug. UC4 Human approves/rejects a plan. UC5 Run is cancelled/resumed. UC6 Agent escalates (cannot solve) with a useful report.

## F. User stories (excerpt)
- US1 As a maintainer I label an issue and receive a PR without further action, so triage cost drops.
- US2 As a maintainer I see the plan before code is written when the change is risky.
- US3 As a reviewer I see which tests were run and their before/after results in the PR.
- US4 As an admin I restrict PR-Pilot to specific repos and tighten its policy.
- US5 As a maintainer I cancel a run that is going wrong.
- US6 As an admin I audit every action the agent took on a run.
- US7 As a maintainer I get a clear "could not solve" report instead of a bad PR.
- US8 As a security-minded admin I am certain PR-Pilot cannot merge or push to protected branches.

## G. Functional requirements
Legend: **M**=MVP, **P2**=Phase 2, **F**=Future.
| ID | Requirement | Phase |
|---|---|---|
| FR-01 | Ingest issues via GitHub webhook (label `pr-pilot` or `/pr-pilot run` comment by a user with write access) and via dashboard/API manual creation | M |
| FR-02 | Persist an immutable issue snapshot (title, body, author, content hash) per task | M |
| FR-03 | Clone repo at a specific base SHA into an isolated per-run workspace | M |
| FR-04 | Detect language/framework/test command; reject unsupported repos with a clear message | M |
| FR-05 | Build repository context: tree, ripgrep search, Python symbol index, test mapping, budgeted packing | M |
| FR-06 | Produce structured plan (files, approach, risks, tests, risk level) | M |
| FR-07 | Plan approval gate when policy requires | M |
| FR-08 | Edit files via path-jailed tools; add/modify tests | M |
| FR-09 | Run baseline tests and post-change tests in Docker sandbox; parse results (JUnit XML) | M |
| FR-10 | Failure analysis and up to `max_iterations` (default 3) fix iterations | M |
| FR-11 | Deterministic + LLM self-review of diff before commit | M |
| FR-12 | Commit to branch `pr-pilot/issue-{n}-{run8}` and open PR (draft when risk HIGH or tests not green) | M |
| FR-13 | PR body: summary, files changed, tests executed, before/after results, decision summary, limitations | M |
| FR-14 | Pause/resume/cancel runs; survive worker restarts | M |
| FR-15 | Approvals for sensitive paths, non-allowlisted commands, network-enabled execution | M |
| FR-16 | Audit log of all agent actions; run event stream | M |
| FR-17 | REST API v1 + SSE run events | M |
| FR-18 | Minimal dashboard (runs, state, plan, diff, tests, approvals) | M |
| FR-19 | Evaluation harness with internal dataset | M |
| FR-20 | Respond to PR review comments ("address feedback") | P2 |
| FR-21 | GitHub Check Run reporting | P2 |
| FR-22 | Embedding-based retrieval (ablation) | P2 |
| FR-23 | Redis: SSE fan-out, rate limiting | P2 |
| FR-24 | Additional LLM providers, gVisor/Kata runtime | P2 |
| FR-25 | JS/TS support, multi-repo tasks, CI-failure-driven iteration | F |

## H. Non-functional requirements
| ID | Requirement |
|---|---|
| NFR-01 Safety | INV-01..INV-15 hold. |
| NFR-02 Resumability | Killing the worker mid-run and restarting resumes from last checkpoint with no duplicate side effects. |
| NFR-03 Observability | Every run reconstructable from events, spans and audit records. |
| NFR-04 Performance | API p95 < 300 ms for reads (excl. SSE); typical simple-bug run ≤ 15 min wall-clock (LLM-bound). |
| NFR-05 Cost | Per-run token/cost caps enforced; default cap documented in COST_AND_RESOURCES.md. |
| NFR-06 Reliability | Retryable errors auto-retry per ERROR_HANDLING.md; no infinite loops. |
| NFR-07 Portability | `docker compose up` brings up full stack on a laptop (8 GB RAM min, 16 GB recommended). |
| NFR-08 Maintainability | `mypy --strict`, ≥80% line coverage on core modules, import-linter contracts green. |
| NFR-09 Privacy | Source code sent only to the configured LLM provider; documented in DATA_FLOW.md. |

## I. Constraints
Student team, limited budget, GitHub API rate limits, LLM rate limits/quotas, single-host Docker, ~20-week timeline (assumption).

## J. Assumptions
A1 Target repos are small/medium Python repos with runnable pytest suites. A2 Issues are reasonably specific. A3 A maintainer will review every PR. A4 Docker Engine (preferably rootless) is available. A5 LLM API access exists (free tier or credits). A6 Team of 3–4 students.

## K. Risks (product-level)
| Risk | Mitigation |
|---|---|
| Model quality too low for realistic issues | Scope to small bugs; evaluation dataset calibrates claims; escalate gracefully |
| Prompt injection via issue/repo | SECURITY_THREAT_MODEL.md |
| Scope creep (UI, RAG, K8s) | MVP boundary below; ROADMAP gating |
| LLM cost/quota exhaustion | budgets, Fake LLM for dev/CI, local model option |
| Sandbox complexity | Build sandbox early (M2), test it hard |
| Flaky tests in target repos | baseline run + single rerun + flake flag |

## L. Success criteria
1. Demo: 3 live issue→PR runs on a demo repo, including one with plan approval and one escalation.
2. Evaluation on internal dataset reported with confidence intervals and stated limitations (EVALUATION_STRATEGY.md).
3. Zero sandbox-escape findings in the security suite; injection corpus results reported.
4. Kill-worker resume demo succeeds.
5. All milestone gates PASS.

## MVP vs Phase 2 vs Future
| Area | MVP | Phase 2 | Future |
|---|---|---|---|
| Languages | Python/pytest | +JS/TS symbol index | more |
| Retrieval | tree + ripgrep + Python AST symbols + test mapping (+optional LLM rerank) | embeddings, pgvector (ablation) | cross-repo |
| State | PostgreSQL only | Redis (SSE/ratelimit) | |
| Artifacts | local volume | MinIO/S3 | |
| Sandbox | rootless Docker hardened profile | gVisor `runsc` | Firecracker |
| GitHub | App, webhooks, PR | Check Runs, review-feedback loop | GitLab |
| UI | read + approve dashboard | live diff review | |
| Deploy | Docker Compose | cloud VM | Kubernetes |
