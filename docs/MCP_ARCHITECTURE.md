# PR-Pilot — MCP / Tool Architecture
> **Purpose:** Controlled tool access: MCP client/servers, tool catalog, permissions, hostile-output handling.
> **Authority:** Level 5 (security-related) / 6. **Status:** Baseline v1.0.

## 1. Architecture (Diagram 4)
```mermaid
flowchart LR
  N[LangGraph node / LLM tool-call] --> TG
  subgraph TG[ToolGateway - trusted]
    V[1 Schema validate vs pinned manifest] --> Pol[2 PolicyEngine: principal+state+tool+args]
    Pol --> Aud1[3 Audit: intent]
    Aud1 --> Cl[4 MCP Client: timeout, retry]
  end
  Cl -- stdio JSON-RPC --> S1[fs-server]
  Cl --> S2[git-server]
  Cl --> S3[github-server]
  Cl --> S4[sandbox-server]
  S1 --> R1[(workspace repo/)]
  S2 --> R1
  S3 --> GHA[GitHub API]
  S4 --> DK[Docker sandbox]
  Cl --> San[5 Sanitize: cap size, strip control chars, redact secrets, wrap provenance]
  San --> Aud2[6 Audit: result]
  Aud2 --> N
```
Flow: Agent → MCP Client (inside ToolGateway) → MCP Server → Tool → Result → sanitize → Agent.

## 2. Principals
`llm-agent` (tool calls proposed by the model), `system` (deterministic graph nodes), `human` (API-initiated actions; never routed through MCP). The LLM principal can only call tools marked `llm_exposed: true` and permitted for the *current state*.

## 3. Tool manifest (`config/tool_manifest.yaml`, committed, reviewed)
Each tool: `name`, `server`, `description_hash`, `input_schema_hash`, `tier` (READ | WRITE_WORKSPACE | EXEC_SANDBOX | EXTERNAL_WRITE | PRIVILEGED), `llm_exposed`, `allowed_states[]`, `timeout_s`, `max_result_bytes`, `retry` (none|idempotent), `requires_approval` (bool|condition).
- **Discovery:** on server start the client calls `tools/list`; the registry compares each tool's name/description/schema hash with the manifest. **Unknown tools are ignored; changed tools are rejected** (defends against rug-pull/tool-poisoning). Only manifest-listed tools reach the model, with descriptions taken **from the manifest**, not from the server.
- **Servers are first-party only** in MVP; third-party MCP servers require an ADR + manifest review.

## 4. Tool catalog
### 4.1 Repository read tools (`repo.*`, in fs-server/context engine) — READ, llm_exposed
| Tool | Inputs | Outputs | Failure modes / security |
|---|---|---|---|
| `repo.get_tree` | `path?`, `depth≤4` | tree entries (ignored dirs pruned) | Path jail; huge dirs → truncated flag |
| `repo.search_text` | `pattern`, `paths?`, `max_results≤50` | matches `{path,line,snippet}` | Regex DoS → ripgrep timeout 10s; secret paths excluded |
| `repo.find_symbols` | `name|prefix`, `kind?` | defs/refs `{path,line,kind}` | Python only MVP |
| `repo.get_related_tests` | `path` | candidate test files | heuristic |
### 4.2 Filesystem tools (`fs.*`)
| Tool | Tier | Inputs | Outputs | Security |
|---|---|---|---|---|
| `fs.read_file` | READ | `path`, `start?`, `end?` (≤ 400 lines) | text + sha256 | Deny secret patterns (`.env*`, `*.pem`, `id_rsa*`, `*.key`, `.git/**`); binary → error; size cap 256 KB; symlink resolve+jail (`realpath` inside `repo/`) |
| `fs.list_dir` | READ | `path` | entries | jail |
| `fs.edit_file` | WRITE_WORKSPACE | `path`, `old_str`, `new_str` (must match uniquely), or `create=true,content` | ok + new sha | jail; no writes to `.git/**`, `.github/**`(→ approval), binary, > 200 KB; records diff hunk |
| `fs.delete_file` | WRITE_WORKSPACE | `path` | ok | jail; deleting tests flagged |
### 4.3 Git tools (`git.*`, in git-server)
| Tool | Tier | LLM? | Notes |
|---|---|---|---|
| `git.status`, `git.diff` | READ | ✔ | output capped, redacted |
| `git.clone`, `git.checkout_sha`, `git.create_branch`, `git.commit`, `git.push` | EXTERNAL_WRITE/WRITE | ✘ system-only | hardened flags (hooks off, no submodules); `push` refuses refs not `pr-pilot/*`; uses installation token injected via `GIT_ASKPASS` for one subprocess only |
### 4.4 GitHub tools (`github.*`)
| Tool | Tier | LLM? | Notes |
|---|---|---|---|
| `github.get_issue`, `github.list_issue_comments` | READ | ✔ | output marked untrusted |
| `github.create_pull_request`, `github.comment`, `github.add_labels`, `github.get_pull_request` | EXTERNAL_WRITE | ✘ system-only | idempotency markers; base branch from repo policy, never chosen by LLM |
### 4.5 Sandbox / terminal / testing tools (`sandbox.*`)
| Tool | Tier | LLM? | Inputs | Outputs | Notes |
|---|---|---|---|---|---|
| `sandbox.prepare_env` | EXEC_SANDBOX | ✘ | repo id, manifest hash | env volume id | proxy-only egress; wheels only unless approved |
| `sandbox.sync_workspace` | WRITE | ✘ | run_id | ok | copies `repo/`→`sandbox_view/` |
| `sandbox.run_tests` | EXEC_SANDBOX | ✔ | `selector?` (pytest node ids/paths, validated), `timeout≤300` | `TestReport` (counts, failures, log artifact id) | argv built by server: `pytest` + validated selectors; no free-form flags |
| `sandbox.run_command` | EXEC_SANDBOX | ✔ | `argv[]` | exit code, truncated stdout/stderr | **allowlist** of argv patterns (e.g. `python -m pytest…`, `ruff check`, `mypy`, `python -c` disabled); anything else → REQUIRE_APPROVAL; no shell; network none |
Terminal access is **not** a generic shell (see SANDBOX_SECURITY §7).

## 5. Timeouts, retries, errors
Timeouts from manifest; gateway enforces via `asyncio.timeout` and MCP cancellation; sandbox tool timeouts also enforced inside the container. Retries only for `retry: idempotent` tools and retryable errors (`ToolError(TRANSIENT)`), max 2. Failures map to `ToolError{code, retryable, message_safe}`; messages returned to the LLM contain no host paths/secrets.

## 6. Hostile tool output & prompt injection handling
Every `ToolResult` is an envelope `{ok, data, truncated, provenance{tool,args_hash}, flags[]}`. Sanitizer: cap bytes, strip ANSI/control/zero-width/bidi characters, redact secret patterns (see security/secret_scan), detect injection heuristics (e.g. "ignore previous instructions", tool-call-looking JSON in file content) → add `flags=["possible_injection"]` (logged + metric; content still wrapped as untrusted, not silently dropped). **No security decision is made by the model reading flags**; policy checks the *requested action*. Controls are in SECURITY_THREAT_MODEL.md §5.

## 7. Replaceability
Tools are addressed by manifest name; the ToolGateway depends on a `ToolTransport` Protocol (`StdioMcpTransport` default; `InProcessTransport` for unit tests). Swapping/adding servers = manifest + server, no agent changes.

## 8. Tool tests (see TESTING_STRATEGY §3.3)
Contract test per tool (schema, jail, limits), policy matrix test (state × tool × principal), rug-pull test (changed schema rejected), hostile-output corpus test.
