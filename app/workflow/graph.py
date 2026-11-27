from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from app.workflow.nodes import WorkflowDeps, WorkflowNodes
from app.workflow.state import AgentState


def build_graph(deps: WorkflowDeps, checkpointer: Any):
    nodes = WorkflowNodes(deps)
    builder = StateGraph(AgentState)
    builder.add_node("planner", nodes.planner)
    builder.add_node("plan_gate", nodes.plan_gate)
    builder.add_node("executor", nodes.executor)
    builder.add_node("reviewer", nodes.reviewer)
    builder.add_node("finalize", nodes.finalize)

    builder.add_edge(START, "planner")
    builder.add_conditional_edges(
        "planner",
        nodes.route_after_planner,
        {"run": "plan_gate", "stop": END},
    )
    builder.add_conditional_edges(
        "plan_gate",
        nodes.route_after_plan_gate,
        {"run": "executor", "stop": END},
    )
    builder.add_edge("executor", "reviewer")
    builder.add_conditional_edges(
        "reviewer",
        nodes.route_after_review,
        {"continue": "executor", "finalize": "finalize", "stop": END},
    )
    builder.add_edge("finalize", END)
    return builder.compile(checkpointer=checkpointer)
