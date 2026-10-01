"""LangGraph workflow definition for the Agent."""

from langgraph.graph import END, StateGraph

from prpilot.agent.nodes import (
    analyze_failure,
    analyze_repo,
    cancel,
    commit,
    complete,
    escalate,
    fail,
    gate_plan,
    gate_sensitive,
    implement,
    iterate,
    open_pr,
    plan,
    receive,
    retrieve_context,
    review,
    test,
    understand,
)
from prpilot.agent.state import AgentState


def create_agent_workflow() -> StateGraph:  # type: ignore
    """Create the workflow graph."""

    workflow = StateGraph(AgentState)

    # Add nodes
    workflow.add_node("receive", receive)
    workflow.add_node("understand", understand)
    workflow.add_node("analyze_repo", analyze_repo)
    workflow.add_node("retrieve_context", retrieve_context)
    workflow.add_node("plan", plan)
    workflow.add_node("gate_plan", gate_plan)
    workflow.add_node("implement", implement)
    workflow.add_node("test", test)
    workflow.add_node("analyze_failure", analyze_failure)
    workflow.add_node("iterate", iterate)
    workflow.add_node("review", review)
    workflow.add_node("gate_sensitive", gate_sensitive)
    workflow.add_node("commit", commit)
    workflow.add_node("open_pr", open_pr)
    workflow.add_node("complete", complete)
    workflow.add_node("fail", fail)
    workflow.add_node("escalate", escalate)
    workflow.add_node("cancel", cancel)

    # Define edges based on AGENT_WORKFLOW.md
    workflow.set_entry_point("receive")

    workflow.add_edge("receive", "understand")

    workflow.add_conditional_edges(
        "understand",
        lambda state: (
            "analyze_repo"
            if not state.get("understanding", {}).get("ambiguity") == "blocking"
            else "escalate"
        ),
        {"analyze_repo": "analyze_repo", "escalate": "escalate"},
    )

    workflow.add_conditional_edges(
        "analyze_repo",
        lambda state: (
            "retrieve_context" if state.get("repo_profile", {}).get("supported", True) else "cancel"
        ),  # Using cancel for REJECTED terminal node representation for now
        {"retrieve_context": "retrieve_context", "cancel": "cancel"},
    )

    workflow.add_edge("retrieve_context", "plan")

    # Assuming gate_plan checks policy
    workflow.add_conditional_edges(
        "plan",
        lambda state: "gate_plan" if state.get("risk_level") in ["MEDIUM", "HIGH"] else "implement",
        {"gate_plan": "gate_plan", "implement": "implement"},
    )

    workflow.add_conditional_edges(
        "gate_plan",
        lambda state: (
            "implement" if state.get("pending_approval_id") is None else "cancel"
        ),  # Just illustrative
        {"implement": "implement", "cancel": "cancel"},
    )

    workflow.add_edge("implement", "test")

    workflow.add_conditional_edges(
        "test",
        lambda state: "review" if not state.get("failure_summary") else "analyze_failure",
        {"review": "review", "analyze_failure": "analyze_failure"},
    )

    workflow.add_edge("analyze_failure", "iterate")

    workflow.add_conditional_edges(
        "iterate",
        lambda state: (
            "implement"
            if state.get("iteration", 0) < state.get("max_iterations", 5)
            else "escalate"
        ),
        {"implement": "implement", "escalate": "escalate"},
    )

    workflow.add_conditional_edges(
        "review",
        lambda state: "gate_sensitive" if state.get("review", {}).get("sensitive") else "commit",
        {"gate_sensitive": "gate_sensitive", "commit": "commit"},
    )

    workflow.add_edge("gate_sensitive", "commit")  # Assuming approved

    workflow.add_edge("commit", "open_pr")
    workflow.add_edge("open_pr", "complete")

    # Terminal edges
    workflow.add_edge("complete", END)
    workflow.add_edge("fail", END)
    workflow.add_edge("escalate", END)
    workflow.add_edge("cancel", END)

    return workflow
