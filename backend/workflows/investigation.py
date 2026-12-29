"""Runs one investigation from start to finish.

The live service, the evaluation and the simulator all come through here, so what is scored is exactly
what runs in production.
"""

import uuid
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from time import perf_counter

from backend.agents.tools import EvidenceSource
from backend.config import WorkflowEngine
from backend.domain import AgentStep, Case, Investigation, PaymentEvent
from backend.safety.policy import RecoveryPolicy
from backend.services.llm import Reasoner
from backend.workflows.state import InvestigationContext, InvestigationState

#: Infrastructure events this far either side of a payment are shown as its context.
CONTEXT_MARGIN = timedelta(minutes=15)


async def investigate(
    case: Case,
    source: EvidenceSource,
    *,
    policy: RecoveryPolicy,
    reasoner: Reasoner | None = None,
    now: datetime | None = None,
    engine: WorkflowEngine = "langgraph",
) -> AsyncIterator[AgentStep | Investigation]:
    """Yield each agent's step as it finishes, then the finished investigation."""
    started_at, started = datetime.now(UTC), perf_counter()
    state = await _gather(case, source)
    context = InvestigationContext(policy=policy, now=now or started_at, reasoner=reasoner, source=source)
    async for state in _runner(engine)(state, context):
        yield state["steps"][-1]
    yield Investigation(
        investigation_id=f"INV-{uuid.uuid4().hex[:12].upper()}",
        case_id=case.case_id,
        started_at=started_at,
        duration_ms=round((perf_counter() - started) * 1000, 1),
        steps=state["steps"],
        root_cause=state["root_cause"],
        hypotheses=state.get("hypotheses", []),
        critique=state.get("critique"),
        reconciliation=state["reconciliation"],
        verdict=state["verdict"],
        recommendation=state["recommendation"],
    )


def _runner(engine: WorkflowEngine) -> Callable[[InvestigationState, InvestigationContext], AsyncIterator[InvestigationState]]:
    """Load only the engine in use."""
    if engine == "pydantic_ai":
        from backend.workflows.investigation_pydantic_ai import run_investigation
    else:
        from backend.workflows.investigation_graph import run_investigation
    return run_investigation


async def _gather(case: Case, source: EvidenceSource) -> InvestigationState:
    return InvestigationState(
        case_id=case.case_id,
        events=await source.events_by_id(case.event_ids),
        infrastructure_events=await surrounding_infrastructure(case, source),
        incident=await source.get_incident(case.incident_id) if case.incident_id else None,
        suspected_duplicate_ids=case.suspected_duplicate_ids,
        steps=[],
    )


async def surrounding_infrastructure(case: Case, source: EvidenceSource) -> list[PaymentEvent]:
    """Infrastructure events near the payment that involve its batch or its incident's resource."""
    start = case.snapshot.first_event_at - CONTEXT_MARGIN
    end = case.snapshot.last_event_at + CONTEXT_MARGIN
    incident = await source.get_incident(case.incident_id) if case.incident_id else None
    if incident:
        start = min(start, incident.started_at)
        end = max(end, incident.ended_at or end)
    return [
        event
        for event in await source.infrastructure_events(start, end)
        if (event.batch_id and event.batch_id == case.batch_id) or (incident and event.resource == incident.resource)
    ]
