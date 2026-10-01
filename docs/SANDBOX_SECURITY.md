# PR-Pilot — Sandbox Security
> **Purpose:** How untrusted repository code is executed safely; sandbox threat model; verification.
> **Authority:** Level 5. **Status:** Baseline v1.0. Protects INV-01, INV-09, INV-13.

## 1. Rule zero
The host **never** executes repository-controlled code: no `pytest`, `pip install`, `setup.py`, `make`, git hooks, package build hooks, or importers on the host. Host-side code only *reads* files (as text) and runs hardened `git`/`rg`.

## 2. Execution flow (Diagram 5)
```mermaid
flowchart TD
  A[Agent edits repo/ on host via fs-server] --> B[sync_workspace: copy repo/ minus .git → sandbox_view/]
  B --> C{Env cached for manifest hash?}
  C -- no --> D[PREPARE container: internal net → allowlist proxy only; wheels-only; writes venv volume]
  D --> E
  C -- yes --> E[EXEC container: network none, venv ro, sandbox_view rw, out rw]
  E --> F[Enforce timeout; kill + remove on expiry]
  F --> G[Collect /out junit.xml + logs as untrusted artifacts; cap sizes]
  G --> H[Destroy container; discard sandbox_view changes]
  H --> I[Parse results host-side with safe XML parser]
```

## 3. Container profile (`sandbox/profiles.py`; values are defaults)
| Control | Setting |
|---|---|
| Image | `prpilot/sandbox-python:3.12`, pinned by digest, built from `infra/sandbox-images/`, non-root user uid 10001, no compilers by default |
| Network (exec) | `--network none` |
| Network (prepare) | user-defined `--internal` network containing only the allowlist proxy (`pypi.org`, `files.pythonhosted.org`); `HTTPS_PROXY` set; wheels only (`--only-binary=:all:`); sdist ⇒ approval G-NET |
| Privileges | `--cap-drop ALL`, `--security-opt no-new-privileges`, default seccomp + AppArmor, **no** `--privileged`, no `--cap-add`, no devices, no host PID/IPC/net namespaces |
| Root FS | `--read-only`; `tmpfs /tmp:size=256m,nosuid`; writable only `/workspace` (sandbox_view) and `/out` |
| CPU / memory | `--cpus 1.0`, `--memory 1g --memory-swap 1g` (no swap), OOM kill is reported as `SandboxError(OOM)` |
| Processes | `--pids-limit 256`; ulimits: nofile 1024, fsize 100 MB, core 0 |
| Disk | post-run size check of `/workspace` and `/out` (limit 500 MB / 20 MB) else fail; (P2: size-limited loop mount) |
| Time | wall-clock `SANDBOX_EXEC_TIMEOUT` (default 300 s) enforced by host watchdog → `docker kill` + `rm -f` |
| Env vars | explicit allowlist only (`PYTHONHASHSEED`, `PYTHONDONTWRITEBYTECODE`, `HOME=/tmp`, `PATH`); **no** host env inherited |
| Mounts | never: Docker socket, host home, `.git`, workspace root, credentials. Only per-run dirs |
| Labels | `prpilot.run_id`, `prpilot.exec_id`, `prpilot.created_at` for reaper |
| Runtime hardening | Recommend rootless Docker/userns-remap (demo host); P2: gVisor `runsc` runtime |
| Output | stdout/stderr capped at 1 MiB each; truncated with marker |

## 4. Allowed vs not allowed
**Allowed inside sandbox:** run pytest/allow-listed linters on the copy; read/write `/workspace` and `/out`; CPU/mem within limits; (prepare only) fetch wheels via proxy.
**Not allowed / must fail:** any outbound connection at exec; access to host FS; access to Docker socket; credentials; privilege escalation; long-lived processes; writing outside mounts; affecting the git diff (INV-13).

## 5. Lifecycle & cleanup
create → start → wait/timeout → collect → `docker rm -f` → remove `sandbox_view`. Reaper (every 60 s) deletes containers/networks/volumes labeled `prpilot.*` older than 2× timeout or whose run is terminal. Env volumes evicted LRU (max 5 GB total).

## 6. Threat model (sandbox)
| # | Threat | Impact | Likelihood | Mitigation | Residual |
|---|---|---|---|---|---|
| S1 | Container escape via kernel/runtime vuln | Host compromise | Low | non-root, cap-drop, seccomp, no-new-privs, rootless Docker, patched host, gVisor P2 | Shared-kernel risk remains; run demo host isolated (VM) |
| S2 | Docker socket abuse | Host root | Med if misconfigured | Never mounted; automated test asserts absence; worker (trusted) holds socket, sandbox never | Worker compromise = host compromise; worker code minimal & reviewed |
| S3 | Malicious `conftest.py`/tests exfiltrate data | Data leak | High (attacker-controlled repo) | network none; no secrets/creds in container; only repo copy present | Repo's own contents visible to itself only |
| S4 | Malicious dependency install (`setup.py`, build backend) | Code exec in prepare | Med | prepare is itself sandboxed (no creds, proxy-only egress, wheels only, sdist needs approval) | Could poison cached venv → key by manifest hash, ro mount, rebuild on change |
| S5 | Fork bomb / memory bomb / disk fill | DoS | High | pids/mem/fsize limits, timeout, size checks | Brief host load |
| S6 | Network egress / C2 at exec | Exfil | Med | `--network none` | none at exec |
| S7 | Symlink/path tricks to read host files via mounts | Data leak | Med | mount only per-run dirs; fs-server `realpath` jail; sandbox sees no host paths | Low |
| S8 | Tampering with `.git` / diff via sandbox output | Poisoned commit | Med | `.git` never mounted; diff only from host `repo/` (INV-13) | none |
| S9 | Output log injection (prompts, ANSI, huge) | Prompt injection | High | sanitize/cap/wrap untrusted, summarize | LLM may still be influenced; policy blocks actions |
| S10 | Stale container/volume leakage across runs | Cross-run leak | Low | per-run dirs, unique names, reaper, env volumes ro & content-keyed | Low |
| S11 | Zip/XML bombs in `/out` | Parser DoS | Low | size caps, `defusedxml` | Low |
| S12 | Time-of-check/time-of-use on allowlisted commands | Bypass | Low | argv built server-side, no shell | Low |

## 7. Command policy
`sandbox.run_command` accepts an `argv` array (never a string), matched against allowlist regexes in `config/policy.yaml` (`pytest`, `python -m pytest`, `ruff check`, `mypy`, `python -m compileall`). Anything else → REQUIRE_APPROVAL(tier PRIVILEGED); approved commands still run inside the same profile. Network-enabled execution is a separate approval kind (`NETWORK`) and, if approved, uses the proxy network — never full internet in MVP.

## 8. Sandbox verification suite (`tests/sandbox/`, permanent, must pass every gate ≥ M2)
Network attempt fails · `/var/run/docker.sock` absent · host paths absent (`/home`, `/etc/shadow` of host unreachable) · env contains no secrets · fork bomb contained by pids-limit · memory hog OOM-killed · disk-fill capped · `sleep` beyond timeout killed and container removed · write to root FS fails · symlink to `/` inside workspace does not expose host · `sandbox_view` changes not reflected in diff · reaper removes orphans · capabilities list empty (`CapEff=0`) · runs as non-root.
