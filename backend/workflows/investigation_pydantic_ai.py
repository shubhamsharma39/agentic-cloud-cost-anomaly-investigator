"""The investigation run by Pydantic AI's graph library. Set WORKFLOW_ENGINE=pydantic_ai to use it.

It has the same agents and the same edges as the LangGraph version. `workflows/steps.py` explains the order.
"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field

from pydantic_graph import GraphBuilder, StepContext

from backend.agents.base import AgentSpec
from backend.agents.evidence_critic import needs_revision
from backend.agents.failure_analysis import needs_root_cause
from backend.workflows.state import InvestigationContext, InvestigationState
from backend.workflows.steps import AGENTS


@dataclass
class _Run:
    """One investigation. The state is replaced after each agent and never changed in place."""

    state: InvestigationState
    finished: asyncio.Queue[InvestigationState | None] = field(default_factory=asyncio.Queue)


_Context = StepContext[_Run, InvestigationContext, _Run]


def _as_step(spec: AgentSpec) -> Callable[[_Context], Awaitable[_Run]]:
    async def step(ctx: _Context) -> _Run:
        run = ctx.state
        updates = await spec.run(run.state, ctx.deps)
        run.state = {**run.state, **updates, "steps": [*run.state["steps"], *updates["steps"]]}
        run.finished.put_nowait(run.state)
        return run

    return step


def build_graph():
    graph = GraphBuilder(
        name="payment_investigation",
        state_type=_Run,
        deps_type=InvestigationContext,
        input_type=_Run,
        output_type=_Run,
        auto_instrument=False,  # Each agent already has its own span.
    )
    step = {spec.name: graph.step(_as_step(spec), node_id=spec.name, label=spec.label) for spec in AGENTS}

    def either(when: Callable[[InvestigationState], bool], then: str, otherwise: str):
        return (
            graph.decision()
            .branch(graph.match(_Run, matches=lambda run: when(run.state)).to(step[then]))
            .branch(graph.match(_Run).to(step[otherwise]))
        )

    graph.add(
        graph.edge_from(graph.start_node).to(step["event_correlation"]),
        graph.edge_from(step["event_correlation"]).to(step["timeline_reconstruction"]),
        graph.edge_from(step["timeline_reconstruction"]).to(step["failure_analysis"]),
        graph.edge_from(step["failure_analysis"]).to(step["reconciliation_analysis"]),
        graph.edge_from(step["reconciliation_analysis"]).to(
            either(needs_root_cause, "evidence_investigation", "safety_engine")
        ),
        graph.edge_from(step["evidence_investigation"]).to(step["root_cause_analysis"]),
        graph.edge_from(step["root_cause_analysis"]).to(step["evidence_critic"]),
        graph.edge_from(step["evidence_critic"]).to(either(needs_revision, "root_cause_analysis", "safety_engine")),
        graph.edge_from(step["safety_engine"]).to(step["recovery_recommendation"]),
        graph.edge_from(step["recovery_recommendation"]).to(step["safety_enforcement"]),
        graph.edge_from(step["safety_enforcement"]).to(graph.end_node),
    )
    return graph.build()


_GRAPH = build_graph()


async def run_investigation(
    state: InvestigationState, context: InvestigationContext
) -> AsyncIterator[InvestigationState]:
    """Yield the full state after each agent finishes.

    The graph gets a task of its own. It must be closed by the task that opened it, which this generator cannot
    promise: when a browser disconnects half way, another task may be the one that closes the generator.
    """
    run = _Run(state)

    async def investigate() -> None:
        try:
            await _GRAPH.run(state=run, deps=context, inputs=run)
        finally:
            run.finished.put_nowait(None)

    task = asyncio.create_task(investigate())
    try:
        while (snapshot := await run.finished.get()) is not None:
            yield snapshot
        await task  # Raises whatever stopped the graph.
    finally:
        task.cancel()
