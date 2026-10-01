from uuid import uuid4

import pytest

from prpilot.agent.workflow import create_agent_workflow


def test_workflow_compiles():
    """Ensure the langgraph workflow can be compiled successfully."""
    workflow = create_agent_workflow()
    # It must compile without throwing an error
    app = workflow.compile()

    assert app is not None


@pytest.mark.asyncio
async def test_workflow_happy_path():
    """Test a basic mock execution of the workflow through the happy path."""
    workflow = create_agent_workflow()
    app = workflow.compile()

    initial_state = {"run_id": uuid4(), "task_id": uuid4(), "iteration": 0, "max_iterations": 5}

    # We will invoke the graph and check the final state.
    # Because all of our nodes just return basic dictionaries,
    # it will run from receive -> complete without real DB/API calls.

    final_state = await app.ainvoke(initial_state)

    # Should end up completing without error
    assert final_state is not None
    assert final_state["understanding"]["task_type"] == "feature"
    assert final_state["repo_profile"]["supported"] is True
    assert final_state["risk_level"] == "LOW"
    assert final_state["review"]["sensitive"] is False
