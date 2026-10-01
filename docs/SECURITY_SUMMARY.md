# Security Summary

## Trust Boundaries
PR-Pilot explicitly mistrusts:
1. **GitHub Issues**: Arbitrary text payloads capable of prompt injection or malicious instructions.
2. **Repository Code**: Source code containing potentially harmful scripts or hooks.
3. **LLM Provider**: External endpoints handling sensitive repository data.
4. **Agent Output**: Generated code or tool requests that could damage the host.

## Threat Model & Mitigations
- **Prompt Injection**: LLM cannot execute shell commands directly. It can only emit structured tool requests, which are intercepted by the `ToolGateway`.
- **RCE (Remote Code Execution)**: Sandbox executor operates entirely within rootless Docker containers, devoid of network access (except explicit package proxies), and heavily restricted by memory (1GB) and PID (256) limits.
- **Path Traversal**: `PolicyEngine` enforces strict canonical path resolution, ensuring the agent cannot escape the `workspace_root` directory.
- **Git Hook Exploitation**: `GitManager` clones repositories with `--config core.hooksPath=/dev/null` and disables LFS execution, blocking malicious payload detonation upon checkout.

## Sandbox Restrictions
- **Image**: Immutable `prpilot/sandbox-python:3.12` pinned by digest.
- **User & Privileges**: Non-root user (UID 10001), `--cap-drop=ALL`, `--security-opt no-new-privileges`.
- **Network**: `--network none` (strictly isolated; zero egress).
- **Filesystem**: Read-only root filesystem (`--read-only`); writable mounts restricted strictly to ephemeral `/workspace` (sandbox view) and `/out` (test artifacts); `/tmp` mounted as `tmpfs:size=256m,nosuid`.
- **Resource Constraints**: CPU limited (`--cpus 1.0`), memory constrained (`--memory 1g --memory-swap 1g`, no swap), process tree constrained (`--pids-limit 256`), execution timeout enforced by host watchdog (default 300s).
- **Environment**: Strict allowlist (`PATH`, `HOME=/tmp`, `PYTHONHASHSEED`, `PYTHONDONTWRITEBYTECODE`); host environment variables are never inherited.

## Git & Workspace Isolation
- **Client-Side Hooks Neutralized**: Git clones and commands execute with `-c core.hooksPath=/dev/null`, preventing malicious in-repo hooks from executing on checkout.
- **LFS & Smudge Filters Blocked**: Git invocations disable LFS process filters (`-c filter.lfs.process=`, `filter.lfs.required=false`) and filesystem monitors (`-c core.fsmonitor=false`).
- **Protocol Restriction**: `-c protocol.file.allow=never` blocks local filesystem traversal recursion.
- **Workspace Partitioning**: Host `.git` directory lives exclusively in `repo/` and is never mounted or exposed to `sandbox_view/` or the container.

## Credentials & Secret Handling
- **GitHub Tokens**: RS256 JWTs generate short-lived (9 min) installation tokens, retained strictly in-memory by the `GitHubAppAuth` cache (evicted within 50 min).
- **Git Auth Isolation**: Git commands authenticate via transient `-c http.extraheader="Authorization: Bearer <token>"`, preventing tokens from persisting into `.git/config`.
- **Policy Check & Secret Shielding**: The `PolicyEngine` restricts agent access to environment variables and blocks file reading of secret patterns (`.env*`, `*.pem`, `id_rsa*`).
- **Host Abstraction**: Worker connects to GitHub API; the Sandbox has *no* credentials.
- **Audit Logging**: Security policy rejections emit dedicated `audit.policy_denial` events; tokens, private keys, and HMAC secrets are systematically redacted from all logs.

## Approval Gates
Any operation flagged as MEDIUM or HIGH risk (or modifying sensitive paths) explicitly pauses the worker execution (`WAITING_APPROVAL`). A human admin must authorize the action before it proceeds. The LLM cannot authorize itself.

## Known Residual Risks
- **LLM Rate Limits**: Exhausting API quotas may cause unexpected graph failures. Mitigated structurally but remains an operational risk.
- **Docker Escape**: Extremely unlikely given dropped capabilities, non-root execution, and read-only rootfs, but zero-day container escapes present a non-zero theoretical threat vector.

