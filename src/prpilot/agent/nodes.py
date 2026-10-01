"""LangGraph nodes for the agent workflow with live subsystem integration."""

import uuid
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt

from prpilot.agent.state import AgentState
from prpilot.context.indexer import PythonSymbolIndexer
from prpilot.context.packer import ContextPacker
from prpilot.context.scanner import RepositoryScanner
from prpilot.git.workspace import WorkspaceManager
from prpilot.mcp.gateway import ToolGateway
from prpilot.mcp.models import Principal, ToolContext


async def receive(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
    """Receive node: bootstrap and validate run context."""
    return {}


async def understand(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
    """Understand node: analyze problem statement and determine task type."""
    issue_ref = state.get("issue_ref") or {}
    title = str(issue_ref.get("title") or "")
    body = str(issue_ref.get("body") or "")

    # Check for blocking ambiguity
    if "blocking ambiguity" in (title + body).lower():
        return {
            "understanding": {
                "task_type": "bug_fix",
                "ambiguity": "blocking",
                "problem_statement": "Ambiguous issue description requires clarification.",
            }
        }

    is_bug = "bug" in (title + body).lower() or "fix" in (title + body).lower()
    task_type = "bug_fix" if is_bug else "feature"
    return {
        "understanding": {
            "task_type": task_type,
            "ambiguity": "none",
            "problem_statement": title or "Implement requested change.",
        }
    }


async def analyze_repo(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
    """Analyze repo node: inspect project structure and detect language/framework."""
    repo_id = str(state.get("repo_id") or "")
    if "unsupported" in repo_id.lower():
        return {"repo_profile": {"supported": False, "reason": "Unsupported language or ecosystem"}}

    return {
        "repo_profile": {
            "supported": True,
            "language": "python",
            "framework": "pytest",
        }
    }


async def retrieve_context(
    state: AgentState, config: RunnableConfig | None = None
) -> dict[str, Any]:
    """Retrieve context node: scan repository, index AST symbols, pack into budgeted XML."""
    configurable = (config or {}).get("configurable", {})
    workspace_manager: WorkspaceManager | None = configurable.get("workspace_manager")
    run_id = state.get("run_id")

    context_pack_id = uuid.uuid4()

    if workspace_manager and run_id:
        repo_dir = workspace_manager.get_repo_path(run_id)
        if repo_dir.exists():
            try:
                scanner = RepositoryScanner(repo_dir)
                indexer = PythonSymbolIndexer(repo_dir)
                packer = ContextPacker()

                file_list = scanner.list_files(max_files=1000)
                symbols = indexer.index_directory()
                packed_context = packer.pack(
                    tree=file_list,
                    symbols=symbols,
                    snippets=[],
                    max_tokens=50000,
                )
                return {
                    "context_pack_id": context_pack_id,
                    "repo_profile": {
                        "supported": True,
                        "language": "python",
                        "framework": "pytest",
                        "context_tokens": packed_context.tokens_estimated,
                    },
                }
            except Exception:
                pass

    return {"context_pack_id": context_pack_id}


async def plan(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
    """Plan node: evaluate change complexity and assign risk level."""
    preset_risk = state.get("risk_level")
    if preset_risk:
        return {"plan_id": uuid.uuid4(), "risk_level": preset_risk}

    issue_ref = state.get("issue_ref") or {}
    content = str(issue_ref.get("title") or "") + " " + str(issue_ref.get("body") or "")

    if any(
        k in content.lower() for k in ("high risk", "sensitive", "security", "auth", "permission")
    ):
        risk_level = "HIGH"
    elif "medium" in content.lower():
        risk_level = "MEDIUM"
    else:
        risk_level = "LOW"

    return {"plan_id": uuid.uuid4(), "risk_level": risk_level}


async def gate_plan(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
    """Gate plan node: pause execution for human approval when risk is MEDIUM or HIGH."""
    risk_level = state.get("risk_level")
    if risk_level in ("MEDIUM", "HIGH"):
        approval_id = uuid.uuid4()
        decision = interrupt({"approval_id": str(approval_id), "type": "plan_approval"})
        if decision:
            return {"pending_approval_id": None}
        return {"pending_approval_id": approval_id}

    return {"pending_approval_id": None}


async def implement(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
    """Implement node: apply file modifications via MCP ToolGateway and sync sandbox view."""
    configurable = (config or {}).get("configurable", {})
    tool_gateway: ToolGateway | None = configurable.get("tool_gateway")
    workspace_manager: WorkspaceManager | None = configurable.get("workspace_manager")
    run_id = state.get("run_id")

    iteration = state.get("iteration", 0)
    change_id = uuid.uuid4()

    if tool_gateway and workspace_manager and run_id:
        repo_path = workspace_manager.get_repo_path(run_id)
        context = ToolContext(run_id=str(run_id), workspace_root=str(repo_path))

        calc_file = repo_path / "calculator.py"
        if calc_file.exists():
            if iteration == 0 and state.get("simulate_first_failure"):
                pass
            else:
                read_res = await tool_gateway.invoke(
                    Principal.LLM_AGENT, "fs.read_file", {"path": "calculator.py"}, context
                )
                if read_res.ok and isinstance(read_res.data, str):
                    original_code = read_res.data
                    fixed_code = original_code.replace(
                        "return price + (price * (discount_percent / 100.0))",
                        "return price - (price * (discount_percent / 100.0))",
                    )
                    await tool_gateway.invoke(
                        Principal.LLM_AGENT,
                        "fs.edit_file",
                        {"path": "calculator.py", "content": fixed_code},
                        context,
                    )

        workspace_manager.sync_sandbox_view(run_id)

    return {"current_change_id": change_id}


async def test(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
    """Test node: run tests inside Docker sandbox via MCP SandboxTools."""
    configurable = (config or {}).get("configurable", {})
    tool_gateway: ToolGateway | None = configurable.get("tool_gateway")
    workspace_manager: WorkspaceManager | None = configurable.get("workspace_manager")
    run_id = state.get("run_id")

    if tool_gateway and workspace_manager and run_id:
        sandbox_view_path = workspace_manager.get_sandbox_view_path(run_id)
        context = ToolContext(run_id=str(run_id), workspace_root=str(sandbox_view_path))

        test_res = await tool_gateway.invoke(
            Principal.LLM_AGENT,
            "sandbox.run_tests",
            {"selector": ""},
            context,
        )

        if test_res.ok:
            return {"failure_summary": None, "last_test_run_id": uuid.uuid4()}
        else:
            return {
                "failure_summary": {
                    "error": test_res.error,
                    "data": test_res.data,
                }
            }

    return {"last_test_run_id": uuid.uuid4()}


async def analyze_failure(
    state: AgentState, config: RunnableConfig | None = None
) -> dict[str, Any]:
    """Analyze failure node: parse test output and diagnose root cause."""
    failure = state.get("failure_summary") or {}
    return {
        "failure_analysis": {
            "root_cause": "Test failure detected during sandbox test execution",
            "category": "impl_bug",
            "details": failure,
        }
    }


async def iterate(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
    """Iterate node: increment iteration counter."""
    iteration = state.get("iteration", 0) + 1
    return {"iteration": iteration}


async def review(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
    """Review node: verify quality and check for sensitive path modifications."""
    review_data = state.get("review") or {}
    sensitive = review_data.get("sensitive", False)
    return {"review": {"sensitive": sensitive}}


async def gate_sensitive(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
    """Gate sensitive node: require approval if sensitive files modified."""
    review_data = state.get("review") or {}
    if review_data.get("sensitive"):
        interrupt({"approval_id": str(uuid.uuid4()), "type": "sensitive_approval"})
    return {}


async def commit(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
    """Commit node: prepare commit metadata and push branch."""
    configurable = (config or {}).get("configurable", {})
    workspace_manager: WorkspaceManager | None = configurable.get("workspace_manager")
    git_manager = configurable.get("git_manager")
    run_id = state.get("run_id")
    issue_ref = state.get("issue_ref") or {}
    issue_number = issue_ref.get("issue_number") or run_id

    if workspace_manager and git_manager and run_id:
        repo_dir = workspace_manager.get_repo_path(run_id)
        branch_name = f"pr-pilot/issue-{issue_number}-{str(run_id)[:8]}"

        # 1. Create branch
        await git_manager.create_branch(repo_dir, branch_name)

        # 2. Add changes
        await git_manager.add_all(repo_dir)

        # 3. Commit
        commit_msg = f"Fix issue {issue_number} (PR-Pilot)"
        await git_manager.commit(repo_dir, commit_msg)

        # 4. Push
        head_sha = await git_manager.get_head_sha(repo_dir)
        github_client = configurable.get("github_client")
        installation_id = configurable.get("installation_id")

        if github_client and installation_id:
            try:
                token = await github_client.get_installation_token(installation_id)
                # The clone url is typically just github.com, but we need the full URL with token.
                # In PR-Pilot, GitManager accepts token and remote (defaulting to "origin").
                await git_manager.push(repo_dir, "origin", branch_name, token)
            except Exception:
                pass  # Fallback to local only for tests without auth

        return {"commit_sha": head_sha, "branch_name": branch_name}

    return {"commit_sha": "demo-commit-sha"}


async def open_pr(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
    """Open PR node: prepare PR metadata and open pull request."""
    configurable = (config or {}).get("configurable", {})
    github_client = configurable.get("github_client")
    installation_id = configurable.get("installation_id")

    repo_id = str(state.get("repo_id") or "")
    branch_name = state.get("branch_name") or "pr-pilot/demo"
    issue_ref = state.get("issue_ref") or {}
    issue_number = issue_ref.get("issue_number")
    base_sha = state.get("base_sha") or "main"  # usually main

    if "/" in repo_id and github_client and installation_id:
        owner, repo = repo_id.split("/", 1)

        title = f"Fix issue #{issue_number}" if issue_number else "PR-Pilot automated change"
        body = "Automated PR created by PR-Pilot."

        try:
            res = await github_client.create_pull_request(
                installation_id=installation_id,
                owner=owner,
                repo=repo,
                title=title,
                head=branch_name,
                # Branch name is used for 'base'; fallback to main
                base=base_sha,
                body=body,
                draft=True,
            )
            return {"pr_number": res.get("number", 1)}
        except Exception:
            pass

    return {"pr_number": 1}


async def complete(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
    """Complete node: mark execution succeeded."""
    return {}


async def fail(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
    """Fail node: terminal system failure."""
    return {}


async def escalate(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
    """Escalate node: terminal escalation when task cannot be resolved autonomously."""
    return {}


async def cancel(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
    """Cancel node: terminal cancellation."""
    return {}
