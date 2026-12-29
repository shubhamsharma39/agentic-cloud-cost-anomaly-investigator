"""The investigation run by LangGraph, the default engine. `workflows/steps.py` explains the order."""

from collections.abc import AsyncIterator

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from backend.agents.base import AgentSpec
from backend.agents.evidence_critic import needs_revision
from backend.agents.failure_analysis import needs_root_cause
from backend.workflows.state import InvestigationContext, InvestigationState
from backend.workflows.steps import AGENTS


def _as_node(spec: AgentSpec):
    async def node(state: InvestigationState, runtime: Runtime[InvestigationContext]) -> dict:
        return await spec.run(state, runtime.context)

    return node


def build_graph():
    graph = StateGraph(InvestigationState, context_schema=InvestigationContext)
    for spec in AGENTS:
        graph.add_node(spec.name, _as_node(spec))

    graph.add_edge(START, "event_correlation")
    graph.add_edge("event_correlation", "timeline_reconstruction")
    graph.add_edge("timeline_reconstruction", "failure_analysis")
    graph.add_edge("failure_analysis", "reconciliation_analysis")
    graph.add_conditional_edges(
        "reconciliation_analysis",
        lambda state: "evidence_investigation" if needs_root_cause(state) else "safety_engine",
        ["evidence_investigation", "safety_engine"],
    )
    graph.add_edge("evidence_investigation", "root_cause_analysis")
    graph.add_edge("root_cause_analysis", "evidence_critic")
    graph.add_conditional_edges(
        "evidence_critic",
        lambda state: "root_cause_analysis" if needs_revision(state) else "safety_engine",
        ["root_cause_analysis", "safety_engine"],
    )
    graph.add_edge("safety_engine", "recovery_recommendation")
    graph.add_edge("recovery_recommendation", "safety_enforcement")
    graph.add_edge("safety_enforcement", END)
    return graph.compile(name="payment_investigation")


_GRAPH = build_graph()


async def run_investigation(
    state: InvestigationState, context: InvestigationContext
) -> AsyncIterator[InvestigationState]:
    """Yield the full state after each agent finishes."""
    async for snapshot in _GRAPH.astream(state, context=context, stream_mode="values"):
        if snapshot.get("steps"):
            yield snapshot
