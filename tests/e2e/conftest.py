"""Shared fixtures and utilities for PR-Pilot End-to-End tests."""

import shutil
from collections.abc import Callable
from pathlib import Path
from uuid import UUID

import pytest
from langgraph.checkpoint.memory import MemorySaver

from evaluation.fake_llm import DeterministicBenchmarkGateway
from prpilot.agent.workflow import create_agent_workflow
from prpilot.git.workspace import WorkspaceManager
from prpilot.mcp import create_default_tool_gateway
from prpilot.mcp.gateway import ToolGateway


@pytest.fixture
def demo_repo_source() -> Path:
    """Return the path to the canonical demo repository template."""
    path = Path(__file__).parents[1] / "demo_repo"
    assert path.exists(), f"Demo repository template not found at {path}"
    return path


@pytest.fixture
def e2e_workspace_manager(tmp_path: Path) -> WorkspaceManager:
    """Return a WorkspaceManager bound to a temporary test directory."""
    workspaces_dir = tmp_path / "e2e_workspaces"
    workspaces_dir.mkdir(parents=True, exist_ok=True)
    return WorkspaceManager(workspaces_root=workspaces_dir)


@pytest.fixture
def e2e_tool_gateway() -> ToolGateway:
    """Return a configured ToolGateway with standard tools registered."""
    return create_default_tool_gateway()


@pytest.fixture
def e2e_llm_gateway() -> DeterministicBenchmarkGateway:
    """Return a deterministic LLMGateway for e2e testing."""
    return DeterministicBenchmarkGateway()


@pytest.fixture
def e2e_checkpointer() -> MemorySaver:
    """Return a memory checkpointer for LangGraph state persistence and interrupt tracking."""
    return MemorySaver()


@pytest.fixture
def e2e_graph_app(e2e_checkpointer: MemorySaver):
    """Return a compiled agent workflow with checkpointing enabled."""
    return create_agent_workflow().compile(checkpointer=e2e_checkpointer)


@pytest.fixture
def seed_run_workspace(
    e2e_workspace_manager: WorkspaceManager,
) -> Callable[[UUID, Path], Path]:
    """Fixture returning a function to provision and seed a workspace."""

    def _seed(run_id: UUID, source_dir: Path) -> Path:
        workspace_path = e2e_workspace_manager.create_workspace(run_id)
        repo_target = e2e_workspace_manager.get_repo_path(run_id)

        for item in source_dir.iterdir():
            dest = repo_target / item.name
            if item.is_dir():
                shutil.copytree(item, dest, dirs_exist_ok=True)
            else:
                shutil.copy2(item, dest)

        e2e_workspace_manager.sync_sandbox_view(run_id)
        return workspace_path

    return _seed
